import { apiRequest } from "./client";
import type {
  EvalTokenRequest,
  EvalTokenResponse,
  HealthResponse,
  UserProfileResponse,
} from "./types";

export function getHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return apiRequest<HealthResponse>("/api/health", {
    requiresAuth: false,
    signal,
  });
}

/**
 * Calls the challenge's isolated evaluation profile endpoint (`POST /api/eval/token`).
 * Note: This creates a fresh isolated eval user — it is NOT a production login/register API.
 */
export function createEvalToken(
  payload: EvalTokenRequest,
  signal?: AbortSignal,
): Promise<EvalTokenResponse> {
  return apiRequest<EvalTokenResponse>("/api/eval/token", {
    method: "POST",
    body: payload,
    requiresAuth: false,
    signal,
  });
}

export function getMe(token: string, signal?: AbortSignal): Promise<UserProfileResponse> {
  return apiRequest<UserProfileResponse>("/api/auth/me", {
    token,
    requiresAuth: true,
    signal,
  });
}
