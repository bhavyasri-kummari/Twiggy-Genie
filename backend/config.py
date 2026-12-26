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


SUPPORTED_LLM_PROVIDERS: tuple[str, ...] = ("none", "mock", "gemini", "openai")


def _parse_bool(value: str | None, default: bool) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


DEFAULT_MCP_ALLOWED_HOSTS: tuple[str, ...] = ("127.0.0.1:*", "localhost:*", "[::1]:*")
DEFAULT_MCP_ALLOWED_ORIGINS: tuple[str, ...] = (
    "http://127.0.0.1:*",
    "http://localhost:*",
    "http://[::1]:*",
)


def _parse_csv_tuple(raw: str | None, default: tuple[str, ...]) -> tuple[str, ...]:
    """Parse a comma-separated env var into a deduplicated tuple, or return default if empty."""
    if not raw or not raw.strip():
        return default
    items: list[str] = []
    seen: set[str] = set()
    for part in raw.split(","):
        value = part.strip()
        if value and value not in seen:
            seen.add(value)
            items.append(value)
    return tuple(items) if items else default


def parse_cors_origins(raw: str | None) -> tuple[str, ...]:
    """Parse comma-separated CORS origins; empty string yields empty tuple (deny-by-default)."""
    if not raw:
        return ()
    origins: list[str] = []
    seen: set[str] = set()
    for part in raw.split(","):
        origin = part.strip().rstrip("/")
        if origin and origin not in seen:
            seen.add(origin)
            origins.append(origin)
    return tuple(origins)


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

    # Explicit CORS allowlist (empty = deny cross-origin by default)
    cors_allow_origins: tuple[str, ...] = ()

    # Availability policy: is_open authoritative by default; open_hours opt-in
    enforce_open_hours: bool = False

    # Confirmation & safety thresholds
    confirmation_ttl_minutes: int = 10
    reconfirmation_threshold_inr: int = 2000

    # Distance-tiered delivery fees (max_km, fee_inr)
    delivery_fee_tiers: tuple[tuple[float, int], ...] = field(
        default_factory=lambda: ((3.0, 25), (7.0, 40), (12.0, 60), (math.inf, 80))
    )

    # Tax policy: configurable percentage applied to item subtotal (default 0.0, integer INR)
    tax_rate_percent: float = 0.0

    # Haversine ETA parameters
    avg_delivery_speed_kmph: float = 20.0
    min_travel_minutes: int = 5
    traffic_multiplier: float = 1.2

    # MCP transport config (streamable-http primary; stdio optional)
    mcp_transport: str = "streamable-http"
    mcp_host: str = "127.0.0.1"
    mcp_port: int = 8001
    mcp_path: str = "/mcp"
    mcp_issuer_url: str = "http://127.0.0.1:8000"
    mcp_allowed_hosts: tuple[str, ...] = DEFAULT_MCP_ALLOWED_HOSTS
    mcp_allowed_origins: tuple[str, ...] = DEFAULT_MCP_ALLOWED_ORIGINS

    # Abstracted LLM provider (no key required for mock/none)
    llm_provider: str = "none"
    llm_model: str = ""
    llm_api_key: str = field(default="", repr=False)
    gemini_api_key: str = field(default="", repr=False)
    gemini_model: str = "gemini-3.8-flash"
    llm_max_tool_calls: int = 8
    llm_max_turns: int = 6
    llm_timeout_seconds: float = 60.0

    def __post_init__(self) -> None:
        if not math.isfinite(self.tax_rate_percent) or self.tax_rate_percent < 0.0:
            raise ValueError(
                f"TAX_RATE_PERCENT must be a finite non-negative number, got {self.tax_rate_percent!r}."
            )
        if self.jwt_expire_minutes <= 0:
            raise ValueError("JWT_EXPIRE_MINUTES must be positive.")
        if self.confirmation_ttl_minutes <= 0:
            raise ValueError("CONFIRMATION_TTL_MINUTES must be positive.")
        if self.reconfirmation_threshold_inr < 0:
            raise ValueError("RECONFIRMATION_THRESHOLD_INR must be non-negative.")
        if not math.isfinite(self.avg_delivery_speed_kmph) or self.avg_delivery_speed_kmph <= 0.0:
            raise ValueError("AVG_DELIVERY_SPEED_KMPH must be finite and positive.")
        if self.min_travel_minutes < 0:
            raise ValueError("MIN_TRAVEL_MINUTES must be non-negative.")
        if not math.isfinite(self.traffic_multiplier) or self.traffic_multiplier <= 0.0:
            raise ValueError("TRAFFIC_MULTIPLIER must be finite and positive.")
        if self.app_env.lower() == "production" and "*" in self.cors_allow_origins:
            raise ValueError("Wildcard '*' is not permitted in CORS_ALLOW_ORIGINS in production.")
        if not self.mcp_path.startswith("/") or (len(self.mcp_path) > 1 and self.mcp_path.endswith("/")):
            raise ValueError(f"MCP_PATH must start with '/' and not end with '/', got {self.mcp_path!r}.")
        if not self.mcp_issuer_url.strip():
            raise ValueError("MCP_ISSUER_URL must be non-empty.")
        if self.llm_provider not in SUPPORTED_LLM_PROVIDERS:
            raise ValueError(
                f"Unsupported LLM_PROVIDER {self.llm_provider!r}; "
                f"expected one of {SUPPORTED_LLM_PROVIDERS}."
            )
        if self.llm_max_tool_calls < 1:
            raise ValueError("LLM_MAX_TOOL_CALLS must be at least 1.")
        if self.llm_max_turns < 1:
            raise ValueError("LLM_MAX_TURNS must be at least 1.")
        if not math.isfinite(self.llm_timeout_seconds) or self.llm_timeout_seconds <= 0.0:
            raise ValueError("LLM_TIMEOUT_SECONDS must be finite and positive.")
        if not self.gemini_model.strip():
            raise ValueError("GEMINI_MODEL must be non-empty.")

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
            cors_allow_origins=parse_cors_origins(os.environ.get("CORS_ALLOW_ORIGINS")),
            enforce_open_hours=_parse_bool(os.environ.get("ENFORCE_OPEN_HOURS"), False),
            confirmation_ttl_minutes=int(os.environ.get("CONFIRMATION_TTL_MINUTES", "10")),
            reconfirmation_threshold_inr=int(os.environ.get("RECONFIRMATION_THRESHOLD_INR", "2000")),
            delivery_fee_tiers=parse_delivery_fee_tiers(tiers_raw),
            tax_rate_percent=float(os.environ.get("TAX_RATE_PERCENT", "0.0")),
            avg_delivery_speed_kmph=float(os.environ.get("AVG_DELIVERY_SPEED_KMPH", "20.0")),
            min_travel_minutes=int(os.environ.get("MIN_TRAVEL_MINUTES", "5")),
            traffic_multiplier=float(os.environ.get("TRAFFIC_MULTIPLIER", "1.2")),
            mcp_transport=mcp_transport,
            mcp_host=os.environ.get("MCP_HOST", "127.0.0.1"),
            mcp_port=int(os.environ.get("MCP_PORT", "8001")),
            mcp_path=os.environ.get("MCP_PATH", "/mcp").strip() or "/mcp",
            mcp_issuer_url=os.environ.get("MCP_ISSUER_URL", "http://127.0.0.1:8000").strip(),
            mcp_allowed_hosts=_parse_csv_tuple(
                os.environ.get("MCP_ALLOWED_HOSTS"), DEFAULT_MCP_ALLOWED_HOSTS
            ),
            mcp_allowed_origins=_parse_csv_tuple(
                os.environ.get("MCP_ALLOWED_ORIGINS"), DEFAULT_MCP_ALLOWED_ORIGINS
            ),
            llm_provider=os.environ.get("LLM_PROVIDER", "none").strip().lower(),
            llm_model=os.environ.get("LLM_MODEL", "").strip(),
            llm_api_key=os.environ.get("LLM_API_KEY", "").strip(),
            gemini_api_key=os.environ.get("GEMINI_API_KEY", "").strip(),
            gemini_model=os.environ.get("GEMINI_MODEL", "gemini-3.8-flash").strip() or "gemini-3.8-flash",
            llm_max_tool_calls=int(os.environ.get("LLM_MAX_TOOL_CALLS", "8")),
            llm_max_turns=int(os.environ.get("LLM_MAX_TURNS", "6")),
            llm_timeout_seconds=float(os.environ.get("LLM_TIMEOUT_SECONDS", "60.0")),
        )


def get_settings() -> Settings:
    return Settings.from_env()
