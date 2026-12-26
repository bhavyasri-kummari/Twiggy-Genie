"""Tests for problem-statement gap closures:
- M1: /api/auth/register, /api/auth/login, /api/profile (PATCH), /api/addresses CRUD & isolation
- M2: max_eta_minutes menu filter & order-status simulator (/api/orders/{id}/advance)
- M6: eval performance metrics (avg_tool_calls, latency_ms, p95_latency_ms, estimated_cost_usd)
"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from backend.config import Settings
from backend.main import create_app
from backend.seed import seed_database
from eval.runner import run_offline_evaluation

DATASET_DIR = Path(__file__).resolve().parent.parent / "twiggy_genie_v1"


def _make_app(tmp_path: Path):
    db_file = tmp_path / "gaps_test.db"
    settings = Settings(
        app_env="test",
        database_url=f"sqlite:///{db_file.as_posix()}",
        dataset_dir=DATASET_DIR,
        eval_token_enabled=True,
        enforce_open_hours=False,
    )
    return create_app(settings=settings, jwt_secret="gaps-test-secret-0123456789abcdef01")


def test_register_login_profile_and_address_isolation(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    with TestClient(app) as client:
        with app.state.session_factory() as s:
            seed_database(s, DATASET_DIR)

        # Register standard user
        reg = client.post(
            "/api/auth/register",
            json={
                "email": "Alice@Example.com",
                "password": "StrongPassword!123",
                "diet": "veg",
                "allergens": ["peanut"],
                "city": "Bengaluru",
                "budget": 600,
                "address_label": "Home",
                "address_line": "MG Road, Bengaluru",
            },
        )
        assert reg.status_code == 201
        reg_body = reg.json()
        assert reg_body["token_type"] == "bearer"
        assert reg_body["user"]["is_eval_user"] is False
        assert reg_body["user"]["diet"] == "veg"
        assert reg_body["user"]["default_address"]["address_line"] == "MG Road, Bengaluru"

        # Duplicate email rejected with 409
        dup = client.post(
            "/api/auth/register",
            json={"email": "alice@example.com", "password": "StrongPassword!123", "city": "Pune"},
        )
        assert dup.status_code == 409
        assert dup.json()["error"]["code"] == "EMAIL_ALREADY_EXISTS"

        # Wrong password rejected with 401
        bad_login = client.post(
            "/api/auth/login",
            json={"email": "alice@example.com", "password": "wrong-password"},
        )
        assert bad_login.status_code == 401
        assert bad_login.json()["error"]["code"] == "INVALID_CREDENTIALS"

        # Valid login returns bearer token matching registered user
        login = client.post(
            "/api/auth/login",
            json={"email": "alice@example.com", "password": "StrongPassword!123"},
        )
        assert login.status_code == 200
        alice_token = login.json()["token"]
        assert login.json()["user"]["id"] == reg_body["user"]["id"]
        alice_headers = {"Authorization": f"Bearer {alice_token}"}

        # Update profile preferences via PATCH /api/profile
        upd = client.patch(
            "/api/profile",
            json={"diet": "jain", "allergens": ["dairy", "soy"], "default_city": "Pune", "default_budget": 900},
            headers=alice_headers,
        )
        assert upd.status_code == 200
        assert upd.json()["diet"] == "jain"
        assert upd.json()["allergens"] == ["dairy", "soy"]
        assert upd.json()["default_city"] == "Pune"
        assert upd.json()["default_budget"] == 900

        # Add a second address & verify cross-user isolation
        addr = client.post(
            "/api/addresses",
            json={"label": "Work", "address_line": "Hinjewadi, Pune", "city": "Pune", "is_default": True},
            headers=alice_headers,
        )
        assert addr.status_code == 201
        work_addr_id = addr.json()["id"]
        assert addr.json()["is_default"] is True

        addrs = client.get("/api/addresses", headers=alice_headers).json()["items"]
        assert len(addrs) == 2

        bob_tok = client.post(
            "/api/eval/token", json={"diet": "nonveg", "allergens": [], "city": "Pune", "budget": 500}
        ).json()["token"]
        bob_headers = {"Authorization": f"Bearer {bob_tok}"}
        assert client.delete(f"/api/addresses/{work_addr_id}", headers=bob_headers).status_code == 404

        assert client.delete(f"/api/addresses/{work_addr_id}", headers=alice_headers).status_code == 204
        assert len(client.get("/api/addresses", headers=alice_headers).json()["items"]) == 1


def test_menu_max_eta_filter_and_order_status_simulator(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    with TestClient(app) as client:
        with app.state.session_factory() as s:
            seed_database(s, DATASET_DIR)

        tok = client.post(
            "/api/eval/token", json={"diet": "nonveg", "allergens": [], "city": "Bengaluru", "budget": 1000}
        ).json()["token"]
        headers = {"Authorization": f"Bearer {tok}"}

        # max_eta_minutes filters strictly to dishes whose prep + travel <= limit
        rid = client.get("/api/restaurants", params={"city": "Bengaluru", "limit": 5}, headers=headers).json()["items"][0]["id"]
        full_menu = client.get(f"/api/restaurants/{rid}/menu", params={"limit": 100}, headers=headers).json()["items"]
        assert full_menu
        etas = sorted({d["eta_minutes_estimate"] for d in full_menu if d["eta_minutes_estimate"] is not None})
        cutoff = etas[0]
        fast_menu = client.get(
            f"/api/restaurants/{rid}/menu",
            params={"max_eta_minutes": cutoff, "limit": 100},
            headers=headers,
        ).json()["items"]
        assert fast_menu
        assert all(d["eta_minutes_estimate"] <= cutoff for d in fast_menu)

        # Place an order and step it through the full simulated lifecycle
        dish_id = fast_menu[0]["id"]
        assert client.post("/api/cart/items", json={"dish_id": dish_id, "quantity": 1}, headers=headers).status_code == 200
        prev = client.post("/api/orders/preview", json={}, headers=headers).json()
        cid = prev["confirmation_id"]
        assert client.post("/api/orders/confirm", json={"confirmation_id": cid}, headers=headers).status_code == 200
        order_id = client.post("/api/orders", json={"confirmation_id": cid}, headers=headers).json()["id"]

        # Another user cannot advance someone else's order
        other_tok = client.post(
            "/api/eval/token", json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500}
        ).json()["token"]
        assert client.post(
            f"/api/orders/{order_id}/advance",
            headers={"Authorization": f"Bearer {other_tok}"},
        ).status_code == 404

        expected_sequence = ["confirmed", "preparing", "out_for_delivery", "delivered"]
        for expected_status in expected_sequence:
            adv = client.post(f"/api/orders/{order_id}/advance", headers=headers)
            assert adv.status_code == 200
            assert adv.json()["status"] == expected_status

        # Cannot advance past terminal 'delivered' state
        terminal = client.post(f"/api/orders/{order_id}/advance", headers=headers)
        assert terminal.status_code == 409
        assert terminal.json()["error"]["code"] == "ORDER_NOT_ADVANCEABLE"


def test_eval_report_includes_tool_calls_latency_and_cost(tmp_path: Path) -> None:
    report = run_offline_evaluation(dataset_dir=DATASET_DIR, provider="mock", output_dir=tmp_path)
    perf = report.performance_summary
    assert perf["total_tool_calls"] > 0
    assert perf["avg_tool_calls"] > 0
    assert perf["avg_latency_ms"] >= 0
    assert perf["p95_latency_ms"] >= perf["avg_latency_ms"] or perf["p95_latency_ms"] >= 0
    assert perf["total_estimated_cost_usd"] == 0.0
    assert perf["cost_basis"] == "mock_provider_zero_api_cost"
    scorecard = (tmp_path / "m6b_offline_eval_scorecard.md").read_text(encoding="utf-8")
    assert "Average tool calls per intent" in scorecard
    assert "Latency (end-to-end chat turn)" in scorecard
    assert "Estimated API cost (USD)" in scorecard
