/**
 * Typed HTTP client for the Twiggy Genie FastAPI backend.
 *
 * Security invariants:
 * - Reads bearer token strictly from memory callback (never localStorage/sessionStorage).
 * - Never logs bearer tokens or raw confirmation IDs.
 * - Normalizes backend `{ error: { code, message, details } }` into ApiError.
 */

import type { ErrorResponse } from "./types";

export class ApiError extends Error {
  readonly code: string;
  readonly status: number;
  readonly details?: unknown;

  constructor(code: string, message: string, status: number, details?: unknown) {
    super(message);
    this.name = "ApiError";
    this.code = code;
    this.status = status;
    this.details = details;
  }
}

export interface RequestOptions {
  method?: "GET" | "POST" | "PATCH" | "DELETE";
  body?: unknown;
  query?: Record<string, string | number | boolean | string[] | null | undefined>;
  token?: string | null;
  requiresAuth?: boolean;
  signal?: AbortSignal;
}

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/+$/, "");

type UnauthorizedHandler = () => void;

let onUnauthorizedCallback: UnauthorizedHandler | null = null;

export function setUnauthorizedHandler(handler: UnauthorizedHandler | null): void {
  onUnauthorizedCallback = handler;
}

function buildUrl(
  path: string,
  query?: Record<string, string | number | boolean | string[] | null | undefined>,
): string {
  const url = `${API_BASE_URL}${path}`;
  if (!query) {
    return url;
  }
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === undefined || value === null || value === "") {
      continue;
    }
    if (Array.isArray(value)) {
      for (const item of value) {
        if (item !== "") {
          params.append(key, item);
        }
      }
    } else {
      params.append(key, String(value));
    }
  }
  const qs = params.toString();
  return qs ? `${url}?${qs}` : url;
}

function parseErrorPayload(raw: unknown, status: number): ApiError {
  if (raw && typeof raw === "object" && "error" in raw) {
    const errObj = (raw as Partial<ErrorResponse>).error;
    if (errObj && typeof errObj === "object") {
      return new ApiError(
        typeof errObj.code === "string" ? errObj.code : `HTTP_${status}`,
        typeof errObj.message === "string" ? errObj.message : "Request failed.",
        status,
        errObj.details,
      );
    }
  }
  return new ApiError(`HTTP_${status}`, "Request failed. Please try again.", status);
}

export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const {
    method = "GET",
    body,
    query,
    token = null,
    requiresAuth = true,
    signal,
  } = options;

  if (requiresAuth && (!token || !token.trim())) {
    throw new ApiError(
      "AUTHENTICATION_REQUIRED",
      "You must sign in before calling this endpoint.",
      401,
    );
  }

  const headers: Record<string, string> = {
    Accept: "application/json",
  };
  if (token && token.trim()) {
    headers.Authorization = `Bearer ${token.trim()}`;
  }
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
  }

  let response: Response;
  try {
    response = await fetch(buildUrl(path, query), {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal,
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw new ApiError("REQUEST_ABORTED", "Request was cancelled.", 0);
    }
    throw new ApiError(
      "NETWORK_ERROR",
      "Unable to reach the Twiggy Genie backend. Make sure FastAPI is running on port 8000.",
      0,
    );
  }

  let parsedBody: unknown = null;
  const contentType = response.headers.get("content-type") ?? "";
  if (contentType.includes("application/json")) {
    try {
      parsedBody = await response.json();
    } catch {
      parsedBody = null;
    }
  }

  if (!response.ok) {
    const apiErr = parseErrorPayload(parsedBody, response.status);
    if (response.status === 401 && requiresAuth && onUnauthorizedCallback) {
      onUnauthorizedCallback();
    }
    throw apiErr;
  }

  return parsedBody as T;
}
