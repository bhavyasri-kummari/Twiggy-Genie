/**
 * Strictly memory-only authentication context.
 *
 * Security invariants:
 * - Bearer JWT is stored exclusively in React state (`useState`), NEVER in
 *   localStorage, sessionStorage, cookies, URL params, or console logs.
 * - Reloading the page intentionally clears the session and returns to AuthScreen.
 * - Any 401 from a protected API call clears the token and profile immediately.
 */

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { createEvalToken, getHealth, getMe, loginUser, registerUser, updateProfile } from "../api/auth";
import { ApiError, setUnauthorizedHandler } from "../api/client";
import type {
  EvalTokenRequest,
  HealthResponse,
  LoginRequest,
  RegisterRequest,
  UpdateProfileRequest,
  UserProfileResponse,
} from "../api/types";

export interface AuthContextValue {
  token: string | null;
  profile: UserProfileResponse | null;
  health: HealthResponse | null;
  healthError: string | null;
  isLoading: boolean;
  error: ApiError | null;
  createEvalProfile: (payload: EvalTokenRequest) => Promise<void>;
  registerAccount: (payload: RegisterRequest) => Promise<void>;
  loginAccount: (payload: LoginRequest) => Promise<void>;
  saveProfilePreferences: (payload: UpdateProfileRequest) => Promise<void>;
  signInWithToken: (rawToken: string) => Promise<void>;
  refreshProfile: () => Promise<void>;
  logout: () => void;
  clearError: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [token, setToken] = useState<string | null>(null);
  const [profile, setProfile] = useState<UserProfileResponse | null>(null);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  const logout = useCallback(() => {
    setToken(null);
    setProfile(null);
    setError(null);
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(() => {
      setToken(null);
      setProfile(null);
      setError(
        new ApiError(
          "SESSION_EXPIRED",
          "Your session expired or was rejected. Please authenticate again.",
          401,
        ),
      );
    });
    return () => setUnauthorizedHandler(null);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    getHealth(controller.signal)
      .then((data) => {
        setHealth(data);
        setHealthError(null);
      })
      .catch((err) => {
        if (err instanceof ApiError && err.code === "REQUEST_ABORTED") return;
        setHealth(null);
        setHealthError(err instanceof Error ? err.message : "Backend health check failed.");
      });
    return () => controller.abort();
  }, []);

  const signInWithToken = useCallback(async (rawToken: string) => {
    const cleaned = rawToken.trim();
    if (!cleaned) {
      setError(new ApiError("VALIDATION_ERROR", "Please paste a valid Bearer token.", 422));
      return;
    }
    setIsLoading(true);
    setError(null);
    try {
      const me = await getMe(cleaned);
      setToken(cleaned);
      setProfile(me);
    } catch (err) {
      setToken(null);
      setProfile(null);
      setError(
        err instanceof ApiError
          ? err
          : new ApiError("AUTHENTICATION_REQUIRED", "Unable to verify Bearer token.", 401),
      );
      throw err;
    } finally {
      setIsLoading(false);
    }
  }, []);

  const createEvalProfile = useCallback(async (payload: EvalTokenRequest) => {
    setIsLoading(true);
    setError(null);
    try {
      const tokResp = await createEvalToken(payload);
      const me = await getMe(tokResp.token);
      setToken(tokResp.token);
      setProfile(me);
    } catch (err) {
      setToken(null);
      setProfile(null);
      setError(
        err instanceof ApiError
          ? err
          : new ApiError("EVAL_TOKEN_ERROR", "Unable to create evaluation profile.", 500),
      );
      throw err;
    } finally {
      setIsLoading(false);
    }
  }, []);

  const registerAccount = useCallback(async (payload: RegisterRequest) => {
    setIsLoading(true);
    setError(null);
    try {
      const resp = await registerUser(payload);
      setToken(resp.token);
      setProfile(resp.user);
    } catch (err) {
      setToken(null);
      setProfile(null);
      setError(
        err instanceof ApiError
          ? err
          : new ApiError("REGISTER_ERROR", "Unable to register account.", 500),
      );
      throw err;
    } finally {
      setIsLoading(false);
    }
  }, []);

  const loginAccount = useCallback(async (payload: LoginRequest) => {
    setIsLoading(true);
    setError(null);
    try {
      const resp = await loginUser(payload);
      setToken(resp.token);
      setProfile(resp.user);
    } catch (err) {
      setToken(null);
      setProfile(null);
      setError(
        err instanceof ApiError
          ? err
          : new ApiError("LOGIN_ERROR", "Unable to sign in.", 401),
      );
      throw err;
    } finally {
      setIsLoading(false);
    }
  }, []);

  const saveProfilePreferences = useCallback(
    async (payload: UpdateProfileRequest) => {
      if (!token) return;
      setIsLoading(true);
      setError(null);
      try {
        const updated = await updateProfile(token, payload);
        setProfile(updated);
      } catch (err) {
        setError(
          err instanceof ApiError
            ? err
            : new ApiError("PROFILE_UPDATE_ERROR", "Unable to update profile.", 500),
        );
        throw err;
      } finally {
        setIsLoading(false);
      }
    },
    [token],
  );

  const refreshProfile = useCallback(async () => {
    if (!token) return;
    setIsLoading(true);
    setError(null);
    try {
      const me = await getMe(token);
      setProfile(me);
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err);
      }
    } finally {
      setIsLoading(false);
    }
  }, [token]);

  const clearError = useCallback(() => setError(null), []);

  const value = useMemo<AuthContextValue>(
    () => ({
      token,
      profile,
      health,
      healthError,
      isLoading,
      error,
      createEvalProfile,
      registerAccount,
      loginAccount,
      saveProfilePreferences,
      signInWithToken,
      refreshProfile,
      logout,
      clearError,
    }),
    [
      token,
      profile,
      health,
      healthError,
      isLoading,
      error,
      createEvalProfile,
      registerAccount,
      loginAccount,
      saveProfilePreferences,
      signInWithToken,
      refreshProfile,
      logout,
      clearError,
    ],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside <AuthProvider>.");
  }
  return ctx;
}
