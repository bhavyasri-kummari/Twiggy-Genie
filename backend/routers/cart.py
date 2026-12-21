"""Cart management APIs (Stage 2C).

Strict scope: view, add, update quantity, remove item, and clear cart only.
No order preview, confirmation issuance, checkout, order placement, tracking,
or cancellation endpoints are defined here.

All routes enforce bearer authentication, derive identity strictly from the
verified JWT, reuse backend.policy for dietary/allergen enforcement, recalculate
totals solely from DB prices, and invalidate any pending order confirmations
whenever the cart changes.
"""

from __future__ import annotations

from datetime import datetime, time, timezone
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import and_, not_, select, update
from sqlalchemy.orm import Session, selectinload

from backend.config import Settings
from backend.deps import get_app_settings, get_current_user, get_db
from backend.errors import AppError, ConflictError, NotFoundError
from backend.models import (
    AuditLog,
    Cart,
    CartItem,
    Dish,
    DishAllergen,
    OrderConfirmation,
    Restaurant,
    User,
)
from backend.policy import (
    ALLERGEN_NOTICE,
    diet_sql_condition,
    evaluate_dish_safety,
    partition_allergens,
)
from backend.routers.restaurants import _get_default_address, _to_restaurant_summary
from backend.schemas import (
    DATASET_ALLERGEN_TAXONOMY,
    MAX_CART_ITEM_QUANTITY,
    AddCartItemRequest,
    CartItemResponse,
    CartResponse,
    ErrorResponse,
    SafetyStatus,
    UpdateCartItemRequest,
)
from backend.utils import (
    calculate_delivery_fee,
    calculate_order_totals,
    calculate_travel_minutes,
    haversine_km,
    is_restaurant_open,
)

router = APIRouter(prefix="/api/cart", tags=["Cart"])

_ACTIVE_CONFIRMATION_STATUSES = ("pending", "confirmed", "reconfirmed")


def _local_time_if_enforced(settings: Settings) -> time | None:
    if not settings.enforce_open_hours:
        return None
    return datetime.now().time()


def _get_active_cart(db: Session, user_id: str, *, populate_existing: bool = False) -> Cart | None:
    stmt = (
        select(Cart)
        .options(
            selectinload(Cart.restaurant),
            selectinload(Cart.items).selectinload(CartItem.dish).selectinload(Dish.allergen_tags),
        )
        .where(Cart.user_id == user_id, Cart.status == "active")
        .order_by(Cart.updated_at.desc())
        .limit(1)
    )
    if populate_existing:
        stmt = stmt.execution_options(populate_existing=True)
    return db.execute(stmt).scalar_one_or_none()


def _get_or_create_active_cart(db: Session, user_id: str) -> Cart:
    cart = _get_active_cart(db, user_id)
    if cart is not None:
        return cart
    cart = Cart(user_id=user_id, restaurant_id=None, version=1, status="active")
    db.add(cart)
    db.flush()
    return cart


def _invalidate_active_confirmations(db: Session, cart_id: str) -> int:
    """Invalidate any open order_confirmations tied to this cart on mutation."""
    result = db.execute(
        update(OrderConfirmation)
        .where(
            OrderConfirmation.cart_id == cart_id,
            OrderConfirmation.status.in_(_ACTIVE_CONFIRMATION_STATUSES),
        )
        .values(status="invalidated")
    )
    return int(result.rowcount or 0)


def _bump_cart_version(cart: Cart) -> None:
    cart.version += 1
    cart.updated_at = datetime.now(timezone.utc)


def _log_audit(
    db: Session,
    *,
    user_id: str,
    action: str,
    outcome: str,
    metadata: dict[str, Any],
) -> None:
    db.add(
        AuditLog(
            user_id=user_id,
            action=action,
            tool_name=None,
            event_metadata=metadata,
            outcome=outcome,
        )
    )


def _find_safe_alternatives(
    db: Session,
    *,
    restaurant_id: str,
    exclude_dish_id: str,
    user: User,
    limit: int = 3,
) -> list[dict[str, Any]]:
    """Return a few safe dish alternatives from the same restaurant for conflict errors."""
    known_user_alg, _ = partition_allergens(user.allergens or [])
    filters = [
        Dish.restaurant_id == restaurant_id,
        Dish.id != exclude_dish_id,
        diet_sql_condition(user.diet),
    ]
    if known_user_alg:
        has_blocked = (
            select(DishAllergen.dish_id)
            .where(
                DishAllergen.dish_id == Dish.id,
                DishAllergen.allergen.in_(known_user_alg),
            )
            .exists()
        )
        filters.append(not_(has_blocked))

    rows = db.execute(
        select(Dish)
        .where(and_(*filters))
        .order_by(Dish.rating.desc(), Dish.price.asc(), Dish.id.asc())
        .limit(limit)
    ).scalars().all()
    return [
        {"dish_id": d.id, "name": d.name, "price": d.price, "veg_type": d.veg_type}
        for d in rows
    ]


