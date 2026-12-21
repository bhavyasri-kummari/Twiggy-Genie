"""Authentication and mandatory evaluation token endpoints (Stage 2A)."""

from __future__ import annotations

import secrets
import uuid

from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.config import Settings
from backend.deps import get_app_settings, get_current_user, get_db
from backend.errors import ForbiddenError
from backend.models import Address, AuditLog, Restaurant, User
from backend.schemas import (
    DATASET_ALLERGEN_TAXONOMY,
    AddressSummary,
    ErrorResponse,
    EvalTokenRequest,
    EvalTokenResponse,
    UserProfileResponse,
)
from backend.security import create_access_token, hash_password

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
    default_address = db.execute(
        select(Address)
        .where(Address.user_id == current_user.id, Address.is_default.is_(True))
        .limit(1)
    ).scalar_one_or_none()

    allergens = list(current_user.allergens or [])
    unverified = sorted(a for a in allergens if a not in DATASET_ALLERGEN_TAXONOMY)

    return UserProfileResponse(
        id=current_user.id,
        diet=current_user.diet,  # type: ignore[arg-type]
        allergens=allergens,
        unverified_allergens=unverified,
        default_city=current_user.default_city,
        default_budget=current_user.default_budget,
        is_eval_user=current_user.is_eval_user,
        default_address=AddressSummary.model_validate(default_address) if default_address else None,
    )
