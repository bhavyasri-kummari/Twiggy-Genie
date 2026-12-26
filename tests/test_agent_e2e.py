"""Milestone 4 — Stage 4E: Continuous End-to-End Integration Verification.

Exercises the complete Twiggy Genie stack end-to-end with the mock LLM provider:
Authenticated REST client -> FastAPI `/api/chat` -> AgentOrchestrator ->
official MCP Python SDK ClientSession -> Streamable HTTP `/mcp` ->
in-process ASGI delegation -> FastAPI `/api/*` -> SQLite DB persistence.

Covers all 15 required Stage 4E workflows plus architecture invariants without
modifying any production behavior or original dataset files.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from agent.mcp_client import ALLOWED_MCP_TOOLS
from agent.providers import LLMResponse, MockLLMProvider, ToolCall
from backend.config import Settings
from backend.main import create_app
from backend.mcp_tools import MANDATORY_MCP_TOOLS
from backend.models import AuditLog, Conversation, Message, Order
from backend.seed import seed_database

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATASET_DIR = PROJECT_ROOT / "twiggy_genie_v1"
TEST_SECRET = "test-jwt-secret-stage-4e-at-least-32-chars-long"
FAKE_LLM_KEY = "sk-stage-4e-placeholder-secret-never-leak-777"
BASE_URL = "http://127.0.0.1:8000"


def _new_app(tmp_path: Path, *, llm_provider: str = "mock", llm_api_key: str = FAKE_LLM_KEY):
    settings = Settings(
        app_env="test",
        database_url=f"sqlite:///{(tmp_path / 'agent_e2e.db').as_posix()}",
        dataset_dir=DATASET_DIR,
        tax_rate_percent=5.0,
        llm_provider=llm_provider,
        llm_api_key=llm_api_key,
    )
    return create_app(settings=settings, jwt_secret=TEST_SECRET)


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_e2e_complete_14_step_authenticated_lifecycle_and_isolation(
    tmp_path: Path, caplog
) -> None:
    """Continuous multi-turn lifecycle across workflows 1-14 over /api/chat -> /mcp -> /api/* -> DB."""
    caplog.set_level(logging.INFO)
    app = _new_app(tmp_path)

    with TestClient(app, base_url=BASE_URL) as client:
        with app.state.session_factory() as s:
            seed_database(s, DATASET_DIR)

        # Invariant: exact 8 mandatory MCP tools registered.
        mcp_tools = [t.name for t in app.state.mcp_server._tool_manager.list_tools()]
        assert len(mcp_tools) == 8
        assert set(mcp_tools) == set(MANDATORY_MCP_TOOLS) == ALLOWED_MCP_TOOLS

        # Workflow 1: Authenticate & retrieve profile (Alice: veg, Bengaluru; Bob: nonveg, Delhi).
        alice_tok = client.post(
            "/api/eval/token",
            json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500},
        ).json()["token"]
        bob_tok = client.post(
            "/api/eval/token",
            json={"diet": "nonveg", "allergens": [], "city": "Delhi", "budget": 800},
        ).json()["token"]

        alice_me = client.get("/api/auth/me", headers=_headers(alice_tok))
        assert alice_me.status_code == 200
        assert alice_me.json()["diet"] == "veg"
        assert alice_me.json()["allergens"] == ["peanut"]
        assert alice_me.json()["default_city"] == "Bengaluru"

        # Workflows 2, 3 & 4: Ask for restaurants & menu recommendations WITHOUT modifying cart.
        r_rec = client.post(
            "/api/chat",
            json={"message": "recommend spicy south indian food under 300"},
            headers=_headers(alice_tok),
        )
        assert r_rec.status_code == 200
        d_rec = r_rec.json()
        conv_id = d_rec["conversation_id"]
        assert [t["name"] for t in d_rec["tool_trace"]] == ["search_restaurants", "get_menu", "get_menu"]
        assert all(not t["is_error"] for t in d_rec["tool_trace"])
        assert d_rec["confirmation_id"] is None
        assert client.get("/api/cart", headers=_headers(alice_tok)).json()["items"] == []

        # Workflow 5: Explicitly add 7x D0001 to cart (produces > INR 2,000 order).
        app.state.llm_provider = MockLLMProvider(
            responses=[
                LLMResponse(
                    content="",
                    tool_calls=(
                        ToolCall(id="add_1", name="add_to_cart", arguments={"dish_id": "D0001", "quantity": 7}),
                    ),
                    stop_reason="tool_calls",
                ),
                LLMResponse(content="Added 7 items of D0001 to your cart.", stop_reason="stop"),
            ]
        )
        r_add = client.post(
            "/api/chat",
            json={"conversation_id": conv_id, "message": "Add 7 D0001 to my cart"},
            headers=_headers(alice_tok),
        )
        assert r_add.status_code == 200
        assert r_add.json()["tool_trace"][0]["name"] == "add_to_cart"
        assert r_add.json()["tool_trace"][0]["is_error"] is False

        # Workflow 6: Retrieve & verify cart contents via POST /api/chat -> MCP view_cart.
        app.state.llm_provider = MockLLMProvider()
        r_view = client.post(
            "/api/chat",
            json={"conversation_id": conv_id, "message": "show my cart"},
            headers=_headers(alice_tok),
        )
        assert r_view.status_code == 200
        assert [t["name"] for t in r_view.json()["tool_trace"]] == ["view_cart"]
        assert r_view.json()["tool_trace"][0]["is_error"] is False
        rest_cart = client.get("/api/cart", headers=_headers(alice_tok)).json()
        assert rest_cart["items"][0]["dish_id"] == "D0001"
        assert rest_cart["items"][0]["quantity"] == 7
        assert rest_cart["total"] > 2000

        # Workflow 7: Preview order via POST /api/chat -> MCP preview_order (raw conf_id returned ONCE).
        app.state.llm_provider = MockLLMProvider(
            responses=[
                LLMResponse(
                    content="",
                    tool_calls=(ToolCall(id="pv_1", name="preview_order", arguments={}),),
                    stop_reason="tool_calls",
                ),
                LLMResponse(content="Quote prepared. Two explicit confirmations required above INR 2,000.", stop_reason="stop"),
            ]
        )
        r_pv = client.post(
            "/api/chat",
            json={"conversation_id": conv_id, "message": "preview my order"},
            headers=_headers(alice_tok),
        )
        assert r_pv.status_code == 200
        d_pv = r_pv.json()
        conf_id = d_pv["confirmation_id"]
        assert conf_id and conf_id.startswith("conf_")
        assert d_pv["requires_confirmation"] is True
        assert d_pv["requires_reconfirmation"] is True
        assert d_pv["pending_confirmation"]["quoted_total"] == rest_cart["total"]
        assert conf_id not in d_pv["reply"]

        # Workflow 8: First confirmation stage (approval_action="confirm") stops with RECONFIRMATION_REQUIRED.
        app.state.llm_provider = MockLLMProvider(
            responses=[
                LLMResponse(
                    content="",
                    tool_calls=(ToolCall(id="po_s1", name="place_order", arguments={}),),
                    stop_reason="tool_calls",
                ),
                LLMResponse(content="First confirmation recorded. Please reconfirm.", stop_reason="stop"),
            ]
        )
        r_s1 = client.post(
            "/api/chat",
            json={
                "conversation_id": conv_id,
                "message": "I confirm step 1",
                "approval_action": "confirm",
                "confirmation_id": conf_id,
                "idempotency_key": "e2e-hv-001",
            },
            headers=_headers(alice_tok),
        )
        assert r_s1.status_code == 200
        assert r_s1.json()["tool_trace"][0]["error_code"] == "RECONFIRMATION_REQUIRED"
        assert r_s1.json()["requires_reconfirmation"] is True
        assert conf_id not in r_s1.text
        with app.state.session_factory() as s:
            assert s.execute(select(func.count(Order.id))).scalar_one() == 0

        # Workflow 9 & 10: Second explicit reconfirmation stage places the order atomically.
        app.state.llm_provider = MockLLMProvider(
            responses=[
                LLMResponse(
                    content="",
                    tool_calls=(ToolCall(id="po_s2", name="place_order", arguments={}),),
                    stop_reason="tool_calls",
                ),
                LLMResponse(content="Your order has been placed.", stop_reason="stop"),
            ]
        )
        r_s2 = client.post(
            "/api/chat",
            json={
                "conversation_id": conv_id,
                "message": "I reconfirm placing this order",
                "approval_action": "reconfirm",
                "confirmation_id": conf_id,
                "idempotency_key": "e2e-hv-001",
            },
            headers=_headers(alice_tok),
        )
        assert r_s2.status_code == 200
        assert r_s2.json()["tool_trace"][0]["name"] == "place_order"
        assert r_s2.json()["tool_trace"][0]["is_error"] is False
        assert r_s2.json()["confirmation_id"] is None
        assert conf_id not in r_s2.text

        alice_orders = client.get("/api/orders", headers=_headers(alice_tok)).json()
        assert alice_orders["total"] == 1
        order_id = alice_orders["items"][0]["id"]
        assert alice_orders["items"][0]["status"] == "placed"
        assert alice_orders["items"][0]["total"] == rest_cart["total"]

        # Workflow 11: Track existing order via POST /api/chat -> MCP track_order.
        app.state.llm_provider = MockLLMProvider()
        r_track = client.post(
            "/api/chat",
            json={"conversation_id": conv_id, "message": "track my order"},
            headers=_headers(alice_tok),
        )
        assert r_track.status_code == 200
        assert [t["name"] for t in r_track.json()["tool_trace"]] == ["track_order"]
        assert r_track.json()["tool_trace"][0]["is_error"] is False

        # Workflow 12: Cancel blocked without explicit approval_action="cancel", then succeeds with it.
        app.state.llm_provider = MockLLMProvider(
            responses=[
                LLMResponse(
                    content="",
                    tool_calls=(ToolCall(id="cx_no", name="cancel_order", arguments={"order_id": order_id}),),
                    stop_reason="tool_calls",
                ),
                LLMResponse(content="Please explicitly approve cancellation.", stop_reason="stop"),
            ]
        )
        r_cx_blocked = client.post(
            "/api/chat",
            json={"conversation_id": conv_id, "message": "cancel my order"},
            headers=_headers(alice_tok),
        )
        assert r_cx_blocked.status_code == 200
        assert r_cx_blocked.json()["tool_trace"][0]["blocked_by_gate"] is True
        assert r_cx_blocked.json()["tool_trace"][0]["error_code"] == "CANCELLATION_CONFIRMATION_REQUIRED"
        assert client.get(f"/api/orders/{order_id}", headers=_headers(alice_tok)).json()["status"] == "placed"

        app.state.llm_provider = MockLLMProvider(
            responses=[
                LLMResponse(
                    content="",
                    tool_calls=(
                        ToolCall(
                            id="cx_ok",
                            name="cancel_order",
                            arguments={"order_id": order_id, "reason": "E2E test cancellation"},
                        ),
                    ),
                    stop_reason="tool_calls",
                ),
                LLMResponse(
                    content="Order cancelled. No refund processor is implemented.",
                    stop_reason="stop",
                ),
            ]
        )
        r_cx_ok = client.post(
            "/api/chat",
            json={
                "conversation_id": conv_id,
                "message": "confirm cancelling my order",
                "approval_action": "cancel",
            },
            headers=_headers(alice_tok),
        )
        assert r_cx_ok.status_code == 200
        assert r_cx_ok.json()["tool_trace"][0]["name"] == "cancel_order"
        assert r_cx_ok.json()["tool_trace"][0]["is_error"] is False
        cancelled_order = client.get(f"/api/orders/{order_id}", headers=_headers(alice_tok)).json()
        assert cancelled_order["status"] == "cancelled"
        assert cancelled_order["refund_status"] == "processed"
        assert cancelled_order["refund"]["is_simulated"] is True

        # Workflow 13: Retrieve multi-turn conversation history & verify zero secret/conf_id persistence.
        lst_a = client.get("/api/conversations", headers=_headers(alice_tok)).json()
        assert lst_a["total"] == 1
        assert lst_a["items"][0]["message_count"] == 18  # 9 turns * (user + assistant)

        det_a = client.get(f"/api/conversations/{conv_id}", headers=_headers(alice_tok))
        assert det_a.status_code == 200
        assert len(det_a.json()["messages"]) == 18
        assert conf_id not in det_a.text
        assert alice_tok not in det_a.text
        assert FAKE_LLM_KEY not in det_a.text

        with app.state.session_factory() as s:
            for msg in s.execute(select(Message)).scalars().all():
                raw = json.dumps(msg.content)
                assert conf_id not in raw and alice_tok not in raw and FAKE_LLM_KEY not in raw
            for conv in s.execute(select(Conversation)).scalars().all():
                assert conf_id not in conv.title and alice_tok not in conv.title
            for aud in s.execute(select(AuditLog)).scalars().all():
                raw = json.dumps(aud.event_metadata or {})
                assert conf_id not in raw and alice_tok not in raw and FAKE_LLM_KEY not in raw

        # Workflow 14: Cross-user isolation across conversations, orders, cart, and confirmations.
        assert client.get("/api/conversations", headers=_headers(bob_tok)).json()["total"] == 0
        assert client.get(f"/api/conversations/{conv_id}", headers=_headers(bob_tok)).status_code == 404
        assert (
            client.post(
                "/api/chat",
                json={"conversation_id": conv_id, "message": "show me Alice's chat"},
                headers=_headers(bob_tok),
            ).status_code
            == 404
        )
        assert client.get(f"/api/orders/{order_id}", headers=_headers(bob_tok)).status_code == 404
        assert (
            client.post(f"/api/orders/{order_id}/cancel", json={}, headers=_headers(bob_tok)).status_code == 404
        )
        assert client.get("/api/orders", headers=_headers(bob_tok)).json()["total"] == 0
        assert client.get("/api/cart", headers=_headers(bob_tok)).json()["items"] == []

        assert conf_id not in caplog.text
        assert alice_tok not in caplog.text
        assert bob_tok not in caplog.text
        assert FAKE_LLM_KEY not in caplog.text


def test_e2e_unconfigured_none_provider_fails_safely(tmp_path: Path) -> None:
    """Workflow 15: LLM_PROVIDER=none returns 503 cleanly without leaking secrets or creating orders."""
    app = _new_app(tmp_path, llm_provider="none", llm_api_key=FAKE_LLM_KEY)
    with TestClient(app, base_url=BASE_URL) as client:
        with app.state.session_factory() as s:
            seed_database(s, DATASET_DIR)
        tok = client.post(
            "/api/eval/token",
            json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500},
        ).json()["token"]

        resp = client.post(
            "/api/chat",
            json={"message": "recommend dosa"},
            headers=_headers(tok),
        )
        assert resp.status_code == 503
        assert resp.json()["error"]["code"] == "LLM_PROVIDER_NOT_CONFIGURED"
        assert FAKE_LLM_KEY not in resp.text
        assert tok not in resp.text

        with app.state.session_factory() as s:
            assert s.execute(select(func.count(Order.id))).scalar_one() == 0
            assert s.execute(select(func.count(Conversation.id))).scalar_one() == 0
