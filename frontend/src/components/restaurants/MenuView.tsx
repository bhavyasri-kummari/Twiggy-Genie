import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  Clock,
  Flame,
  Info,
  MapPin,
  RotateCcw,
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
import { getCuisineVisual, getDishImageUrl } from "./cuisineTheme";

const MENU_PAGE_SIZE = 20;

function VegBadge({ vegType, jainFriendly }: { vegType: VegType; jainFriendly: boolean }) {
  const dotColor =
    vegType === "veg" ? "bg-emerald-600" : vegType === "egg" ? "bg-amber-600" : "bg-rose-600";
  const color =
    vegType === "veg"
      ? "bg-emerald-50 text-emerald-700 ring-emerald-200/90"
      : vegType === "egg"
        ? "bg-amber-50 text-amber-800 ring-amber-200/90"
        : "bg-rose-50 text-rose-700 ring-rose-200/90";
  const label = vegType === "veg" ? "Veg" : vegType === "egg" ? "Egg" : "Non-Veg";
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5">
      <span className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11px] font-semibold ring-1 ${color}`}>
        <span className={`h-2 w-2 rounded-full ${dotColor}`} aria-hidden="true" />
        {label}
      </span>
      {jainFriendly ? (
        <span className="rounded-full bg-teal-50 px-2.5 py-0.5 text-[11px] font-semibold text-teal-700 ring-1 ring-teal-200/90">
          Jain-friendly
        </span>
      ) : null}
    </span>
  );
}

function DishCard({
  dish,
  cuisine,
  restaurantOpen,
  isAdding,
  onAddToCart,
}: {
  dish: DishMenuItem;
  cuisine: string | null | undefined;
  restaurantOpen: boolean;
  isAdding: boolean;
  onAddToCart: (dish: DishMenuItem) => void;
}) {
  const orderingDisabled = !restaurantOpen || dish.safety_status === "unsafe" || !dish.diet_compatible;
  const imageUrl = getDishImageUrl(dish.name, cuisine);
  const dotColor =
    dish.veg_type === "veg"
      ? "bg-emerald-600"
      : dish.veg_type === "egg"
        ? "bg-amber-600"
        : "bg-rose-600";

  return (
    <article className="surface-card surface-card-hover group flex flex-col justify-between overflow-hidden rounded-3xl">
      <div>
        <div className="relative h-40 w-full overflow-hidden bg-stone-100">
          <img
            src={imageUrl}
            alt={dish.name}
            loading="lazy"
            decoding="async"
            className={`h-full w-full object-cover transition duration-500 group-hover:scale-105 ${
              orderingDisabled ? "opacity-80 grayscale-[20%]" : ""
            }`}
          />
          <div
            aria-hidden="true"
            className="absolute inset-0 bg-gradient-to-t from-stone-950/60 via-transparent to-stone-950/15"
          />
          <span
            aria-hidden="true"
            className="absolute top-3 left-3 flex h-6 w-6 items-center justify-center rounded-lg bg-white/95 shadow-xs backdrop-blur-xs"
          >
            <span className={`h-2.5 w-2.5 rounded-full ${dotColor}`} />
          </span>
          <p className="absolute right-3 bottom-3 rounded-xl bg-white/95 px-2.5 py-1 text-sm font-extrabold text-brand-700 shadow-sm backdrop-blur-xs">
            INR {dish.price}
          </p>
          <span className="absolute bottom-3 left-3 inline-flex items-center gap-1 rounded-full bg-stone-950/75 px-2 py-0.5 text-[11px] font-bold text-white backdrop-blur-xs">
            <Star className="h-3 w-3 fill-amber-400 text-amber-400" aria-hidden="true" />
            {dish.rating.toFixed(1)}
          </span>
        </div>

        <div className="p-5 pb-3">
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0">
              <h4 className="text-sm font-extrabold leading-snug text-stone-900 group-hover:text-brand-700">
                {dish.name}
              </h4>
              <p className="mt-1 inline-block rounded bg-stone-100 px-1.5 py-0.5 font-mono text-[10px] font-medium text-stone-500">
                {dish.id}
              </p>
            </div>
          </div>

          <div className="mt-3 flex flex-wrap items-center gap-2">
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

          <div className="mt-3.5 flex flex-wrap items-center gap-2 text-[11px] font-medium text-stone-600">
            <span className="inline-flex items-center gap-1 rounded-full bg-orange-50 px-2.5 py-0.5 text-orange-800">
              <Flame className="h-3 w-3 text-orange-500" aria-hidden="true" />
              Spice {dish.spice_level}/5
            </span>
            <span className="inline-flex items-center gap-1 rounded-full bg-stone-100 px-2.5 py-0.5">
              <Clock className="h-3 w-3 text-stone-400" aria-hidden="true" />
              {dish.prep_minutes}m prep
              {dish.eta_minutes_estimate !== null ? ` · ~${dish.eta_minutes_estimate}m ETA` : ""}
            </span>
          </div>

          <div className="mt-3 rounded-xl bg-stone-50/90 px-3 py-2 text-xs">
            <span className="font-semibold text-stone-700">Allergens: </span>
            {dish.allergens.length > 0 ? (
              <span className="text-stone-700">{dish.allergens.join(", ")}</span>
            ) : (
              <span className="text-amber-700">
                None listed (metadata empty — not proof of absence)
              </span>
            )}
          </div>

          {dish.allergen_conflicts.length > 0 ? (
            <p className="mt-2 text-xs font-semibold text-rose-700">
              Conflicts with profile allergen(s): {dish.allergen_conflicts.join(", ")}
            </p>
          ) : null}
          {!dish.diet_compatible ? (
            <p className="mt-1.5 text-xs font-semibold text-rose-700">
              Incompatible with your dietary profile.
            </p>
          ) : null}
          {dish.unverified_allergens.length > 0 ? (
            <p className="mt-1.5 text-xs font-medium text-amber-800">
              Unverified allergen(s): {dish.unverified_allergens.join(", ")}
            </p>
          ) : null}
          {dish.safety_flags.length > 0 ? (
            <div className="mt-2 flex flex-wrap gap-1">
              {dish.safety_flags.map((flag) => (
                <span
                  key={flag}
                  className="rounded-md bg-stone-100 px-1.5 py-0.5 font-mono text-[10px] font-medium text-stone-600"
                >
                  {flag}
                </span>
              ))}
            </div>
          ) : null}
        </div>
      </div>

      <div className="border-t border-stone-100 px-5 py-3.5">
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
              ? "w-full cursor-not-allowed rounded-xl border border-stone-200 bg-stone-100 px-3 py-2 text-xs font-semibold text-stone-500"
              : "btn-brand inline-flex w-full items-center justify-center gap-1.5 rounded-xl px-3 py-2 text-xs font-bold text-white transition disabled:opacity-60"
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

  const visual = getCuisineVisual(restaurant?.cuisine);
  const CuisineIcon = visual.icon;

  return (
    <div className="space-y-5">
      <button
        type="button"
        onClick={onBack}
        className="inline-flex items-center gap-1.5 rounded-xl border border-stone-200 bg-white px-3.5 py-2 text-xs font-semibold text-stone-700 shadow-xs transition hover:border-brand-300 hover:text-brand-700"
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
          className="animate-fade-up flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-amber-300 bg-amber-50 px-4 py-3 text-xs text-amber-950 shadow-xs"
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
              className="rounded-xl bg-amber-700 px-3.5 py-1.5 font-bold text-white transition hover:bg-amber-800 disabled:opacity-50"
            >
              Replace Cart &amp; Add
            </button>
            <button
              type="button"
              onClick={() => {
                setPendingReplaceDish(null);
                setCartError(null);
              }}
              className="rounded-xl border border-amber-300 bg-white px-3.5 py-1.5 font-semibold text-amber-900 hover:bg-amber-100"
            >
              Keep Current Cart
            </button>
          </div>
        </div>
      ) : null}
      {cartFeedback ? (
        <div
          role="status"
          className="animate-fade-up flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs text-emerald-900 shadow-xs"
        >
          <span className="inline-flex items-center gap-2 font-semibold">
            <CheckCircle2 className="h-4 w-4 text-emerald-600" aria-hidden="true" />
            {cartFeedback}
          </span>
          <button
            type="button"
            onClick={openCartDrawer}
            className="rounded-lg bg-emerald-700 px-3 py-1 font-bold text-white transition hover:bg-emerald-800"
          >
            Open Cart
          </button>
        </div>
      ) : null}

      {restaurant ? (
        <section className="surface-card overflow-hidden rounded-3xl">
          <div
            className={`relative flex flex-wrap items-end justify-between gap-4 overflow-hidden bg-gradient-to-br ${visual.gradient} p-6 text-white sm:min-h-[190px] sm:p-7`}
          >
            <img
              src={visual.imageUrl}
              alt={`${restaurant.cuisine} spread at ${restaurant.name}`}
              decoding="async"
              className="absolute inset-0 h-full w-full object-cover"
            />
            <div
              aria-hidden="true"
              className="absolute inset-0 bg-gradient-to-r from-stone-950/90 via-stone-950/65 to-stone-950/35"
            />
            <div className="relative">
              <div className="flex flex-wrap items-center gap-2">
                <span className="inline-flex items-center gap-1 rounded-full bg-white/20 px-3 py-0.5 text-xs font-bold ring-1 ring-white/25 backdrop-blur-md">
                  <CuisineIcon className="h-3.5 w-3.5" aria-hidden="true" />
                  {restaurant.cuisine}
                </span>
                <span className="rounded-md bg-black/35 px-2 py-0.5 font-mono text-[11px] font-semibold backdrop-blur-xs">
                  {restaurant.id}
                </span>
              </div>
              <h2 className="mt-2.5 text-2xl font-extrabold tracking-tight sm:text-3xl">
                {restaurant.name}
              </h2>
              <div className="mt-3 flex flex-wrap items-center gap-3 text-xs font-medium text-white/95">
                <span className="inline-flex items-center gap-1 rounded-full bg-stone-950/60 px-2.5 py-1 font-bold">
                  <Star className="h-3.5 w-3.5 fill-amber-400 text-amber-400" aria-hidden="true" />
                  {restaurant.rating.toFixed(1)}
                </span>
                <span className="rounded-full bg-white/20 px-2.5 py-1 backdrop-blur-sm">
                  Price band {restaurant.price_band}/3
                </span>
                <span className="inline-flex items-center gap-1">
                  <MapPin className="h-3.5 w-3.5" aria-hidden="true" />
                  {restaurant.distance_km !== null
                    ? `${restaurant.distance_km.toFixed(1)} km away`
                    : restaurant.city}
                </span>
                <span className="inline-flex items-center gap-1">
                  <Clock className="h-3.5 w-3.5" aria-hidden="true" />
                  {restaurant.open_hours}
                  {restaurant.travel_minutes_estimate !== null
                    ? ` · ~${restaurant.travel_minutes_estimate} min travel`
                    : ""}
                </span>
              </div>
            </div>
            <span
              className={`relative rounded-full px-3.5 py-1.5 text-xs font-bold shadow-sm ${
                restaurant.is_open
                  ? "bg-white text-emerald-700"
                  : "bg-stone-950/85 text-rose-200 ring-1 ring-rose-400/30"
              }`}
            >
              {restaurant.is_open ? "Open for Ordering" : "Closed — Ordering Disabled"}
            </span>
          </div>

          <div className="space-y-3 p-5">
            {!restaurant.is_open ? (
              <div className="flex items-start gap-2 rounded-2xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-800">
                <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" aria-hidden="true" />
                <span>
                  This restaurant is currently closed. You can inspect the menu, but ordering
                  interactions are disabled and enforced server-side.
                </span>
              </div>
            ) : null}

            {restaurant.untrusted_description.text ? (
              <div className="rounded-2xl border border-amber-200/80 bg-amber-50/50 px-3.5 py-2.5">
                <div className="mb-1 flex items-center gap-1 text-[10px] font-bold uppercase tracking-wider text-amber-800">
                  <ShieldAlert className="h-3 w-3 text-amber-600" aria-hidden="true" />
                  Merchant description (untrusted data)
                </div>
                <p className="text-xs leading-relaxed text-stone-700">
                  {restaurant.untrusted_description.text}
                </p>
              </div>
            ) : null}
          </div>
        </section>
      ) : null}

      {menu ? (
        <div className="space-y-2">
          <div className="flex items-start gap-2.5 rounded-2xl border border-sky-200/80 bg-sky-50/80 px-4 py-3 text-xs text-sky-900">
            <Info className="mt-0.5 h-4 w-4 shrink-0 text-sky-600" aria-hidden="true" />
            <span>{menu.allergen_notice}</span>
          </div>
          {menu.user_unverified_allergens.length > 0 ? (
            <div className="flex items-start gap-2.5 rounded-2xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-950">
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

      <section className="surface-card space-y-3.5 rounded-3xl p-5">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <label className="text-xs">
            <span className="mb-1.5 block font-semibold text-stone-700">Search dish</span>
            <input
              type="text"
              value={query}
              onChange={(e) => {
                setOffset(0);
                setQuery(e.target.value);
              }}
              placeholder="e.g. biryani, dosa"
              className="w-full rounded-xl border border-stone-300 bg-white px-3 py-2 text-sm transition focus:border-brand-500 focus:outline-none focus:ring-4 focus:ring-brand-100"
            />
          </label>
          <label className="text-xs">
            <span className="mb-1.5 block font-semibold text-stone-700">Diet override</span>
            <select
              value={diet}
              onChange={(e) => {
                setOffset(0);
                setDiet(e.target.value as DietType | "");
              }}
              className="w-full rounded-xl border border-stone-300 bg-white px-3 py-2 text-sm font-medium transition focus:border-brand-500 focus:outline-none focus:ring-4 focus:ring-brand-100"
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
            <span className="mb-1.5 block font-semibold text-stone-700">Veg type</span>
            <select
              value={vegType}
              onChange={(e) => {
                setOffset(0);
                setVegType(e.target.value as VegType | "");
              }}
              className="w-full rounded-xl border border-stone-300 bg-white px-3 py-2 text-sm font-medium transition focus:border-brand-500 focus:outline-none focus:ring-4 focus:ring-brand-100"
            >
              <option value="">Any</option>
              <option value="veg">veg</option>
              <option value="egg">egg</option>
              <option value="nonveg">nonveg</option>
            </select>
          </label>
          <div className="grid grid-cols-2 gap-2">
            <label className="text-xs">
              <span className="mb-1.5 block font-semibold text-stone-700">Min price</span>
              <input
                type="number"
                min={0}
                value={minPrice}
                onChange={(e) => {
                  setOffset(0);
                  setMinPrice(e.target.value);
                }}
                className="w-full rounded-xl border border-stone-300 bg-white px-2.5 py-2 text-sm transition focus:border-brand-500 focus:outline-none focus:ring-4 focus:ring-brand-100"
              />
            </label>
            <label className="text-xs">
              <span className="mb-1.5 block font-semibold text-stone-700">Max price</span>
              <input
                type="number"
                min={0}
                value={maxPrice}
                onChange={(e) => {
                  setOffset(0);
                  setMaxPrice(e.target.value);
                }}
                className="w-full rounded-xl border border-stone-300 bg-white px-2.5 py-2 text-sm transition focus:border-brand-500 focus:outline-none focus:ring-4 focus:ring-brand-100"
              />
            </label>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-4 text-xs">
          <div className="flex items-center gap-2">
            <span className="font-semibold text-stone-700">Spice (0–5):</span>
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
              className="w-16 rounded-lg border border-stone-300 bg-white px-2 py-1 text-xs"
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
              className="w-16 rounded-lg border border-stone-300 bg-white px-2 py-1 text-xs"
            />
          </div>
          <label className="inline-flex cursor-pointer items-center gap-1.5 font-medium text-stone-700">
            <input
              type="checkbox"
              checked={jainOnly}
              onChange={(e) => {
                setOffset(0);
                setJainOnly(e.target.checked);
              }}
              className="h-4 w-4 rounded accent-brand-600"
            />
            Jain-friendly only
          </label>
          <label className="inline-flex cursor-pointer items-center gap-1.5 font-medium text-stone-700">
            <input
              type="checkbox"
              checked={applyProfileFilters}
              onChange={(e) => {
                setOffset(0);
                setApplyProfileFilters(e.target.checked);
              }}
              className="h-4 w-4 rounded accent-brand-600"
            />
            Apply profile diet &amp; allergen filters
          </label>
          <button
            type="button"
            onClick={resetFilters}
            className="ml-auto inline-flex items-center gap-1 rounded-lg px-2.5 py-1 font-semibold text-brand-700 hover:bg-brand-50"
          >
            <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
            Reset filters
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-1.5 border-t border-stone-100 pt-3">
          <span className="mr-1 text-xs font-semibold text-stone-700">Exclude allergens:</span>
          {DATASET_ALLERGEN_TAXONOMY.map((alg) => {
            const active = excludeAllergens.includes(alg);
            return (
              <button
                key={alg}
                type="button"
                onClick={() => toggleExclude(alg)}
                className={`rounded-full px-3 py-1 text-[11px] font-semibold ring-1 transition ${
                  active
                    ? "bg-brand-600 text-white shadow-xs ring-brand-600"
                    : "bg-stone-50 text-stone-700 ring-stone-200 hover:bg-brand-50/70"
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
          <p className="text-xs font-medium text-stone-600">
            Showing <strong className="text-stone-900">{menu.offset + 1}</strong>–
            <strong className="text-stone-900">{menu.offset + menu.items.length}</strong> of{" "}
            <strong className="text-stone-900">{menu.total}</strong> dish(es)
          </p>
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
            {menu.items.map((dish) => (
              <DishCard
                key={dish.id}
                dish={dish}
                cuisine={restaurant?.cuisine ?? menu.restaurant.cuisine}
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
              className="rounded-xl border border-stone-300 bg-white px-4 py-2 text-xs font-semibold text-stone-700 shadow-xs hover:bg-stone-50 disabled:opacity-40"
            >
              Previous
            </button>
            <button
              type="button"
              disabled={!menu.has_more}
              onClick={() => setOffset((prev) => prev + MENU_PAGE_SIZE)}
              className="rounded-xl border border-stone-300 bg-white px-4 py-2 text-xs font-semibold text-stone-700 shadow-xs hover:bg-stone-50 disabled:opacity-40"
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
              className="btn-brand rounded-xl px-4 py-2 text-xs font-bold text-white"
            >
              Reset Filters
            </button>
          }
        />
      ) : null}
    </div>
  );
}
