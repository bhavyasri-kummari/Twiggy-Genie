"""Pure foundation helpers: Haversine distance, tiered delivery fee, ETA, and open_hours."""

from __future__ import annotations

import math
from datetime import time
from decimal import ROUND_HALF_UP, Decimal

from backend.config import Settings

EARTH_RADIUS_KM = 6371.0


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Compute great-circle distance in kilometers between two lat/lng coordinates."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)

    a = math.sin(d_phi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return EARTH_RADIUS_KM * c


def calculate_delivery_fee(distance_km: float, settings: Settings) -> int:
    """Return distance-tiered delivery fee in INR."""
    for max_km, fee in settings.delivery_fee_tiers:
        if distance_km <= max_km:
            return fee
    return settings.delivery_fee_tiers[-1][1]


def calculate_tax(taxable_amount: int, tax_rate_percent: float) -> int:
    """Compute integer INR tax from a taxable amount and percentage rate.

    Rounding policy: ROUND_HALF_UP to the nearest whole rupee (e.g. 0.5 -> 1).
    Uses Decimal arithmetic to avoid binary floating-point rounding drift.
    """
    if taxable_amount < 0:
        raise ValueError(f"taxable_amount must be non-negative, got {taxable_amount!r}.")
    if not math.isfinite(tax_rate_percent) or tax_rate_percent < 0.0:
        raise ValueError(f"tax_rate_percent must be a finite non-negative number, got {tax_rate_percent!r}.")
    if taxable_amount == 0 or tax_rate_percent == 0.0:
        return 0
    raw_tax = (Decimal(taxable_amount) * Decimal(str(tax_rate_percent))) / Decimal("100")
    return int(raw_tax.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def calculate_order_totals(subtotal: int, delivery_fee: int, settings: Settings) -> tuple[int, int, int, int]:
    """Return (subtotal, delivery_fee, tax, total) in integer INR.

    Tax is applied to item subtotal only (excluding delivery_fee) using
    settings.tax_rate_percent (defaults to 0.0) and ROUND_HALF_UP rounding.
    """
    if subtotal < 0:
        raise ValueError(f"subtotal must be non-negative, got {subtotal!r}.")
    if delivery_fee < 0:
        raise ValueError(f"delivery_fee must be non-negative, got {delivery_fee!r}.")
    tax = calculate_tax(subtotal, settings.tax_rate_percent)
    total = subtotal + delivery_fee + tax
    return subtotal, delivery_fee, tax, total


def calculate_travel_minutes(distance_km: float, settings: Settings) -> int:
    """Estimate travel minutes from Haversine distance, speed, and traffic multiplier."""
    raw_minutes = (distance_km / settings.avg_delivery_speed_kmph) * 60.0 * settings.traffic_multiplier
    return max(settings.min_travel_minutes, round(raw_minutes))


def calculate_eta(
    prep_minutes: int,
    rest_lat: float,
    rest_lng: float,
    user_lat: float,
    user_lng: float,
    settings: Settings,
) -> tuple[int, int, int, float]:
    """Return (eta_minutes, prep_minutes, travel_minutes, distance_km)."""
    distance_km = haversine_km(rest_lat, rest_lng, user_lat, user_lng)
    travel_minutes = calculate_travel_minutes(distance_km, settings)
    return prep_minutes + travel_minutes, prep_minutes, travel_minutes, round(distance_km, 2)


def is_within_open_hours(open_hours: str, current_time: time) -> bool:
    """Check HH:MM-HH:MM window, supporting cross-midnight ranges such as 18:00-02:00."""
    start_str, sep, end_str = open_hours.strip().partition("-")
    if not sep:
        raise ValueError(f"Invalid open_hours format: {open_hours!r}")
    start_h, start_m = (int(x) for x in start_str.strip().split(":"))
    end_h, end_m = (int(x) for x in end_str.strip().split(":"))
    start_t = time(start_h, start_m)
    end_t = time(end_h, end_m)
    if start_t == end_t:
        return True
    if start_t < end_t:
        return start_t <= current_time < end_t
    # Cross-midnight window (e.g., 18:00-02:00)
    return current_time >= start_t or current_time < end_t


def is_restaurant_open(is_open_flag: bool, open_hours: str, current_time: time | None, settings: Settings) -> bool:
    """Treat is_open as authoritative by default; enforce open_hours when configured."""
    if not is_open_flag:
        return False
    if settings.enforce_open_hours and current_time is not None:
        return is_within_open_hours(open_hours, current_time)
    return True
