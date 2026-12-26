import { apiRequest } from "./client";
import type {
  AuthTokenResponse,
  EvalTokenRequest,
  EvalTokenResponse,
  HealthResponse,
  LoginRequest,
  RegisterRequest,
  UpdateProfileRequest,
  UserProfileResponse,
} from "./types";

export function getHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return apiRequest<HealthResponse>("/api/health", {
    requiresAuth: false,
    signal,
  });
}

export function registerUser(
  payload: RegisterRequest,
  signal?: AbortSignal,
): Promise<AuthTokenResponse> {
  return apiRequest<AuthTokenResponse>("/api/auth/register", {
    method: "POST",
    body: payload,
    requiresAuth: false,
    signal,
  });
}

export function loginUser(
  payload: LoginRequest,
  signal?: AbortSignal,
): Promise<AuthTokenResponse> {
  return apiRequest<AuthTokenResponse>("/api/auth/login", {
    method: "POST",
    body: payload,
    requiresAuth: false,
    signal,
  });
}

export function updateProfile(
  token: string,
  payload: UpdateProfileRequest,
  signal?: AbortSignal,
): Promise<UserProfileResponse> {
  return apiRequest<UserProfileResponse>("/api/profile", {
    method: "PATCH",
    token,
    body: payload,
    requiresAuth: true,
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
