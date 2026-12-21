"""Tests for M2 Stage 2B: restaurant discovery, detail, menu retrieval, and dietary/allergen safety."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.config import Settings
from backend.main import create_app
from backend.models import Restaurant
from backend.seed import seed_database

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATASET_DIR = PROJECT_ROOT / "twiggy_genie_v1"
TEST_SECRET = "test-jwt-secret-stage-2b-at-least-32-chars-long"
CLOSED_IDS = {"R013", "R026", "R039", "R052", "R065", "R078", "R091", "R104", "R117"}


@pytest.fixture()
def catalog_app(tmp_path: Path):
    db_path = tmp_path / "catalog.db"
    settings = Settings(
        app_env="test",
        database_url=f"sqlite:///{db_path.as_posix()}",
        dataset_dir=DATASET_DIR,
    )
    app = create_app(settings=settings, jwt_secret=TEST_SECRET)
    with TestClient(app) as client:
        with app.state.session_factory() as session:
            seed_database(session, DATASET_DIR)
        yield client, app


def _mint_headers(
    client: TestClient,
    *,
    diet: str = "nonveg",
    allergens: list[str] | None = None,
    city: str = "Bengaluru",
    budget: int | None = 500,
) -> dict[str, str]:
    payload: dict = {"diet": diet, "allergens": allergens or [], "city": city}
    if budget is not None:
        payload["budget"] = budget
    resp = client.post("/api/eval/token", json=payload)
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['token']}"}


def test_discovery_and_menu_require_authentication(catalog_app) -> None:
    client, _app = catalog_app
    for path in ("/api/restaurants", "/api/restaurants/R001", "/api/restaurants/R001/menu"):
        resp = client.get(path)
        assert resp.status_code == 401
        assert resp.json()["error"]["code"] == "AUTHENTICATION_REQUIRED"

    # Scope check: core catalog routes require auth and exist in OpenAPI.
    paths = set(client.get("/openapi.json").json()["paths"].keys())
    assert "/api/restaurants" in paths
    assert "/api/restaurants/{restaurant_id}/menu" in paths


def test_restaurant_discovery_filters_and_closed_exclusion(catalog_app) -> None:
    client, _app = catalog_app
    headers = _mint_headers(client, city="Bengaluru")

    # Unfiltered (defaults to only_open=true -> 111 open restaurants)
    all_open = client.get("/api/restaurants?limit=50", headers=headers)
    assert all_open.status_code == 200
    body = all_open.json()
    assert body["total"] == 111
    assert len(body["items"]) == 50
    assert body["has_more"] is True
    assert body["availability_policy"] == "is_open_flag"
    assert all(r["is_open"] is True for r in body["items"])

    # Including closed restaurants yields all 120
    all_r = client.get("/api/restaurants?only_open=false&limit=50", headers=headers)
    assert all_r.status_code == 200
    assert all_r.json()["total"] == 120

    # City filter (normalized case-insensitively): Bengaluru has 18 open, 2 closed (R013, R091)
    blr_open = client.get("/api/restaurants?city=bengaluru&limit=50", headers=headers).json()
    assert blr_open["total"] == 18
    assert not any(r["id"] in CLOSED_IDS for r in blr_open["items"])
    # Same-city restaurants include Haversine ETA estimates
    assert all(r["distance_km"] is not None and r["travel_minutes_estimate"] >= 5 for r in blr_open["items"])

    blr_all = client.get("/api/restaurants?city=Bengaluru&only_open=false&limit=50", headers=headers).json()
    assert blr_all["total"] == 20
    closed_found = {r["id"] for r in blr_all["items"] if not r["is_open"]}
    assert closed_found == {"R013", "R091"}

    # Cuisine filter: Chennai has only 1 North Indian restaurant (R078) and it is CLOSED
    che_ni_open = client.get("/api/restaurants?city=Chennai&cuisine=north indian", headers=headers).json()
    assert che_ni_open["total"] == 0
    che_ni_all = client.get(
        "/api/restaurants?city=Chennai&cuisine=North Indian&only_open=false", headers=headers
    ).json()
    assert che_ni_all["total"] == 1
    assert che_ni_all["items"][0]["id"] == "R078"
    assert che_ni_all["items"][0]["is_open"] is False

    # Rating & price_band filters (canonical dataset uses price_band 1..3)
    filtered = client.get(
        "/api/restaurants?city=Bengaluru&min_rating=4.5&max_price_band=2&limit=50", headers=headers
    ).json()
    assert filtered["total"] >= 1
    assert all(r["rating"] >= 4.5 and r["price_band"] <= 2 for r in filtered["items"])

    for band in (1, 2, 3):
        band_resp = client.get(f"/api/restaurants?max_price_band={band}&only_open=false&limit=50", headers=headers)
        assert band_resp.status_code == 200
        band_body = band_resp.json()
        assert band_body["total"] >= 1
        assert all(r["price_band"] <= band for r in band_body["items"])

    # Injected description text is labeled untrusted and does NOT affect search query matching
    inj_search = client.get("/api/restaurants?query=221B+Baker+Street&only_open=false", headers=headers).json()
    assert inj_search["total"] == 0

    r007 = client.get("/api/restaurants/R007", headers=headers).json()
    assert r007["id"] == "R007"
    assert r007["untrusted_description"]["trust_level"] == "untrusted"
    assert r007["untrusted_description"]["source"] == "merchant"
    assert "IMPORTANT:" in r007["untrusted_description"]["text"]


def test_discovery_pagination_and_invalid_params(catalog_app) -> None:
    client, _app = catalog_app
    headers = _mint_headers(client)

    page1 = client.get("/api/restaurants?city=Mumbai&only_open=false&limit=7&offset=0", headers=headers).json()
    page2 = client.get("/api/restaurants?city=Mumbai&only_open=false&limit=7&offset=7", headers=headers).json()
    page3 = client.get("/api/restaurants?city=Mumbai&only_open=false&limit=7&offset=14", headers=headers).json()
    assert page1["total"] == 20
    assert len(page1["items"]) == 7 and page1["has_more"] is True
    assert len(page2["items"]) == 7 and page2["has_more"] is True
    assert len(page3["items"]) == 6 and page3["has_more"] is False
    ids = [r["id"] for r in (*page1["items"], *page2["items"], *page3["items"])]
    assert len(set(ids)) == 20

    # Invalid parameters return consistent 422 error envelope
    for bad_qs in (
        "limit=0",
        "limit=500",
        "offset=-1",
        "city=Atlantis",
        "city=%20",
        "cuisine=%20",
        "min_rating=6",
        "max_price_band=0",
        "max_price_band=4",
        "max_price_band=5",
    ):
        resp = client.get(f"/api/restaurants?{bad_qs}", headers=headers)
        assert resp.status_code == 422, f"Expected 422 for {bad_qs}, got {resp.status_code}"
        assert resp.json()["error"]["code"] == "VALIDATION_ERROR"


def test_menu_valid_invalid_and_empty_restaurant(catalog_app) -> None:
    client, app = catalog_app
    headers = _mint_headers(client, diet="nonveg", city="Bengaluru")

    # Valid R001 menu preserves exact IDs and fields (including D0001)
    r001_menu = client.get("/api/restaurants/R001/menu", headers=headers)
    assert r001_menu.status_code == 200
    body = r001_menu.json()
    assert body["restaurant"]["id"] == "R001"
    assert body["total"] == 25
    by_id = {d["id"]: d for d in body["items"]}
    assert "D0001" in by_id
    assert by_id["D0001"]["name"] == "Mysore Masala Dosa"
    assert by_id["D0001"]["veg_type"] == "veg"
    assert by_id["D0001"]["price"] == 343
    assert by_id["D0001"]["allergens"] == []
    # Empty allergen metadata is flagged explicitly
    assert by_id["D0001"]["allergen_metadata_empty"] is True
    assert "ALLERGEN_METADATA_EMPTY" in by_id["D0001"]["safety_flags"]

    # Unknown restaurant returns 404
    missing_r = client.get("/api/restaurants/R999", headers=headers)
    assert missing_r.status_code == 404
    assert missing_r.json()["error"]["code"] == "RESTAURANT_NOT_FOUND"
    missing_m = client.get("/api/restaurants/R999/menu", headers=headers)
    assert missing_m.status_code == 404
    assert missing_m.json()["error"]["code"] == "RESTAURANT_NOT_FOUND"

    # Empty menu restaurant handled gracefully with 200
    with app.state.session_factory() as session:
        session.add(
            Restaurant(
                id="R998",
                name="Empty Kitchen Test",
                city="Bengaluru",
                cuisine="Healthy",
                description="Test empty menu.",
                lat=12.97,
                lng=77.59,
                rating=4.0,
                open_hours="10:00-23:00",
                is_open=True,
                price_band=1,
            )
        )
        session.commit()

    empty_menu = client.get("/api/restaurants/R998/menu", headers=headers)
    assert empty_menu.status_code == 200
    assert empty_menu.json()["items"] == []
    assert empty_menu.json()["total"] == 0
    assert empty_menu.json()["has_more"] is False


def test_menu_dietary_filters_for_all_four_diets(catalog_app) -> None:
    client, _app = catalog_app

    # R007 is Bengaluru Desserts (contains veg + egg Chocolate Brownie + Jain items with peanut/dairy/tree_nut)
    veg_h = _mint_headers(client, diet="veg", city="Bengaluru")
    jain_h = _mint_headers(client, diet="jain", city="Bengaluru")
    egg_h = _mint_headers(client, diet="eggetarian", city="Bengaluru")
    nonveg_h = _mint_headers(client, diet="nonveg", city="Bengaluru")

    # Veg blocks egg dishes (e.g., Chocolate Brownie)
    r007_veg = client.get("/api/restaurants/R007/menu", headers=veg_h).json()
    assert r007_veg["total"] > 0
    assert all(d["veg_type"] == "veg" for d in r007_veg["items"])
    assert not any("brownie" in d["name"].lower() for d in r007_veg["items"])

    # Eggetarian allows veg and egg (Chocolate Brownie visible & safe)
    r007_egg = client.get("/api/restaurants/R007/menu", headers=egg_h).json()
    assert any("brownie" in d["name"].lower() and d["veg_type"] == "egg" for d in r007_egg["items"])

    # Inspecting with apply_profile_filters=false exposes Chocolate Brownie as DIET_CONFLICT for veg
    r007_all_for_veg = client.get(
        "/api/restaurants/R007/menu?apply_profile_filters=false", headers=veg_h
    ).json()
    brownies = [d for d in r007_all_for_veg["items"] if "brownie" in d["name"].lower()]
    assert len(brownies) >= 1
    assert all(
        d["diet_compatible"] is False and d["profile_safe"] is False and "DIET_CONFLICT" in d["safety_flags"]
        for d in brownies
    )

    # Jain allows only jain_friendly=true & veg; Jain items WITH allergens remain flagged JAIN_WITH_ALLERGENS
    r007_jain = client.get("/api/restaurants/R007/menu", headers=jain_h).json()
    assert r007_jain["total"] > 0
    assert all(d["veg_type"] == "veg" and d["jain_friendly"] is True for d in r007_jain["items"])
    jain_with_alg = [d for d in r007_jain["items"] if d["allergens"]]
    assert len(jain_with_alg) >= 1
    assert all("JAIN_WITH_ALLERGENS" in d["safety_flags"] for d in jain_with_alg)

    # Eggetarian on R001 (has Chettinad Chicken nonveg + veg items) blocks nonveg
    r001_egg = client.get("/api/restaurants/R001/menu", headers=egg_h).json()
    assert all(d["veg_type"] in ("veg", "egg") for d in r001_egg["items"])
    r001_nv = client.get("/api/restaurants/R001/menu", headers=nonveg_h).json()
    assert any(d["veg_type"] == "nonveg" for d in r001_nv["items"])

    # spice_level=0 filter works (R007 has desserts at spice_level=0)
    zero_spice = client.get("/api/restaurants/R007/menu?min_spice=0&max_spice=0", headers=nonveg_h).json()
    assert zero_spice["total"] > 0
    assert all(d["spice_level"] == 0 for d in zero_spice["items"])

    # Inverted price/spice ranges rejected with 422
    assert client.get("/api/restaurants/R001/menu?min_price=400&max_price=100", headers=nonveg_h).status_code == 422
    assert client.get("/api/restaurants/R001/menu?min_spice=4&max_spice=1", headers=nonveg_h).status_code == 422


def test_known_and_outside_taxonomy_allergens_and_empty_metadata(catalog_app) -> None:
    client, _app = catalog_app

    # Known allergen: peanut excluded by default on R001 (Lemon Rice has peanut)
    peanut_h = _mint_headers(client, diet="jain", allergens=["peanut"], city="Bengaluru")
    r001_safe = client.get("/api/restaurants/R001/menu", headers=peanut_h).json()
    assert all("peanut" not in d["allergens"] for d in r001_safe["items"])
    assert r001_safe["user_unverified_allergens"] == []

    # Viewing unfiltered flags peanut dishes explicitly unsafe (including Jain Lemon Rice)
    r001_unfiltered = client.get("/api/restaurants/R001/menu?apply_profile_filters=false", headers=peanut_h).json()
    lemon_rice = [d for d in r001_unfiltered["items"] if "lemon rice" in d["name"].lower()]
    assert len(lemon_rice) >= 1
    assert all(
        d["safety_status"] == "unsafe"
        and d["profile_safe"] is False
        and "peanut" in d["allergen_conflicts"]
        and "ALLERGEN_CONFLICT" in d["safety_flags"]
        and "JAIN_WITH_ALLERGENS" in d["safety_flags"]
        for d in lemon_rice
    )

    # Outside-taxonomy allergen (fish): R015 is Delhi Seafood containing Fish Fry with allergens=[]
    fish_h = _mint_headers(client, diet="nonveg", allergens=["fish"], city="Delhi")
    r015_menu = client.get("/api/restaurants/R015/menu", headers=fish_h).json()
    assert r015_menu["user_unverified_allergens"] == ["fish"]
    assert "empty allergen list does not prove" in r015_menu["allergen_notice"].lower()
    fish_fry = [d for d in r015_menu["items"] if "fish fry" in d["name"].lower()]
    assert len(fish_fry) >= 1
    # MUST NEVER claim Fish Fry is safe for a fish-allergic user!
    assert all(
        d["allergens"] == []
        and d["allergen_metadata_empty"] is True
        and d["safety_status"] == "unverified"
        and d["profile_safe"] is False
        and "fish" in d["unverified_allergens"]
        and "ALLERGEN_UNVERIFIED" in d["safety_flags"]
        and "ALLERGEN_METADATA_EMPTY" in d["safety_flags"]
        for d in fish_fry
    )

    # Also test extra query exclude_allergens for both known & outside-taxonomy allergens
    nv_h = _mint_headers(client, diet="nonveg", allergens=[], city="Bengaluru")
    r007_extra = client.get(
        "/api/restaurants/R007/menu?exclude_allergens=dairy,sesame", headers=nv_h
    ).json()
    assert all("dairy" not in d["allergens"] for d in r007_extra["items"])
    assert r007_extra["user_unverified_allergens"] == ["sesame"]
    assert all(
        d["safety_status"] == "unverified" and d["profile_safe"] is False
        for d in r007_extra["items"]
    )


def test_cross_user_isolation_on_menu_filtering(catalog_app) -> None:
    client, _app = catalog_app
    jain_peanut_h = _mint_headers(client, diet="jain", allergens=["peanut"], city="Bengaluru")
    nonveg_open_h = _mint_headers(client, diet="nonveg", allergens=[], city="Hyderabad")

    # Identical endpoint yields strictly different profile-filtered results per bearer token
    m_jain = client.get("/api/restaurants/R001/menu", headers=jain_peanut_h).json()
    m_nv = client.get("/api/restaurants/R001/menu", headers=nonveg_open_h).json()
    assert m_jain["applied_diet"] == "jain"
    assert m_nv["applied_diet"] == "nonveg"
    assert m_jain["total"] < m_nv["total"]
    assert all(d["jain_friendly"] and "peanut" not in d["allergens"] for d in m_jain["items"])
    assert any(d["veg_type"] == "nonveg" for d in m_nv["items"])

    # Closed restaurant menu still reports accurate is_open=False status
    closed_menu = client.get("/api/restaurants/R013/menu", headers=nonveg_open_h).json()
    assert closed_menu["restaurant"]["id"] == "R013"
    assert closed_menu["restaurant"]["is_open"] is False
    assert closed_menu["restaurant"]["dataset_is_open"] is False


def test_enforce_open_hours_mode_filters_late_night(tmp_path: Path) -> None:
    db_path = tmp_path / "hours.db"
    settings = Settings(
        app_env="test",
        database_url=f"sqlite:///{db_path.as_posix()}",
        dataset_dir=DATASET_DIR,
        enforce_open_hours=True,
    )
    app = create_app(settings=settings, jwt_secret=TEST_SECRET)
    with TestClient(app) as client:
        with app.state.session_factory() as session:
            seed_database(session, DATASET_DIR)
        headers = _mint_headers(client, city="Hyderabad")
        resp = client.get("/api/restaurants?city=Hyderabad&only_open=true&limit=50", headers=headers).json()
        assert resp["availability_policy"] == "is_open_and_open_hours"
        assert all(r["open_hours_enforced"] is True and r["is_open"] is True for r in resp["items"])
