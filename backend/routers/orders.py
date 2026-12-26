"""Order lifecycle APIs (Stage 2D): preview, confirm, atomic place, track, and cancel.

Security & concurrency guarantees:
- Bearer authentication on every route; identity comes exclusively from JWT `sub`.
- Raw confirmation IDs are CSPRNG-generated, returned ONCE on preview, never
  persisted verbatim, never logged, and never echoed in error responses.
- Only SHA-256 digests of confirmation IDs are stored in `order_confirmations.id`.
- Every bound value (user, cart ID, cart version, SHA-256 cart hash, restaurant,
  address, subtotal, delivery_fee, tax, quoted_total) is revalidated on placement.
- Single-use consumption executes via an atomic conditional UPDATE plus UNIQUE
  constraint on `orders.confirmation_id` to prevent concurrent duplicate orders.
- Orders exceeding RECONFIRMATION_THRESHOLD_INR (default Rs 2,000) require two
  distinct explicit confirmation steps before placement.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, time, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from backend.config import Settings
from backend.deps import get_app_settings, get_current_user, get_db
from backend.errors import AppError, ConflictError, ForbiddenError, NotFoundError
from backend.models import (
    Address,
    AuditLog,
    Cart,
    Order,
    OrderConfirmation,
    OrderItem,
    Restaurant,
    User,
)
from backend.policy import ALLERGEN_NOTICE, evaluate_dish_safety, partition_allergens
from backend.refunds import get_refund_for_order, process_cancellation_refund, serialize_refund
from backend.routers.cart import _bump_cart_version, _get_active_cart, _invalidate_active_confirmations
from backend.routers.restaurants import _get_default_address, _to_restaurant_summary
from backend.schemas import (
    DATASET_ALLERGEN_TAXONOMY,
    AddressSummary,
    CancelOrderRequest,
    ConfirmOrderRequest,
    ConfirmOrderResponse,
    ErrorResponse,
    OrderItemResponse,
    OrderListResponse,
    OrderPreviewItem,
    OrderPreviewRequest,
    OrderPreviewResponse,
    OrderResponse,
    PlaceOrderRequest,
    RefundSummary,
    SafetyStatus,
)
from backend.security import generate_confirmation_id, hash_confirmation_id
from backend.utils import (
    calculate_delivery_fee,
    calculate_order_totals,
    calculate_travel_minutes,
    haversine_km,
    is_restaurant_open,
)

router = APIRouter(prefix="/api/orders", tags=["Orders"])

# Documented order status transition table (no fabricated delivery progression).
VALID_ORDER_TRANSITIONS: dict[str, frozenset[str]] = {
    "placed": frozenset({"confirmed", "cancelled"}),
    "confirmed": frozenset({"preparing", "cancelled"}),
    "preparing": frozenset({"out_for_delivery"}),
    "out_for_delivery": frozenset({"delivered"}),
    "delivered": frozenset(),
    "cancelled": frozenset(),
}
CANCELLABLE_STATUSES: frozenset[str] = frozenset(
    status for status, targets in VALID_ORDER_TRANSITIONS.items() if "cancelled" in targets
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _local_time_if_enforced(settings: Settings) -> time | None:
    if not settings.enforce_open_hours:
        return None
    return datetime.now().time()


def _log_audit(
    db: Session,
    *,
    user_id: str,
    action: str,
    outcome: str,
    metadata: dict[str, Any],
) -> None:
    """Persist audit event — callers MUST never pass raw confirmation IDs or bearer tokens."""
    db.add(
        AuditLog(
            user_id=user_id,
            action=action,
            tool_name=None,
            event_metadata=metadata,
            outcome=outcome,
        )
    )


def _compute_cart_hash(cart: Cart) -> str:
    """Compute canonical SHA-256 binding restaurant, dish IDs, quantities, and current DB prices."""
    payload = {
        "restaurant_id": cart.restaurant_id,
        "items": [
            {
                "dish_id": item.dish_id,
                "quantity": int(item.quantity),
                "unit_price": int(item.dish.price),
            }
            for item in sorted(cart.items, key=lambda x: x.dish_id)
        ],
    }
    encoded = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _resolve_user_address(db: Session, user_id: str, address_id: str | None) -> Address:
    if address_id is not None:
        addr = db.execute(
            select(Address).where(Address.id == address_id, Address.user_id == user_id)
        ).scalar_one_or_none()
        if addr is None:
            raise NotFoundError(code="ADDRESS_NOT_FOUND", message="Delivery address not found.")
        return addr

    default_addr = _get_default_address(db, user_id)
    if default_addr is None:
        raise AppError(
            code="ADDRESS_REQUIRED",
            message="A saved delivery address is required before previewing an order.",
            status_code=422,
        )
    return default_addr


def _evaluate_cart_quote(
    db: Session,
    *,
    cart: Cart,
    user: User,
    address: Address,
    settings: Settings,
) -> tuple[
    Restaurant,
    list[OrderPreviewItem],
    int,
    int,
    int,
    int,
    int,
    int,
    int,
    str,
    SafetyStatus,
    list[str],
]:
    """Revalidate availability, diet, allergens, and compute authoritative DB totals."""
    if not cart.items or not cart.restaurant_id:
        raise ConflictError(code="CART_EMPTY", message="Cannot preview or place an empty cart.")

    restaurant = cart.restaurant or db.get(Restaurant, cart.restaurant_id)
    if restaurant is None:
        raise NotFoundError(code="RESTAURANT_NOT_FOUND", message="Restaurant for cart was not found.")

    if not is_restaurant_open(
        restaurant.is_open,
        restaurant.open_hours,
        _local_time_if_enforced(settings),
        settings,
    ):
        raise ConflictError(
            code="RESTAURANT_CLOSED",
            message=f"Restaurant {restaurant.name} ({restaurant.id}) is closed and cannot accept orders.",
        )

    user_allergens = list(user.allergens or [])
    _, user_unverified = partition_allergens(user_allergens)
    warnings: list[str] = []
    if user_unverified:
        warnings.append(
            f"Unverified allergen(s) outside the 7-allergen dataset taxonomy: "
            f"{', '.join(user_unverified)}. Verify directly with the restaurant."
        )

    preview_items: list[OrderPreviewItem] = []
    subtotal = 0
    max_prep = 0
    worst_status: SafetyStatus = "safe"
    has_empty_metadata = False
    has_jain_with_allergens = False

    for ci in sorted(cart.items, key=lambda x: x.dish_id):
        dish = ci.dish
        if dish.restaurant_id != restaurant.id:
            raise ConflictError(
                code="DISH_RESTAURANT_MISMATCH",
                message=f"Dish {dish.id} does not belong to restaurant {restaurant.id}.",
            )

        dish_allergens = dish.allergens
        evaluation = evaluate_dish_safety(
            dish_veg_type=dish.veg_type,
            dish_jain_friendly=dish.jain_friendly,
            dish_allergens=dish_allergens,
            user_diet=user.diet,
            user_allergens=user_allergens,
        )
        if not evaluation.diet_compatible:
            raise ConflictError(
                code="DIET_CONFLICT",
                message=f"Dish {dish.name} ({dish.id}) is not compatible with your {user.diet} diet.",
            )
        if evaluation.allergen_conflicts:
            raise ConflictError(
                code="ALLERGEN_CONFLICT",
                message=(
                    f"Dish {dish.name} ({dish.id}) conflicts with your allergen profile: "
                    f"{', '.join(evaluation.allergen_conflicts)}."
                ),
            )
        if evaluation.safety_status == "unverified" and worst_status == "safe":
            worst_status = "unverified"
        if evaluation.allergen_metadata_empty:
            has_empty_metadata = True
        if "JAIN_WITH_ALLERGENS" in evaluation.safety_flags:
            has_jain_with_allergens = True

        unit_price = int(dish.price)
        line_subtotal = unit_price * int(ci.quantity)
        subtotal += line_subtotal
        max_prep = max(max_prep, int(dish.prep_minutes))

        preview_items.append(
            OrderPreviewItem(
                dish_id=dish.id,
                name=dish.name,
                quantity=int(ci.quantity),
                unit_price=unit_price,
                line_subtotal=line_subtotal,
                veg_type=dish.veg_type,  # type: ignore[arg-type]
                jain_friendly=dish.jain_friendly,
                allergens=dish_allergens,
                safety_status=evaluation.safety_status,
                profile_safe=evaluation.profile_safe,
                allergen_metadata_empty=evaluation.allergen_metadata_empty,
                safety_flags=list(evaluation.safety_flags),
            )
        )

    if has_empty_metadata:
        warnings.append(
            "One or more items have empty allergen metadata; this does not prove absence of unrepresented allergens."
        )
    if has_jain_with_allergens:
        warnings.append("One or more Jain-friendly items contain declared allergens.")

    dist_km = haversine_km(restaurant.lat, restaurant.lng, address.lat, address.lng)
    delivery_fee = calculate_delivery_fee(dist_km, settings)
    travel_minutes = calculate_travel_minutes(dist_km, settings)
    subtotal_out, fee_out, tax_out, total_out = calculate_order_totals(subtotal, delivery_fee, settings)
    eta_minutes = max_prep + travel_minutes
    cart_hash = _compute_cart_hash(cart)

    return (
        restaurant,
        preview_items,
        subtotal_out,
        fee_out,
        tax_out,
        total_out,
        max_prep,
        travel_minutes,
        eta_minutes,
        cart_hash,
        worst_status,
        warnings,
    )


def _serialize_order(order: Order, *, already_cancelled: bool = False) -> OrderResponse:
    items = [
        OrderItemResponse(
            dish_id=oi.dish_id,
            name=oi.dish_name_snapshot,
            quantity=oi.quantity,
            unit_price=oi.unit_price_snapshot,
            line_subtotal=oi.unit_price_snapshot * oi.quantity,
        )
        for oi in sorted(order.items, key=lambda x: x.dish_id)
    ]
    refund_obj = serialize_refund(order.refund) if order.refund is not None else None
    if order.status != "cancelled":
        refund_status = "not_applicable"
    elif refund_obj is not None:
        refund_status = refund_obj.status
    else:
        refund_status = "pending"
    return OrderResponse(
        id=order.id,
        status=order.status,  # type: ignore[arg-type]
        restaurant_id=order.restaurant_id,
        restaurant_name=order.restaurant.name,
        delivery_address=AddressSummary.model_validate(order.address),
        items=items,
        subtotal=order.subtotal,
        delivery_fee=order.delivery_fee,
        tax=order.tax,
        total=order.total,
        prep_minutes=order.prep_minutes,
        travel_minutes=order.travel_minutes,
        eta_minutes=order.eta_minutes,
        cancel_reason=order.cancel_reason,
        already_cancelled=already_cancelled,
        refund_status=refund_status,  # type: ignore[arg-type]
        refund=refund_obj,
        created_at=_ensure_utc(order.created_at).isoformat(),
        updated_at=_ensure_utc(order.updated_at).isoformat(),
    )


def _load_owned_order(db: Session, *, user_id: str, order_id: str) -> Order:
    order = db.execute(
        select(Order)
        .options(
            selectinload(Order.items),
            selectinload(Order.restaurant),
            selectinload(Order.address),
            selectinload(Order.refund),
        )
        .where(Order.id == order_id, Order.user_id == user_id)
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if order is None:
        raise NotFoundError(code="ORDER_NOT_FOUND", message="Order not found.")
    return order


def _lock_for_update_if_supported(stmt, db: Session):
    """Apply SELECT ... FOR UPDATE on dialects that support row-level locking (PostgreSQL)."""
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        return stmt.with_for_update()
    return stmt


@router.post(
    "/preview",
    response_model=OrderPreviewResponse,
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
    summary="Preview active cart quote and issue a single-use expiring confirmation ID",
)
def preview_order(
    body: OrderPreviewRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> OrderPreviewResponse:
    """Revalidate cart, calculate authoritative totals, and return a raw confirmation ID once."""
    cart = _get_active_cart(db, current_user.id, populate_existing=True)
    if cart is None or not cart.items:
        raise ConflictError(code="CART_EMPTY", message="Cannot preview an empty cart.")

    requested_address_id = body.address_id if body is not None else None
    address = _resolve_user_address(db, current_user.id, requested_address_id)

    try:
        (
            restaurant,
            preview_items,
            subtotal,
            delivery_fee,
            tax,
            total,
            prep_minutes,
            travel_minutes,
            eta_minutes,
            cart_hash,
            safety_status,
            warnings,
        ) = _evaluate_cart_quote(db, cart=cart, user=current_user, address=address, settings=settings)
    except ConflictError as exc:
        _log_audit(
            db,
            user_id=current_user.id,
            action="order_preview_issued",
            outcome="blocked",
            metadata={"reason": exc.code, "cart_id": cart.id},
        )
        db.commit()
        raise

    requires_reconfirmation = total > settings.reconfirmation_threshold_inr
    budget_exceeded = (
        current_user.default_budget is not None and total > current_user.default_budget
    )
    if requires_reconfirmation:
        warnings.append(
            f"Order total (INR {total}) exceeds INR {settings.reconfirmation_threshold_inr}. "
            "Two explicit confirmations are required before placing this order."
        )
    if budget_exceeded:
        warnings.append(
            f"Order total (INR {total}) exceeds your configured budget (INR {current_user.default_budget})."
        )

    # Invalidate any earlier active confirmations for this cart before issuing a fresh one.
    _invalidate_active_confirmations(db, cart.id)

    raw_confirmation_id, confirmation_hash = generate_confirmation_id()
    now = _utcnow()
    expires_at = now + timedelta(minutes=settings.confirmation_ttl_minutes)

    confirmation = OrderConfirmation(
        id=confirmation_hash,
        user_id=current_user.id,
        cart_id=cart.id,
        address_id=address.id,
        cart_hash=cart_hash,
        cart_version=cart.version,
        subtotal=subtotal,
        delivery_fee=delivery_fee,
        tax=tax,
        quoted_total=total,
        requires_reconfirmation=requires_reconfirmation,
        user_confirmed=False,
        user_reconfirmed=False,
        status="pending",
        expires_at=expires_at,
        created_at=now,
    )
    db.add(confirmation)
    _log_audit(
        db,
        user_id=current_user.id,
        action="order_preview_issued",
        outcome="allowed",
        metadata={
            "cart_id": cart.id,
            "cart_version": cart.version,
            "restaurant_id": restaurant.id,
            "subtotal": subtotal,
            "delivery_fee": delivery_fee,
            "tax": tax,
            "quoted_total": total,
            "requires_reconfirmation": requires_reconfirmation,
            "confirmation_hash_prefix": confirmation_hash[:12],
        },
    )
    db.commit()

    restaurant_summary = _to_restaurant_summary(
        restaurant,
        settings=settings,
        current_time=_local_time_if_enforced(settings),
        user_address=address,
    )
    return OrderPreviewResponse(
        confirmation_id=raw_confirmation_id,
        confirmation_status="pending",
        expires_at=expires_at.isoformat(),
        cart_id=cart.id,
        cart_version=cart.version,
        cart_hash=cart_hash,
        restaurant=restaurant_summary,
        delivery_address=AddressSummary.model_validate(address),
        items=preview_items,
        subtotal=subtotal,
        delivery_fee=delivery_fee,
        tax=tax,
        tax_rate_percent=settings.tax_rate_percent,
        total=total,
        prep_minutes=prep_minutes,
        travel_minutes=travel_minutes,
        eta_minutes=eta_minutes,
        requires_reconfirmation=requires_reconfirmation,
        reconfirmation_threshold_inr=settings.reconfirmation_threshold_inr,
        budget_exceeded=budget_exceeded,
        safety_status=safety_status,
        safety_warnings=warnings,
        supported_allergen_taxonomy=sorted(DATASET_ALLERGEN_TAXONOMY),
        allergen_notice=ALLERGEN_NOTICE,
    )


@router.post(
    "/confirm",
    response_model=ConfirmOrderResponse,
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        410: {"model": ErrorResponse},
    },
    summary="Explicitly confirm (or reconfirm if > Rs 2,000) a previewed order",
)
def confirm_order(
    body: ConfirmOrderRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConfirmOrderResponse:
    """Record explicit user approval on a server-issued confirmation.

    Accepts `confirmation_id` in the request body so raw secrets never appear
    in URL paths or access logs. Orders exceeding Rs 2,000 require two separate
    calls:
    1. `reconfirm=false` -> status becomes `confirmed`.
    2. `reconfirm=true`  -> status becomes `reconfirmed` (ready to place).
    """
    conf_hash = hash_confirmation_id(body.confirmation_id)
    stmt = _lock_for_update_if_supported(
        select(OrderConfirmation).where(
            OrderConfirmation.id == conf_hash,
            OrderConfirmation.user_id == current_user.id,
        ),
        db,
    )
    conf = db.execute(stmt).scalar_one_or_none()
    if conf is None:
        raise NotFoundError(code="CONFIRMATION_INVALID", message="Order confirmation was not found.")

    now = _utcnow()
    if conf.status == "consumed":
        raise ConflictError(code="CONFIRMATION_ALREADY_USED", message="This confirmation has already been used.")
    if conf.status == "invalidated":
        raise ConflictError(
            code="CONFIRMATION_INVALIDATED",
            message="This confirmation was invalidated because the cart changed. Preview the order again.",
        )
    if _ensure_utc(conf.expires_at) <= now or conf.status == "expired":
        conf.status = "expired"
        db.commit()
        raise AppError(
            code="CONFIRMATION_EXPIRED",
            message="This confirmation has expired. Preview the order again.",
            status_code=410,
        )

    is_reconfirm = bool(body.reconfirm)
    if is_reconfirm:
        if not conf.user_confirmed:
            raise ConflictError(
                code="INITIAL_CONFIRMATION_REQUIRED",
                message="Initial confirmation is required before reconfirming.",
            )
        conf.user_reconfirmed = True
        conf.status = "reconfirmed"
        message = "High-value order reconfirmed and ready to place."
    else:
        conf.user_confirmed = True
        if conf.status == "pending":
            conf.status = "confirmed"
        if conf.requires_reconfirmation and not conf.user_reconfirmed:
            message = "Initial confirmation recorded. Explicit reconfirmation is required because the total exceeds INR 2000."
        else:
            message = "Order confirmed and ready to place."

    _log_audit(
        db,
        user_id=current_user.id,
        action="order_confirmation_updated",
        outcome="allowed",
        metadata={
            "cart_id": conf.cart_id,
            "status": conf.status,
            "reconfirm": is_reconfirm,
            "confirmation_hash_prefix": conf.id[:12],
        },
    )
    db.commit()

    ready = conf.user_confirmed and (not conf.requires_reconfirmation or conf.user_reconfirmed)
    return ConfirmOrderResponse(
        confirmation_status=conf.status,  # type: ignore[arg-type]
        user_confirmed=conf.user_confirmed,
        user_reconfirmed=conf.user_reconfirmed,
        requires_reconfirmation=conf.requires_reconfirmation,
        ready_to_place=ready,
        expires_at=_ensure_utc(conf.expires_at).isoformat(),
        quoted_total=conf.quoted_total,
        message=message,
    )


@router.post(
    "",
    response_model=OrderResponse,
    status_code=201,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        410: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
    summary="Atomically validate confirmation and place an order",
)
def place_order(
    body: PlaceOrderRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> OrderResponse:
    """Validate every confirmation binding and atomically create the order in one transaction."""
    conf_hash = hash_confirmation_id(body.confirmation_id)

    # Idempotent retry check for same user + idempotency_key.
    if body.idempotency_key is not None:
        existing_idem = db.execute(
            select(Order)
            .options(
                selectinload(Order.items),
                selectinload(Order.restaurant),
                selectinload(Order.address),
                selectinload(Order.refund),
            )
            .where(
                Order.user_id == current_user.id,
                Order.idempotency_key == body.idempotency_key,
            )
        ).scalar_one_or_none()
        if existing_idem is not None:
            if existing_idem.confirmation_id != conf_hash:
                raise ConflictError(
                    code="IDEMPOTENCY_KEY_CONFLICT",
                    message="This idempotency_key was already used with a different order confirmation.",
                )
            return _serialize_order(existing_idem)

    conf_stmt = _lock_for_update_if_supported(
        select(OrderConfirmation).where(
            OrderConfirmation.id == conf_hash,
            OrderConfirmation.user_id == current_user.id,
        ),
        db,
    )
    conf = db.execute(conf_stmt).scalar_one_or_none()
    if conf is None:
        _log_audit(
            db,
            user_id=current_user.id,
            action="order_placement_attempted",
            outcome="blocked",
            metadata={"reason": "CONFIRMATION_INVALID"},
        )
        db.commit()
        raise NotFoundError(code="CONFIRMATION_INVALID", message="Order confirmation was not found.")

    now = _utcnow()
    if conf.status == "consumed":
        raise ConflictError(code="CONFIRMATION_ALREADY_USED", message="This confirmation has already been used.")
    if conf.status == "invalidated":
        raise ConflictError(
            code="CONFIRMATION_INVALIDATED",
            message="This confirmation was invalidated because the cart changed. Preview the order again.",
        )
    if _ensure_utc(conf.expires_at) <= now or conf.status == "expired":
        conf.status = "expired"
        db.commit()
        raise AppError(
            code="CONFIRMATION_EXPIRED",
            message="This confirmation has expired. Preview the order again.",
            status_code=410,
        )

    if not conf.user_confirmed:
        raise ForbiddenError(
            code="CONFIRMATION_REQUIRED",
            message="Explicit user confirmation is required before placing this order.",
        )
    if conf.requires_reconfirmation and not conf.user_reconfirmed:
        raise ConflictError(
            code="RECONFIRMATION_REQUIRED",
            message="Orders exceeding INR 2000 require explicit reconfirmation before placement.",
        )

    # Verify active cart identity, version, contents, and current DB quote.
    cart = _get_active_cart(db, current_user.id, populate_existing=True)
    if cart is None or cart.id != conf.cart_id:
        raise ConflictError(
            code="CONFIRMATION_INVALIDATED",
            message="Cart is no longer active or does not match this confirmation.",
        )
    if cart.version != conf.cart_version:
        conf.status = "invalidated"
        db.commit()
        raise ConflictError(
            code="CONFIRMATION_INVALIDATED",
            message="Cart has changed since preview. Preview the order again.",
        )

    address = db.execute(
        select(Address).where(Address.id == conf.address_id, Address.user_id == current_user.id)
    ).scalar_one_or_none()
    if address is None:
        raise ConflictError(
            code="ADDRESS_CHANGED",
            message="Delivery address is no longer available. Preview the order again.",
        )

    try:
        (
            restaurant,
            preview_items,
            subtotal,
            delivery_fee,
            tax,
            total,
            prep_minutes,
            travel_minutes,
            eta_minutes,
            cart_hash,
            _safety_status,
            _warnings,
        ) = _evaluate_cart_quote(db, cart=cart, user=current_user, address=address, settings=settings)
    except ConflictError as exc:
        _log_audit(
            db,
            user_id=current_user.id,
            action="order_placement_attempted",
            outcome="blocked",
            metadata={"reason": exc.code, "cart_id": cart.id, "confirmation_hash_prefix": conf.id[:12]},
        )
        db.commit()
        raise

    if cart_hash != conf.cart_hash:
        conf.status = "invalidated"
        db.commit()
        raise ConflictError(
            code="CART_CHANGED",
            message="Cart contents or dish prices changed since preview. Preview the order again.",
        )

    if (
        subtotal != conf.subtotal
        or delivery_fee != conf.delivery_fee
        or tax != conf.tax
        or total != conf.quoted_total
    ):
        conf.status = "invalidated"
        db.commit()
        raise ConflictError(
            code="QUOTE_CHANGED",
            message="Order subtotal, delivery fee, tax, or total changed since preview. Preview the order again.",
        )

    # Extra safeguard: enforce reconfirmation if threshold applies to final recalculated total.
    if total > settings.reconfirmation_threshold_inr and not conf.user_reconfirmed:
        raise ConflictError(
            code="RECONFIRMATION_REQUIRED",
            message="Orders exceeding INR 2000 require explicit reconfirmation before placement.",
        )

    # Atomic single-use confirmation consume (protects against concurrent duplicates on SQLite & PG).
    required_statuses = ("reconfirmed",) if conf.requires_reconfirmation else ("confirmed", "reconfirmed")
    consume_result = db.execute(
        update(OrderConfirmation)
        .where(
            OrderConfirmation.id == conf.id,
            OrderConfirmation.user_id == current_user.id,
            OrderConfirmation.status.in_(required_statuses),
        )
        .values(status="consumed", consumed_at=now)
    )
    if consume_result.rowcount != 1:
        db.rollback()
        raise ConflictError(
            code="CONFIRMATION_ALREADY_USED",
            message="This confirmation is no longer valid or has already been used.",
        )

    try:
        order = Order(
            user_id=current_user.id,
            restaurant_id=restaurant.id,
            address_id=address.id,
            confirmation_id=conf.id,
            status="placed",
            subtotal=subtotal,
            delivery_fee=delivery_fee,
            tax=tax,
            total=total,
            prep_minutes=prep_minutes,
            travel_minutes=travel_minutes,
            eta_minutes=eta_minutes,
            idempotency_key=body.idempotency_key,
            created_at=now,
            updated_at=now,
        )
        db.add(order)
        db.flush()

        for item in preview_items:
            db.add(
                OrderItem(
                    order_id=order.id,
                    dish_id=item.dish_id,
                    dish_name_snapshot=item.name,
                    quantity=item.quantity,
                    unit_price_snapshot=item.unit_price,
                )
            )

        cart.status = "checked_out"
        _bump_cart_version(cart)
        _log_audit(
            db,
            user_id=current_user.id,
            action="order_placed",
            outcome="allowed",
            metadata={
                "order_id": order.id,
                "restaurant_id": restaurant.id,
                "subtotal": subtotal,
                "delivery_fee": delivery_fee,
                "tax": tax,
                "total": total,
                "confirmation_hash_prefix": conf.id[:12],
            },
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError(
            code="CONFIRMATION_ALREADY_USED",
            message="Order placement conflicted with an existing order for this confirmation.",
        ) from exc
    except Exception:
        db.rollback()
        raise

    loaded = _load_owned_order(db, user_id=current_user.id, order_id=order.id)
    return _serialize_order(loaded)


@router.get(
    "",
    response_model=OrderListResponse,
    responses={401: {"model": ErrorResponse}},
    summary="List orders belonging to the authenticated user",
)
def list_orders(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderListResponse:
    """Return the caller's own orders, most recent first."""
    total = int(
        db.execute(select(func.count(Order.id)).where(Order.user_id == current_user.id)).scalar_one()
    )
    rows = db.execute(
        select(Order)
        .options(
            selectinload(Order.items),
            selectinload(Order.restaurant),
            selectinload(Order.address),
            selectinload(Order.refund),
        )
        .where(Order.user_id == current_user.id)
        .order_by(Order.created_at.desc(), Order.id.desc())
        .offset(offset)
        .limit(limit)
    ).scalars().all()
    items = [_serialize_order(o) for o in rows]
    return OrderListResponse(
        items=items,
        total=total,
        limit=limit,
        offset=offset,
        has_more=(offset + len(items)) < total,
    )


