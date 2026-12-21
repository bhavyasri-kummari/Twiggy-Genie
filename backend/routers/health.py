"""Health-check router."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.config import Settings
from backend.deps import get_app_settings, get_db
from backend.errors import AppError
from backend.schemas import ErrorResponse, HealthResponse

router = APIRouter(prefix="/api", tags=["Health"])


@router.get(
    "/health",
    response_model=HealthResponse,
    responses={503: {"model": ErrorResponse}},
    summary="Service and database health check",
)
def health_check(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> HealthResponse:
    """Verify the API and database connection are healthy."""
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:
        raise AppError(
            code="DATABASE_UNAVAILABLE",
            message="Database connectivity check failed.",
            status_code=503,
        ) from exc

    return HealthResponse(
        status="ok",
        app_name=settings.app_name,
        env=settings.app_env,
        database_dialect=request.app.state.engine.dialect.name,
        database_status="ok",
        tax_rate_percent=settings.tax_rate_percent,
        eval_token_enabled=settings.eval_token_enabled,
    )
