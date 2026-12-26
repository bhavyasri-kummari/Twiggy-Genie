"""Comprehensive tests for Milestone 3 Stage 3B: all 8 mandatory MCP business tools.

Every business flow is executed end-to-end through the official MCP Python SDK
(`streamable_http_client` + `ClientSession`) over Streamable HTTP against `/mcp`,
with in-process authenticated delegation to the FastAPI backend.
"""

from __future__ import annotations

import ast
import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx2
import pytest
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import func, select

from backend.config import Settings
from backend.main import create_app
from backend.mcp_tools import MANDATORY_MCP_TOOLS
from backend.models import Dish, Order, OrderConfirmation, User
from backend.security import create_access_token, hash_confirmation_id
from backend.seed import seed_database

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATASET_DIR = PROJECT_ROOT / "twiggy_genie_v1"
TEST_SECRET = "test-jwt-secret-stage-3b-at-least-32-chars-long"
BASE_URL = "http://127.0.0.1:8000"
MCP_URL = f"{BASE_URL}/mcp"


def _parse_tool_result(result: Any) -> dict[str, Any]:
    if result.structured_content is not None:
        return result.structured_content
    assert result.content, "Expected tool result content"
    return json.loads(result.content[0].text)


def _new_app(tmp_path: Path, *, tax_rate_percent: float = 5.0):
    db_path = tmp_path / "mcp_tools.db"
    settings = Settings(
        app_env="test",
        database_url=f"sqlite:///{db_path.as_posix()}",
        dataset_dir=DATASET_DIR,
        tax_rate_percent=tax_rate_percent,
    )
    return create_app(settings=settings, jwt_secret=TEST_SECRET)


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


def test_mcp_modules_have_zero_direct_database_access() -> None:
    """Static check proving MCP server/tools never import SQLAlchemy or backend ORM/DB."""
    forbidden_prefixes = ("sqlalchemy", "backend.db", "backend.models")
    for rel in ("backend/mcp_server.py", "backend/mcp_tools.py"):
        tree = ast.parse((PROJECT_ROOT / rel).read_text(encoding="utf-8"), filename=rel)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith(forbidden_prefixes), (
                        f"{rel} must not import {alias.name}"
                    )
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith(forbidden_prefixes), (
                    f"{rel} must not import from {node.module}"
                )


def test_exact_eight_tools_and_strict_schemas(tmp_path: Path) -> None:
    app = _new_app(tmp_path)

    async def _run() -> list[Any]:
        async with app.router.lifespan_context(app):
            with app.state.session_factory() as session:
                seed_database(session, DATASET_DIR)
            token, _uid = await _mint_eval_token(app)
            transport = httpx2.ASGITransport(app=app)
            async with httpx2.AsyncClient(
                transport=transport,
                base_url=BASE_URL,
                headers={"Authorization": f"Bearer {token}"},
            ) as hc:
                async with streamable_http_client(MCP_URL, http_client=hc) as (read_s, write_s):
                    async with ClientSession(read_s, write_s) as session:
                        await session.initialize()
                        return (await session.list_tools()).tools

    tools = asyncio.run(_run())
    names = [t.name for t in tools]
    assert len(names) == 8
    assert set(names) == set(MANDATORY_MCP_TOOLS)

    for tool in tools:
        assert tool.description and len(tool.description) > 20
        schema = tool.input_schema
        assert schema.get("additionalProperties") is False, f"{tool.name} must forbid extra properties"

    by_name = {t.name: t for t in tools}

    # search_restaurants canonical filter descriptions
    sr_props = by_name["search_restaurants"].input_schema["properties"]
    assert "Bengaluru" in sr_props["city"].get("description", "")
    assert "Biryani" in sr_props["cuisine"].get("description", "")
    assert "description" in sr_props["query"].get("description", "").lower()

    # get_menu exact restaurant_id description (preserved)
    get_menu_tool = by_name["get_menu"]
    assert "restaurant_id" in (get_menu_tool.description or "")
    assert "display name" in (get_menu_tool.description or "").lower()
    rid_prop = get_menu_tool.input_schema["properties"]["restaurant_id"]
    rid_desc = rid_prop.get("description", "")
    assert "R031" in rid_desc
    assert "search_restaurants" in rid_desc
    assert "display name" in rid_desc.lower()

    # add_to_cart exact dish_id & optional restaurant_id descriptions
    atc_tool = by_name["add_to_cart"]
    assert "dish_id" in (atc_tool.description or "")
    atc_props = atc_tool.input_schema["properties"]
    assert "D0769" in atc_props["dish_id"].get("description", "")
    assert "display name" in atc_props["dish_id"].get("description", "").lower()
    assert "R031" in atc_props["restaurant_id"].get("description", "")
    assert "display name" in atc_props["restaurant_id"].get("description", "").lower()

    # preview_order optional address_id description
    po_addr_desc = by_name["preview_order"].input_schema["properties"]["address_id"].get("description", "")
    assert "default delivery address" in po_addr_desc.lower()
    assert "uuid" in po_addr_desc.lower()

    # place_order confirmation_id & idempotency_key descriptions
    place_props = by_name["place_order"].input_schema["properties"]
    conf_desc = place_props["confirmation_id"].get("description", "")
    assert "preview_order" in conf_desc
    assert "[REDACTED]" in conf_desc
    assert "never invent" in conf_desc.lower()
    assert "idempotency" in place_props["idempotency_key"].get("description", "").lower()

    # track_order & cancel_order exact case-sensitive order_id UUID descriptions
    track_tool = by_name["track_order"]
    track_oid_desc = track_tool.input_schema["properties"]["order_id"].get("description", "")
    assert "case-sensitive" in track_oid_desc.lower()
    assert "uuid" in track_oid_desc.lower()
    assert "conf_*" in track_oid_desc
    assert "omit" in track_oid_desc.lower()

    cancel_tool = by_name["cancel_order"]
    cancel_oid_desc = cancel_tool.input_schema["properties"]["order_id"].get("description", "")
    assert "case-sensitive" in cancel_oid_desc.lower()
    assert "uuid" in cancel_oid_desc.lower()
    assert "conf_*" in cancel_oid_desc


