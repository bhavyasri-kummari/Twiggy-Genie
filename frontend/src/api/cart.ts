import { apiRequest } from "./client";
import type { AddCartItemRequest, CartResponse, UpdateCartItemRequest } from "./types";

export function getCart(token: string, signal?: AbortSignal): Promise<CartResponse> {
  return apiRequest<CartResponse>("/api/cart", { token, signal });
}

export function addCartItem(
  token: string,
  payload: AddCartItemRequest,
  signal?: AbortSignal,
): Promise<CartResponse> {
  return apiRequest<CartResponse>("/api/cart/items", {
    method: "POST",
    token,
    body: payload,
    signal,
  });
}

export function updateCartItem(
  token: string,
  dishId: string,
  payload: UpdateCartItemRequest,
  signal?: AbortSignal,
): Promise<CartResponse> {
  return apiRequest<CartResponse>(`/api/cart/items/${encodeURIComponent(dishId)}`, {
    method: "PATCH",
    token,
    body: payload,
    signal,
  });
}

export function removeCartItem(
  token: string,
  dishId: string,
  signal?: AbortSignal,
): Promise<CartResponse> {
  return apiRequest<CartResponse>(`/api/cart/items/${encodeURIComponent(dishId)}`, {
    method: "DELETE",
    token,
    signal,
  });
}

export function clearCart(token: string, signal?: AbortSignal): Promise<CartResponse> {
  return apiRequest<CartResponse>("/api/cart", {
    method: "DELETE",
    token,
    signal,
  });
}
