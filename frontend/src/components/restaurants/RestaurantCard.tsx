import { ArrowUpRight, Clock, MapPin, ShieldAlert, Star } from "lucide-react";
import type { RestaurantSummary } from "../../api/types";
import { getCuisineVisual } from "./cuisineTheme";

const PRICE_SYMBOLS = ["", "₹", "₹₹", "₹₹₹"] as const;

export function RestaurantCard({
  restaurant,
  onSelect,
}: {
  restaurant: RestaurantSummary;
  onSelect: (restaurantId: string) => void;
}) {
  const priceLabel = PRICE_SYMBOLS[restaurant.price_band] ?? `Band ${restaurant.price_band}`;
  const visual = getCuisineVisual(restaurant.cuisine);
  const CuisineIcon = visual.icon;

  return (
    <article className="surface-card surface-card-hover group flex flex-col justify-between overflow-hidden rounded-3xl">
      <div>
        {/* Cuisine food photography banner with offline gradient fallback */}
        <div
          className={`relative flex h-44 items-end justify-between overflow-hidden bg-gradient-to-br ${visual.gradient} p-4 text-white`}
        >
          <img
            src={visual.imageUrl}
            alt={`${restaurant.cuisine} cuisine at ${restaurant.name}`}
            loading="lazy"
            decoding="async"
            className="absolute inset-0 h-full w-full object-cover transition duration-500 group-hover:scale-105"
          />
          <div
            aria-hidden="true"
            className="absolute inset-0 bg-gradient-to-t from-stone-950/85 via-stone-950/25 to-stone-950/20"
          />
          <div className="relative flex flex-col gap-1">
            <span className="inline-flex w-fit items-center gap-1 rounded-full bg-white/20 px-2.5 py-0.5 text-[11px] font-bold text-white ring-1 ring-white/25 backdrop-blur-md">
              <CuisineIcon className="h-3 w-3" aria-hidden="true" />
              {restaurant.cuisine}
            </span>
            <p className="text-[11px] font-medium text-white/90 drop-shadow-xs">{visual.tagline}</p>
          </div>
          <div className="relative flex flex-col items-end gap-1.5">
            <span
              className={`rounded-full px-2.5 py-0.5 text-[11px] font-bold shadow-xs ${
                restaurant.is_open
                  ? "bg-white text-emerald-700"
                  : "bg-stone-900/85 text-rose-200 ring-1 ring-rose-400/30 backdrop-blur-sm"
              }`}
            >
              {restaurant.is_open ? "Open" : "Closed"}
            </span>
            <span className="inline-flex items-center gap-1 rounded-full bg-stone-950/80 px-2.5 py-0.5 text-xs font-bold text-white backdrop-blur-sm">
              <Star className="h-3.5 w-3.5 fill-amber-400 text-amber-400" aria-hidden="true" />
              {restaurant.rating.toFixed(1)}
            </span>
          </div>
        </div>

        <div className="p-5">
          <div className="flex items-start justify-between gap-2">
            <div className="min-w-0">
              <h3 className="truncate text-base font-extrabold text-stone-900 group-hover:text-brand-700">
                {restaurant.name}
              </h3>
              <p className="mt-0.5 text-xs font-medium text-stone-500">
                {restaurant.city}
                {restaurant.distance_km !== null ? ` · ${restaurant.distance_km.toFixed(1)} km` : ""}
              </p>
            </div>
            <span
              className="shrink-0 rounded-lg bg-stone-100 px-2 py-1 text-xs font-bold text-stone-700"
              aria-label={`Price band ${restaurant.price_band}`}
            >
              {priceLabel}
            </span>
          </div>

          <div className="mt-3 flex flex-wrap items-center gap-2 text-xs text-stone-600">
            <span className="inline-flex items-center gap-1 rounded-full bg-stone-100/90 px-2.5 py-1">
              <MapPin className="h-3 w-3 text-brand-500" aria-hidden="true" />
              {restaurant.city}
            </span>
            <span className="inline-flex items-center gap-1 rounded-full bg-stone-100/90 px-2.5 py-1">
              <Clock className="h-3 w-3 text-stone-400" aria-hidden="true" />
              {restaurant.open_hours}
              {restaurant.travel_minutes_estimate !== null
                ? ` · ~${restaurant.travel_minutes_estimate}m`
                : ""}
            </span>
          </div>

          {/* Untrusted merchant text rendered strictly as escaped plain React text */}
          {restaurant.untrusted_description.text ? (
            <div className="mt-3.5 rounded-2xl border border-amber-200/70 bg-amber-50/50 px-3 py-2.5">
              <div className="mb-1 flex items-center gap-1 text-[10px] font-bold uppercase tracking-wider text-amber-800">
                <ShieldAlert className="h-3 w-3 text-amber-600" aria-hidden="true" />
                Merchant description (untrusted data)
              </div>
              <p className="line-clamp-3 text-xs leading-relaxed text-stone-700">
                {restaurant.untrusted_description.text}
              </p>
            </div>
          ) : null}
        </div>
      </div>

      <div className="flex items-center justify-between gap-2 border-t border-stone-100 px-5 py-3.5">
        <span className="rounded-md bg-stone-100 px-2 py-0.5 font-mono text-[11px] font-medium text-stone-500">
          {restaurant.id}
        </span>
        <button
          type="button"
          onClick={() => onSelect(restaurant.id)}
          className="btn-brand inline-flex items-center gap-1 rounded-xl px-4 py-2 text-xs font-bold text-white transition"
        >
          View Menu
          <ArrowUpRight className="h-3.5 w-3.5" aria-hidden="true" />
        </button>
      </div>
    </article>
  );
}
