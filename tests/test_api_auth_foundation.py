"""Tests for M2 Stage 2A: FastAPI foundation, bearer JWT auth, and POST /api/eval/token."""

from __future__ import annotations

import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient
from sqlalchemy import func, inspect, select

from backend.config import Settings
from backend.db import create_db_engine, create_session_factory, init_db
from backend.main import create_app
from backend.models import Address, Cart, Order, User
from backend.security import (
    TokenError,
    create_access_token,
    decode_access_token,
    hash_password,
    resolve_jwt_secret,
    verify_password,
)
from backend.seed import seed_database

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATASET_DIR = PROJECT_ROOT / "twiggy_genie_v1"
TEST_SECRET = "test-jwt-secret-value-at-least-32-characters-long"


@pytest.fixture()
def app_client(tmp_path: Path):
    db_path = tmp_path / "api_test.db"
    settings = Settings(
        app_env="test",
        database_url=f"sqlite:///{db_path.as_posix()}",
        dataset_dir=DATASET_DIR,
    )
    app = create_app(settings=settings, jwt_secret=TEST_SECRET)
    with TestClient(app) as client:
        # Seed canonical catalog into test DB so city coords derive from real restaurants.
        with app.state.session_factory() as session:
            seed_database(session, DATASET_DIR)
        yield client, app


def test_health_and_openapi_foundation(app_client) -> None:
    client, _app = app_client
    resp = client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["database_status"] == "ok"
    assert body["database_dialect"] == "sqlite"
    assert body["tax_rate_percent"] == 0.0
    assert body["eval_token_enabled"] is True

    schema = client.get("/openapi.json")
    assert schema.status_code == 200
    paths = set(schema.json()["paths"].keys())
    assert "/api/health" in paths
    assert "/api/eval/token" in paths
    assert "/api/auth/me" in paths
    # Stage 2D adds full order lifecycle routes.
    assert "/api/restaurants" in paths
    assert "/api/restaurants/{restaurant_id}" in paths
    assert "/api/restaurants/{restaurant_id}/menu" in paths
    assert "/api/cart" in paths
    assert "/api/cart/items" in paths
    assert "/api/orders/preview" in paths
    assert "/api/orders/confirm" in paths
    assert "/api/orders" in paths
    assert "/api/orders/{order_id}" in paths
    assert "/api/orders/{order_id}/cancel" in paths


