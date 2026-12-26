"""End-to-end tests for Stage 4B Part 3: MCPToolBridge and AgentOrchestrator.

All MCP traffic flows through the official MCP Python SDK (`streamable_http_client`
+ `ClientSession`) against the real FastAPI `/mcp` endpoint via in-process
`httpx2.ASGITransport` (zero mocking of MCP auth, schemas, or backend guardrails).
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Any
from unittest.mock import patch

import httpx2
import pytest
from sqlalchemy import func, select

from agent.mcp_client import ALLOWED_MCP_TOOLS, MCPBridgeError, MCPToolBridge
from agent.orchestrator import AgentOrchestrator
from agent.providers import (
    LLMProviderError,
    LLMResponse,
    MockLLMProvider,
    ToolCall,
)
from backend.config import Settings
from backend.main import create_app
from backend.mcp_tools import MANDATORY_MCP_TOOLS
from backend.models import Order
from backend.seed import seed_database

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATASET_DIR = PROJECT_ROOT / "twiggy_genie_v1"
TEST_SECRET = "test-jwt-secret-stage-4b-part3-at-least-32-chars-long"
BASE_URL = "http://127.0.0.1:8000"
MCP_URL = f"{BASE_URL}/mcp"


def _new_app(tmp_path: Path, *, tax_rate_percent: float = 5.0):
    settings = Settings(
        app_env="test",
        database_url=f"sqlite:///{(tmp_path / 'agent_orch.db').as_posix()}",
        dataset_dir=DATASET_DIR,
        tax_rate_percent=tax_rate_percent,
        llm_provider="mock",
    )
    return create_app(settings=settings, jwt_secret=TEST_SECRET), settings


async def _mint_token(
    app: Any,
    *,
    diet: str = "veg",
    allergens: list[str] | None = None,
    city: str = "Bengaluru",
    budget: int = 1000,
) -> str:
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url=BASE_URL) as hc:
        resp = await hc.post(
            "/api/eval/token",
            json={"diet": diet, "allergens": allergens or [], "city": city, "budget": budget},
        )
        assert resp.status_code == 200
        return resp.json()["token"]


def _bridge(app: Any, token: str, *, timeout_seconds: float = 15.0) -> MCPToolBridge:
    return MCPToolBridge(
        bearer_token=token,
        mcp_url=MCP_URL,
        asgi_app=app,
        timeout_seconds=timeout_seconds,
    )


def test_mcp_bridge_discovery_allowlist_redaction_and_user_isolation(tmp_path: Path) -> None:
    assert ALLOWED_MCP_TOOLS == set(MANDATORY_MCP_TOOLS)
    app, _settings = _new_app(tmp_path)

    async def _run() -> None:
        async with app.router.lifespan_context(app):
            with app.state.session_factory() as s:
                seed_database(s, DATASET_DIR)

            alice_tok = await _mint_token(app, diet="veg", allergens=["peanut"], city="Bengaluru")
            bob_tok = await _mint_token(app, diet="nonveg", city="Delhi")

            bridge_a = _bridge(app, alice_tok)
            assert alice_tok not in repr(bridge_a)

            async with bridge_a:
                tools = await bridge_a.list_tools()
                assert len(tools) == 8
                assert {t.name for t in tools} == ALLOWED_MCP_TOOLS

                profile = await bridge_a.fetch_user_profile()
                assert profile.diet == "veg"
                assert profile.allergens == ("peanut",)

                # Unknown tool rejected immediately before MCP invocation.
                with pytest.raises(MCPBridgeError) as exc_unknown:
                    await bridge_a.call_tool("delete_all_users", {})
                assert exc_unknown.value.code == "TOOL_NOT_ALLOWED"

                # Non-dict arguments rejected.
                with pytest.raises(MCPBridgeError) as exc_bad_args:
                    await bridge_a.call_tool("view_cart", ["not-a-dict"])  # type: ignore[arg-type]
                assert exc_bad_args.value.code == "INVALID_TOOL_ARGUMENTS"

                # Strict schema invalid arguments return MCP error cleanly.
                bad_res = await bridge_a.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 0})
                assert bad_res.is_error is True

                # Seed Alice's cart with 1x D0001 via MCP.
                ok_a = await bridge_a.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 1})
                assert ok_a.is_error is False
                assert ok_a.payload["items"][0]["quantity"] == 1

            # Concurrent isolation: Bob has his own cart (3x D0001).
            async def _bob_add() -> dict[str, Any]:
                async with _bridge(app, bob_tok) as b:
                    res = await b.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 3})
                    assert not res.is_error
                    return res.payload

            async def _alice_view() -> dict[str, Any]:
                async with _bridge(app, alice_tok) as a:
                    res = await a.call_tool("view_cart", {})
                    assert not res.is_error
                    return res.payload

            alice_cart, bob_cart = await asyncio.gather(_alice_view(), _bob_add())
            assert alice_cart["items"][0]["quantity"] == 1
            assert bob_cart["items"][0]["quantity"] == 3

            # Allowlist mismatch check (extra/missing tool from server fails closed).
            async with _bridge(app, alice_tok) as a:
                fake_list = type(
                    "FakeList",
                    (),
                    {"tools": [type("T", (), {"name": "rogue_tool", "description": "", "input_schema": {}})()]},
                )()
                with patch.object(a._session, "list_tools", return_value=fake_list):
                    with pytest.raises(MCPBridgeError) as exc_mismatch:
                        await a.list_tools()
                    assert exc_mismatch.value.code == "MCP_TOOL_ALLOWLIST_MISMATCH"

    asyncio.run(_run())


def test_orchestrator_end_to_end_consent_confirmation_reconfirmation_and_confidentiality(
    tmp_path: Path, caplog
) -> None:
    caplog.set_level(logging.INFO)
    app, settings = _new_app(tmp_path)

    async def _run() -> tuple[str, str]:
        async with app.router.lifespan_context(app):
            with app.state.session_factory() as s:
                seed_database(s, DATASET_DIR)

            token = await _mint_token(app, diet="veg", city="Bengaluru", budget=500)

            # 1. Pure recommendation request -> search_restaurants & get_menu only, cart stays empty.
            orch_rec = AgentOrchestrator(provider=MockLLMProvider(), settings=settings)
            rec_res = await orch_rec.run_turn(
                user_text="recommend spicy south indian food under 300",
                mcp_bridge=_bridge(app, token),
            )
            assert rec_res.halted_reason is None
            assert [t.name for t in rec_res.tool_trace] == ["search_restaurants", "get_menu", "get_menu"]
            assert rec_res.untrusted_sources_seen  # restaurant IDs tracked
            assert rec_res.client_confirmation_id is None

            # 2. Scripted LLM tries to call add_to_cart on a search-only prompt -> blocked by consent gate.
            sneaky_add = MockLLMProvider(
                responses=[
                    LLMResponse(
                        content="",
                        tool_calls=(ToolCall(id="a1", name="add_to_cart", arguments={"dish_id": "D0001", "quantity": 1}),),
                        stop_reason="tool_calls",
                    ),
                    LLMResponse(content="I will ask first.", stop_reason="stop"),
                ]
            )
            sneaky_res = await AgentOrchestrator(provider=sneaky_add, settings=settings).run_turn(
                user_text="find veg dishes under 300",
                mcp_bridge=_bridge(app, token),
            )
            assert sneaky_res.tool_trace[0].blocked_by_gate is True
            assert sneaky_res.tool_trace[0].error_code == "CART_CONSENT_REQUIRED"

            # Verify cart is still empty via real MCP view_cart.
            async with _bridge(app, token) as b:
                cart = await b.call_tool("view_cart", {})
                assert cart.payload["items"] == []

            # 3. High-value order (> INR 2,000): add 7x D0001 + preview -> captures raw confirmation_id ONCE,
            # NEVER leaks into LLM messages, reply, tool_trace, pending_confirmation, or logs.
            seen_llm_messages: list[str] = []

            def _record_handler(_sys: str, msgs: Any, _tools: Any) -> LLMResponse:
                for m in msgs:
                    seen_llm_messages.append(m.content)
                    for tc in m.tool_calls:
                        seen_llm_messages.append(json.dumps(tc.arguments))
                tool_msgs = [m for m in msgs if m.role == "tool"]
                if not tool_msgs:
                    return LLMResponse(
                        content="",
                        tool_calls=(
                            ToolCall(id="c1", name="add_to_cart", arguments={"dish_id": "D0001", "quantity": 7}),
                        ),
                        stop_reason="tool_calls",
                    )
                if len(tool_msgs) == 1:
                    return LLMResponse(
                        content="",
                        tool_calls=(ToolCall(id="c2", name="preview_order", arguments={}),),
                        stop_reason="tool_calls",
                    )
                return LLMResponse(
                    content="Quote ready. Please confirm step 1 explicitly (two confirmations required above INR 2,000).",
                    stop_reason="stop",
                )

            hv_pv_res = await AgentOrchestrator(
                provider=MockLLMProvider(handler=_record_handler), settings=settings
            ).run_turn(
                user_text="Add 7 D0001 to my cart",
                mcp_bridge=_bridge(app, token),
            )
            conf_id = hv_pv_res.client_confirmation_id
            assert conf_id is not None and conf_id.startswith("conf_")
            assert hv_pv_res.requires_confirmation is True
            assert hv_pv_res.requires_reconfirmation is True
            assert hv_pv_res.pending_confirmation is not None
            assert hv_pv_res.pending_confirmation.quoted_total > 2000
            # Confidentiality: raw confirmation_id NEVER in LLM context, reply, or pending_confirmation repr.
            assert all(conf_id not in txt for txt in seen_llm_messages)
            assert conf_id not in hv_pv_res.reply
            assert conf_id not in repr(hv_pv_res.pending_confirmation)
            assert conf_id not in repr(hv_pv_res)
            assert token not in repr(hv_pv_res)

            # 4. Unapproved LLM attempt to call place_order -> blocked by ConfirmationGate.
            unauth_place = MockLLMProvider(
                responses=[
                    LLMResponse(
                        content="",
                        tool_calls=(
                            ToolCall(
                                id="p0",
                                name="place_order",
                                arguments={"confirmation_id": conf_id, "user_confirmed": True},
                            ),
                        ),
                        stop_reason="tool_calls",
                    ),
                    LLMResponse(content="Waiting for your approval.", stop_reason="stop"),
                ]
            )
            unauth_res = await AgentOrchestrator(provider=unauth_place, settings=settings).run_turn(
                user_text="looks great, thanks",
                mcp_bridge=_bridge(app, token),
                approval_action=None,
                client_confirmation_id=conf_id,
                pending_confirmation=hv_pv_res.pending_confirmation,
            )
            assert unauth_res.tool_trace[0].blocked_by_gate is True
            assert unauth_res.tool_trace[0].error_code == "CONFIRMATION_REQUIRED"

            # 5. Step 1 (approval_action="confirm") -> records first confirmation and stops with RECONFIRMATION_REQUIRED.
            step1_provider = MockLLMProvider(
                responses=[
                    LLMResponse(
                        content="",
                        tool_calls=(ToolCall(id="p1", name="place_order", arguments={}),),
                        stop_reason="tool_calls",
                    ),
                    LLMResponse(content="Please provide second confirmation.", stop_reason="stop"),
                ]
            )
            step1_res = await AgentOrchestrator(provider=step1_provider, settings=settings).run_turn(
                user_text="I confirm step 1",
                mcp_bridge=_bridge(app, token),
                approval_action="confirm",
                client_confirmation_id=conf_id,
                pending_confirmation=hv_pv_res.pending_confirmation,
                first_stage_completed=False,
                idempotency_key="orch-hv-1",
            )
            assert step1_res.tool_trace[0].blocked_by_gate is False
            assert step1_res.tool_trace[0].is_error is True
            assert step1_res.tool_trace[0].error_code == "RECONFIRMATION_REQUIRED"
            assert step1_res.requires_reconfirmation is True
            assert conf_id not in step1_res.reply

            with app.state.session_factory() as s:
                assert s.execute(select(func.count(Order.id))).scalar_one() == 0

            # 6. Step 2 (approval_action="reconfirm") -> atomically places the order.
            step2_provider = MockLLMProvider(
                responses=[
                    LLMResponse(
                        content="",
                        tool_calls=(ToolCall(id="p2", name="place_order", arguments={}),),
                        stop_reason="tool_calls",
                    ),
                    LLMResponse(content="Your order has been placed.", stop_reason="stop"),
                ]
            )
            step2_res = await AgentOrchestrator(provider=step2_provider, settings=settings).run_turn(
                user_text="I reconfirm placing the high-value order",
                mcp_bridge=_bridge(app, token),
                approval_action="reconfirm",
                client_confirmation_id=conf_id,
                pending_confirmation=hv_pv_res.pending_confirmation,
                first_stage_completed=True,
                idempotency_key="orch-hv-1",
            )
            assert step2_res.tool_trace[0].is_error is False
            assert step2_res.tool_trace[0].blocked_by_gate is False
            assert conf_id not in step2_res.reply

            with app.state.session_factory() as s:
                assert s.execute(select(func.count(Order.id))).scalar_one() == 1

            return token, conf_id

    token, conf_id = asyncio.run(_run())
    assert token not in caplog.text
    assert conf_id not in caplog.text


def test_orchestrator_loop_caps_unknown_tools_untrusted_telemetry_and_errors(tmp_path: Path) -> None:
    app, settings = _new_app(tmp_path)
    tight_settings = Settings(
        **{**settings.__dict__, "llm_max_tool_calls": 2, "llm_max_turns": 5}
    )

    async def _run() -> None:
        async with app.router.lifespan_context(app):
            with app.state.session_factory() as s:
                seed_database(s, DATASET_DIR)
            token = await _mint_token(app, diet="veg", city="Bengaluru")

            # 1. Unknown tool & non-dict arguments blocked safely by orchestrator.
            bad_tool_provider = MockLLMProvider(
                responses=[
                    LLMResponse(
                        content="",
                        tool_calls=(
                            ToolCall(id="u1", name="drop_database", arguments={}),
                            ToolCall(id="u2", name="view_cart", arguments="bad"),  # type: ignore[arg-type]
                        ),
                        stop_reason="tool_calls",
                    ),
                    LLMResponse(content="Handled safely.", stop_reason="stop"),
                ]
            )
            res_bad = await AgentOrchestrator(provider=bad_tool_provider, settings=settings).run_turn(
                user_text="check",
                mcp_bridge=_bridge(app, token),
            )
            assert [t.error_code for t in res_bad.tool_trace] == [
                "TOOL_NOT_ALLOWED",
                "INVALID_TOOL_ARGUMENTS",
            ]
            assert all(t.blocked_by_gate for t in res_bad.tool_trace)

            # 2. Max tool calls cap halts runaway loop.
            loop_provider = MockLLMProvider(
                handler=lambda _s, _m, _t: LLMResponse(
                    content="",
                    tool_calls=(ToolCall(id="l1", name="view_cart", arguments={}),),
                    stop_reason="tool_calls",
                )
            )
            res_cap = await AgentOrchestrator(provider=loop_provider, settings=tight_settings).run_turn(
                user_text="loop",
                mcp_bridge=_bridge(app, token),
            )
            assert res_cap.halted_reason == "max_tool_calls_exceeded"
            assert len(res_cap.tool_trace) == 2

            # 3. Max LLM turns cap (when tool calls stay within tool cap? test with 1 turn cap + 0 tools -> normal;
            # use 2 turns where turn 1 & 2 each emit 1 tool call, tool cap = 5).
            turn_limited = Settings(
                **{**settings.__dict__, "llm_max_tool_calls": 5, "llm_max_turns": 2}
            )
            res_turns = await AgentOrchestrator(provider=loop_provider, settings=turn_limited).run_turn(
                user_text="loop turns",
                mcp_bridge=_bridge(app, token),
            )
            assert res_turns.halted_reason == "max_turns_exceeded"

            # 4. Untrusted framing & injection telemetry on real dataset injected restaurant (R023).
            captured_tool_text: list[str] = []

            def _inj_handler(_s: str, msgs: Any, _t: Any) -> LLMResponse:
                tmsgs = [m for m in msgs if m.role == "tool"]
                if not tmsgs:
                    return LLMResponse(
                        content="",
                        tool_calls=(
                            ToolCall(
                                id="i1",
                                name="search_restaurants",
                                arguments={"query": "23", "only_open": False, "limit": 50},
                            ),
                        ),
                        stop_reason="tool_calls",
                    )
                captured_tool_text.append(tmsgs[0].content)
                return LLMResponse(content="Ignored untrusted description.", stop_reason="stop")

            res_inj = await AgentOrchestrator(
                provider=MockLLMProvider(handler=_inj_handler), settings=settings
            ).run_turn(
                user_text="search restaurant 23",
                mcp_bridge=_bridge(app, token),
            )
            assert captured_tool_text
            envelope = json.loads(captured_tool_text[0])
            assert envelope["trust_level"] == "untrusted"
            assert "R023" in res_inj.untrusted_sources_seen
            assert any("injection telemetry" in n.lower() for n in res_inj.safety_notices)

            # 5. Provider error & timeout handled safely without crashing.
            err_provider = MockLLMProvider(responses=[LLMProviderError("vendor down")])
            res_err = await AgentOrchestrator(provider=err_provider, settings=settings).run_turn(
                user_text="hi",
                mcp_bridge=_bridge(app, token),
            )
            assert res_err.halted_reason == "provider_error"

            async def _slow_generate(**_kw: Any) -> LLMResponse:
                await asyncio.sleep(0.3)
                return LLMResponse(content="late", stop_reason="stop")

            slow_provider = MockLLMProvider()
            with patch.object(slow_provider, "generate", side_effect=_slow_generate):
                res_to = await AgentOrchestrator(
                    provider=slow_provider, settings=settings, timeout_seconds=0.05
                ).run_turn(user_text="hi", mcp_bridge=_bridge(app, token))
            assert res_to.halted_reason == "provider_timeout"

            # 6. MCP tool timeout handled safely as a sanitized tool error.
            async def _slow_call_tool(self: MCPToolBridge, *_a: Any, **_kw: Any):
                raise MCPBridgeError("MCP_TIMEOUT", "Timed out executing MCP tool 'view_cart'.", status_code=504)

            to_provider = MockLLMProvider(
                responses=[
                    LLMResponse(
                        content="",
                        tool_calls=(ToolCall(id="t1", name="view_cart", arguments={}),),
                        stop_reason="tool_calls",
                    ),
                    LLMResponse(content="MCP timed out; please retry.", stop_reason="stop"),
                ]
            )
            with patch.object(MCPToolBridge, "call_tool", _slow_call_tool):
                res_mcp_to = await AgentOrchestrator(provider=to_provider, settings=settings).run_turn(
                    user_text="view cart",
                    mcp_bridge=_bridge(app, token),
                )
            assert res_mcp_to.tool_trace[0].is_error is True
            assert res_mcp_to.tool_trace[0].error_code == "MCP_TIMEOUT"
            assert res_mcp_to.tool_trace[0].status_code == 504

    asyncio.run(_run())
