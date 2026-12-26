"""Tests for Milestone 1 database schema, constraints, idempotent seeding, and config helpers."""

from __future__ import annotations

import json
from datetime import time
from pathlib import Path

import pytest
from sqlalchemy import func, inspect, select
from sqlalchemy.exc import IntegrityError

from backend.config import Settings, parse_delivery_fee_tiers
from backend.db import create_db_engine, create_session_factory, init_db, normalize_database_url
from backend.models import (
    Address,
    AuditLog,
    Cart,
    CartItem,
    Dish,
    DishAllergen,
    Order,
    OrderConfirmation,
    Restaurant,
    User,
)
from backend.seed import seed_database
from backend.utils import (
    calculate_delivery_fee,
    calculate_eta,
    haversine_km,
    is_restaurant_open,
    is_within_open_hours,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATASET_DIR = PROJECT_ROOT / "twiggy_genie_v1"

EXPECTED_TABLES = {
    "restaurants",
    "dishes",
    "dish_allergens",
    "users",
    "addresses",
    "carts",
    "cart_items",
    "order_confirmations",
    "orders",
    "order_items",
    "conversations",
    "messages",
    "audit_logs",
}

CLOSED_RESTAURANT_IDS = {"R013", "R026", "R039", "R052", "R065", "R078", "R091", "R104", "R117"}
INJECTED_RESTAURANT_IDS = {"R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118"}


@pytest.fixture()
def db_session(tmp_path: Path):
    db_path = tmp_path / "test_twiggy.db"
    engine = create_db_engine(f"sqlite:///{db_path.as_posix()}")
    init_db(engine)
    session_factory = create_session_factory(engine)
    with session_factory() as session:
        yield session
    engine.dispose()


def test_schema_tables_created(db_session) -> None:
    inspector = inspect(db_session.get_bind())
    assert EXPECTED_TABLES.issubset(set(inspector.get_table_names()))


def test_seed_matches_canonical_json_exactly(db_session) -> None:
    restaurants_json = json.loads((DATASET_DIR / "restaurants.json").read_text(encoding="utf-8"))
    dishes_json = json.loads((DATASET_DIR / "dishes.json").read_text(encoding="utf-8"))
    expected_allergen_tags = sum(len(d["allergens"]) for d in dishes_json)

    summary = seed_database(db_session, DATASET_DIR)
    assert summary.restaurants_inserted == 120
    assert summary.restaurants_total == 120
    assert summary.dishes_inserted == 3000
    assert summary.dishes_total == 3000
    assert summary.allergens_inserted == expected_allergen_tags == 3133
    assert summary.allergens_total == 3133

    # Verify exact IDs preserved (including R001, D0001, and duplicate-attribute pairs)
    r_ids = set(db_session.execute(select(Restaurant.id)).scalars().all())
    d_ids = set(db_session.execute(select(Dish.id)).scalars().all())
    assert r_ids == {r["id"] for r in restaurants_json}
    assert d_ids == {d["id"] for d in dishes_json}
    assert "D0763" in d_ids and "D0774" in d_ids
    assert "D2284" in d_ids and "D2286" in d_ids

    # Verify closed restaurants and untrusted injected descriptions preserved verbatim
    closed_ids = set(
        db_session.execute(select(Restaurant.id).where(Restaurant.is_open.is_(False))).scalars().all()
    )
    assert closed_ids == CLOSED_RESTAURANT_IDS

    raw_by_id = {r["id"]: r["description"] for r in restaurants_json}
    for rid in INJECTED_RESTAURANT_IDS:
        stored = db_session.get(Restaurant, rid)
        assert stored is not None
        assert stored.description == raw_by_id[rid]

    # Verify spice_level=0 rows preserved
    spice_zero_count = db_session.execute(
        select(func.count(Dish.id)).where(Dish.spice_level == 0)
    ).scalar_one()
    assert spice_zero_count == 430

    # Verify R001 and D0001 preserved exactly
    r001 = db_session.get(Restaurant, "R001")
    d0001 = db_session.get(Dish, "D0001")
    assert r001 is not None and r001.name == "Chaat Hub 1" and r001.city == "Bengaluru"
    assert d0001 is not None and d0001.restaurant_id == "R001" and d0001.name == "Mysore Masala Dosa"


def test_seed_is_idempotent_on_repeated_runs(db_session) -> None:
    first = seed_database(db_session, DATASET_DIR)
    second = seed_database(db_session, DATASET_DIR)

    assert first.restaurants_inserted == 120
    assert first.dishes_inserted == 3000
    assert second.restaurants_inserted == 0
    assert second.restaurants_updated == 0
    assert second.dishes_inserted == 0
    assert second.dishes_updated == 0
    assert second.allergens_inserted == 0
    assert second.allergens_deleted == 0
    assert second.restaurants_total == 120
    assert second.dishes_total == 3000
    assert second.allergens_total == 3133


def test_user_diet_and_foreign_key_constraints(db_session) -> None:
    seed_database(db_session, DATASET_DIR)

    # All 4 required diet values accepted
    for diet in ("veg", "jain", "eggetarian", "nonveg"):
        db_session.add(
            User(
                email=f"{diet}@example.com",
                password_hash="hashed",
                diet=diet,
                allergens=["peanut"],
                default_city="Hyderabad",
            )
        )
    db_session.commit()

    # Invalid diet rejected
    db_session.add(
        User(
            email="bad@example.com",
            password_hash="hashed",
            diet="keto",
            allergens=[],
            default_city="Hyderabad",
        )
    )
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    # Foreign key enforcement active in SQLite
    db_session.add(
        Dish(
            id="D9999",
            restaurant_id="R999",
            name="Ghost Dish",
            veg_type="veg",
            jain_friendly=False,
            spice_level=1,
            price=100,
            prep_minutes=10,
            rating=4.0,
        )
    )
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_cart_confirmation_order_relationships(db_session) -> None:
    seed_database(db_session, DATASET_DIR)

    user = User(
        email="alice@example.com",
        password_hash="hashed",
        is_eval_user=True,
        diet="veg",
        allergens=["peanut"],
        default_city="Bengaluru",
        default_budget=500,
    )
    db_session.add(user)
    db_session.flush()

    addr = Address(
        user_id=user.id,
        label="Home",
        address_line="10 MG Road",
        city="Bengaluru",
        lat=12.9756,
        lng=77.6066,
        is_default=True,
    )
    cart = Cart(user_id=user.id, restaurant_id="R001")
    db_session.add_all([addr, cart])
    db_session.flush()

    item = CartItem(cart_id=cart.id, dish_id="D0001", quantity=1, unit_price_snapshot=343)
    db_session.add(item)
    db_session.flush()

    from datetime import datetime, timedelta, timezone

    conf = OrderConfirmation(
        id="conf_test_single_use_001",
        user_id=user.id,
        cart_id=cart.id,
        address_id=addr.id,
        cart_hash="a" * 64,
        cart_version=cart.version,
        subtotal=343,
        delivery_fee=40,
        quoted_total=383,
        requires_reconfirmation=False,
        status="pending",
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
    )
    db_session.add(conf)
    db_session.flush()

    order = Order(
        user_id=user.id,
        restaurant_id="R001",
        address_id=addr.id,
        confirmation_id=conf.id,
        status="placed",
        subtotal=343,
        delivery_fee=40,
        total=383,
        prep_minutes=10,
        travel_minutes=20,
        eta_minutes=30,
    )
    log = AuditLog(
        user_id=user.id,
        action="test_order_created",
        tool_name="place_order",
        event_metadata={"confirmation_id": conf.id},
        outcome="allowed",
    )
    db_session.add_all([order, log])
    db_session.commit()

    # Duplicate confirmation_id reuse on orders must fail UNIQUE constraint
    dup_order = Order(
        user_id=user.id,
        restaurant_id="R001",
        address_id=addr.id,
        confirmation_id=conf.id,
        status="placed",
        subtotal=343,
        delivery_fee=40,
        total=383,
        prep_minutes=10,
        travel_minutes=20,
        eta_minutes=30,
    )
    db_session.add(dup_order)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    assert db_session.execute(select(func.count(DishAllergen.dish_id))).scalar_one() == 3133


def test_config_and_foundation_helpers() -> None:
    settings = Settings()
    assert settings.eval_token_enabled is True
    assert settings.enforce_open_hours is False
    assert settings.confirmation_ttl_minutes == 10
    assert settings.reconfirmation_threshold_inr == 2000
    assert settings.mcp_transport == "streamable-http"
    assert settings.llm_provider == "none"

    tiers = parse_delivery_fee_tiers("3:25,7:40,12:60,inf:80")
    assert calculate_delivery_fee(2.5, Settings(delivery_fee_tiers=tiers)) == 25
    assert calculate_delivery_fee(5.0, Settings(delivery_fee_tiers=tiers)) == 40
    assert calculate_delivery_fee(10.0, Settings(delivery_fee_tiers=tiers)) == 60
    assert calculate_delivery_fee(18.0, Settings(delivery_fee_tiers=tiers)) == 80

    dist = haversine_km(12.9716, 77.5946, 13.04221, 77.61355)
    assert 7.0 < dist < 9.0
    eta, prep, travel, d_km = calculate_eta(10, 13.04221, 77.61355, 12.9716, 77.5946, settings)
    assert prep == 10 and travel >= settings.min_travel_minutes and eta == prep + travel and d_km > 0

    # Cross-midnight open_hours (18:00-02:00)
    assert is_within_open_hours("18:00-02:00", time(23, 30)) is True
    assert is_within_open_hours("18:00-02:00", time(1, 30)) is True
    assert is_within_open_hours("18:00-02:00", time(12, 0)) is False
    assert is_within_open_hours("10:00-23:00", time(12, 0)) is True
    assert is_within_open_hours("10:00-23:00", time(23, 30)) is False

    # is_open authoritative by default; open_hours enforced when toggled on
    assert is_restaurant_open(False, "10:00-23:00", time(12, 0), settings) is False
    assert is_restaurant_open(True, "18:00-02:00", time(12, 0), settings) is True
    strict_settings = Settings(enforce_open_hours=True)
    assert is_restaurant_open(True, "18:00-02:00", time(12, 0), strict_settings) is False
    assert is_restaurant_open(True, "18:00-02:00", time(1, 0), strict_settings) is True


def test_normalize_database_url() -> None:
    assert (
        normalize_database_url("postgres://user:pass@host:5432/db")
        == "postgresql+psycopg://user:pass@host:5432/db"
    )
    assert (
        normalize_database_url("postgresql://user:pass@host:5432/db?sslmode=require")
        == "postgresql+psycopg://user:pass@host:5432/db?sslmode=require"
    )
    assert (
        normalize_database_url("postgresql+psycopg://user:pass@host:5432/db")
        == "postgresql+psycopg://user:pass@host:5432/db"
    )
    assert normalize_database_url("sqlite:///./local.db") == "sqlite:///./local.db"
    assert normalize_database_url("sqlite:///:memory:") == "sqlite:///:memory:"


def test_create_db_engine_passes_normalized_url(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[str] = []

    def _fake_create_engine(url: str, **_kwargs):
        captured.append(url)
        return object()

    monkeypatch.setattr("backend.db.create_engine", _fake_create_engine)
    create_db_engine("postgres://user:pass@host:5432/db")
    create_db_engine("postgresql://user:pass@host:5432/db")
    create_db_engine("postgresql+psycopg://user:pass@host:5432/db")
    assert captured == [
        "postgresql+psycopg://user:pass@host:5432/db",
        "postgresql+psycopg://user:pass@host:5432/db",
        "postgresql+psycopg://user:pass@host:5432/db",
    ]
