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
import { cancelOrder, listOrders, trackOrder } from "../../api/orders";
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
      return "bg-red-50 text-red-700 ring-red-200";
    case "placed":
    case "confirmed":
      return "bg-amber-50 text-amber-800 ring-amber-200";
    default:
      return "bg-blue-50 text-blue-700 ring-blue-200";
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

  const activeStepIndex = selectedOrder
    ? TRACKING_STEPS.indexOf(selectedOrder.status)
    : -1;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-stone-900">Your Orders</h2>
          <p className="text-sm text-stone-600">
            Order history, live backend status tracking, and cancellation for eligible orders.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadOrders()}
          disabled={loadingList}
          className="inline-flex items-center gap-1.5 rounded-lg border border-stone-200 bg-white px-3 py-1.5 text-xs font-medium text-stone-700 hover:bg-stone-50 disabled:opacity-50"
        >
          <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
          Refresh Orders
        </button>
      </div>

      {recentlyPlacedOrder ? (
        <div
          role="status"
          className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs text-emerald-900"
        >
          <span className="inline-flex items-center gap-2 font-medium">
            <CheckCircle2 className="h-4 w-4 text-emerald-600" aria-hidden="true" />
            Order placed successfully for{" "}
            <strong className="font-mono">{recentlyPlacedOrder.id}</strong> (INR{" "}
            {recentlyPlacedOrder.total}).
          </span>
          {onDismissRecentBanner ? (
            <button
              type="button"
              onClick={onDismissRecentBanner}
              className="font-semibold text-emerald-800 underline"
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
                        className={`w-full rounded-2xl border p-4 text-left transition ${
                          selected
                            ? "border-brand-400 bg-brand-50/40 ring-1 ring-brand-200"
                            : "border-stone-200 bg-white hover:border-stone-300"
                        }`}
                      >
                        <div className="flex items-start justify-between gap-2">
                          <div className="min-w-0">
                            <p className="truncate text-sm font-bold text-stone-900">
                              {order.restaurant_name}
                            </p>
                            <p className="font-mono text-[11px] text-stone-500">{order.id}</p>
                          </div>
                          <span
                            className={`shrink-0 rounded-full px-2.5 py-0.5 text-[11px] font-semibold ring-1 ${statusBadgeClass(order.status)}`}
                          >
                            {statusLabel(order.status)}
                          </span>
                        </div>
                        <div className="mt-2 flex items-center justify-between text-xs text-stone-600">
                          <span>{order.items.length} line item(s)</span>
                          <span className="font-bold text-stone-900">INR {order.total}</span>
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
                  className="rounded-lg border border-stone-300 bg-white px-3 py-1.5 text-xs font-medium text-stone-700 disabled:opacity-40"
                >
                  Previous
                </button>
                <span className="text-[11px] text-stone-500">
                  {ordersData.offset + 1}–{ordersData.offset + ordersData.items.length} of{" "}
                  {ordersData.total}
                </span>
                <button
                  type="button"
                  disabled={!ordersData.has_more}
                  onClick={() => setOffset((prev) => prev + PAGE_SIZE)}
                  className="rounded-lg border border-stone-300 bg-white px-3 py-1.5 text-xs font-medium text-stone-700 disabled:opacity-40"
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
            <div className="space-y-4 rounded-2xl border border-stone-200 bg-white p-5 shadow-xs">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <h3 className="text-lg font-bold text-stone-900">
                    {selectedOrder.restaurant_name}
                  </h3>
                  <p className="font-mono text-xs text-stone-500">{selectedOrder.id}</p>
                </div>
                <div className="flex items-center gap-2">
                  <span
                    className={`rounded-full px-3 py-1 text-xs font-semibold ring-1 ${statusBadgeClass(selectedOrder.status)}`}
                  >
                    {statusLabel(selectedOrder.status)}
                  </span>
                  <button
                    type="button"
                    onClick={() => void handleTrackOrder(selectedOrder.id)}
                    className="rounded-lg border border-stone-200 px-2.5 py-1 text-xs font-medium text-stone-700 hover:bg-stone-50"
                  >
                    Refresh Status
                  </button>
                </div>
              </div>

              {selectedOrder.status === "cancelled" ? (
                <div className="space-y-1.5 rounded-xl border border-red-200 bg-red-50 px-3.5 py-3 text-xs text-red-900">
                  <p className="inline-flex items-center gap-1.5 font-semibold">
                    <XCircle className="h-4 w-4 text-red-600" aria-hidden="true" />
                    Order Cancelled
                    {selectedOrder.already_cancelled ? " (already cancelled)" : ""}
                  </p>
                  {selectedOrder.cancel_reason ? (
                    <p>Reason: {selectedOrder.cancel_reason}</p>
                  ) : null}
                  <p className="text-red-800">
                    Refund status: <strong>none_implemented</strong> — No refund processor is
                    implemented; cancellation does not issue a refund.
                  </p>
                </div>
              ) : (
                <ol
                  aria-label="Order tracking progress"
                  className="grid grid-cols-5 gap-1.5 rounded-xl border border-stone-200 bg-stone-50 p-3 text-center text-[11px]"
                >
                  {TRACKING_STEPS.map((step, idx) => {
                    const reached = idx <= activeStepIndex;
                    return (
                      <li
                        key={step}
                        className={`rounded-lg px-1 py-1.5 font-medium ${
                          reached
                            ? "bg-emerald-600 text-white"
                            : "bg-white text-stone-500 ring-1 ring-stone-200"
                        }`}
                      >
                        {statusLabel(step)}
                      </li>
                    );
                  })}
                </ol>
              )}

              <div className="grid grid-cols-1 gap-3 text-xs text-stone-600 sm:grid-cols-2">
                <div className="rounded-xl border border-stone-200 bg-stone-50 p-3">
                  <p className="font-semibold text-stone-800">Delivery Address</p>
                  <p className="mt-1">
                    {selectedOrder.delivery_address.label}:{" "}
                    {selectedOrder.delivery_address.address_line},{" "}
                    {selectedOrder.delivery_address.city}
                  </p>
                </div>
                <div className="rounded-xl border border-stone-200 bg-stone-50 p-3">
                  <p className="font-semibold text-stone-800">Timing</p>
                  <p className="mt-1">
                    ETA ~{selectedOrder.eta_minutes} min ({selectedOrder.prep_minutes}m prep +{" "}
                    {selectedOrder.travel_minutes}m travel)
                  </p>
                  <p className="mt-0.5 text-[11px] text-stone-500">
                    Updated: {formatDateTime(selectedOrder.updated_at)}
                  </p>
                </div>
              </div>

              <div className="rounded-xl border border-stone-200">
                <div className="border-b border-stone-100 px-3.5 py-2 text-xs font-semibold text-stone-800">
                  Items Ordered
                </div>
                <ul className="divide-y divide-stone-100 text-xs">
                  {selectedOrder.items.map((item) => (
                    <li
                      key={item.dish_id}
                      className="flex items-center justify-between px-3.5 py-2"
                    >
                      <span>
                        {item.quantity} × {item.name}{" "}
                        <span className="text-stone-400">(INR {item.unit_price} each)</span>
                      </span>
                      <span className="font-semibold text-stone-900">INR {item.line_subtotal}</span>
                    </li>
                  ))}
                </ul>
                <div className="space-y-1 border-t border-stone-200 bg-stone-50 px-3.5 py-3 text-xs">
                  <div className="flex justify-between text-stone-700">
                    <span>Subtotal</span>
                    <span>INR {selectedOrder.subtotal}</span>
                  </div>
                  <div className="flex justify-between text-stone-700">
                    <span>Delivery fee</span>
                    <span>INR {selectedOrder.delivery_fee}</span>
                  </div>
                  <div className="flex justify-between text-stone-700">
                    <span>Tax</span>
                    <span>INR {selectedOrder.tax}</span>
                  </div>
                  <div className="flex justify-between border-t border-stone-200 pt-1.5 text-sm font-bold text-stone-900">
                    <span>Total Paid / Quoted</span>
                    <span>INR {selectedOrder.total}</span>
                  </div>
                </div>
              </div>

              {CANCELLABLE_STATUSES.has(selectedOrder.status) ? (
                <div className="flex items-center justify-between gap-3 border-t border-stone-100 pt-3">
                  <p className="inline-flex items-center gap-1.5 text-[11px] text-stone-500">
                    <Info className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                    No refund processor is implemented; cancelling does not trigger a refund.
                  </p>
                  <button
                    type="button"
                    onClick={() => {
                      setCancelError(null);
                      setCancelTargetId(selectedOrder.id);
                    }}
                    className="shrink-0 rounded-lg border border-red-300 bg-white px-3.5 py-1.5 text-xs font-semibold text-red-700 hover:bg-red-50"
                  >
                    Cancel Order
                  </button>
                </div>
              ) : null}
            </div>
          )}
        </section>
      </div>

      {cancelTargetId ? (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-stone-900/50 p-4 backdrop-blur-[1px]">
          <div
            role="dialog"
            aria-modal="true"
            aria-label="Confirm Order Cancellation"
            className="w-full max-w-md space-y-4 rounded-2xl bg-white p-5 shadow-2xl"
          >
            <div className="flex items-start gap-2.5">
              <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-red-600" aria-hidden="true" />
              <div>
                <h3 className="text-base font-bold text-stone-900">Cancel Order?</h3>
                <p className="mt-1 text-xs text-stone-600">
                  Are you sure you want to cancel order{" "}
                  <strong className="font-mono">{cancelTargetId}</strong>? No refund processor is
                  implemented, so cancellation will <strong>not</strong> issue a refund.
                </p>
              </div>
            </div>

            {cancelError ? (
              <ErrorBanner code={cancelError.code} message={cancelError.message} />
            ) : null}

            <label className="block text-xs">
              <span className="mb-1 block font-medium text-stone-700">
                Reason for cancellation (optional)
              </span>
              <input
                type="text"
                maxLength={300}
                value={cancelReason}
                onChange={(e) => setCancelReason(e.target.value)}
                placeholder="e.g. Changed my mind"
                className="w-full rounded-lg border border-stone-300 px-3 py-1.5 text-sm"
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
                className="rounded-lg border border-stone-300 bg-white px-3.5 py-2 text-xs font-medium text-stone-700 hover:bg-stone-50 disabled:opacity-50"
              >
                Keep Order
              </button>
              <button
                type="button"
                disabled={cancelling}
                onClick={() => void handleConfirmCancel()}
                className="rounded-lg bg-red-600 px-4 py-2 text-xs font-semibold text-white hover:bg-red-700 disabled:opacity-50"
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