def test_end_to_end_all_eight_tools_via_official_mcp_client(tmp_path: Path, caplog) -> None:
    caplog.set_level(logging.INFO)
    app = _new_app(tmp_path, tax_rate_percent=5.0)

    async def _run() -> tuple[str, str]:
        async with app.router.lifespan_context(app):
            with app.state.session_factory() as session:
                seed_database(session, DATASET_DIR)

            token, _uid = await _mint_eval_token(app, diet="veg", allergens=["peanut"], city="Bengaluru")
            transport = httpx2.ASGITransport(app=app)
            async with httpx2.AsyncClient(
                transport=transport,
                base_url=BASE_URL,
                headers={"Authorization": f"Bearer {token}"},
            ) as hc:
                async with streamable_http_client(MCP_URL, http_client=hc) as (read_s, write_s):
                    async with ClientSession(read_s, write_s) as session:
                        await session.initialize()

                        # 1. search_restaurants
                        sr = await session.call_tool(
                            "search_restaurants",
                            {"city": "Bengaluru", "max_price_band": 2, "limit": 50},
                        )
                        assert not sr.is_error
                        sr_data = _parse_tool_result(sr)
                        assert sr_data["ok"] is True
                        r_ids = {r["id"] for r in sr_data["items"]}
                        assert "R001" in r_ids and "R013" not in r_ids
                        # Verify untrusted merchant wrapper preserved
                        r001 = next(r for r in sr_data["items"] if r["id"] == "R001")
                        assert r001["untrusted_description"]["trust_level"] == "untrusted"

                        # 2. get_menu
                        gm = await session.call_tool(
                            "get_menu",
                            {"restaurant_id": "R001", "min_spice": 3, "max_spice": 5},
                        )
                        assert not gm.is_error
                        gm_data = _parse_tool_result(gm)
                        assert any(d["id"] == "D0001" for d in gm_data["items"])
                        assert all(
                            d["veg_type"] == "veg" and "peanut" not in d["allergens"]
                            for d in gm_data["items"]
                        )

                        # 3. add_to_cart (add twice -> qty increments to 2)
                        a1 = await session.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 1})
                        assert not a1.is_error
                        a2 = await session.call_tool(
                            "add_to_cart",
                            {"dish_id": "D0001", "restaurant_id": "R001", "quantity": 1},
                        )
                        assert not a2.is_error
                        assert _parse_tool_result(a2)["items"][0]["quantity"] == 2

                        # 4. view_cart
                        vc = await session.call_tool("view_cart", {})
                        assert not vc.is_error
                        vc_data = _parse_tool_result(vc)
                        assert vc_data["subtotal"] == 686
                        assert vc_data["tax"] == 34  # 686 * 5% = 34.30 -> 34
                        assert vc_data["total"] == 686 + vc_data["delivery_fee"] + 34

                        # 5. preview_order
                        pv = await session.call_tool("preview_order", {})
                        assert not pv.is_error
                        pv_data = _parse_tool_result(pv)
                        conf_id = pv_data["confirmation_id"]
                        assert pv_data["requires_reconfirmation"] is False
                        assert "expires" in pv_data["confirmation_guidance"].lower()

                        # Unconfirmed placement rejected (403 CONFIRMATION_REQUIRED)
                        unconf = await session.call_tool("place_order", {"confirmation_id": conf_id})
                        assert unconf.is_error
                        assert _parse_tool_result(unconf)["error"]["code"] == "CONFIRMATION_REQUIRED"
                        assert conf_id not in unconf.content[0].text

                        # 6. place_order with explicit user_confirmed=True + idempotency_key
                        pl = await session.call_tool(
                            "place_order",
                            {
                                "confirmation_id": conf_id,
                                "user_confirmed": True,
                                "idempotency_key": "mcp-idem-001",
                            },
                        )
                        assert not pl.is_error
                        pl_data = _parse_tool_result(pl)
                        order_id = pl_data["id"]
                        assert pl_data["status"] == "placed"
                        assert pl_data["total"] == pv_data["total"]

                        # Idempotent retry returns the same order
                        retry = await session.call_tool(
                            "place_order",
                            {"confirmation_id": conf_id, "idempotency_key": "mcp-idem-001"},
                        )
                        assert not retry.is_error
                        assert _parse_tool_result(retry)["id"] == order_id

                        # Reusing confirmation without idempotency key fails
                        replay = await session.call_tool("place_order", {"confirmation_id": conf_id})
                        assert replay.is_error
                        assert _parse_tool_result(replay)["error"]["code"] == "CONFIRMATION_ALREADY_USED"
                        assert conf_id not in replay.content[0].text

                        # 7. track_order (specific & list)
                        tr = await session.call_tool("track_order", {"order_id": order_id})
                        assert not tr.is_error
                        assert _parse_tool_result(tr)["id"] == order_id
                        tl = await session.call_tool("track_order", {})
                        assert not tl.is_error
                        assert _parse_tool_result(tl)["total"] == 1

                        # 8. cancel_order (and idempotent repeat)
                        cn = await session.call_tool(
                            "cancel_order",
                            {"order_id": order_id, "reason": "MCP test cancel"},
                        )
                        assert not cn.is_error
                        cn_data = _parse_tool_result(cn)
                        assert cn_data["status"] == "cancelled"
                        assert cn_data["refund_status"] == "processed"
                        assert cn_data["refund"]["amount"] == cn_data["total"]
                        assert cn_data["refund"]["is_simulated"] is True
                        assert cn_data["already_cancelled"] is False

                        cn2 = await session.call_tool("cancel_order", {"order_id": order_id})
                        assert not cn2.is_error
                        cn2_data = _parse_tool_result(cn2)
                        assert cn2_data["already_cancelled"] is True
                        assert cn2_data["refund"]["reference_id"] == cn_data["refund"]["reference_id"]

                        return token, conf_id

    token, conf_id = asyncio.run(_run())
    assert token not in caplog.text
    assert conf_id not in caplog.text


