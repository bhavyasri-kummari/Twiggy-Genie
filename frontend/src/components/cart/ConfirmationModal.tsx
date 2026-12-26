import { useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Info,
  ShieldAlert,
  ShieldCheck,
  X,
} from "lucide-react";
import { ApiError } from "../../api/client";
import { confirmOrder, placeOrder } from "../../api/orders";
import type { OrderResponse } from "../../api/types";
import { useAuth } from "../../state/AuthContext";
import { useCart } from "../../state/CartContext";
import { ErrorBanner, SafetyBadge } from "../common/UI";

const TERMINAL_INVALIDATION_CODES = new Set([
  "CONFIRMATION_EXPIRED",
  "CONFIRMATION_INVALID",
  "CONFIRMATION_INVALIDATED",
  "CONFIRMATION_ALREADY_USED",
  "CART_CHANGED",
  "QUOTE_CHANGED",
  "ADDRESS_CHANGED",
]);

function formatTimestamp(iso: string): string {
  const parsed = Date.parse(iso);
  if (Number.isNaN(parsed)) return iso;
  return new Date(parsed).toLocaleString();
}

export function ConfirmationModal({
  onOrderPlaced,
}: {
  onOrderPlaced?: (order: OrderResponse) => void;
}) {
  const { token } = useAuth();
  const {
    rawConfirmationId,
    pendingConfirmationMeta,
    isConfirmationModalOpen,
    applyConfirmationUpdate,
    clearPendingConfirmation,
    refreshCart,
  } = useCart();

  const [submitting, setSubmitting] = useState(false);
  const [modalError, setModalError] = useState<ApiError | null>(null);
  const [expiredLocally, setExpiredLocally] = useState(false);

  useEffect(() => {
    setModalError(null);
    if (!pendingConfirmationMeta) {
      setExpiredLocally(false);
      return;
    }
    const checkExpiry = () => {
      const expMs = Date.parse(pendingConfirmationMeta.expiresAt);
      setExpiredLocally(!Number.isNaN(expMs) && expMs <= Date.now());
    };
    checkExpiry();
    const timer = window.setInterval(checkExpiry, 1000);
    return () => window.clearInterval(timer);
  }, [pendingConfirmationMeta]);

  if (!isConfirmationModalOpen || !pendingConfirmationMeta) return null;

  const { preview } = pendingConfirmationMeta;
  const hasRawId = Boolean(rawConfirmationId);
  const isBlocked = expiredLocally || !hasRawId;
  const needsInitialConfirm = !pendingConfirmationMeta.userConfirmed;
  const needsReconfirm =
    pendingConfirmationMeta.userConfirmed &&
    pendingConfirmationMeta.requiresReconfirmation &&
    !pendingConfirmationMeta.userReconfirmed;
  const canPlace = pendingConfirmationMeta.readyToPlace && !isBlocked;

  const handleConfirmStep = async (reconfirm: boolean) => {
    if (!token || !rawConfirmationId || isBlocked) return;
    setSubmitting(true);
    setModalError(null);
    try {
      const resp = await confirmOrder(token, {
        confirmation_id: rawConfirmationId,
        reconfirm,
      });
      applyConfirmationUpdate(resp);
    } catch (err) {
      const apiErr =
        err instanceof ApiError
          ? err
          : new ApiError("ORDER_CONFIRM_ERROR", "Unable to confirm order.", 500);
      setModalError(apiErr);
      if (TERMINAL_INVALIDATION_CODES.has(apiErr.code)) {
        setExpiredLocally(true);
      }
    } finally {
      setSubmitting(false);
    }
  };

  const handlePlaceOrder = async () => {
    if (!token || !rawConfirmationId || !canPlace) return;
    setSubmitting(true);
    setModalError(null);
    try {
      const order = await placeOrder(token, {
        confirmation_id: rawConfirmationId,
        idempotency_key: pendingConfirmationMeta.idempotencyKey,
      });
      clearPendingConfirmation();
      await refreshCart();
      onOrderPlaced?.(order);
    } catch (err) {
      const apiErr =
        err instanceof ApiError
          ? err
          : new ApiError("ORDER_PLACE_ERROR", "Unable to place order.", 500);
      setModalError(apiErr);
      if (TERMINAL_INVALIDATION_CODES.has(apiErr.code)) {
        setExpiredLocally(true);
      }
    } finally {
      setSubmitting(false);
    }
  };

  const handleCancelAndClear = () => {
    setModalError(null);
    clearPendingConfirmation();
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-stone-950/55 p-4 backdrop-blur-xs">
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Order Confirmation"
        className="animate-pop-in flex max-h-[90vh] w-full max-w-lg flex-col overflow-hidden rounded-3xl bg-white shadow-2xl"
      >
        <div className="flex items-center justify-between border-b border-stone-200 bg-gradient-to-r from-orange-50/70 via-white to-amber-50/50 px-6 py-4">
          <div className="flex items-center gap-2.5">
            <span className="btn-brand flex h-9 w-9 items-center justify-center rounded-xl text-white">
              <ShieldCheck className="h-4 w-4" aria-hidden="true" />
            </span>
            <h2 className="text-base font-extrabold text-stone-900">Review &amp; Confirm Order</h2>
          </div>
          <button
            type="button"
            aria-label="Cancel and close confirmation"
            onClick={handleCancelAndClear}
            className="rounded-xl p-1.5 text-stone-500 hover:bg-stone-100 hover:text-stone-900"
          >
            <X className="h-5 w-5" aria-hidden="true" />
          </button>
        </div>

        <div className="thin-scroll flex-1 space-y-4 overflow-y-auto px-6 py-5 text-xs">
          {modalError ? <ErrorBanner code={modalError.code} message={modalError.message} /> : null}

          {expiredLocally ? (
            <div
              role="alert"
              className="flex items-start gap-2 rounded-2xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-rose-900"
            >
              <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" aria-hidden="true" />
              <span>
                This confirmation is no longer valid or has expired. Close this dialog and generate
                a fresh order preview from your cart.
              </span>
            </div>
          ) : null}

          {preview ? (
            <>
              <div className="rounded-2xl border border-stone-200 bg-stone-50/90 p-4">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <p className="text-sm font-extrabold text-stone-900">
                      {preview.restaurant.name}
                    </p>
                    <p className="text-stone-600">
                      {preview.restaurant.cuisine} · {preview.restaurant.city}
                    </p>
                  </div>
                  <SafetyBadge status={preview.safety_status} />
                </div>
                <p className="mt-2.5 text-stone-600">
                  Deliver to: <strong>{preview.delivery_address.label}</strong> —{" "}
                  {preview.delivery_address.address_line}, {preview.delivery_address.city}
                </p>
                <div className="mt-2 flex flex-wrap items-center gap-3 text-stone-600">
                  <span className="inline-flex items-center gap-1 font-medium">
                    <Clock className="h-3.5 w-3.5 text-brand-500" aria-hidden="true" />
                    ETA ~{preview.eta_minutes} min ({preview.prep_minutes}m prep +{" "}
                    {preview.travel_minutes}m travel)
                  </span>
                  <span>Expires: {formatTimestamp(pendingConfirmationMeta.expiresAt)}</span>
                </div>
              </div>

              <div className="overflow-hidden rounded-2xl border border-stone-200">
                <div className="border-b border-stone-100 bg-stone-50/60 px-4 py-2.5 font-bold text-stone-800">
                  Order Items
                </div>
                <ul className="divide-y divide-stone-100">
                  {preview.items.map((item) => (
                    <li
                      key={item.dish_id}
                      className="flex items-center justify-between px-4 py-2.5"
                    >
                      <div>
                        <p className="font-semibold text-stone-900">
                          {item.quantity} × {item.name}
                        </p>
                        <p className="text-[11px] text-stone-500">INR {item.unit_price} each</p>
                      </div>
                      <span className="font-bold text-stone-900">INR {item.line_subtotal}</span>
                    </li>
                  ))}
                </ul>
                <div className="space-y-1.5 border-t border-stone-200 bg-stone-50 px-4 py-3.5">
                  <div className="flex justify-between text-stone-600">
                    <span>Subtotal</span>
                    <span className="font-medium text-stone-900">INR {preview.subtotal}</span>
                  </div>
                  <div className="flex justify-between text-stone-600">
                    <span>Delivery fee</span>
                    <span className="font-medium text-stone-900">INR {preview.delivery_fee}</span>
                  </div>
                  <div className="flex justify-between text-stone-600">
                    <span>Tax ({preview.tax_rate_percent}%)</span>
                    <span className="font-medium text-stone-900">INR {preview.tax}</span>
                  </div>
                  <div className="flex justify-between border-t border-stone-200 pt-2 text-sm font-extrabold text-stone-900">
                    <span>Quoted Total</span>
                    <span className="text-brand-700">INR {pendingConfirmationMeta.quotedTotal}</span>
                  </div>
                </div>
              </div>
            </>
          ) : (
            <div className="space-y-2 rounded-2xl border border-stone-200 bg-stone-50 p-4">
              <div className="flex items-center justify-between gap-2">
                <p className="text-sm font-extrabold text-stone-900">
                  Chat-Initiated Order Preview
                </p>
                <span className="rounded-full bg-brand-50 px-2.5 py-0.5 text-[11px] font-bold text-brand-700 ring-1 ring-brand-200">
                  Via Genie Chat
                </span>
              </div>
              <p className="text-stone-700">
                Quoted Total:{" "}
                <strong className="text-sm text-brand-700">
                  INR {pendingConfirmationMeta.quotedTotal}
                </strong>
              </p>
              <p className="inline-flex items-center gap-1 text-stone-600">
                <Clock className="h-3.5 w-3.5 text-stone-400" aria-hidden="true" />
                Expires: {formatTimestamp(pendingConfirmationMeta.expiresAt)}
              </p>
              {pendingConfirmationMeta.confirmationHashPrefix ? (
                <p className="font-mono text-[11px] text-stone-500">
                  Ref hash: {pendingConfirmationMeta.confirmationHashPrefix}
                </p>
              ) : null}
              {pendingConfirmationMeta.budgetExceeded ? (
                <p className="font-medium text-amber-800">
                  Warning: This quoted total exceeds your configured budget.
                </p>
              ) : null}
            </div>
          )}

          {pendingConfirmationMeta.requiresReconfirmation ? (
            <div className="flex items-start gap-2 rounded-2xl border border-amber-300 bg-amber-50 px-4 py-3 text-amber-950">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" aria-hidden="true" />
              <span>
                <strong>High-value order protection:</strong> This total exceeds INR{" "}
                {pendingConfirmationMeta.reconfirmationThresholdInr}. Two separate, explicit
                confirmations are required before the order can be placed.
              </span>
            </div>
          ) : null}

          {preview && preview.safety_warnings.length > 0 ? (
            <div className="space-y-1 rounded-2xl border border-amber-200 bg-amber-50 px-4 py-3 text-amber-900">
              {preview.safety_warnings.map((w) => (
                <p key={w} className="flex items-start gap-1.5">
                  <AlertTriangle
                    className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-700"
                    aria-hidden="true"
                  />
                  <span>{w}</span>
                </p>
              ))}
            </div>
          ) : null}

          {preview && preview.allergen_notice ? (
            <p className="flex items-start gap-1.5 rounded-2xl border border-sky-200/80 bg-sky-50/80 px-3.5 py-2.5 text-[11px] text-sky-900">
              <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-sky-600" aria-hidden="true" />
              <span>{preview.allergen_notice}</span>
            </p>
          ) : null}

          <div className="space-y-2 rounded-2xl border border-stone-200 bg-white p-4">
            <p className="font-bold text-stone-800">Confirmation Progress</p>
            <p className="flex items-center gap-2 text-stone-700">
              <CheckCircle2
                className={`h-4 w-4 ${pendingConfirmationMeta.userConfirmed ? "text-emerald-600" : "text-stone-300"}`}
                aria-hidden="true"
              />
              Step 1: Initial explicit confirmation
            </p>
            {pendingConfirmationMeta.requiresReconfirmation ? (
              <p className="flex items-center gap-2 text-stone-700">
                <CheckCircle2
                  className={`h-4 w-4 ${pendingConfirmationMeta.userReconfirmed ? "text-emerald-600" : "text-stone-300"}`}
                  aria-hidden="true"
                />
                Step 2: Separate reconfirmation (total &gt; INR{" "}
                {pendingConfirmationMeta.reconfirmationThresholdInr})
              </p>
            ) : null}
            <p className="flex items-center gap-2 text-stone-700">
              <CheckCircle2
                className={`h-4 w-4 ${pendingConfirmationMeta.readyToPlace ? "text-emerald-600" : "text-stone-300"}`}
                aria-hidden="true"
              />
              Final step: Place order atomically
            </p>
            {pendingConfirmationMeta.statusMessage ? (
              <p className="pt-1 font-semibold text-emerald-800">
                {pendingConfirmationMeta.statusMessage}
              </p>
            ) : null}
          </div>

          <p className="text-[11px] text-stone-500">
            Security note: The server-issued single-use confirmation token is held solely in
            volatile memory for this session and is never stored or logged.
          </p>
        </div>

        <div className="flex flex-wrap items-center justify-end gap-2 border-t border-stone-200 bg-stone-50/70 px-6 py-4">
          <button
            type="button"
            disabled={submitting}
            onClick={handleCancelAndClear}
            className="rounded-xl border border-stone-300 bg-white px-4 py-2 text-xs font-semibold text-stone-700 hover:bg-stone-50 disabled:opacity-50"
          >
            {expiredLocally ? "Close & Re-Preview" : "Cancel"}
          </button>

          {!expiredLocally && needsInitialConfirm ? (
            <button
              type="button"
              disabled={submitting || isBlocked}
              onClick={() => void handleConfirmStep(false)}
              className="btn-brand rounded-xl px-5 py-2 text-xs font-bold text-white transition disabled:opacity-50"
            >
              {submitting ? "Confirming..." : "Confirm Order"}
            </button>
          ) : null}

          {!expiredLocally && needsReconfirm ? (
            <button
              type="button"
              disabled={submitting || isBlocked}
              onClick={() => void handleConfirmStep(true)}
              className="rounded-xl bg-amber-600 px-5 py-2 text-xs font-bold text-white shadow-sm transition hover:bg-amber-700 disabled:opacity-50"
            >
              {submitting
                ? "Reconfirming..."
                : `Reconfirm Order (INR ${pendingConfirmationMeta.quotedTotal})`}
            </button>
          ) : null}

          {!expiredLocally && canPlace ? (
            <button
              type="button"
              disabled={submitting}
              onClick={() => void handlePlaceOrder()}
              className="rounded-xl bg-emerald-600 px-5 py-2 text-xs font-bold text-white shadow-sm transition hover:bg-emerald-700 disabled:opacity-50"
            >
              {submitting
                ? "Placing Order..."
                : `Place Order (INR ${pendingConfirmationMeta.quotedTotal})`}
            </button>
          ) : null}
        </div>
      </div>
    </div>
  );
}
