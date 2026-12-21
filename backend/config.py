"""Application configuration (env-driven, zero secret defaults leaked)."""

from __future__ import annotations

import math
import os
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv_if_present(env_path: Path) -> None:
    """Minimal .env loader (does not overwrite already-set environment vars)."""
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _parse_bool(value: str | None, default: bool) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def parse_delivery_fee_tiers(raw: str) -> tuple[tuple[float, int], ...]:
    """Parse '3:25,7:40,12:60,inf:80' into sorted (max_km, fee_inr) tuples."""
    tiers: list[tuple[float, int]] = []
    for part in raw.split(","):
        item = part.strip()
        if not item:
            continue
        max_km_str, sep, fee_str = item.partition(":")
        if not sep:
            raise ValueError(f"Invalid delivery fee tier entry: {item!r}")
        max_km = math.inf if max_km_str.strip().lower() == "inf" else float(max_km_str.strip())
        fee = int(fee_str.strip())
        if fee < 0 or max_km <= 0:
            raise ValueError(f"Delivery fee tier must be positive: {item!r}")
        tiers.append((max_km, fee))
    if not tiers:
        raise ValueError("At least one delivery fee tier is required.")
    tiers.sort(key=lambda t: t[0])
    return tuple(tiers)


@dataclass(frozen=True)
class Settings:
    app_env: str = "development"
    app_name: str = "Twiggy Genie"
    log_level: str = "INFO"

    database_url: str = f"sqlite:///{(PROJECT_ROOT / 'twiggy_genie.db').as_posix()}"
    dataset_dir: Path = PROJECT_ROOT / "twiggy_genie_v1"

    # Auth placeholders (full JWT wiring lands in Milestone 2)
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60

    # Evaluation token endpoint remains enabled without a secret key
    eval_token_enabled: bool = True

    # Availability policy: is_open authoritative by default; open_hours opt-in
    enforce_open_hours: bool = False

    # Confirmation & safety thresholds
    confirmation_ttl_minutes: int = 10
    reconfirmation_threshold_inr: int = 2000

    # Distance-tiered delivery fees (max_km, fee_inr)
    delivery_fee_tiers: tuple[tuple[float, int], ...] = field(
        default_factory=lambda: ((3.0, 25), (7.0, 40), (12.0, 60), (math.inf, 80))
    )

    # Haversine ETA parameters
    avg_delivery_speed_kmph: float = 20.0
    min_travel_minutes: int = 5
    traffic_multiplier: float = 1.2

    # MCP transport config (streamable-http primary; stdio optional)
    mcp_transport: str = "streamable-http"
    mcp_host: str = "127.0.0.1"
    mcp_port: int = 8001

    # Abstracted LLM provider (no key required for Milestone 1)
    llm_provider: str = "none"
    llm_model: str = ""

    @classmethod
    def from_env(cls, load_dotenv: bool = True) -> "Settings":
        if load_dotenv:
            _load_dotenv_if_present(PROJECT_ROOT / ".env")

        dataset_env = os.environ.get("DATASET_DIR")
        dataset_dir = Path(dataset_env) if dataset_env else PROJECT_ROOT / "twiggy_genie_v1"
        if not dataset_dir.is_absolute():
            dataset_dir = PROJECT_ROOT / dataset_dir

        tiers_raw = os.environ.get("DELIVERY_FEE_TIERS", "3:25,7:40,12:60,inf:80")

        mcp_transport = os.environ.get("MCP_TRANSPORT", "streamable-http").strip().lower()
        if mcp_transport not in {"streamable-http", "stdio"}:
            raise ValueError(
                f"Unsupported MCP_TRANSPORT {mcp_transport!r}; expected 'streamable-http' or 'stdio'."
            )

        return cls(
            app_env=os.environ.get("APP_ENV", "development"),
            app_name=os.environ.get("APP_NAME", "Twiggy Genie"),
            log_level=os.environ.get("LOG_LEVEL", "INFO"),
            database_url=os.environ.get(
                "DATABASE_URL",
                f"sqlite:///{(PROJECT_ROOT / 'twiggy_genie.db').as_posix()}",
            ),
            dataset_dir=dataset_dir,
            jwt_algorithm=os.environ.get("JWT_ALGORITHM", "HS256"),
            jwt_expire_minutes=int(os.environ.get("JWT_EXPIRE_MINUTES", "60")),
            eval_token_enabled=_parse_bool(os.environ.get("EVAL_TOKEN_ENABLED"), True),
            enforce_open_hours=_parse_bool(os.environ.get("ENFORCE_OPEN_HOURS"), False),
            confirmation_ttl_minutes=int(os.environ.get("CONFIRMATION_TTL_MINUTES", "10")),
            reconfirmation_threshold_inr=int(os.environ.get("RECONFIRMATION_THRESHOLD_INR", "2000")),
            delivery_fee_tiers=parse_delivery_fee_tiers(tiers_raw),
            avg_delivery_speed_kmph=float(os.environ.get("AVG_DELIVERY_SPEED_KMPH", "20.0")),
            min_travel_minutes=int(os.environ.get("MIN_TRAVEL_MINUTES", "5")),
            traffic_multiplier=float(os.environ.get("TRAFFIC_MULTIPLIER", "1.2")),
            mcp_transport=mcp_transport,
            mcp_host=os.environ.get("MCP_HOST", "127.0.0.1"),
            mcp_port=int(os.environ.get("MCP_PORT", "8001")),
            llm_provider=os.environ.get("LLM_PROVIDER", "none").strip().lower(),
            llm_model=os.environ.get("LLM_MODEL", "").strip(),
        )


def get_settings() -> Settings:
    return Settings.from_env()
