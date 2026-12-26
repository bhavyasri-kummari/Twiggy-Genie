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
      <div className="animate-fade-up rounded-2xl border border-amber-200 bg-amber-50/75 px-4 py-3 text-xs text-amber-950">
        <div className="mb-1.5 flex items-center justify-between gap-2">
          <span className="inline-flex items-center gap-1.5 font-bold">
            <ShieldAlert className="h-3.5 w-3.5 text-amber-700" aria-hidden="true" />
            Untrusted historical tool record (data only)
          </span>
          <span className="text-[11px] text-amber-800">{formatMessageTime(message.createdAt)}</span>
        </div>
        <pre className="thin-scroll max-h-40 overflow-auto rounded-xl bg-white/85 p-2.5 font-mono text-[11px] whitespace-pre-wrap break-words text-stone-700 ring-1 ring-amber-200/60">
          {scrubDisplaySecrets(message.rawToolPayload ?? message.text)}
        </pre>
      </div>
    );
  }

  const isUser = message.role === "user";

  return (
    <div className={`animate-fade-up flex items-end gap-2.5 ${isUser ? "justify-end" : "justify-start"}`}>
      {!isUser ? (
        <div className="btn-brand flex h-8 w-8 shrink-0 items-center justify-center rounded-xl text-white">
          <Bot className="h-4 w-4" aria-hidden="true" />
        </div>
      ) : null}

      <div
        className={`max-w-[85%] rounded-2xl px-4 py-3 shadow-xs sm:max-w-[80%] ${
          isUser
            ? "rounded-br-md bg-gradient-to-br from-brand-500 to-brand-700 text-white"
            : "rounded-bl-md border border-stone-200/90 bg-white text-stone-900"
        }`}
      >
        <div
          className={`mb-1.5 flex items-center gap-2 text-[11px] ${
            isUser ? "text-white/85" : "text-stone-500"
          }`}
        >
          <span className="font-bold">{isUser ? "You" : "Twiggy Genie"}</span>
          {message.approvalAction ? (
            <span
              className={`rounded-full px-2 py-0.5 text-[10px] font-bold uppercase ${
                isUser ? "bg-white/20 text-white" : "bg-stone-100 text-stone-700"
              }`}
            >
              Approval: {message.approvalAction}
            </span>
          ) : null}
          <span className="ml-auto opacity-80">{formatMessageTime(message.createdAt)}</span>
        </div>

        {isUser ? (
          <p className="text-sm leading-relaxed whitespace-pre-wrap break-words">
            {scrubDisplaySecrets(message.text)}
          </p>
        ) : (
          <SafeMarkdown text={message.text} />
        )}

        {message.haltedReason ? (
          <p className="mt-2.5 rounded-xl border border-rose-200 bg-rose-50 px-3 py-1.5 text-[11px] font-semibold text-rose-800">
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
          <p className="mt-2 text-[10px] font-medium text-stone-400">
            {message.provider}
            {message.model ? ` · ${message.model}` : ""}
          </p>
        ) : null}
      </div>

      {isUser ? (
        <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-stone-200 text-stone-700">
          <User className="h-4 w-4" aria-hidden="true" />
        </div>
      ) : null}
    </div>
  );
}
