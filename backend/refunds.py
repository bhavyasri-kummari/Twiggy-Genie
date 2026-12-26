"""Refund processor abstraction and local simulated implementation for cancelled orders.

Design & integrity guarantees:
- Strictly one refund per cancelled order enforced via deterministic idempotency key
  (`cancel-refund:{order.id}`), `UNIQUE(order_id)`, and `UNIQUE(idempotency_key)`.
- Refund amount is always derived from the authoritative persisted `Order.total`
  (never from client input).
- Explicitly marks simulated refunds (`processor="simulated_local"`,
  `is_simulated=True`) so callers and AI agents never misrepresent a local
  simulation as a real bank/payment-gateway transfer.
- Records audit events without leaking bearer tokens or raw confirmation IDs.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal, Protocol

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.models import AuditLog, Order, Refund
from backend.schemas import RefundSummary

SIMULATED_PROCESSOR_NAME = "simulated_local"
SIMULATED_REFUND_NOTE = (
    "Simulated local refund processed (no real payment gateway or bank transfer executed)."
)
FAILED_REFUND_NOTE = (
    "Refund processing failed. The order remains cancelled; no funds were returned."
)
PENDING_REFUND_NOTE = "Refund has been queued and is awaiting processing."


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _generate_simulated_reference_id() -> str:
    return f"rfnd_sim_{secrets.token_hex(8)}"


def _refund_idempotency_key(order_id: str) -> str:
    return f"cancel-refund:{order_id}"


@dataclass(frozen=True)
class RefundExecutionResult:
    """Outcome returned by a RefundProcessor implementation."""

    status: Literal["pending", "processed", "failed"]
    processor: str
    reference_id: str
    processed_at: datetime | None = None
    failure_reason: str | None = None


class RefundProcessor(Protocol):
    """Provider-independent interface for issuing cancellation refunds."""

    name: str

    def issue_refund(
        self,
        *,
        order_id: str,
        user_id: str,
        amount: int,
        currency: str,
        idempotency_key: str,
        reason: str | None,
    ) -> RefundExecutionResult: ...


class SimulatedLocalRefundProcessor:
    """Honest, deterministic-safe local refund simulator (no external gateway calls)."""

    name: str = SIMULATED_PROCESSOR_NAME

    def issue_refund(
        self,
        *,
        order_id: str,
        user_id: str,
        amount: int,
        currency: str,
        idempotency_key: str,
        reason: str | None,
    ) -> RefundExecutionResult:
        del order_id, user_id, currency, idempotency_key, reason
        if amount < 0:
            return RefundExecutionResult(
                status="failed",
                processor=self.name,
                reference_id=_generate_simulated_reference_id(),
                processed_at=None,
                failure_reason="Refund amount cannot be negative.",
            )
        return RefundExecutionResult(
            status="processed",
            processor=self.name,
            reference_id=_generate_simulated_reference_id(),
            processed_at=_utcnow(),
            failure_reason=None,
        )


def get_default_refund_processor() -> RefundProcessor:
    """Return the active refund processor implementation."""
    return SimulatedLocalRefundProcessor()


def serialize_refund(refund: Refund) -> RefundSummary:
    """Serialize a Refund ORM record into the public API schema."""
    is_simulated = refund.processor == SIMULATED_PROCESSOR_NAME
    if refund.status == "processed":
        note = SIMULATED_REFUND_NOTE if is_simulated else "Refund processed by payment processor."
    elif refund.status == "failed":
        note = FAILED_REFUND_NOTE
    else:
        note = PENDING_REFUND_NOTE

    return RefundSummary(
        id=refund.id,
        order_id=refund.order_id,
        amount=int(refund.amount),
        currency=refund.currency,
        status=refund.status,  # type: ignore[arg-type]
        processor=refund.processor,
        reference_id=refund.reference_id,
        is_simulated=is_simulated,
        reason=refund.reason,
        failure_reason=refund.failure_reason,
        note=note,
        created_at=_ensure_utc(refund.created_at).isoformat(),
        processed_at=_ensure_utc(refund.processed_at).isoformat()
        if refund.processed_at is not None
        else None,
    )


def get_refund_for_order(db: Session, *, order_id: str, user_id: str) -> Refund | None:
    """Fetch the refund record for a specific order owned by `user_id`."""
    return db.execute(
        select(Refund).where(Refund.order_id == order_id, Refund.user_id == user_id)
    ).scalar_one_or_none()


def process_cancellation_refund(
    db: Session,
    *,
    order: Order,
    reason: str | None = None,
    processor: RefundProcessor | None = None,
) -> Refund:
    """Idempotently issue and persist a full refund for a cancelled order.

    Must be called after `order.status == 'cancelled'`. If a refund already
    exists for `order.id`, it is returned untouched without invoking the
    processor a second time. Caller is responsible for committing the session.
    """
    existing = get_refund_for_order(db, order_id=order.id, user_id=order.user_id)
    if existing is not None:
        return existing

    if order.status != "cancelled":
        raise ValueError(f"Cannot issue cancellation refund for order in status {order.status!r}.")

    active_processor = processor if processor is not None else get_default_refund_processor()
    idem_key = _refund_idempotency_key(order.id)
    amount = int(order.total)
    safe_reason = reason.strip()[:300] if reason and reason.strip() else order.cancel_reason

    try:
        result = active_processor.issue_refund(
            order_id=order.id,
            user_id=order.user_id,
            amount=amount,
            currency="INR",
            idempotency_key=idem_key,
            reason=safe_reason,
        )
    except Exception as exc:
        # Never fake success if the processor raises; record honest failure state.
        result = RefundExecutionResult(
            status="failed",
            processor=getattr(active_processor, "name", SIMULATED_PROCESSOR_NAME),
            reference_id=_generate_simulated_reference_id(),
            processed_at=None,
            failure_reason=f"Processor error: {type(exc).__name__}"[:300],
        )

    now = _utcnow()
    refund = Refund(
        order_id=order.id,
        user_id=order.user_id,
        amount=amount,
        currency="INR",
        status=result.status,
        processor=result.processor,
        reference_id=result.reference_id,
        reason=safe_reason,
        failure_reason=result.failure_reason,
        idempotency_key=idem_key,
        created_at=now,
        processed_at=result.processed_at,
    )

    try:
        with db.begin_nested():
            db.add(refund)
            db.flush()
    except IntegrityError:
        # Concurrent duplicate request already persisted the single refund row.
        concurrent_existing = get_refund_for_order(db, order_id=order.id, user_id=order.user_id)
        if concurrent_existing is not None:
            return concurrent_existing
        raise

    outcome = "error" if refund.status == "failed" else "allowed"
    action = f"order_refund_{refund.status}"
    db.add(
        AuditLog(
            user_id=order.user_id,
            action=action,
            tool_name=None,
            event_metadata={
                "order_id": order.id,
                "refund_id": refund.id,
                "reference_id": refund.reference_id,
                "amount": refund.amount,
                "currency": refund.currency,
                "processor": refund.processor,
                "status": refund.status,
                "is_simulated": refund.processor == SIMULATED_PROCESSOR_NAME,
            },
            outcome=outcome,
        )
    )
    order.refund = refund
    return refund
