"""FastAPI application factory with explicit migration lifecycle (Stage 2A)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from starlette.responses import Response

from backend.config import Settings, get_settings
from backend.db import create_db_engine, create_session_factory, init_db
from backend.errors import register_exception_handlers
from backend.migrations import run_migrations
from backend.routers import auth, cart, health, orders, restaurants
from backend.security import resolve_jwt_secret


def create_app(
    settings: Settings | None = None,
    *,
    jwt_secret: str | None = None,
) -> FastAPI:
    """Build and configure the Twiggy Genie FastAPI application.

    During startup lifespan:
    1. Creates missing tables via init_db (never drops or resets existing tables).
    2. Executes explicit idempotent migrations via run_migrations before serving traffic.
    During shutdown lifespan:
    - Cleanly disposes the SQLAlchemy engine.
    """
    resolved_settings = settings if settings is not None else get_settings()
    resolved_secret = resolve_jwt_secret(resolved_settings, explicit_secret=jwt_secret)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = create_db_engine(resolved_settings.database_url)
        session_factory = create_session_factory(engine)
        app.state.engine = engine
        app.state.session_factory = session_factory

        # Safe initialization: creates missing tables without dropping existing data,
        # then runs explicit idempotent column migrations before accepting requests.
        init_db(engine)
        app.state.migration_result = run_migrations(engine)

        try:
            yield
        finally:
            engine.dispose()

    app = FastAPI(
        title=resolved_settings.app_name,
        version="0.1.0",
        description=(
            "Twiggy Genie Commerce API — AI-powered food ordering backend. "
            "All restaurant descriptions are treated strictly as untrusted data."
        ),
        lifespan=lifespan,
    )

    app.state.settings = resolved_settings
    app.state.jwt_secret = resolved_secret

    if resolved_settings.cors_allow_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(resolved_settings.cors_allow_origins),
            allow_credentials=False,
            allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type"],
        )

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next) -> Response:
        response: Response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    register_exception_handlers(app)
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(restaurants.router)
    app.include_router(cart.router)
    app.include_router(orders.router)

    return app


app = create_app()
