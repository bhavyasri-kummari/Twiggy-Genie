import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import type {
  CartResponse,
  OrderPreviewResponse,
  OrderResponse,
  RestaurantMenuResponse,
  RestaurantSummary,
} from "../api/types";

function jsonResp(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const RAW_CONF_SECRET = "conf_secret_token_do_not_persist_987654";

const OPEN_RESTAURANT: RestaurantSummary = {
  id: "R001",
  name: "Spice Garden",
  city: "Hyderabad",
  cuisine: "South Indian",
  rating: 4.6,
  price_band: 2,
  open_hours: "09:00-23:00",
  is_open: true,
  dataset_is_open: true,
  open_hours_enforced: false,
  lat: 17.385,
  lng: 78.4867,
  distance_km: 2.1,
  travel_minutes_estimate: 12,
  untrusted_description: {
    text: "Authentic meals.",
    trust_level: "untrusted",
    source: "merchant",
  },
};

const ADDRESS = {
  id: "addr-1",
  label: "Home",
  address_line: "12 Jubilee Hills",
  city: "Hyderabad",
  lat: 17.431,
  lng: 78.407,
  is_default: true,
};

function makeEmptyCart(): CartResponse {
  return {
    cart_id: null,
    version: 0,
    restaurant: null,
    items: [],
    subtotal: 0,
    delivery_fee: 0,
    tax: 0,
    tax_rate_percent: 5,
    total: 0,
    prep_minutes: null,
    travel_minutes: null,
    eta_minutes: null,
    safety_status: "safe",
    safety_warnings: [],
    supported_allergen_taxonomy: ["dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"],
    allergen_notice: "Only 7 dataset allergens are tracked.",
  };
}

function makeFilledCart(quantity: number, unitPrice = 250, version = 2): CartResponse {
  const subtotal = unitPrice * quantity;
  const deliveryFee = 40;
  const tax = Math.round(subtotal * 0.05);
  return {
    cart_id: "cart-1",
    version,
    restaurant: OPEN_RESTAURANT,
    items: [
      {
        id: "ci-1",
        dish_id: "D001",
        restaurant_id: "R001",
        name: "Paneer Biryani",
        veg_type: "veg",
        jain_friendly: false,
        spice_level: 2,
        allergens: ["dairy"],
        quantity,
        unit_price: unitPrice,
        line_subtotal: subtotal,
        prep_minutes: 20,
        safety_status: "safe",
        profile_safe: true,
        diet_compatible: true,
        allergen_conflicts: [],
        unverified_allergens: [],
        allergen_metadata_empty: false,
        safety_flags: [],
      },
    ],
    subtotal,
    delivery_fee: deliveryFee,
    tax,
    tax_rate_percent: 5,
    total: subtotal + deliveryFee + tax,
    prep_minutes: 20,
    travel_minutes: 12,
    eta_minutes: 32,
    safety_status: "safe",
    safety_warnings: [],
    supported_allergen_taxonomy: ["dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"],
    allergen_notice: "Only 7 dataset allergens are tracked.",
  };
}

function makePreview(cart: CartResponse, expiresOffsetMs = 600_000): OrderPreviewResponse {
  const requiresReconfirm = cart.total > 2000;
  return {
    confirmation_id: RAW_CONF_SECRET,
    confirmation_status: "pending",
    expires_at: new Date(Date.now() + expiresOffsetMs).toISOString(),
    cart_id: cart.cart_id ?? "cart-1",
    cart_version: cart.version,
    cart_hash: "hash-abc",
    restaurant: OPEN_RESTAURANT,
    delivery_address: ADDRESS,
    items: cart.items.map((item) => ({
      dish_id: item.dish_id,
      name: item.name,
      quantity: item.quantity,
      unit_price: item.unit_price,
      line_subtotal: item.line_subtotal,
      veg_type: item.veg_type,
      jain_friendly: item.jain_friendly,
      allergens: item.allergens,
      safety_status: item.safety_status,
      profile_safe: item.profile_safe,
      allergen_metadata_empty: item.allergen_metadata_empty,
      safety_flags: item.safety_flags,
    })),
    subtotal: cart.subtotal,
    delivery_fee: cart.delivery_fee,
    tax: cart.tax,
    tax_rate_percent: cart.tax_rate_percent,
    total: cart.total,
    prep_minutes: 20,
    travel_minutes: 12,
    eta_minutes: 32,
    requires_reconfirmation: requiresReconfirm,
    reconfirmation_threshold_inr: 2000,
    budget_exceeded: false,
    safety_status: "safe",
    safety_warnings: requiresReconfirm
      ? ["Order total exceeds INR 2000. Two explicit confirmations required."]
      : [],
    supported_allergen_taxonomy: ["dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"],
    allergen_notice: "Only 7 dataset allergens are tracked.",
  };
}

function makeOrder(
  id: string,
  cart: CartResponse,
  status: OrderResponse["status"] = "placed",
  cancelReason: string | null = null,
): OrderResponse {
  return {
    id,
    status,
    restaurant_id: OPEN_RESTAURANT.id,
    restaurant_name: OPEN_RESTAURANT.name,
    delivery_address: ADDRESS,
    items: cart.items.map((i) => ({
      dish_id: i.dish_id,
      name: i.name,
      quantity: i.quantity,
      unit_price: i.unit_price,
      line_subtotal: i.line_subtotal,
    })),
    subtotal: cart.subtotal,
    delivery_fee: cart.delivery_fee,
    tax: cart.tax,
    total: cart.total,
    prep_minutes: 20,
    travel_minutes: 12,
    eta_minutes: 32,
    cancel_reason: cancelReason,
    already_cancelled: false,
    refund_status: status === "cancelled" ? "processed" : "not_applicable",
    refund:
      status === "cancelled"
        ? {
            id: `rfnd-${id}`,
            order_id: id,
            amount: cart.total,
            currency: "INR",
            status: "processed",
            processor: "simulated_local",
            reference_id: "rfnd_sim_0123456789abcdef",
            is_simulated: true,
            reason: cancelReason,
            failure_reason: null,
            note: "Simulated local refund processed (no real payment gateway or bank transfer executed).",
            created_at: new Date().toISOString(),
            processed_at: new Date().toISOString(),
          }
        : null,
    created_at: new Date().toISOString(),
    updated_at: new Date().toISOString(),
  };
}

const MENU_RESP: RestaurantMenuResponse = {
  restaurant: OPEN_RESTAURANT,
  items: [
    {
      id: "D001",
      restaurant_id: "R001",
      name: "Paneer Biryani",
      veg_type: "veg",
      jain_friendly: false,
      spice_level: 2,
      allergens: ["dairy"],
      price: 250,
      prep_minutes: 20,
      rating: 4.6,
      travel_minutes_estimate: 12,
      eta_minutes_estimate: 32,
      safety_status: "safe",
      profile_safe: true,
      diet_compatible: true,
      allergen_conflicts: [],
      unverified_allergens: [],
      allergen_metadata_empty: false,
      safety_flags: [],
    },
  ],
  total: 1,
  limit: 20,
  offset: 0,
  has_more: false,
  applied_diet: "veg",
  applied_excluded_allergens: [],
  user_unverified_allergens: [],
  supported_allergen_taxonomy: ["dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"],
  allergen_notice: "Only 7 dataset allergens are tracked.",
};

function baseHandlers(url: string) {
  if (url.endsWith("/api/health")) {
    return jsonResp(200, {
      status: "ok",
      app_name: "Twiggy Genie",
      env: "test",
      database_dialect: "sqlite",
      database_status: "ok",
      tax_rate_percent: 5,
      eval_token_enabled: true,
    });
  }
  if (url.endsWith("/api/auth/me")) {
    return jsonResp(200, {
      id: "u-1",
      diet: "veg",
      allergens: [],
      unverified_allergens: [],
      default_city: "Hyderabad",
      default_budget: 3000,
      is_eval_user: true,
      default_address: ADDRESS,
    });
  }
  return null;
}

async function signIn() {
  render(<App />);
  fireEvent.click(await screen.findByRole("button", { name: /Existing Token/i }));
  fireEvent.change(screen.getByLabelText(/Bearer JWT/i), { target: { value: "valid-jwt" } });
  fireEvent.click(screen.getByRole("button", { name: /Verify & Continue/i }));
  expect(await screen.findByText("Your Profile")).toBeInTheDocument();
}

describe("Stage M5-C Cart Management, Confirmation & Orders", () => {
  afterEach(() => {
    window.localStorage.clear();
    window.sessionStorage.clear();
    vi.restoreAllMocks();
  });

  it("supports empty cart, add/update/remove, backend errors, and explicit standard order placement", async () => {
    let cartState = makeEmptyCart();
    let placedOrder: OrderResponse | null = null;
    const confirmCalls: Array<{ confirmation_id: string; reconfirm: boolean }> = [];
    const placeCalls: Array<{ confirmation_id: string; idempotency_key?: string }> = [];
    const consoleSpy = vi.spyOn(console, "log").mockImplementation(() => {});
    let failUpdateOnce = true;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      const base = baseHandlers(url);
      if (base) return base;

      if (url.startsWith("/api/restaurants/R001/menu")) return jsonResp(200, MENU_RESP);
      if (url.startsWith("/api/restaurants/R001")) return jsonResp(200, OPEN_RESTAURANT);
      if (url.startsWith("/api/restaurants")) {
        return jsonResp(200, {
          items: [OPEN_RESTAURANT],
          total: 1,
          limit: 12,
          offset: 0,
          has_more: false,
          availability_policy: "is_open_flag",
        });
      }

      if (url === "/api/cart" && method === "GET") return jsonResp(200, cartState);
      if (url === "/api/cart/items" && method === "POST") {
        cartState = makeFilledCart(1, 250, 2);
        return jsonResp(200, cartState);
      }
      if (url === "/api/cart/items/D001" && method === "PATCH") {
        if (failUpdateOnce) {
          failUpdateOnce = false;
          return jsonResp(409, {
            error: { code: "QUANTITY_ERROR", message: "Temporary cart conflict." },
          });
        }
        const body = JSON.parse(String(init?.body)) as { quantity: number };
        cartState = makeFilledCart(body.quantity, 250, cartState.version + 1);
        return jsonResp(200, cartState);
      }
      if (url === "/api/cart/items/D001" && method === "DELETE") {
        cartState = makeEmptyCart();
        return jsonResp(200, cartState);
      }
      if (url === "/api/orders/preview" && method === "POST") {
        return jsonResp(200, makePreview(cartState));
      }
      if (url === "/api/orders/confirm" && method === "POST") {
        const body = JSON.parse(String(init?.body)) as {
          confirmation_id: string;
          reconfirm: boolean;
        };
        confirmCalls.push(body);
        return jsonResp(200, {
          confirmation_status: "confirmed",
          user_confirmed: true,
          user_reconfirmed: false,
          requires_reconfirmation: false,
          ready_to_place: true,
          expires_at: new Date(Date.now() + 600_000).toISOString(),
          quoted_total: cartState.total,
          message: "Order confirmed and ready to place.",
        });
      }
      if (url === "/api/orders" && method === "POST") {
        const body = JSON.parse(String(init?.body)) as {
          confirmation_id: string;
          idempotency_key?: string;
        };
        placeCalls.push(body);
        placedOrder = makeOrder("ORD-1001", cartState, "placed");
        cartState = makeEmptyCart();
        return jsonResp(201, placedOrder);
      }
      if (url.startsWith("/api/orders") && method === "GET") {
        return jsonResp(200, {
          items: placedOrder ? [placedOrder] : [],
          total: placedOrder ? 1 : 0,
          limit: 10,
          offset: 0,
          has_more: false,
        });
      }
      return jsonResp(404, { error: { code: "NOT_FOUND", message: "Not found" } });
    });

    await signIn();

    // Open empty cart drawer
    fireEvent.click(screen.getByRole("button", { name: /Cart items: 0/i }));
    expect(await screen.findByText("Your cart is empty")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Close cart/i }));

    // Add item from menu
    fireEvent.click(screen.getByRole("button", { name: /^Restaurants$/i }));
    fireEvent.click(await screen.findByRole("button", { name: /View Menu/i }));
    fireEvent.click(await screen.findByRole("button", { name: /Add to Cart/i }));
    expect(await screen.findByText(/Added "Paneer Biryani" to your cart/i)).toBeInTheDocument();

    // Open cart, verify backend error handling on update, then successful update
    fireEvent.click(screen.getByRole("button", { name: /Open Cart/i }));
    const drawer = await screen.findByRole("dialog", { name: "Your Cart" });
    fireEvent.click(within(drawer).getByRole("button", { name: /Increase quantity/i }));
    expect(await within(drawer).findByText(/Temporary cart conflict/i)).toBeInTheDocument();

    fireEvent.click(within(drawer).getByRole("button", { name: /Increase quantity/i }));
    await waitFor(() => {
      expect(within(drawer).getByText("INR 565")).toBeInTheDocument();
    });

    // Preview order (backend-calculated subtotal 500 + fee 40 + tax 25 = 565)
    fireEvent.click(within(drawer).getByRole("button", { name: /^Preview Order$/i }));
    const modal = await screen.findByRole("dialog", { name: "Order Confirmation" });
    expect(within(modal).getByText("INR 565")).toBeInTheDocument();

    // Security check: raw confirmation ID must never appear in DOM, storage, or logs
    expect(document.body.textContent).not.toContain(RAW_CONF_SECRET);
    expect(window.localStorage.length).toBe(0);
    expect(window.sessionStorage.length).toBe(0);
    expect(JSON.stringify(consoleSpy.mock.calls)).not.toContain(RAW_CONF_SECRET);

    // Explicit confirm then explicit place (never automatic)
    expect(confirmCalls).toHaveLength(0);
    expect(placeCalls).toHaveLength(0);
    fireEvent.click(within(modal).getByRole("button", { name: /^Confirm Order$/i }));
    const placeBtn = await within(modal).findByRole("button", { name: /Place Order \(INR 565\)/i });
    expect(confirmCalls).toEqual([{ confirmation_id: RAW_CONF_SECRET, reconfirm: false }]);
    expect(placeCalls).toHaveLength(0);

    fireEvent.click(placeBtn);
    expect(await screen.findByText(/Order placed successfully/i)).toBeInTheDocument();
    expect(placeCalls).toHaveLength(1);
    expect(placeCalls[0].confirmation_id).toBe(RAW_CONF_SECRET);
    expect(placeCalls[0].idempotency_key).toBeTruthy();

    // Pending confirmation cleared after placement
    expect(screen.queryByRole("dialog", { name: "Order Confirmation" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Confirmation pending/i })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Cart items: 0/i })).toBeInTheDocument();
  });

  it("requires separate explicit reconfirmation for orders above INR 2,000 and clears state on logout", async () => {
    const highValueCart = makeFilledCart(9, 250, 3); // subtotal 2250, fee 40, tax 113, total 2403
    const confirmCalls: Array<{ reconfirm: boolean }> = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      const base = baseHandlers(url);
      if (base) return base;

      if (url === "/api/cart" && method === "GET") return jsonResp(200, highValueCart);
      if (url === "/api/orders/preview" && method === "POST") {
        return jsonResp(200, makePreview(highValueCart));
      }
      if (url === "/api/orders/confirm" && method === "POST") {
        const body = JSON.parse(String(init?.body)) as { reconfirm: boolean };
        confirmCalls.push({ reconfirm: body.reconfirm });
        if (!body.reconfirm) {
          return jsonResp(200, {
            confirmation_status: "confirmed",
            user_confirmed: true,
            user_reconfirmed: false,
            requires_reconfirmation: true,
            ready_to_place: false,
            expires_at: new Date(Date.now() + 600_000).toISOString(),
            quoted_total: highValueCart.total,
            message: "Initial confirmation recorded. Explicit reconfirmation is required.",
          });
        }
        return jsonResp(200, {
          confirmation_status: "reconfirmed",
          user_confirmed: true,
          user_reconfirmed: true,
          requires_reconfirmation: true,
          ready_to_place: true,
          expires_at: new Date(Date.now() + 600_000).toISOString(),
          quoted_total: highValueCart.total,
          message: "High-value order reconfirmed and ready to place.",
        });
      }
      return jsonResp(404, { error: { code: "NOT_FOUND", message: "Not found" } });
    });

    await signIn();
    fireEvent.click(await screen.findByRole("button", { name: /Cart items: 9/i }));
    const drawer = await screen.findByRole("dialog", { name: "Your Cart" });
    fireEvent.click(within(drawer).getByRole("button", { name: /^Preview Order$/i }));

    const modal = await screen.findByRole("dialog", { name: "Order Confirmation" });
    expect(within(modal).getByText(/High-value order protection/i)).toBeInTheDocument();

    // Step 1: Confirm
    fireEvent.click(within(modal).getByRole("button", { name: /^Confirm Order$/i }));
    const reconfirmBtn = await within(modal).findByRole("button", {
      name: /Reconfirm Order \(INR 2403\)/i,
    });
    expect(within(modal).queryByRole("button", { name: /Place Order/i })).not.toBeInTheDocument();
    expect(confirmCalls).toEqual([{ reconfirm: false }]);

    // Step 2: Separate explicit reconfirmation
    fireEvent.click(reconfirmBtn);
    expect(
      await within(modal).findByRole("button", { name: /Place Order \(INR 2403\)/i }),
    ).toBeInTheDocument();
    expect(confirmCalls).toEqual([{ reconfirm: false }, { reconfirm: true }]);

    // Close modal without placing, then Sign Out clears pending confirmation state
    fireEvent.click(within(modal).getByRole("button", { name: /^Cancel$/i }));
    expect(screen.queryByRole("button", { name: /Confirmation pending/i })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Sign Out/i }));
    expect(await screen.findByRole("button", { name: /Eval Profile/i })).toBeInTheDocument();
    expect(window.localStorage.length).toBe(0);
    expect(window.sessionStorage.length).toBe(0);
  });

  it("blocks expired/rejected confirmations and handles cart mutation invalidation", async () => {
    let cartState = makeFilledCart(1, 250, 2);

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      const base = baseHandlers(url);
      if (base) return base;

      if (url === "/api/cart" && method === "GET") return jsonResp(200, cartState);
      if (url === "/api/cart/items/D001" && method === "DELETE") {
        cartState = makeEmptyCart();
        return jsonResp(200, cartState);
      }
      if (url === "/api/orders/preview" && method === "POST") {
        return jsonResp(200, makePreview(cartState, 600_000));
      }
      if (url === "/api/orders/confirm" && method === "POST") {
        return jsonResp(410, {
          error: {
            code: "CONFIRMATION_EXPIRED",
            message: "This confirmation has expired. Preview the order again.",
          },
        });
      }
      return jsonResp(404, { error: { code: "NOT_FOUND", message: "Not found" } });
    });

    await signIn();
    fireEvent.click(await screen.findByRole("button", { name: /Cart items: 1/i }));
    fireEvent.click(await screen.findByRole("button", { name: /^Preview Order$/i }));

    const modal = await screen.findByRole("dialog", { name: "Order Confirmation" });
    fireEvent.click(within(modal).getByRole("button", { name: /^Confirm Order$/i }));
    expect(await within(modal).findByText(/CONFIRMATION_EXPIRED/i)).toBeInTheDocument();
    expect(within(modal).getByRole("button", { name: /Close & Re-Preview/i })).toBeInTheDocument();
    expect(within(modal).queryByRole("button", { name: /Place Order/i })).not.toBeInTheDocument();

    // Removing the item clears cart and ensures stale confirmation is gone
    fireEvent.click(within(modal).getByRole("button", { name: /Close & Re-Preview/i }));
    fireEvent.click(screen.getByRole("button", { name: /Cart items: 1/i }));
    fireEvent.click(await screen.findByRole("button", { name: /Remove Paneer Biryani/i }));
    expect(await screen.findByText("Your cart is empty")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Confirmation pending/i })).not.toBeInTheDocument();
  });

  it("displays order history, tracks status, shows no-refund notice, and handles cancellation", async () => {
    const sampleCart = makeFilledCart(2, 250, 2);
    let orderState = makeOrder("ORD-2001", sampleCart, "placed");
    let failCancelOnce = true;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      const base = baseHandlers(url);
      if (base) return base;

      if (url === "/api/cart") return jsonResp(200, makeEmptyCart());
      if (url.startsWith("/api/orders/ORD-2001/cancel") && method === "POST") {
        if (failCancelOnce) {
          failCancelOnce = false;
          return jsonResp(409, {
            error: {
              code: "ORDER_NOT_CANCELLABLE",
              message: "Order cannot be cancelled right now.",
            },
          });
        }
        const body = JSON.parse(String(init?.body)) as { reason?: string | null };
        orderState = makeOrder("ORD-2001", sampleCart, "cancelled", body.reason ?? null);
        return jsonResp(200, orderState);
      }
      if (url === "/api/orders/ORD-2001" && method === "GET") {
        return jsonResp(200, orderState);
      }
      if (url.startsWith("/api/orders") && method === "GET") {
        return jsonResp(200, {
          items: [orderState],
          total: 1,
          limit: 10,
          offset: 0,
          has_more: false,
        });
      }
      return jsonResp(404, { error: { code: "NOT_FOUND", message: "Not found" } });
    });

    await signIn();
    fireEvent.click(screen.getByRole("button", { name: /^Orders$/i }));
    fireEvent.click(await screen.findByRole("button", { name: /ORD-2001/i }));

    expect(await screen.findByLabelText("Order tracking progress")).toBeInTheDocument();
    expect(screen.getByText(/simulated local full refund/i)).toBeInTheDocument();

    // Explicit cancellation dialog + error handling
    fireEvent.click(screen.getByRole("button", { name: /^Cancel Order$/i }));
    const cancelDialog = await screen.findByRole("dialog", {
      name: "Confirm Order Cancellation",
    });
    fireEvent.change(within(cancelDialog).getByLabelText(/Reason for cancellation/i), {
      target: { value: "Ordered by mistake" },
    });
    fireEvent.click(within(cancelDialog).getByRole("button", { name: /Confirm Cancellation/i }));
    expect(await within(cancelDialog).findByText(/ORDER_NOT_CANCELLABLE/i)).toBeInTheDocument();

    // Retry cancellation succeeds and shows simulated refund status + reference ID
    fireEvent.click(within(cancelDialog).getByRole("button", { name: /Confirm Cancellation/i }));
    expect(await screen.findByText(/Order Cancelled/i)).toBeInTheDocument();
    expect(screen.getByText(/Reason: Ordered by mistake/i)).toBeInTheDocument();
    expect(screen.getByText(/processed \(simulated\)/i)).toBeInTheDocument();
    expect(screen.getByText(/rfnd_sim_0123456789abcdef/i)).toBeInTheDocument();
  });
});
