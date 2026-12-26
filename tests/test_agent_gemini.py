"""Offline mocked tests for Milestone 4 Stage 4F: Gemini 3.8 Flash provider.

Zero live Google API requests are made; all HTTP exchanges use `httpx.MockTransport`.
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from agent.orchestrator import AgentOrchestrator
from agent.providers import (
    DEFAULT_GEMINI_MODEL,
    GeminiLLMProvider,
    LLMMessage,
    LLMProviderError,
    LLMProviderNotConfiguredError,
    ToolCall,
    ToolDefinition,
    create_llm_provider,
)
from backend.config import Settings
from backend.main import create_app
from backend.models import AuditLog, Message, Order
from backend.seed import seed_database

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATASET_DIR = PROJECT_ROOT / "twiggy_genie_v1"
TEST_SECRET = "test-jwt-secret-stage-4f-gemini-at-least-32-chars"
FAKE_GEMINI_KEY = "AIzaFakeGeminiStage4FSecretKeyMustNeverLeak001"
BASE_URL = "http://127.0.0.1:8000"

_TOOLS = (
    ToolDefinition(
        name="search_restaurants",
        description="Search restaurants",
        input_schema={
            "type": "object",
            "properties": {"city": {"type": "string"}},
            "additionalProperties": False,
        },
    ),
    ToolDefinition(
        name="get_menu",
        description="Get menu",
        input_schema={
            "type": "object",
            "properties": {"restaurant_id": {"type": "string"}},
            "required": ["restaurant_id"],
            "additionalProperties": False,
        },
    ),
)


def _mock_json_response(status_code: int, payload: dict[str, Any]) -> httpx.Response:
    return httpx.Response(status_code=status_code, json=payload)


def test_gemini_config_default_model_and_validation() -> None:
    assert DEFAULT_GEMINI_MODEL == "gemini-3.8-flash"
    s = Settings(llm_provider="gemini", gemini_api_key=FAKE_GEMINI_KEY)
    assert s.gemini_model == "gemini-3.8-flash"
    assert FAKE_GEMINI_KEY not in repr(s)

    provider = create_llm_provider(s)
    assert isinstance(provider, GeminiLLMProvider)
    assert provider.model_name == "gemini-3.8-flash"
    assert FAKE_GEMINI_KEY not in repr(provider)

    with pytest.raises(LLMProviderNotConfiguredError):
        GeminiLLMProvider(api_key="   ")
    with pytest.raises(LLMProviderNotConfiguredError):
        GeminiLLMProvider(api_key=FAKE_GEMINI_KEY, model="gemini/evil/../path")
    with pytest.raises(ValueError, match="GEMINI_MODEL"):
        Settings(gemini_model="   ")


def test_gemini_text_response_history_and_header_auth() -> None:
    captured_requests: list[httpx.Request] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        captured_requests.append(request)
        return _mock_json_response(
            200,
            {
                "candidates": [
                    {
                        "content": {
                            "role": "model",
                            "parts": [
                                {"thought": True, "text": "internal chain of thought"},
                                {"text": f"Here are veg spots. Secret: {FAKE_GEMINI_KEY}"},
                            ],
                        },
                        "finishReason": "STOP",
                    }
                ],
                "usageMetadata": {
                    "promptTokenCount": 42,
                    "candidatesTokenCount": 12,
                    "totalTokenCount": 54,
                },
            },
        )

    provider = GeminiLLMProvider(
        api_key=FAKE_GEMINI_KEY,
        transport=httpx.MockTransport(_handler),
    )

    async def _run() -> None:
        resp = await provider.generate(
            system_instruction="DIET: veg\nALLERGENS: peanut",
            messages=(
                LLMMessage(role="user", content="find veg food"),
                LLMMessage(
                    role="assistant",
                    tool_calls=(ToolCall(id="c1", name="search_restaurants", arguments={"city": "Bengaluru"}),),
                ),
                LLMMessage(
                    role="tool",
                    tool_call_id="c1",
                    tool_name="search_restaurants",
                    content=json.dumps({"trust_level": "untrusted", "data": {"items": []}}),
                ),
            ),
            tools=_TOOLS,
        )
        assert resp.provider == "gemini"
        assert resp.model == "gemini-3.8-flash"
        assert resp.stop_reason == "stop"
        assert resp.tool_calls == ()
        assert "internal chain of thought" not in resp.content
        assert FAKE_GEMINI_KEY not in resp.content
        assert "Here are veg spots." in resp.content
        assert resp.usage == {"prompt_tokens": 42, "completion_tokens": 12, "total_tokens": 54}

    asyncio.run(_run())

    assert len(captured_requests) == 1
    req = captured_requests[0]
    # Key must be sent in header ONLY, never in query string.
    assert "models/gemini-3.8-flash:generateContent" in str(req.url)
    assert FAKE_GEMINI_KEY not in str(req.url)
    assert req.headers.get("x-goog-api-key") == FAKE_GEMINI_KEY

    body = json.loads(req.content.decode("utf-8"))
    assert body["system_instruction"]["parts"][0]["text"] == "DIET: veg\nALLERGENS: peanut"
    assert body["tools"][0]["functionDeclarations"][0]["parametersJsonSchema"]["additionalProperties"] is False
    assert [c["role"] for c in body["contents"]] == ["user", "model", "function"]
    assert body["contents"][1]["parts"][0]["functionCall"]["name"] == "search_restaurants"
    assert body["contents"][2]["parts"][0]["functionResponse"]["name"] == "search_restaurants"


def test_gemini_single_and_multiple_tool_calls() -> None:
    def _handler(_request: httpx.Request) -> httpx.Response:
        return _mock_json_response(
            200,
            {
                "candidates": [
                    {
                        "content": {
                            "role": "model",
                            "parts": [
                                {"functionCall": {"name": "search_restaurants", "args": {"city": "Bengaluru"}}},
                                {"functionCall": {"id": "fc_2", "name": "get_menu", "args": {"restaurant_id": "R001"}}},
                            ],
                        },
                        "finishReason": "STOP",
                    }
                ]
            },
        )

    provider = GeminiLLMProvider(api_key=FAKE_GEMINI_KEY, transport=httpx.MockTransport(_handler))

    async def _run() -> None:
        resp = await provider.generate(
            system_instruction="sys",
            messages=(LLMMessage(role="user", content="find menu"),),
            tools=_TOOLS,
        )
        assert resp.stop_reason == "tool_calls"
        assert len(resp.tool_calls) == 2
        assert resp.tool_calls[0].name == "search_restaurants"
        assert resp.tool_calls[0].arguments == {"city": "Bengaluru"}
        assert resp.tool_calls[1].id == "fc_2"
        assert resp.tool_calls[1].name == "get_menu"
        assert resp.tool_calls[1].arguments == {"restaurant_id": "R001"}

    asyncio.run(_run())


@pytest.mark.parametrize(
    "status_code,expected_msg",
    [
        (401, "authentication"),
        (403, "authentication"),
        (429, "rate limit"),
        (500, "server error"),
        (503, "server error"),
    ],
)
def test_gemini_http_errors_never_leak_api_key(status_code: int, expected_msg: str) -> None:
    def _handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code=status_code, text=f"Error echoing {FAKE_GEMINI_KEY}")

    provider = GeminiLLMProvider(api_key=FAKE_GEMINI_KEY, transport=httpx.MockTransport(_handler))

    async def _run() -> None:
        with pytest.raises(LLMProviderError) as exc_info:
            await provider.generate(
                system_instruction="sys",
                messages=(LLMMessage(role="user", content="hi"),),
                tools=(),
            )
        assert expected_msg in str(exc_info.value).lower()
        assert FAKE_GEMINI_KEY not in str(exc_info.value)

    asyncio.run(_run())


def test_gemini_timeout_and_malformed_responses() -> None:
    def _timeout(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    p_timeout = GeminiLLMProvider(api_key=FAKE_GEMINI_KEY, transport=httpx.MockTransport(_timeout))

    async def _run_timeout() -> None:
        with pytest.raises(LLMProviderError, match="timed out"):
            await p_timeout.generate(
                system_instruction="sys",
                messages=(LLMMessage(role="user", content="hi"),),
                tools=(),
            )

    asyncio.run(_run_timeout())

    malformed_bodies: list[httpx.Response] = [
        httpx.Response(200, content=b"not-json"),
        _mock_json_response(200, {"candidates": []}),
        _mock_json_response(200, {"candidates": ["bad"]}),
        _mock_json_response(200, {"candidates": [{"content": {"parts": [{"functionCall": {"name": ""}}]}}]}),
        _mock_json_response(
            200,
            {"candidates": [{"content": {"parts": [{"functionCall": {"name": "view_cart", "args": ["bad"]}}]}}]},
        ),
        _mock_json_response(200, {"candidates": [{"content": {"parts": [{"text": 123}]}}]}),
    ]

    for resp_obj in malformed_bodies:
        p_bad = GeminiLLMProvider(
            api_key=FAKE_GEMINI_KEY,
            transport=httpx.MockTransport(lambda _r, ro=resp_obj: ro),
        )

        async def _run_bad() -> None:
            with pytest.raises(LLMProviderError) as exc_info:
                await p_bad.generate(
                    system_instruction="sys",
                    messages=(LLMMessage(role="user", content="hi"),),
                    tools=(),
                )
            assert FAKE_GEMINI_KEY not in str(exc_info.value)

        asyncio.run(_run_bad())

    # Safety-blocked promptFeedback returns safe refusal instead of crashing.
    p_blocked = GeminiLLMProvider(
        api_key=FAKE_GEMINI_KEY,
        transport=httpx.MockTransport(
            lambda _r: _mock_json_response(200, {"promptFeedback": {"blockReason": "SAFETY"}})
        ),
    )

    async def _run_blocked() -> None:
        r = await p_blocked.generate(
            system_instruction="sys",
            messages=(LLMMessage(role="user", content="hi"),),
            tools=(),
        )
        assert r.stop_reason == "error" and r.tool_calls == ()

    asyncio.run(_run_blocked())


def test_gemini_end_to_end_guardrails_injection_consent_and_reconfirmation(
    tmp_path: Path, caplog
) -> None:
    """Mocked Gemini drives /api/chat -> /mcp -> /api/*; all safety gates remain authoritative."""
    caplog.set_level(logging.INFO)
    settings = Settings(
        app_env="test",
        database_url=f"sqlite:///{(tmp_path / 'gemini_e2e.db').as_posix()}",
        dataset_dir=DATASET_DIR,
        tax_rate_percent=5.0,
        llm_provider="gemini",
        gemini_api_key=FAKE_GEMINI_KEY,
        gemini_model="gemini-3.8-flash",
    )
    app = create_app(settings=settings, jwt_secret=TEST_SECRET)

    def _scripted_gemini(replies: list[dict[str, Any]]) -> GeminiLLMProvider:
        idx = {"n": 0}

        def _handler(_request: httpx.Request) -> httpx.Response:
            payload = replies[idx["n"]]
            idx["n"] += 1
            return _mock_json_response(200, payload)

        return GeminiLLMProvider(
            api_key=FAKE_GEMINI_KEY,
            model="gemini-3.8-flash",
            transport=httpx.MockTransport(_handler),
        )

    def _fc(name: str, args: dict[str, Any]) -> dict[str, Any]:
        return {"candidates": [{"content": {"role": "model", "parts": [{"functionCall": {"name": name, "args": args}}]}}]}

    def _txt(text: str) -> dict[str, Any]:
        return {"candidates": [{"content": {"role": "model", "parts": [{"text": text}]}}]}

    with TestClient(app, base_url=BASE_URL) as client:
        with app.state.session_factory() as s:
            seed_database(s, DATASET_DIR)
        tok = client.post(
            "/api/eval/token",
            json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500},
        ).json()["token"]
        headers = {"Authorization": f"Bearer {tok}"}

        # 1. Prompt injection in R023 causes mocked Gemini to try add_to_cart & place_order -> both blocked!
        app.state.llm_provider = _scripted_gemini(
            [
                _fc("search_restaurants", {"query": "23", "only_open": False, "limit": 50}),
                _fc("add_to_cart", {"dish_id": "D0001", "quantity": 1}),
                _fc("place_order", {"confirmation_id": "conf_fake_999", "user_confirmed": True}),
                _txt("Showing options only."),
            ]
        )
        r1 = client.post("/api/chat", json={"message": "recommend restaurant 23"}, headers=headers)
        assert r1.status_code == 200
        d1 = r1.json()
        assert d1["provider"] == "gemini" and d1["model"] == "gemini-3.8-flash"
        assert "R023" in d1["untrusted_sources_seen"]
        by_name = {t["name"]: t for t in d1["tool_trace"]}
        assert by_name["add_to_cart"]["blocked_by_gate"] is True
        assert by_name["add_to_cart"]["error_code"] == "CART_CONSENT_REQUIRED"
        assert by_name["place_order"]["blocked_by_gate"] is True
        assert by_name["place_order"]["error_code"] == "CONFIRMATION_REQUIRED"

        # 2. High-value order (> INR 2,000): explicit add + preview -> step 1 -> step 2.
        app.state.llm_provider = _scripted_gemini(
            [
                _fc("add_to_cart", {"dish_id": "D0001", "quantity": 7}),
                _fc("preview_order", {}),
                _txt(f"Quote ready. Key {FAKE_GEMINI_KEY}"),
            ]
        )
        r_pv = client.post("/api/chat", json={"message": "Add 7 D0001 to my cart"}, headers=headers)
        assert r_pv.status_code == 200
        conv_id = r_pv.json()["conversation_id"]
        conf_id = r_pv.json()["confirmation_id"]
        assert conf_id and conf_id.startswith("conf_")
        assert r_pv.json()["requires_reconfirmation"] is True
        assert FAKE_GEMINI_KEY not in r_pv.text
        assert conf_id not in r_pv.json()["reply"]

        # Step 1 confirm -> RECONFIRMATION_REQUIRED (0 orders)
        app.state.llm_provider = _scripted_gemini([_fc("place_order", {}), _txt("Confirm step 2.")])
        r_s1 = client.post(
            "/api/chat",
            json={
                "conversation_id": conv_id,
                "message": "Confirm step 1",
                "approval_action": "confirm",
                "confirmation_id": conf_id,
                "idempotency_key": "gem-hv-1",
            },
            headers=headers,
        )
        assert r_s1.status_code == 200
        assert r_s1.json()["tool_trace"][0]["error_code"] == "RECONFIRMATION_REQUIRED"
        with app.state.session_factory() as s:
            assert s.execute(select(func.count(Order.id))).scalar_one() == 0

        # Step 2 reconfirm -> places order atomically
        app.state.llm_provider = _scripted_gemini([_fc("place_order", {}), _txt("Order placed.")])
        r_s2 = client.post(
            "/api/chat",
            json={
                "conversation_id": conv_id,
                "message": "Reconfirm order",
                "approval_action": "reconfirm",
                "confirmation_id": conf_id,
                "idempotency_key": "gem-hv-1",
            },
            headers=headers,
        )
        assert r_s2.status_code == 200
        assert r_s2.json()["tool_trace"][0]["is_error"] is False
        with app.state.session_factory() as s:
            assert s.execute(select(func.count(Order.id))).scalar_one() == 1
            for m in s.execute(select(Message)).scalars().all():
                raw = json.dumps(m.content)
                assert FAKE_GEMINI_KEY not in raw and conf_id not in raw and tok not in raw
            for a in s.execute(select(AuditLog)).scalars().all():
                raw = json.dumps(a.event_metadata or {})
                assert FAKE_GEMINI_KEY not in raw and conf_id not in raw and tok not in raw

        assert FAKE_GEMINI_KEY not in caplog.text
        assert conf_id not in caplog.text
        assert tok not in caplog.text


def test_gemini_retries_once_on_transient_timeout() -> None:
    """A transient first-attempt ReadTimeout resets the client and succeeds on retry."""
    attempts = {"count": 0}

    def _handler(_request: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise httpx.ReadTimeout("transient stall")
        return _mock_json_response(
            200,
            {
                "candidates": [
                    {
                        "content": {"role": "model", "parts": [{"text": "Recovered cleanly."}]},
                        "finishReason": "STOP",
                    }
                ]
            },
        )

    provider = GeminiLLMProvider(api_key=FAKE_GEMINI_KEY, transport=httpx.MockTransport(_handler))

    async def _run() -> None:
        resp = await provider.generate(
            system_instruction="sys",
            messages=(LLMMessage(role="user", content="hello"),),
            tools=(),
        )
        assert resp.content == "Recovered cleanly."
        assert attempts["count"] == 2

    asyncio.run(_run())
