/**
 * Cart & volatile in-memory confirmation context.
 *
 * Security invariants:
 * - Raw `confirmation_id` values live EXCLUSIVELY in a separate volatile React
 *   state slot (`rawConfirmationId`) and are NEVER placed inside metadata objects,
 *   localStorage, sessionStorage, URLs, DOM attributes, or console logs.
 * - Any cart mutation, cart version mismatch, logout, or 401 session failure
 *   immediately clears both `rawConfirmationId` and `pendingConfirmationMeta`.
 */

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { getCart } from "../api/cart";
import { ApiError } from "../api/client";
import type {
  CartResponse,
  ChatPendingConfirmation,
  ConfirmationStatus,
  ConfirmOrderResponse,
  OrderPreviewResponse,
} from "../api/types";
import { useAuth } from "./AuthContext";

/** Non-secret preview/confirmation metadata (strictly excludes `confirmation_id`). */
export interface PendingConfirmationMetadata {
  source: "direct" | "chat";
  confirmationStatus: ConfirmationStatus;
  quotedTotal: number;
  expiresAt: string;
  cartId: string | null;
  cartVersion: number | null;
  cartHash: string | null;
  confirmationHashPrefix: string | null;
  requiresReconfirmation: boolean;
  reconfirmationThresholdInr: number;
  budgetExceeded: boolean;
  userConfirmed: boolean;
  userReconfirmed: boolean;
  readyToPlace: boolean;
  idempotencyKey: string;
  statusMessage: string | null;
  preview: Omit<OrderPreviewResponse, "confirmation_id"> | null;
}

export interface CartContextValue {
  cart: CartResponse | null;
  itemCount: number;
  isLoading: boolean;
  error: ApiError | null;
  /** Separate volatile memory slot for the one-time raw confirmation ID. */
  rawConfirmationId: string | null;
  /** Non-secret metadata for rendering preview & confirmation progress. */
  pendingConfirmationMeta: PendingConfirmationMetadata | null;
  isCartDrawerOpen: boolean;
  isConfirmationModalOpen: boolean;
  openCartDrawer: () => void;
  closeCartDrawer: () => void;
  openConfirmationModal: () => void;
  closeConfirmationModal: () => void;
  refreshCart: () => Promise<void>;
  setCartState: (next: CartResponse, invalidateConfirmation?: boolean) => void;
  setConfirmationFromPreview: (preview: OrderPreviewResponse) => void;
  setConfirmationFromChat: (
    rawConfirmationId: string,
    pending: ChatPendingConfirmation,
    options?: {
      firstStageCompleted?: boolean;
      requiresReconfirmation?: boolean;
      statusMessage?: string | null;
    },
  ) => void;
  applyConfirmationUpdate: (update: ConfirmOrderResponse) => void;
  clearPendingConfirmation: () => void;
}

const CartContext = createContext<CartContextValue | null>(null);

function generateIdempotencyKey(): string {
  if (typeof globalThis.crypto !== "undefined" && typeof globalThis.crypto.randomUUID === "function") {
    return `ui-${globalThis.crypto.randomUUID()}`;
  }
  return `ui-${Date.now()}-${Math.random().toString(36).slice(2, 12)}`;
}