@pytest.mark.parametrize("diet", ["veg", "jain", "eggetarian", "nonveg"])
def test_eval_token_supports_all_four_diets(app_client, diet: str) -> None:
    client, _app = app_client
    resp = client.post(
        "/api/eval/token",
        json={
            "diet": diet,
            "allergens": ["Peanut", "peanut", "fish"],
            "city": "hyderabad",
            "budget": 500,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert set(data.keys()) == {"token"}
    token = data["token"]
    assert isinstance(token, str) and token.count(".") == 2

    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    profile = me.json()
    assert profile["diet"] == diet
    assert profile["allergens"] == ["peanut", "fish"]
    # Outside-taxonomy allergen is preserved and explicitly flagged as unverified.
    assert profile["unverified_allergens"] == ["fish"]
    assert profile["default_city"] == "Hyderabad"
    assert profile["default_budget"] == 500
    assert profile["is_eval_user"] is True
    assert profile["default_address"]["city"] == "Hyderabad"
    assert profile["default_address"]["is_default"] is True


def test_eval_token_validation_errors(app_client) -> None:
    client, _app = app_client

    # Invalid diet
    r = client.post("/api/eval/token", json={"diet": "keto", "allergens": [], "city": "Hyderabad"})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "VALIDATION_ERROR"

    # Invalid budgets
    for bad_budget in (0, -100, "free"):
        r = client.post(
            "/api/eval/token",
            json={"diet": "veg", "allergens": [], "city": "Hyderabad", "budget": bad_budget},
        )
        assert r.status_code == 422
        assert r.json()["error"]["code"] == "VALIDATION_ERROR"

    # Invalid city
    r = client.post("/api/eval/token", json={"diet": "veg", "allergens": [], "city": "Atlantis"})
    assert r.status_code == 422

    # Invalid allergen token
    r = client.post("/api/eval/token", json={"diet": "veg", "allergens": ["!!!bad"], "city": "Pune"})
    assert r.status_code == 422

    # Extra / spoofed fields rejected
    r = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Pune", "user_id": "spoofed-id"},
    )
    assert r.status_code == 422


def test_eval_token_creates_fresh_isolated_identities(app_client) -> None:
    client, app = app_client
    payload = {"diet": "veg", "allergens": ["peanut"], "city": "Hyderabad", "budget": 500}

    t1 = client.post("/api/eval/token", json=payload).json()["token"]
    t2 = client.post("/api/eval/token", json=payload).json()["token"]
    assert t1 != t2

    p1 = client.get("/api/auth/me", headers={"Authorization": f"Bearer {t1}"}).json()
    p2 = client.get("/api/auth/me", headers={"Authorization": f"Bearer {t2}"}).json()
    assert p1["id"] != p2["id"]
    assert p1["default_address"]["id"] != p2["default_address"]["id"]

    # Attempting to pass another user's ID in query string has no effect.
    spoof = client.get(
        f"/api/auth/me?user_id={p2['id']}",
        headers={"Authorization": f"Bearer {t1}"},
    )
    assert spoof.status_code == 200
    assert spoof.json()["id"] == p1["id"]

    with app.state.session_factory() as session:
        assert session.execute(select(func.count(User.id))).scalar_one() == 2
        assert session.execute(select(func.count(Address.id))).scalar_one() == 2
        assert session.execute(select(func.count(Cart.id))).scalar_one() == 0
        assert session.execute(select(func.count(Order.id))).scalar_one() == 0


def test_bearer_auth_missing_invalid_expired_and_no_token_leak(app_client, caplog) -> None:
    client, app = app_client
    caplog.set_level(logging.INFO)

    # Missing token
    r_missing = client.get("/api/auth/me")
    assert r_missing.status_code == 401
    assert r_missing.json()["error"]["code"] == "AUTHENTICATION_REQUIRED"

    # Non-bearer scheme
    r_basic = client.get("/api/auth/me", headers={"Authorization": "Basic dXNlcjpwYXNz"})
    assert r_basic.status_code == 401

    # Malformed token — must never echo token in error response or logs
    bad_token = "not.a.valid-jwt-secret-token-value"
    r_bad = client.get("/api/auth/me", headers={"Authorization": f"Bearer {bad_token}"})
    assert r_bad.status_code == 401
    assert r_bad.json()["error"]["code"] == "INVALID_TOKEN"
    assert bad_token not in r_bad.text
    assert bad_token not in caplog.text

    # Token signed with wrong secret
    wrong_sig = create_access_token(subject="user-x", secret_key="wrong-secret-key-0123456789abcdef")
    r_wrong = client.get("/api/auth/me", headers={"Authorization": f"Bearer {wrong_sig}"})
    assert r_wrong.status_code == 401
    assert wrong_sig not in r_wrong.text

    # Expired token
    valid_token = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Bengaluru"},
    ).json()["token"]
    user_id = client.get("/api/auth/me", headers={"Authorization": f"Bearer {valid_token}"}).json()["id"]
    expired_token = create_access_token(
        subject=user_id,
        secret_key=TEST_SECRET,
        expire_minutes=5,
        now=datetime.now(timezone.utc) - timedelta(minutes=10),
    )
    r_exp = client.get("/api/auth/me", headers={"Authorization": f"Bearer {expired_token}"})
    assert r_exp.status_code == 401
    assert r_exp.json()["error"]["code"] == "TOKEN_EXPIRED"
    assert expired_token not in r_exp.text

    # Valid signature for non-existent user
    ghost_token = create_access_token(subject="non-existent-user-id", secret_key=TEST_SECRET)
    r_ghost = client.get("/api/auth/me", headers={"Authorization": f"Bearer {ghost_token}"})
    assert r_ghost.status_code == 401
    assert r_ghost.json()["error"]["code"] == "INVALID_TOKEN"

    # Tampered payload rejected by HMAC check
    h, p, s = valid_token.split(".")
    tampered = f"{h}.{p[:-1]}{'A' if p[-1] != 'A' else 'B'}.{s}"
    with pytest.raises(TokenError):
        decode_access_token(tampered, secret_key=TEST_SECRET)

    # Also confirm app never logged the valid token
    assert valid_token not in caplog.text


