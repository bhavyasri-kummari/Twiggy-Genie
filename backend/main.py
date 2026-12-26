"""FastAPI application factory with explicit migration lifecycle (Stage 2A)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import threading

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from starlette.responses import Response
from starlette.routing import Route

from backend.config import Settings, get_settings
from backend.db import create_db_engine, create_session_factory, init_db
from backend.errors import register_exception_handlers
from backend.mcp_server import create_mcp_http_app, create_mcp_server
from backend.mcp_tools import register_mcp_tools
from backend.migrations import run_migrations
from backend.routers import auth, cart, chat, health, orders, restaurants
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

    # Create per-app MCP server & Streamable HTTP sub-app BEFORE entering lifespan
    # so `mcp_server.session_manager` is initialized and managed by FastAPI's
    # single lifespan context manager (no second independent app lifecycle).
    mcp_server = create_mcp_server(resolved_settings, jwt_secret=resolved_secret)
    mcp_http_app = create_mcp_http_app(mcp_server, resolved_settings)

    lifespan_lock = threading.Lock()
    lifespan_state = {"depth": 0}

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        with lifespan_lock:
            is_owner = lifespan_state["depth"] == 0
            lifespan_state["depth"] += 1

        if not is_owner:
            try:
                yield
            finally:
                with lifespan_lock:
                    lifespan_state["depth"] -= 1
            return

        engine = create_db_engine(resolved_settings.database_url)
        session_factory = create_session_factory(engine)
        app.state.engine = engine
        app.state.session_factory = session_factory

        # Safe initialization: creates missing tables without dropping existing data,
        # then runs explicit idempotent column migrations before accepting requests.
        try:
            init_db(engine)
            app.state.migration_result = run_migrations(engine)
            async with mcp_server.session_manager.run():
                yield
        finally:
            engine.dispose()
            with lifespan_lock:
                lifespan_state["depth"] -= 1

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
    app.state.mcp_server = mcp_server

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
        if request.url.path.startswith(("/api/", resolved_settings.mcp_path)):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    register_exception_handlers(app)
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(restaurants.router)
    app.include_router(cart.router)
    app.include_router(orders.router)
    app.include_router(chat.router)

    # Register the exact 8 mandatory MCP business tools (delegating in-process
    # to this FastAPI app with caller JWT propagation; zero direct DB access).
    register_mcp_tools(mcp_server, app)

    # Register the exact `/mcp` Streamable HTTP route (not a catch-all Mount("/"))
    # so `POST /mcp` matches with no 307 redirect, FastAPI 404s stay JSON, and
    # routes added after `create_app()` are never shadowed.
    app.router.routes.append(
        Route(resolved_settings.mcp_path, endpoint=mcp_http_app)
    )

    return app


app = create_app()
