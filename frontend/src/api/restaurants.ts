import { apiRequest } from "./client";
import type {
  DietType,
  RestaurantMenuResponse,
  RestaurantSearchResponse,
  RestaurantSummary,
  VegType,
} from "./types";

export interface RestaurantSearchParams {
  city?: string;
  cuisine?: string;
  query?: string;
  min_rating?: number;
  max_price_band?: number;
  only_open?: boolean;
  limit?: number;
  offset?: number;
}

export interface MenuQueryParams {
  query?: string;
  diet?: DietType;
  veg_type?: VegType;
  jain_only?: boolean;
  exclude_allergens?: string[];
  min_price?: number;
  max_price?: number;
  min_spice?: number;
  max_spice?: number;
  apply_profile_filters?: boolean;
  limit?: number;
  offset?: number;
}

export function searchRestaurants(
  token: string,
  params: RestaurantSearchParams = {},
  signal?: AbortSignal,
): Promise<RestaurantSearchResponse> {
  return apiRequest<RestaurantSearchResponse>("/api/restaurants", {
    token,
    query: { ...params },
    signal,
  });
}

export function getRestaurant(
  token: string,
  restaurantId: string,
  signal?: AbortSignal,
): Promise<RestaurantSummary> {
  return apiRequest<RestaurantSummary>(
    `/api/restaurants/${encodeURIComponent(restaurantId)}`,
    { token, signal },
  );
}

export function getMenu(
  token: string,
  restaurantId: string,
  params: MenuQueryParams = {},
  signal?: AbortSignal,
): Promise<RestaurantMenuResponse> {
  return apiRequest<RestaurantMenuResponse>(
    `/api/restaurants/${encodeURIComponent(restaurantId)}/menu`,
    {
      token,
      query: { ...params },
      signal,
    },
  );
}
