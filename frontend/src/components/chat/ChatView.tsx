import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import {
  AlertTriangle,
  Bot,
  MessageSquare,
  Send,
  ShieldAlert,
  ShieldCheck,
  ShoppingBag,
  Sparkles,
  Store,
  Package,
} from "lucide-react";
import { getConversation, listConversations, sendChat } from "../../api/chat";
import { ApiError } from "../../api/client";
import type {
  ChatApprovalAction,
  ChatToolTraceItem,
  ConversationListResponse,
  ConversationMessageResponse,
} from "../../api/types";
import { useAuth } from "../../state/AuthContext";
import { useCart } from "../../state/CartContext";
import { ErrorBanner, LoadingSpinner } from "../common/UI";
import { ConversationSidebar } from "./ConversationSidebar";
import { MessageBubble, type DisplayMessage } from "./MessageBubble";
import { scrubDisplaySecrets } from "./sanitize";

const CONV_PAGE_SIZE = 20;

function mapPersistedMessage(msg: ConversationMessageResponse): DisplayMessage {
  const content = msg.content ?? {};
  if (msg.role === "tool") {
    let serialized = "";
    try {
      serialized = JSON.stringify(content, null, 2);
    } catch {
      serialized = "[Unserializable tool record]";
    }
    return {
      id: msg.id,
      role: "tool",
      text: "",
      rawToolPayload: scrubDisplaySecrets(serialized),
      createdAt: msg.created_at,
    };
  }

  const text = typeof content.text === "string" ? content.text : "";
  const approvalAction =
    typeof content.approval_action === "string" ? content.approval_action : null;
  const toolTrace = Array.isArray(content.tool_trace)
    ? (content.tool_trace as ChatToolTraceItem[])
    : [];
  const safetyNotices = Array.isArray(content.safety_notices)
    ? content.safety_notices.filter((x): x is string => typeof x === "string")
    : [];
  const untrustedSourcesSeen = Array.isArray(content.untrusted_sources_seen)
    ? content.untrusted_sources_seen.filter((x): x is string => typeof x === "string")
    : [];

  return {
    id: msg.id,
    role: msg.role,
    text,
    createdAt: msg.created_at,
    approvalAction,
    toolTrace,
    safetyNotices,
    untrustedSourcesSeen,
    provider: typeof content.provider === "string" ? content.provider : undefined,
    model: typeof content.model === "string" ? content.model : undefined,
    haltedReason: typeof content.halted_reason === "string" ? content.halted_reason : null,
  };
}

