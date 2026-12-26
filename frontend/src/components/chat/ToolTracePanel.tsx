import { AlertTriangle, CheckCircle2, ShieldAlert, Wrench, XCircle } from "lucide-react";
import type { ChatToolTraceItem } from "../../api/types";
import { scrubDisplaySecrets } from "./sanitize";

export function ToolTracePanel({
  toolTrace,
  untrustedSourcesSeen,
  safetyNotices,
}: {
  toolTrace: ChatToolTraceItem[];
  untrustedSourcesSeen?: string[];
  safetyNotices?: string[];
}) {
  const hasTrace = toolTrace.length > 0;
  const hasUntrusted = Boolean(untrustedSourcesSeen && untrustedSourcesSeen.length > 0);
  const hasNotices = Boolean(safetyNotices && safetyNotices.length > 0);

  if (!hasTrace && !hasUntrusted && !hasNotices) return null;

  return (
    <div className="mt-2.5 space-y-2 rounded-xl border border-stone-200 bg-stone-50 p-3 text-xs">
      {hasNotices ? (
        <div className="space-y-1 rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-2 text-amber-900">
          {safetyNotices!.map((notice, idx) => (
            <p key={`${idx}-${notice}`} className="flex items-start gap-1.5">
              <AlertTriangle
                className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-700"
                aria-hidden="true"
              />
              <span>{scrubDisplaySecrets(notice)}</span>
            </p>
          ))}
        </div>
      ) : null}

      {hasTrace ? (
        <div>
          <p className="mb-1.5 flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wide text-stone-600">
            <Wrench className="h-3.5 w-3.5" aria-hidden="true" />
            MCP Tool Execution Trace ({toolTrace.length})
          </p>
          <ul className="space-y-1.5">
            {toolTrace.map((entry) => {
              const statusClass = entry.blocked_by_gate
                ? "bg-amber-50 text-amber-800 ring-amber-200"
                : entry.is_error
                  ? "bg-red-50 text-red-700 ring-red-200"
                  : "bg-emerald-50 text-emerald-700 ring-emerald-200";
              const statusLabel = entry.blocked_by_gate
                ? "Blocked by gate"
                : entry.is_error
                  ? "Error"
                  : "OK";
              return (
                <li
                  key={entry.tool_call_id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-stone-200 bg-white px-2.5 py-1.5"
                >
                  <div className="flex flex-wrap items-center gap-2">
                    {entry.blocked_by_gate ? (
                      <ShieldAlert className="h-3.5 w-3.5 text-amber-600" aria-hidden="true" />
                    ) : entry.is_error ? (
                      <XCircle className="h-3.5 w-3.5 text-red-600" aria-hidden="true" />
                    ) : (
                      <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" aria-hidden="true" />
                    )}
                    <code className="font-mono text-xs font-semibold text-stone-900">
                      {scrubDisplaySecrets(entry.name)}
                    </code>
                    {entry.untrusted_data ? (
                      <span className="rounded bg-stone-100 px-1.5 py-0.5 text-[10px] font-medium text-stone-600">
                        Untrusted data
                      </span>
                    ) : null}
                  </div>
                  <div className="flex items-center gap-1.5">
                    {entry.error_code ? (
                      <span className="font-mono text-[10px] text-red-700">
                        {scrubDisplaySecrets(entry.error_code)}
                      </span>
                    ) : null}
                    {entry.status_code !== null ? (
                      <span className="font-mono text-[10px] text-stone-500">
                        HTTP {entry.status_code}
                      </span>
                    ) : null}
                    <span
                      className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ring-1 ${statusClass}`}
                    >
                      {statusLabel}
                    </span>
                  </div>
                </li>
              );
            })}
          </ul>
        </div>
      ) : null}

      {hasUntrusted ? (
        <p className="flex items-center gap-1.5 text-[11px] text-stone-600">
          <ShieldAlert className="h-3.5 w-3.5 text-amber-600" aria-hidden="true" />
          Untrusted sources treated as data only:{" "}
          <span className="font-mono">{untrustedSourcesSeen!.map(scrubDisplaySecrets).join(", ")}</span>
        </p>
      ) : null}
    </div>
  );
}
