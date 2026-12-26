import type { ReactNode } from "react";
import { AlertTriangle, CheckCircle2, Loader2, ShieldAlert, XCircle } from "lucide-react";
import type { SafetyStatus } from "../../api/types";

export function SafetyBadge({ status, label }: { status: SafetyStatus; label?: string }) {
  if (status === "safe") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-700 ring-1 ring-emerald-200/80">
        <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
        {label ?? "Profile Safe"}
      </span>
    );
  }
  if (status === "unverified") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 px-2.5 py-0.5 text-[11px] font-semibold text-amber-800 ring-1 ring-amber-200/80">
        <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
        {label ?? "Unverified"}
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-full bg-rose-50 px-2.5 py-0.5 text-[11px] font-semibold text-rose-700 ring-1 ring-rose-200/80">
      <ShieldAlert className="h-3.5 w-3.5" aria-hidden="true" />
      {label ?? "Unsafe"}
    </span>
  );
}

export function ErrorBanner({
  code,
  message,
  onDismiss,
}: {
  code?: string;
  message: string;
  onDismiss?: () => void;
}) {
  return (
    <div
      role="alert"
      className="animate-fade-up flex items-start justify-between gap-3 rounded-2xl border border-rose-200 bg-rose-50/95 px-4 py-3 text-sm text-rose-900 shadow-xs"
    >
      <div className="flex items-start gap-2.5">
        <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" aria-hidden="true" />
        <div>
          {code ? (
            <p className="font-mono text-[11px] font-bold tracking-wide text-rose-700">{code}</p>
          ) : null}
          <p className="leading-snug">{message}</p>
        </div>
      </div>
      {onDismiss ? (
        <button
          type="button"
          onClick={onDismiss}
          className="rounded-lg px-2 py-0.5 text-xs font-semibold text-rose-700 transition hover:bg-rose-100 hover:text-rose-900"
        >
          Dismiss
        </button>
      ) : null}
    </div>
  );
}

export function LoadingSpinner({ label = "Loading..." }: { label?: string }) {
  return (
    <div className="flex flex-col items-center justify-center gap-3 py-12 text-sm text-stone-600">
      <div className="flex h-11 w-11 items-center justify-center rounded-2xl bg-brand-50 ring-1 ring-brand-200/80">
        <Loader2 className="h-5 w-5 animate-spin text-brand-600" aria-hidden="true" />
      </div>
      <span className="font-medium text-stone-600">{label}</span>
    </div>
  );
}

export function EmptyState({
  icon,
  title,
  description,
  action,
}: {
  icon: ReactNode;
  title: string;
  description: string;
  action?: ReactNode;
}) {
  return (
    <div className="animate-fade-up flex flex-col items-center justify-center rounded-3xl border border-dashed border-stone-300/90 bg-white/80 px-6 py-14 text-center shadow-xs">
      <div className="mb-3.5 flex h-14 w-14 items-center justify-center rounded-2xl bg-gradient-to-br from-brand-50 to-amber-50 text-brand-600 ring-1 ring-brand-200/70">
        {icon}
      </div>
      <h3 className="text-base font-bold text-stone-900">{title}</h3>
      <p className="mt-1.5 max-w-md text-sm leading-relaxed text-stone-600">{description}</p>
      {action ? <div className="mt-5">{action}</div> : null}
    </div>
  );
}
