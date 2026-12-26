import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Info,
  Package,
  RefreshCw,
  XCircle,
} from "lucide-react";
import { ApiError } from "../../api/client";
import { advanceOrderStatus, cancelOrder, listOrders, trackOrder } from "../../api/orders";
import type { OrderListResponse, OrderResponse, OrderStatus } from "../../api/types";
import { useAuth } from "../../state/AuthContext";
import { EmptyState, ErrorBanner, LoadingSpinner } from "../common/UI";

const PAGE_SIZE = 10;
const CANCELLABLE_STATUSES = new Set<OrderStatus>(["placed", "confirmed"]);
const TRACKING_STEPS: readonly OrderStatus[] = [
  "placed",
  "confirmed",
  "preparing",
  "out_for_delivery",
  "delivered",
];

function statusBadgeClass(status: OrderStatus): string {
  switch (status) {
    case "delivered":
      return "bg-emerald-50 text-emerald-700 ring-emerald-200";
    case "cancelled":
      return "bg-rose-50 text-rose-700 ring-rose-200";
    case "placed":
    case "confirmed":
      return "bg-amber-50 text-amber-800 ring-amber-200";
    default:
      return "bg-sky-50 text-sky-700 ring-sky-200";
  }
}

function statusLabel(status: OrderStatus): string {
  return status.replace(/_/g, " ").replace(/\b\w/g, (ch) => ch.toUpperCase());
}

function formatDateTime(iso: string): string {
  const parsed = Date.parse(iso);
  if (Number.isNaN(parsed)) return iso;
  return new Date(parsed).toLocaleString();
}