@router.get(
    "/{order_id}",
    response_model=OrderResponse,
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
    summary="Track an order owned by the authenticated user",
)
def track_order(
    order_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderResponse:
    """Return order status, items, amounts, ETA, and timestamps for the owner only."""
    order = _load_owned_order(db, user_id=current_user.id, order_id=order_id.strip())
    return _serialize_order(order)


# Ordered happy-path lifecycle driven by the order-status simulator.
# `confirmed` represents the problem statement's ACCEPTED stage while preserving
# existing DB CHECK constraints and backward compatibility.
SIMULATED_LIFECYCLE_ORDER: tuple[str, ...] = (
    "placed",
    "confirmed",
    "preparing",
    "out_for_delivery",
    "delivered",
)
_NEXT_SIMULATED_STATUS: dict[str, str] = {
    SIMULATED_LIFECYCLE_ORDER[i]: SIMULATED_LIFECYCLE_ORDER[i + 1]
    for i in range(len(SIMULATED_LIFECYCLE_ORDER) - 1)
}


@router.post(
    "/{order_id}/advance",
    response_model=OrderResponse,
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
    },
    summary="Order-status simulator: advance an owned order to its next lifecycle status",
)
def advance_order_status(
    order_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderResponse:
    """Advance an order one step: placed -> confirmed (accepted) -> preparing -> out_for_delivery -> delivered."""
    order = _load_owned_order(db, user_id=current_user.id, order_id=order_id.strip())
    next_status = _NEXT_SIMULATED_STATUS.get(order.status)
    if next_status is None:
        raise ConflictError(
            code="ORDER_NOT_ADVANCEABLE",
            message=f"Order in terminal status {order.status!r} cannot advance further.",
        )

    previous_status = order.status
    update_result = db.execute(
        update(Order)
        .where(
            Order.id == order.id,
            Order.user_id == current_user.id,
            Order.status == previous_status,
        )
        .values(status=next_status, updated_at=_utcnow())
    )
    if update_result.rowcount != 1:
        db.rollback()
        raise ConflictError(
            code="ORDER_STATUS_CONFLICT",
            message="Order status changed concurrently; please refresh and retry.",
        )

    _log_audit(
        db,
        user_id=current_user.id,
        action="order_status_simulated",
        outcome="allowed",
        metadata={
            "order_id": order.id,
            "previous_status": previous_status,
            "next_status": next_status,
        },
    )
    db.commit()

    refreshed = _load_owned_order(db, user_id=current_user.id, order_id=order.id)
    return _serialize_order(refreshed)


@router.get(
    "/{order_id}/refund",
    response_model=RefundSummary,
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
    summary="Get the refund record for a cancelled order owned by the authenticated user",
)
def get_order_refund(
    order_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RefundSummary:
    """Return persisted refund details for the owner's cancelled order."""
    order = _load_owned_order(db, user_id=current_user.id, order_id=order_id.strip())
    refund = get_refund_for_order(db, order_id=order.id, user_id=current_user.id)
    if refund is None:
        raise NotFoundError(code="REFUND_NOT_FOUND", message="No refund record found for this order.")
    return serialize_refund(refund)


@router.post(
    "/{order_id}/cancel",
    response_model=OrderResponse,
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
    },
    summary="Cancel an eligible order owned by the authenticated user and process refund",
)
def cancel_order(
    order_id: str,
    body: CancelOrderRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderResponse:
    """Cancel an order if owned by caller and in a cancellable state (placed/confirmed).

    Repeated cancellation of an already-cancelled order is idempotent and returns
    the original refund record without issuing a duplicate refund. Invokes the
    local simulated refund processor (no real payment gateway transfer occurs).
    """
    order = _load_owned_order(db, user_id=current_user.id, order_id=order_id.strip())

    if order.status == "cancelled":
        if order.refund is None:
            process_cancellation_refund(db, order=order, reason=order.cancel_reason)
            db.commit()
            order = _load_owned_order(db, user_id=current_user.id, order_id=order.id)
        return _serialize_order(order, already_cancelled=True)

    if order.status not in CANCELLABLE_STATUSES:
        _log_audit(
            db,
            user_id=current_user.id,
            action="order_cancel_attempted",
            outcome="blocked",
            metadata={"order_id": order.id, "status": order.status, "reason": "ORDER_NOT_CANCELLABLE"},
        )
        db.commit()
        raise ConflictError(
            code="ORDER_NOT_CANCELLABLE",
            message=f"Order in status {order.status!r} cannot be cancelled.",
        )

    previous_status = order.status
    reason = body.reason.strip() if body is not None and body.reason is not None else None
    update_result = db.execute(
        update(Order)
        .where(
            Order.id == order.id,
            Order.user_id == current_user.id,
            Order.status.in_(tuple(CANCELLABLE_STATUSES)),
        )
        .values(status="cancelled", cancel_reason=reason or order.cancel_reason, updated_at=_utcnow())
    )
    if update_result.rowcount != 1:
        db.rollback()
        refreshed = _load_owned_order(db, user_id=current_user.id, order_id=order.id)
        if refreshed.status == "cancelled":
            return _serialize_order(refreshed, already_cancelled=True)
        raise ConflictError(
            code="ORDER_NOT_CANCELLABLE",
            message=f"Order in status {refreshed.status!r} cannot be cancelled.",
        )

    # Refresh in-memory order status so the refund processor sees status='cancelled'.
    order.status = "cancelled"
    order.cancel_reason = reason or order.cancel_reason
    refund = process_cancellation_refund(db, order=order, reason=reason)
    _log_audit(
        db,
        user_id=current_user.id,
        action="order_cancelled",
        outcome="allowed",
        metadata={
            "order_id": order.id,
            "previous_status": previous_status,
            "reason": reason,
            "refund_id": refund.id,
            "refund_status": refund.status,
            "refund_amount": refund.amount,
            "refund_reference_id": refund.reference_id,
        },
    )
    db.commit()

    refreshed = _load_owned_order(db, user_id=current_user.id, order_id=order.id)
    return _serialize_order(refreshed, already_cancelled=False)
