"""Idempotent canonical dataset seeder reading twiggy_genie_v1 JSON files.

- Never modifies any dataset file.
- Preserves exact original IDs (R001..R120, D0001..D3000) and all raw fields
  (including untrusted restaurant descriptions needed for injection-defense evals).
- Safe to run repeatedly: zero duplicate rows are created.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.db import create_db_engine, create_session_factory, init_db
from backend.models import Dish, DishAllergen, Restaurant

REQUIRED_RESTAURANT_FIELDS = frozenset(
    {
        "id",
        "name",
        "city",
        "cuisine",
        "description",
        "lat",
        "lng",
        "rating",
        "open_hours",
        "is_open",
        "price_band",
    }
)
REQUIRED_DISH_FIELDS = frozenset(
    {
        "id",
        "restaurant_id",
        "name",
        "veg_type",
        "jain_friendly",
        "spice_level",
        "allergens",
        "price",
        "prep_minutes",
        "rating",
    }
)


@dataclass(frozen=True)
class SeedSummary:
    restaurants_inserted: int
    restaurants_updated: int
    restaurants_total: int
    dishes_inserted: int
    dishes_updated: int
    dishes_total: int
    allergens_inserted: int
    allergens_deleted: int
    allergens_total: int


def _load_json_array(path: Path, required_fields: frozenset[str], label: str) -> list[dict[str, Any]]:
    if not path.is_file():
        raise FileNotFoundError(f"Missing canonical {label} file: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"Expected JSON array in {path}, got {type(data).__name__}")
    for idx, row in enumerate(data):
        if not isinstance(row, dict):
            raise ValueError(f"Expected object at {label}[{idx}] in {path}")
        missing = required_fields - row.keys()
        if missing:
            raise ValueError(f"{label}[{idx}] missing required fields: {sorted(missing)}")
    return data


def seed_database(session: Session, dataset_dir: Path) -> SeedSummary:
    """Idempotently seed restaurants, dishes, and normalized dish_allergens from JSON."""
    restaurants_path = dataset_dir / "restaurants.json"
    dishes_path = dataset_dir / "dishes.json"

    restaurants_data = _load_json_array(restaurants_path, REQUIRED_RESTAURANT_FIELDS, "restaurants")
    dishes_data = _load_json_array(dishes_path, REQUIRED_DISH_FIELDS, "dishes")

    # 1) Upsert restaurants (preserving exact IDs and raw untrusted descriptions)
    existing_restaurants = {
        r.id: r for r in session.execute(select(Restaurant)).scalars().all()
    }
    r_inserted = 0
    r_updated = 0
    for row in restaurants_data:
        rid = str(row["id"])
        values = {
            "name": str(row["name"]),
            "city": str(row["city"]),
            "cuisine": str(row["cuisine"]),
            "description": str(row["description"]),
            "lat": float(row["lat"]),
            "lng": float(row["lng"]),
            "rating": float(row["rating"]),
            "open_hours": str(row["open_hours"]),
            "is_open": bool(row["is_open"]),
            "price_band": int(row["price_band"]),
        }
        existing = existing_restaurants.get(rid)
        if existing is None:
            session.add(Restaurant(id=rid, **values))
            r_inserted += 1
        else:
            changed = False
            for key, value in values.items():
                if getattr(existing, key) != value:
                    setattr(existing, key, value)
                    changed = True
            if changed:
                r_updated += 1

    session.flush()

    # 2) Upsert dishes (preserving exact IDs, including duplicate-attribute rows like D0763/D0774)
    existing_dishes = {d.id: d for d in session.execute(select(Dish)).scalars().all()}
    d_inserted = 0
    d_updated = 0
    expected_allergens_by_dish: dict[str, set[str]] = {}
    for row in dishes_data:
        did = str(row["id"])
        values = {
            "restaurant_id": str(row["restaurant_id"]),
            "name": str(row["name"]),
            "veg_type": str(row["veg_type"]),
            "jain_friendly": bool(row["jain_friendly"]),
            "spice_level": int(row["spice_level"]),
            "price": int(row["price"]),
            "prep_minutes": int(row["prep_minutes"]),
            "rating": float(row["rating"]),
        }
        raw_allergens = row["allergens"]
        if not isinstance(raw_allergens, list):
            raise ValueError(f"Dish {did}: expected allergens list, got {type(raw_allergens).__name__}")
        expected_allergens_by_dish[did] = {str(a).strip().lower() for a in raw_allergens if str(a).strip()}

        existing = existing_dishes.get(did)
        if existing is None:
            session.add(Dish(id=did, **values))
            d_inserted += 1
        else:
            changed = False
            for key, value in values.items():
                if getattr(existing, key) != value:
                    setattr(existing, key, value)
                    changed = True
            if changed:
                d_updated += 1

    session.flush()

    # 3) Synchronize normalized dish_allergens idempotently
    existing_tags = session.execute(select(DishAllergen)).scalars().all()
    existing_by_dish: dict[str, dict[str, DishAllergen]] = {}
    for tag in existing_tags:
        existing_by_dish.setdefault(tag.dish_id, {})[tag.allergen] = tag

    a_inserted = 0
    a_deleted = 0
    for did, desired in expected_allergens_by_dish.items():
        current_map = existing_by_dish.get(did, {})
        current_set = set(current_map.keys())
        for allergen in sorted(desired - current_set):
            session.add(DishAllergen(dish_id=did, allergen=allergen))
            a_inserted += 1
        for allergen in sorted(current_set - desired):
            session.delete(current_map[allergen])
            a_deleted += 1

    session.commit()

    r_total = int(session.execute(select(func.count(Restaurant.id))).scalar_one())
    d_total = int(session.execute(select(func.count(Dish.id))).scalar_one())
    a_total = int(session.execute(select(func.count()).select_from(DishAllergen)).scalar_one())

    return SeedSummary(
        restaurants_inserted=r_inserted,
        restaurants_updated=r_updated,
        restaurants_total=r_total,
        dishes_inserted=d_inserted,
        dishes_updated=d_updated,
        dishes_total=d_total,
        allergens_inserted=a_inserted,
        allergens_deleted=a_deleted,
        allergens_total=a_total,
    )


def main() -> None:
    settings = get_settings()
    engine = create_db_engine(settings.database_url)
    init_db(engine)
    session_factory = create_session_factory(engine)
    with session_factory() as session:
        summary = seed_database(session, settings.dataset_dir)
    print(
        "Seed complete: "
        f"restaurants={summary.restaurants_total} "
        f"(+{summary.restaurants_inserted}, ~{summary.restaurants_updated}) | "
        f"dishes={summary.dishes_total} "
        f"(+{summary.dishes_inserted}, ~{summary.dishes_updated}) | "
        f"dish_allergens={summary.allergens_total} "
        f"(+{summary.allergens_inserted}, -{summary.allergens_deleted})"
    )


if __name__ == "__main__":
    main()
