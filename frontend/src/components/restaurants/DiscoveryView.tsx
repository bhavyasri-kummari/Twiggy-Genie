import { useCallback, useEffect, useState } from "react";
import { RotateCcw, Search, Sparkles, Store } from "lucide-react";
import { ApiError } from "../../api/client";
import { searchRestaurants, type RestaurantSearchParams } from "../../api/restaurants";
import { SUPPORTED_CITIES, type RestaurantSearchResponse } from "../../api/types";
import { useAuth } from "../../state/AuthContext";
import { EmptyState, ErrorBanner, LoadingSpinner } from "../common/UI";
import { POPULAR_CUISINES } from "./cuisineTheme";
import { MenuView } from "./MenuView";
import { RestaurantCard } from "./RestaurantCard";

const PAGE_SIZE = 12;

export function DiscoveryView() {
  const { token, profile } = useAuth();
  const [selectedRestaurantId, setSelectedRestaurantId] = useState<string | null>(null);

  const [city, setCity] = useState<string>(profile?.default_city ?? "");
  const [cuisine, setCuisine] = useState("");
  const [query, setQuery] = useState("");
  const [minRating, setMinRating] = useState("");
  const [maxPriceBand, setMaxPriceBand] = useState<"" | "1" | "2" | "3">("");
  const [onlyOpen, setOnlyOpen] = useState(true);
  const [offset, setOffset] = useState(0);

  const [data, setData] = useState<RestaurantSearchResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<ApiError | null>(null);

  const loadRestaurants = useCallback(
    async (signal?: AbortSignal) => {
      if (!token) return;
      setLoading(true);
      setError(null);
      const params: RestaurantSearchParams = {
        only_open: onlyOpen,
        limit: PAGE_SIZE,
        offset,
      };
      if (city) params.city = city;
      if (cuisine.trim()) params.cuisine = cuisine.trim();
      if (query.trim()) params.query = query.trim();
      if (minRating.trim()) params.min_rating = Number.parseFloat(minRating.trim());
      if (maxPriceBand) params.max_price_band = Number.parseInt(maxPriceBand, 10);

      try {
        const resp = await searchRestaurants(token, params, signal);
        setData(resp);
      } catch (err) {
        if (err instanceof ApiError && err.code === "REQUEST_ABORTED") return;
        setError(
          err instanceof ApiError
            ? err
            : new ApiError("RESTAURANTS_FETCH_ERROR", "Unable to load restaurants.", 500),
        );
      } finally {
        setLoading(false);
      }
    },
    [token, city, cuisine, query, minRating, maxPriceBand, onlyOpen, offset],
  );

  useEffect(() => {
    if (selectedRestaurantId) return;
    const controller = new AbortController();
    void loadRestaurants(controller.signal);
    return () => controller.abort();
  }, [loadRestaurants, selectedRestaurantId]);

  const resetFilters = () => {
    setCity(profile?.default_city ?? "");
    setCuisine("");
    setQuery("");
    setMinRating("");
    setMaxPriceBand("");
    setOnlyOpen(true);
    setOffset(0);
  };

  if (selectedRestaurantId) {
    return (
      <MenuView
        restaurantId={selectedRestaurantId}
        onBack={() => setSelectedRestaurantId(null)}
      />
    );
  }

  return (
    <div className="space-y-6">
      {/* Discovery Hero Header */}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <span className="inline-flex items-center gap-1.5 rounded-full bg-brand-50 px-3 py-1 text-[11px] font-bold uppercase tracking-wider text-brand-700 ring-1 ring-brand-200/80">
            <Sparkles className="h-3 w-3" aria-hidden="true" />
            {city || "All Cities"}
          </span>
          <h2 className="mt-2 text-2xl font-extrabold tracking-tight text-stone-900 sm:text-3xl">
            Discover Restaurants
          </h2>
          <p className="mt-1 text-sm text-stone-600">
            Filtered directly by <code className="font-mono text-xs">GET /api/restaurants</code>.
            Merchant descriptions are displayed strictly as untrusted plain text.
          </p>
        </div>
        {data ? (
          <span className="rounded-full bg-white px-3.5 py-1.5 text-xs font-semibold text-stone-700 shadow-xs ring-1 ring-stone-200">
            Policy: {data.availability_policy}
          </span>
        ) : null}
      </div>

      {/* Filter Bar */}
      <section className="surface-card space-y-4 rounded-3xl p-5">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <label className="text-xs lg:col-span-2">
            <span className="mb-1.5 block font-semibold text-stone-700">
              Search name or cuisine
            </span>
            <div className="relative">
              <Search
                className="pointer-events-none absolute top-2.5 left-3 h-4 w-4 text-stone-400"
                aria-hidden="true"
              />
              <input
                type="text"
                value={query}
                onChange={(e) => {
                  setOffset(0);
                  setQuery(e.target.value);
                }}
                placeholder="e.g. Dosa, Biryani"
                className="w-full rounded-xl border border-stone-300 bg-white py-2 pr-3 pl-9 text-sm transition focus:border-brand-500 focus:outline-none focus:ring-4 focus:ring-brand-100"
              />
            </div>
          </label>

          <label className="text-xs">
            <span className="mb-1.5 block font-semibold text-stone-700">City</span>
            <select
              value={city}
              onChange={(e) => {
                setOffset(0);
                setCity(e.target.value);
              }}
              className="w-full rounded-xl border border-stone-300 bg-white px-3 py-2 text-sm font-medium transition focus:border-brand-500 focus:outline-none focus:ring-4 focus:ring-brand-100"
            >
              <option value="">All cities</option>
              {SUPPORTED_CITIES.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </label>

          <label className="text-xs">
            <span className="mb-1.5 block font-semibold text-stone-700">Cuisine</span>
            <input
              type="text"
              value={cuisine}
              onChange={(e) => {
                setOffset(0);
                setCuisine(e.target.value);
              }}
              placeholder="e.g. South Indian"
              className="w-full rounded-xl border border-stone-300 bg-white px-3 py-2 text-sm transition focus:border-brand-500 focus:outline-none focus:ring-4 focus:ring-brand-100"
            />
          </label>

          <div className="grid grid-cols-2 gap-2">
            <label className="text-xs">
              <span className="mb-1.5 block font-semibold text-stone-700">Min rating</span>
              <input
                type="number"
                min={0}
                max={5}
                step={0.1}
                value={minRating}
                onChange={(e) => {
                  setOffset(0);
                  setMinRating(e.target.value);
                }}
                placeholder="0–5"
                className="w-full rounded-xl border border-stone-300 bg-white px-2.5 py-2 text-sm transition focus:border-brand-500 focus:outline-none focus:ring-4 focus:ring-brand-100"
              />
            </label>
            <label className="text-xs">
              <span className="mb-1.5 block font-semibold text-stone-700">Max price</span>
              <select
                value={maxPriceBand}
                onChange={(e) => {
                  setOffset(0);
                  setMaxPriceBand(e.target.value as "" | "1" | "2" | "3");
                }}
                className="w-full rounded-xl border border-stone-300 bg-white px-2.5 py-2 text-sm font-medium transition focus:border-brand-500 focus:outline-none focus:ring-4 focus:ring-brand-100"
              >
                <option value="">Any</option>
                <option value="1">1 (₹)</option>
                <option value="2">2 (₹₹)</option>
                <option value="3">3 (₹₹₹)</option>
              </select>
            </label>
          </div>
        </div>

        {/* Quick Cuisine Pills */}
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="mr-1 text-[11px] font-semibold uppercase tracking-wide text-stone-500">
            Quick filter:
          </span>
          {POPULAR_CUISINES.map((c) => {
            const active = cuisine.trim().toLowerCase() === c.toLowerCase();
            return (
              <button
                key={c}
                type="button"
                onClick={() => {
                  setOffset(0);
                  setCuisine(active ? "" : c);
                }}
                className={`rounded-full px-3 py-1 text-xs font-semibold ring-1 transition ${
                  active
                    ? "bg-brand-600 text-white shadow-xs ring-brand-600"
                    : "bg-stone-50 text-stone-700 ring-stone-200 hover:border-brand-300 hover:bg-brand-50/70"
                }`}
              >
                {c}
              </button>
            );
          })}
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-stone-100 pt-3 text-xs">
          <label className="inline-flex cursor-pointer items-center gap-2 font-semibold text-stone-700">
            <input
              type="checkbox"
              checked={onlyOpen}
              onChange={(e) => {
                setOffset(0);
                setOnlyOpen(e.target.checked);
              }}
              className="h-4 w-4 rounded accent-brand-600"
            />
            Open restaurants only
          </label>
          <button
            type="button"
            onClick={resetFilters}
            className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 font-semibold text-brand-700 transition hover:bg-brand-50"
          >
            <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
            Reset filters
          </button>
        </div>
      </section>

      {error ? <ErrorBanner code={error.code} message={error.message} /> : null}

      {loading ? (
        <LoadingSpinner label="Loading restaurants..." />
      ) : data && data.items.length > 0 ? (
        <>
          <p className="text-xs font-medium text-stone-600">
            Showing <strong className="text-stone-900">{data.offset + 1}</strong>–
            <strong className="text-stone-900">{data.offset + data.items.length}</strong> of{" "}
            <strong className="text-stone-900">{data.total}</strong> restaurant(s)
          </p>
          <div className="grid grid-cols-1 gap-5 md:grid-cols-2 lg:grid-cols-3">
            {data.items.map((r) => (
              <RestaurantCard
                key={r.id}
                restaurant={r}
                onSelect={(id) => setSelectedRestaurantId(id)}
              />
            ))}
          </div>
          <div className="flex items-center justify-between pt-2">
            <button
              type="button"
              disabled={offset === 0}
              onClick={() => setOffset((prev) => Math.max(0, prev - PAGE_SIZE))}
              className="rounded-xl border border-stone-300 bg-white px-4 py-2 text-xs font-semibold text-stone-700 shadow-xs transition hover:bg-stone-50 disabled:opacity-40"
            >
              Previous
            </button>
            <button
              type="button"
              disabled={!data.has_more}
              onClick={() => setOffset((prev) => prev + PAGE_SIZE)}
              className="rounded-xl border border-stone-300 bg-white px-4 py-2 text-xs font-semibold text-stone-700 shadow-xs transition hover:bg-stone-50 disabled:opacity-40"
            >
              Next
            </button>
          </div>
        </>
      ) : !error ? (
        <EmptyState
          icon={<Store className="h-6 w-6" aria-hidden="true" />}
          title="No restaurants found"
          description="Try clearing a filter, selecting all cities, or including closed restaurants to browse."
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