export function OrdersView({
  recentlyPlacedOrder,
  onDismissRecentBanner,
}: {
  recentlyPlacedOrder?: OrderResponse | null;
  onDismissRecentBanner?: () => void;
}) {
  const { token } = useAuth();
  const [ordersData, setOrdersData] = useState<OrderListResponse | null>(null);
  const [offset, setOffset] = useState(0);
  const [loadingList, setLoadingList] = useState(true);
  const [listError, setListError] = useState<ApiError | null>(null);

  const [selectedOrder, setSelectedOrder] = useState<OrderResponse | null>(
    recentlyPlacedOrder ?? null,
  );
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [detailError, setDetailError] = useState<ApiError | null>(null);

  const [cancelTargetId, setCancelTargetId] = useState<string | null>(null);
  const [cancelReason, setCancelReason] = useState("");
  const [cancelling, setCancelling] = useState(false);
  const [advancing, setAdvancing] = useState(false);
  const [cancelError, setCancelError] = useState<ApiError | null>(null);

  const loadOrders = useCallback(
    async (signal?: AbortSignal) => {
      if (!token) return;
      setLoadingList(true);
      setListError(null);
      try {
        const resp = await listOrders(token, { limit: PAGE_SIZE, offset }, signal);
        setOrdersData(resp);
      } catch (err) {
        if (err instanceof ApiError && err.code === "REQUEST_ABORTED") return;
        setListError(
          err instanceof ApiError
            ? err
            : new ApiError("ORDERS_FETCH_ERROR", "Unable to load order history.", 500),
        );
      } finally {
        setLoadingList(false);
      }
    },
    [token, offset],
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadOrders(controller.signal);
    return () => controller.abort();
  }, [loadOrders]);

  useEffect(() => {
    if (recentlyPlacedOrder) {
      setSelectedOrder(recentlyPlacedOrder);
    }
  }, [recentlyPlacedOrder]);

  const handleTrackOrder = async (orderId: string) => {
    if (!token) return;
    setLoadingDetail(true);
    setDetailError(null);
    setCancelError(null);
    try {
      const detail = await trackOrder(token, orderId);
      setSelectedOrder(detail);
    } catch (err) {
      setDetailError(
        err instanceof ApiError
          ? err
          : new ApiError("ORDER_TRACK_ERROR", "Unable to load order details.", 500),
      );
    } finally {
      setLoadingDetail(false);
    }
  };

  const handleConfirmCancel = async () => {
    if (!token || !cancelTargetId) return;
    setCancelling(true);
    setCancelError(null);
    try {
      const updated = await cancelOrder(token, cancelTargetId, {
        reason: cancelReason.trim() || null,
      });
      setSelectedOrder(updated);
      setCancelTargetId(null);
      setCancelReason("");
      await loadOrders();
    } catch (err) {
      setCancelError(
        err instanceof ApiError
          ? err
          : new ApiError("ORDER_CANCEL_ERROR", "Unable to cancel order.", 500),
      );
    } finally {
      setCancelling(false);
    }
  };

  const handleAdvanceStatus = async (orderId: string) => {
    if (!token) return;
    setAdvancing(true);
    setDetailError(null);
    try {
      const updated = await advanceOrderStatus(token, orderId);
      setSelectedOrder(updated);
      await loadOrders();
    } catch (err) {
      setDetailError(
        err instanceof ApiError
          ? err
          : new ApiError("ORDER_ADVANCE_ERROR", "Unable to simulate next order status.", 500),
      );
    } finally {
      setAdvancing(false);
    }
  };

  const activeStepIndex = selectedOrder
    ? TRACKING_STEPS.indexOf(selectedOrder.status)
    : -1;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-2xl font-extrabold tracking-tight text-stone-900 sm:text-3xl">
            Your Orders
          </h2>
          <p className="mt-1 text-sm text-stone-600">
            Order history, live backend status tracking, and cancellation for eligible orders.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadOrders()}
          disabled={loadingList}
          className="inline-flex items-center gap-2 rounded-xl border border-stone-200 bg-white px-4 py-2 text-xs font-semibold text-stone-700 shadow-xs transition hover:border-brand-300 hover:bg-brand-50/40 disabled:opacity-50"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loadingList ? "animate-spin" : ""}`} aria-hidden="true" />
          Refresh Orders
        </button>
      </div>

      {recentlyPlacedOrder ? (
        <div
          role="status"
          className="animate-fade-up flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-emerald-200 bg-emerald-50 px-4 py-3.5 text-xs text-emerald-900 shadow-xs"
        >
          <span className="inline-flex items-center gap-2 font-semibold">
            <CheckCircle2 className="h-4 w-4 text-emerald-600" aria-hidden="true" />
            Order placed successfully for{" "}
            <strong className="font-mono">{recentlyPlacedOrder.id}</strong> (INR{" "}
            {recentlyPlacedOrder.total}).
          </span>
          {onDismissRecentBanner ? (
            <button
              type="button"
              onClick={onDismissRecentBanner}
              className="font-bold text-emerald-800 underline"
            >
              Dismiss
            </button>
          ) : null}
        </div>
      ) : null}

      {listError ? <ErrorBanner code={listError.code} message={listError.message} /> : null}

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <section className="space-y-3 lg:col-span-5">
          {loadingList ? (
            <LoadingSpinner label="Loading orders..." />
          ) : !ordersData || ordersData.items.length === 0 ? (
            <EmptyState
              icon={<Package className="h-6 w-6" aria-hidden="true" />}
              title="No orders yet"
              description="Preview and confirm a cart order to track it here."
            />
          ) : (
            <>
              <ul className="space-y-2.5">
                {ordersData.items.map((order) => {
                  const selected = selectedOrder?.id === order.id;
                  return (
                    <li key={order.id}>
                      <button
                        type="button"
                        onClick={() => void handleTrackOrder(order.id)}
                        className={`surface-card w-full rounded-2xl p-4 text-left transition ${
                          selected
                            ? "!border-brand-400 !bg-brand-50/60 ring-2 ring-brand-200/70"
                            : "hover:border-stone-300 hover:bg-white"
                        }`}
                      >
                        <div className="flex items-start justify-between gap-2">
                          <div className="min-w-0">
                            <p className="truncate text-sm font-extrabold text-stone-900">
                              {order.restaurant_name}
                            </p>
                            <p className="font-mono text-[11px] text-stone-500">{order.id}</p>
                          </div>
                          <span
                            className={`shrink-0 rounded-full px-2.5 py-0.5 text-[11px] font-bold ring-1 ${statusBadgeClass(order.status)}`}
                          >
                            {statusLabel(order.status)}
                          </span>
                        </div>
                        <div className="mt-2.5 flex items-center justify-between text-xs text-stone-600">
                          <span>{order.items.length} line item(s)</span>
                          <span className="font-extrabold text-stone-900">INR {order.total}</span>
                        </div>
                        <p className="mt-1 text-[11px] text-stone-500">
                          {formatDateTime(order.created_at)}
                        </p>
                      </button>
                    </li>
                  );
                })}
              </ul>
              <div className="flex items-center justify-between pt-1">
                <button
                  type="button"
                  disabled={offset === 0}
                  onClick={() => setOffset((prev) => Math.max(0, prev - PAGE_SIZE))}
                  className="rounded-xl border border-stone-300 bg-white px-3.5 py-1.5 text-xs font-semibold text-stone-700 disabled:opacity-40"
                >
                  Previous
                </button>
                <span className="text-[11px] font-medium text-stone-500">
                  {ordersData.offset + 1}–{ordersData.offset + ordersData.items.length} of{" "}
                  {ordersData.total}
                </span>
                <button
                  type="button"
                  disabled={!ordersData.has_more}
                  onClick={() => setOffset((prev) => prev + PAGE_SIZE)}
                  className="rounded-xl border border-stone-300 bg-white px-3.5 py-1.5 text-xs font-semibold text-stone-700 disabled:opacity-40"
                >
                  Next
                </button>
              </div>
            </>
          )}
        </section>

        <section className="lg:col-span-7">
          {detailError ? (
            <ErrorBanner code={detailError.code} message={detailError.message} />
          ) : null}
          {cancelError ? (
            <ErrorBanner code={cancelError.code} message={cancelError.message} />
          ) : null}

          {loadingDetail ? (
            <LoadingSpinner label="Refreshing order tracking..." />
          ) : !selectedOrder ? (
            <EmptyState
              icon={<Clock className="h-6 w-6" aria-hidden="true" />}
              title="Select an order to track"
              description="Click any order on the left to inspect its items, totals, ETA, and cancellation options."
            />
          ) : (
            <div className="surface-card space-y-5 rounded-3xl p-6">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <h3 className="text-xl font-extrabold text-stone-900">
                    {selectedOrder.restaurant_name}
                  </h3>
                  <p className="mt-0.5 font-mono text-xs text-stone-500">{selectedOrder.id}</p>
                </div>
                <div className="flex items-center gap-2">
                  <span
                    className={`rounded-full px-3 py-1 text-xs font-bold ring-1 ${statusBadgeClass(selectedOrder.status)}`}
                  >
                    {statusLabel(selectedOrder.status)}
                  </span>
                  <button
                    type="button"
                    onClick={() => void handleTrackOrder(selectedOrder.id)}
                    className="rounded-xl border border-stone-200 bg-white px-3 py-1.5 text-xs font-semibold text-stone-700 hover:bg-stone-50"
                  >
                    Refresh Status
                  </button>
                </div>
              </div>

              {selectedOrder.status === "cancelled" ? (
                <div className="space-y-3 rounded-2xl border border-rose-200 bg-rose-50 px-4 py-3.5 text-xs text-rose-900">
                  <div>
                    <p className="inline-flex items-center gap-1.5 font-bold">
                      <XCircle className="h-4 w-4 text-rose-600" aria-hidden="true" />
                      Order Cancelled
                      {selectedOrder.already_cancelled ? " (already cancelled)" : ""}
                    </p>
                    {selectedOrder.cancel_reason ? (
                      <p className="mt-1">Reason: {selectedOrder.cancel_reason}</p>
                    ) : null}
                  </div>
                  <div className="rounded-xl border border-white/80 bg-white/90 p-3 text-stone-800 shadow-2xs">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-bold text-stone-900">Refund Status</span>
                      <span
                        className={`rounded-full px-2.5 py-0.5 text-[11px] font-bold ring-1 ${
                          selectedOrder.refund_status === "processed"
                            ? "bg-emerald-50 text-emerald-700 ring-emerald-200"
                            : selectedOrder.refund_status === "failed"
                              ? "bg-rose-50 text-rose-700 ring-rose-200"
                              : "bg-amber-50 text-amber-800 ring-amber-200"
                        }`}
                      >
                        {selectedOrder.refund_status}
                        {selectedOrder.refund?.is_simulated ? " (simulated)" : ""}
                      </span>
                    </div>
                    {selectedOrder.refund ? (
                      <div className="mt-2 space-y-1 text-[11px] text-stone-600">
                        <div className="flex items-center justify-between gap-2">
                          <span>Refund amount</span>
                          <span className="font-extrabold text-stone-900">
                            {selectedOrder.refund.currency} {selectedOrder.refund.amount}
                          </span>
                        </div>
                        <div className="flex items-center justify-between gap-2">
                          <span>Reference ID</span>
                          <span className="font-mono font-semibold text-stone-800">
                            {selectedOrder.refund.reference_id}
                          </span>
                        </div>
                        <div className="flex items-center justify-between gap-2">
                          <span>Processor</span>
                          <span className="font-mono text-stone-700">
                            {selectedOrder.refund.processor}
                          </span>
                        </div>
                        {selectedOrder.refund.processed_at ? (
                          <div className="flex items-center justify-between gap-2">
                            <span>Processed at</span>
                            <span>{formatDateTime(selectedOrder.refund.processed_at)}</span>
                          </div>
                        ) : null}
                        {selectedOrder.refund.failure_reason ? (
                          <p className="font-semibold text-rose-700">
                            Failure: {selectedOrder.refund.failure_reason}
                          </p>
                        ) : null}
                        <p className="pt-1 text-[11px] text-stone-500">
                          {selectedOrder.refund.note}
                        </p>
                      </div>
                    ) : (
                      <p className="mt-1.5 text-[11px] text-stone-600">
                        Refund status: <strong>{selectedOrder.refund_status}</strong>
                      </p>
                    )}
                  </div>
                </div>
              ) : (
                <ol
                  aria-label="Order tracking progress"
                  className="grid grid-cols-5 gap-2 rounded-2xl border border-stone-200 bg-stone-50/90 p-3.5 text-center text-[11px]"
                >
                  {TRACKING_STEPS.map((step, idx) => {
                    const reached = idx <= activeStepIndex;
                    return (
                      <li key={step} className="flex flex-col items-center gap-1.5">
                        <span
                          className={`flex h-7 w-7 items-center justify-center rounded-full text-[11px] font-bold transition ${
                            reached
                              ? "bg-emerald-600 text-white shadow-sm"
                              : "bg-white text-stone-400 ring-1 ring-stone-200"
                          }`}
                        >
                          {reached ? <CheckCircle2 className="h-4 w-4" aria-hidden="true" /> : idx + 1}
                        </span>
                        <span
                          className={`font-semibold leading-tight ${
                            reached ? "text-emerald-800" : "text-stone-500"
                          }`}
                        >
                          {statusLabel(step)}
                        </span>
                      </li>
                    );
                  })}
                </ol>
              )}

              <div className="grid grid-cols-1 gap-3 text-xs text-stone-600 sm:grid-cols-2">
                <div className="rounded-2xl border border-stone-200 bg-stone-50/80 p-3.5">
                  <p className="font-bold text-stone-800">Delivery Address</p>
                  <p className="mt-1 leading-relaxed">
                    {selectedOrder.delivery_address.label}:{" "}
                    {selectedOrder.delivery_address.address_line},{" "}
                    {selectedOrder.delivery_address.city}
                  </p>
                </div>
                <div className="rounded-2xl border border-stone-200 bg-stone-50/80 p-3.5">
                  <p className="font-bold text-stone-800">Timing</p>
                  <p className="mt-1 font-medium text-stone-700">
                    ETA ~{selectedOrder.eta_minutes} min ({selectedOrder.prep_minutes}m prep +{" "}
                    {selectedOrder.travel_minutes}m travel)
                  </p>
                  <p className="mt-0.5 text-[11px] text-stone-500">
                    Updated: {formatDateTime(selectedOrder.updated_at)}
                  </p>
                </div>
              </div>

              <div className="overflow-hidden rounded-2xl border border-stone-200">
                <div className="border-b border-stone-100 bg-stone-50/70 px-4 py-2.5 text-xs font-bold text-stone-800">
                  Items Ordered
                </div>
                <ul className="divide-y divide-stone-100 text-xs">
                  {selectedOrder.items.map((item) => (
                    <li
                      key={item.dish_id}
                      className="flex items-center justify-between px-4 py-2.5"
                    >
                      <span>
                        <strong className="text-stone-900">{item.quantity} ×</strong> {item.name}{" "}
                        <span className="text-stone-400">(INR {item.unit_price} each)</span>
                      </span>
                      <span className="font-bold text-stone-900">INR {item.line_subtotal}</span>
                    </li>
                  ))}
                </ul>
                <div className="space-y-1.5 border-t border-stone-200 bg-stone-50 px-4 py-3.5 text-xs">
                  <div className="flex justify-between text-stone-600">
                    <span>Subtotal</span>
                    <span className="font-medium text-stone-900">INR {selectedOrder.subtotal}</span>
                  </div>
                  <div className="flex justify-between text-stone-600">
                    <span>Delivery fee</span>
                    <span className="font-medium text-stone-900">
                      INR {selectedOrder.delivery_fee}
                    </span>
                  </div>
                  <div className="flex justify-between text-stone-600">
                    <span>Tax</span>
                    <span className="font-medium text-stone-900">INR {selectedOrder.tax}</span>
                  </div>
                  <div className="flex justify-between border-t border-stone-200 pt-2 text-sm font-extrabold text-stone-900">
                    <span>Total Paid / Quoted</span>
                    <span className="text-brand-700">INR {selectedOrder.total}</span>
                  </div>
                </div>
              </div>

              {selectedOrder.status !== "cancelled" && selectedOrder.status !== "delivered" ? (
                <div className="flex flex-wrap items-center justify-between gap-3 border-t border-stone-100 pt-3">
                  <p className="inline-flex items-center gap-1.5 text-[11px] text-stone-500">
                    <Info className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                    {CANCELLABLE_STATUSES.has(selectedOrder.status)
                      ? "Eligible cancellations issue a simulated local full refund (no real bank transfer)."
                      : "Order is already being fulfilled; cancellation is closed."}
                  </p>
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      disabled={advancing}
                      onClick={() => void handleAdvanceStatus(selectedOrder.id)}
                      className="shrink-0 rounded-xl border border-brand-300 bg-brand-50 px-3.5 py-2 text-xs font-bold text-brand-700 transition hover:bg-brand-100 disabled:opacity-50"
                    >
                      {advancing ? "Advancing..." : "Simulate Next Status"}
                    </button>
                    {CANCELLABLE_STATUSES.has(selectedOrder.status) ? (
                      <button
                        type="button"
                        onClick={() => {
                          setCancelError(null);
                          setCancelTargetId(selectedOrder.id);
                        }}
                        className="shrink-0 rounded-xl border border-rose-300 bg-white px-4 py-2 text-xs font-bold text-rose-700 transition hover:bg-rose-50"
                      >
                        Cancel Order
                      </button>
                    ) : null}
                  </div>
                </div>
              ) : null}
            </div>
          )}
        </section>
      </div>

      {cancelTargetId ? (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-stone-950/55 p-4 backdrop-blur-xs">
          <div
            role="dialog"
            aria-modal="true"
            aria-label="Confirm Order Cancellation"
            className="animate-pop-in w-full max-w-md space-y-4 rounded-3xl bg-white p-6 shadow-2xl"
          >
            <div className="flex items-start gap-3">
              <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl bg-rose-50 text-rose-600">
                <AlertTriangle className="h-5 w-5" aria-hidden="true" />
              </span>
              <div>
                <h3 className="text-base font-extrabold text-stone-900">Cancel Order?</h3>
                <p className="mt-1 text-xs leading-relaxed text-stone-600">
                  Are you sure you want to cancel order{" "}
                  <strong className="font-mono">{cancelTargetId}</strong>? A simulated local full
                  refund will be recorded (no real bank or payment-gateway transfer occurs).
                </p>
              </div>
            </div>

            {cancelError ? (
              <ErrorBanner code={cancelError.code} message={cancelError.message} />
            ) : null}

            <label className="block text-xs">
              <span className="mb-1.5 block font-semibold text-stone-700">
                Reason for cancellation (optional)
              </span>
              <input
                type="text"
                maxLength={300}
                value={cancelReason}
                onChange={(e) => setCancelReason(e.target.value)}
                placeholder="e.g. Changed my mind"
                className="w-full rounded-xl border border-stone-300 px-3.5 py-2 text-sm focus:border-brand-500 focus:outline-none focus:ring-4 focus:ring-brand-100"
              />
            </label>

            <div className="flex justify-end gap-2">
              <button
                type="button"
                disabled={cancelling}
                onClick={() => {
                  setCancelTargetId(null);
                  setCancelReason("");
                  setCancelError(null);
                }}
                className="rounded-xl border border-stone-300 bg-white px-4 py-2 text-xs font-semibold text-stone-700 hover:bg-stone-50 disabled:opacity-50"
              >
                Keep Order
              </button>
              <button
                type="button"
                disabled={cancelling}
                onClick={() => void handleConfirmCancel()}
                className="rounded-xl bg-rose-600 px-4 py-2 text-xs font-bold text-white shadow-sm hover:bg-rose-700 disabled:opacity-50"
              >
                {cancelling ? "Cancelling..." : "Confirm Cancellation"}
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