def test_mcp_high_value_order_enforces_two_step_reconfirmation(tmp_path: Path) -> None:
    app = _new_app(tmp_path, tax_rate_percent=5.0)

    async def _run() -> None:
        async with app.router.lifespan_context(app):
            with app.state.session_factory() as session:
                seed_database(session, DATASET_DIR)
            token, _uid = await _mint_eval_token(app, diet="veg", city="Bengaluru", budget=500)

            await _call_as_user(app, token, "add_to_cart", {"dish_id": "D0001", "quantity": 7})
            is_err, pv, _ = await _call_as_user(app, token, "preview_order", {})
            assert not is_err
            assert pv["subtotal"] == 2401
            assert pv["requires_reconfirmation"] is True
            assert pv["budget_exceeded"] is True
            conf_id = pv["confirmation_id"]

            # Cannot collapse both steps into a single call
            is_err, both, _ = await _call_as_user(
                app,
                token,
                "place_order",
                {"confirmation_id": conf_id, "user_confirmed": True, "user_reconfirmed": True},
            )
            assert is_err and both["error"]["code"] == "TWO_STEP_CONFIRMATION_REQUIRED"

            # Cannot jump to step 2 before step 1
            is_err, skip, _ = await _call_as_user(
                app,
                token,
                "place_order",
                {"confirmation_id": conf_id, "user_reconfirmed": True},
            )
            assert is_err and skip["error"]["code"] == "INITIAL_CONFIRMATION_REQUIRED"

            # Step 1 records initial confirm and MUST stop with RECONFIRMATION_REQUIRED
            is_err, step1, _ = await _call_as_user(
                app,
                token,
                "place_order",
                {"confirmation_id": conf_id, "user_confirmed": True},
            )
            assert is_err
            assert step1["error"]["code"] == "RECONFIRMATION_REQUIRED"
            assert step1["error"]["category"] == "reconfirmation_required"
            assert step1["error"]["details"]["ready_to_place"] is False

            with app.state.session_factory() as session:
                assert session.execute(select(func.count(Order.id))).scalar_one() == 0

            # Step 2 (separate explicit user reconfirmation) places the order
            is_err, step2, _ = await _call_as_user(
                app,
                token,
                "place_order",
                {"confirmation_id": conf_id, "user_reconfirmed": True},
            )
            assert not is_err
            assert step2["status"] == "placed"
            assert step2["total"] == pv["total"]

    asyncio.run(_run())


