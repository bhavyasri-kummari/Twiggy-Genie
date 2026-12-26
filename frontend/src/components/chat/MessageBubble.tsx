import { Bot, ShieldAlert, User } from "lucide-react";
import type { ChatToolTraceItem } from "../../api/types";
import { SafeMarkdown, scrubDisplaySecrets } from "./sanitize";
import { ToolTracePanel } from "./ToolTracePanel";

export interface DisplayMessage {
  id: string;
  role: "user" | "assistant" | "tool";
  text: string;
  createdAt: string;
  approvalAction?: string | null;
  toolTrace?: ChatToolTraceItem[];
  safetyNotices?: string[];
  untrustedSourcesSeen?: string[];
  provider?: string;
  model?: string;
  haltedReason?: string | null;
  rawToolPayload?: string | null;
}

function formatMessageTime(iso: string): string {
  const parsed = Date.parse(iso);
  if (Number.isNaN(parsed)) return iso;
  return new Date(parsed).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

export function MessageBubble({ message }: { message: DisplayMessage }) {
  if (message.role === "tool") {
    return (
      <div className="rounded-xl border border-amber-200 bg-amber-50/70 px-3.5 py-2.5 text-xs text-amber-950">
        <div className="mb-1 flex items-center justify-between gap-2">
          <span className="inline-flex items-center gap-1 font-semibold">
            <ShieldAlert className="h-3.5 w-3.5 text-amber-700" aria-hidden="true" />
            Untrusted historical tool record (data only)
          </span>
          <span className="text-[11px] text-amber-800">{formatMessageTime(message.createdAt)}</span>
        </div>
        <pre className="max-h-40 overflow-auto rounded bg-white/80 p-2 font-mono text-[11px] whitespace-pre-wrap break-words text-stone-700">
          {scrubDisplaySecrets(message.rawToolPayload ?? message.text)}
        </pre>
      </div>
    );
  }

  const isUser = message.role === "user";

  return (
    <div className={`flex ${isUser ? "justify-end" : "justify-start"}`}>
      <div
        className={`max-w-[88%] rounded-2xl px-4 py-3 shadow-xs ${
          isUser
            ? "bg-brand-600 text-white"
            : "border border-stone-200 bg-white text-stone-900"
        }`}
      >
        <div
          className={`mb-1.5 flex items-center gap-2 text-[11px] ${
            isUser ? "text-white/85" : "text-stone-500"
          }`}
        >
          {isUser ? (
            <User className="h-3.5 w-3.5" aria-hidden="true" />
          ) : (
            <Bot className="h-3.5 w-3.5 text-brand-600" aria-hidden="true" />
          )}
          <span className="font-semibold">{isUser ? "You" : "Twiggy Genie"}</span>
          {message.approvalAction ? (
            <span
              className={`rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase ${
                isUser ? "bg-white/20 text-white" : "bg-stone-100 text-stone-700"
              }`}
            >
              Approval: {message.approvalAction}
            </span>
          ) : null}
          <span className="ml-auto">{formatMessageTime(message.createdAt)}</span>
        </div>

        {isUser ? (
          <p className="text-sm leading-relaxed whitespace-pre-wrap break-words">
            {scrubDisplaySecrets(message.text)}
          </p>
        ) : (
          <SafeMarkdown text={message.text} />
        )}

        {message.haltedReason ? (
          <p className="mt-2 rounded-lg bg-red-50 px-2.5 py-1 text-[11px] font-medium text-red-800">
            Turn halted: {scrubDisplaySecrets(message.haltedReason)}
          </p>
        ) : null}

        {!isUser ? (
          <ToolTracePanel
            toolTrace={message.toolTrace ?? []}
            safetyNotices={message.safetyNotices}
            untrustedSourcesSeen={message.untrustedSourcesSeen}
          />
        ) : null}

        {!isUser && message.provider ? (
          <p className="mt-2 text-[10px] text-stone-400">
            {message.provider}
            {message.model ? ` · ${message.model}` : ""}
          </p>
        ) : null}
      </div>
    </div>
  );
}
