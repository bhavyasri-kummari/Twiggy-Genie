"""Tests for M2 Stage 1: configurable tax rate, rounding, totals, and explicit migrations."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from backend.config import Settings
from backend.db import create_db_engine, create_session_factory, init_db
from backend.migrations import build_add_tax_column_sql, run_migrations
from backend.models import (
    Address,
    Cart,
    CartItem,
    Order,
    OrderConfirmation,
    User,
)
from backend.seed import seed_database
from backend.utils import calculate_order_totals, calculate_tax

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATASET_DIR = PROJECT_ROOT / "twiggy_genie_v1"


def _create_legacy_m1_sqlite_db(db_path: Path) -> None:
    """Create a pre-tax M1 SQLite schema matching the original database and seed sample rows."""
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(
        """
        CREATE TABLE restaurants (
            id VARCHAR(16) PRIMARY KEY,
            name VARCHAR(200) NOT NULL,
            city VARCHAR(100) NOT NULL,
            cuisine VARCHAR(100) NOT NULL,
            description TEXT NOT NULL,
            lat FLOAT NOT NULL,
            lng FLOAT NOT NULL,
            rating FLOAT NOT NULL,
            open_hours VARCHAR(32) NOT NULL,
            is_open BOOLEAN NOT NULL,
            price_band INTEGER NOT NULL
        );
        CREATE TABLE dishes (
            id VARCHAR(16) PRIMARY KEY,
            restaurant_id VARCHAR(16) NOT NULL REFERENCES restaurants(id),
            name VARCHAR(200) NOT NULL,
            veg_type VARCHAR(16) NOT NULL,
            jain_friendly BOOLEAN NOT NULL,
            spice_level INTEGER NOT NULL,
            price INTEGER NOT NULL,
            prep_minutes INTEGER NOT NULL,
            rating FLOAT NOT NULL
        );
        CREATE TABLE users (
            id VARCHAR(36) PRIMARY KEY,
            email VARCHAR(255) NOT NULL UNIQUE,
            password_hash VARCHAR(255) NOT NULL,
            is_eval_user BOOLEAN NOT NULL,
            diet VARCHAR(16) NOT NULL,
            allergens JSON NOT NULL,
            default_city VARCHAR(100) NOT NULL,
            default_budget INTEGER,
            created_at DATETIME NOT NULL
        );
        CREATE TABLE addresses (
            id VARCHAR(36) PRIMARY KEY,
            user_id VARCHAR(36) NOT NULL REFERENCES users(id),
            label VARCHAR(80) NOT NULL,
            address_line VARCHAR(300) NOT NULL,
            city VARCHAR(100) NOT NULL,
            lat FLOAT NOT NULL,
            lng FLOAT NOT NULL,
            is_default BOOLEAN NOT NULL
        );
        CREATE TABLE carts (
            id VARCHAR(36) PRIMARY KEY,
            user_id VARCHAR(36) NOT NULL REFERENCES users(id),
            restaurant_id VARCHAR(16) REFERENCES restaurants(id),
            version INTEGER NOT NULL,
            status VARCHAR(20) NOT NULL,
            updated_at DATETIME NOT NULL
        );
        CREATE TABLE order_confirmations (
            id VARCHAR(64) PRIMARY KEY,
            user_id VARCHAR(36) NOT NULL REFERENCES users(id),
            cart_id VARCHAR(36) NOT NULL REFERENCES carts(id),
            address_id VARCHAR(36) NOT NULL REFERENCES addresses(id),
            cart_hash VARCHAR(64) NOT NULL,
            cart_version INTEGER NOT NULL,
            subtotal INTEGER NOT NULL,
            delivery_fee INTEGER NOT NULL,
            quoted_total INTEGER NOT NULL,
            requires_reconfirmation BOOLEAN NOT NULL,
            user_confirmed BOOLEAN NOT NULL,
            user_reconfirmed BOOLEAN NOT NULL,
            status VARCHAR(20) NOT NULL,
            expires_at DATETIME NOT NULL,
            created_at DATETIME NOT NULL,
            consumed_at DATETIME
        );
        CREATE TABLE orders (
            id VARCHAR(36) PRIMARY KEY,
            user_id VARCHAR(36) NOT NULL REFERENCES users(id),
            restaurant_id VARCHAR(16) NOT NULL REFERENCES restaurants(id),
            address_id VARCHAR(36) NOT NULL REFERENCES addresses(id),
            confirmation_id VARCHAR(64) NOT NULL UNIQUE REFERENCES order_confirmations(id),
            status VARCHAR(24) NOT NULL,
            subtotal INTEGER NOT NULL,
            delivery_fee INTEGER NOT NULL,
            total INTEGER NOT NULL,
            prep_minutes INTEGER NOT NULL,
            travel_minutes INTEGER NOT NULL,
            eta_minutes INTEGER NOT NULL,
            idempotency_key VARCHAR(128),
            cancel_reason VARCHAR(300),
            created_at DATETIME NOT NULL,
            updated_at DATETIME NOT NULL
        );
        """
    )
    now = "2026-12-21T07:00:00+00:00"
    conn.execute(
        "INSERT INTO restaurants VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        ("R001", "Chaat Hub 1", "Bengaluru", "South Indian", "desc", 13.04221, 77.61355, 4.7, "10:00-23:00", 1, 2),
    )
    conn.execute(
        "INSERT INTO dishes VALUES (?,?,?,?,?,?,?,?,?)",
        ("D0001", "R001", "Mysore Masala Dosa", "veg", 0, 4, 343, 10, 4.1),
    )
    conn.execute(
        "INSERT INTO users VALUES (?,?,?,?,?,?,?,?,?)",
        ("user-1", "legacy@example.com", "hashed", 1, "veg", "[]", "Bengaluru", 500, now),
    )
    conn.execute(
        "INSERT INTO addresses VALUES (?,?,?,?,?,?,?,?)",
        ("addr-1", "user-1", "Home", "10 MG Road", "Bengaluru", 12.9756, 77.6066, 1),
    )
    conn.execute(
        "INSERT INTO carts VALUES (?,?,?,?,?,?)",
        ("cart-1", "user-1", "R001", 1, "checked_out", now),
    )
    conn.execute(
        "INSERT INTO order_confirmations VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("conf-legacy-1", "user-1", "cart-1", "addr-1", "h" * 64, 1, 343, 40, 383, 0, 1, 0, "consumed", now, now, now),
    )
    conn.execute(
        "INSERT INTO orders VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("order-legacy-1", "user-1", "R001", "addr-1", "conf-legacy-1", "placed", 343, 40, 383, 10, 20, 30, None, None, now, now),
    )
    conn.commit()
    conn.close()


def test_default_and_configured_tax_rate(monkeypatch: pytest.MonkeyPatch) -> None:
    defaults = Settings()
    assert defaults.tax_rate_percent == 0.0

    monkeypatch.delenv("TAX_RATE_PERCENT", raising=False)
    from_env_default = Settings.from_env(load_dotenv=False)
    assert from_env_default.tax_rate_percent == 0.0

    monkeypatch.setenv("TAX_RATE_PERCENT", "5.0")
    configured = Settings.from_env(load_dotenv=False)
    assert configured.tax_rate_percent == 5.0

    monkeypatch.setenv("TAX_RATE_PERCENT", "2.5")
    fractional = Settings.from_env(load_dotenv=False)
    assert fractional.tax_rate_percent == 2.5


def test_invalid_tax_rate_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError, match="non-negative"):
        Settings(tax_rate_percent=-1.0)

    with pytest.raises(ValueError, match="non-negative"):
        Settings(tax_rate_percent=float("nan"))

    with pytest.raises(ValueError, match="non-negative"):
        Settings(tax_rate_percent=float("inf"))

    monkeypatch.setenv("TAX_RATE_PERCENT", "-5")
    with pytest.raises(ValueError, match="non-negative"):
        Settings.from_env(load_dotenv=False)

    with pytest.raises(ValueError, match="non-negative"):
        calculate_tax(100, -2.5)

    with pytest.raises(ValueError, match="non-negative"):
        calculate_tax(-10, 5.0)


def test_tax_calculation_rounding_and_totals() -> None:
    # Zero tax rate (default)
    assert calculate_tax(343, 0.0) == 0
    assert calculate_tax(0, 5.0) == 0
    sub, fee, tax, total = calculate_order_totals(343, 40, Settings())
    assert (sub, fee, tax, total) == (343, 40, 0, 383)

    # Explicit ROUND_HALF_UP rounding policy checks:
    # 10 * 5% = 0.50 -> 1 (banker's rounding would give 0)
    assert calculate_tax(10, 5.0) == 1
    # 30 * 5% = 1.50 -> 2
    assert calculate_tax(30, 5.0) == 2
    # 333 * 5% = 16.65 -> 17
    assert calculate_tax(333, 5.0) == 17
    # 205 * 5% = 10.25 -> 10
    assert calculate_tax(205, 5.0) == 10
    # 100 * 18% = 18
    assert calculate_tax(100, 18.0) == 18

    # Tax applies to item subtotal only (excluding delivery fee)
    taxed_settings = Settings(tax_rate_percent=5.0)
    sub, fee, tax, total = calculate_order_totals(343, 40, taxed_settings)
    # 343 * 0.05 = 17.15 -> 17; total = 343 + 40 + 17 = 400
    assert (sub, fee, tax, total) == (343, 40, 17, 400)
    assert isinstance(tax, int) and isinstance(total, int)

    with pytest.raises(ValueError, match="non-negative"):
        calculate_order_totals(-1, 40, taxed_settings)
    with pytest.raises(ValueError, match="non-negative"):
        calculate_order_totals(100, -10, taxed_settings)


def test_migration_adds_tax_columns_and_preserves_legacy_rows(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy.db"
    _create_legacy_m1_sqlite_db(db_path)

    engine = create_db_engine(f"sqlite:///{db_path.as_posix()}")
    try:
        # Confirm pre-migration tables lack tax
        pre_inspector = inspect(engine)
        assert "tax" not in {c["name"] for c in pre_inspector.get_columns("order_confirmations")}
        assert "tax" not in {c["name"] for c in pre_inspector.get_columns("orders")}

        # Run migration first time
        first = run_migrations(engine)
        assert first.dialect == "sqlite"
        assert first.status == "migrated"
        assert set(first.columns_added) == {"order_confirmations.tax", "orders.tax"}
        assert first.columns_already_present == ()
        assert first.tables_missing == ()

        # Verify both tables now contain tax column
        post_inspector = inspect(engine)
        conf_cols = {c["name"]: c for c in post_inspector.get_columns("order_confirmations")}
        order_cols = {c["name"]: c for c in post_inspector.get_columns("orders")}
        assert "tax" in conf_cols and conf_cols["tax"]["nullable"] is False
        assert "tax" in order_cols and order_cols["tax"]["nullable"] is False

        # Verify existing rows and relationships preserved intact with tax = 0
        with engine.connect() as conn:
            conf_row = conn.execute(
                text(
                    "SELECT id, user_id, cart_id, address_id, subtotal, delivery_fee, tax, quoted_total "
                    "FROM order_confirmations WHERE id = 'conf-legacy-1'"
                )
            ).mappings().one()
            assert conf_row["user_id"] == "user-1"
            assert conf_row["cart_id"] == "cart-1"
            assert conf_row["address_id"] == "addr-1"
            assert conf_row["subtotal"] == 343
            assert conf_row["delivery_fee"] == 40
            assert conf_row["tax"] == 0
            assert conf_row["quoted_total"] == 383

            order_row = conn.execute(
                text(
                    "SELECT id, user_id, restaurant_id, confirmation_id, subtotal, delivery_fee, tax, total "
                    "FROM orders WHERE id = 'order-legacy-1'"
                )
            ).mappings().one()
            assert order_row["user_id"] == "user-1"
            assert order_row["restaurant_id"] == "R001"
            assert order_row["confirmation_id"] == "conf-legacy-1"
            assert order_row["subtotal"] == 343
            assert order_row["delivery_fee"] == 40
            assert order_row["tax"] == 0
            assert order_row["total"] == 383

        # Run migration second time: must be completely idempotent
        second = run_migrations(engine)
        assert second.dialect == "sqlite"
        assert second.status == "up_to_date"
        assert second.columns_added == ()
        assert set(second.columns_already_present) == {"order_confirmations.tax", "orders.tax"}

        # Negative tax rejected by migrated CHECK constraint
        with pytest.raises(IntegrityError):
            with engine.begin() as conn:
                conn.execute(
                    text(
                        "UPDATE order_confirmations SET tax = -5 WHERE id = 'conf-legacy-1'"
                    )
                )
        with pytest.raises(IntegrityError):
            with engine.begin() as conn:
                conn.execute(text("UPDATE orders SET tax = -1 WHERE id = 'order-legacy-1'"))
    finally:
        engine.dispose()


def test_migration_does_not_create_tables_on_empty_db(tmp_path: Path) -> None:
    db_path = tmp_path / "empty.db"
    engine = create_db_engine(f"sqlite:///{db_path.as_posix()}")
    try:
        result = run_migrations(engine)
        assert result.dialect == "sqlite"
        assert result.status == "no_target_tables"
        assert result.tables_checked == ()
        assert set(result.tables_missing) == {"order_confirmations", "orders"}
        assert inspect(engine).get_table_names() == []
    finally:
        engine.dispose()


def test_postgresql_migration_sql_and_unsupported_dialect() -> None:
    pg_sql = build_add_tax_column_sql("postgresql", "orders", "tax", "ck_orders_tax")
    assert "ADD COLUMN IF NOT EXISTS tax INTEGER NOT NULL DEFAULT 0" in pg_sql
    assert "CONSTRAINT ck_orders_tax CHECK (tax >= 0)" in pg_sql

    sqlite_sql = build_add_tax_column_sql("sqlite", "orders", "tax", "ck_orders_tax")
    assert "ADD COLUMN tax INTEGER NOT NULL DEFAULT 0" in sqlite_sql
    assert "CHECK (tax >= 0)" in sqlite_sql

    with pytest.raises(ValueError, match="Unsupported database dialect"):
        build_add_tax_column_sql("mysql", "orders", "tax", "ck_orders_tax")


def test_orm_persists_separate_tax_fields_and_enforces_non_negative(tmp_path: Path) -> None:
    db_path = tmp_path / "orm_tax.db"
    engine = create_db_engine(f"sqlite:///{db_path.as_posix()}")
    init_db(engine)
    session_factory = create_session_factory(engine)
    try:
        with session_factory() as session:
            seed_database(session, DATASET_DIR)

            user = User(
                email="tax@example.com",
                password_hash="hashed",
                diet="veg",
                allergens=[],
                default_city="Bengaluru",
            )
            session.add(user)
            session.flush()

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
            session.add_all([addr, cart])
            session.flush()
            session.add(CartItem(cart_id=cart.id, dish_id="D0001", quantity=1, unit_price_snapshot=343))
            session.flush()

            sub, fee, tax, total = calculate_order_totals(343, 40, Settings(tax_rate_percent=5.0))
            assert (sub, fee, tax, total) == (343, 40, 17, 400)

            conf = OrderConfirmation(
                id="conf_tax_001",
                user_id=user.id,
                cart_id=cart.id,
                address_id=addr.id,
                cart_hash="b" * 64,
                cart_version=cart.version,
                subtotal=sub,
                delivery_fee=fee,
                tax=tax,
                quoted_total=total,
                requires_reconfirmation=False,
                status="pending",
                expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
            )
            order = Order(
                user_id=user.id,
                restaurant_id="R001",
                address_id=addr.id,
                confirmation_id=conf.id,
                status="placed",
                subtotal=sub,
                delivery_fee=fee,
                tax=tax,
                total=total,
                prep_minutes=10,
                travel_minutes=20,
                eta_minutes=30,
            )
            session.add_all([conf, order])
            session.commit()

            saved_conf = session.get(OrderConfirmation, conf.id)
            saved_order = session.get(Order, order.id)
            assert saved_conf is not None
            assert (saved_conf.subtotal, saved_conf.delivery_fee, saved_conf.tax, saved_conf.quoted_total) == (
                343,
                40,
                17,
                400,
            )
            assert saved_order is not None
            assert (saved_order.subtotal, saved_order.delivery_fee, saved_order.tax, saved_order.total) == (
                343,
                40,
                17,
                400,
            )

            # Negative tax blocked by ORM CHECK constraint
            saved_order.tax = -1
            with pytest.raises(IntegrityError):
                session.commit()
            session.rollback()
    finally:
        engine.dispose()
