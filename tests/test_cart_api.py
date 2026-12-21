"""Tests for M2 Stage 2C: cart management, safety policy reuse, isolation, and pricing."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.config import Settings
from backend.main import create_app
from backend.models import Address, Cart, Dish, OrderConfirmation, User
from backend.seed import seed_database
from backend.utils import calculate_delivery_fee, calculate_order_totals, haversine_km

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATASET_DIR = PROJECT_ROOT / "twiggy_genie_v1"
TEST_SECRET = "test-jwt-secret-stage-2c-at-least-32-chars-long"


@pytest.fixture()
def cart_app(tmp_path: Path):
    db_path = tmp_path / "cart.db"
    settings = Settings(
        app_env="test",
        database_url=f"sqlite:///{db_path.as_posix()}",
        dataset_dir=DATASET_DIR,
        tax_rate_percent=5.0,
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
) -> dict[str, str]:
    r = client.post(
        "/api/eval/token",
        json={"diet": diet, "allergens": allergens or [], "city": city, "budget": 1000},
    )
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _find_dish(app, *, restaurant_id: str | None = None, name_contains: str | None = None, veg_type: str | None = None) -> Dish:
    with app.state.session_factory() as session:
        stmt = select(Dish)
        if restaurant_id:
            stmt = stmt.where(Dish.restaurant_id == restaurant_id)
        if veg_type:
            stmt = stmt.where(Dish.veg_type == veg_type)
        for d in session.execute(stmt.order_by(Dish.id)).scalars().all():
            if name_contains is None or name_contains.lower() in d.name.lower():
                return d
    raise AssertionError("Expected matching dish not found in seeded DB")


def test_cart_requires_auth_and_scope(cart_app) -> None:
    client, _app, _settings = cart_app
    assert client.get("/api/cart").status_code == 401
    assert client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1}).status_code == 401
    assert client.patch("/api/cart/items/D0001", json={"quantity": 2}).status_code == 401
    assert client.delete("/api/cart/items/D0001").status_code == 401
    assert client.delete("/api/cart").status_code == 401

    paths = set(client.get("/openapi.json").json()["paths"].keys())
    assert "/api/cart" in paths
    assert "/api/cart/items" in paths


def test_empty_cart_add_repeat_update_remove_and_clear(cart_app) -> None:
    client, app, settings = cart_app
    headers = _auth(client, diet="veg", city="Bengaluru")

    # Initially empty cart
    empty = client.get("/api/cart", headers=headers)
    assert empty.status_code == 200
    eb = empty.json()
    assert eb["items"] == []
    assert eb["subtotal"] == 0 and eb["delivery_fee"] == 0 and eb["tax"] == 0 and eb["total"] == 0

    # Add D0001 (R001, Mysore Masala Dosa, veg, Rs 343, allergens=[])
    added = client.post(
        "/api/cart/items",
        json={"dish_id": "D0001", "restaurant_id": "R001", "quantity": 1},
        headers=headers,
    )
    assert added.status_code == 200
    b1 = added.json()
    assert b1["cart_id"] is not None
    assert b1["version"] == 2
    assert b1["restaurant"]["id"] == "R001"
    assert len(b1["items"]) == 1
    item = b1["items"][0]
    assert item["dish_id"] == "D0001"
    assert item["quantity"] == 1
    assert item["unit_price"] == 343
    assert item["line_subtotal"] == 343
    # Empty allergen metadata is flagged explicitly
    assert item["allergen_metadata_empty"] is True
    assert "ALLERGEN_METADATA_EMPTY" in item["safety_flags"]

    # Verify exact DB-derived subtotal, distance-tiered delivery fee, 5% ROUND_HALF_UP tax, total
    with app.state.session_factory() as session:
        user_id = client.get("/api/auth/me", headers=headers).json()["id"]
        addr = session.execute(select(Address).where(Address.user_id == user_id)).scalar_one()
        from backend.models import Restaurant

        r001 = session.get(Restaurant, "R001")
        dist = haversine_km(r001.lat, r001.lng, addr.lat, addr.lng)
        expected_fee = calculate_delivery_fee(dist, settings)
    exp_sub, exp_fee, exp_tax, exp_total = calculate_order_totals(343, expected_fee, settings)
    assert (b1["subtotal"], b1["delivery_fee"], b1["tax"], b1["total"]) == (
        exp_sub,
        exp_fee,
        exp_tax,
        exp_total,
    )

    # Repeated addition increments quantity (1 + 2 = 3)
    repeated = client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 2}, headers=headers)
    assert repeated.status_code == 200
    b2 = repeated.json()
    assert b2["items"][0]["quantity"] == 3
    assert b2["items"][0]["line_subtotal"] == 343 * 3
    assert b2["version"] == 3

    # Update quantity explicitly
    updated = client.patch("/api/cart/items/D0001", json={"quantity": 2}, headers=headers)
    assert updated.status_code == 200
    assert updated.json()["items"][0]["quantity"] == 2
    assert updated.json()["subtotal"] == 686
    assert updated.json()["version"] == 4

    # Remove item resets restaurant_id
    removed = client.delete("/api/cart/items/D0001", headers=headers)
    assert removed.status_code == 200
    assert removed.json()["items"] == []
    assert removed.json()["restaurant"] is None
    assert removed.json()["total"] == 0

    # Add again and clear cart
    client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=headers)
    cleared = client.delete("/api/cart", headers=headers)
    assert cleared.status_code == 200
    assert cleared.json()["items"] == []
    assert cleared.json()["restaurant"] is None


def test_invalid_dish_mismatch_closed_and_bad_quantities(cart_app) -> None:
    client, app, _settings = cart_app
    headers = _auth(client, diet="nonveg", city="Bengaluru")

    # Unknown dish
    r_unknown = client.post("/api/cart/items", json={"dish_id": "D9999", "quantity": 1}, headers=headers)
    assert r_unknown.status_code == 404
    assert r_unknown.json()["error"]["code"] == "DISH_NOT_FOUND"

    # Dish / restaurant mismatch (D0001 belongs to R001, not R002)
    r_mismatch = client.post(
        "/api/cart/items",
        json={"dish_id": "D0001", "restaurant_id": "R002", "quantity": 1},
        headers=headers,
    )
    assert r_mismatch.status_code == 409
    assert r_mismatch.json()["error"]["code"] == "DISH_RESTAURANT_MISMATCH"

    # Closed restaurant rejected (R013 has is_open=False)
    closed_dish = _find_dish(app, restaurant_id="R013")
    r_closed = client.post(
        "/api/cart/items",
        json={"dish_id": closed_dish.id, "restaurant_id": "R013", "quantity": 1},
        headers=headers,
    )
    assert r_closed.status_code == 409
    assert r_closed.json()["error"]["code"] == "RESTAURANT_CLOSED"

    # Invalid quantities (0, -1, >50)
    for bad_qty in (0, -2, 51):
        assert (
            client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": bad_qty}, headers=headers).status_code
            == 422
        )

    # Spoofed price / user_id rejected (extra="forbid")
    assert (
        client.post(
            "/api/cart/items",
            json={"dish_id": "D0001", "quantity": 1, "unit_price": 1},
            headers=headers,
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/cart/items",
            json={"dish_id": "D0001", "quantity": 1, "user_id": "other-user"},
            headers=headers,
        ).status_code
        == 422
    )

    # Cumulative quantity exceeding cap (50) rejected without mutating existing item
    client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 40}, headers=headers)
    over = client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 15}, headers=headers)
    assert over.status_code == 422
    assert over.json()["error"]["code"] == "QUANTITY_LIMIT_EXCEEDED"
    assert client.get("/api/cart", headers=headers).json()["items"][0]["quantity"] == 40

    # Patch quantity 0 or negative rejected
    assert client.patch("/api/cart/items/D0001", json={"quantity": 0}, headers=headers).status_code == 422
    assert client.patch("/api/cart/items/D0001", json={"quantity": -1}, headers=headers).status_code == 422


def test_multi_restaurant_cart_and_replace_flag(cart_app) -> None:
    client, app, _settings = cart_app
    headers = _auth(client, diet="nonveg", city="Bengaluru")
    r002_dish = _find_dish(app, restaurant_id="R002")

    client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=headers)
    conflict = client.post("/api/cart/items", json={"dish_id": r002_dish.id, "quantity": 1}, headers=headers)
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "MULTI_RESTAURANT_CART"

    switched = client.post(
        "/api/cart/items",
        json={"dish_id": r002_dish.id, "quantity": 2, "replace_cart": True},
        headers=headers,
    )
    assert switched.status_code == 200
    body = switched.json()
    assert body["restaurant"]["id"] == "R002"
    assert len(body["items"]) == 1
    assert body["items"][0]["dish_id"] == r002_dish.id
    assert body["items"][0]["quantity"] == 2


def test_diet_allergen_outside_taxonomy_and_empty_metadata_enforcement(cart_app) -> None:
    client, app, _settings = cart_app

    brownie = _find_dish(app, restaurant_id="R007", name_contains="Chocolate Brownie")
    chicken = _find_dish(app, restaurant_id="R001", veg_type="nonveg")
    lemon_rice = _find_dish(app, restaurant_id="R001", name_contains="Lemon Rice")
    fish_fry = _find_dish(app, restaurant_id="R015", name_contains="Fish Fry")

    # 1) veg rejects egg (Chocolate Brownie) and nonveg (Chettinad Chicken)
    veg_h = _auth(client, diet="veg")
    assert client.post("/api/cart/items", json={"dish_id": brownie.id}, headers=veg_h).json()["error"]["code"] == "DIET_CONFLICT"
    assert client.post("/api/cart/items", json={"dish_id": chicken.id}, headers=veg_h).json()["error"]["code"] == "DIET_CONFLICT"

    # 2) jain rejects non-Jain veg (D0001 Mysore Masala Dosa) and accepts Jain safe item
    jain_h = _auth(client, diet="jain", allergens=["peanut"])
    r_nonjain = client.post("/api/cart/items", json={"dish_id": "D0001"}, headers=jain_h)
    assert r_nonjain.status_code == 409 and r_nonjain.json()["error"]["code"] == "DIET_CONFLICT"
    assert len(r_nonjain.json()["error"]["details"]["alternatives"]) >= 1

    # 3) Known allergen conflict on Jain item (Lemon Rice has peanut)
    r_peanut = client.post("/api/cart/items", json={"dish_id": lemon_rice.id}, headers=jain_h)
    assert r_peanut.status_code == 409
    assert r_peanut.json()["error"]["code"] == "ALLERGEN_CONFLICT"
    assert "peanut" in r_peanut.json()["error"]["details"]["allergen_conflicts"]

    # 4) eggetarian allows Chocolate Brownie (egg) and blocks nonveg
    egg_h = _auth(client, diet="eggetarian")
    assert client.post("/api/cart/items", json={"dish_id": brownie.id}, headers=egg_h).status_code == 200
    assert client.post("/api/cart/items", json={"dish_id": chicken.id}, headers=egg_h).status_code == 409

    # 5) nonveg allows chicken
    nv_h = _auth(client, diet="nonveg")
    assert client.post("/api/cart/items", json={"dish_id": chicken.id}, headers=nv_h).status_code == 200

    # 6) Outside-taxonomy allergen (fish): never marked safe even when allergens=[]
    fish_h = _auth(client, diet="nonveg", allergens=["fish"], city="Delhi")
    r_fish = client.post("/api/cart/items", json={"dish_id": fish_fry.id}, headers=fish_h)
    assert r_fish.status_code == 200
    fb = r_fish.json()
    assert fb["safety_status"] == "unverified"
    assert fb["items"][0]["profile_safe"] is False
    assert fb["items"][0]["allergen_metadata_empty"] is True
    assert "ALLERGEN_UNVERIFIED" in fb["items"][0]["safety_flags"]
    assert "ALLERGEN_METADATA_EMPTY" in fb["items"][0]["safety_flags"]
    assert any("unverified" in w.lower() for w in fb["safety_warnings"])


def test_cross_user_cart_isolation(cart_app) -> None:
    client, _app, _settings = cart_app
    alice = _auth(client, diet="veg", city="Bengaluru")
    bob = _auth(client, diet="nonveg", city="Mumbai")

    client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 2}, headers=alice)

    # Bob sees an empty cart, cannot update or delete Alice's item
    assert client.get("/api/cart", headers=bob).json()["items"] == []
    assert client.patch("/api/cart/items/D0001", json={"quantity": 1}, headers=bob).status_code == 404
    assert client.delete("/api/cart/items/D0001", headers=bob).status_code == 404
    client.delete("/api/cart", headers=bob)

    # Alice's cart remains untouched
    alice_cart = client.get("/api/cart", headers=alice).json()
    assert len(alice_cart["items"]) == 1
    assert alice_cart["items"][0]["quantity"] == 2


def test_cart_mutation_invalidates_pending_confirmations(cart_app) -> None:
    client, app, _settings = cart_app
    headers = _auth(client, diet="veg", city="Bengaluru")

    added = client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=headers).json()
    cart_id = added["cart_id"]

    with app.state.session_factory() as session:
        user_id = client.get("/api/auth/me", headers=headers).json()["id"]
        addr = session.execute(select(Address).where(Address.user_id == user_id)).scalar_one()
        session.add(
            OrderConfirmation(
                id="conf_active_cart_test",
                user_id=user_id,
                cart_id=cart_id,
                address_id=addr.id,
                cart_hash="c" * 64,
                cart_version=added["version"],
                subtotal=added["subtotal"],
                delivery_fee=added["delivery_fee"],
                tax=added["tax"],
                quoted_total=added["total"],
                requires_reconfirmation=False,
                status="pending",
                expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
            )
        )
        session.commit()

    # Mutating cart must bump version and mark pending confirmation invalidated atomically
    updated = client.patch("/api/cart/items/D0001", json={"quantity": 3}, headers=headers).json()
    assert updated["version"] == added["version"] + 1

    with app.state.session_factory() as session:
        conf = session.get(OrderConfirmation, "conf_active_cart_test")
        assert conf is not None
        assert conf.status == "invalidated"
