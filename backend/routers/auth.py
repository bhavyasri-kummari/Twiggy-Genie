"""Authentication and mandatory evaluation token endpoints (Stage 2A)."""

from __future__ import annotations

import secrets
import uuid

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.config import Settings
from backend.deps import get_app_settings, get_current_user, get_db
from backend.errors import AuthenticationError, ConflictError, ForbiddenError, NotFoundError
from backend.models import Address, AuditLog, Restaurant, User
from backend.schemas import (
    DATASET_ALLERGEN_TAXONOMY,
    AddressCreateRequest,
    AddressListResponse,
    AddressSummary,
    AuthTokenResponse,
    ErrorResponse,
    EvalTokenRequest,
    EvalTokenResponse,
    LoginRequest,
    RegisterRequest,
    UpdateProfileRequest,
    UserProfileResponse,
)
from backend.security import create_access_token, hash_password, verify_password

router = APIRouter(prefix="/api", tags=["Authentication"])

# Fallback city centers computed from the audited dataset bounding boxes,
# used only if no restaurants exist yet in the DB for that city.
_FALLBACK_CITY_CENTERS: dict[str, tuple[float, float]] = {
    "Bengaluru": (12.9715, 77.5877),
    "Chennai": (13.0813, 80.2822),
    "Delhi": (28.6182, 77.2077),
    "Hyderabad": (17.3915, 78.4870),
    "Mumbai": (19.0707, 72.8796),
    "Pune": (18.5212, 73.8662),
}


def _resolve_city_coordinates(db: Session, city: str) -> tuple[float, float]:
    """Anchor default eval delivery address inside the target city's restaurant footprint."""
    avg_lat, avg_lng = db.execute(
        select(func.avg(Restaurant.lat), func.avg(Restaurant.lng)).where(Restaurant.city == city)
    ).one()
    if avg_lat is not None and avg_lng is not None:
        return round(float(avg_lat), 5), round(float(avg_lng), 5)
    return _FALLBACK_CITY_CENTERS[city]


