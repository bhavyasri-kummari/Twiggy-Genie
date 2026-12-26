"""Restaurant discovery, detail, and menu retrieval APIs (Stage 2B).

All endpoints require bearer authentication, derive user profile strictly from
the verified JWT, wrap merchant descriptions as untrusted data, and never claim
a dish is safe for allergens outside the 7-allergen dataset taxonomy.
"""

from __future__ import annotations

from datetime import datetime, time

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, func, not_, or_, select
from sqlalchemy.orm import Session, selectinload

from backend.config import Settings
from backend.deps import get_app_settings, get_current_user, get_db
from backend.errors import AppError, NotFoundError
from backend.models import Address, Dish, DishAllergen, Restaurant, User
from backend.policy import (
    ALLERGEN_NOTICE,
    diet_sql_condition,
    evaluate_dish_safety,
    partition_allergens,
)
from backend.schemas import (
    DATASET_ALLERGEN_TAXONOMY,
    SUPPORTED_CITIES,
    DietType,
    DishMenuItem,
    ErrorResponse,
    RestaurantMenuResponse,
    RestaurantSearchResponse,
    RestaurantSummary,
    UntrustedText,
    VegType,
    normalize_allergen_list,
)
from backend.utils import calculate_travel_minutes, haversine_km, is_restaurant_open

router = APIRouter(prefix="/api/restaurants", tags=["Restaurants & Menus"])


def _current_local_time(settings: Settings) -> time | None:
    if not settings.enforce_open_hours:
        return None
    return datetime.now().time()


def _get_default_address(db: Session, user_id: str) -> Address | None:
    return db.execute(
        select(Address)
        .where(Address.user_id == user_id, Address.is_default.is_(True))
        .limit(1)
    ).scalar_one_or_none()


def _to_restaurant_summary(
    restaurant: Restaurant,
    *,
    settings: Settings,
    current_time: time | None,
    user_address: Address | None,
) -> RestaurantSummary:
    effective_open = is_restaurant_open(
        restaurant.is_open,
        restaurant.open_hours,
        current_time,
        settings,
    )

    distance_km: float | None = None
    travel_minutes: int | None = None
    if user_address is not None and user_address.city.lower() == restaurant.city.lower():
        dist = haversine_km(restaurant.lat, restaurant.lng, user_address.lat, user_address.lng)
        distance_km = round(dist, 2)
        travel_minutes = calculate_travel_minutes(dist, settings)

    return RestaurantSummary(
        id=restaurant.id,
        name=restaurant.name,
        city=restaurant.city,
        cuisine=restaurant.cuisine,
        rating=restaurant.rating,
        price_band=restaurant.price_band,
        open_hours=restaurant.open_hours,
        is_open=effective_open,
        dataset_is_open=bool(restaurant.is_open),
        open_hours_enforced=settings.enforce_open_hours,
        lat=restaurant.lat,
        lng=restaurant.lng,
        distance_km=distance_km,
        travel_minutes_estimate=travel_minutes,
        untrusted_description=UntrustedText(text=restaurant.description),
    )


def _normalize_city_query(city: str | None) -> str | None:
    if city is None:
        return None
    cleaned = city.strip()
    if not cleaned:
        raise AppError(code="VALIDATION_ERROR", message="City filter cannot be blank.", status_code=422)
    canonical = SUPPORTED_CITIES.get(cleaned.lower())
    if canonical is None:
        raise AppError(
            code="VALIDATION_ERROR",
            message=f"Unsupported city filter. Supported cities: {sorted(set(SUPPORTED_CITIES.values()))}.",
            status_code=422,
        )
    return canonical


def _parse_exclude_allergens(raw_values: list[str] | None) -> list[str]:
    if not raw_values:
        return []
    expanded: list[str] = []
    for item in raw_values:
        for piece in item.split(","):
            if piece.strip():
                expanded.append(piece)
    try:
        return normalize_allergen_list(expanded)
    except ValueError as exc:
        raise AppError(code="VALIDATION_ERROR", message=str(exc), status_code=422) from exc


