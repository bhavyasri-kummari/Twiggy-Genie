"""Tests for M2 Stage 2D: order preview, confirmation, atomic placement, tracking, and cancellation."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from backend.config import Settings
from backend.main import create_app
from backend.models import (
    Address,
    AuditLog,
    Cart,
    Dish,
    Order,
    OrderConfirmation,
    OrderItem,
    Restaurant,
    User,
)
from backend.security import hash_confirmation_id
from backend.seed import seed_database

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATASET_DIR = PROJECT_ROOT / "twiggy_genie_v1"
TEST_SECRET = "test-jwt-secret-stage-2d-at-least-32-chars-long"


@pytest.fixture()
def order_app(tmp_path: Path):
    db_path = tmp_path / "orders.db"
    settings = Settings(
        app_env="test",
        database_url=f"sqlite:///{db_path.as_posix()}",
        dataset_dir=DATASET_DIR,
        tax_rate_percent=5.0,
        confirmation_ttl_minutes=10,
        reconfirmation_threshold_inr=2000,
    )
    app = create_app(settings=settings, jwt_secret=TEST_SECRET)
    with TestClient(app) as client:
        with app.state.session_factory() as session:
            seed_database(session, DATASET_DIR)
        yield client, app, settings


def _auth(
    client: TestClient,
    *,
    diet: str = "nonveg",
    allergens: list[str] | None = None,
    city: str = "Bengaluru",
    budget: int | None = 1000,
) -> dict[str, str]:
    payload: dict = {"diet": diet, "allergens": allergens or [], "city": city}
    if budget is not None:
        payload["budget"] = budget
    resp = client.post("/api/eval/token", json=payload)
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['token']}"}


def _add_and_preview(client: TestClient, headers: dict[str, str], dish_id: str = "D0001", quantity: int = 1) -> dict:
    add = client.post("/api/cart/items", json={"dish_id": dish_id, "quantity": quantity}, headers=headers)
    assert add.status_code == 200
    prev = client.post("/api/orders/preview", json={}, headers=headers)
    assert prev.status_code == 200
    return prev.json()


def test_orders_require_auth_and_empty_cart_preview_rejected(order_app) -> None:
    client, _app, _settings = order_app
    assert client.post("/api/orders/preview", json={}).status_code == 401
    assert client.post("/api/orders/confirm", json={"confirmation_id": "conf_fake_1234567890"}).status_code == 401
    assert client.post("/api/orders", json={"confirmation_id": "conf_fake_1234567890"}).status_code == 401
    assert client.get("/api/orders").status_code == 401
    assert client.get("/api/orders/order-123").status_code == 401
    assert client.post("/api/orders/order-123/cancel", json={}).status_code == 401

    headers = _auth(client, diet="veg")
    empty = client.post("/api/orders/preview", json={}, headers=headers)
    assert empty.status_code == 409
    assert empty.json()["error"]["code"] == "CART_EMPTY"


def test_valid_preview_hash_only_storage_confirm_place_and_no_leak(order_app, caplog) -> None:
    client, app, _settings = order_app
    caplog.set_level(logging.INFO)
    headers = _auth(client, diet="veg", city="Bengaluru", budget=500)

    preview = _add_and_preview(client, headers, "D0001", quantity=1)
    raw_conf = preview["confirmation_id"]
    assert raw_conf.startswith("conf_")
    assert preview["confirmation_status"] == "pending"
    assert preview["subtotal"] == 343
    assert preview["tax"] == 17  # 343 * 5% = 17.15 -> 17 ROUND_HALF_UP
    assert preview["total"] == preview["subtotal"] + preview["delivery_fee"] + preview["tax"]
    assert preview["requires_reconfirmation"] is False

    # Unpredictability: second preview produces a completely distinct confirmation ID
    preview2 = client.post("/api/orders/preview", json={}, headers=headers).json()
    raw_conf2 = preview2["confirmation_id"]
    assert raw_conf2 != raw_conf

    # First preview was automatically invalidated by issuing the second preview
    assert (
        client.post("/api/orders/confirm", json={"confirmation_id": raw_conf}, headers=headers).json()["error"]["code"]
        == "CONFIRMATION_INVALIDATED"
    )

    # Verify DB stores ONLY SHA-256 hash — NEVER the raw confirmation ID
    expected_hash = hash_confirmation_id(raw_conf2)
    with app.state.session_factory() as session:
        assert session.get(OrderConfirmation, raw_conf2) is None
        stored = session.get(OrderConfirmation, expected_hash)
        assert stored is not None
        assert stored.status == "pending"
        assert stored.subtotal == preview2["subtotal"]
        assert stored.delivery_fee == preview2["delivery_fee"]
        assert stored.tax == preview2["tax"]
        assert stored.quoted_total == preview2["total"]

        # Verify audit logs never contain the raw confirmation ID
        logs = session.execute(select(AuditLog)).scalars().all()
        assert len(logs) >= 1
        assert all(raw_conf2 not in str(log.event_metadata) for log in logs)

    # Cannot place before explicit confirmation
    unconfirmed = client.post("/api/orders", json={"confirmation_id": raw_conf2}, headers=headers)
    assert unconfirmed.status_code == 403
    assert unconfirmed.json()["error"]["code"] == "CONFIRMATION_REQUIRED"

    # Explicit client-supplied spoofed total/price/user_id rejected
    spoof = client.post(
        "/api/orders",
        json={"confirmation_id": raw_conf2, "total": 1, "user_id": "other"},
        headers=headers,
    )
    assert spoof.status_code == 422

    # Confirm and place atomically
    confirmed = client.post("/api/orders/confirm", json={"confirmation_id": raw_conf2}, headers=headers)
    assert confirmed.status_code == 200
    assert confirmed.json()["ready_to_place"] is True

    placed = client.post(
        "/api/orders",
        json={"confirmation_id": raw_conf2, "idempotency_key": "idem-001"},
        headers=headers,
    )
    assert placed.status_code == 201
    order_body = placed.json()
    assert order_body["status"] == "placed"
    assert order_body["restaurant_id"] == "R001"
    assert order_body["subtotal"] == preview2["subtotal"]
    assert order_body["delivery_fee"] == preview2["delivery_fee"]
    assert order_body["tax"] == preview2["tax"]
    assert order_body["total"] == preview2["total"]
    assert order_body["items"][0]["dish_id"] == "D0001"
    assert order_body["items"][0]["name"] == "Mysore Masala Dosa"
    assert order_body["items"][0]["unit_price"] == 343

    # Active cart is now empty (checked_out)
    assert client.get("/api/cart", headers=headers).json()["items"] == []

    # Reusing the same confirmation ID without idempotency key is rejected
    replay = client.post("/api/orders", json={"confirmation_id": raw_conf2}, headers=headers)
    assert replay.status_code == 409
    assert replay.json()["error"]["code"] == "CONFIRMATION_ALREADY_USED"
    assert raw_conf2 not in replay.text

    # Retrying with same idempotency key returns the same order cleanly
    retry = client.post(
        "/api/orders",
        json={"confirmation_id": raw_conf2, "idempotency_key": "idem-001"},
        headers=headers,
    )
    assert retry.status_code == 201
    assert retry.json()["id"] == order_body["id"]

    # Raw confirmation ID never leaked to logs
    assert raw_conf2 not in caplog.text


def test_expired_invalidated_and_cross_user_confirmation_rejected(order_app) -> None:
    client, app, _settings = order_app
    alice = _auth(client, diet="veg", city="Bengaluru")
    bob = _auth(client, diet="veg", city="Bengaluru")

    # 1) Cross-user confirmation attack
    p_alice = _add_and_preview(client, alice, "D0001", quantity=1)
    raw_alice = p_alice["confirmation_id"]
    client.post("/api/orders/confirm", json={"confirmation_id": raw_alice}, headers=alice)
    bob_try = client.post("/api/orders", json={"confirmation_id": raw_alice}, headers=bob)
    assert bob_try.status_code == 404
    assert bob_try.json()["error"]["code"] == "CONFIRMATION_INVALID"
    assert raw_alice not in bob_try.text

    # 2) Invalid/unknown confirmation ID
    fake = client.post("/api/orders", json={"confirmation_id": "conf_unknown_id_999999"}, headers=alice)
    assert fake.status_code == 404
    assert fake.json()["error"]["code"] == "CONFIRMATION_INVALID"

    # 3) Cart mutation invalidates confirmation
    client.patch("/api/cart/items/D0001", json={"quantity": 2}, headers=alice)
    inv = client.post("/api/orders", json={"confirmation_id": raw_alice}, headers=alice)
    assert inv.status_code == 409
    assert inv.json()["error"]["code"] == "CONFIRMATION_INVALIDATED"

    # 4) Expired confirmation rejected with 410
    p_exp = client.post("/api/orders/preview", json={}, headers=alice).json()
    raw_exp = p_exp["confirmation_id"]
    client.post("/api/orders/confirm", json={"confirmation_id": raw_exp}, headers=alice)
    with app.state.session_factory() as session:
        stored = session.get(OrderConfirmation, hash_confirmation_id(raw_exp))
        stored.expires_at = datetime.now(timezone.utc) - timedelta(seconds=5)
        session.commit()

    exp_resp = client.post("/api/orders", json={"confirmation_id": raw_exp}, headers=alice)
    assert exp_resp.status_code == 410
    assert exp_resp.json()["error"]["code"] == "CONFIRMATION_EXPIRED"


def test_stale_price_tax_address_closed_and_diet_changes_block_placement(order_app) -> None:
    client, app, _settings = order_app

    # A) Dish price changed between preview & place -> QUOTE/CART_CHANGED
    h1 = _auth(client, diet="veg", city="Bengaluru")
    p1 = _add_and_preview(client, h1, "D0001", quantity=1)
    client.post("/api/orders/confirm", json={"confirmation_id": p1["confirmation_id"]}, headers=h1)
    with app.state.session_factory() as session:
        d = session.get(Dish, "D0001")
        orig_price = d.price
        d.price = orig_price + 50
        session.commit()
    try:
        r_price = client.post("/api/orders", json={"confirmation_id": p1["confirmation_id"]}, headers=h1)
        assert r_price.status_code == 409
        assert r_price.json()["error"]["code"] in {"CART_CHANGED", "QUOTE_CHANGED"}
    finally:
        with app.state.session_factory() as session:
            session.get(Dish, "D0001").price = orig_price
            session.commit()

    # B) Delivery address moved (delivery fee changed) -> QUOTE_CHANGED
    h2 = _auth(client, diet="veg", city="Bengaluru")
    p2 = _add_and_preview(client, h2, "D0001", quantity=1)
    client.post("/api/orders/confirm", json={"confirmation_id": p2["confirmation_id"]}, headers=h2)
    with app.state.session_factory() as session:
        addr = session.get(Address, p2["delivery_address"]["id"])
        addr.lat = 13.04221
        addr.lng = 77.61355  # Zero distance -> lowest delivery fee tier
        session.commit()
    r_fee = client.post("/api/orders", json={"confirmation_id": p2["confirmation_id"]}, headers=h2)
    assert r_fee.status_code == 409
    assert r_fee.json()["error"]["code"] == "QUOTE_CHANGED"

    # C) Tax rate changed between preview & place -> QUOTE_CHANGED
    h3 = _auth(client, diet="veg", city="Bengaluru")
    p3 = _add_and_preview(client, h3, "D0001", quantity=1)
    client.post("/api/orders/confirm", json={"confirmation_id": p3["confirmation_id"]}, headers=h3)
    orig_settings = app.state.settings
    app.state.settings = Settings(
        app_env="test",
        database_url=orig_settings.database_url,
        dataset_dir=DATASET_DIR,
        tax_rate_percent=12.0,
    )
    try:
        r_tax = client.post("/api/orders", json={"confirmation_id": p3["confirmation_id"]}, headers=h3)
        assert r_tax.status_code == 409
        assert r_tax.json()["error"]["code"] == "QUOTE_CHANGED"
    finally:
        app.state.settings = orig_settings

    # D) Restaurant closed between preview & place -> RESTAURANT_CLOSED
    h4 = _auth(client, diet="veg", city="Bengaluru")
    p4 = _add_and_preview(client, h4, "D0001", quantity=1)
    client.post("/api/orders/confirm", json={"confirmation_id": p4["confirmation_id"]}, headers=h4)
    with app.state.session_factory() as session:
        session.get(Restaurant, "R001").is_open = False
        session.commit()
    try:
        r_closed = client.post("/api/orders", json={"confirmation_id": p4["confirmation_id"]}, headers=h4)
        assert r_closed.status_code == 409
        assert r_closed.json()["error"]["code"] == "RESTAURANT_CLOSED"
    finally:
        with app.state.session_factory() as session:
            session.get(Restaurant, "R001").is_open = True
            session.commit()

    # E) User diet narrowed after preview -> DIET_CONFLICT
    h5 = _auth(client, diet="veg", city="Bengaluru")
    p5 = _add_and_preview(client, h5, "D0001", quantity=1)  # D0001 is veg, non-Jain
    client.post("/api/orders/confirm", json={"confirmation_id": p5["confirmation_id"]}, headers=h5)
    uid5 = client.get("/api/auth/me", headers=h5).json()["id"]
    with app.state.session_factory() as session:
        session.get(User, uid5).diet = "jain"
        session.commit()
    r_diet = client.post("/api/orders", json={"confirmation_id": p5["confirmation_id"]}, headers=h5)
    assert r_diet.status_code == 409
    assert r_diet.json()["error"]["code"] == "DIET_CONFLICT"


def test_over_2000_requires_two_step_reconfirmation(order_app) -> None:
    client, _app, _settings = order_app
    headers = _auth(client, diet="veg", city="Bengaluru", budget=500)

    # 7 * Rs 343 = Rs 2,401 subtotal > Rs 2,000 threshold (and > budget 500)
    preview = _add_and_preview(client, headers, "D0001", quantity=7)
    raw = preview["confirmation_id"]
    assert preview["subtotal"] == 2401
    assert preview["requires_reconfirmation"] is True
    assert preview["budget_exceeded"] is True

    # Cannot skip directly to reconfirm before initial confirmation
    skip = client.post("/api/orders/confirm", json={"confirmation_id": raw, "reconfirm": True}, headers=headers)
    assert skip.status_code == 409
    assert skip.json()["error"]["code"] == "INITIAL_CONFIRMATION_REQUIRED"

    # First confirmation alone is NOT enough to place
    c1 = client.post("/api/orders/confirm", json={"confirmation_id": raw, "reconfirm": False}, headers=headers)
    assert c1.status_code == 200
    assert c1.json()["confirmation_status"] == "confirmed"
    assert c1.json()["ready_to_place"] is False

    blocked = client.post("/api/orders", json={"confirmation_id": raw}, headers=headers)
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "RECONFIRMATION_REQUIRED"

    # Second explicit reconfirmation enables placement
    c2 = client.post("/api/orders/confirm", json={"confirmation_id": raw, "reconfirm": True}, headers=headers)
    assert c2.status_code == 200
    assert c2.json()["confirmation_status"] == "reconfirmed"
    assert c2.json()["ready_to_place"] is True

    placed = client.post("/api/orders", json={"confirmation_id": raw}, headers=headers)
    assert placed.status_code == 201
    assert placed.json()["total"] == preview["total"]


def test_concurrent_placement_creates_exactly_one_order(order_app) -> None:
    client, app, _settings = order_app
    headers = _auth(client, diet="veg", city="Bengaluru")
    preview = _add_and_preview(client, headers, "D0001", quantity=1)
    raw = preview["confirmation_id"]
    client.post("/api/orders/confirm", json={"confirmation_id": raw}, headers=headers)

    def _attempt(_idx: int) -> int:
        with TestClient(app) as local_client:
            return local_client.post("/api/orders", json={"confirmation_id": raw}, headers=headers).status_code

    with ThreadPoolExecutor(max_workers=5) as pool:
        statuses = list(pool.map(_attempt, range(5)))

    assert statuses.count(201) == 1
    assert all(s in (201, 409) for s in statuses)

    with app.state.session_factory() as session:
        assert session.execute(select(func.count(Order.id))).scalar_one() == 1
        assert session.execute(select(func.count(OrderItem.id))).scalar_one() == 1


def test_tracking_isolation_and_cancellation_rules(order_app) -> None:
    client, app, _settings = order_app
    alice = _auth(client, diet="veg", city="Bengaluru")
    bob = _auth(client, diet="veg", city="Bengaluru")

    preview = _add_and_preview(client, alice, "D0001", quantity=1)
    raw = preview["confirmation_id"]
    client.post("/api/orders/confirm", json={"confirmation_id": raw}, headers=alice)
    placed = client.post("/api/orders", json={"confirmation_id": raw}, headers=alice).json()
    order_id = placed["id"]

    # Alice tracks her own order & sees it in list
    tracked = client.get(f"/api/orders/{order_id}", headers=alice)
    assert tracked.status_code == 200
    assert tracked.json()["id"] == order_id
    assert client.get("/api/orders", headers=alice).json()["total"] == 1

    # Bob cannot list, track, or cancel Alice's order (returns 404 to prevent enumeration)
    assert client.get("/api/orders", headers=bob).json()["total"] == 0
    assert client.get(f"/api/orders/{order_id}", headers=bob).status_code == 404
    assert client.post(f"/api/orders/{order_id}/cancel", json={"reason": "hijack"}, headers=bob).status_code == 404

    # Alice cancels placed order -> triggers simulated local full refund
    cancelled = client.post(
        f"/api/orders/{order_id}/cancel",
        json={"reason": "Changed my mind"},
        headers=alice,
    )
    assert cancelled.status_code == 200
    cb = cancelled.json()
    assert cb["status"] == "cancelled"
    assert cb["already_cancelled"] is False
    assert cb["refund_status"] == "processed"
    assert cb["refund"] is not None
    assert cb["refund"]["amount"] == cb["total"]
    assert cb["refund"]["processor"] == "simulated_local"
    assert cb["refund"]["is_simulated"] is True
    assert cb["refund"]["reference_id"].startswith("rfnd_sim_")
    assert cb["cancel_reason"] == "Changed my mind"

    # Repeated cancel is idempotent and returns the EXACT same refund record
    cancelled_again = client.post(f"/api/orders/{order_id}/cancel", json={}, headers=alice)
    assert cancelled_again.status_code == 200
    cab = cancelled_again.json()
    assert cab["status"] == "cancelled"
    assert cab["already_cancelled"] is True
    assert cab["refund_status"] == "processed"
    assert cab["refund"]["id"] == cb["refund"]["id"]
    assert cab["refund"]["reference_id"] == cb["refund"]["reference_id"]

    # Non-cancellable state (e.g., preparing / out_for_delivery / delivered) rejected with 409
    with app.state.session_factory() as session:
        session.get(Order, order_id).status = "out_for_delivery"
        session.commit()
    not_allowed = client.post(f"/api/orders/{order_id}/cancel", json={}, headers=alice)
    assert not_allowed.status_code == 409
    assert not_allowed.json()["error"]["code"] == "ORDER_NOT_CANCELLABLE"


def test_transaction_rollback_leaves_confirmation_and_cart_intact(order_app, monkeypatch) -> None:
    client, app, _settings = order_app
    headers = _auth(client, diet="veg", city="Bengaluru")
    preview = _add_and_preview(client, headers, "D0001", quantity=1)
    raw = preview["confirmation_id"]
    client.post("/api/orders/confirm", json={"confirmation_id": raw}, headers=headers)

    from backend.routers import orders as orders_mod

    orig_log = orders_mod._log_audit

    def _boom_audit(db, **kwargs):
        if kwargs.get("action") == "order_placed":
            raise RuntimeError("simulated DB failure before commit")
        return orig_log(db, **kwargs)

    monkeypatch.setattr(orders_mod, "_log_audit", _boom_audit)

    with TestClient(app, raise_server_exceptions=False) as fail_client:
        resp = fail_client.post("/api/orders", json={"confirmation_id": raw}, headers=headers)
        assert resp.status_code == 500
        assert "simulated DB failure" not in resp.text

    # Verify rollback: zero orders created, confirmation NOT consumed, cart STILL active
    with app.state.session_factory() as session:
        assert session.execute(select(func.count(Order.id))).scalar_one() == 0
        stored = session.get(OrderConfirmation, hash_confirmation_id(raw))
        assert stored is not None and stored.status == "confirmed" and stored.consumed_at is None
        cart = session.get(Cart, preview["cart_id"])
        assert cart is not None and cart.status == "active"
