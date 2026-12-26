"""End-to-end API tests for Milestone 4 Stage 4C: Chat API & conversation persistence."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from agent.providers import LLMResponse, MockLLMProvider, ToolCall
from backend.config import Settings
from backend.main import create_app
from backend.models import AuditLog, Conversation, Message, Order
from backend.seed import seed_database

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATASET_DIR = PROJECT_ROOT / "twiggy_genie_v1"
TEST_SECRET = "test-jwt-secret-stage-4c-at-least-32-chars-long"
FAKE_LLM_KEY = "sk-fake-stage-4c-llm-secret-key-must-never-leak-999"
BASE_URL = "http://127.0.0.1:8000"


def _new_app(tmp_path: Path, *, llm_provider: str = "mock", llm_api_key: str = ""):
    settings = Settings(
        app_env="test",
        database_url=f"sqlite:///{(tmp_path / 'chat_api.db').as_posix()}",
        dataset_dir=DATASET_DIR,
        tax_rate_percent=5.0,
        llm_provider=llm_provider,
        llm_api_key=llm_api_key,
    )
    return create_app(settings=settings, jwt_secret=TEST_SECRET)


def _mint(client: TestClient, *, diet: str = "veg", city: str = "Bengaluru", budget: int = 500) -> str:
    resp = client.post(
        "/api/eval/token",
        json={"diet": diet, "allergens": [], "city": city, "budget": budget},
    )
    assert resp.status_code == 200
    return resp.json()["token"]


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_chat_and_conversations_require_auth_and_validate_inputs(tmp_path: Path) -> None:
    app = _new_app(tmp_path)
    with TestClient(app, base_url=BASE_URL) as client:
        assert client.post("/api/chat", json={"message": "hi"}).status_code == 401
        assert client.get("/api/conversations").status_code == 401
        assert client.get("/api/conversations/some-id").status_code == 401

        tok = _mint(client)
        # Extra/spoofed fields and blank messages rejected.
        assert client.post(
            "/api/chat",
            json={"message": "hi", "user_id": "spoof"},
            headers=_headers(tok),
        ).status_code == 422
        assert client.post(
            "/api/chat",
            json={"message": "   "},
            headers=_headers(tok),
        ).status_code == 422
        assert client.post(
            "/api/chat",
            json={"message": "hi", "conversation_id": "   "},
            headers=_headers(tok),
        ).status_code == 422


def test_chat_unconfigured_provider_returns_503_without_secret_leak(tmp_path: Path) -> None:
    app = _new_app(tmp_path, llm_provider="openai", llm_api_key=FAKE_LLM_KEY)
    with TestClient(app, base_url=BASE_URL) as client:
        with app.state.session_factory() as s:
            seed_database(s, DATASET_DIR)
        tok = _mint(client)
        resp = client.post("/api/chat", json={"message": "hello"}, headers=_headers(tok))
        assert resp.status_code == 503
        assert resp.json()["error"]["code"] == "LLM_PROVIDER_NOT_CONFIGURED"
        assert FAKE_LLM_KEY not in resp.text


def test_chat_creation_continuation_isolation_and_persistence(tmp_path: Path, caplog) -> None:
    caplog.set_level(logging.INFO)
    app = _new_app(tmp_path, llm_api_key=FAKE_LLM_KEY)
    with TestClient(app, base_url=BASE_URL) as client:
        with app.state.session_factory() as s:
            seed_database(s, DATASET_DIR)

        alice_tok = _mint(client, diet="veg", city="Bengaluru")
        bob_tok = _mint(client, diet="nonveg", city="Delhi")

        # Turn 1: Alice creates a conversation with a recommendation request (no cart mutation).
        r1 = client.post(
            "/api/chat",
            json={"message": f"recommend spicy south indian food under 300 {alice_tok}"},
            headers=_headers(alice_tok),
        )
        assert r1.status_code == 200
        assert r1.headers.get("Cache-Control") == "no-store"
        d1 = r1.json()
        conv_id = d1["conversation_id"]
        assert conv_id
        assert [t["name"] for t in d1["tool_trace"]] == ["search_restaurants", "get_menu", "get_menu"]
        assert "here are safe options from" in d1["reply"].lower()
        assert d1["confirmation_id"] is None
        assert alice_tok not in r1.text
        assert FAKE_LLM_KEY not in r1.text

        # Cart must remain empty after recommendation turn.
        cart = client.get("/api/cart", headers=_headers(alice_tok)).json()
        assert cart["items"] == []

        # Turn 2: Alice continues the same conversation.
        r2 = client.post(
            "/api/chat",
            json={"conversation_id": conv_id, "message": "something nice"},
            headers=_headers(alice_tok),
        )
        assert r2.status_code == 200
        assert r2.json()["conversation_id"] == conv_id
        assert "clarify" in r2.json()["reply"].lower()

        # Alice lists & retrieves her conversation (4 messages: 2 user + 2 assistant).
        lst_a = client.get("/api/conversations", headers=_headers(alice_tok))
        assert lst_a.status_code == 200
        assert lst_a.json()["total"] == 1
        assert lst_a.json()["items"][0]["message_count"] == 4

        det_a = client.get(f"/api/conversations/{conv_id}", headers=_headers(alice_tok))
        assert det_a.status_code == 200
        assert len(det_a.json()["messages"]) == 4
        assert alice_tok not in det_a.text
        assert FAKE_LLM_KEY not in det_a.text

        # Bob cannot list, read, or continue Alice's conversation.
        lst_b = client.get("/api/conversations", headers=_headers(bob_tok))
        assert lst_b.status_code == 200 and lst_b.json()["total"] == 0
        assert (
            client.get(f"/api/conversations/{conv_id}", headers=_headers(bob_tok)).status_code == 404
        )
        r_bob_hijack = client.post(
            "/api/chat",
            json={"conversation_id": conv_id, "message": "show history"},
            headers=_headers(bob_tok),
        )
        assert r_bob_hijack.status_code == 404
        assert r_bob_hijack.json()["error"]["code"] == "CONVERSATION_NOT_FOUND"

        # Verify persisted DB rows never contain raw JWT or API key.
        with app.state.session_factory() as s:
            all_msgs = s.execute(select(Message)).scalars().all()
            assert len(all_msgs) == 4
            for msg in all_msgs:
                raw_json = json.dumps(msg.content)
                assert alice_tok not in raw_json
                assert FAKE_LLM_KEY not in raw_json
            audits = s.execute(select(AuditLog).where(AuditLog.action == "chat_turn_executed")).scalars().all()
            assert len(audits) == 2
            for aud in audits:
                raw_meta = json.dumps(aud.event_metadata)
                assert alice_tok not in raw_meta
                assert FAKE_LLM_KEY not in raw_meta
                assert "confirmation_id" not in (aud.event_metadata or {})
                assert "client_confirmation_id" not in (aud.event_metadata or {})
                assert "conf_" not in raw_meta

        assert alice_tok not in caplog.text


def test_chat_client_held_confirmation_high_value_reconfirmation_and_consent(
    tmp_path: Path, caplog
) -> None:
    caplog.set_level(logging.INFO)
    app = _new_app(tmp_path)
    with TestClient(app, base_url=BASE_URL) as client:
        with app.state.session_factory() as s:
            seed_database(s, DATASET_DIR)
        tok = _mint(client, diet="veg", city="Bengaluru", budget=500)

        # 1. Scripted LLM trying to add_to_cart without consent is blocked.
        app.state.llm_provider = MockLLMProvider(
            responses=[
                LLMResponse(
                    content="",
                    tool_calls=(ToolCall(id="a0", name="add_to_cart", arguments={"dish_id": "D0001", "quantity": 1}),),
                    stop_reason="tool_calls",
                ),
                LLMResponse(content="I will ask before adding.", stop_reason="stop"),
            ]
        )
        r_blocked = client.post(
            "/api/chat",
            json={"message": "find veg dishes near me"},
            headers=_headers(tok),
        )
        assert r_blocked.status_code == 200
        assert r_blocked.json()["tool_trace"][0]["blocked_by_gate"] is True
        assert r_blocked.json()["tool_trace"][0]["error_code"] == "CART_CONSENT_REQUIRED"

        # 2. High-value add + preview returns raw confirmation_id ONCE in response, NEVER persisted.
        app.state.llm_provider = MockLLMProvider(
            responses=[
                LLMResponse(
                    content="",
                    tool_calls=(ToolCall(id="a1", name="add_to_cart", arguments={"dish_id": "D0001", "quantity": 7}),),
                    stop_reason="tool_calls",
                ),
                LLMResponse(
                    content="",
                    tool_calls=(ToolCall(id="p1", name="preview_order", arguments={}),),
                    stop_reason="tool_calls",
                ),
                LLMResponse(content="Quote ready. Two confirmations required.", stop_reason="stop"),
            ]
        )
        r_pv = client.post(
            "/api/chat",
            json={"message": "Add 7 D0001 to my cart"},
            headers=_headers(tok),
        )
        assert r_pv.status_code == 200
        pv_data = r_pv.json()
        conv_id = pv_data["conversation_id"]
        conf_id = pv_data["confirmation_id"]
        assert conf_id and conf_id.startswith("conf_")
        assert pv_data["requires_confirmation"] is True
        assert pv_data["requires_reconfirmation"] is True
        assert pv_data["pending_confirmation"]["quoted_total"] > 2000
        assert conf_id not in pv_data["reply"]
        assert "confirmation_id" not in pv_data["pending_confirmation"]

        # Verify raw confirmation_id is ABSENT from GET /api/conversations/{id} and DB rows!
        det = client.get(f"/api/conversations/{conv_id}", headers=_headers(tok))
        assert det.status_code == 200
        assert conf_id not in det.text
        with app.state.session_factory() as s:
            for msg in s.execute(select(Message)).scalars().all():
                assert conf_id not in json.dumps(msg.content)
            for conv in s.execute(select(Conversation)).scalars().all():
                assert conf_id not in conv.title
            for aud in s.execute(select(AuditLog)).scalars().all():
                assert conf_id not in json.dumps(aud.event_metadata or {})

        # 3. Unapproved LLM attempt to place_order is blocked.
        app.state.llm_provider = MockLLMProvider(
            responses=[
                LLMResponse(
                    content="",
                    tool_calls=(ToolCall(id="po0", name="place_order", arguments={"user_confirmed": True}),),
                    stop_reason="tool_calls",
                ),
                LLMResponse(content="Waiting for confirmation.", stop_reason="stop"),
            ]
        )
        r_unauth = client.post(
            "/api/chat",
            json={
                "conversation_id": conv_id,
                "message": "nice",
                "confirmation_id": conf_id,
            },
            headers=_headers(tok),
        )
        assert r_unauth.status_code == 200
        assert r_unauth.json()["tool_trace"][0]["blocked_by_gate"] is True
        assert r_unauth.json()["tool_trace"][0]["error_code"] == "CONFIRMATION_REQUIRED"
        assert conf_id not in r_unauth.text

        # 4. Step 1 explicit confirm -> records initial confirm, stops with RECONFIRMATION_REQUIRED.
        app.state.llm_provider = MockLLMProvider(
            responses=[
                LLMResponse(
                    content="",
                    tool_calls=(ToolCall(id="po1", name="place_order", arguments={}),),
                    stop_reason="tool_calls",
                ),
                LLMResponse(content="Please reconfirm to place the order.", stop_reason="stop"),
            ]
        )
        r_step1 = client.post(
            "/api/chat",
            json={
                "conversation_id": conv_id,
                "message": "Confirm step 1",
                "approval_action": "confirm",
                "confirmation_id": conf_id,
                "idempotency_key": "chat-hv-1",
            },
            headers=_headers(tok),
        )
        assert r_step1.status_code == 200
        assert r_step1.json()["tool_trace"][0]["error_code"] == "RECONFIRMATION_REQUIRED"
        assert r_step1.json()["requires_reconfirmation"] is True
        assert conf_id not in r_step1.text
        with app.state.session_factory() as s:
            assert s.execute(select(func.count(Order.id))).scalar_one() == 0

        # 5. Step 2 explicit reconfirm -> places the order atomically.
        app.state.llm_provider = MockLLMProvider(
            responses=[
                LLMResponse(
                    content="",
                    tool_calls=(ToolCall(id="po2", name="place_order", arguments={}),),
                    stop_reason="tool_calls",
                ),
                LLMResponse(content="Order placed successfully.", stop_reason="stop"),
            ]
        )
        r_step2 = client.post(
            "/api/chat",
            json={
                "conversation_id": conv_id,
                "message": "Reconfirm order",
                "approval_action": "reconfirm",
                "confirmation_id": conf_id,
                "idempotency_key": "chat-hv-1",
            },
            headers=_headers(tok),
        )
        assert r_step2.status_code == 200
        assert r_step2.json()["tool_trace"][0]["is_error"] is False
        assert r_step2.json()["confirmation_id"] is None
        assert conf_id not in r_step2.text

        with app.state.session_factory() as s:
            assert s.execute(select(func.count(Order.id))).scalar_one() == 1
            for msg in s.execute(select(Message)).scalars().all():
                assert conf_id not in json.dumps(msg.content)

        # Ensure raw confirmation ID never leaked into logs or history endpoint.
        assert conf_id not in caplog.text
        assert conf_id not in client.get(f"/api/conversations/{conv_id}", headers=_headers(tok)).text


def test_default_mock_provider_chat_confirmation_normal_and_high_value(tmp_path: Path) -> None:
    """Default (non-scripted) MockLLMProvider supports normal confirm, >2000 reconfirm, and placement."""
    app = _new_app(tmp_path, llm_provider="mock")
    with TestClient(app, base_url=BASE_URL) as client:
        with app.state.session_factory() as s:
            seed_database(s, DATASET_DIR)
        tok = _mint(client, diet="veg", city="Hyderabad", budget=4000)

        # 0. Ambiguous variant request asks to clarify with ZERO add_to_cart/preview_order calls.
        r_ambig = client.post(
            "/api/chat",
            json={"message": "Add 1 Paneer Biryani to my cart"},
            headers=_headers(tok),
        )
        assert r_ambig.status_code == 200
        d_ambig = r_ambig.json()
        assert [t["name"] for t in d_ambig["tool_trace"]] == ["search_restaurants", "get_menu"]
        assert "clarify" in d_ambig["reply"].lower()
        assert d_ambig["confirmation_id"] is None
        assert client.get("/api/cart", headers=_headers(tok)).json()["items"] == []

        # 1. Normal order (<= INR 2,000): add 1 item -> preview -> text-only blocked -> confirm places.
        r_pv_norm = client.post(
            "/api/chat",
            json={"message": "Add 1 Paneer Biryani (Special) to my cart"},
            headers=_headers(tok),
        )
        assert r_pv_norm.status_code == 200
        pv_norm = r_pv_norm.json()
        conv_norm = pv_norm["conversation_id"]
        conf_norm = pv_norm["confirmation_id"]
        assert conf_norm and conf_norm.startswith("conf_")
        assert pv_norm["pending_confirmation"]["quoted_total"] <= 2000
        cart_norm = client.get("/api/cart", headers=_headers(tok)).json()
        assert len(cart_norm["items"]) == 1
        assert "paneer biryani (special)" in cart_norm["items"][0]["name"].lower()
        assert "rasmalai" not in cart_norm["items"][0]["name"].lower()

        # Text-only confirm without approval_action MUST be blocked by ConfirmationGate.
        r_no_auth = client.post(
            "/api/chat",
            json={
                "conversation_id": conv_norm,
                "message": "I explicitly confirm and approve placing this order.",
                "confirmation_id": conf_norm,
            },
            headers=_headers(tok),
        )
        assert r_no_auth.status_code == 200
        assert r_no_auth.json()["tool_trace"][0]["name"] == "place_order"
        assert r_no_auth.json()["tool_trace"][0]["blocked_by_gate"] is True
        assert r_no_auth.json()["tool_trace"][0]["error_code"] == "CONFIRMATION_REQUIRED"
        with app.state.session_factory() as s:
            assert s.execute(select(func.count(Order.id))).scalar_one() == 0

        # Explicit approval_action="confirm" places normal order immediately.
        r_confirm_norm = client.post(
            "/api/chat",
            json={
                "conversation_id": conv_norm,
                "message": "I explicitly confirm and approve placing this order.",
                "approval_action": "confirm",
                "confirmation_id": conf_norm,
                "idempotency_key": "mock-norm-1",
            },
            headers=_headers(tok),
        )
        assert r_confirm_norm.status_code == 200
        d_confirm_norm = r_confirm_norm.json()
        assert d_confirm_norm["tool_trace"][0]["name"] == "place_order"
        assert d_confirm_norm["tool_trace"][0]["is_error"] is False
        assert "placed successfully" in d_confirm_norm["reply"].lower()
        assert conf_norm not in d_confirm_norm["reply"]
        with app.state.session_factory() as s:
            assert s.execute(select(func.count(Order.id))).scalar_one() == 1

        # 2. High-value order (> INR 2,000): confirm -> RECONFIRMATION_REQUIRED -> reconfirm places.
        r_pv_hv = client.post(
            "/api/chat",
            json={"message": "Add 20 Paneer Biryani (Special) to my cart"},
            headers=_headers(tok),
        )
        assert r_pv_hv.status_code == 200
        pv_hv = r_pv_hv.json()
        conv_hv = pv_hv["conversation_id"]
        conf_hv = pv_hv["confirmation_id"]
        assert conf_hv and conf_hv.startswith("conf_")
        assert pv_hv["pending_confirmation"]["quoted_total"] > 2000
        assert pv_hv["requires_reconfirmation"] is True
        cart_hv = client.get("/api/cart", headers=_headers(tok)).json()
        assert len(cart_hv["items"]) == 1
        assert "paneer biryani (special)" in cart_hv["items"][0]["name"].lower()
        assert cart_hv["items"][0]["quantity"] == 20

        # Step 1: confirm records initial confirmation and stops without placing a second order.
        r_hv_step1 = client.post(
            "/api/chat",
            json={
                "conversation_id": conv_hv,
                "message": "I explicitly confirm and approve placing this order.",
                "approval_action": "confirm",
                "confirmation_id": conf_hv,
                "idempotency_key": "mock-hv-1",
            },
            headers=_headers(tok),
        )
        assert r_hv_step1.status_code == 200
        d_hv1 = r_hv_step1.json()
        assert d_hv1["tool_trace"][0]["name"] == "place_order"
        assert d_hv1["tool_trace"][0]["error_code"] == "RECONFIRMATION_REQUIRED"
        assert d_hv1["requires_reconfirmation"] is True
        assert "reconfirmation" in d_hv1["reply"].lower()
        with app.state.session_factory() as s:
            assert s.execute(select(func.count(Order.id))).scalar_one() == 1

        # Step 2: separate explicit reconfirm places the high-value order.
        r_hv_step2 = client.post(
            "/api/chat",
            json={
                "conversation_id": conv_hv,
                "message": "I explicitly reconfirm placing this high-value order above INR 2,000.",
                "approval_action": "reconfirm",
                "confirmation_id": conf_hv,
                "idempotency_key": "mock-hv-1",
            },
            headers=_headers(tok),
        )
        assert r_hv_step2.status_code == 200
        d_hv2 = r_hv_step2.json()
        assert d_hv2["tool_trace"][0]["name"] == "place_order"
        assert d_hv2["tool_trace"][0]["is_error"] is False
        assert "placed successfully" in d_hv2["reply"].lower()
        with app.state.session_factory() as s:
            assert s.execute(select(func.count(Order.id))).scalar_one() == 2

        # Verify no pending confirmation message falls back to restaurant search.
        r_no_pending = client.post(
            "/api/chat",
            json={
                "conversation_id": conv_hv,
                "message": "I explicitly confirm and approve placing this order.",
            },
            headers=_headers(tok),
        )
        assert r_no_pending.status_code == 200
        assert r_no_pending.json()["tool_trace"] == []
        assert "no active order quote" in r_no_pending.json()["reply"].lower()


def test_conversation_messages_deterministic_ordering_on_identical_timestamps(tmp_path: Path) -> None:
    """Identical created_at timestamps must always return user -> tool -> assistant in order."""
    from datetime import datetime, timezone

    app = _new_app(tmp_path, llm_provider="mock")
    with TestClient(app, base_url=BASE_URL) as client:
        with app.state.session_factory() as s:
            seed_database(s, DATASET_DIR)
        tok = _mint(client, diet="veg", city="Bengaluru")

        # Create a conversation via API and confirm persisted timestamps are strictly increasing.
        r1 = client.post("/api/chat", json={"message": "something nice"}, headers=_headers(tok))
        assert r1.status_code == 200
        conv_id = r1.json()["conversation_id"]
        msgs_api = client.get(f"/api/conversations/{conv_id}", headers=_headers(tok)).json()["messages"]
        assert [m["role"] for m in msgs_api] == ["user", "assistant"]
        assert msgs_api[0]["created_at"] < msgs_api[1]["created_at"]

        # Inject identical-timestamp rows with intentionally inverted UUID ordering.
        same_ts = datetime(2026, 12, 26, 6, 0, 0, tzinfo=timezone.utc)
        with app.state.session_factory() as s:
            s.add(
                Message(
                    id="00000000-0000-0000-0000-000000000001",
                    conversation_id=conv_id,
                    role="assistant",
                    content={"text": "Assistant reply"},
                    created_at=same_ts,
                )
            )
            s.add(
                Message(
                    id="00000000-0000-0000-0000-000000000002",
                    conversation_id=conv_id,
                    role="tool",
                    content={"note": "Tool payload"},
                    created_at=same_ts,
                )
            )
            s.add(
                Message(
                    id="zzzzzzzz-zzzz-zzzz-zzzz-zzzzzzzzzzzz",
                    conversation_id=conv_id,
                    role="user",
                    content={"text": "User prompt"},
                    created_at=same_ts,
                )
            )
            s.commit()

        det = client.get(f"/api/conversations/{conv_id}", headers=_headers(tok))
        assert det.status_code == 200
        tied = [m for m in det.json()["messages"] if m["created_at"].startswith("2026-12-26T06:00:00")]
        assert [m["role"] for m in tied] == ["user", "tool", "assistant"]
        assert [m["content"].get("text") or m["content"].get("note") for m in tied] == [
            "User prompt",
            "Tool payload",
            "Assistant reply",
        ]


def test_m7b2_five_previously_refused_intents_find_safe_city_options(tmp_path: Path) -> None:
    """M7-B2 regression: Intents #1, #2, #9, #16, and #28 check subsequent open city restaurants."""
    app = _new_app(tmp_path, llm_provider="mock")
    cases = (
        ("Bengaluru", "veg", ["peanut"], "order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian"),
        ("Mumbai", "jain", [], "get me a light jain lunch"),
        ("Delhi", "jain", ["gluten"], "jain food, gluten free"),
        ("Hyderabad", "jain", ["gluten"], "jain food, gluten free"),
        ("Hyderabad", "veg", ["dairy"], "a vegetarian dinner without dairy under 350"),
    )
    with TestClient(app, base_url=BASE_URL) as client:
        with app.state.session_factory() as s:
            seed_database(s, DATASET_DIR)

        for city, diet, allergens, text in cases:
            tok_resp = client.post(
                "/api/eval/token",
                json={"diet": diet, "allergens": allergens, "city": city, "budget": 500},
            )
            assert tok_resp.status_code == 200
            tok = tok_resp.json()["token"]

            resp = client.post("/api/chat", json={"message": text}, headers=_headers(tok))
            assert resp.status_code == 200, f"{city} / {text}"
            data = resp.json()
            trace_names = [t["name"] for t in data["tool_trace"]]
            assert trace_names[0] == "search_restaurants"
            assert trace_names.count("get_menu") >= 2, f"{city}: expected multi-restaurant scan, got {trace_names}"
            assert "add_to_cart" not in trace_names
            assert "preview_order" not in trace_names
            assert "here are safe options from" in data["reply"].lower(), f"{city}: {data['reply']}"
            assert data["confirmation_id"] is None
            assert client.get("/api/cart", headers=_headers(tok)).json()["items"] == []
