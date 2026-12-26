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
      className="flex flex-col rounded-2xl border border-stone-200 bg-white p-4 shadow-xs lg:h-[calc(100vh-12rem)]"
    >
      <div className="mb-3 flex items-center justify-between gap-2">
        <h3 className="text-sm font-bold text-stone-900">Conversations</h3>
        <button
          type="button"
          onClick={onNewChat}
          className="inline-flex items-center gap-1 rounded-lg bg-brand-600 px-2.5 py-1.5 text-xs font-semibold text-white hover:bg-brand-700"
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

      <div className="flex-1 overflow-y-auto">
        {loading ? (
          <LoadingSpinner label="Loading conversations..." />
        ) : !conversations || conversations.items.length === 0 ? (
          <div className="rounded-xl border border-dashed border-stone-200 p-4 text-center text-xs text-stone-500">
            <MessageSquare className="mx-auto mb-1.5 h-5 w-5 text-stone-400" aria-hidden="true" />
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
                    className={`w-full rounded-xl border px-3 py-2.5 text-left transition ${
                      active
                        ? "border-brand-300 bg-brand-50 text-brand-900"
                        : "border-transparent bg-stone-50 text-stone-800 hover:border-stone-200 hover:bg-stone-100"
                    }`}
                  >
                    <p className="truncate text-xs font-semibold">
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
        <div className="mt-3 flex items-center justify-between border-t border-stone-100 pt-2">
          <button
            type="button"
            disabled={offset === 0}
            onClick={onPrevPage}
            className="rounded border border-stone-300 px-2 py-1 text-[11px] font-medium text-stone-700 disabled:opacity-40"
          >
            Previous
          </button>
          <span className="text-[11px] text-stone-500">
            {offset + 1}–{Math.min(offset + pageSize, conversations.total)}
          </span>
          <button
            type="button"
            disabled={!hasMore}
            onClick={onNextPage}
            className="rounded border border-stone-300 px-2 py-1 text-[11px] font-medium text-stone-700 disabled:opacity-40"
          >
            Next
          </button>
        </div>
      ) : null}
    </aside>
  );
}
