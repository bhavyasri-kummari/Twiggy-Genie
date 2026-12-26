"""Tests for the cancellation refund processor (backend/refunds.py & orders API)."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.config import Settings
from backend.main import create_app
from backend.models import AuditLog, Order, Refund
from backend.refunds import process_cancellation_refund
from backend.seed import seed_database

DATASET_DIR = Path(__file__).resolve().parent.parent / "twiggy_genie_v1"


def _make_app(tmp_path: Path):
    db_file = tmp_path / "refund_test.db"
    settings = Settings(
        app_env="test",
        database_url=f"sqlite:///{db_file.as_posix()}",
        dataset_dir=DATASET_DIR,
        eval_token_enabled=True,
        enforce_open_hours=False,
    )
    return create_app(settings=settings, jwt_secret="refund-test-secret-0123456789abcdef")


def _mint_headers(client: TestClient, *, city: str = "Pune") -> dict[str, str]:
    resp = client.post(
        "/api/eval/token",
        json={"diet": "nonveg", "allergens": [], "city": city, "budget": 2500},
    )
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['token']}"}


def _place_test_order(client: TestClient, headers: dict[str, str]) -> dict:
    restaurants = client.get(
        "/api/restaurants", params={"city": "Pune", "only_open": True, "limit": 10}, headers=headers
    ).json()["items"]
    assert restaurants
    rid = restaurants[0]["id"]
    dishes = client.get(f"/api/restaurants/{rid}/menu", params={"limit": 10}, headers=headers).json()["items"]
    assert dishes
    dish = dishes[0]
    add = client.post("/api/cart/items", json={"dish_id": dish["id"], "quantity": 1}, headers=headers)
    assert add.status_code == 200
    prev = client.post("/api/orders/preview", json={}, headers=headers)
    assert prev.status_code == 200
    conf_id = prev.json()["confirmation_id"]
    conf = client.post("/api/orders/confirm", json={"confirmation_id": conf_id, "reconfirm": False}, headers=headers)
    assert conf.status_code == 200
    placed = client.post("/api/orders", json={"confirmation_id": conf_id}, headers=headers)
    assert placed.status_code == 201
    return placed.json()


def test_cancel_issues_simulated_refund_idempotently_and_isolates_owner(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    with TestClient(app) as client:
        with app.state.session_factory() as session:
            seed_database(session, DATASET_DIR)

        alice = _mint_headers(client)
        bob = _mint_headers(client)
        order = _place_test_order(client, alice)
        order_id = order["id"]

        # Uncancelled order has refund_status='not_applicable' and no refund record.
        assert order["refund_status"] == "not_applicable"
        assert order["refund"] is None
        assert client.get(f"/api/orders/{order_id}/refund", headers=alice).status_code == 404

        # Cancel order -> refund created atomically and returned inline.
        cancelled = client.post(
            f"/api/orders/{order_id}/cancel",
            json={"reason": "Ordered wrong item"},
            headers=alice,
        )
        assert cancelled.status_code == 200
        body = cancelled.json()
        assert body["status"] == "cancelled"
        assert body["already_cancelled"] is False
        assert body["refund_status"] == "processed"
        refund = body["refund"]
        assert refund is not None
        assert refund["order_id"] == order_id
        assert refund["amount"] == order["total"]
        assert refund["currency"] == "INR"
        assert refund["status"] == "processed"
        assert refund["processor"] == "simulated_local"
        assert refund["is_simulated"] is True
        assert refund["reference_id"].startswith("rfnd_sim_")
        assert "simulated" in refund["note"].lower()
        assert refund["reason"] == "Ordered wrong item"
        assert refund["processed_at"] is not None

        # Direct refund lookup works for owner and returns 404 for another user.
        own_refund = client.get(f"/api/orders/{order_id}/refund", headers=alice)
        assert own_refund.status_code == 200
        assert own_refund.json()["id"] == refund["id"]
        assert client.get(f"/api/orders/{order_id}/refund", headers=bob).status_code == 404

        # Track endpoint includes refund details consistently.
        tracked = client.get(f"/api/orders/{order_id}", headers=alice).json()
        assert tracked["refund_status"] == "processed"
        assert tracked["refund"]["reference_id"] == refund["reference_id"]

        # Repeated cancellation returns the exact same refund and never double-refunds.
        repeated = client.post(f"/api/orders/{order_id}/cancel", json={"reason": "retry"}, headers=alice)
        assert repeated.status_code == 200
        rep_body = repeated.json()
        assert rep_body["already_cancelled"] is True
        assert rep_body["refund"]["id"] == refund["id"]
        assert rep_body["refund"]["reference_id"] == refund["reference_id"]

        # Database contains strictly one refund row and audit logs record processing.
        with app.state.session_factory() as session:
            rows = session.execute(select(Refund).where(Refund.order_id == order_id)).scalars().all()
            assert len(rows) == 1
            audits = session.execute(
                select(AuditLog).where(AuditLog.action == "order_refund_processed")
            ).scalars().all()
            assert len(audits) == 1
            assert audits[0].outcome == "allowed"
            assert audits[0].event_metadata["reference_id"] == refund["reference_id"]


def test_non_cancellable_order_creates_no_refund(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    with TestClient(app) as client:
        with app.state.session_factory() as session:
            seed_database(session, DATASET_DIR)

        alice = _mint_headers(client)
        order = _place_test_order(client, alice)
        order_id = order["id"]

        with app.state.session_factory() as session:
            session.get(Order, order_id).status = "preparing"
            session.commit()

        resp = client.post(f"/api/orders/{order_id}/cancel", json={}, headers=alice)
        assert resp.status_code == 409
        assert resp.json()["error"]["code"] == "ORDER_NOT_CANCELLABLE"

        with app.state.session_factory() as session:
            rows = session.execute(select(Refund).where(Refund.order_id == order_id)).scalars().all()
            assert rows == []


def test_refund_processor_failure_recorded_honestly(tmp_path: Path) -> None:
    class ExplodingProcessor:
        name = "failing_gateway"

        def issue_refund(self, **_kwargs):
            raise RuntimeError("upstream gateway timeout")

    app = _make_app(tmp_path)
    with TestClient(app) as client:
        with app.state.session_factory() as session:
            seed_database(session, DATASET_DIR)

        alice = _mint_headers(client)
        order = _place_test_order(client, alice)
        order_id = order["id"]

        with app.state.session_factory() as session:
            orm_order = session.get(Order, order_id)
            orm_order.status = "cancelled"
            refund = process_cancellation_refund(
                session,
                order=orm_order,
                reason="Test failure",
                processor=ExplodingProcessor(),
            )
            session.commit()
            assert refund.status == "failed"
            assert refund.processor == "failing_gateway"
            assert refund.processed_at is None
            assert refund.failure_reason == "Processor error: RuntimeError"

            audit = session.execute(
                select(AuditLog).where(AuditLog.action == "order_refund_failed")
            ).scalar_one()
            assert audit.outcome == "error"

        tracked = client.get(f"/api/orders/{order_id}", headers=alice).json()
        assert tracked["refund_status"] == "failed"
        assert tracked["refund"]["failure_reason"] == "Processor error: RuntimeError"
        assert "failed" in tracked["refund"]["note"].lower()


def test_legacy_cancelled_order_without_refund_backfills_on_cancel_retry(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    with TestClient(app) as client:
        with app.state.session_factory() as session:
            seed_database(session, DATASET_DIR)

        alice = _mint_headers(client)
        order = _place_test_order(client, alice)
        order_id = order["id"]

        with app.state.session_factory() as session:
            orm_order = session.get(Order, order_id)
            orm_order.status = "cancelled"
            orm_order.cancel_reason = "Legacy cancel"
            session.commit()

        # Before retry, order reports pending without crashing.
        before = client.get(f"/api/orders/{order_id}", headers=alice).json()
        assert before["refund_status"] == "pending"
        assert before["refund"] is None

        # Retry cancel idempotently issues the single simulated refund.
        retried = client.post(f"/api/orders/{order_id}/cancel", json={}, headers=alice)
        assert retried.status_code == 200
        body = retried.json()
        assert body["already_cancelled"] is True
        assert body["refund_status"] == "processed"
        assert body["refund"]["amount"] == order["total"]
        assert body["refund"]["reason"] == "Legacy cancel"
