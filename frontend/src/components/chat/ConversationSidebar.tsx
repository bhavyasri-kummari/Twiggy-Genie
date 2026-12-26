import { MessageSquare, Plus } from "lucide-react";
import type { ConversationListResponse } from "../../api/types";
import type { ApiError } from "../../api/client";
import { ErrorBanner, LoadingSpinner } from "../common/UI";
import { scrubDisplaySecrets } from "./sanitize";

function formatShortDate(iso: string): string {
  const parsed = Date.parse(iso);
  if (Number.isNaN(parsed)) return iso;
  return new Date(parsed).toLocaleDateString();
}

export function ConversationSidebar({
  conversations,
  selectedId,
  loading,
  error,
  hasMore,
  offset,
  pageSize,
  onNewChat,
  onSelectConversation,
  onPrevPage,
  onNextPage,
}: {
  conversations: ConversationListResponse | null;
  selectedId: string | null;
  loading: boolean;
  error: ApiError | null;
  hasMore: boolean;
  offset: number;
  pageSize: number;
  onNewChat: () => void;
  onSelectConversation: (conversationId: string) => void;
  onPrevPage: () => void;
  onNextPage: () => void;
}) {
  return (
    <aside
      aria-label="Conversation history"
      className="surface-card flex flex-col rounded-3xl p-4 lg:h-[calc(100vh-11.5rem)]"
    >
      <div className="mb-3.5 flex items-center justify-between gap-2 px-1">
        <h3 className="text-sm font-extrabold text-stone-900">Conversations</h3>
        <button
          type="button"
          onClick={onNewChat}
          className="btn-brand inline-flex items-center gap-1 rounded-xl px-3 py-1.5 text-xs font-bold text-white transition"
        >
          <Plus className="h-3.5 w-3.5" aria-hidden="true" />
          New Chat
        </button>
      </div>

      {error ? (
        <div className="mb-3">
          <ErrorBanner code={error.code} message={error.message} />
        </div>
      ) : null}

      <div className="thin-scroll flex-1 overflow-y-auto pr-0.5">
        {loading ? (
          <LoadingSpinner label="Loading conversations..." />
        ) : !conversations || conversations.items.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-stone-200 bg-stone-50/70 p-5 text-center text-xs text-stone-500">
            <MessageSquare className="mx-auto mb-2 h-5 w-5 text-stone-400" aria-hidden="true" />
            No conversations yet. Start a new chat with Twiggy Genie.
          </div>
        ) : (
          <ul className="space-y-1.5">
            {conversations.items.map((conv) => {
              const active = conv.id === selectedId;
              return (
                <li key={conv.id}>
                  <button
                    type="button"
                    onClick={() => onSelectConversation(conv.id)}
                    className={`w-full rounded-2xl border px-3.5 py-2.5 text-left transition ${
                      active
                        ? "border-brand-300 bg-brand-50/90 text-brand-900 shadow-xs"
                        : "border-transparent bg-stone-50/80 text-stone-800 hover:border-stone-200 hover:bg-white"
                    }`}
                  >
                    <p className="truncate text-xs font-bold">
                      {scrubDisplaySecrets(conv.title)}
                    </p>
                    <p className="mt-0.5 text-[11px] text-stone-500">
                      {conv.message_count} msg(s) · {formatShortDate(conv.created_at)}
                    </p>
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </div>

      {conversations && (offset > 0 || hasMore) ? (
        <div className="mt-3 flex items-center justify-between border-t border-stone-100 pt-2.5">
          <button
            type="button"
            disabled={offset === 0}
            onClick={onPrevPage}
            className="rounded-lg border border-stone-300 bg-white px-2.5 py-1 text-[11px] font-semibold text-stone-700 hover:bg-stone-50 disabled:opacity-40"
          >
            Previous
          </button>
          <span className="text-[11px] font-medium text-stone-500">
            {offset + 1}–{Math.min(offset + pageSize, conversations.total)}
          </span>
          <button
            type="button"
            disabled={!hasMore}
            onClick={onNextPage}
            className="rounded-lg border border-stone-300 bg-white px-2.5 py-1 text-[11px] font-semibold text-stone-700 hover:bg-stone-50 disabled:opacity-40"
          >
            Next
          </button>
        </div>
      ) : null}
    </aside>
  );
}
