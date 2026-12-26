import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  Clock,
  Flame,
  Info,
  MapPin,
  ShieldAlert,
  ShoppingBag,
  Star,
  UtensilsCrossed,
} from "lucide-react";
import { addCartItem } from "../../api/cart";
import { ApiError } from "../../api/client";
import { getMenu, getRestaurant, type MenuQueryParams } from "../../api/restaurants";
import {
  DATASET_ALLERGEN_TAXONOMY,
  SUPPORTED_DIETS,
  type DietType,
  type DishMenuItem,
  type RestaurantMenuResponse,
  type RestaurantSummary,
  type VegType,
} from "../../api/types";
import { useAuth } from "../../state/AuthContext";
import { useCart } from "../../state/CartContext";
import { EmptyState, ErrorBanner, LoadingSpinner, SafetyBadge } from "../common/UI";

const MENU_PAGE_SIZE = 20;

function VegBadge({ vegType, jainFriendly }: { vegType: VegType; jainFriendly: boolean }) {
  const color =
    vegType === "veg"
      ? "bg-emerald-50 text-emerald-700 ring-emerald-200"
      : vegType === "egg"
        ? "bg-amber-50 text-amber-800 ring-amber-200"
        : "bg-rose-50 text-rose-700 ring-rose-200";
  const label = vegType === "veg" ? "Veg" : vegType === "egg" ? "Egg" : "Non-Veg";
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5">
      <span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ring-1 ${color}`}>
        {label}
      </span>
      {jainFriendly ? (
        <span className="rounded-full bg-teal-50 px-2 py-0.5 text-[11px] font-semibold text-teal-700 ring-1 ring-teal-200">
          Jain-friendly
        </span>
      ) : null}
    </span>
  );
}

function DishCard({
  dish,
  restaurantOpen,
  isAdding,
  onAddToCart,
}: {
  dish: DishMenuItem;
  restaurantOpen: boolean;
  isAdding: boolean;
  onAddToCart: (dish: DishMenuItem) => void;
}) {
  const orderingDisabled = !restaurantOpen || dish.safety_status === "unsafe" || !dish.diet_compatible;

  return (
    <article className="flex flex-col justify-between rounded-2xl border border-stone-200 bg-white p-4 shadow-xs">
      <div>
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0">
            <h4 className="text-sm font-bold text-stone-900">{dish.name}</h4>
            <p className="mt-0.5 font-mono text-[11px] text-stone-400">{dish.id}</p>
          </div>
          <p className="shrink-0 text-sm font-bold text-stone-900">INR {dish.price}</p>
        </div>

        <div className="mt-2.5 flex flex-wrap items-center gap-2">
          <VegBadge vegType={dish.veg_type} jainFriendly={dish.jain_friendly} />
          <SafetyBadge
            status={dish.safety_status}
            label={
              dish.safety_status === "safe"
                ? "Verified Safe (profile)"
                : dish.safety_status === "unverified"
                  ? "Unverified Safety"
                  : "Unsafe for Profile"
            }
          />
        </div>

        <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-stone-600">
          <span className="inline-flex items-center gap-1">
            <Flame className="h-3.5 w-3.5 text-orange-500" aria-hidden="true" />
            Spice {dish.spice_level}/5
          </span>
          <span className="inline-flex items-center gap-1">
            <Clock className="h-3.5 w-3.5 text-stone-400" aria-hidden="true" />
            {dish.prep_minutes}m prep
            {dish.eta_minutes_estimate !== null ? ` · ~${dish.eta_minutes_estimate}m ETA` : ""}
          </span>
          <span className="inline-flex items-center gap-1">
            <Star className="h-3.5 w-3.5 fill-amber-400 text-amber-400" aria-hidden="true" />
            {dish.rating.toFixed(1)}
          </span>
        </div>

        <div className="mt-3 text-xs">
          <span className="font-medium text-stone-700">Allergens: </span>
          {dish.allergens.length > 0 ? (
            <span className="text-stone-700">{dish.allergens.join(", ")}</span>
          ) : (
            <span className="text-amber-700">
              None listed (metadata empty — not proof of absence)
            </span>
          )}
        </div>

        {dish.allergen_conflicts.length > 0 ? (
          <p className="mt-1.5 text-xs font-medium text-red-700">
            Conflicts with profile allergen(s): {dish.allergen_conflicts.join(", ")}
          </p>
        ) : null}
        {!dish.diet_compatible ? (
          <p className="mt-1 text-xs font-medium text-red-700">
            Incompatible with your dietary profile.
          </p>
        ) : null}
        {dish.unverified_allergens.length > 0 ? (
          <p className="mt-1 text-xs text-amber-800">
            Unverified allergen(s): {dish.unverified_allergens.join(", ")}
          </p>
        ) : null}
        {dish.safety_flags.length > 0 ? (
          <div className="mt-2 flex flex-wrap gap-1">
            {dish.safety_flags.map((flag) => (
              <span
                key={flag}
                className="rounded bg-stone-100 px-1.5 py-0.5 font-mono text-[10px] text-stone-600"
              >
                {flag}
              </span>
            ))}
          </div>
        ) : null}
      </div>

      <div className="mt-4 border-t border-stone-100 pt-3">
        <button
          type="button"
          disabled={orderingDisabled || isAdding}
          onClick={() => onAddToCart(dish)}
          title={
            !restaurantOpen
              ? "Ordering disabled: restaurant is closed"
              : orderingDisabled
                ? "Ordering disabled: incompatible with your profile"
                : `Add ${dish.name} to cart`
          }
          className={
            orderingDisabled
              ? "w-full cursor-not-allowed rounded-lg border border-stone-200 bg-stone-100 px-3 py-1.5 text-xs font-medium text-stone-500"
              : "inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-brand-600 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-brand-700 disabled:opacity-60"
          }
        >
          {!restaurantOpen ? (
            "Restaurant Closed — Ordering Disabled"
          ) : orderingDisabled ? (
            "Blocked by Safety Profile"
          ) : isAdding ? (
            "Adding..."
          ) : (
            <>
              <ShoppingBag className="h-3.5 w-3.5" aria-hidden="true" />
              Add to Cart
            </>
          )}
        </button>
      </div>
    </article>
  );
}

export function MenuView({
  restaurantId,
  onBack,
}: {
  restaurantId: string;
  onBack: () => void;
}) {
  const { token } = useAuth();
  const { setCartState, openCartDrawer } = useCart();
  const [restaurant, setRestaurant] = useState<RestaurantSummary | null>(null);
  const [menu, setMenu] = useState<RestaurantMenuResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<ApiError | null>(null);
  const [addingDishId, setAddingDishId] = useState<string | null>(null);
  const [cartFeedback, setCartFeedback] = useState<string | null>(null);
  const [cartError, setCartError] = useState<ApiError | null>(null);
  const [pendingReplaceDish, setPendingReplaceDish] = useState<DishMenuItem | null>(null);

  const [query, setQuery] = useState("");
  const [diet, setDiet] = useState<DietType | "">("");
  const [vegType, setVegType] = useState<VegType | "">("");
  const [jainOnly, setJainOnly] = useState(false);
  const [applyProfileFilters, setApplyProfileFilters] = useState(true);
  const [excludeAllergens, setExcludeAllergens] = useState<string[]>([]);
  const [minPrice, setMinPrice] = useState("");
  const [maxPrice, setMaxPrice] = useState("");
  const [minSpice, setMinSpice] = useState("");
  const [maxSpice, setMaxSpice] = useState("");
  const [offset, setOffset] = useState(0);

  const toggleExclude = (alg: string) => {
    setOffset(0);
    setExcludeAllergens((prev) =>
      prev.includes(alg) ? prev.filter((a) => a !== alg) : [...prev, alg],
    );
  };

  const fetchDetailAndMenu = useCallback(
    async (signal?: AbortSignal) => {
      if (!token) return;
      setLoading(true);
      setError(null);
      const params: MenuQueryParams = {
        jain_only: jainOnly,
        apply_profile_filters: applyProfileFilters,
        limit: MENU_PAGE_SIZE,
        offset,
      };
      if (query.trim()) params.query = query.trim();
      if (diet) params.diet = diet;
      if (vegType) params.veg_type = vegType;
      if (excludeAllergens.length > 0) params.exclude_allergens = excludeAllergens;
      if (minPrice.trim()) params.min_price = Number.parseInt(minPrice.trim(), 10);
      if (maxPrice.trim()) params.max_price = Number.parseInt(maxPrice.trim(), 10);
      if (minSpice.trim()) params.min_spice = Number.parseInt(minSpice.trim(), 10);
      if (maxSpice.trim()) params.max_spice = Number.parseInt(maxSpice.trim(), 10);

      try {
        const [detailResp, menuResp] = await Promise.all([
          getRestaurant(token, restaurantId, signal),
          getMenu(token, restaurantId, params, signal),
        ]);
        setRestaurant(detailResp);
        setMenu(menuResp);
      } catch (err) {
        if (err instanceof ApiError && err.code === "REQUEST_ABORTED") return;
        setError(
          err instanceof ApiError
            ? err
            : new ApiError("MENU_FETCH_ERROR", "Unable to load restaurant menu.", 500),
        );
      } finally {
        setLoading(false);
      }
    },
    [
      token,
      restaurantId,
      query,
      diet,
      vegType,
      jainOnly,
      applyProfileFilters,
      excludeAllergens,
      minPrice,
      maxPrice,
      minSpice,
      maxSpice,
      offset,
    ],
  );

  useEffect(() => {
    const controller = new AbortController();
    void fetchDetailAndMenu(controller.signal);
    return () => controller.abort();
  }, [fetchDetailAndMenu]);

  const resetFilters = () => {
    setQuery("");
    setDiet("");
    setVegType("");
    setJainOnly(false);
    setApplyProfileFilters(true);
    setExcludeAllergens([]);
    setMinPrice("");
    setMaxPrice("");
    setMinSpice("");
    setMaxSpice("");
    setOffset(0);
  };

  const handleAddToCart = async (dish: DishMenuItem, replaceCart = false) => {
    if (!token) return;
    setAddingDishId(dish.id);
    setCartFeedback(null);
    setCartError(null);
    try {
      const updated = await addCartItem(token, {
        dish_id: dish.id,
        restaurant_id: dish.restaurant_id,
        quantity: 1,
        replace_cart: replaceCart,
      });
      setCartState(updated, true);
      setPendingReplaceDish(null);
      setCartFeedback(`Added "${dish.name}" to your cart.`);
    } catch (err) {
      if (err instanceof ApiError && err.code === "MULTI_RESTAURANT_CART" && !replaceCart) {
        setPendingReplaceDish(dish);
        setCartError(err);
      } else if (err instanceof ApiError) {
        setCartError(err);
      } else {
        setCartError(new ApiError("CART_ADD_ERROR", "Unable to add item to cart.", 500));
      }
    } finally {
      setAddingDishId(null);
    }
  };

  return (
    <div className="space-y-5">
      <button
        type="button"
        onClick={onBack}
        className="inline-flex items-center gap-1.5 text-sm font-medium text-stone-700 hover:text-brand-700"
      >
        <ArrowLeft className="h-4 w-4" aria-hidden="true" />
        Back to Restaurants
      </button>

      {error ? <ErrorBanner code={error.code} message={error.message} /> : null}
      {cartError ? <ErrorBanner code={cartError.code} message={cartError.message} /> : null}
      {pendingReplaceDish ? (
        <div
          role="region"
          aria-label="Replace cart confirmation"
          className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-900"
        >
          <span>
            Your cart currently holds items from another restaurant. Replace your cart to add{" "}
            <strong>{pendingReplaceDish.name}</strong>?
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={addingDishId !== null}
              onClick={() => void handleAddToCart(pendingReplaceDish, true)}
              className="rounded-lg bg-amber-700 px-3 py-1.5 font-semibold text-white hover:bg-amber-800 disabled:opacity-50"
            >
              Replace Cart &amp; Add
            </button>
            <button
              type="button"
              onClick={() => {
                setPendingReplaceDish(null);
                setCartError(null);
              }}
              className="rounded-lg border border-amber-300 bg-white px-3 py-1.5 font-medium text-amber-900 hover:bg-amber-100"
            >
              Keep Current Cart
            </button>
          </div>
        </div>
      ) : null}
      {cartFeedback ? (
        <div
          role="status"
          className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs text-emerald-900"
        >
          <span className="inline-flex items-center gap-1.5 font-medium">
            <CheckCircle2 className="h-4 w-4 text-emerald-600" aria-hidden="true" />
            {cartFeedback}
          </span>
          <button
            type="button"
            onClick={openCartDrawer}
            className="font-semibold text-emerald-800 underline hover:text-emerald-950"
          >
            Open Cart
          </button>
        </div>
      ) : null}

      {restaurant ? (
        <section className="rounded-2xl border border-stone-200 bg-white p-5 shadow-xs">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 className="text-xl font-bold text-stone-900">{restaurant.name}</h2>
              <p className="text-sm text-stone-600">
                {restaurant.cuisine} · {restaurant.city} ·{" "}
                <span className="font-mono text-xs">{restaurant.id}</span>
              </p>
            </div>
            <span
              className={`rounded-full px-3 py-1 text-xs font-semibold ring-1 ${
                restaurant.is_open
                  ? "bg-emerald-50 text-emerald-700 ring-emerald-200"
                  : "bg-red-50 text-red-700 ring-red-200"
              }`}
            >
              {restaurant.is_open ? "Open for Ordering" : "Closed — Ordering Disabled"}
            </span>
          </div>

          <div className="mt-3 flex flex-wrap items-center gap-x-5 gap-y-1 text-xs text-stone-600">
            <span className="inline-flex items-center gap-1 font-semibold text-stone-800">
              <Star className="h-3.5 w-3.5 fill-amber-400 text-amber-400" aria-hidden="true" />
              {restaurant.rating.toFixed(1)}
            </span>
            <span>Price band {restaurant.price_band}/3</span>
            <span className="inline-flex items-center gap-1">
              <MapPin className="h-3.5 w-3.5 text-stone-400" aria-hidden="true" />
              {restaurant.distance_km !== null
                ? `${restaurant.distance_km.toFixed(1)} km away`
                : restaurant.city}
            </span>
            <span className="inline-flex items-center gap-1">
              <Clock className="h-3.5 w-3.5 text-stone-400" aria-hidden="true" />
              {restaurant.open_hours}
              {restaurant.travel_minutes_estimate !== null
                ? ` · ~${restaurant.travel_minutes_estimate} min travel`
                : ""}
            </span>
          </div>

          {!restaurant.is_open ? (
            <div className="mt-3 flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800">
              <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-red-600" aria-hidden="true" />
              <span>
                This restaurant is currently closed. You can inspect the menu, but ordering
                interactions are disabled and enforced server-side.
              </span>
            </div>
          ) : null}

          {restaurant.untrusted_description.text ? (
            <div className="mt-3 rounded-xl border border-stone-200 bg-stone-50 px-3 py-2.5">
              <div className="mb-1 flex items-center gap-1 text-[11px] font-medium uppercase tracking-wide text-stone-500">
                <ShieldAlert className="h-3 w-3 text-amber-600" aria-hidden="true" />
                Merchant description (untrusted data)
              </div>
              <p className="text-xs leading-relaxed text-stone-700">
                {restaurant.untrusted_description.text}
              </p>
            </div>
          ) : null}
        </section>
      ) : null}

      {menu ? (
        <div className="space-y-2">
          <div className="flex items-start gap-2 rounded-xl border border-blue-200 bg-blue-50 px-3.5 py-2.5 text-xs text-blue-900">
            <Info className="mt-0.5 h-4 w-4 shrink-0 text-blue-600" aria-hidden="true" />
            <span>{menu.allergen_notice}</span>
          </div>
          {menu.user_unverified_allergens.length > 0 ? (
            <div className="flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-900">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" aria-hidden="true" />
              <span>
                Your profile includes unverified allergen(s):{" "}
                <strong>{menu.user_unverified_allergens.join(", ")}</strong>. No dish can be
                verified free of these allergens from the dataset.
              </span>
            </div>
          ) : null}
        </div>
      ) : null}

      <section className="rounded-2xl border border-stone-200 bg-white p-4 shadow-xs">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <label className="text-xs">
            <span className="mb-1 block font-medium text-stone-700">Search dish</span>
            <input
              type="text"
              value={query}
              onChange={(e) => {
                setOffset(0);
                setQuery(e.target.value);
              }}
              placeholder="e.g. biryani, dosa"
              className="w-full rounded-lg border border-stone-300 px-2.5 py-1.5 text-sm"
            />
          </label>
          <label className="text-xs">
            <span className="mb-1 block font-medium text-stone-700">Diet override</span>
            <select
              value={diet}
              onChange={(e) => {
                setOffset(0);
                setDiet(e.target.value as DietType | "");
              }}
              className="w-full rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 text-sm"
            >
              <option value="">Use profile default</option>
              {SUPPORTED_DIETS.map((d) => (
                <option key={d} value={d}>
                  {d}
                </option>
              ))}
            </select>
          </label>
          <label className="text-xs">
            <span className="mb-1 block font-medium text-stone-700">Veg type</span>
            <select
              value={vegType}
              onChange={(e) => {
                setOffset(0);
                setVegType(e.target.value as VegType | "");
              }}
              className="w-full rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 text-sm"
            >
              <option value="">Any</option>
              <option value="veg">veg</option>
              <option value="egg">egg</option>
              <option value="nonveg">nonveg</option>
            </select>
          </label>
          <div className="grid grid-cols-2 gap-2">
            <label className="text-xs">
              <span className="mb-1 block font-medium text-stone-700">Min price</span>
              <input
                type="number"
                min={0}
                value={minPrice}
                onChange={(e) => {
                  setOffset(0);
                  setMinPrice(e.target.value);
                }}
                className="w-full rounded-lg border border-stone-300 px-2 py-1.5 text-sm"
              />
            </label>
            <label className="text-xs">
              <span className="mb-1 block font-medium text-stone-700">Max price</span>
              <input
                type="number"
                min={0}
                value={maxPrice}
                onChange={(e) => {
                  setOffset(0);
                  setMaxPrice(e.target.value);
                }}
                className="w-full rounded-lg border border-stone-300 px-2 py-1.5 text-sm"
              />
            </label>
          </div>
        </div>

        <div className="mt-3 flex flex-wrap items-center gap-4 text-xs">
          <div className="flex items-center gap-2">
            <span className="font-medium text-stone-700">Spice (0–5):</span>
            <input
              type="number"
              min={0}
              max={5}
              value={minSpice}
              onChange={(e) => {
                setOffset(0);
                setMinSpice(e.target.value);
              }}
              placeholder="Min"
              aria-label="Minimum spice level"
              className="w-16 rounded-lg border border-stone-300 px-2 py-1 text-xs"
            />
            <span className="text-stone-400">–</span>
            <input
              type="number"
              min={0}
              max={5}
              value={maxSpice}
              onChange={(e) => {
                setOffset(0);
                setMaxSpice(e.target.value);
              }}
              placeholder="Max"
              aria-label="Maximum spice level"
              className="w-16 rounded-lg border border-stone-300 px-2 py-1 text-xs"
            />
          </div>
          <label className="inline-flex items-center gap-1.5 text-stone-700">
            <input
              type="checkbox"
              checked={jainOnly}
              onChange={(e) => {
                setOffset(0);
                setJainOnly(e.target.checked);
              }}
            />
            Jain-friendly only
          </label>
          <label className="inline-flex items-center gap-1.5 text-stone-700">
            <input
              type="checkbox"
              checked={applyProfileFilters}
              onChange={(e) => {
                setOffset(0);
                setApplyProfileFilters(e.target.checked);
              }}
            />
            Apply profile diet &amp; allergen filters
          </label>
          <button
            type="button"
            onClick={resetFilters}
            className="ml-auto font-medium text-brand-700 hover:underline"
          >
            Reset filters
          </button>
        </div>

        <div className="mt-3 flex flex-wrap items-center gap-1.5">
          <span className="mr-1 text-xs font-medium text-stone-700">Exclude allergens:</span>
          {DATASET_ALLERGEN_TAXONOMY.map((alg) => {
            const active = excludeAllergens.includes(alg);
            return (
              <button
                key={alg}
                type="button"
                onClick={() => toggleExclude(alg)}
                className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium ring-1 transition ${
                  active
                    ? "bg-brand-600 text-white ring-brand-600"
                    : "bg-stone-50 text-stone-700 ring-stone-200 hover:bg-stone-100"
                }`}
              >
                {alg}
              </button>
            );
          })}
        </div>
      </section>

      {loading ? (
        <LoadingSpinner label="Loading restaurant menu..." />
      ) : menu && menu.items.length > 0 ? (
        <>
          <p className="text-xs text-stone-600">
            Showing {menu.offset + 1}–{menu.offset + menu.items.length} of {menu.total} dish(es)
          </p>
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
            {menu.items.map((dish) => (
              <DishCard
                key={dish.id}
                dish={dish}
                restaurantOpen={restaurant?.is_open ?? menu.restaurant.is_open}
                isAdding={addingDishId === dish.id}
                onAddToCart={(target) => void handleAddToCart(target, false)}
              />
            ))}
          </div>
          <div className="flex items-center justify-between pt-2">
            <button
              type="button"
              disabled={offset === 0}
              onClick={() => setOffset((prev) => Math.max(0, prev - MENU_PAGE_SIZE))}
              className="rounded-lg border border-stone-300 bg-white px-3 py-1.5 text-xs font-medium text-stone-700 disabled:opacity-40"
            >
              Previous
            </button>
            <button
              type="button"
              disabled={!menu.has_more}
              onClick={() => setOffset((prev) => prev + MENU_PAGE_SIZE)}
              className="rounded-lg border border-stone-300 bg-white px-3 py-1.5 text-xs font-medium text-stone-700 disabled:opacity-40"
            >
              Next
            </button>
          </div>
        </>
      ) : !error ? (
        <EmptyState
          icon={<UtensilsCrossed className="h-6 w-6" aria-hidden="true" />}
          title="No dishes match your filters"
          description="Try widening your price, spice, or dietary filters to inspect other menu items."
          action={
            <button
              type="button"
              onClick={resetFilters}
              className="rounded-lg bg-brand-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-brand-700"
            >
              Reset Filters
            </button>
          }
        />
      ) : null}
    </div>
  );
}
