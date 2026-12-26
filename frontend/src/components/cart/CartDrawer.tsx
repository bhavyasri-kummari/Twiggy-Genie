import { useState } from "react";
import {
  AlertTriangle,
  Clock,
  Info,
  Minus,
  Plus,
  ShoppingBag,
  Trash2,
  X,
} from "lucide-react";
import { clearCart, removeCartItem, updateCartItem } from "../../api/cart";
import { ApiError } from "../../api/client";
import { previewOrder } from "../../api/orders";
import { useAuth } from "../../state/AuthContext";
import { useCart } from "../../state/CartContext";
import { EmptyState, ErrorBanner, LoadingSpinner, SafetyBadge } from "../common/UI";

export function CartDrawer() {
  const { token } = useAuth();
  const {
    cart,
    itemCount,
    isLoading,
    error,
    pendingConfirmationMeta,
    isCartDrawerOpen,
    closeCartDrawer,
    refreshCart,
    setCartState,
    setConfirmationFromPreview,
    openConfirmationModal,
  } = useCart();

  const [mutatingDishId, setMutatingDishId] = useState<string | null>(null);
  const [clearing, setClearing] = useState(false);
  const [previewing, setPreviewing] = useState(false);
  const [confirmClear, setConfirmClear] = useState(false);
  const [actionError, setActionError] = useState<ApiError | null>(null);

  if (!isCartDrawerOpen) return null;

  const restaurantClosed = cart?.restaurant ? !cart.restaurant.is_open : false;
  const hasUnsafeItem = cart?.safety_status === "unsafe";
  const canPreview =
    Boolean(cart && cart.items.length > 0 && !restaurantClosed && !hasUnsafeItem) &&
    !previewing &&
    !clearing &&
    mutatingDishId === null;

  const handleUpdateQty = async (dishId: string, nextQty: number) => {
    if (!token || nextQty < 1 || nextQty > 50) return;
    setMutatingDishId(dishId);
    setActionError(null);
    try {
      const updated = await updateCartItem(token, dishId, { quantity: nextQty });
      setCartState(updated, true);
    } catch (err) {
      setActionError(
        err instanceof ApiError
          ? err
          : new ApiError("CART_UPDATE_ERROR", "Unable to update quantity.", 500),
      );
    } finally {
      setMutatingDishId(null);
    }
  };

  const handleRemove = async (dishId: string) => {
    if (!token) return;
    setMutatingDishId(dishId);
    setActionError(null);
    try {
      const updated = await removeCartItem(token, dishId);
      setCartState(updated, true);
    } catch (err) {
      setActionError(
        err instanceof ApiError
          ? err
          : new ApiError("CART_REMOVE_ERROR", "Unable to remove item.", 500),
      );
    } finally {
      setMutatingDishId(null);
    }
  };

  const handleClear = async () => {
    if (!token) return;
    setClearing(true);
    setActionError(null);
    try {
      const updated = await clearCart(token);
      setCartState(updated, true);
      setConfirmClear(false);
    } catch (err) {
      setActionError(
        err instanceof ApiError
          ? err
          : new ApiError("CART_CLEAR_ERROR", "Unable to clear cart.", 500),
      );
    } finally {
      setClearing(false);
    }
  };

  const handlePreviewOrder = async () => {
    if (!token) return;
    setPreviewing(true);
    setActionError(null);
    try {
      const preview = await previewOrder(token);
      closeCartDrawer();
      setConfirmationFromPreview(preview);
    } catch (err) {
      setActionError(
        err instanceof ApiError
          ? err
          : new ApiError("ORDER_PREVIEW_ERROR", "Unable to preview order.", 500),
      );
    } finally {
      setPreviewing(false);
    }
  };

  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-stone-900/40 backdrop-blur-[1px]">
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Your Cart"
        className="flex h-full w-full max-w-md flex-col bg-white shadow-2xl"
      >
        <div className="flex items-center justify-between border-b border-stone-200 px-5 py-4">
          <div className="flex items-center gap-2">
            <ShoppingBag className="h-5 w-5 text-brand-600" aria-hidden="true" />
            <h2 className="text-base font-bold text-stone-900">Your Cart ({itemCount})</h2>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => void refreshCart()}
              disabled={isLoading}
              className="rounded-lg border border-stone-200 px-2.5 py-1 text-xs font-medium text-stone-700 hover:bg-stone-50 disabled:opacity-50"
            >
              Refresh
            </button>
            <button
              type="button"
              aria-label="Close cart"
              onClick={closeCartDrawer}
              className="rounded-lg p-1.5 text-stone-500 hover:bg-stone-100 hover:text-stone-800"
            >
              <X className="h-5 w-5" aria-hidden="true" />
            </button>
          </div>
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto px-5 py-4">
          {error ? <ErrorBanner code={error.code} message={error.message} /> : null}
          {actionError ? (
            <ErrorBanner code={actionError.code} message={actionError.message} />
          ) : null}

          {pendingConfirmationMeta ? (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-900">
              <span>You have an active order preview awaiting confirmation.</span>
              <button
                type="button"
                onClick={() => {
                  closeCartDrawer();
                  openConfirmationModal();
                }}
                className="font-semibold text-amber-950 underline"
              >
                Resume Confirmation
              </button>
            </div>
          ) : null}

          {isLoading ? (
            <LoadingSpinner label="Loading cart..." />
          ) : !cart || cart.items.length === 0 ? (
            <EmptyState
              icon={<ShoppingBag className="h-6 w-6" aria-hidden="true" />}
              title="Your cart is empty"
              description="Browse open restaurants and add dishes compatible with your dietary profile."
            />
          ) : (
            <>
              {cart.restaurant ? (
                <div className="rounded-xl border border-stone-200 bg-stone-50 px-3.5 py-3">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <p className="text-sm font-bold text-stone-900">{cart.restaurant.name}</p>
                      <p className="text-xs text-stone-600">
                        {cart.restaurant.cuisine} · {cart.restaurant.city} ·{" "}
                        <span className="font-mono">{cart.restaurant.id}</span>
                      </p>
                    </div>
                    <span
                      className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ring-1 ${
                        cart.restaurant.is_open
                          ? "bg-emerald-50 text-emerald-700 ring-emerald-200"
                          : "bg-red-50 text-red-700 ring-red-200"
                      }`}
                    >
                      {cart.restaurant.is_open ? "Open" : "Closed"}
                    </span>
                  </div>
                  {cart.eta_minutes !== null ? (
                    <p className="mt-2 inline-flex items-center gap-1 text-xs text-stone-600">
                      <Clock className="h-3.5 w-3.5 text-stone-400" aria-hidden="true" />
                      ~{cart.eta_minutes} min ETA
                      {cart.prep_minutes !== null ? ` (${cart.prep_minutes}m prep` : ""}
                      {cart.travel_minutes !== null ? ` + ${cart.travel_minutes}m travel)` : cart.prep_minutes !== null ? ")" : ""}
                    </p>
                  ) : null}
                </div>
              ) : null}

              {restaurantClosed ? (
                <div className="flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs text-red-800">
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-red-600" aria-hidden="true" />
                  <span>
                    This restaurant is currently closed. Order preview is disabled until it reopens
                    or you clear the cart.
                  </span>
                </div>
              ) : null}

              {cart.safety_warnings.length > 0 ? (
                <div className="space-y-1.5 rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-900">
                  {cart.safety_warnings.map((warning) => (
                    <p key={warning} className="flex items-start gap-1.5">
                      <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-700" aria-hidden="true" />
                      <span>{warning}</span>
                    </p>
                  ))}
                </div>
              ) : null}

              <ul className="divide-y divide-stone-100 rounded-xl border border-stone-200">
                {cart.items.map((item) => {
                  const busy = mutatingDishId === item.dish_id || clearing;
                  return (
                    <li key={item.id} className="p-3.5">
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0">
                          <p className="text-sm font-semibold text-stone-900">{item.name}</p>
                          <p className="text-xs text-stone-500">
                            INR {item.unit_price} each ·{" "}
                            <span className="font-mono">{item.dish_id}</span>
                          </p>
                          <div className="mt-1.5">
                            <SafetyBadge status={item.safety_status} />
                          </div>
                        </div>
                        <p className="shrink-0 text-sm font-bold text-stone-900">
                          INR {item.line_subtotal}
                        </p>
                      </div>

                      <div className="mt-3 flex items-center justify-between">
                        <div className="inline-flex items-center rounded-lg border border-stone-300">
                          <button
                            type="button"
                            aria-label={`Decrease quantity of ${item.name}`}
                            disabled={busy || restaurantClosed || item.quantity <= 1}
                            onClick={() => void handleUpdateQty(item.dish_id, item.quantity - 1)}
                            className="p-1.5 text-stone-700 hover:bg-stone-50 disabled:opacity-40"
                          >
                            <Minus className="h-3.5 w-3.5" aria-hidden="true" />
                          </button>
                          <span
                            className="min-w-[2rem] text-center text-xs font-semibold text-stone-900"
                            aria-label={`Quantity for ${item.name}`}
                          >
                            {item.quantity}
                          </span>
                          <button
                            type="button"
                            aria-label={`Increase quantity of ${item.name}`}
                            disabled={busy || restaurantClosed || item.quantity >= 50}
                            onClick={() => void handleUpdateQty(item.dish_id, item.quantity + 1)}
                            className="p-1.5 text-stone-700 hover:bg-stone-50 disabled:opacity-40"
                          >
                            <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                          </button>
                        </div>

                        <button
                          type="button"
                          aria-label={`Remove ${item.name}`}
                          disabled={busy}
                          onClick={() => void handleRemove(item.dish_id)}
                          className="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-xs font-medium text-red-700 hover:bg-red-50 disabled:opacity-40"
                        >
                          <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                          Remove
                        </button>
                      </div>
                    </li>
                  );
                })}
              </ul>

              {cart.allergen_notice ? (
                <p className="flex items-start gap-1.5 rounded-xl border border-blue-100 bg-blue-50 px-3 py-2 text-[11px] text-blue-900">
                  <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-blue-600" aria-hidden="true" />
                  <span>{cart.allergen_notice}</span>
                </p>
              ) : null}

              <div className="space-y-1.5 rounded-xl border border-stone-200 bg-stone-50 p-3.5 text-xs">
                <div className="flex justify-between text-stone-700">
                  <span>Subtotal (server-calculated)</span>
                  <span className="font-medium">INR {cart.subtotal}</span>
                </div>
                <div className="flex justify-between text-stone-700">
                  <span>Delivery fee</span>
                  <span className="font-medium">INR {cart.delivery_fee}</span>
                </div>
                <div className="flex justify-between text-stone-700">
                  <span>Tax ({cart.tax_rate_percent}%)</span>
                  <span className="font-medium">INR {cart.tax}</span>
                </div>
                <div className="flex justify-between border-t border-stone-200 pt-2 text-sm font-bold text-stone-900">
                  <span>Total</span>
                  <span>INR {cart.total}</span>
                </div>
                <p className="pt-1 text-[11px] text-stone-500">
                  Cart v{cart.version} · Any change invalidates pending order confirmations.
                </p>
              </div>
            </>
          )}
        </div>

        {cart && cart.items.length > 0 ? (
          <div className="space-y-2 border-t border-stone-200 bg-white px-5 py-4">
            {confirmClear ? (
              <div className="flex items-center justify-between gap-2 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-900">
                <span>Clear all items?</span>
                <div className="flex gap-2">
                  <button
                    type="button"
                    disabled={clearing}
                    onClick={() => void handleClear()}
                    className="rounded bg-red-700 px-2.5 py-1 font-semibold text-white hover:bg-red-800 disabled:opacity-50"
                  >
                    {clearing ? "Clearing..." : "Confirm Clear"}
                  </button>
                  <button
                    type="button"
                    onClick={() => setConfirmClear(false)}
                    className="rounded border border-red-300 bg-white px-2.5 py-1 font-medium text-red-900"
                  >
                    Keep
                  </button>
                </div>
              </div>
            ) : null}

            <button
              type="button"
              disabled={!canPreview}
              onClick={() => void handlePreviewOrder()}
              className="w-full rounded-xl bg-brand-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-brand-700 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {previewing ? "Generating Order Preview..." : "Preview Order"}
            </button>

            {!confirmClear ? (
              <button
                type="button"
                disabled={clearing || previewing}
                onClick={() => setConfirmClear(true)}
                className="w-full rounded-lg border border-stone-200 px-3 py-1.5 text-xs font-medium text-stone-700 hover:bg-stone-50 disabled:opacity-50"
              >
                Clear Cart
              </button>
            ) : null}
          </div>
        ) : null}
      </div>
    </div>
  );
}
