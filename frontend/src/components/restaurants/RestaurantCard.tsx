import { Clock, MapPin, ShieldAlert, Star } from "lucide-react";
import type { RestaurantSummary } from "../../api/types";

const PRICE_SYMBOLS = ["", "₹", "₹₹", "₹₹₹"] as const;

export function RestaurantCard({
  restaurant,
  onSelect,
}: {
  restaurant: RestaurantSummary;
  onSelect: (restaurantId: string) => void;
}) {
  const priceLabel = PRICE_SYMBOLS[restaurant.price_band] ?? `Band ${restaurant.price_band}`;

  return (
    <article className="flex flex-col justify-between rounded-2xl border border-stone-200 bg-white p-5 shadow-xs transition hover:border-brand-300 hover:shadow-sm">
      <div>
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <h3 className="truncate text-base font-bold text-stone-900">{restaurant.name}</h3>
            <p className="text-sm text-stone-600">{restaurant.cuisine}</p>
          </div>
          <span
            className={`shrink-0 rounded-full px-2.5 py-0.5 text-xs font-semibold ring-1 ${
              restaurant.is_open
                ? "bg-emerald-50 text-emerald-700 ring-emerald-200"
                : "bg-red-50 text-red-700 ring-red-200"
            }`}
          >
            {restaurant.is_open ? "Open" : "Closed"}
          </span>
        </div>

        <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1.5 text-xs text-stone-600">
          <span className="inline-flex items-center gap-1 font-semibold text-stone-800">
            <Star className="h-3.5 w-3.5 fill-amber-400 text-amber-400" aria-hidden="true" />
            {restaurant.rating.toFixed(1)}
          </span>
          <span className="font-medium text-stone-700" aria-label={`Price band ${restaurant.price_band}`}>
            {priceLabel}
          </span>
          <span className="inline-flex items-center gap-1">
            <MapPin className="h-3.5 w-3.5 text-stone-400" aria-hidden="true" />
            {restaurant.city}
            {restaurant.distance_km !== null ? ` · ${restaurant.distance_km.toFixed(1)} km` : ""}
          </span>
          <span className="inline-flex items-center gap-1">
            <Clock className="h-3.5 w-3.5 text-stone-400" aria-hidden="true" />
            {restaurant.open_hours}
            {restaurant.travel_minutes_estimate !== null
              ? ` · ~${restaurant.travel_minutes_estimate} min travel`
              : ""}
          </span>
        </div>

        {/* Untrusted merchant text rendered strictly as escaped plain React text */}
        {restaurant.untrusted_description.text ? (
          <div className="mt-3 rounded-xl border border-stone-200 bg-stone-50 px-3 py-2">
            <div className="mb-1 flex items-center gap-1 text-[11px] font-medium uppercase tracking-wide text-stone-500">
              <ShieldAlert className="h-3 w-3 text-amber-600" aria-hidden="true" />
              Merchant description (untrusted data)
            </div>
            <p className="line-clamp-3 text-xs leading-relaxed text-stone-700">
              {restaurant.untrusted_description.text}
            </p>
          </div>
        ) : null}
      </div>

      <div className="mt-4 flex items-center justify-between gap-2 border-t border-stone-100 pt-3">
        <span className="font-mono text-[11px] text-stone-400">{restaurant.id}</span>
        <button
          type="button"
          onClick={() => onSelect(restaurant.id)}
          className="rounded-lg bg-brand-600 px-3.5 py-1.5 text-xs font-semibold text-white transition hover:bg-brand-700"
        >
          View Menu
        </button>
      </div>
    </article>
  );
}
