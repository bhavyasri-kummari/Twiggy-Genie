"""Authenticated chat and conversation persistence APIs (Milestone 4 Stage 4C).

Endpoints:
- POST /api/chat
- GET  /api/conversations
- GET  /api/conversations/{conversation_id}

Security guarantees:
- Bearer JWT authentication on every route; identity comes strictly from token.
- Strict user ownership on every conversation and message query (`404` for
  another user's `conversation_id`).
- Raw bearer JWTs, API keys, and raw `confirmation_id` values (`conf_*`) are
  NEVER persisted in `conversations`, `messages`, `audit_logs`, or LLM history.
- Preserves client-held confirmation flow: `preview_order`'s raw `confirmation_id`
  is returned ONCE in `ChatResponse.confirmation_id` and excluded from all
  persisted rows and conversation retrieval endpoints.
- Explicit Pydantic response schemas control every serialized field (`repr=False`
  is never relied on for API serialization safety).
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from agent.mcp_client import MCPToolBridge
from agent.orchestrator import AgentOrchestrator
from agent.providers import LLMMessage, LLMProvider, LLMProviderNotConfiguredError, create_llm_provider
from agent.safety import scrub_secrets, scrub_structured_value
from agent.types import PendingConfirmationMeta
from backend.config import Settings
from backend.deps import get_app_settings, get_current_user, get_db
from backend.errors import AppError, NotFoundError
from backend.models import AuditLog, Conversation, Message, User
from backend.schemas import (
    ChatPendingConfirmation,
    ChatRequest,
    ChatResponse,
    ChatToolTraceItem,
    ConversationDetailResponse,
    ConversationListResponse,
    ConversationMessageResponse,
    ConversationSummary,
    ErrorResponse,
)

router = APIRouter(prefix="/api", tags=["Chat & Conversations"])
_bearer_scheme = HTTPBearer(auto_error=False)
_MAX_HISTORY_MESSAGES = 20


def _ensure_utc_iso(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


def _make_title(user_text: str) -> str:
    cleaned = " ".join(user_text.strip().split())
    if not cleaned:
        return "New Order Chat"
    return cleaned[:77] + "..." if len(cleaned) > 80 else cleaned


def _resolve_provider(request: Request, settings: Settings) -> LLMProvider:
    override = getattr(request.app.state, "llm_provider", None)
    if override is not None:
        return override
    try:
        return create_llm_provider(settings)
    except LLMProviderNotConfiguredError as exc:
        raise AppError(
            code="LLM_PROVIDER_NOT_CONFIGURED",
            message=scrub_secrets(str(exc), (settings.llm_api_key,) if settings.llm_api_key else ()),
            status_code=503,
        ) from exc


def _load_owned_conversation(db: Session, *, user_id: str, conversation_id: str) -> Conversation:
    conv = db.execute(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.user_id == user_id,
        )
    ).scalar_one_or_none()
    if conv is None:
        raise NotFoundError(code="CONVERSATION_NOT_FOUND", message="Conversation not found.")
    return conv


def _load_conversation_messages(db: Session, conversation_id: str) -> list[Message]:
    """Load messages in deterministic chronological order without schema changes.

    Ties on identical timestamps break deterministically as user -> tool -> assistant,
    then by Message.id.
    """
    role_order = case(
        (Message.role == "user", 0),
        (Message.role == "tool", 1),
        (Message.role == "assistant", 2),
        else_=3,
    )
    return list(
        db.execute(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.asc(), role_order.asc(), Message.id.asc())
        ).scalars().all()
    )


def _next_message_timestamps(db: Session, conversation_id: str) -> tuple[datetime, datetime]:
    """Return strictly increasing UTC timestamps for a (user, assistant) message pair."""
    latest = db.execute(
        select(func.max(Message.created_at)).where(Message.conversation_id == conversation_id)
    ).scalar_one_or_none()
    now = datetime.now(timezone.utc)
    if latest is not None:
        latest_utc = latest.replace(tzinfo=timezone.utc) if latest.tzinfo is None else latest.astimezone(timezone.utc)
        if now <= latest_utc:
            now = latest_utc + timedelta(microseconds=1)
    return now, now + timedelta(microseconds=1)


def _build_history_and_confirmation_state(
    messages: list[Message],
    *,
    client_confirmation_id: str | None,
    extra_secrets: tuple[str, ...],
) -> tuple[list[LLMMessage], PendingConfirmationMeta | None, bool]:
    """Reconstruct scrubbed LLM history and safe pending confirmation state."""
    history: list[LLMMessage] = []
    latest_pending: PendingConfirmationMeta | None = None
    first_stage_completed = False

    for msg in messages:
        content = msg.content if isinstance(msg.content, dict) else {}
        if msg.role == "user":
            text = content.get("text")
            if isinstance(text, str):
                history.append(
                    LLMMessage(role="user", content=scrub_secrets(text, extra_secrets))
                )
        elif msg.role == "assistant":
            text = content.get("text")
            if isinstance(text, str):
                history.append(
                    LLMMessage(role="assistant", content=scrub_secrets(text, extra_secrets))
                )

            trace = content.get("tool_trace")
            if isinstance(trace, list):
                for entry in trace:
                    if not isinstance(entry, dict):
                        continue
                    tname = entry.get("name")
                    if tname == "place_order":
                        if not entry.get("is_error") and not entry.get("blocked_by_gate"):
                            latest_pending = None
                            first_stage_completed = False
                        elif entry.get("error_code") == "RECONFIRMATION_REQUIRED":
                            first_stage_completed = True

            pending_raw = content.get("pending_confirmation")
            if isinstance(pending_raw, dict):
                try:
                    latest_pending = PendingConfirmationMeta(
                        confirmation_hash_prefix=pending_raw.get("confirmation_hash_prefix"),
                        quoted_total=int(pending_raw["quoted_total"]),
                        expires_at=str(pending_raw["expires_at"]),
                        requires_reconfirmation=bool(pending_raw["requires_reconfirmation"]),
                        reconfirmation_threshold_inr=int(pending_raw["reconfirmation_threshold_inr"]),
                        budget_exceeded=bool(pending_raw.get("budget_exceeded", False)),
                    )
                    if content.get("first_stage_completed") is True:
                        first_stage_completed = True
                    elif any(
                        isinstance(e, dict) and e.get("name") == "preview_order" and not e.get("is_error")
                        for e in (trace or [])
                    ):
                        first_stage_completed = False
                except Exception:
                    latest_pending = None
                    first_stage_completed = False

    # Only attach cached pending metadata if it matches the caller-supplied confirmation ID hash prefix.
    if latest_pending is not None and client_confirmation_id:
        supplied_prefix = hashlib.sha256(client_confirmation_id.strip().encode("utf-8")).hexdigest()[:12]
        if not latest_pending.confirmation_hash_prefix or latest_pending.confirmation_hash_prefix != supplied_prefix:
            return history[-_MAX_HISTORY_MESSAGES:], None, False

    return history[-_MAX_HISTORY_MESSAGES:], latest_pending, first_stage_completed


def _sanitize_persisted_message_content(
    content: dict[str, Any],
    *,
    extra_secrets: tuple[str, ...] = (),
) -> dict[str, Any]:
    return scrub_structured_value(
        content,
        extra_secrets=extra_secrets,
        strip_confirmation_id=True,
    )


@router.post(
    "/chat",
    response_model=ChatResponse,
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
    summary="Send an authenticated turn to Twiggy Genie over MCP",
)
async def chat(
    body: ChatRequest,
    request: Request,
    credentials: HTTPAuthorizationCredentials = Depends(_bearer_scheme),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> ChatResponse:
    """Execute one bounded agent turn using the caller's Bearer JWT over `/mcp`.

    Returns `confirmation_id` ONCE on `preview_order` turns; never persists raw
    confirmation IDs, JWTs, or API keys in DB tables or LLM history.
    """
    provider = _resolve_provider(request, settings)
    caller_jwt = credentials.credentials
    secrets_list: list[str] = [caller_jwt]
    if body.confirmation_id:
        secrets_list.append(body.confirmation_id.strip())
    if settings.llm_api_key:
        secrets_list.append(settings.llm_api_key)
    if settings.gemini_api_key:
        secrets_list.append(settings.gemini_api_key)

    # Validate ownership before touching or continuing an existing conversation.
    if body.conversation_id is not None:
        conversation = _load_owned_conversation(
            db, user_id=current_user.id, conversation_id=body.conversation_id
        )
        existing_messages = _load_conversation_messages(db, conversation.id)
        conversation_id = conversation.id
        # Extract data and release DB read transaction before awaiting LLM/MCP calls.
        history, pending_meta, first_stage_completed = _build_history_and_confirmation_state(
            existing_messages,
            client_confirmation_id=body.confirmation_id,
            extra_secrets=tuple(secrets_list),
        )
        db.commit()
    else:
        conversation = Conversation(
            user_id=current_user.id,
            title=scrub_secrets(_make_title(body.message), tuple(secrets_list)),
        )
        db.add(conversation)
        # Commit BEFORE awaiting MCP/LLM so no SQLite/PG write lock is held across the turn.
        db.commit()
        conversation_id = conversation.id
        history, pending_meta, first_stage_completed = [], None, False

    mcp_url = f"http://127.0.0.1:8000{settings.mcp_path}"
    bridge = MCPToolBridge(
        bearer_token=caller_jwt,
        mcp_url=mcp_url,
        asgi_app=request.app,
    )
    orchestrator = AgentOrchestrator(
        provider=provider,
        settings=settings,
        timeout_seconds=settings.llm_timeout_seconds,
    )

    result = await orchestrator.run_turn(
        user_text=body.message,
        mcp_bridge=bridge,
        history=history,
        approval_action=body.approval_action,
        client_confirmation_id=body.confirmation_id,
        pending_confirmation=pending_meta,
        first_stage_completed=first_stage_completed,
        explicit_cart_consent=body.explicit_cart_consent,
        idempotency_key=body.idempotency_key,
    )

    if result.client_confirmation_id:
        secrets_list.append(result.client_confirmation_id)
    secrets_tuple = tuple(secrets_list)

    # Persist sanitized user and assistant messages (ZERO raw JWTs, API keys, or confirmation IDs).
    safe_user_content = _sanitize_persisted_message_content(
        {
            "text": body.message,
            "approval_action": body.approval_action,
        },
        extra_secrets=secrets_tuple,
    )
    trace_dicts = [
        {
            "tool_call_id": entry.tool_call_id,
            "name": entry.name,
            "is_error": entry.is_error,
            "blocked_by_gate": entry.blocked_by_gate,
            "error_code": entry.error_code,
            "status_code": entry.status_code,
            "untrusted_data": entry.untrusted_data,
        }
        for entry in result.tool_trace
    ]
    pending_dict = (
        {
            "confirmation_hash_prefix": result.pending_confirmation.confirmation_hash_prefix,
            "quoted_total": result.pending_confirmation.quoted_total,
            "expires_at": result.pending_confirmation.expires_at,
            "requires_reconfirmation": result.pending_confirmation.requires_reconfirmation,
            "reconfirmation_threshold_inr": result.pending_confirmation.reconfirmation_threshold_inr,
            "budget_exceeded": result.pending_confirmation.budget_exceeded,
        }
        if result.pending_confirmation is not None
        else None
    )
    updated_first_stage = first_stage_completed or any(
        entry.name == "place_order" and entry.error_code == "RECONFIRMATION_REQUIRED"
        for entry in result.tool_trace
    )
    if any(entry.name == "place_order" and not entry.is_error and not entry.blocked_by_gate for entry in result.tool_trace):
        pending_dict = None
        updated_first_stage = False

    safe_assistant_content = _sanitize_persisted_message_content(
        {
            "text": result.reply,
            "tool_trace": trace_dicts,
            "pending_confirmation": pending_dict,
            "first_stage_completed": updated_first_stage,
            "requires_confirmation": result.requires_confirmation,
            "requires_reconfirmation": result.requires_reconfirmation,
            "safety_notices": list(result.safety_notices),
            "untrusted_sources_seen": list(result.untrusted_sources_seen),
            "provider": result.provider,
            "model": result.model,
            "halted_reason": result.halted_reason,
        },
        extra_secrets=secrets_tuple,
    )

    user_ts, assistant_ts = _next_message_timestamps(db, conversation_id)
    db.add(
        Message(
            conversation_id=conversation_id,
            role="user",
            content=safe_user_content,
            created_at=user_ts,
        )
    )
    db.add(
        Message(
            conversation_id=conversation_id,
            role="assistant",
            content=safe_assistant_content,
            created_at=assistant_ts,
        )
    )
    db.add(
        AuditLog(
            user_id=current_user.id,
            action="chat_turn_executed",
            tool_name=None,
            event_metadata=scrub_structured_value(
                {
                    "conversation_id": conversation_id,
                    "provider": result.provider,
                    "model": result.model,
                    "approval_action": body.approval_action,
                    "tool_names": [t.name for t in result.tool_trace],
                    "blocked_count": sum(1 for t in result.tool_trace if t.blocked_by_gate),
                    "halted_reason": result.halted_reason,
                    "has_client_confirmation_id": bool(result.client_confirmation_id),
                },
                extra_secrets=secrets_tuple,
                strip_confirmation_id=True,
            ),
            outcome="blocked" if any(t.blocked_by_gate for t in result.tool_trace) else (
                "error" if result.halted_reason else "allowed"
            ),
        )
    )
    db.commit()

    # Explicitly construct response schema (never dump raw dataclass objects).
    return ChatResponse(
        conversation_id=conversation_id,
        reply=scrub_secrets(result.reply, secrets_tuple),
        tool_trace=[ChatToolTraceItem(**d) for d in trace_dicts],
        confirmation_id=result.client_confirmation_id,
        pending_confirmation=(
            ChatPendingConfirmation(**pending_dict) if pending_dict is not None else None
        ),
        requires_confirmation=result.requires_confirmation,
        requires_reconfirmation=result.requires_reconfirmation,
        safety_notices=[scrub_secrets(n, secrets_tuple) for n in result.safety_notices],
        untrusted_sources_seen=list(result.untrusted_sources_seen),
        provider=result.provider,
        model=result.model,
        halted_reason=result.halted_reason,
    )


@router.get(
    "/conversations",
    response_model=ConversationListResponse,
    responses={401: {"model": ErrorResponse}},
    summary="List conversations owned by the authenticated user",
)
def list_conversations(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConversationListResponse:
    total = int(
        db.execute(
            select(func.count(Conversation.id)).where(Conversation.user_id == current_user.id)
        ).scalar_one()
    )
    rows = db.execute(
        select(Conversation)
        .where(Conversation.user_id == current_user.id)
        .order_by(Conversation.created_at.desc(), Conversation.id.desc())
        .offset(offset)
        .limit(limit)
    ).scalars().all()

    items: list[ConversationSummary] = []
    for conv in rows:
        msg_count = int(
            db.execute(
                select(func.count(Message.id)).where(Message.conversation_id == conv.id)
            ).scalar_one()
        )
        items.append(
            ConversationSummary(
                id=conv.id,
                title=conv.title,
                message_count=msg_count,
                created_at=_ensure_utc_iso(conv.created_at),
            )
        )

    return ConversationListResponse(
        items=items,
        total=total,
        limit=limit,
        offset=offset,
        has_more=(offset + len(items)) < total,
    )


@router.get(
    "/conversations/{conversation_id}",
    response_model=ConversationDetailResponse,
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
    summary="Retrieve an owned conversation and its sanitized message history",
)
def get_conversation(
    conversation_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConversationDetailResponse:
    conv = _load_owned_conversation(
        db, user_id=current_user.id, conversation_id=conversation_id.strip()
    )
    rows = _load_conversation_messages(db, conv.id)

    serialized_messages = [
        ConversationMessageResponse(
            id=m.id,
            role=m.role,  # type: ignore[arg-type]
            content=scrub_structured_value(
                m.content if isinstance(m.content, dict) else {},
                strip_confirmation_id=True,
            ),
            created_at=_ensure_utc_iso(m.created_at),
        )
        for m in rows
    ]
    return ConversationDetailResponse(
        id=conv.id,
        title=conv.title,
        created_at=_ensure_utc_iso(conv.created_at),
        messages=serialized_messages,
    )
