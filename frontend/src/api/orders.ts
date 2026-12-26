import { apiRequest } from "./client";
import type {
  CancelOrderRequest,
  ConfirmOrderRequest,
  ConfirmOrderResponse,
  OrderListResponse,
  OrderPreviewResponse,
  OrderResponse,
  PlaceOrderRequest,
} from "./types";

export function previewOrder(
  token: string,
  addressId?: string | null,
  signal?: AbortSignal,
): Promise<OrderPreviewResponse> {
  return apiRequest<OrderPreviewResponse>("/api/orders/preview", {
    method: "POST",
    token,
    body: addressId ? { address_id: addressId } : {},
    signal,
  });
}

export function confirmOrder(
  token: string,
  payload: ConfirmOrderRequest,
  signal?: AbortSignal,
): Promise<ConfirmOrderResponse> {
  return apiRequest<ConfirmOrderResponse>("/api/orders/confirm", {
    method: "POST",
    token,
    body: payload,
    signal,
  });
}

export function placeOrder(
  token: string,
  payload: PlaceOrderRequest,
  signal?: AbortSignal,
): Promise<OrderResponse> {
  return apiRequest<OrderResponse>("/api/orders", {
    method: "POST",
    token,
    body: payload,
    signal,
  });
}

export function listOrders(
  token: string,
  params: { limit?: number; offset?: number } = {},
  signal?: AbortSignal,
): Promise<OrderListResponse> {
  return apiRequest<OrderListResponse>("/api/orders", {
    token,
    query: { ...params },
    signal,
  });
}

export function trackOrder(
  token: string,
  orderId: string,
  signal?: AbortSignal,
): Promise<OrderResponse> {
  return apiRequest<OrderResponse>(`/api/orders/${encodeURIComponent(orderId)}`, {
    token,
    signal,
  });
}

export function cancelOrder(
  token: string,
  orderId: string,
  payload: CancelOrderRequest = {},
  signal?: AbortSignal,
): Promise<OrderResponse> {
  return apiRequest<OrderResponse>(`/api/orders/${encodeURIComponent(orderId)}/cancel`, {
    method: "POST",
    token,
    body: payload,
    signal,
  });
}

export function advanceOrderStatus(
  token: string,
  orderId: string,
  signal?: AbortSignal,
): Promise<OrderResponse> {
  return apiRequest<OrderResponse>(`/api/orders/${encodeURIComponent(orderId)}/advance`, {
    method: "POST",
    token,
    signal,
  });
}
