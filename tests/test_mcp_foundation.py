"""Tests for Milestone 3 Stage 3A: official MCP SDK (v2.x) Streamable HTTP & auth foundation."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx2
import pytest
from fastapi.testclient import TestClient
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.server.auth.middleware.auth_context import auth_context_var
from mcp.server.auth.middleware.bearer_auth import AuthenticatedUser

from backend.config import Settings
from backend.main import create_app
from backend.mcp_server import (
    CallerAuthContext,
    TwiggyTokenVerifier,
    build_backend_auth_headers,
    get_caller_auth_context,
)
from backend.security import create_access_token
from backend.seed import seed_database

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATASET_DIR = PROJECT_ROOT / "twiggy_genie_v1"
TEST_SECRET = "test-jwt-secret-stage-3a-at-least-32-chars-long"
MCP_BASE_URL = "http://127.0.0.1:8000"
MCP_URL = f"{MCP_BASE_URL}/mcp"


@pytest.fixture()
def mcp_app(tmp_path: Path):
    db_path = tmp_path / "mcp_stage3a.db"
    settings = Settings(
        app_env="test",
        database_url=f"sqlite:///{db_path.as_posix()}",
        dataset_dir=DATASET_DIR,
    )
    app = create_app(settings=settings, jwt_secret=TEST_SECRET)
    with TestClient(app, base_url=MCP_BASE_URL) as client:
        with app.state.session_factory() as session:
            seed_database(session, DATASET_DIR)
        yield client, app, settings


def _mint_token(client: TestClient, *, diet: str = "veg", city: str = "Bengaluru") -> tuple[str, str]:
    tok_resp = client.post(
        "/api/eval/token",
        json={"diet": diet, "allergens": [], "city": city, "budget": 500},
    )
    assert tok_resp.status_code == 200
    token = tok_resp.json()["token"]
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    return token, me.json()["id"]


def _init_payload(request_id: int = 1) -> dict:
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-11-25",
            "capabilities": {},
            "clientInfo": {"name": "pytest-client", "version": "1.0.0"},
        },
    }


def test_mcp_server_initialized_with_exact_eight_tools(mcp_app) -> None:
    _client, app, _settings = mcp_app
    mcp_server = app.state.mcp_server
    assert mcp_server is not None
    assert "Twiggy Genie" in mcp_server.name
    expected = {
        "search_restaurants",
        "get_menu",
        "add_to_cart",
        "view_cart",
        "preview_order",
        "place_order",
        "track_order",
        "cancel_order",
    }
    registered = [t.name for t in mcp_server._tool_manager.list_tools()]
    assert len(registered) == 8
    assert set(registered) == expected
    # Existing FastAPI migration ran cleanly during the shared lifespan.
    assert app.state.migration_result.status in {"up_to_date", "migrated"}


def test_mcp_endpoint_rejects_missing_and_invalid_tokens_without_leakage(mcp_app, caplog) -> None:
    client, _app, _settings = mcp_app
    caplog.set_level(logging.INFO)
    headers_base = {"Accept": "application/json, text/event-stream"}

    # 1. Missing Authorization header -> 401 RFC 6750 challenge (no 307 redirect!)
    r_missing = client.post("/mcp", json=_init_payload(), headers=headers_base, follow_redirects=False)
    assert r_missing.status_code == 401
    assert "www-authenticate" in {k.lower() for k in r_missing.headers.keys()}
    assert r_missing.headers.get("X-Content-Type-Options") == "nosniff"
    assert r_missing.headers.get("Cache-Control") == "no-store"

    # 2. Non-Bearer scheme -> 401
    r_basic = client.post(
        "/mcp",
        json=_init_payload(),
        headers={**headers_base, "Authorization": "Basic dXNlcjpwYXNz"},
        follow_redirects=False,
    )
    assert r_basic.status_code == 401

    # 3. Malformed token -> 401, never echoed
    bad_token = "malformed.bearer.token-must-not-leak"
    r_malformed = client.post(
        "/mcp",
        json=_init_payload(),
        headers={**headers_base, "Authorization": f"Bearer {bad_token}"},
        follow_redirects=False,
    )
    assert r_malformed.status_code == 401
    assert bad_token not in r_malformed.text
    assert bad_token not in caplog.text

    # 4. Wrong-signature token -> 401, never echoed
    wrong_sig = create_access_token(
        subject="user-x",
        secret_key="completely-different-secret-key-0123456789abcdef",
    )
    r_wrong = client.post(
        "/mcp",
        json=_init_payload(),
        headers={**headers_base, "Authorization": f"Bearer {wrong_sig}"},
        follow_redirects=False,
    )
    assert r_wrong.status_code == 401
    assert wrong_sig not in r_wrong.text
    assert wrong_sig not in caplog.text

    # 5. Tampered payload -> 401
    valid_token, user_id = _mint_token(client)
    h, p, s = valid_token.split(".")
    tampered = f"{h}.{p[:-1]}{'A' if p[-1] != 'A' else 'B'}.{s}"
    r_tampered = client.post(
        "/mcp",
        json=_init_payload(),
        headers={**headers_base, "Authorization": f"Bearer {tampered}"},
        follow_redirects=False,
    )
    assert r_tampered.status_code == 401
    assert tampered not in r_tampered.text

    # 6. Expired token -> 401, never echoed
    expired = create_access_token(
        subject=user_id,
        secret_key=TEST_SECRET,
        expire_minutes=5,
        now=datetime.now(timezone.utc) - timedelta(minutes=10),
    )
    r_expired = client.post(
        "/mcp",
        json=_init_payload(),
        headers={**headers_base, "Authorization": f"Bearer {expired}"},
        follow_redirects=False,
    )
    assert r_expired.status_code == 401
    assert expired not in r_expired.text
    assert expired not in caplog.text

    # Unknown non-MCP routes remain 404 (not accidentally wrapped in 401 auth).
    r_not_found = client.get("/nonexistent-path")
    assert r_not_found.status_code == 404


def test_mcp_streamable_http_handshake_with_official_sdk_client(tmp_path: Path, caplog) -> None:
    """Exercise full MCP Streamable HTTP handshake via official mcp.client.session.ClientSession."""
    caplog.set_level(logging.INFO)
    db_path = tmp_path / "mcp_handshake.db"
    settings = Settings(
        app_env="test",
        database_url=f"sqlite:///{db_path.as_posix()}",
        dataset_dir=DATASET_DIR,
    )
    app = create_app(settings=settings, jwt_secret=TEST_SECRET)

    async def _run_handshake() -> tuple[str, list[str], str]:
        async with app.router.lifespan_context(app):
            with app.state.session_factory() as session:
                seed_database(session, DATASET_DIR)

            transport = httpx2.ASGITransport(app=app)
            async with httpx2.AsyncClient(transport=transport, base_url=MCP_BASE_URL) as http_client:
                tok_resp = await http_client.post(
                    "/api/eval/token",
                    json={"diet": "jain", "allergens": ["peanut"], "city": "Hyderabad", "budget": 500},
                )
                assert tok_resp.status_code == 200
                caller_token = tok_resp.json()["token"]

                # Ensure /api/health continues to work normally alongside /mcp.
                health = await http_client.get("/api/health")
                assert health.status_code == 200

            async with httpx2.AsyncClient(
                transport=transport,
                base_url=MCP_BASE_URL,
                headers={"Authorization": f"Bearer {caller_token}"},
            ) as mcp_http_client:
                async with streamable_http_client(MCP_URL, http_client=mcp_http_client) as (
                    read_stream,
                    write_stream,
                ):
                    async with ClientSession(read_stream, write_stream) as session:
                        init_result = await session.initialize()
                        tools_result = await session.list_tools()
                        return (
                            init_result.server_info.name,
                            [t.name for t in tools_result.tools],
                            caller_token,
                        )

    server_name, tool_names, caller_token = asyncio.run(_run_handshake())
    assert "Twiggy Genie" in server_name
    assert len(tool_names) == 8
    assert set(tool_names) == {
        "search_restaurants",
        "get_menu",
        "add_to_cart",
        "view_cart",
        "preview_order",
        "place_order",
        "track_order",
        "cancel_order",
    }
    assert caller_token not in caplog.text


def test_mcp_dns_rebinding_protection_rejects_untrusted_host(mcp_app) -> None:
    client, _app, _settings = mcp_app
    token, _uid = _mint_token(client)
    resp = client.post(
        "/mcp",
        json=_init_payload(),
        headers={
            "Accept": "application/json, text/event-stream",
            "Authorization": f"Bearer {token}",
            "Host": "evil.attacker.example",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 421


def test_caller_auth_context_isolation_and_redaction() -> None:
    verifier = TwiggyTokenVerifier(secret_key=TEST_SECRET, algorithm="HS256")
    token_a = create_access_token(subject="user-alice", secret_key=TEST_SECRET)
    token_b = create_access_token(subject="user-bob", secret_key=TEST_SECRET)

    # Outside an authenticated request, helpers fail closed.
    with pytest.raises(PermissionError):
        get_caller_auth_context()
    with pytest.raises(PermissionError):
        build_backend_auth_headers()

    async def _run_concurrent() -> tuple[tuple[str, str], tuple[str, str]]:
        info_a = await verifier.verify_token(token_a)
        info_b = await verifier.verify_token(token_b)
        assert info_a is not None and info_b is not None
        assert info_a.subject == "user-alice"
        assert info_b.subject == "user-bob"

        # Invalid token returns None silently without raising or echoing.
        assert await verifier.verify_token("not-a-jwt") is None
        assert await verifier.verify_token("") is None

        # Raw bearer token is redacted from CallerAuthContext.__repr__.
        ctx_sample = CallerAuthContext(user_id="user-alice", bearer_token=token_a)
        assert token_a not in repr(ctx_sample)

        async def _task(access_info, delay_before: float, delay_mid: float) -> tuple[str, str]:
            await asyncio.sleep(delay_before)
            reset_tok = auth_context_var.set(AuthenticatedUser(access_info))
            try:
                await asyncio.sleep(delay_mid)
                ctx = get_caller_auth_context()
                headers = build_backend_auth_headers()
                return ctx.user_id, headers["Authorization"]
            finally:
                auth_context_var.reset(reset_tok)

        res_a, res_b = await asyncio.gather(
            _task(info_a, 0.0, 0.05),
            _task(info_b, 0.01, 0.01),
        )
        return res_a, res_b

    (uid_a, hdr_a), (uid_b, hdr_b) = asyncio.run(_run_concurrent())
    assert uid_a == "user-alice" and hdr_a == f"Bearer {token_a}"
    assert uid_b == "user-bob" and hdr_b == f"Bearer {token_b}"
    # ContextVar must be fully reset after both tasks finish.
    assert auth_context_var.get() is None


def test_second_app_instance_gets_independent_mcp_session_manager(tmp_path: Path) -> None:
    """Verify two sequential app instances can each start/stop cleanly via shared lifespan."""
    for name in ("inst1.db", "inst2.db"):
        settings = Settings(
            app_env="test",
            database_url=f"sqlite:///{(tmp_path / name).as_posix()}",
            dataset_dir=DATASET_DIR,
        )
        app = create_app(settings=settings, jwt_secret=TEST_SECRET)
        with TestClient(app, base_url=MCP_BASE_URL) as client:
            assert client.get("/api/health").status_code == 200
            assert app.state.migration_result.status in {"up_to_date", "migrated"}
            r_unauth = client.post(
                "/mcp",
                json=_init_payload(),
                headers={"Accept": "application/json, text/event-stream"},
                follow_redirects=False,
            )
            assert r_unauth.status_code == 401


def test_mcp_config_validation() -> None:
    with pytest.raises(ValueError, match="MCP_PATH"):
        Settings(mcp_path="mcp")
    with pytest.raises(ValueError, match="MCP_PATH"):
        Settings(mcp_path="/mcp/")
    with pytest.raises(ValueError, match="MCP_ISSUER_URL"):
        Settings(mcp_issuer_url="   ")
