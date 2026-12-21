"""Cryptographic password hashing and HS256 JWT token utilities.

Uses Python standard library primitives (scrypt, hmac, hashlib, secrets) with
zero hardcoded real secrets and strict claim/expiration validation.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from backend.config import Settings

ALLOWED_JWT_ALGORITHMS = frozenset({"HS256"})
PLACEHOLDER_SECRETS = frozenset(
    {
        "",
        "change-me",
        "change-me-in-local-env",
        "secret",
        "your-secret-key",
    }
)


class TokenError(Exception):
    """Raised when a JWT cannot be verified (malformed, bad signature, or expired)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def resolve_jwt_secret(settings: Settings, explicit_secret: str | None = None) -> str:
    """Resolve signing secret from argument or env.

    - In production, requires an explicit non-placeholder secret >= 32 chars.
    - In development/test, falls back to a per-process CSPRNG secret if unset
      or left at the .env.example placeholder.
    """
    if settings.jwt_algorithm not in ALLOWED_JWT_ALGORITHMS:
        raise ValueError(
            f"Unsupported JWT algorithm {settings.jwt_algorithm!r}; allowed: {sorted(ALLOWED_JWT_ALGORITHMS)}."
        )

    candidate = (explicit_secret if explicit_secret is not None else os.environ.get("JWT_SECRET_KEY", "")).strip()
    is_placeholder = candidate.lower() in PLACEHOLDER_SECRETS

    if settings.app_env.lower() == "production":
        if is_placeholder or len(candidate) < 32:
            raise RuntimeError(
                "JWT_SECRET_KEY must be explicitly configured with at least 32 characters in production."
            )
        return candidate

    if is_placeholder:
        return secrets.token_urlsafe(32)
    return candidate


def generate_confirmation_id() -> tuple[str, str]:
    """Generate a CSPRNG opaque confirmation ID and its SHA-256 hex digest.

    Returns (raw_confirmation_id, confirmation_hash). Only the hash is persisted
    in the database; the raw ID is returned once to the authenticated user.
    """
    raw_id = f"conf_{secrets.token_urlsafe(32)}"
    return raw_id, hash_confirmation_id(raw_id)


def hash_confirmation_id(raw_confirmation_id: str) -> str:
    """Return the lowercase SHA-256 hex digest for a raw confirmation ID."""
    return hashlib.sha256(raw_confirmation_id.strip().encode("utf-8")).hexdigest()


def hash_password(password: str) -> str:
    """Hash a password with scrypt and a per-user random salt."""
    salt = secrets.token_bytes(16)
    derived = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt${base64.b64encode(salt).decode('ascii')}${base64.b64encode(derived).decode('ascii')}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a password against a stored scrypt hash in constant time."""
    parts = stored_hash.split("$")
    if len(parts) != 3 or parts[0] != "scrypt":
        return False
    try:
        salt = base64.b64decode(parts[1].encode("ascii"))
        expected = base64.b64decode(parts[2].encode("ascii"))
    except ValueError:
        return False
    derived = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=len(expected))
    return hmac.compare_digest(derived, expected)


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode((segment + padding).encode("ascii"))


def create_access_token(
    *,
    subject: str,
    secret_key: str,
    algorithm: str = "HS256",
    expire_minutes: int = 60,
    now: datetime | None = None,
    extra_claims: dict[str, Any] | None = None,
) -> str:
    """Mint a signed HS256 JWT bound to the authenticated user's ID (`sub`)."""
    if algorithm not in ALLOWED_JWT_ALGORITHMS:
        raise ValueError(f"Unsupported JWT algorithm {algorithm!r}.")
    if not subject or not subject.strip():
        raise ValueError("JWT subject must be a non-empty string.")
    if not secret_key:
        raise ValueError("JWT secret_key must be non-empty.")

    issued_at = now if now is not None else datetime.now(timezone.utc)
    if issued_at.tzinfo is None:
        issued_at = issued_at.replace(tzinfo=timezone.utc)
    expires_at = issued_at + timedelta(minutes=expire_minutes)

    header = {"alg": algorithm, "typ": "JWT"}
    payload: dict[str, Any] = {
        "sub": subject,
        "iat": int(issued_at.timestamp()),
        "exp": int(expires_at.timestamp()),
        "jti": secrets.token_hex(16),
    }
    if extra_claims:
        for key, value in extra_claims.items():
            if key in {"sub", "iat", "exp", "jti"}:
                raise ValueError(f"Cannot override reserved JWT claim {key!r}.")
            payload[key] = value

    header_b64 = _b64url_encode(json.dumps(header, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    payload_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    signature = hmac.new(secret_key.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{header_b64}.{payload_b64}.{_b64url_encode(signature)}"


def decode_access_token(
    token: str,
    *,
    secret_key: str,
    algorithm: str = "HS256",
    now: datetime | None = None,
) -> dict[str, Any]:
    """Validate signature, algorithm, structure, and expiration of a bearer JWT.

    Error messages intentionally never echo the raw token string.
    """
    if algorithm not in ALLOWED_JWT_ALGORITHMS:
        raise TokenError("INVALID_TOKEN", "Unsupported token configuration.")

    parts = token.split(".")
    if len(parts) != 3 or not all(parts):
        raise TokenError("INVALID_TOKEN", "Malformed bearer token.")

    header_b64, payload_b64, signature_b64 = parts
    try:
        header = json.loads(_b64url_decode(header_b64).decode("utf-8"))
        provided_sig = _b64url_decode(signature_b64)
    except Exception as exc:
        raise TokenError("INVALID_TOKEN", "Malformed bearer token.") from exc

    if not isinstance(header, dict) or header.get("alg") != algorithm or header.get("typ") != "JWT":
        raise TokenError("INVALID_TOKEN", "Invalid token header.")

    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    expected_sig = hmac.new(secret_key.encode("utf-8"), signing_input, hashlib.sha256).digest()
    if not hmac.compare_digest(provided_sig, expected_sig):
        raise TokenError("INVALID_TOKEN", "Invalid bearer token signature.")

    try:
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
    except Exception as exc:
        raise TokenError("INVALID_TOKEN", "Malformed bearer token payload.") from exc

    if not isinstance(payload, dict):
        raise TokenError("INVALID_TOKEN", "Malformed bearer token payload.")

    subject = payload.get("sub")
    exp = payload.get("exp")
    if not isinstance(subject, str) or not subject.strip():
        raise TokenError("INVALID_TOKEN", "Token is missing a valid subject.")
    if not isinstance(exp, (int, float)) or isinstance(exp, bool):
        raise TokenError("INVALID_TOKEN", "Token is missing a valid expiration.")

    current_ts = (now if now is not None else datetime.now(timezone.utc)).timestamp()
    if current_ts >= float(exp):
        raise TokenError("TOKEN_EXPIRED", "Bearer token has expired.")

    return payload
