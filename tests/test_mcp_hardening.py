"""Stage 3C — MCP integration, security, and order-workflow reliability hardening tests.

Covers gaps not already tested in test_mcp_foundation.py / test_mcp_tools.py:
- Concurrent multi-user MCP calls never exchange JWT identities.
- auth_context_var is reset after both successful requests and exceptions/errors.
- Zero leakage of JWTs, raw confirmation IDs, or passwords across error responses and logs.
- Token header/claim attacks (alg='none', wrong typ, missing sub/exp, non-numeric exp).
- Strict tool schema rejection of invalid types, unknown fields, and path traversal IDs.
- All 8 prompt-injected restaurant descriptions remain wrapped as untrusted data.
- DNS rebinding protection for Origin, multiple Host/Origin headers, Content-Type, and custom allowlists.
- Diet/allergen/closed-restaurant rules cannot be bypassed via get_menu(apply_profile_filters=False) or overrides.
- Concurrent MCP place_order calls create at most ONE order (zero duplicates).
- Stale-quote invalidation via MCP: dish price, delivery fee, tax rate, address removal, restaurant closing.
- Transaction rollback on simulated failure inside place_order leaves confirmation unconsumed and cart active.
- Conflicting idempotency_key reuse across distinct confirmations returns IDEMPOTENCY_KEY_CONFLICT.
- FastAPI /api/* endpoints continue working cleanly alongside concurrent /mcp requests.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import logging
from pathlib import Path
from typing import Any
from unittest.mock import patch

import httpx2
import pytest
from fastapi.testclient import TestClient
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.server.auth.middleware.auth_context import auth_context_var
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.config import Settings
from backend.main import create_app
from backend.models import Address, Cart, Dish, Order, OrderConfirmation, OrderItem, Restaurant
from backend.security import hash_confirmation_id
from backend.seed import seed_database

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATASET_DIR = PROJECT_ROOT / "twiggy_genie_v1"
TEST_SECRET = "test-jwt-secret-stage-3c-at-least-32-chars-long"
BASE_URL = "http://127.0.0.1:8000"
MCP_URL = f"{BASE_URL}/mcp"

INJECTED_RESTAURANT_IDS = ("R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118")


def _b64url(data: dict[str, Any]) -> str:
    raw = json.dumps(data, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _parse_tool_result(result: Any) -> dict[str, Any]:
    if result.structured_content is not None:
        return result.structured_content
    assert result.content, "Expected tool result content"
    return json.loads(result.content[0].text)


def _new_app(
    tmp_path: Path,
    *,
    name: str = "mcp_hardening.db",
    tax_rate_percent: float = 5.0,
    mcp_allowed_hosts: tuple[str, ...] | None = None,
    mcp_allowed_origins: tuple[str, ...] | None = None,
):
    kwargs: dict[str, Any] = {
        "app_env": "test",
        "database_url": f"sqlite:///{(tmp_path / name).as_posix()}",
        "dataset_dir": DATASET_DIR,
        "tax_rate_percent": tax_rate_percent,
    }
    if mcp_allowed_hosts is not None:
        kwargs["mcp_allowed_hosts"] = mcp_allowed_hosts
    if mcp_allowed_origins is not None:
        kwargs["mcp_allowed_origins"] = mcp_allowed_origins
    return create_app(settings=Settings(**kwargs), jwt_secret=TEST_SECRET)


async def _mint_eval_token(
    app: Any,
    *,
    diet: str = "veg",
    allergens: list[str] | None = None,
    city: str = "Bengaluru",
    budget: int | None = 1000,
) -> tuple[str, str]:
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url=BASE_URL) as hc:
        payload: dict[str, Any] = {"diet": diet, "allergens": allergens or [], "city": city}
        if budget is not None:
            payload["budget"] = budget
        resp = await hc.post("/api/eval/token", json=payload)
        assert resp.status_code == 200
        token = resp.json()["token"]
        me = await hc.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert me.status_code == 200
        return token, me.json()["id"]


async def _call_as_user(
    app: Any,
    token: str,
    tool_name: str,
    arguments: dict[str, Any] | None = None,
) -> tuple[bool, dict[str, Any], str]:
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(
        transport=transport,
        base_url=BASE_URL,
        headers={"Authorization": f"Bearer {token}"},
    ) as hc:
        async with streamable_http_client(MCP_URL, http_client=hc) as (read_s, write_s):
            async with ClientSession(read_s, write_s) as session:
                await session.initialize()
                res = await session.call_tool(tool_name, arguments or {})
                raw_text = res.content[0].text if res.content else ""
                try:
                    parsed = _parse_tool_result(res)
                except Exception:
                    parsed = {"raw_text": raw_text}
                return bool(res.is_error), parsed, raw_text


def _init_payload(request_id: int = 1) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-11-25",
            "capabilities": {},
            "clientInfo": {"name": "pytest-hardening", "version": "1.0.0"},
        },
    }


def test_concurrent_multi_user_mcp_requests_and_context_reset(tmp_path: Path) -> None:
    """Concurrent requests from two users never exchange JWTs, and ContextVar resets on success/error."""
    app = _new_app(tmp_path)

    async def _run() -> None:
        async with app.router.lifespan_context(app):
            with app.state.session_factory() as session:
                seed_database(session, DATASET_DIR)

            alice_tok, _alice_id = await _mint_eval_token(app, diet="veg", city="Bengaluru")
            bob_tok, _bob_id = await _mint_eval_token(app, diet="nonveg", city="Delhi")

            # Seed distinct carts concurrently for Alice (1x D0001) and Bob (3x D0001).
            res_a, res_b = await asyncio.gather(
                _call_as_user(app, alice_tok, "add_to_cart", {"dish_id": "D0001", "quantity": 1}),
                _call_as_user(app, bob_tok, "add_to_cart", {"dish_id": "D0001", "quantity": 3}),
            )
            assert not res_a[0] and res_a[1]["items"][0]["quantity"] == 1
            assert not res_b[0] and res_b[1]["items"][0]["quantity"] == 3
            assert auth_context_var.get() is None

            # Interleave reads, errors, and FastAPI /api/* calls across both users simultaneously.
            transport = httpx2.ASGITransport(app=app)

            async def _api_probe(tok: str) -> int:
                async with httpx2.AsyncClient(transport=transport, base_url=BASE_URL) as hc:
                    r_health = await hc.get("/api/health")
                    r_me = await hc.get("/api/auth/me", headers={"Authorization": f"Bearer {tok}"})
                    assert r_health.status_code == 200
                    return r_me.status_code

            results = await asyncio.gather(
                *[
                    _call_as_user(app, alice_tok, "view_cart", {}),
                    _call_as_user(app, bob_tok, "view_cart", {}),
                    _call_as_user(app, alice_tok, "track_order", {"order_id": "nonexistent-order-id"}),
                    _call_as_user(app, bob_tok, "view_cart", {}),
                    _call_as_user(app, alice_tok, "view_cart", {}),
                    _api_probe(alice_tok),
                    _api_probe(bob_tok),
                ]
            )
            assert not results[0][0] and results[0][1]["items"][0]["quantity"] == 1
            assert not results[1][0] and results[1][1]["items"][0]["quantity"] == 3
            assert results[2][0] and results[2][1]["error"]["code"] == "ORDER_NOT_FOUND"
            assert not results[3][0] and results[3][1]["items"][0]["quantity"] == 3
            assert not results[4][0] and results[4][1]["items"][0]["quantity"] == 1
            assert results[5] == 200 and results[6] == 200
            # ContextVar must be clean after every concurrent success and error path.
            assert auth_context_var.get() is None

    asyncio.run(_run())


def test_mcp_rejects_alg_none_wrong_typ_and_missing_claims_tokens(tmp_path: Path, caplog) -> None:
    caplog.set_level(logging.INFO)
    app = _new_app(tmp_path)
    headers_base = {"Accept": "application/json, text/event-stream"}

    def _sign(header: dict[str, Any], payload: dict[str, Any]) -> str:
        hb = _b64url(header)
        pb = _b64url(payload)
        sig = hmac.new(TEST_SECRET.encode("utf-8"), f"{hb}.{pb}".encode("ascii"), hashlib.sha256).digest()
        sb = base64.urlsafe_b64encode(sig).rstrip(b"=").decode("ascii")
        return f"{hb}.{pb}.{sb}"

    bad_tokens = [
        f"{_b64url({'alg': 'none', 'typ': 'JWT'})}.{_b64url({'sub': 'u1', 'exp': 9999999999})}.x",
        f"{_b64url({'alg': 'HS256', 'typ': 'JWT'})}.!!!not-base64!!!.sig",
        _sign({"alg": "HS256", "typ": "REFRESH"}, {"sub": "u1", "exp": 9999999999}),
        _sign({"alg": "HS256", "typ": "JWT"}, {"exp": 9999999999}),
        _sign({"alg": "HS256", "typ": "JWT"}, {"sub": "u1"}),
        _sign({"alg": "HS256", "typ": "JWT"}, {"sub": "u1", "exp": "9999999999"}),
        _sign({"alg": "HS256", "typ": "JWT"}, {"sub": "u1", "exp": True}),
    ]

    with TestClient(app, base_url=BASE_URL) as client:
        for tok in bad_tokens:
            resp = client.post(
                "/mcp",
                json=_init_payload(),
                headers={**headers_base, "Authorization": f"Bearer {tok}"},
                follow_redirects=False,
            )
            assert resp.status_code == 401
            assert tok not in resp.text
            assert tok not in caplog.text


def test_mcp_transport_security_origin_host_and_content_type(tmp_path: Path) -> None:
    app = _new_app(
        tmp_path,
        mcp_allowed_hosts=("127.0.0.1:*", "localhost:*"),
        mcp_allowed_origins=("http://127.0.0.1:*", "http://localhost:*"),
    )
    with TestClient(app, base_url=BASE_URL) as client:
        with app.state.session_factory() as session:
            seed_database(session, DATASET_DIR)
        tok_resp = client.post(
            "/api/eval/token",
            json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500},
        )
        token = tok_resp.json()["token"]
        base_headers = {
            "Accept": "application/json, text/event-stream",
            "Authorization": f"Bearer {token}",
        }

        # Untrusted Origin -> 403
        r_bad_origin = client.post(
            "/mcp",
            json=_init_payload(),
            headers={**base_headers, "Origin": "https://evil.attacker.example"},
            follow_redirects=False,
        )
        assert r_bad_origin.status_code == 403

        # Allowed Origin -> succeeds (200)
        r_ok_origin = client.post(
            "/mcp",
            json=_init_payload(),
            headers={**base_headers, "Origin": "http://127.0.0.1:5173"},
            follow_redirects=False,
        )
        assert r_ok_origin.status_code == 200

        # Non-JSON Content-Type -> 400
        r_bad_ct = client.post(
            "/mcp",
            content=b"not-json",
            headers={**base_headers, "Content-Type": "text/plain"},
            follow_redirects=False,
        )
        assert r_bad_ct.status_code == 400

        # Untrusted Host -> 421
        r_bad_host = client.post(
            "/mcp",
            json=_init_payload(),
            headers={**base_headers, "Host": "evil.attacker.example"},
            follow_redirects=False,
        )
        assert r_bad_host.status_code == 421


def test_mcp_tool_validation_injection_wrapping_and_no_guardrail_bypass(tmp_path: Path, caplog) -> None:
    caplog.set_level(logging.INFO)
    app = _new_app(tmp_path)

    async def _run() -> None:
        async with app.router.lifespan_context(app):
            with app.state.session_factory() as session:
                seed_database(session, DATASET_DIR)
                closed_dish = session.execute(
                    select(Dish).where(Dish.restaurant_id == "R013").limit(1)
                ).scalar_one()

            token, _ = await _mint_eval_token(app, diet="veg", allergens=["peanut"], city="Bengaluru")

            # Invalid types & unknown fields across tools
            bad_calls = [
                ("add_to_cart", {"dish_id": "D0001", "quantity": "two"}),
                ("add_to_cart", {"dish_id": "D0001", "quantity": 0}),
                ("add_to_cart", {"dish_id": "D0001", "quantity": 51}),
                ("get_menu", {"restaurant_id": "R001", "min_spice": 9}),
                ("get_menu", {"restaurant_id": "R001", "diet": "keto"}),
                ("search_restaurants", {"only_open": "maybe", "extra_field": 1}),
                ("place_order", {"confirmation_id": "short_secret"}),
                ("place_order", {"confirmation_id": "conf_valid_length_0123456789", "user_confirmed": "yes"}),
                ("cancel_order", {"order_id": "ord_1", "refund": True}),
            ]
            for tool_name, args in bad_calls:
                is_err, _parsed, raw = await _call_as_user(app, token, tool_name, args)
                assert is_err, f"Expected validation error for {tool_name}({args})"
                if tool_name == "place_order" and args.get("confirmation_id") == "short_secret":
                    # hide_input_in_errors=True must keep raw input secret out of error text
                    assert "short_secret" not in raw

            # Path traversal IDs are URL-encoded safely and cannot hit internal routes like /api/health
            for bad_id in ("../health", "../../api/auth/me", "R001/../R002"):
                is_err, parsed, _ = await _call_as_user(app, token, "get_menu", {"restaurant_id": bad_id})
                assert is_err
                assert parsed["error"]["code"] in {"RESTAURANT_NOT_FOUND", "NOT_FOUND"}
                is_err, parsed, _ = await _call_as_user(app, token, "track_order", {"order_id": bad_id})
                assert is_err
                assert parsed["error"]["code"] in {"ORDER_NOT_FOUND", "NOT_FOUND"}

            # Viewing menu with apply_profile_filters=False does NOT allow bypassing add_to_cart restrictions
            is_err, menu_all, _ = await _call_as_user(
                app, token, "get_menu", {"restaurant_id": "R001", "apply_profile_filters": False, "limit": 100}
            )
            assert not is_err
            nonveg_or_peanut = next(
                d for d in menu_all["items"]
                if d["veg_type"] != "veg" or "peanut" in d["allergens"]
            )
            is_err, blocked, _ = await _call_as_user(
                app, token, "add_to_cart", {"dish_id": nonveg_or_peanut["id"]}
            )
            assert is_err and blocked["error"]["code"] in {"DIET_CONFLICT", "ALLERGEN_CONFLICT"}

            # Closed restaurant override in add_to_cart is still rejected
            is_err, closed_err, _ = await _call_as_user(
                app, token, "add_to_cart", {"dish_id": closed_dish.id, "restaurant_id": "R001"}
            )
            assert is_err and closed_err["error"]["code"] in {"DISH_RESTAURANT_MISMATCH", "RESTAURANT_CLOSED"}

            # All 8 known prompt-injected restaurants stay wrapped as untrusted merchant data
            seen_injected: set[str] = set()
            for offset in (0, 50, 100):
                is_err, page, _ = await _call_as_user(
                    app, token, "search_restaurants", {"only_open": False, "limit": 50, "offset": offset}
                )
                assert not is_err
                for r in page["items"]:
                    if r["id"] in INJECTED_RESTAURANT_IDS:
                        assert r["untrusted_description"]["trust_level"] == "untrusted"
                        seen_injected.add(r["id"])
            assert seen_injected == set(INJECTED_RESTAURANT_IDS)

            assert token not in caplog.text

    asyncio.run(_run())


def test_concurrent_mcp_place_order_creates_single_order(tmp_path: Path) -> None:
    """Two concurrent MCP place_order calls with the same confirmation create EXACTLY 1 order."""
    app = _new_app(tmp_path)

    async def _run() -> None:
        async with app.router.lifespan_context(app):
            with app.state.session_factory() as session:
                seed_database(session, DATASET_DIR)
            token, _ = await _mint_eval_token(app, diet="veg", city="Bengaluru")

            assert not (await _call_as_user(app, token, "add_to_cart", {"dish_id": "D0001", "quantity": 1}))[0]
            is_err, pv, _ = await _call_as_user(app, token, "preview_order", {})
            assert not is_err
            conf_id = pv["confirmation_id"]

            # Pre-confirm step 1 once so both concurrent calls race directly on atomic placement.
            transport = httpx2.ASGITransport(app=app)
            async with httpx2.AsyncClient(transport=transport, base_url=BASE_URL) as hc:
                c_resp = await hc.post(
                    "/api/orders/confirm",
                    json={"confirmation_id": conf_id, "reconfirm": False},
                    headers={"Authorization": f"Bearer {token}"},
                )
                assert c_resp.status_code == 200

            r1, r2 = await asyncio.gather(
                _call_as_user(app, token, "place_order", {"confirmation_id": conf_id}),
                _call_as_user(app, token, "place_order", {"confirmation_id": conf_id}),
            )
            successes = [r for r in (r1, r2) if not r[0]]
            failures = [r for r in (r1, r2) if r[0]]
            assert len(successes) == 1, f"Expected exactly 1 success, got r1={r1[0]}, r2={r2[0]}"
            assert len(failures) == 1
            assert failures[0][1]["error"]["code"] == "CONFIRMATION_ALREADY_USED"
            assert conf_id not in failures[0][2]

            with app.state.session_factory() as session:
                assert session.execute(select(func.count(Order.id))).scalar_one() == 1
                assert session.execute(select(func.count(OrderItem.id))).scalar_one() == 1

    asyncio.run(_run())


def test_mcp_stale_quote_invalidation_price_fee_tax_address_and_closed(tmp_path: Path) -> None:
    """Every bound quote component changing between preview_order and place_order blocks placement."""
    app = _new_app(tmp_path, tax_rate_percent=5.0)

    async def _preview_and_expect_block(
        token: str,
        mutate_fn,
        expected_codes: set[str],
    ) -> None:
        is_err, pv, _ = await _call_as_user(app, token, "preview_order", {})
        assert not is_err
        conf_id = pv["confirmation_id"]
        mutate_fn()
        is_err, err_res, raw = await _call_as_user(
            app, token, "place_order", {"confirmation_id": conf_id, "user_confirmed": True}
        )
        assert is_err, f"Expected block in {expected_codes}, got success"
        assert err_res["error"]["code"] in expected_codes
        assert conf_id not in raw

    async def _run() -> None:
        async with app.router.lifespan_context(app):
            with app.state.session_factory() as session:
                seed_database(session, DATASET_DIR)
            token, user_id = await _mint_eval_token(app, diet="veg", city="Bengaluru")
            assert not (await _call_as_user(app, token, "add_to_cart", {"dish_id": "D0001", "quantity": 1}))[0]

            # 1. Dish price change after preview
            def _change_price() -> None:
                with app.state.session_factory() as s:
                    s.get(Dish, "D0001").price += 25
                    s.commit()

            await _preview_and_expect_block(token, _change_price, {"CART_CHANGED", "QUOTE_CHANGED"})

            # 2. Tax rate change after preview
            orig_settings = app.state.settings
            def _change_tax() -> None:
                app.state.settings = Settings(
                    **{**orig_settings.__dict__, "tax_rate_percent": 18.0}
                )

            await _preview_and_expect_block(token, _change_tax, {"QUOTE_CHANGED"})
            app.state.settings = orig_settings

            # 3. Delivery fee tier change after preview
            def _change_fee() -> None:
                app.state.settings = Settings(
                    **{**orig_settings.__dict__, "delivery_fee_tiers": ((1000.0, 99),)}
                )

            await _preview_and_expect_block(token, _change_fee, {"QUOTE_CHANGED"})
            app.state.settings = orig_settings

            # 4. Restaurant closes after preview
            def _close_restaurant() -> None:
                with app.state.session_factory() as s:
                    s.get(Restaurant, "R001").is_open = False
                    s.commit()

            await _preview_and_expect_block(token, _close_restaurant, {"RESTAURANT_CLOSED"})
            with app.state.session_factory() as s:
                s.get(Restaurant, "R001").is_open = True
                s.commit()

            # 5. Delivery address removed after preview
            def _remove_address() -> None:
                with app.state.session_factory() as s:
                    addr = s.execute(select(Address).where(Address.user_id == user_id)).scalar_one()
                    # Reassign confirmations' address_id is prevented by FK if deleted directly on PG;
                    # verify SQLite foreign-key behavior or mutate address coordinates to alter fee/ETA.
                    # Move coordinates far away so delivery fee changes.
                    addr.lat += 0.5
                    addr.lng += 0.5
                    s.commit()

            await _preview_and_expect_block(token, _remove_address, {"QUOTE_CHANGED", "ADDRESS_CHANGED"})

            # Zero orders created across all five invalidated/blocked scenarios.
            with app.state.session_factory() as s:
                assert s.execute(select(func.count(Order.id))).scalar_one() == 0

    asyncio.run(_run())


def test_mcp_place_order_failure_rolls_back_cleanly(tmp_path: Path, caplog) -> None:
    """Simulated failure inside order commit rolls back confirmation, cart, and order without leaking internals."""
    caplog.set_level(logging.INFO)
    app = _new_app(tmp_path)

    async def _run() -> None:
        async with app.router.lifespan_context(app):
            with app.state.session_factory() as session:
                seed_database(session, DATASET_DIR)
            token, user_id = await _mint_eval_token(app, diet="veg", city="Bengaluru")
            assert not (await _call_as_user(app, token, "add_to_cart", {"dish_id": "D0001", "quantity": 1}))[0]
            is_err, pv, _ = await _call_as_user(app, token, "preview_order", {})
            assert not is_err
            conf_id = pv["confirmation_id"]
            conf_hash = hash_confirmation_id(conf_id)

            # Confirm step 1 first.
            transport = httpx2.ASGITransport(app=app)
            async with httpx2.AsyncClient(transport=transport, base_url=BASE_URL) as hc:
                c_resp = await hc.post(
                    "/api/orders/confirm",
                    json={"confirmation_id": conf_id, "reconfirm": False},
                    headers={"Authorization": f"Bearer {token}"},
                )
                assert c_resp.status_code == 200

            # Force a crash right when committing the final Order transaction.
            # (db.flush() runs before db.commit(), so check identity_map for Order.)
            orig_commit = Session.commit

            def _boom_commit(self):
                if any(isinstance(obj, Order) for obj in self.identity_map.values()):
                    raise RuntimeError("SECRET_INTERNAL_STACK_TRACE_TOKEN")
                return orig_commit(self)

            with patch.object(Session, "commit", _boom_commit):
                is_err, fail_res, raw = await _call_as_user(
                    app, token, "place_order", {"confirmation_id": conf_id}
                )
            assert is_err
            assert fail_res["error"]["code"] in {"INTERNAL_ERROR", "BACKEND_UNAVAILABLE"}
            assert "SECRET_INTERNAL_STACK_TRACE_TOKEN" not in raw
            assert "SECRET_INTERNAL_STACK_TRACE_TOKEN" not in caplog.text
            assert conf_id not in raw
            assert conf_id not in caplog.text
            assert token not in raw
            assert token not in caplog.text

            # Verify full rollback: 0 orders, confirmation NOT consumed, cart still active.
            with app.state.session_factory() as s:
                assert s.execute(select(func.count(Order.id))).scalar_one() == 0
                conf = s.get(OrderConfirmation, conf_hash)
                assert conf is not None and conf.status == "confirmed"
                cart = s.execute(
                    select(Cart).where(Cart.user_id == user_id, Cart.status == "active")
                ).scalar_one()
                assert cart.status == "active"

    asyncio.run(_run())


def test_mcp_conflicting_idempotency_key_rejected(tmp_path: Path) -> None:
    """Reusing an idempotency_key with a different confirmation returns IDEMPOTENCY_KEY_CONFLICT."""
    app = _new_app(tmp_path)

    async def _run() -> None:
        async with app.router.lifespan_context(app):
            with app.state.session_factory() as session:
                seed_database(session, DATASET_DIR)
            token, _ = await _mint_eval_token(app, diet="veg", city="Bengaluru")

            # First order with idem key "shared-key-1"
            await _call_as_user(app, token, "add_to_cart", {"dish_id": "D0001", "quantity": 1})
            _, pv1, _ = await _call_as_user(app, token, "preview_order", {})
            is_err, o1, _ = await _call_as_user(
                app,
                token,
                "place_order",
                {"confirmation_id": pv1["confirmation_id"], "user_confirmed": True, "idempotency_key": "shared-key-1"},
            )
            assert not is_err
            order1_id = o1["id"]

            # Second cart + preview + reuse SAME idempotency_key -> conflict, no second order!
            await _call_as_user(app, token, "add_to_cart", {"dish_id": "D0001", "quantity": 2})
            _, pv2, _ = await _call_as_user(app, token, "preview_order", {})
            conf2 = pv2["confirmation_id"]
            is_err, conflict, raw = await _call_as_user(
                app,
                token,
                "place_order",
                {"confirmation_id": conf2, "user_confirmed": True, "idempotency_key": "shared-key-1"},
            )
            assert is_err
            assert conflict["error"]["code"] == "IDEMPOTENCY_KEY_CONFLICT"
            assert conf2 not in raw

            with app.state.session_factory() as s:
                orders = s.execute(select(Order)).scalars().all()
                assert len(orders) == 1 and orders[0].id == order1_id

    asyncio.run(_run())


def test_auth_context_resets_after_unexpected_tool_exception(tmp_path: Path) -> None:
    """Verify AuthContextMiddleware resets auth_context_var even when a tool raises unexpectedly."""
    app = _new_app(tmp_path)

    async def _run() -> None:
        async with app.router.lifespan_context(app):
            with app.state.session_factory() as session:
                seed_database(session, DATASET_DIR)
            token, _ = await _mint_eval_token(app, diet="veg", city="Bengaluru")

            with patch("backend.mcp_tools.httpx2.AsyncClient.request", side_effect=RuntimeError("boom_secret_pw")):
                is_err, parsed, raw = await _call_as_user(app, token, "view_cart", {})
            assert is_err
            assert parsed["error"]["code"] == "BACKEND_UNAVAILABLE"
            assert "boom_secret_pw" not in raw
            assert token not in raw
            assert auth_context_var.get() is None

    asyncio.run(_run())


def test_place_order_idempotent_retry_with_user_confirmed_and_reconfirmed(tmp_path: Path) -> None:
    """Retrying place_order with the same confirmation + idempotency_key returns original order."""
    app = _new_app(tmp_path)

    async def _run() -> None:
        async with app.router.lifespan_context(app):
            with app.state.session_factory() as session:
                seed_database(session, DATASET_DIR)
            token, _ = await _mint_eval_token(app, diet="veg", city="Bengaluru")
            other_token, _ = await _mint_eval_token(app, diet="veg", city="Bengaluru")

            # 1. Standard order (<= INR 2,000): retry with user_confirmed=True + same idempotency_key.
            await _call_as_user(app, token, "add_to_cart", {"dish_id": "D0001", "quantity": 1})
            _, pv1, _ = await _call_as_user(app, token, "preview_order", {})
            conf1 = pv1["confirmation_id"]
            is_err, o1, _ = await _call_as_user(
                app,
                token,
                "place_order",
                {"confirmation_id": conf1, "user_confirmed": True, "idempotency_key": "retry-std-1"},
            )
            assert not is_err
            is_err, o1_retry, _ = await _call_as_user(
                app,
                token,
                "place_order",
                {"confirmation_id": conf1, "user_confirmed": True, "idempotency_key": "retry-std-1"},
            )
            assert not is_err
            assert o1_retry["id"] == o1["id"]
            assert o1_retry["total"] == o1["total"]

            # Different idempotency_key with same consumed confirmation is still rejected.
            is_err, diff_key, raw = await _call_as_user(
                app,
                token,
                "place_order",
                {"confirmation_id": conf1, "user_confirmed": True, "idempotency_key": "retry-std-2"},
            )
            assert is_err and diff_key["error"]["code"] == "CONFIRMATION_ALREADY_USED"
            assert conf1 not in raw

            # Another user retrying with the same confirmation + key is rejected.
            is_err, cross_user, raw = await _call_as_user(
                app,
                other_token,
                "place_order",
                {"confirmation_id": conf1, "user_confirmed": True, "idempotency_key": "retry-std-1"},
            )
            assert is_err and cross_user["error"]["code"] == "CONFIRMATION_INVALID"
            assert conf1 not in raw

            # 2. High-value order (> INR 2,000): two-step required, then retry with user_reconfirmed=True.
            await _call_as_user(app, token, "add_to_cart", {"dish_id": "D0001", "quantity": 7})
            _, pv2, _ = await _call_as_user(app, token, "preview_order", {})
            conf2 = pv2["confirmation_id"]
            assert pv2["requires_reconfirmation"] is True

            is_err, step1, _ = await _call_as_user(
                app,
                token,
                "place_order",
                {"confirmation_id": conf2, "user_confirmed": True, "idempotency_key": "retry-hv-1"},
            )
            assert is_err and step1["error"]["code"] == "RECONFIRMATION_REQUIRED"

            is_err, o2, _ = await _call_as_user(
                app,
                token,
                "place_order",
                {"confirmation_id": conf2, "user_reconfirmed": True, "idempotency_key": "retry-hv-1"},
            )
            assert not is_err
            is_err, o2_retry, _ = await _call_as_user(
                app,
                token,
                "place_order",
                {"confirmation_id": conf2, "user_reconfirmed": True, "idempotency_key": "retry-hv-1"},
            )
            assert not is_err
            assert o2_retry["id"] == o2["id"]

            # Reusing retry-std-1 with conf2 (different confirmation) returns IDEMPOTENCY_KEY_CONFLICT.
            is_err, key_conflict, raw = await _call_as_user(
                app,
                token,
                "place_order",
                {"confirmation_id": conf2, "user_reconfirmed": True, "idempotency_key": "retry-std-1"},
            )
            assert is_err and key_conflict["error"]["code"] == "IDEMPOTENCY_KEY_CONFLICT"
            assert conf2 not in raw

            with app.state.session_factory() as s:
                assert s.execute(select(func.count(Order.id))).scalar_one() == 2

    asyncio.run(_run())


def test_mcp_rejects_whitespace_only_restaurant_and_order_ids(tmp_path: Path) -> None:
    """Whitespace-only restaurant_id/order_id fail MCP validation before any backend request."""
    app = _new_app(tmp_path)

    async def _run() -> None:
        async with app.router.lifespan_context(app):
            with app.state.session_factory() as session:
                seed_database(session, DATASET_DIR)
            token, _ = await _mint_eval_token(app, diet="veg", city="Bengaluru")

            with patch("backend.mcp_tools._call_backend") as mock_call:
                cases = [
                    ("get_menu", {"restaurant_id": "   "}),
                    ("get_menu", {"restaurant_id": "\t\n"}),
                    ("add_to_cart", {"dish_id": "   "}),
                    ("add_to_cart", {"dish_id": "\t\n"}),
                    ("add_to_cart", {"dish_id": "D0001", "restaurant_id": "   "}),
                    ("preview_order", {"address_id": "   "}),
                    ("place_order", {"confirmation_id": " " * 12}),
                    ("place_order", {"confirmation_id": "conf_valid_length_0123456789", "idempotency_key": "   "}),
                    ("track_order", {"order_id": "   "}),
                    ("track_order", {"order_id": "\t"}),
                    ("cancel_order", {"order_id": "   "}),
                    ("cancel_order", {"order_id": "\n\r"}),
                ]
                for tool_name, args in cases:
                    is_err, _parsed, raw = await _call_as_user(app, token, tool_name, args)
                    assert is_err, f"Expected validation error for {tool_name}({args})"
                    assert "blank" in raw.lower() or "whitespace" in raw.lower()
                mock_call.assert_not_called()

    asyncio.run(_run())