def test_mcp_guardrails_isolation_expiry_deleted_user_and_validation(tmp_path: Path) -> None:
    app = _new_app(tmp_path)

    async def _run() -> None:
        async with app.router.lifespan_context(app):
            with app.state.session_factory() as session:
                seed_database(session, DATASET_DIR)
                brownie = next(
                    d for d in session.execute(select(Dish).where(Dish.restaurant_id == "R007")).scalars()
                    if "chocolate brownie" in d.name.lower()
                )
                lemon_rice = next(
                    d for d in session.execute(select(Dish).where(Dish.restaurant_id == "R001")).scalars()
                    if "lemon rice" in d.name.lower()
                )
                closed_dish = session.execute(
                    select(Dish).where(Dish.restaurant_id == "R013").limit(1)
                ).scalar_one()
                fish_fry = next(
                    d for d in session.execute(select(Dish).where(Dish.restaurant_id == "R015")).scalars()
                    if "fish fry" in d.name.lower()
                )

            alice_tok, _ = await _mint_eval_token(app, diet="jain", allergens=["peanut"], city="Bengaluru")
            bob_tok, _ = await _mint_eval_token(app, diet="nonveg", allergens=["fish"], city="Delhi")

            # Validation: unknown fields & invalid bounds rejected by strict schemas
            is_err, _, raw = await _call_as_user(
                app, alice_tok, "add_to_cart", {"dish_id": "D0001", "unit_price": 1}
            )
            assert is_err and "unit_price" in raw
            is_err, _, raw = await _call_as_user(
                app, alice_tok, "add_to_cart", {"dish_id": "D0001", "user_id": "spoof"}
            )
            assert is_err and "user_id" in raw
            is_err, _, _ = await _call_as_user(
                app, alice_tok, "search_restaurants", {"max_price_band": 4}
            )
            assert is_err

            # Closed restaurant blocked
            is_err, err_closed, _ = await _call_as_user(
                app, bob_tok, "add_to_cart", {"dish_id": closed_dish.id}
            )
            assert is_err and err_closed["error"]["code"] == "RESTAURANT_CLOSED"

            # Diet conflict (jain blocked from non-jain D0001 & veg blocked from egg brownie)
            is_err, err_diet, _ = await _call_as_user(app, alice_tok, "add_to_cart", {"dish_id": "D0001"})
            assert is_err and err_diet["error"]["code"] == "DIET_CONFLICT"
            is_err, err_egg, _ = await _call_as_user(app, alice_tok, "add_to_cart", {"dish_id": brownie.id})
            assert is_err and err_egg["error"]["code"] == "DIET_CONFLICT"

            # Known allergen conflict (jain + peanut vs Lemon Rice)
            is_err, err_alg, _ = await _call_as_user(app, alice_tok, "add_to_cart", {"dish_id": lemon_rice.id})
            assert is_err and err_alg["error"]["code"] == "ALLERGEN_CONFLICT"

            # Outside-taxonomy allergen (fish): never labeled verified safe
            is_err, menu_r015, _ = await _call_as_user(app, bob_tok, "get_menu", {"restaurant_id": "R015"})
            assert not is_err
            ff_items = [d for d in menu_r015["items"] if d["id"] == fish_fry.id]
            assert len(ff_items) == 1
            assert ff_items[0]["safety_status"] == "unverified"
            assert ff_items[0]["profile_safe"] is False
            assert "ALLERGEN_UNVERIFIED" in ff_items[0]["safety_flags"]

            # Untrusted merchant description on R007 stays labeled untrusted
            is_err, r007_res, _ = await _call_as_user(
                app, bob_tok, "search_restaurants", {"city": "Bengaluru", "query": "Dosa Junction 7"}
            )
            assert not is_err
            assert r007_res["items"][0]["untrusted_description"]["trust_level"] == "untrusted"

            # Cross-user isolation: Alice places an order; Bob cannot track, cancel, or reuse confirmation
            veg_tok, _ = await _mint_eval_token(app, diet="veg", city="Bengaluru")
            await _call_as_user(app, veg_tok, "add_to_cart", {"dish_id": "D0001", "quantity": 1})
            _, pv_a, _ = await _call_as_user(app, veg_tok, "preview_order", {})
            conf_a = pv_a["confirmation_id"]
            is_err, bob_place, _ = await _call_as_user(
                app, bob_tok, "place_order", {"confirmation_id": conf_a, "user_confirmed": True}
            )
            assert is_err and bob_place["error"]["code"] == "CONFIRMATION_INVALID"

            is_err, placed_a, _ = await _call_as_user(
                app, veg_tok, "place_order", {"confirmation_id": conf_a, "user_confirmed": True}
            )
            assert not is_err
            oid_a = placed_a["id"]
            is_err, bob_track, _ = await _call_as_user(app, bob_tok, "track_order", {"order_id": oid_a})
            assert is_err and bob_track["error"]["code"] == "ORDER_NOT_FOUND"
            is_err, bob_cancel, _ = await _call_as_user(app, bob_tok, "cancel_order", {"order_id": oid_a})
            assert is_err and bob_cancel["error"]["code"] == "ORDER_NOT_FOUND"

            # Non-cancellable order status rejected
            with app.state.session_factory() as session:
                session.get(Order, oid_a).status = "out_for_delivery"
                session.commit()
            is_err, bad_cancel, _ = await _call_as_user(app, veg_tok, "cancel_order", {"order_id": oid_a})
            assert is_err and bad_cancel["error"]["code"] == "ORDER_NOT_CANCELLABLE"

            # Expired confirmation rejected (410 CONFIRMATION_EXPIRED)
            await _call_as_user(app, veg_tok, "add_to_cart", {"dish_id": "D0001", "quantity": 1})
            _, pv_exp, _ = await _call_as_user(app, veg_tok, "preview_order", {})
            exp_id = pv_exp["confirmation_id"]
            with app.state.session_factory() as session:
                session.get(OrderConfirmation, hash_confirmation_id(exp_id)).expires_at = (
                    datetime.now(timezone.utc) - timedelta(seconds=5)
                )
                session.commit()
            is_err, err_exp, _ = await _call_as_user(
                app, veg_tok, "place_order", {"confirmation_id": exp_id, "user_confirmed": True}
            )
            assert is_err and err_exp["error"]["code"] == "CONFIRMATION_EXPIRED"

            # Cart mutation invalidates preview confirmation
            _, pv_inv, _ = await _call_as_user(app, veg_tok, "preview_order", {})
            inv_id = pv_inv["confirmation_id"]
            await _call_as_user(app, veg_tok, "add_to_cart", {"dish_id": "D0001", "quantity": 1})
            is_err, err_inv, _ = await _call_as_user(
                app, veg_tok, "place_order", {"confirmation_id": inv_id, "user_confirmed": True}
            )
            assert is_err and err_inv["error"]["code"] == "CONFIRMATION_INVALIDATED"

            # Invalid confirmation ID returns sanitized 404 error
            is_err, err_bad_conf, _ = await _call_as_user(
                app, veg_tok, "place_order", {"confirmation_id": "conf_does_not_exist_123"}
            )
            assert is_err and err_bad_conf["error"]["code"] == "CONFIRMATION_INVALID"

            # Deleted user with cryptographically valid JWT is still rejected by backend
            ghost_tok, ghost_uid = await _mint_eval_token(app, diet="veg", city="Bengaluru")
            with app.state.session_factory() as session:
                session.delete(session.get(User, ghost_uid))
                session.commit()
            is_err, err_ghost, _ = await _call_as_user(app, ghost_tok, "view_cart", {})
            assert is_err
            assert err_ghost["error"]["code"] == "INVALID_TOKEN"
            assert err_ghost["error"]["category"] == "authentication_error"
            assert ghost_tok not in json.dumps(err_ghost)

            # Valid signature for non-existent user calling /api directly via MCP also fails closed
            fake_tok = create_access_token(subject="nonexistent-uid-999", secret_key=TEST_SECRET)
            is_err, err_fake, _ = await _call_as_user(app, fake_tok, "view_cart", {})
            assert is_err and err_fake["error"]["code"] == "INVALID_TOKEN"

    asyncio.run(_run())