def test_eval_token_disabled_flag(tmp_path: Path) -> None:
    db_path = tmp_path / "disabled.db"
    settings = Settings(
        app_env="test",
        database_url=f"sqlite:///{db_path.as_posix()}",
        eval_token_enabled=False,
    )
    app = create_app(settings=settings, jwt_secret=TEST_SECRET)
    with TestClient(app) as client:
        r = client.post("/api/eval/token", json={"diet": "veg", "allergens": [], "city": "Delhi"})
        assert r.status_code == 403
        assert r.json()["error"]["code"] == "EVAL_TOKEN_DISABLED"


def test_production_requires_strong_jwt_secret() -> None:
    prod_settings = Settings(app_env="production")
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        resolve_jwt_secret(prod_settings, explicit_secret="")
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        resolve_jwt_secret(prod_settings, explicit_secret="change-me-in-local-env")
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        resolve_jwt_secret(prod_settings, explicit_secret="too-short")
    strong = "a" * 40
    assert resolve_jwt_secret(prod_settings, explicit_secret=strong) == strong


def test_password_hashing_scrypt() -> None:
    pw_hash = hash_password("super-secret-value")
    assert pw_hash.startswith("scrypt$")
    assert "super-secret-value" not in pw_hash
    assert verify_password("super-secret-value", pw_hash) is True
    assert verify_password("wrong-password", pw_hash) is False
    assert verify_password("x", "invalid-format") is False


