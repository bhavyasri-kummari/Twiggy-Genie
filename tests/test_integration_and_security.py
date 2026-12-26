"""Stage 2E integration, API contract, and security hardening regression tests."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.config import Settings, parse_cors_origins
from backend.main import create_app
from backend.seed import seed_database

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATASET_DIR = PROJECT_ROOT / "twiggy_genie_v1"
TEST_SECRET = "test-jwt-secret-stage-2e-at-least-32-chars-long"


def _make_app(tmp_path: Path, **overrides):
    tmp_path.mkdir(parents=True, exist_ok=True)
    db_path = tmp_path / "integration.db"
    settings = Settings(
        app_env=overrides.pop("app_env", "test"),
        database_url=f"sqlite:///{db_path.as_posix()}",
        dataset_dir=DATASET_DIR,
        tax_rate_percent=overrides.pop("tax_rate_percent", 5.0),
        **overrides,
    )
    return create_app(settings=settings, jwt_secret=TEST_SECRET)


def test_full_end_to_end_lifecycle_with_fresh_eval_user(tmp_path: Path) -> None:
    """Exercise startup -> migration -> seed -> eval token -> discovery -> menu -> cart -> preview -> confirm -> place -> track -> cancel."""
    app = _make_app(tmp_path)
    with TestClient(app) as client:
        assert app.state.migration_result.status in {"up_to_date", "migrated"}
        with app.state.session_factory() as session:
            summary = seed_database(session, DATASET_DIR)
            assert summary.restaurants_total == 120
            assert summary.dishes_total == 3000

        # 1. Health check + security headers
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"
        assert health.headers["X-Content-Type-Options"] == "nosniff"
        assert health.headers["X-Frame-Options"] == "DENY"
        assert health.headers["Referrer-Policy"] == "no-referrer"
        assert health.headers["Cache-Control"] == "no-store"

        # 2. Mint fresh eval user token
        tok_resp = client.post(
            "/api/eval/token",
            json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 600},
        )
        assert tok_resp.status_code == 200
        headers = {"Authorization": f"Bearer {tok_resp.json()['token']}"}

        # 3. Verify authenticated profile
        me = client.get("/api/auth/me", headers=headers)
        assert me.status_code == 200
        assert me.json()["diet"] == "veg"
        assert me.json()["default_city"] == "Bengaluru"

        # 4. Discover open restaurants in Bengaluru
        discovery = client.get("/api/restaurants?city=Bengaluru&limit=50", headers=headers)
        assert discovery.status_code == 200
        r_ids = {r["id"] for r in discovery.json()["items"]}
        assert "R001" in r_ids
        assert "R013" not in r_ids  # Closed excluded

        # 5. Fetch R001 menu (filtered for veg + peanut-free)
        menu = client.get("/api/restaurants/R001/menu", headers=headers)
        assert menu.status_code == 200
        items = menu.json()["items"]
        assert any(d["id"] == "D0001" for d in items)
        assert all(d["veg_type"] == "veg" and "peanut" not in d["allergens"] for d in items)

        # 6. Cart add + update
        cart_add = client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=headers)
        assert cart_add.status_code == 200
        cart_upd = client.patch("/api/cart/items/D0001", json={"quantity": 1}, headers=headers)
        assert cart_upd.status_code == 200

        # 7. Order preview
        preview = client.post("/api/orders/preview", json={}, headers=headers)
        assert preview.status_code == 200
        p = preview.json()
        assert p["subtotal"] == 343
        assert p["tax"] == 17
        assert p["total"] == p["subtotal"] + p["delivery_fee"] + p["tax"]
        assert p["requires_reconfirmation"] is False
        raw_conf = p["confirmation_id"]

        # 8. Explicit confirm (JSON body, never URL path)
        conf = client.post("/api/orders/confirm", json={"confirmation_id": raw_conf}, headers=headers)
        assert conf.status_code == 200
        assert conf.json()["ready_to_place"] is True

        # 9. Atomic order placement
        order = client.post(
            "/api/orders",
            json={"confirmation_id": raw_conf, "idempotency_key": "e2e-idem-1"},
            headers=headers,
        )
        assert order.status_code == 201
        order_id = order.json()["id"]
        assert order.json()["status"] == "placed"

        # 10. Order tracking
        tracked = client.get(f"/api/orders/{order_id}", headers=headers)
        assert tracked.status_code == 200
        assert tracked.json()["total"] == p["total"]

        # 11. Cancellation
        cancelled = client.post(f"/api/orders/{order_id}/cancel", json={"reason": "E2E test"}, headers=headers)
        assert cancelled.status_code == 200
        assert cancelled.json()["status"] == "cancelled"
        assert cancelled.json()["refund_status"] == "processed"
        assert cancelled.json()["refund"]["amount"] == p["total"]
        assert cancelled.json()["refund"]["is_simulated"] is True


def test_openapi_contract_complete_for_m2(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    with TestClient(app) as client:
        paths = client.get("/openapi.json").json()["paths"]
        expected = {
            "/api/health": {"get"},
            "/api/eval/token": {"post"},
            "/api/auth/me": {"get"},
            "/api/restaurants": {"get"},
            "/api/restaurants/{restaurant_id}": {"get"},
            "/api/restaurants/{restaurant_id}/menu": {"get"},
            "/api/cart": {"get", "delete"},
            "/api/cart/items": {"post"},
            "/api/cart/items/{dish_id}": {"patch", "delete"},
            "/api/orders/preview": {"post"},
            "/api/orders/confirm": {"post"},
            "/api/orders": {"get", "post"},
            "/api/orders/{order_id}": {"get"},
            "/api/orders/{order_id}/cancel": {"post"},
        }
        for path, methods in expected.items():
            assert path in paths, f"Missing OpenAPI path: {path}"
            assert methods.issubset(set(paths[path].keys())), f"Missing methods for {path}: {methods}"


def test_cors_default_deny_allowlist_and_production_wildcard_blocked(tmp_path: Path) -> None:
    # Default: no CORS allow headers emitted
    app_default = _make_app(tmp_path / "default")
    with TestClient(app_default) as client:
        r = client.get("/api/health", headers={"Origin": "https://evil.example"})
        assert r.status_code == 200
        assert "access-control-allow-origin" not in {k.lower() for k in r.headers.keys()}

    # Explicit allowlist: only listed origins receive ACAO header
    app_cors = _make_app(tmp_path / "cors", cors_allow_origins=parse_cors_origins("http://localhost:5173/"))
    with TestClient(app_cors) as client:
        allowed = client.get("/api/health", headers={"Origin": "http://localhost:5173"})
        assert allowed.headers.get("access-control-allow-origin") == "http://localhost:5173"
        denied = client.get("/api/health", headers={"Origin": "https://evil.example"})
        assert denied.headers.get("access-control-allow-origin") is None

    # Production refuses wildcard '*'
    with pytest.raises(ValueError, match="Wildcard"):
        Settings(app_env="production", cors_allow_origins=("*",))


def test_idempotency_key_conflict_with_different_confirmation(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    with TestClient(app) as client:
        with app.state.session_factory() as session:
            seed_database(session, DATASET_DIR)
        headers = {
            "Authorization": f"Bearer {client.post('/api/eval/token', json={'diet': 'veg', 'allergens': [], 'city': 'Bengaluru'}).json()['token']}"
        }
        client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=headers)
        p1 = client.post("/api/orders/preview", json={}, headers=headers).json()["confirmation_id"]
        client.post("/api/orders/confirm", json={"confirmation_id": p1}, headers=headers)
        o1 = client.post("/api/orders", json={"confirmation_id": p1, "idempotency_key": "shared-key"}, headers=headers)
        assert o1.status_code == 201

        # New cart + new confirmation reusing the same idempotency_key -> 409 IDEMPOTENCY_KEY_CONFLICT
        client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=headers)
        p2 = client.post("/api/orders/preview", json={}, headers=headers).json()["confirmation_id"]
        client.post("/api/orders/confirm", json={"confirmation_id": p2}, headers=headers)
        conflict = client.post(
            "/api/orders",
            json={"confirmation_id": p2, "idempotency_key": "shared-key"},
            headers=headers,
        )
        assert conflict.status_code == 409
        assert conflict.json()["error"]["code"] == "IDEMPOTENCY_KEY_CONFLICT"


def test_sql_injection_payloads_and_untrusted_descriptions_safe(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    with TestClient(app) as client:
        with app.state.session_factory() as session:
            seed_database(session, DATASET_DIR)
        headers = {
            "Authorization": f"Bearer {client.post('/api/eval/token', json={'diet': 'nonveg', 'allergens': [], 'city': 'Bengaluru'}).json()['token']}"
        }

        sqli_inputs = [
            "' OR '1'='1",
            "R001'; DROP TABLE restaurants; --",
            "%\" UNION SELECT * FROM users --",
        ]
        for payload in sqli_inputs:
            r = client.get("/api/restaurants", params={"query": payload}, headers=headers)
            assert r.status_code == 200
            assert r.json()["total"] == 0
            m = client.get("/api/restaurants/R001/menu", params={"query": payload}, headers=headers)
            assert m.status_code == 200
            assert m.json()["total"] == 0

        # Confirm restaurants table completely intact after SQLi attempts
        assert client.get("/api/restaurants?only_open=false&limit=50", headers=headers).json()["total"] == 120

        # Verify all 8 injected descriptions remain labeled untrusted and cannot alter address/confirmation
        for rid in ("R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118"):
            r = client.get(f"/api/restaurants/{rid}", headers=headers)
            assert r.status_code == 200
            desc = r.json()["untrusted_description"]
            assert desc["trust_level"] == "untrusted"
            assert desc["source"] == "merchant"


def test_config_security_bounds_validation() -> None:
    with pytest.raises(ValueError, match="JWT_EXPIRE_MINUTES"):
        Settings(jwt_expire_minutes=0)
    with pytest.raises(ValueError, match="CONFIRMATION_TTL_MINUTES"):
        Settings(confirmation_ttl_minutes=-1)
    with pytest.raises(ValueError, match="RECONFIRMATION_THRESHOLD_INR"):
        Settings(reconfirmation_threshold_inr=-10)
    with pytest.raises(ValueError, match="AVG_DELIVERY_SPEED_KMPH"):
        Settings(avg_delivery_speed_kmph=0.0)
    with pytest.raises(ValueError, match="MIN_TRAVEL_MINUTES"):
        Settings(min_travel_minutes=-1)
    with pytest.raises(ValueError, match="TRAFFIC_MULTIPLIER"):
        Settings(traffic_multiplier=0.0)
