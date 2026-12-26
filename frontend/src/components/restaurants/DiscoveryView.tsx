import { useCallback, useEffect, useState } from "react";
import { Search, Store } from "lucide-react";
import { ApiError } from "../../api/client";
import { searchRestaurants, type RestaurantSearchParams } from "../../api/restaurants";
import { SUPPORTED_CITIES, type RestaurantSearchResponse } from "../../api/types";
import { useAuth } from "../../state/AuthContext";
import { EmptyState, ErrorBanner, LoadingSpinner } from "../common/UI";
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
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-stone-900">Discover Restaurants</h2>
          <p className="text-sm text-stone-600">
            Filtered directly by <code className="font-mono text-xs">GET /api/restaurants</code>.
            Merchant descriptions are displayed strictly as untrusted plain text.
          </p>
        </div>
        {data ? (
          <span className="rounded-full bg-stone-100 px-3 py-1 text-xs font-medium text-stone-700">
            Policy: {data.availability_policy}
          </span>
        ) : null}
      </div>

      <section className="rounded-2xl border border-stone-200 bg-white p-4 shadow-xs">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <label className="text-xs lg:col-span-2">
            <span className="mb-1 block font-medium text-stone-700">Search name or cuisine</span>
            <div className="relative">
              <Search
                className="pointer-events-none absolute top-2 left-2.5 h-4 w-4 text-stone-400"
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
                className="w-full rounded-lg border border-stone-300 py-1.5 pr-3 pl-8 text-sm focus:border-brand-500 focus:outline-none"
              />
            </div>
          </label>

          <label className="text-xs">
            <span className="mb-1 block font-medium text-stone-700">City</span>
            <select
              value={city}
              onChange={(e) => {
                setOffset(0);
                setCity(e.target.value);
              }}
              className="w-full rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 text-sm"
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
            <span className="mb-1 block font-medium text-stone-700">Cuisine</span>
            <input
              type="text"
              value={cuisine}
              onChange={(e) => {
                setOffset(0);
                setCuisine(e.target.value);
              }}
              placeholder="e.g. South Indian"
              className="w-full rounded-lg border border-stone-300 px-2.5 py-1.5 text-sm"
            />
          </label>

          <div className="grid grid-cols-2 gap-2">
            <label className="text-xs">
              <span className="mb-1 block font-medium text-stone-700">Min rating</span>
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
                className="w-full rounded-lg border border-stone-300 px-2 py-1.5 text-sm"
              />
            </label>
            <label className="text-xs">
              <span className="mb-1 block font-medium text-stone-700">Max price</span>
              <select
                value={maxPriceBand}
                onChange={(e) => {
                  setOffset(0);
                  setMaxPriceBand(e.target.value as "" | "1" | "2" | "3");
                }}
                className="w-full rounded-lg border border-stone-300 bg-white px-2 py-1.5 text-sm"
              >
                <option value="">Any</option>
                <option value="1">1 (₹)</option>
                <option value="2">2 (₹₹)</option>
                <option value="3">3 (₹₹₹)</option>
              </select>
            </label>
          </div>
        </div>

        <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-xs">
          <label className="inline-flex items-center gap-2 font-medium text-stone-700">
            <input
              type="checkbox"
              checked={onlyOpen}
              onChange={(e) => {
                setOffset(0);
                setOnlyOpen(e.target.checked);
              }}
            />
            Open restaurants only
          </label>
          <button
            type="button"
            onClick={resetFilters}
            className="font-medium text-brand-700 hover:underline"
          >
            Reset filters
          </button>
        </div>
      </section>

      {error ? <ErrorBanner code={error.code} message={error.message} /> : null}

      {loading ? (
        <LoadingSpinner label="Loading restaurants..." />
      ) : data && data.items.length > 0 ? (
        <>
          <p className="text-xs text-stone-600">
            Showing {data.offset + 1}–{data.offset + data.items.length} of {data.total}{" "}
            restaurant(s)
          </p>
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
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
              className="rounded-lg border border-stone-300 bg-white px-3 py-1.5 text-xs font-medium text-stone-700 disabled:opacity-40"
            >
              Previous
            </button>
            <button
              type="button"
              disabled={!data.has_more}
              onClick={() => setOffset((prev) => prev + PAGE_SIZE)}
              className="rounded-lg border border-stone-300 bg-white px-3 py-1.5 text-xs font-medium text-stone-700 disabled:opacity-40"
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
