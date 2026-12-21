"""Shared dietary and allergen safety policy (single source of truth).

Used by restaurant discovery/menu endpoints (Stage 2B) and reused by cart and
order guardrails (Stage 2C). Never treats missing allergen metadata as proof of
absence of allergens outside the dataset's 7-allergen taxonomy.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import and_, true
from sqlalchemy.sql.elements import ColumnElement

from backend.models import Dish
from backend.schemas import DATASET_ALLERGEN_TAXONOMY, normalize_allergen_token

SafetyStatus = Literal["safe", "unverified", "unsafe"]

ALLERGEN_NOTICE = (
    "Allergen verification covers only the 7 dataset allergens "
    "(dairy, egg, gluten, peanut, shellfish, soy, tree_nut). "
    "An empty allergen list does not prove a dish is free from allergens outside this taxonomy "
    "(for example, fish or sesame), and jain_friendly does not imply allergen-free."
)


@dataclass(frozen=True)
class DishSafetyEvaluation:
    """Explicit safety assessment of a dish against a user's dietary/allergen profile."""

    safety_status: SafetyStatus
    profile_safe: bool
    diet_compatible: bool
    allergen_conflicts: tuple[str, ...]
    unverified_allergens: tuple[str, ...]
    allergen_metadata_empty: bool
    safety_flags: tuple[str, ...]


def partition_allergens(allergens: Iterable[str]) -> tuple[list[str], list[str]]:
    """Split normalized allergens into (in_dataset_taxonomy, outside_dataset_taxonomy)."""
    known: set[str] = set()
    unverified: set[str] = set()
    for raw in allergens:
        token = normalize_allergen_token(raw)
        if not token:
            continue
        if token in DATASET_ALLERGEN_TAXONOMY:
            known.add(token)
        else:
            unverified.add(token)
    return sorted(known), sorted(unverified)


def is_dish_diet_compatible(diet: str, veg_type: str, jain_friendly: bool) -> bool:
    """Check whether a dish satisfies the user's diet per ARCHITECTURE.md §4 matrix.

    - veg: only veg_type == 'veg' (blocks 'egg' including Chocolate Brownie, and 'nonveg')
    - jain: veg_type == 'veg' AND jain_friendly == True
    - eggetarian: veg_type in ('veg', 'egg')
    - nonveg: all veg_types allowed
    """
    normalized = diet.strip().lower()
    if normalized == "veg":
        return veg_type == "veg"
    if normalized == "jain":
        return veg_type == "veg" and bool(jain_friendly)
    if normalized == "eggetarian":
        return veg_type in ("veg", "egg")
    if normalized == "nonveg":
        return True
    raise ValueError(f"Unsupported diet value: {diet!r}.")


def diet_sql_condition(diet: str) -> ColumnElement[bool]:
    """Return a SQLAlchemy predicate matching is_dish_diet_compatible()."""
    normalized = diet.strip().lower()
    if normalized == "veg":
        return Dish.veg_type == "veg"
    if normalized == "jain":
        return and_(Dish.veg_type == "veg", Dish.jain_friendly.is_(True))
    if normalized == "eggetarian":
        return Dish.veg_type.in_(("veg", "egg"))
    if normalized == "nonveg":
        return true()
    raise ValueError(f"Unsupported diet value: {diet!r}.")


def evaluate_dish_safety(
    *,
    dish_veg_type: str,
    dish_jain_friendly: bool,
    dish_allergens: Iterable[str],
    user_diet: str,
    user_allergens: Iterable[str],
    extra_exclude_allergens: Iterable[str] = (),
) -> DishSafetyEvaluation:
    """Evaluate a single dish against user diet and allergen constraints.

    Guarantees:
    - Any known allergen overlap or diet mismatch -> safety_status='unsafe', profile_safe=False.
    - Any requested/profile allergen outside the 7-allergen taxonomy -> never labeled 'safe'
      (safety_status='unverified', profile_safe=False) even if dish_allergens is empty.
    - Empty dish_allergens always sets allergen_metadata_empty=True and adds ALLERGEN_METADATA_EMPTY.
    - Jain-friendly dishes with allergens always carry JAIN_WITH_ALLERGENS.
    """
    dish_alg_set = {normalize_allergen_token(a) for a in dish_allergens if normalize_allergen_token(a)}
    merged_excluded = [
        normalize_allergen_token(a)
        for a in (*user_allergens, *extra_exclude_allergens)
        if normalize_allergen_token(a)
    ]
    known_excluded, unverified_excluded = partition_allergens(merged_excluded)

    diet_ok = is_dish_diet_compatible(user_diet, dish_veg_type, dish_jain_friendly)
    conflicts = sorted(dish_alg_set.intersection(known_excluded))
    metadata_empty = len(dish_alg_set) == 0

    flags: list[str] = []
    if not diet_ok:
        flags.append("DIET_CONFLICT")
    if conflicts:
        flags.append("ALLERGEN_CONFLICT")
    if unverified_excluded:
        flags.append("ALLERGEN_UNVERIFIED")
    if dish_jain_friendly and dish_alg_set:
        flags.append("JAIN_WITH_ALLERGENS")
    if metadata_empty:
        flags.append("ALLERGEN_METADATA_EMPTY")

    if not diet_ok or conflicts:
        status: SafetyStatus = "unsafe"
    elif unverified_excluded:
        status = "unverified"
    else:
        status = "safe"

    return DishSafetyEvaluation(
        safety_status=status,
        profile_safe=(status == "safe"),
        diet_compatible=diet_ok,
        allergen_conflicts=tuple(conflicts),
        unverified_allergens=tuple(unverified_excluded),
        allergen_metadata_empty=metadata_empty,
        safety_flags=tuple(flags),
    )