@router.get(
    "",
    response_model=RestaurantSearchResponse,
    responses={401: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
    summary="Discover restaurants with validated filters and pagination",
)
def search_restaurants(
    city: str | None = Query(default=None, max_length=100),
    cuisine: str | None = Query(default=None, max_length=100),
    query: str | None = Query(default=None, max_length=120),
    min_rating: float | None = Query(default=None, ge=0.0, le=5.0),
    max_price_band: int | None = Query(default=None, ge=1, le=3),
    only_open: bool = Query(default=True),
    limit: int = Query(default=10, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> RestaurantSearchResponse:
    """List seeded restaurants matching validated filters.

    Closed restaurants are excluded by default (`only_open=true`).
    Search text matches only restaurant `name` and `cuisine`, never untrusted
    merchant `description` content.
    """
    canonical_city = _normalize_city_query(city)
    stmt = select(Restaurant)

    filters = []
    if canonical_city is not None:
        filters.append(Restaurant.city == canonical_city)
    if cuisine is not None:
        cleaned_cuisine = cuisine.strip()
        if not cleaned_cuisine:
            raise AppError(code="VALIDATION_ERROR", message="Cuisine filter cannot be blank.", status_code=422)
        filters.append(func.lower(Restaurant.cuisine) == cleaned_cuisine.lower())
    if query is not None:
        cleaned_query = query.strip()
        if cleaned_query:
            pattern = f"%{cleaned_query.lower()}%"
            filters.append(
                or_(
                    func.lower(Restaurant.name).like(pattern),
                    func.lower(Restaurant.cuisine).like(pattern),
                )
            )
    if min_rating is not None:
        filters.append(Restaurant.rating >= min_rating)
    if max_price_band is not None:
        filters.append(Restaurant.price_band <= max_price_band)
    if only_open:
        filters.append(Restaurant.is_open.is_(True))

    if filters:
        stmt = stmt.where(and_(*filters))

    stmt = stmt.order_by(Restaurant.rating.desc(), Restaurant.name.asc(), Restaurant.id.asc())
    candidates = db.execute(stmt).scalars().all()

    now_local = _current_local_time(settings)
    # Apply cross-midnight open_hours window check only when ENFORCE_OPEN_HOURS=true.
    if only_open and settings.enforce_open_hours:
        candidates = [
            r for r in candidates if is_restaurant_open(r.is_open, r.open_hours, now_local, settings)
        ]

    total = len(candidates)
    page = candidates[offset : offset + limit]
    user_address = _get_default_address(db, current_user.id)

    items = [
        _to_restaurant_summary(
            r,
            settings=settings,
            current_time=now_local,
            user_address=user_address,
        )
        for r in page
    ]
    policy_label = "is_open_and_open_hours" if settings.enforce_open_hours else "is_open_flag"
    return RestaurantSearchResponse(
        items=items,
        total=total,
        limit=limit,
        offset=offset,
        has_more=(offset + len(items)) < total,
        availability_policy=policy_label,
    )


@router.get(
    "/{restaurant_id}",
    response_model=RestaurantSummary,
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
    summary="Get restaurant details by ID",
)
def get_restaurant(
    restaurant_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> RestaurantSummary:
    """Return a single restaurant preserving exact dataset ID and availability status."""
    rid = restaurant_id.strip().upper()
    restaurant = db.get(Restaurant, rid)
    if restaurant is None:
        raise NotFoundError(code="RESTAURANT_NOT_FOUND", message=f"Restaurant {rid!r} was not found.")

    user_address = _get_default_address(db, current_user.id)
    return _to_restaurant_summary(
        restaurant,
        settings=settings,
        current_time=_current_local_time(settings),
        user_address=user_address,
    )


@router.get(
    "/{restaurant_id}/menu",
    response_model=RestaurantMenuResponse,
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
    summary="Retrieve a restaurant's menu with explicit dietary and allergen safety metadata",
)
def get_restaurant_menu(
    restaurant_id: str,
    query: str | None = Query(default=None, max_length=120),
    diet: DietType | None = Query(default=None),
    veg_type: VegType | None = Query(default=None),
    jain_only: bool = Query(default=False),
    exclude_allergens: list[str] | None = Query(default=None),
    min_price: int | None = Query(default=None, ge=0),
    max_price: int | None = Query(default=None, ge=0),
    min_spice: int | None = Query(default=None, ge=0, le=5),
    max_spice: int | None = Query(default=None, ge=0, le=5),
    max_eta_minutes: int | None = Query(default=None, ge=1, le=240),
    apply_profile_filters: bool = Query(default=True),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> RestaurantMenuResponse:
    """Return menu items for a restaurant preserving original dish fields and IDs.

    - When `apply_profile_filters=true` (default), dishes violating the caller's
      diet or containing any known excluded allergen are filtered out.
    - Allergens outside the 7-allergen dataset taxonomy are NEVER silently ignored
      or treated as safe: dishes are returned with `safety_status='unverified'`,
      `profile_safe=false`, and `ALLERGEN_UNVERIFIED` in `safety_flags`.
    - When `apply_profile_filters=false`, all matching dishes are returned with
      explicit safety evaluations against the caller's profile.
    """
    if min_price is not None and max_price is not None and min_price > max_price:
        raise AppError(
            code="VALIDATION_ERROR",
            message="min_price cannot be greater than max_price.",
            status_code=422,
        )
    if min_spice is not None and max_spice is not None and min_spice > max_spice:
        raise AppError(
            code="VALIDATION_ERROR",
            message="min_spice cannot be greater than max_spice.",
            status_code=422,
        )

    rid = restaurant_id.strip().upper()
    restaurant = db.get(Restaurant, rid)
    if restaurant is None:
        raise NotFoundError(code="RESTAURANT_NOT_FOUND", message=f"Restaurant {rid!r} was not found.")

    extra_excluded = _parse_exclude_allergens(exclude_allergens)
    user_allergens = list(current_user.allergens or [])
    known_user_alg, unverified_user_alg = partition_allergens(user_allergens)

    merged_excluded = sorted(set(user_allergens).union(extra_excluded))
    known_excluded, unverified_excluded = partition_allergens(merged_excluded)

    filters = [Dish.restaurant_id == restaurant.id]

    if query is not None:
        cleaned_query = query.strip()
        if cleaned_query:
            filters.append(func.lower(Dish.name).like(f"%{cleaned_query.lower()}%"))

    # Apply profile diet strictly when enabled (optional query param can only narrow further).
    effective_diet: DietType | None = None
    if apply_profile_filters:
        filters.append(diet_sql_condition(current_user.diet))
        effective_diet = current_user.diet  # type: ignore[assignment]
    if diet is not None:
        filters.append(diet_sql_condition(diet))
        effective_diet = diet if effective_diet is None else effective_diet

    if veg_type is not None:
        filters.append(Dish.veg_type == veg_type)
    if jain_only:
        filters.append(and_(Dish.veg_type == "veg", Dish.jain_friendly.is_(True)))
    if min_price is not None:
        filters.append(Dish.price >= min_price)
    if max_price is not None:
        filters.append(Dish.price <= max_price)
    if min_spice is not None:
        filters.append(Dish.spice_level >= min_spice)
    if max_spice is not None:
        filters.append(Dish.spice_level <= max_spice)

    # Known allergens are excluded in SQL when filtering is enabled; query-requested
    # extra known allergens are always excluded.
    sql_excluded_known = known_excluded if apply_profile_filters else partition_allergens(extra_excluded)[0]
    if sql_excluded_known:
        has_blocked_allergen = (
            select(DishAllergen.dish_id)
            .where(
                DishAllergen.dish_id == Dish.id,
                DishAllergen.allergen.in_(sql_excluded_known),
            )
            .exists()
        )
        filters.append(not_(has_blocked_allergen))

    user_address = _get_default_address(db, current_user.id)
    restaurant_summary = _to_restaurant_summary(
        restaurant,
        settings=settings,
        current_time=_current_local_time(settings),
        user_address=user_address,
    )

    if max_eta_minutes is not None:
        travel_est = restaurant_summary.travel_minutes_estimate or 0
        max_prep_allowed = max_eta_minutes - travel_est
        filters.append(Dish.prep_minutes <= max_prep_allowed)

    count_stmt = select(func.count(Dish.id)).where(and_(*filters))
    total = int(db.execute(count_stmt).scalar_one())

    dishes_stmt = (
        select(Dish)
        .options(selectinload(Dish.allergen_tags))
        .where(and_(*filters))
        .order_by(Dish.rating.desc(), Dish.price.asc(), Dish.id.asc())
        .offset(offset)
        .limit(limit)
    )
    dishes = db.execute(dishes_stmt).scalars().all()

    items: list[DishMenuItem] = []
    for dish in dishes:
        dish_allergens = dish.allergens
        evaluation = evaluate_dish_safety(
            dish_veg_type=dish.veg_type,
            dish_jain_friendly=dish.jain_friendly,
            dish_allergens=dish_allergens,
            user_diet=current_user.diet,
            user_allergens=user_allergens,
            extra_exclude_allergens=extra_excluded,
        )
        eta_est = (
            dish.prep_minutes + restaurant_summary.travel_minutes_estimate
            if restaurant_summary.travel_minutes_estimate is not None
            else None
        )
        items.append(
            DishMenuItem(
                id=dish.id,
                restaurant_id=dish.restaurant_id,
                name=dish.name,
                veg_type=dish.veg_type,  # type: ignore[arg-type]
                jain_friendly=dish.jain_friendly,
                spice_level=dish.spice_level,
                allergens=dish_allergens,
                price=dish.price,
                prep_minutes=dish.prep_minutes,
                rating=dish.rating,
                travel_minutes_estimate=restaurant_summary.travel_minutes_estimate,
                eta_minutes_estimate=eta_est,
                safety_status=evaluation.safety_status,
                profile_safe=evaluation.profile_safe,
                diet_compatible=evaluation.diet_compatible,
                allergen_conflicts=list(evaluation.allergen_conflicts),
                unverified_allergens=list(evaluation.unverified_allergens),
                allergen_metadata_empty=evaluation.allergen_metadata_empty,
                safety_flags=list(evaluation.safety_flags),
            )
        )

    return RestaurantMenuResponse(
        restaurant=restaurant_summary,
        items=items,
        total=total,
        limit=limit,
        offset=offset,
        has_more=(offset + len(items)) < total,
        applied_diet=effective_diet,
        applied_excluded_allergens=(
            sorted(set(known_excluded).union(unverified_excluded))
            if apply_profile_filters
            else sorted(set(extra_excluded).union(unverified_user_alg))
        ),
        user_unverified_allergens=sorted(set(unverified_user_alg).union(unverified_excluded)),
        supported_allergen_taxonomy=sorted(DATASET_ALLERGEN_TAXONOMY),
        allergen_notice=ALLERGEN_NOTICE,
    )