def _serialize_cart(
    db: Session,
    *,
    cart: Cart | None,
    user: User,
    settings: Settings,
) -> CartResponse:
    user_allergens = list(user.allergens or [])
    _, user_unverified = partition_allergens(user_allergens)
    user_address = _get_default_address(db, user.id)
    now_local = _local_time_if_enforced(settings)

    base_warnings: list[str] = []
    if user_unverified:
        base_warnings.append(
            f"Unverified allergen(s) outside the 7-allergen dataset taxonomy: "
            f"{', '.join(user_unverified)}. Verify directly with the restaurant."
        )

    if cart is None or not cart.items:
        return CartResponse(
            cart_id=cart.id if cart is not None else None,
            version=cart.version if cart is not None else 0,
            restaurant=None,
            items=[],
            subtotal=0,
            delivery_fee=0,
            tax=0,
            tax_rate_percent=settings.tax_rate_percent,
            total=0,
            prep_minutes=None,
            travel_minutes=None,
            eta_minutes=None,
            safety_status="safe",
            safety_warnings=base_warnings,
            supported_allergen_taxonomy=sorted(DATASET_ALLERGEN_TAXONOMY),
            allergen_notice=ALLERGEN_NOTICE,
        )

    restaurant = cart.restaurant or (
        db.get(Restaurant, cart.restaurant_id) if cart.restaurant_id else None
    )
    restaurant_summary = (
        _to_restaurant_summary(
            restaurant,
            settings=settings,
            current_time=now_local,
            user_address=user_address,
        )
        if restaurant is not None
        else None
    )

    warnings = list(base_warnings)
    if restaurant_summary is not None and not restaurant_summary.is_open:
        warnings.append(f"Restaurant {restaurant_summary.name} ({restaurant_summary.id}) is currently closed.")

    serialized_items: list[CartItemResponse] = []
    subtotal = 0
    max_prep = 0
    worst_status: SafetyStatus = "safe"
    has_empty_metadata = False
    has_jain_with_allergens = False

    for ci in sorted(cart.items, key=lambda x: x.dish_id):
        dish = ci.dish
        unit_price = int(dish.price)  # Always derive from canonical DB price, never client input.
        line_subtotal = unit_price * ci.quantity
        subtotal += line_subtotal
        max_prep = max(max_prep, int(dish.prep_minutes))

        dish_allergens = dish.allergens
        evaluation = evaluate_dish_safety(
            dish_veg_type=dish.veg_type,
            dish_jain_friendly=dish.jain_friendly,
            dish_allergens=dish_allergens,
            user_diet=user.diet,
            user_allergens=user_allergens,
        )
        if evaluation.safety_status == "unsafe":
            worst_status = "unsafe"
            if not evaluation.diet_compatible:
                warnings.append(f"Dish {dish.name} ({dish.id}) conflicts with your {user.diet} diet.")
            if evaluation.allergen_conflicts:
                warnings.append(
                    f"Dish {dish.name} ({dish.id}) contains allergen(s): {', '.join(evaluation.allergen_conflicts)}."
                )
        elif evaluation.safety_status == "unverified" and worst_status == "safe":
            worst_status = "unverified"

        if evaluation.allergen_metadata_empty:
            has_empty_metadata = True
        if "JAIN_WITH_ALLERGENS" in evaluation.safety_flags:
            has_jain_with_allergens = True

        serialized_items.append(
            CartItemResponse(
                id=ci.id,
                dish_id=dish.id,
                restaurant_id=dish.restaurant_id,
                name=dish.name,
                veg_type=dish.veg_type,  # type: ignore[arg-type]
                jain_friendly=dish.jain_friendly,
                spice_level=dish.spice_level,
                allergens=dish_allergens,
                quantity=ci.quantity,
                unit_price=unit_price,
                line_subtotal=line_subtotal,
                prep_minutes=dish.prep_minutes,
                safety_status=evaluation.safety_status,
                profile_safe=evaluation.profile_safe,
                diet_compatible=evaluation.diet_compatible,
                allergen_conflicts=list(evaluation.allergen_conflicts),
                unverified_allergens=list(evaluation.unverified_allergens),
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

    # Distance-tiered delivery fee & Haversine ETA when delivery coordinates exist.
    travel_minutes: int | None = None
    delivery_fee = 0
    if restaurant is not None and user_address is not None:
        dist_km = haversine_km(restaurant.lat, restaurant.lng, user_address.lat, user_address.lng)
        delivery_fee = calculate_delivery_fee(dist_km, settings)
        travel_minutes = calculate_travel_minutes(dist_km, settings)
    elif restaurant is not None:
        delivery_fee = calculate_delivery_fee(0.0, settings)

    subtotal_out, fee_out, tax_out, total_out = calculate_order_totals(subtotal, delivery_fee, settings)
    eta_minutes = (max_prep + travel_minutes) if travel_minutes is not None else max_prep

    return CartResponse(
        cart_id=cart.id,
        version=cart.version,
        restaurant=restaurant_summary,
        items=serialized_items,
        subtotal=subtotal_out,
        delivery_fee=fee_out,
        tax=tax_out,
        tax_rate_percent=settings.tax_rate_percent,
        total=total_out,
        prep_minutes=max_prep,
        travel_minutes=travel_minutes,
        eta_minutes=eta_minutes,
        safety_status=worst_status,
        safety_warnings=warnings,
        supported_allergen_taxonomy=sorted(DATASET_ALLERGEN_TAXONOMY),
        allergen_notice=ALLERGEN_NOTICE,
    )


def _enforce_dish_safety_for_cart(
    db: Session,
    *,
    dish: Dish,
    user: User,
    action: str,
) -> None:
    """Block diet violations and known allergen conflicts; audit every block."""
    evaluation = evaluate_dish_safety(
        dish_veg_type=dish.veg_type,
        dish_jain_friendly=dish.jain_friendly,
        dish_allergens=dish.allergens,
        user_diet=user.diet,
        user_allergens=list(user.allergens or []),
    )
    if not evaluation.diet_compatible:
        alternatives = _find_safe_alternatives(
            db, restaurant_id=dish.restaurant_id, exclude_dish_id=dish.id, user=user
        )
        _log_audit(
            db,
            user_id=user.id,
            action=action,
            outcome="blocked",
            metadata={"reason": "DIET_CONFLICT", "dish_id": dish.id, "diet": user.diet},
        )
        db.commit()
        raise ConflictError(
            code="DIET_CONFLICT",
            message=f"Dish {dish.name} ({dish.id}) is not compatible with your {user.diet} diet.",
            details={"dish_id": dish.id, "veg_type": dish.veg_type, "alternatives": alternatives},
        )
    if evaluation.allergen_conflicts:
        alternatives = _find_safe_alternatives(
            db, restaurant_id=dish.restaurant_id, exclude_dish_id=dish.id, user=user
        )
        _log_audit(
            db,
            user_id=user.id,
            action=action,
            outcome="blocked",
            metadata={
                "reason": "ALLERGEN_CONFLICT",
                "dish_id": dish.id,
                "allergens": list(evaluation.allergen_conflicts),
            },
        )
        db.commit()
        raise ConflictError(
            code="ALLERGEN_CONFLICT",
            message=(
                f"Dish {dish.name} ({dish.id}) conflicts with your allergen profile: "
                f"{', '.join(evaluation.allergen_conflicts)}."
            ),
            details={
                "dish_id": dish.id,
                "allergen_conflicts": list(evaluation.allergen_conflicts),
                "alternatives": alternatives,
            },
        )


@router.get(
    "",
    response_model=CartResponse,
    responses={401: {"model": ErrorResponse}},
    summary="View the authenticated user's active cart",
)
def view_cart(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> CartResponse:
    """Return the caller's active cart with recalculated integer INR totals and safety notices."""
    cart = _get_active_cart(db, current_user.id)
    return _serialize_cart(db, cart=cart, user=current_user, settings=settings)


@router.post(
    "/items",
    response_model=CartResponse,
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
    summary="Add a dish to the authenticated user's cart (increments quantity if already present)",
)
def add_cart_item(
    body: AddCartItemRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> CartResponse:
    """Validate availability, restaurant match, diet, and allergens before adding a dish.

    Repeated additions of the same dish increment its existing quantity (up to 50).
    Every mutation increments `cart.version` and invalidates open order confirmations.
    """
    dish = db.execute(
        select(Dish)
        .options(selectinload(Dish.allergen_tags), selectinload(Dish.restaurant))
        .where(Dish.id == body.dish_id)
    ).scalar_one_or_none()
    if dish is None:
        raise NotFoundError(code="DISH_NOT_FOUND", message=f"Dish {body.dish_id!r} was not found.")

    if body.restaurant_id is not None:
        requested_restaurant = db.get(Restaurant, body.restaurant_id)
        if requested_restaurant is None:
            raise NotFoundError(
                code="RESTAURANT_NOT_FOUND",
                message=f"Restaurant {body.restaurant_id!r} was not found.",
            )
        if dish.restaurant_id != requested_restaurant.id:
            _log_audit(
                db,
                user_id=current_user.id,
                action="cart_item_added",
                outcome="blocked",
                metadata={
                    "reason": "DISH_RESTAURANT_MISMATCH",
                    "dish_id": dish.id,
                    "requested_restaurant_id": requested_restaurant.id,
                    "actual_restaurant_id": dish.restaurant_id,
                },
            )
            db.commit()
            raise ConflictError(
                code="DISH_RESTAURANT_MISMATCH",
                message=f"Dish {dish.id} does not belong to restaurant {requested_restaurant.id}.",
            )

    restaurant = dish.restaurant
    if restaurant is None:
        raise NotFoundError(code="RESTAURANT_NOT_FOUND", message="Restaurant for dish was not found.")

    if not is_restaurant_open(restaurant.is_open, restaurant.open_hours, _local_time_if_enforced(settings), settings):
        _log_audit(
            db,
            user_id=current_user.id,
            action="cart_item_added",
            outcome="blocked",
            metadata={"reason": "RESTAURANT_CLOSED", "restaurant_id": restaurant.id, "dish_id": dish.id},
        )
        db.commit()
        raise ConflictError(
            code="RESTAURANT_CLOSED",
            message=f"Restaurant {restaurant.name} ({restaurant.id}) is closed and cannot accept orders.",
        )

    _enforce_dish_safety_for_cart(db, dish=dish, user=current_user, action="cart_item_added")

    cart = _get_or_create_active_cart(db, current_user.id)

    # Enforce single-restaurant cart semantics.
    if cart.restaurant_id is not None and cart.restaurant_id != restaurant.id and cart.items:
        if not body.replace_cart:
            _log_audit(
                db,
                user_id=current_user.id,
                action="cart_item_added",
                outcome="blocked",
                metadata={
                    "reason": "MULTI_RESTAURANT_CART",
                    "cart_restaurant_id": cart.restaurant_id,
                    "requested_restaurant_id": restaurant.id,
                },
            )
            db.commit()
            raise ConflictError(
                code="MULTI_RESTAURANT_CART",
                message=(
                    f"Your cart currently has items from restaurant {cart.restaurant_id}. "
                    "Clear your cart or set replace_cart=true to switch restaurants."
                ),
            )
        cart.items.clear()
        db.flush()
        cart.restaurant_id = restaurant.id
        cart.restaurant = restaurant
    elif cart.restaurant_id is None:
        cart.restaurant_id = restaurant.id

    existing_item = next((i for i in cart.items if i.dish_id == dish.id), None)
    if existing_item is not None:
        new_quantity = existing_item.quantity + body.quantity
        if new_quantity > MAX_CART_ITEM_QUANTITY:
            raise AppError(
                code="QUANTITY_LIMIT_EXCEEDED",
                message=f"Quantity for dish {dish.id} cannot exceed {MAX_CART_ITEM_QUANTITY}.",
                status_code=422,
            )
        existing_item.quantity = new_quantity
        existing_item.unit_price_snapshot = int(dish.price)
    else:
        cart.items.append(
            CartItem(
                cart_id=cart.id,
                dish_id=dish.id,
                quantity=body.quantity,
                unit_price_snapshot=int(dish.price),
            )
        )

    _bump_cart_version(cart)
    _invalidate_active_confirmations(db, cart.id)
    _log_audit(
        db,
        user_id=current_user.id,
        action="cart_item_added",
        outcome="allowed",
        metadata={
            "cart_id": cart.id,
            "restaurant_id": restaurant.id,
            "dish_id": dish.id,
            "added_quantity": body.quantity,
            "cart_version": cart.version,
        },
    )
    db.commit()

    refreshed = _get_active_cart(db, current_user.id, populate_existing=True)
    return _serialize_cart(db, cart=refreshed, user=current_user, settings=settings)


@router.patch(
    "/items/{dish_id}",
    response_model=CartResponse,
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
    summary="Update quantity of an item in the authenticated user's cart",
)
def update_cart_item(
    dish_id: str,
    body: UpdateCartItemRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> CartResponse:
    """Atomically set a positive quantity for an item strictly inside the caller's cart."""
    normalized_dish_id = dish_id.strip().upper()
    cart = _get_active_cart(db, current_user.id)
    if cart is None:
        raise NotFoundError(code="CART_ITEM_NOT_FOUND", message=f"Item {normalized_dish_id!r} not in cart.")

    target = next((i for i in cart.items if i.dish_id == normalized_dish_id), None)
    if target is None:
        raise NotFoundError(code="CART_ITEM_NOT_FOUND", message=f"Item {normalized_dish_id!r} not in cart.")

    dish = target.dish
    restaurant = cart.restaurant or db.get(Restaurant, dish.restaurant_id)
    if restaurant is None or not is_restaurant_open(
        restaurant.is_open, restaurant.open_hours, _local_time_if_enforced(settings), settings
    ):
        raise ConflictError(
            code="RESTAURANT_CLOSED",
            message="Restaurant is currently closed and cannot accept updates.",
        )

    _enforce_dish_safety_for_cart(db, dish=dish, user=current_user, action="cart_item_updated")

    target.quantity = body.quantity
    target.unit_price_snapshot = int(dish.price)
    _bump_cart_version(cart)
    _invalidate_active_confirmations(db, cart.id)
    _log_audit(
        db,
        user_id=current_user.id,
        action="cart_item_updated",
        outcome="allowed",
        metadata={
            "cart_id": cart.id,
            "dish_id": normalized_dish_id,
            "quantity": body.quantity,
            "cart_version": cart.version,
        },
    )
    db.commit()

    refreshed = _get_active_cart(db, current_user.id)
    return _serialize_cart(db, cart=refreshed, user=current_user, settings=settings)


@router.delete(
    "/items/{dish_id}",
    response_model=CartResponse,
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
    summary="Remove an item from the authenticated user's cart",
)
def remove_cart_item(
    dish_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> CartResponse:
    """Remove a single item from the caller's cart and invalidate open confirmations."""
    normalized_dish_id = dish_id.strip().upper()
    cart = _get_active_cart(db, current_user.id)
    if cart is None:
        raise NotFoundError(code="CART_ITEM_NOT_FOUND", message=f"Item {normalized_dish_id!r} not in cart.")

    target = next((i for i in cart.items if i.dish_id == normalized_dish_id), None)
    if target is None:
        raise NotFoundError(code="CART_ITEM_NOT_FOUND", message=f"Item {normalized_dish_id!r} not in cart.")

    cart.items.remove(target)
    db.flush()
    if not cart.items:
        cart.restaurant_id = None
        cart.restaurant = None

    _bump_cart_version(cart)
    _invalidate_active_confirmations(db, cart.id)
    _log_audit(
        db,
        user_id=current_user.id,
        action="cart_item_removed",
        outcome="allowed",
        metadata={
            "cart_id": cart.id,
            "dish_id": normalized_dish_id,
            "cart_version": cart.version,
        },
    )
    db.commit()

    refreshed = _get_active_cart(db, current_user.id, populate_existing=True)
    return _serialize_cart(db, cart=refreshed, user=current_user, settings=settings)


@router.delete(
    "",
    response_model=CartResponse,
    responses={401: {"model": ErrorResponse}},
    summary="Clear all items from the authenticated user's cart",
)
def clear_cart(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> CartResponse:
    """Clear the caller's active cart (safe no-op if already empty)."""
    cart = _get_active_cart(db, current_user.id)
    if cart is not None:
        cart.items.clear()
        cart.restaurant_id = None
        cart.restaurant = None
        _bump_cart_version(cart)
        _invalidate_active_confirmations(db, cart.id)
        _log_audit(
            db,
            user_id=current_user.id,
            action="cart_cleared",
            outcome="allowed",
            metadata={"cart_id": cart.id, "cart_version": cart.version},
        )
        db.commit()

    refreshed = _get_active_cart(db, current_user.id, populate_existing=True)
    return _serialize_cart(db, cart=refreshed, user=current_user, settings=settings)
