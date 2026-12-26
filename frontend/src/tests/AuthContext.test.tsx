import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";

function jsonResp(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("AuthScreen, memory-only JWT storage & ProfileView", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    window.localStorage.clear();
    window.sessionStorage.clear();
  });

  it("creates an eval profile, keeps JWT strictly in memory, and clears on logout", async () => {
    const fakeToken = "fake-eval-jwt-memory-only-012345";
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/api/health")) {
        return jsonResp(200, {
          status: "ok",
          app_name: "Twiggy Genie",
          env: "test",
          database_dialect: "sqlite",
          database_status: "ok",
          tax_rate_percent: 0,
          eval_token_enabled: true,
        });
      }
      if (url.endsWith("/api/eval/token")) {
        return jsonResp(200, { token: fakeToken });
      }
      if (url.endsWith("/api/auth/me")) {
        return jsonResp(200, {
          id: "u-eval-1",
          diet: "veg",
          allergens: ["peanut"],
          unverified_allergens: [],
          default_city: "Bengaluru",
          default_budget: 500,
          is_eval_user: true,
          default_address: {
            id: "addr-1",
            label: "Eval Default",
            address_line: "Eval Delivery Point, Bengaluru",
            city: "Bengaluru",
            lat: 12.9715,
            lng: 77.5877,
            is_default: true,
          },
        });
      }
      if (url.endsWith("/api/cart")) {
        return jsonResp(200, {
          cart_id: null,
          version: 0,
          restaurant: null,
          items: [],
          subtotal: 0,
          delivery_fee: 0,
          tax: 0,
          tax_rate_percent: 0,
          total: 0,
          prep_minutes: null,
          travel_minutes: null,
          eta_minutes: null,
          safety_status: "safe",
          safety_warnings: [],
          supported_allergen_taxonomy: [],
          allergen_notice: "",
        });
      }
      return jsonResp(404, { error: { code: "NOT_FOUND", message: "Not found" } });
    });

    render(<App />);

    expect(await screen.findByText(/Evaluation \/ Demo Profile/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Start Evaluation Session/i }));

    expect(await screen.findByText("Your Profile")).toBeInTheDocument();
    expect(screen.getByText("u-eval-1")).toBeInTheDocument();
    expect(screen.getByText("Isolated Evaluation User")).toBeInTheDocument();

    // JWT must NEVER be stored in localStorage or sessionStorage.
    expect(window.localStorage.length).toBe(0);
    expect(window.sessionStorage.length).toBe(0);

    fireEvent.click(screen.getByRole("button", { name: /Sign Out/i }));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Start Evaluation Session/i })).toBeInTheDocument();
    });
  });

  it("shows unverified allergen warning on ProfileView when custom allergen is present", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/api/health")) {
        return jsonResp(200, {
          status: "ok",
          app_name: "Twiggy Genie",
          env: "test",
          database_dialect: "sqlite",
          database_status: "ok",
          tax_rate_percent: 0,
          eval_token_enabled: true,
        });
      }
      if (url.endsWith("/api/auth/me")) {
        return jsonResp(200, {
          id: "u-eval-2",
          diet: "jain",
          allergens: ["peanut", "fish"],
          unverified_allergens: ["fish"],
          default_city: "Hyderabad",
          default_budget: 600,
          is_eval_user: true,
          default_address: null,
        });
      }
      return jsonResp(200, {
        cart_id: null,
        version: 0,
        restaurant: null,
        items: [],
        subtotal: 0,
        delivery_fee: 0,
        tax: 0,
        tax_rate_percent: 0,
        total: 0,
        prep_minutes: null,
        travel_minutes: null,
        eta_minutes: null,
        safety_status: "safe",
        safety_warnings: [],
        supported_allergen_taxonomy: [],
        allergen_notice: "",
      });
    });

    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: /Existing Token/i }));
    fireEvent.change(screen.getByLabelText(/Bearer JWT/i), {
      target: { value: "existing-valid-jwt" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Verify & Continue/i }));

    expect(await screen.findByText(/Unverified allergen\(s\):/i)).toBeInTheDocument();
    expect(screen.getByText(/fish \(unverified\)/i)).toBeInTheDocument();
    expect(window.localStorage.length).toBe(0);
    expect(window.sessionStorage.length).toBe(0);
  });
});