export function ChatView({
  onNavigateTab,
}: {
  onNavigateTab?: (tab: "restaurants" | "orders") => void;
}) {
  const { token } = useAuth();
  const {
    rawConfirmationId,
    pendingConfirmationMeta,
    refreshCart,
    setConfirmationFromChat,
    clearPendingConfirmation,
    openCartDrawer,
    openConfirmationModal,
  } = useCart();

  const [conversations, setConversations] = useState<ConversationListResponse | null>(null);
  const [convOffset, setConvOffset] = useState(0);
  const [loadingList, setLoadingList] = useState(true);
  const [listError, setListError] = useState<ApiError | null>(null);

  const [activeConversationId, setActiveConversationId] = useState<string | null>(null);
  const [activeTitle, setActiveTitle] = useState<string>("New Conversation");
  const [messages, setMessages] = useState<DisplayMessage[]>([]);
  const [loadingConversation, setLoadingConversation] = useState(false);

  const [input, setInput] = useState("");
  const [explicitCartConsent, setExplicitCartConsent] = useState(false);
  const [isSending, setIsSending] = useState(false);
  const [chatError, setChatError] = useState<ApiError | null>(null);
  const [llmUnconfigured, setLlmUnconfigured] = useState(false);

  const [blockedCartRetryText, setBlockedCartRetryText] = useState<string | null>(null);
  const [showCancelDialog, setShowCancelDialog] = useState(false);
  const [cancelMessage, setCancelMessage] = useState("");

  // Synchronous guards against duplicate submissions and stale conversation fetches.
  const sendingRef = useRef(false);
  const selectSeqRef = useRef(0);
  const convAbortRef = useRef<AbortController | null>(null);
  const activeConvRef = useRef<string | null>(null);
  activeConvRef.current = activeConversationId;

  const loadConversations = useCallback(
    async (signal?: AbortSignal) => {
      if (!token) return;
      setLoadingList(true);
      setListError(null);
      try {
        const resp = await listConversations(
          token,
          { limit: CONV_PAGE_SIZE, offset: convOffset },
          signal,
        );
        setConversations(resp);
      } catch (err) {
        if (err instanceof ApiError && err.code === "REQUEST_ABORTED") return;
        setListError(
          err instanceof ApiError
            ? err
            : new ApiError("CONVERSATIONS_FETCH_ERROR", "Unable to load conversations.", 500),
        );
      } finally {
        setLoadingList(false);
      }
    },
    [token, convOffset],
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadConversations(controller.signal);
    return () => {
      controller.abort();
      convAbortRef.current?.abort();
    };
  }, [loadConversations]);

  const handleNewChat = () => {
    selectSeqRef.current += 1;
    convAbortRef.current?.abort();
    setActiveConversationId(null);
    setActiveTitle("New Conversation");
    setMessages([]);
    setChatError(null);
    setBlockedCartRetryText(null);
    setExplicitCartConsent(false);
    setLoadingConversation(false);
  };

  const handleSelectConversation = async (conversationId: string) => {
    if (!token) return;
    const seq = ++selectSeqRef.current;
    convAbortRef.current?.abort();
    const controller = new AbortController();
    convAbortRef.current = controller;

    setLoadingConversation(true);
    setChatError(null);
    setBlockedCartRetryText(null);
    try {
      const detail = await getConversation(token, conversationId, controller.signal);
      // Drop stale response if user switched conversations or started a new chat.
      if (seq !== selectSeqRef.current) return;
      setActiveConversationId(detail.id);
      setActiveTitle(detail.title);
      setMessages(detail.messages.map(mapPersistedMessage));
    } catch (err) {
      if (seq !== selectSeqRef.current) return;
      if (err instanceof ApiError && err.code === "REQUEST_ABORTED") return;
      setChatError(
        err instanceof ApiError
          ? err
          : new ApiError("CONVERSATION_LOAD_ERROR", "Unable to load conversation.", 500),
      );
    } finally {
      if (seq === selectSeqRef.current) {
        setLoadingConversation(false);
      }
    }
  };

  const dispatchChat = async ({
    messageText,
    approvalAction,
    cartConsent,
  }: {
    messageText: string;
    approvalAction?: ChatApprovalAction | null;
    cartConsent?: boolean;
  }) => {
    if (!token) return;
    const cleaned = messageText.trim();
    if (!cleaned || sendingRef.current) return;

    sendingRef.current = true;
    setIsSending(true);
    setChatError(null);
    setBlockedCartRetryText(null);
    setLlmUnconfigured(false);

    // Append optimistic user message (scrubbed of any secret-like strings).
    const optimisticId = `local-user-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
    const sentConvId = activeConvRef.current;
    const optimisticMsg: DisplayMessage = {
      id: optimisticId,
      role: "user",
      text: cleaned,
      approvalAction: approvalAction ?? null,
      createdAt: new Date().toISOString(),
    };
    setMessages((prev) => [...prev, optimisticMsg]);
    setInput("");
    setExplicitCartConsent(false);

    try {
      const includeConfId =
        (approvalAction === "confirm" || approvalAction === "reconfirm") &&
        Boolean(rawConfirmationId);

      const resp = await sendChat(token, {
        message: cleaned,
        conversation_id: sentConvId,
        approval_action: approvalAction ?? null,
        confirmation_id: includeConfId ? rawConfirmationId : null,
        explicit_cart_consent: cartConsent ? true : null,
        idempotency_key: includeConfId ? pendingConfirmationMeta?.idempotencyKey ?? null : null,
      });

      setActiveConversationId(resp.conversation_id);
      if (!sentConvId) {
        setActiveTitle(cleaned.length > 77 ? `${cleaned.slice(0, 77)}...` : cleaned);
      }

      const assistantMsg: DisplayMessage = {
        id: `local-assistant-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
        role: "assistant",
        text: resp.reply,
        createdAt: new Date().toISOString(),
        toolTrace: resp.tool_trace,
        safetyNotices: resp.safety_notices,
        untrustedSourcesSeen: resp.untrusted_sources_seen,
        provider: resp.provider,
        model: resp.model,
        haltedReason: resp.halted_reason,
      };
      setMessages((prev) => [...prev, assistantMsg]);

      // Track whether a cart mutation was blocked so user can explicitly approve retrying.
      const cartBlocked = resp.tool_trace.some(
        (t) => t.name === "add_to_cart" && t.blocked_by_gate,
      );
      if (cartBlocked) {
        setBlockedCartRetryText(cleaned);
      }

      // Sync CartContext after chat-driven cart mutations or order placement.
      const cartMutated = resp.tool_trace.some(
        (t) => t.name === "add_to_cart" && !t.is_error && !t.blocked_by_gate,
      );
      const orderPlaced = resp.tool_trace.some(
        (t) => t.name === "place_order" && !t.is_error && !t.blocked_by_gate,
      );
      const needsSecondStage = resp.tool_trace.some(
        (t) => t.name === "place_order" && t.error_code === "RECONFIRMATION_REQUIRED",
      );

      if (orderPlaced) {
        clearPendingConfirmation();
        await refreshCart();
      } else {
        if (cartMutated) {
          await refreshCart();
        }
        // Keep chat-issued confirmation ID strictly in CartContext's volatile memory slot.
        if (resp.confirmation_id && resp.pending_confirmation) {
          setConfirmationFromChat(resp.confirmation_id, resp.pending_confirmation, {
            firstStageCompleted: false,
            requiresReconfirmation:
              resp.requires_reconfirmation || resp.pending_confirmation.requires_reconfirmation,
          });
        } else if (needsSecondStage && rawConfirmationId && resp.pending_confirmation) {
          setConfirmationFromChat(rawConfirmationId, resp.pending_confirmation, {
            firstStageCompleted: true,
            requiresReconfirmation: true,
            statusMessage:
              "Initial confirmation recorded. Explicit reconfirmation is required for totals above INR 2,000.",
          });
        } else if (resp.requires_reconfirmation && rawConfirmationId && resp.pending_confirmation) {
          setConfirmationFromChat(rawConfirmationId, resp.pending_confirmation, {
            firstStageCompleted: approvalAction === "confirm" || pendingConfirmationMeta?.userConfirmed,
            requiresReconfirmation: true,
          });
        }
      }

      void loadConversations();
    } catch (err) {
      // Remove optimistic message on send failure so retry doesn't duplicate visually.
      setMessages((prev) => prev.filter((m) => m.id !== optimisticId));
      setInput(cleaned);
      if (err instanceof ApiError) {
        if (err.status === 503 && err.code === "LLM_PROVIDER_NOT_CONFIGURED") {
          setLlmUnconfigured(true);
        }
        setChatError(err);
      } else {
        setChatError(new ApiError("CHAT_SEND_ERROR", "Unable to send chat message.", 500));
      }
    } finally {
      sendingRef.current = false;
      setIsSending(false);
    }
  };

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (isSending || sendingRef.current) return;
    void dispatchChat({
      messageText: input,
      cartConsent: explicitCartConsent,
    });
  };

  const handleCancelViaChat = () => {
    const trimmed = cancelMessage.trim() || "Please cancel my order.";
    setShowCancelDialog(false);
    setCancelMessage("");
    void dispatchChat({
      messageText: trimmed,
      approvalAction: "cancel",
    });
  };

  const showChatConfirmBar = Boolean(rawConfirmationId && pendingConfirmationMeta);
  const chatNeedsReconfirm = Boolean(
    pendingConfirmationMeta?.requiresReconfirmation && pendingConfirmationMeta?.userConfirmed,
  );

  return (
    <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
      <div className="lg:col-span-4 xl:col-span-3">
        <ConversationSidebar
          conversations={conversations}
          selectedId={activeConversationId}
          loading={loadingList}
          error={listError}
          hasMore={Boolean(conversations?.has_more)}
          offset={convOffset}
          pageSize={CONV_PAGE_SIZE}
          onNewChat={handleNewChat}
          onSelectConversation={(id) => void handleSelectConversation(id)}
          onPrevPage={() => setConvOffset((prev) => Math.max(0, prev - CONV_PAGE_SIZE))}
          onNextPage={() => setConvOffset((prev) => prev + CONV_PAGE_SIZE)}
        />
      </div>

      <section className="flex flex-col rounded-2xl border border-stone-200 bg-white shadow-xs lg:col-span-8 lg:h-[calc(100vh-12rem)] xl:col-span-9">
        <header className="flex flex-wrap items-center justify-between gap-2 border-b border-stone-200 px-5 py-3.5">
          <div className="min-w-0">
            <h2 className="flex items-center gap-2 truncate text-base font-bold text-stone-900">
              <Sparkles className="h-4 w-4 text-brand-600" aria-hidden="true" />
              {scrubDisplaySecrets(activeTitle)}
            </h2>
            <p className="text-[11px] text-stone-500">
              Authenticated MCP chat · Tool outputs and merchant text are treated strictly as untrusted data.
            </p>
          </div>
          <button
            type="button"
            onClick={() => setShowCancelDialog(true)}
            disabled={isSending}
            className="rounded-lg border border-red-200 bg-white px-2.5 py-1 text-xs font-medium text-red-700 hover:bg-red-50 disabled:opacity-50"
          >
            Cancel Order (Approval)
          </button>
        </header>

        <div className="flex-1 space-y-4 overflow-y-auto px-5 py-4">
          {llmUnconfigured ? (
            <div
              role="status"
              className="space-y-2 rounded-xl border border-amber-300 bg-amber-50 px-4 py-3 text-xs text-amber-950"
            >
              <p className="flex items-center gap-2 font-bold">
                <AlertTriangle className="h-4 w-4 text-amber-700" aria-hidden="true" />
                AI assistant is not configured yet
              </p>
              <p>
                The backend LLM provider is currently unconfigured (
                <code className="rounded bg-amber-100 px-1 py-0.5 font-mono text-[11px]">
                  LLM_PROVIDER_NOT_CONFIGURED
                </code>
                ). You can continue browsing restaurants, managing your cart, and placing or
                tracking orders directly.
              </p>
              <div className="flex flex-wrap gap-2 pt-1">
                {onNavigateTab ? (
                  <button
                    type="button"
                    onClick={() => onNavigateTab("restaurants")}
                    className="inline-flex items-center gap-1 rounded-lg bg-white px-2.5 py-1 font-semibold text-amber-950 ring-1 ring-amber-300 hover:bg-amber-100"
                  >
                    <Store className="h-3.5 w-3.5" aria-hidden="true" />
                    Browse Restaurants
                  </button>
                ) : null}
                <button
                  type="button"
                  onClick={openCartDrawer}
                  className="inline-flex items-center gap-1 rounded-lg bg-white px-2.5 py-1 font-semibold text-amber-950 ring-1 ring-amber-300 hover:bg-amber-100"
                >
                  <ShoppingBag className="h-3.5 w-3.5" aria-hidden="true" />
                  Open Cart
                </button>
                {onNavigateTab ? (
                  <button
                    type="button"
                    onClick={() => onNavigateTab("orders")}
                    className="inline-flex items-center gap-1 rounded-lg bg-white px-2.5 py-1 font-semibold text-amber-950 ring-1 ring-amber-300 hover:bg-amber-100"
                  >
                    <Package className="h-3.5 w-3.5" aria-hidden="true" />
                    View Orders
                  </button>
                ) : null}
              </div>
            </div>
          ) : null}

          {chatError && !llmUnconfigured ? (
            <ErrorBanner code={chatError.code} message={chatError.message} />
          ) : null}

          {loadingConversation ? (
            <LoadingSpinner label="Loading conversation..." />
          ) : messages.length === 0 ? (
            <div className="flex h-full flex-col items-center justify-center rounded-2xl border border-dashed border-stone-200 bg-stone-50/70 p-8 text-center">
              <div className="mb-3 flex h-11 w-11 items-center justify-center rounded-full bg-brand-50 text-brand-600">
                <MessageSquare className="h-5 w-5" aria-hidden="true" />
              </div>
              <h3 className="text-sm font-bold text-stone-900">Ask Twiggy Genie</h3>
              <p className="mt-1 max-w-md text-xs text-stone-600">
                Search safe restaurants, inspect menus, preview orders, or track deliveries.
                Recommendations never mutate your cart automatically, and placing or cancelling
                orders always requires explicit approval.
              </p>
            </div>
          ) : (
            messages.map((msg) => <MessageBubble key={msg.id} message={msg} />)
          )}

          {isSending ? (
            <div className="flex items-center gap-2 text-xs text-stone-500">
              <Bot className="h-4 w-4 animate-pulse text-brand-600" aria-hidden="true" />
              <span>Genie is processing your turn over MCP...</span>
            </div>
          ) : null}
        </div>

        {blockedCartRetryText ? (
          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-amber-200 bg-amber-50 px-5 py-2.5 text-xs text-amber-950">
            <span className="inline-flex items-center gap-1.5">
              <ShieldAlert className="h-4 w-4 text-amber-700" aria-hidden="true" />
              Cart addition required explicit user consent.
            </span>
            <button
              type="button"
              disabled={isSending}
              onClick={() =>
                void dispatchChat({
                  messageText: blockedCartRetryText,
                  cartConsent: true,
                })
              }
              className="rounded-lg bg-amber-700 px-3 py-1 font-semibold text-white hover:bg-amber-800 disabled:opacity-50"
            >
              Approve &amp; Retry Cart Addition
            </button>
          </div>
        ) : null}

        {showChatConfirmBar && pendingConfirmationMeta ? (
          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-emerald-200 bg-emerald-50 px-5 py-2.5 text-xs text-emerald-950">
            <span className="inline-flex items-center gap-1.5 font-medium">
              <ShieldCheck className="h-4 w-4 text-emerald-700" aria-hidden="true" />
              Pending order quote: <strong>INR {pendingConfirmationMeta.quotedTotal}</strong>
              {pendingConfirmationMeta.requiresReconfirmation
                ? " (requires two explicit confirmations)"
                : ""}
            </span>
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={openConfirmationModal}
                className="rounded-lg border border-emerald-300 bg-white px-2.5 py-1 font-semibold text-emerald-900 hover:bg-emerald-100"
              >
                Review in Modal
              </button>
              {!pendingConfirmationMeta.userConfirmed ? (
                <button
                  type="button"
                  disabled={isSending}
                  onClick={() =>
                    void dispatchChat({
                      messageText: "I explicitly confirm and approve placing this order.",
                      approvalAction: "confirm",
                    })
                  }
                  className="rounded-lg bg-emerald-700 px-3 py-1 font-semibold text-white hover:bg-emerald-800 disabled:opacity-50"
                >
                  Confirm Order (Chat)
                </button>
              ) : null}
              {chatNeedsReconfirm ? (
                <button
                  type="button"
                  disabled={isSending}
                  onClick={() =>
                    void dispatchChat({
                      messageText:
                        "I explicitly reconfirm placing this high-value order above INR 2,000.",
                      approvalAction: "reconfirm",
                    })
                  }
                  className="rounded-lg bg-amber-600 px-3 py-1 font-semibold text-white hover:bg-amber-700 disabled:opacity-50"
                >
                  Reconfirm High-Value Order
                </button>
              ) : null}
            </div>
          </div>
        ) : null}

        <form onSubmit={handleSubmit} className="space-y-2 border-t border-stone-200 px-5 py-3.5">
          <label className="inline-flex items-center gap-2 text-xs text-stone-700">
            <input
              type="checkbox"
              checked={explicitCartConsent}
              onChange={(e) => setExplicitCartConsent(e.target.checked)}
              disabled={isSending}
            />
            Approve adding requested item(s) to cart for this message
          </label>
          <div className="flex items-center gap-2">
            <input
              type="text"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              disabled={isSending}
              maxLength={2000}
              placeholder="Ask for restaurants, menus, cart actions, or order status..."
              aria-label="Chat message"
              className="flex-1 rounded-xl border border-stone-300 px-3.5 py-2 text-sm focus:border-brand-500 focus:outline-none disabled:bg-stone-50"
            />
            <button
              type="submit"
              disabled={isSending || !input.trim()}
              className="inline-flex items-center gap-1.5 rounded-xl bg-brand-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-brand-700 disabled:opacity-50"
            >
              <Send className="h-4 w-4" aria-hidden="true" />
              {isSending ? "Sending..." : "Send"}
            </button>
          </div>
        </form>
      </section>

      {showCancelDialog ? (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-stone-900/50 p-4 backdrop-blur-[1px]">
          <div
            role="dialog"
            aria-modal="true"
            aria-label="Approve Order Cancellation via Chat"
            className="w-full max-w-md space-y-4 rounded-2xl bg-white p-5 shadow-2xl"
          >
            <div className="flex items-start gap-2.5">
              <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-red-600" aria-hidden="true" />
              <div>
                <h3 className="text-base font-bold text-stone-900">
                  Explicit Cancellation Approval
                </h3>
                <p className="mt-1 text-xs text-stone-600">
                  Approving sends a chat cancellation turn with{" "}
                  <code className="font-mono">approval_action: &quot;cancel&quot;</code>. No refund
                  processor is implemented.
                </p>
              </div>
            </div>
            <label className="block text-xs">
              <span className="mb-1 block font-medium text-stone-700">
                Cancellation instruction (include order ID if known)
              </span>
              <input
                type="text"
                value={cancelMessage}
                onChange={(e) => setCancelMessage(e.target.value)}
                placeholder="Cancel order ORD-..."
                className="w-full rounded-lg border border-stone-300 px-3 py-1.5 text-sm"
              />
            </label>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setShowCancelDialog(false)}
                className="rounded-lg border border-stone-300 bg-white px-3.5 py-2 text-xs font-medium text-stone-700"
              >
                Keep Order
              </button>
              <button
                type="button"
                onClick={handleCancelViaChat}
                className="rounded-lg bg-red-600 px-4 py-2 text-xs font-semibold text-white hover:bg-red-700"
              >
                Approve &amp; Cancel
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
