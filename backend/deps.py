"""FastAPI dependencies for settings, database sessions, and bearer authentication."""

from __future__ import annotations

from collections.abc import Generator

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from backend.config import Settings
from backend.errors import AuthenticationError
from backend.models import User
from backend.security import TokenError, decode_access_token

_bearer_scheme = HTTPBearer(auto_error=False)


def get_app_settings(request: Request) -> Settings:
    """Return the Settings instance bound to the current FastAPI app."""
    return request.app.state.settings


def get_db(request: Request) -> Generator[Session, None, None]:
    """Provide a request-scoped SQLAlchemy session with guaranteed cleanup."""
    session_factory = request.app.state.session_factory
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> User:
    """Authenticate caller strictly from the Authorization: Bearer token.

    Never accepts a user_id parameter from query strings or request bodies.
    Never logs or echoes the raw bearer token.
    """
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise AuthenticationError(
            code="AUTHENTICATION_REQUIRED",
            message="Missing or invalid Authorization bearer header.",
        )

    secret_key: str = request.app.state.jwt_secret
    try:
        payload = decode_access_token(
            credentials.credentials,
            secret_key=secret_key,
            algorithm=settings.jwt_algorithm,
        )
    except TokenError as exc:
        raise AuthenticationError(code=exc.code, message=exc.message) from exc

    user_id = payload["sub"]
    user = db.get(User, user_id)
    if user is None:
        raise AuthenticationError(code="INVALID_TOKEN", message="Authenticated user no longer exists.")

    return user
