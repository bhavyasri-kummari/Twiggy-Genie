import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, apiRequest, setUnauthorizedHandler } from "../api/client";

describe("apiRequest client", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    setUnauthorizedHandler(null);
  });

  it("rejects protected calls when token is missing without calling fetch", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    await expect(apiRequest("/api/auth/me", { token: null })).rejects.toMatchObject({
      code: "AUTHENTICATION_REQUIRED",
      status: 401,
    });
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("attaches Bearer header and parses backend error envelope", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({ error: { code: "DIET_CONFLICT", message: "Blocked by diet." } }),
        { status: 409, headers: { "Content-Type": "application/json" } },
      ),
    );

    await expect(
      apiRequest("/api/cart/items", {
        method: "POST",
        token: "jwt-in-memory",
        body: { dish_id: "D0001" },
      }),
    ).rejects.toEqual(new ApiError("DIET_CONFLICT", "Blocked by diet.", 409));

    const [, init] = fetchSpy.mock.calls[0];
    expect((init?.headers as Record<string, string>).Authorization).toBe("Bearer jwt-in-memory");
  });

  it("invokes unauthorized handler on 401 responses", async () => {
    const onUnauth = vi.fn();
    setUnauthorizedHandler(onUnauth);
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({ error: { code: "TOKEN_EXPIRED", message: "Expired." } }),
        { status: 401, headers: { "Content-Type": "application/json" } },
      ),
    );

    await expect(apiRequest("/api/auth/me", { token: "expired-jwt" })).rejects.toMatchObject({
      code: "TOKEN_EXPIRED",
      status: 401,
    });
    expect(onUnauth).toHaveBeenCalledTimes(1);
  });
});