export function CartProvider({ children }: { children: ReactNode }) {
  const { token } = useAuth();
  const [cart, setCart] = useState<CartResponse | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  // Strictly separated volatile state slots for secret vs. display metadata.
  const [rawConfirmationId, setRawConfirmationId] = useState<string | null>(null);
  const [pendingConfirmationMeta, setPendingConfirmationMeta] =
    useState<PendingConfirmationMetadata | null>(null);

  const [isCartDrawerOpen, setIsCartDrawerOpen] = useState(false);
  const [isConfirmationModalOpen, setIsConfirmationModalOpen] = useState(false);

  const activeTokenRef = useRef<string | null>(token);
  activeTokenRef.current = token;

  const clearPendingConfirmation = useCallback(() => {
    setRawConfirmationId(null);
    setPendingConfirmationMeta(null);
    setIsConfirmationModalOpen(false);
  }, []);

  const refreshCart = useCallback(async () => {
    const reqToken = token;
    if (!reqToken) {
      setCart(null);
      setRawConfirmationId(null);
      setPendingConfirmationMeta(null);
      setIsCartDrawerOpen(false);
      setIsConfirmationModalOpen(false);
      setError(null);
      setIsLoading(false);
      return;
    }
    setIsLoading(true);
    setError(null);
    try {
      const next = await getCart(reqToken);
      if (activeTokenRef.current !== reqToken) return;
      setCart(next);
      // Automatically drop stale confirmation data if backend cart version changed or emptied.
      setPendingConfirmationMeta((prev) => {
        if (!prev) return null;
        const emptied = next.items.length === 0;
        const versionMismatch = prev.cartVersion !== null && next.version !== prev.cartVersion;
        if (emptied || versionMismatch) {
          setRawConfirmationId(null);
          setIsConfirmationModalOpen(false);
          return null;
        }
        return prev;
      });
    } catch (err) {
      if (activeTokenRef.current !== reqToken) return;
      if (err instanceof ApiError && err.code === "REQUEST_ABORTED") return;
      if (err instanceof ApiError) {
        if (err.status === 401) {
          setCart(null);
          setRawConfirmationId(null);
          setPendingConfirmationMeta(null);
          setIsCartDrawerOpen(false);
          setIsConfirmationModalOpen(false);
        }
        setError(err);
      } else {
        setError(new ApiError("CART_FETCH_ERROR", "Unable to load cart.", 500));
      }
    } finally {
      if (activeTokenRef.current === reqToken) {
        setIsLoading(false);
      }
    }
  }, [token]);

  useEffect(() => {
    void refreshCart();
  }, [refreshCart]);

  const setCartState = useCallback(
    (next: CartResponse, invalidateConfirmation = true) => {
      setCart(next);
      setError(null);
      if (invalidateConfirmation) {
        setRawConfirmationId(null);
        setPendingConfirmationMeta(null);
        setIsConfirmationModalOpen(false);
      }
    },
    [],
  );

  const setConfirmationFromPreview = useCallback((preview: OrderPreviewResponse) => {
    const { confirmation_id, ...safePreview } = preview;
    setRawConfirmationId(confirmation_id);
    setPendingConfirmationMeta({
      source: "direct",
      confirmationStatus: safePreview.confirmation_status,
      quotedTotal: safePreview.total,
      expiresAt: safePreview.expires_at,
      cartId: safePreview.cart_id,
      cartVersion: safePreview.cart_version,
      cartHash: safePreview.cart_hash,
      confirmationHashPrefix: null,
      requiresReconfirmation: safePreview.requires_reconfirmation,
      reconfirmationThresholdInr: safePreview.reconfirmation_threshold_inr,
      budgetExceeded: safePreview.budget_exceeded,
      userConfirmed: false,
      userReconfirmed: false,
      readyToPlace: false,
      idempotencyKey: generateIdempotencyKey(),
      statusMessage: null,
      preview: safePreview,
    });
    setIsConfirmationModalOpen(true);
  }, []);

  const setConfirmationFromChat = useCallback(
    (
      nextRawId: string,
      pending: ChatPendingConfirmation,
      options?: {
        firstStageCompleted?: boolean;
        requiresReconfirmation?: boolean;
        statusMessage?: string | null;
      },
    ) => {
      const requiresReconfirm = Boolean(
        options?.requiresReconfirmation ?? pending.requires_reconfirmation,
      );
      const firstDone = Boolean(options?.firstStageCompleted);
      setRawConfirmationId(nextRawId);
      setPendingConfirmationMeta((prev) => ({
        source: "chat",
        confirmationStatus: firstDone ? "confirmed" : "pending",
        quotedTotal: pending.quoted_total,
        expiresAt: pending.expires_at,
        cartId: null,
        cartVersion: null,
        cartHash: null,
        confirmationHashPrefix: pending.confirmation_hash_prefix,
        requiresReconfirmation: requiresReconfirm,
        reconfirmationThresholdInr: pending.reconfirmation_threshold_inr,
        budgetExceeded: pending.budget_exceeded,
        userConfirmed: firstDone,
        userReconfirmed: false,
        readyToPlace: false,
        idempotencyKey:
          prev && prev.confirmationHashPrefix === pending.confirmation_hash_prefix
            ? prev.idempotencyKey
            : generateIdempotencyKey(),
        statusMessage: options?.statusMessage ?? null,
        preview: null,
      }));
    },
    [],
  );

  const applyConfirmationUpdate = useCallback((update: ConfirmOrderResponse) => {
    setPendingConfirmationMeta((prev) => {
      if (!prev) return null;
      return {
        ...prev,
        confirmationStatus: update.confirmation_status,
        quotedTotal: update.quoted_total,
        expiresAt: update.expires_at,
        requiresReconfirmation: update.requires_reconfirmation,
        userConfirmed: update.user_confirmed,
        userReconfirmed: update.user_reconfirmed,
        readyToPlace: update.ready_to_place,
        statusMessage: update.message,
      };
    });
  }, []);

  const openCartDrawer = useCallback(() => setIsCartDrawerOpen(true), []);
  const closeCartDrawer = useCallback(() => setIsCartDrawerOpen(false), []);
  const openConfirmationModal = useCallback(() => setIsConfirmationModalOpen(true), []);
  const closeConfirmationModal = useCallback(() => setIsConfirmationModalOpen(false), []);

  const itemCount = useMemo(
    () => (cart ? cart.items.reduce((acc, item) => acc + item.quantity, 0) : 0),
    [cart],
  );

  const value = useMemo<CartContextValue>(
    () => ({
      cart,
      itemCount,
      isLoading,
      error,
      rawConfirmationId,
      pendingConfirmationMeta,
      isCartDrawerOpen,
      isConfirmationModalOpen,
      openCartDrawer,
      closeCartDrawer,
      openConfirmationModal,
      closeConfirmationModal,
      refreshCart,
      setCartState,
      setConfirmationFromPreview,
      setConfirmationFromChat,
      applyConfirmationUpdate,
      clearPendingConfirmation,
    }),
    [
      cart,
      itemCount,
      isLoading,
      error,
      rawConfirmationId,
      pendingConfirmationMeta,
      isCartDrawerOpen,
      isConfirmationModalOpen,
      openCartDrawer,
      closeCartDrawer,
      openConfirmationModal,
      closeConfirmationModal,
      refreshCart,
      setCartState,
      setConfirmationFromPreview,
      setConfirmationFromChat,
      applyConfirmationUpdate,
      clearPendingConfirmation,
    ],
  );

  return <CartContext.Provider value={value}>{children}</CartContext.Provider>;
}

export function useCart(): CartContextValue {
  const ctx = useContext(CartContext);
  if (!ctx) {
    throw new Error("useCart must be used inside <CartProvider>.");
  }
  return ctx;
}