def test_lifespan_migrates_legacy_db_without_dropping_rows(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy_startup.db"
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE restaurants (
            id VARCHAR(16) PRIMARY KEY, name VARCHAR(200) NOT NULL, city VARCHAR(100) NOT NULL,
            cuisine VARCHAR(100) NOT NULL, description TEXT NOT NULL, lat FLOAT NOT NULL,
            lng FLOAT NOT NULL, rating FLOAT NOT NULL, open_hours VARCHAR(32) NOT NULL,
            is_open BOOLEAN NOT NULL, price_band INTEGER NOT NULL
        );
        CREATE TABLE users (
            id VARCHAR(36) PRIMARY KEY, email VARCHAR(255) NOT NULL UNIQUE,
            password_hash VARCHAR(255) NOT NULL, is_eval_user BOOLEAN NOT NULL,
            diet VARCHAR(16) NOT NULL, allergens JSON NOT NULL, default_city VARCHAR(100) NOT NULL,
            default_budget INTEGER, created_at DATETIME NOT NULL
        );
        CREATE TABLE addresses (
            id VARCHAR(36) PRIMARY KEY, user_id VARCHAR(36) NOT NULL REFERENCES users(id),
            label VARCHAR(80) NOT NULL, address_line VARCHAR(300) NOT NULL, city VARCHAR(100) NOT NULL,
            lat FLOAT NOT NULL, lng FLOAT NOT NULL, is_default BOOLEAN NOT NULL
        );
        CREATE TABLE carts (
            id VARCHAR(36) PRIMARY KEY, user_id VARCHAR(36) NOT NULL REFERENCES users(id),
            restaurant_id VARCHAR(16) REFERENCES restaurants(id), version INTEGER NOT NULL,
            status VARCHAR(20) NOT NULL, updated_at DATETIME NOT NULL
        );
        CREATE TABLE order_confirmations (
            id VARCHAR(64) PRIMARY KEY, user_id VARCHAR(36) NOT NULL REFERENCES users(id),
            cart_id VARCHAR(36) NOT NULL REFERENCES carts(id),
            address_id VARCHAR(36) NOT NULL REFERENCES addresses(id),
            cart_hash VARCHAR(64) NOT NULL, cart_version INTEGER NOT NULL,
            subtotal INTEGER NOT NULL, delivery_fee INTEGER NOT NULL, quoted_total INTEGER NOT NULL,
            requires_reconfirmation BOOLEAN NOT NULL, user_confirmed BOOLEAN NOT NULL,
            user_reconfirmed BOOLEAN NOT NULL, status VARCHAR(20) NOT NULL,
            expires_at DATETIME NOT NULL, created_at DATETIME NOT NULL, consumed_at DATETIME
        );
        CREATE TABLE orders (
            id VARCHAR(36) PRIMARY KEY, user_id VARCHAR(36) NOT NULL REFERENCES users(id),
            restaurant_id VARCHAR(16) NOT NULL REFERENCES restaurants(id),
            address_id VARCHAR(36) NOT NULL REFERENCES addresses(id),
            confirmation_id VARCHAR(64) NOT NULL UNIQUE REFERENCES order_confirmations(id),
            status VARCHAR(24) NOT NULL, subtotal INTEGER NOT NULL, delivery_fee INTEGER NOT NULL,
            total INTEGER NOT NULL, prep_minutes INTEGER NOT NULL, travel_minutes INTEGER NOT NULL,
            eta_minutes INTEGER NOT NULL, idempotency_key VARCHAR(128),
            cancel_reason VARCHAR(300), created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL
        );
        """
    )
    now = "2026-12-21T07:00:00+00:00"
    conn.execute(
        "INSERT INTO restaurants VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        ("R001", "Chaat Hub 1", "Bengaluru", "South Indian", "desc", 13.04221, 77.61355, 4.7, "10:00-23:00", 1, 2),
    )
    conn.execute(
        "INSERT INTO users VALUES (?,?,?,?,?,?,?,?,?)",
        ("legacy-u1", "legacy@example.com", "hashed", 1, "veg", "[]", "Bengaluru", 500, now),
    )
    conn.execute(
        "INSERT INTO addresses VALUES (?,?,?,?,?,?,?,?)",
        ("legacy-a1", "legacy-u1", "Home", "10 MG Road", "Bengaluru", 12.9756, 77.6066, 1),
    )
    conn.execute(
        "INSERT INTO carts VALUES (?,?,?,?,?,?)",
        ("legacy-c1", "legacy-u1", "R001", 1, "checked_out", now),
    )
    conn.execute(
        "INSERT INTO order_confirmations VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("legacy-conf", "legacy-u1", "legacy-c1", "legacy-a1", "h" * 64, 1, 343, 40, 383, 0, 1, 0, "consumed", now, now, now),
    )
    conn.execute(
        "INSERT INTO orders VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("legacy-ord", "legacy-u1", "R001", "legacy-a1", "legacy-conf", "placed", 343, 40, 383, 10, 20, 30, None, None, now, now),
    )
    conn.commit()
    conn.close()

    settings = Settings(app_env="test", database_url=f"sqlite:///{db_path.as_posix()}")
    app = create_app(settings=settings, jwt_secret=TEST_SECRET)
    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200
        assert app.state.migration_result.status == "migrated"
        assert set(app.state.migration_result.columns_added) == {
            "order_confirmations.tax",
            "orders.tax",
        }

        inspector = inspect(app.state.engine)
        assert "tax" in {c["name"] for c in inspector.get_columns("order_confirmations")}
        assert "tax" in {c["name"] for c in inspector.get_columns("orders")}

        with app.state.session_factory() as session:
            existing_order = session.get(Order, "legacy-ord")
            assert existing_order is not None
            assert existing_order.tax == 0
            assert existing_order.total == 383


def test_unhandled_error_does_not_leak_internals(tmp_path: Path) -> None:
    db_path = tmp_path / "err.db"
    settings = Settings(app_env="test", database_url=f"sqlite:///{db_path.as_posix()}")
    app = create_app(settings=settings, jwt_secret=TEST_SECRET)

    boom_router = APIRouter()

    @boom_router.get("/api/_test_boom")
    def _boom() -> None:
        raise RuntimeError("sensitive internal db connection string")

    app.include_router(boom_router)

    with TestClient(app, raise_server_exceptions=False) as client:
        resp = client.get("/api/_test_boom")
        assert resp.status_code == 500
        assert resp.json() == {
            "error": {
                "code": "INTERNAL_ERROR",
                "message": "An unexpected internal error occurred.",
            }
        }
        assert "sensitive internal" not in resp.text