@router.post(
    "/eval/token",
    response_model=EvalTokenResponse,
    responses={
        403: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
    summary="Create a fresh isolated evaluation user and return a bearer token",
)
def create_eval_token(
    body: EvalTokenRequest,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> EvalTokenResponse:
    """Create a brand-new isolated evaluation user, default city address, and signed JWT."""
    if not settings.eval_token_enabled:
        raise ForbiddenError(
            code="EVAL_TOKEN_DISABLED",
            message="Evaluation token endpoint is disabled in this environment.",
        )

    user_id = str(uuid.uuid4())
    email = f"eval-{user_id}@eval.twiggy.local"
    lat, lng = _resolve_city_coordinates(db, body.city)

    # Non-login eval user still gets a random scrypt-hashed password (no static password).
    password_hash = hash_password(secrets.token_urlsafe(32))

    user = User(
        id=user_id,
        email=email,
        password_hash=password_hash,
        is_eval_user=True,
        diet=body.diet,
        allergens=list(body.allergens),
        default_city=body.city,
        default_budget=body.budget,
    )
    address = Address(
        user_id=user_id,
        label="Eval Default",
        address_line=f"Eval Delivery Point, {body.city}",
        city=body.city,
        lat=lat,
        lng=lng,
        is_default=True,
    )
    audit = AuditLog(
        user_id=user_id,
        action="eval_token_issued",
        tool_name=None,
        event_metadata={
            "diet": body.diet,
            "allergens": list(body.allergens),
            "city": body.city,
            "budget": body.budget,
            "unverified_allergens": sorted(a for a in body.allergens if a not in DATASET_ALLERGEN_TAXONOMY),
        },
        outcome="allowed",
    )

    db.add_all([user, address, audit])
    db.commit()

    token = create_access_token(
        subject=user_id,
        secret_key=request.app.state.jwt_secret,
        algorithm=settings.jwt_algorithm,
        expire_minutes=settings.jwt_expire_minutes,
        extra_claims={"is_eval_user": True},
    )
    return EvalTokenResponse(token=token)


def _build_user_profile(db: Session, user: User) -> UserProfileResponse:
    default_address = db.execute(
        select(Address)
        .where(Address.user_id == user.id, Address.is_default.is_(True))
        .limit(1)
    ).scalar_one_or_none()
    allergens = list(user.allergens or [])
    unverified = sorted(a for a in allergens if a not in DATASET_ALLERGEN_TAXONOMY)
    return UserProfileResponse(
        id=user.id,
        diet=user.diet,  # type: ignore[arg-type]
        allergens=allergens,
        unverified_allergens=unverified,
        default_city=user.default_city,
        default_budget=user.default_budget,
        is_eval_user=user.is_eval_user,
        default_address=AddressSummary.model_validate(default_address) if default_address else None,
    )


@router.post(
    "/auth/register",
    response_model=AuthTokenResponse,
    status_code=201,
    responses={409: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
    summary="Register a new user account with dietary profile and default city address",
)
def register_user(
    body: RegisterRequest,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> AuthTokenResponse:
    """Create a standard user account with a scrypt-hashed password and signed JWT."""
    existing = db.execute(select(User).where(User.email == body.email)).scalar_one_or_none()
    if existing is not None:
        raise ConflictError(
            code="EMAIL_ALREADY_EXISTS",
            message="An account with this email address already exists.",
        )

    user_id = str(uuid.uuid4())
    lat, lng = _resolve_city_coordinates(db, body.city)
    address_line = body.address_line.strip() or f"Default Delivery Point, {body.city}"

    user = User(
        id=user_id,
        email=body.email,
        password_hash=hash_password(body.password),
        is_eval_user=False,
        diet=body.diet,
        allergens=list(body.allergens),
        default_city=body.city,
        default_budget=body.budget,
    )
    address = Address(
        user_id=user_id,
        label=body.address_label.strip() or "Home",
        address_line=address_line,
        city=body.city,
        lat=lat,
        lng=lng,
        is_default=True,
    )
    audit = AuditLog(
        user_id=user_id,
        action="user_registered",
        tool_name=None,
        event_metadata={"diet": body.diet, "city": body.city, "budget": body.budget},
        outcome="allowed",
    )
    try:
        db.add_all([user, address, audit])
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError(
            code="EMAIL_ALREADY_EXISTS",
            message="An account with this email address already exists.",
        ) from exc

    token = create_access_token(
        subject=user_id,
        secret_key=request.app.state.jwt_secret,
        algorithm=settings.jwt_algorithm,
        expire_minutes=settings.jwt_expire_minutes,
        extra_claims={"is_eval_user": False},
    )
    return AuthTokenResponse(token=token, user=_build_user_profile(db, user))


@router.post(
    "/auth/login",
    response_model=AuthTokenResponse,
    responses={401: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
    summary="Authenticate an existing user with email and password",
)
def login_user(
    body: LoginRequest,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> AuthTokenResponse:
    """Verify credentials in constant time and return a signed Bearer JWT."""
    user = db.execute(select(User).where(User.email == body.email)).scalar_one_or_none()
    if user is None or not verify_password(body.password, user.password_hash):
        raise AuthenticationError(
            code="INVALID_CREDENTIALS",
            message="Invalid email or password.",
        )

    db.add(
        AuditLog(
            user_id=user.id,
            action="user_logged_in",
            tool_name=None,
            event_metadata={"is_eval_user": user.is_eval_user},
            outcome="allowed",
        )
    )
    db.commit()

    token = create_access_token(
        subject=user.id,
        secret_key=request.app.state.jwt_secret,
        algorithm=settings.jwt_algorithm,
        expire_minutes=settings.jwt_expire_minutes,
        extra_claims={"is_eval_user": bool(user.is_eval_user)},
    )
    return AuthTokenResponse(token=token, user=_build_user_profile(db, user))


@router.get(
    "/auth/me",
    response_model=UserProfileResponse,
    responses={401: {"model": ErrorResponse}},
    summary="Return the authenticated user's profile derived from the bearer token",
)
def get_me(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserProfileResponse:
    """Return the caller's profile and default delivery address (strictly token-scoped)."""
    return _build_user_profile(db, current_user)


@router.patch(
    "/profile",
    response_model=UserProfileResponse,
    responses={401: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
    summary="Update the authenticated user's dietary preferences, allergens, city, or budget",
)
def update_profile(
    body: UpdateProfileRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserProfileResponse:
    """Partially update caller preferences derived strictly from the JWT identity."""
    fields_set = body.model_fields_set
    if "diet" in fields_set and body.diet is not None:
        current_user.diet = body.diet
    if "allergens" in fields_set and body.allergens is not None:
        current_user.allergens = list(body.allergens)
    if "default_city" in fields_set and body.default_city is not None:
        current_user.default_city = body.default_city
    if "default_budget" in fields_set:
        current_user.default_budget = body.default_budget

    db.add(
        AuditLog(
            user_id=current_user.id,
            action="profile_updated",
            tool_name=None,
            event_metadata={
                "diet": current_user.diet,
                "allergens": list(current_user.allergens or []),
                "default_city": current_user.default_city,
                "default_budget": current_user.default_budget,
            },
            outcome="allowed",
        )
    )
    db.commit()
    db.refresh(current_user)
    return _build_user_profile(db, current_user)


@router.get(
    "/addresses",
    response_model=AddressListResponse,
    responses={401: {"model": ErrorResponse}},
    summary="List saved delivery addresses for the authenticated user",
)
def list_addresses(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AddressListResponse:
    rows = db.execute(
        select(Address)
        .where(Address.user_id == current_user.id)
        .order_by(Address.is_default.desc(), Address.label.asc(), Address.id.asc())
    ).scalars().all()
    return AddressListResponse(items=[AddressSummary.model_validate(a) for a in rows])


@router.post(
    "/addresses",
    response_model=AddressSummary,
    status_code=201,
    responses={401: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
    summary="Add a saved delivery address for the authenticated user",
)
def create_address(
    body: AddressCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AddressSummary:
    if body.lat is not None and body.lng is not None:
        lat, lng = float(body.lat), float(body.lng)
    else:
        lat, lng = _resolve_city_coordinates(db, body.city)

    has_existing = (
        db.execute(
            select(func.count(Address.id)).where(Address.user_id == current_user.id)
        ).scalar_one()
        > 0
    )
    make_default = bool(body.is_default or not has_existing)
    if make_default:
        existing_defaults = db.execute(
            select(Address).where(Address.user_id == current_user.id, Address.is_default.is_(True))
        ).scalars().all()
        for prev in existing_defaults:
            prev.is_default = False

    addr = Address(
        user_id=current_user.id,
        label=body.label.strip(),
        address_line=body.address_line.strip(),
        city=body.city,
        lat=lat,
        lng=lng,
        is_default=make_default,
    )
    db.add(addr)
    db.commit()
    db.refresh(addr)
    return AddressSummary.model_validate(addr)


@router.delete(
    "/addresses/{address_id}",
    status_code=204,
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
    summary="Delete a saved delivery address owned by the authenticated user",
)
def delete_address(
    address_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    addr = db.execute(
        select(Address).where(Address.id == address_id.strip(), Address.user_id == current_user.id)
    ).scalar_one_or_none()
    if addr is None:
        raise NotFoundError(code="ADDRESS_NOT_FOUND", message="Delivery address not found.")
    was_default = addr.is_default
    db.delete(addr)
    db.flush()
    if was_default:
        replacement = db.execute(
            select(Address).where(Address.user_id == current_user.id).limit(1)
        ).scalar_one_or_none()
        if replacement is not None:
            replacement.is_default = True
    db.commit()
    return Response(status_code=204)
