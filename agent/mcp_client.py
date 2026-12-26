"""Request-scoped official MCP Python SDK (v2.4.0) client bridge.

Invariants:
- Uses `mcp.client.streamable_http.streamable_http_client` and
  `mcp.client.session.ClientSession` against `/mcp`.
- Authenticates every session strictly with the caller's own Bearer JWT
  (excluded from `repr()` and scrubbed from errors).
- Exposes and allowlists EXACTLY the 8 mandatory challenge MCP tool names.
- Supports in-process ASGI testing via `httpx2.ASGITransport(app=...)` without
  bypassing `/mcp` auth, DNS rebinding protection, or tool schemas.
- Zero direct database access.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

import httpx2
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.types import CallToolResult

from agent.providers.base import ToolDefinition
from agent.safety import scrub_secrets
from agent.types import UserProfileContext

ALLOWED_MCP_TOOLS: frozenset[str] = frozenset(
    {
        "search_restaurants",
        "get_menu",
        "add_to_cart",
        "view_cart",
        "preview_order",
        "place_order",
        "track_order",
        "cancel_order",
    }
)


class MCPBridgeError(Exception):
    """Sanitized error raised on MCP connection, protocol, allowlist, or timeout failures."""

    def __init__(self, code: str, message: str, *, status_code: int = 502) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True)
class MCPToolResult:
    """Normalized result returned from an official MCP `ClientSession.call_tool()` call."""

    tool_name: str
    is_error: bool
    payload: dict[str, Any] = field(default_factory=dict)
    error_code: str | None = None
    status_code: int | None = None


def _derive_api_base_url(mcp_url: str) -> str:
    parsed = urlsplit(mcp_url)
    if not parsed.scheme or not parsed.netloc:
        raise ValueError(f"Invalid MCP URL: {mcp_url!r}")
    return f"{parsed.scheme}://{parsed.netloc}"


def _extract_call_tool_payload(result: Any) -> dict[str, Any]:
    if getattr(result, "structured_content", None) is not None:
        structured = result.structured_content
        if isinstance(structured, dict):
            return dict(structured)
        return {"value": structured}

    content = getattr(result, "content", None) or []
    if content:
        first_text = getattr(content[0], "text", None)
        if isinstance(first_text, str):
            try:
                parsed = json.loads(first_text)
                if isinstance(parsed, dict):
                    return parsed
                return {"value": parsed}
            except Exception:
                return {"ok": not bool(getattr(result, "is_error", False)), "message": first_text}

    return {"ok": not bool(getattr(result, "is_error", False))}


class MCPToolBridge:
    """Request-scoped authenticated client bridge to the Twiggy Genie `/mcp` server."""

    def __init__(
        self,
        *,
        bearer_token: str,
        mcp_url: str = "http://127.0.0.1:8000/mcp",
        asgi_app: Any | None = None,
        timeout_seconds: float = 15.0,
    ) -> None:
        if not isinstance(bearer_token, str) or not bearer_token.strip():
            raise ValueError("MCPToolBridge requires a non-empty caller bearer_token.")
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive.")

        self._bearer_token = bearer_token.strip()
        self._mcp_url = mcp_url
        self._api_base_url = _derive_api_base_url(mcp_url)
        self._asgi_app = asgi_app
        self._timeout_seconds = timeout_seconds

        self._http_client: httpx2.AsyncClient | None = None
        self._transport_cm: Any | None = None
        self._session_cm: Any | None = None
        self._session: ClientSession | None = None

    def __repr__(self) -> str:
        return f"MCPToolBridge(mcp_url={self._mcp_url!r}, bearer_token=[REDACTED])"

    @property
    def bearer_token(self) -> str:
        """Caller's bearer token for secret scrubbing (never log or persist)."""
        return self._bearer_token

    def _build_http_client(self, *, include_auth: bool = True) -> httpx2.AsyncClient:
        headers = {"Authorization": f"Bearer {self._bearer_token}"} if include_auth else {}
        transport = httpx2.ASGITransport(app=self._asgi_app) if self._asgi_app is not None else None
        return httpx2.AsyncClient(
            transport=transport,
            base_url=self._api_base_url,
            headers=headers,
            timeout=self._timeout_seconds,
        )

    async def __aenter__(self) -> "MCPToolBridge":
        if self._session is not None:
            return self
        http_client = self._build_http_client(include_auth=True)
        transport_cm = streamable_http_client(self._mcp_url, http_client=http_client)
        try:
            read_stream, write_stream = await asyncio.wait_for(
                transport_cm.__aenter__(),
                timeout=self._timeout_seconds,
            )
            session_cm = ClientSession(read_stream, write_stream)
            session = await asyncio.wait_for(
                session_cm.__aenter__(),
                timeout=self._timeout_seconds,
            )
            await asyncio.wait_for(session.initialize(), timeout=self._timeout_seconds)
        except TimeoutError as exc:
            await self._cleanup(None, transport_cm, http_client)
            raise MCPBridgeError("MCP_TIMEOUT", "Timed out connecting to the MCP server.", status_code=504) from exc
        except Exception as exc:
            await self._cleanup(None, transport_cm, http_client)
            safe_detail = scrub_secrets(type(exc).__name__, (self._bearer_token,))
            raise MCPBridgeError(
                "MCP_CONNECTION_ERROR",
                f"Failed to initialize authenticated MCP session ({safe_detail}).",
                status_code=502,
            ) from exc

        self._http_client = http_client
        self._transport_cm = transport_cm
        self._session_cm = session_cm
        self._session = session
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        session_cm = self._session_cm
        transport_cm = self._transport_cm
        http_client = self._http_client
        self._session = None
        self._session_cm = None
        self._transport_cm = None
        self._http_client = None
        await self._cleanup(session_cm, transport_cm, http_client)

    async def _cleanup(self, session_cm: Any, transport_cm: Any, http_client: Any) -> None:
        if session_cm is not None:
            try:
                await session_cm.__aexit__(None, None, None)
            except Exception:
                pass
        if transport_cm is not None:
            try:
                await transport_cm.__aexit__(None, None, None)
            except Exception:
                pass
        if http_client is not None:
            try:
                await http_client.aclose()
            except Exception:
                pass

    def _require_session(self) -> ClientSession:
        if self._session is None:
            raise MCPBridgeError(
                "MCP_SESSION_CLOSED",
                "MCPToolBridge session is not open. Use 'async with bridge:'.",
                status_code=500,
            )
        return self._session

    async def fetch_user_profile(self) -> UserProfileContext:
        """Fetch and strictly validate the authenticated caller's profile via `GET /api/auth/me`."""
        async with self._build_http_client(include_auth=True) as hc:
            try:
                resp = await asyncio.wait_for(
                    hc.get("/api/auth/me"),
                    timeout=self._timeout_seconds,
                )
            except TimeoutError as exc:
                raise MCPBridgeError(
                    "PROFILE_TIMEOUT",
                    "Timed out fetching authenticated user profile.",
                    status_code=504,
                ) from exc
            except Exception as exc:
                raise MCPBridgeError(
                    "PROFILE_FETCH_ERROR",
                    f"Unable to fetch user profile ({type(exc).__name__}).",
                    status_code=502,
                ) from exc

        if resp.status_code != 200:
            code = "AUTHENTICATION_REQUIRED" if resp.status_code == 401 else f"HTTP_{resp.status_code}"
            raise MCPBridgeError(
                code,
                "Failed to authenticate caller profile.",
                status_code=resp.status_code,
            )

        try:
            return UserProfileContext.from_api_response(resp.json())
        except Exception as exc:
            raise MCPBridgeError(
                "PROFILE_SCHEMA_INVALID",
                "Backend user profile response did not match the expected schema.",
                status_code=502,
            ) from exc

    async def list_tools(self) -> tuple[ToolDefinition, ...]:
        """Discover tools from `/mcp` and enforce the exact 8-tool allowlist."""
        session = self._require_session()
        try:
            result = await asyncio.wait_for(session.list_tools(), timeout=self._timeout_seconds)
        except TimeoutError as exc:
            raise MCPBridgeError("MCP_TIMEOUT", "Timed out listing MCP tools.", status_code=504) from exc
        except Exception as exc:
            raise MCPBridgeError(
                "MCP_LIST_TOOLS_ERROR",
                f"Failed to list MCP tools ({type(exc).__name__}).",
                status_code=502,
            ) from exc

        discovered = list(result.tools)
        discovered_names = {t.name for t in discovered}
        if discovered_names != ALLOWED_MCP_TOOLS or len(discovered) != len(ALLOWED_MCP_TOOLS):
            raise MCPBridgeError(
                "MCP_TOOL_ALLOWLIST_MISMATCH",
                "Connected MCP server does not expose the exact 8 required tools.",
                status_code=502,
            )

        return tuple(
            ToolDefinition(
                name=t.name,
                description=t.description or "",
                input_schema=dict(t.input_schema or {"type": "object"}),
            )
            for t in discovered
        )

    async def call_tool(
        self,
        name: str,
        arguments: dict[str, Any] | None = None,
    ) -> MCPToolResult:
        """Invoke an allowlisted MCP tool via the active authenticated `ClientSession`."""
        if name not in ALLOWED_MCP_TOOLS:
            raise MCPBridgeError(
                "TOOL_NOT_ALLOWED",
                f"Tool {name!r} is not in the mandatory 8-tool allowlist.",
                status_code=403,
            )
        if arguments is not None and not isinstance(arguments, dict):
            raise MCPBridgeError(
                "INVALID_TOOL_ARGUMENTS",
                "Tool arguments must be a JSON object.",
                status_code=422,
            )

        session = self._require_session()
        try:
            raw_result = await asyncio.wait_for(
                session.call_tool(
                    name,
                    arguments or {},
                    read_timeout_seconds=self._timeout_seconds,
                ),
                timeout=self._timeout_seconds,
            )
        except TimeoutError as exc:
            raise MCPBridgeError(
                "MCP_TIMEOUT",
                f"Timed out executing MCP tool {name!r}.",
                status_code=504,
            ) from exc
        except Exception as exc:
            raise MCPBridgeError(
                "MCP_CALL_ERROR",
                f"Failed to execute MCP tool {name!r} ({type(exc).__name__}).",
                status_code=502,
            ) from exc

        if not isinstance(raw_result, CallToolResult):
            raise MCPBridgeError(
                "MCP_UNEXPECTED_RESULT",
                f"Unexpected MCP response type for tool {name!r}.",
                status_code=502,
            )

        payload = _extract_call_tool_payload(raw_result)
        is_error = bool(raw_result.is_error)
        error_code: str | None = None
        status_code: int | None = None
        if is_error and isinstance(payload.get("error"), dict):
            err_obj = payload["error"]
            if err_obj.get("code") is not None:
                error_code = str(err_obj["code"])
            if isinstance(err_obj.get("status_code"), int):
                status_code = err_obj["status_code"]
        elif is_error:
            error_code = "MCP_TOOL_ERROR"

        return MCPToolResult(
            tool_name=name,
            is_error=is_error,
            payload=payload,
            error_code=error_code,
            status_code=status_code,
        )
