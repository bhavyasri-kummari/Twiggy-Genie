/**
 * TypeScript interfaces mirroring backend/schemas.py 1:1.
 * No backend business logic or secret fields are duplicated here.
 */

export type DietType = "veg" | "jain" | "eggetarian" | "nonveg";
export type VegType = "veg" | "egg" | "nonveg";
export type SafetyStatus = "safe" | "unverified" | "unsafe";
export type OrderStatus =
  | "placed"
  | "confirmed"
  | "preparing"
  | "out_for_delivery"
  | "delivered"
  | "cancelled";
export type ConfirmationStatus =
  | "pending"
  | "confirmed"
  | "reconfirmed"
  | "consumed"
  | "invalidated"
  | "expired";
export type ChatApprovalAction = "confirm" | "reconfirm" | "cancel";

export const SUPPORTED_DIETS: readonly DietType[] = [
  "veg",
  "jain",
  "eggetarian",
  "nonveg",
] as const;

export const SUPPORTED_CITIES: readonly string[] = [
  "Bengaluru",
  "Chennai",
  "Delhi",
  "Hyderabad",
  "Mumbai",
  "Pune",
] as const;

export const DATASET_ALLERGEN_TAXONOMY: readonly string[] = [
  "dairy",
  "egg",
  "gluten",
  "peanut",
  "shellfish",
  "soy",
  "tree_nut",
] as const;

export interface ErrorDetail {
  code: string;
  message: string;
  details?: unknown;
}

export interface ErrorResponse {
  error: ErrorDetail;
}

export interface HealthResponse {
  status: "ok";
  app_name: string;
  env: string;
  database_dialect: string;
  database_status: "ok";
  tax_rate_percent: number;
  eval_token_enabled: boolean;
}

export interface EvalTokenRequest {
  diet: DietType;
  allergens: string[];
  city: string;
  budget?: number | null;
}

export interface EvalTokenResponse {
  token: string;
}

export interface RegisterRequest {
  email: string;
  password: string;
  diet: DietType;
  allergens: string[];
  city: string;
  budget?: number | null;
  address_label?: string;
  address_line?: string;
}

export interface LoginRequest {
  email: string;
  password: string;
}

export interface AuthTokenResponse {
  token: string;
  token_type: "bearer";
  user: UserProfileResponse;
}

export interface UpdateProfileRequest {
  diet?: DietType;
  allergens?: string[];
  default_city?: string;
  default_budget?: number | null;
}

export interface AddressSummary {
  id: string;
  label: string;
  address_line: string;
  city: string;
  lat: number;
  lng: number;
  is_default: boolean;
}

export interface UserProfileResponse {
  id: string;
  diet: DietType;
  allergens: string[];
  unverified_allergens: string[];
  default_city: string;
  default_budget: number | null;
  is_eval_user: boolean;
  default_address: AddressSummary | null;
}

export interface UntrustedText {
  text: string;
  trust_level: "untrusted";
  source: "merchant";
}

export interface RestaurantSummary {
  id: string;
  name: string;
  city: string;
  cuisine: string;
  rating: number;
  price_band: number;
  open_hours: string;
  is_open: boolean;
  dataset_is_open: boolean;
  open_hours_enforced: boolean;
  lat: number;
  lng: number;
  distance_km: number | null;
  travel_minutes_estimate: number | null;
  untrusted_description: UntrustedText;
}

export interface RestaurantSearchResponse {
  items: RestaurantSummary[];
  total: number;
  limit: number;
  offset: number;
  has_more: boolean;
  availability_policy: "is_open_flag" | "is_open_and_open_hours";
}

export interface DishMenuItem {
  id: string;
  restaurant_id: string;
  name: string;
  veg_type: VegType;
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  price: number;
  prep_minutes: number;
  rating: number;
  travel_minutes_estimate: number | null;
  eta_minutes_estimate: number | null;
  safety_status: SafetyStatus;
  profile_safe: boolean;
  diet_compatible: boolean;
  allergen_conflicts: string[];
  unverified_allergens: string[];
  allergen_metadata_empty: boolean;
  safety_flags: string[];
}

export interface RestaurantMenuResponse {
  restaurant: RestaurantSummary;
  items: DishMenuItem[];
  total: number;
  limit: number;
  offset: number;
  has_more: boolean;
  applied_diet: DietType | null;
  applied_excluded_allergens: string[];
  user_unverified_allergens: string[];
  supported_allergen_taxonomy: string[];
  allergen_notice: string;
}

export interface AddCartItemRequest {
  dish_id: string;
  restaurant_id?: string | null;
  quantity?: number;
  replace_cart?: boolean;
}

export interface UpdateCartItemRequest {
  quantity: number;
}

export interface CartItemResponse {
  id: string;
  dish_id: string;
  restaurant_id: string;
  name: string;
  veg_type: VegType;
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  quantity: number;
  unit_price: number;
  line_subtotal: number;
  prep_minutes: number;
  safety_status: SafetyStatus;
  profile_safe: boolean;
  diet_compatible: boolean;
  allergen_conflicts: string[];
  unverified_allergens: string[];
  allergen_metadata_empty: boolean;
  safety_flags: string[];
}

export interface CartResponse {
  cart_id: string | null;
  version: number;
  restaurant: RestaurantSummary | null;
  items: CartItemResponse[];
  subtotal: number;
  delivery_fee: number;
  tax: number;
  tax_rate_percent: number;
  total: number;
  prep_minutes: number | null;
  travel_minutes: number | null;
  eta_minutes: number | null;
  safety_status: SafetyStatus;
  safety_warnings: string[];
  supported_allergen_taxonomy: string[];
  allergen_notice: string;
}

export interface OrderPreviewItem {
  dish_id: string;
  name: string;
  quantity: number;
  unit_price: number;
  line_subtotal: number;
  veg_type: VegType;
  jain_friendly: boolean;
  allergens: string[];
  safety_status: SafetyStatus;
  profile_safe: boolean;
  allergen_metadata_empty: boolean;
  safety_flags: string[];
}

export interface OrderPreviewResponse {
  confirmation_id: string;
  confirmation_status: ConfirmationStatus;
  expires_at: string;
  cart_id: string;
  cart_version: number;
  cart_hash: string;
  restaurant: RestaurantSummary;
  delivery_address: AddressSummary;
  items: OrderPreviewItem[];
  subtotal: number;
  delivery_fee: number;
  tax: number;
  tax_rate_percent: number;
  total: number;
  prep_minutes: number;
  travel_minutes: number;
  eta_minutes: number;
  requires_reconfirmation: boolean;
  reconfirmation_threshold_inr: number;
  budget_exceeded: boolean;
  safety_status: SafetyStatus;
  safety_warnings: string[];
  supported_allergen_taxonomy: string[];
  allergen_notice: string;
}

export interface ConfirmOrderRequest {
  confirmation_id: string;
  reconfirm: boolean;
}

export interface ConfirmOrderResponse {
  confirmation_status: ConfirmationStatus;
  user_confirmed: boolean;
  user_reconfirmed: boolean;
  requires_reconfirmation: boolean;
  ready_to_place: boolean;
  expires_at: string;
  quoted_total: number;
  message: string;
}

export interface PlaceOrderRequest {
  confirmation_id: string;
  idempotency_key?: string | null;
}

export interface OrderItemResponse {
  dish_id: string;
  name: string;
  quantity: number;
  unit_price: number;
  line_subtotal: number;
}

export type RefundStatus = "not_applicable" | "pending" | "processed" | "failed";

export interface RefundSummary {
  id: string;
  order_id: string;
  amount: number;
  currency: string;
  status: "pending" | "processed" | "failed";
  processor: string;
  reference_id: string;
  is_simulated: boolean;
  reason: string | null;
  failure_reason: string | null;
  note: string;
  created_at: string;
  processed_at: string | null;
}

export interface OrderResponse {
  id: string;
  status: OrderStatus;
  restaurant_id: string;
  restaurant_name: string;
  delivery_address: AddressSummary;
  items: OrderItemResponse[];
  subtotal: number;
  delivery_fee: number;
  tax: number;
  total: number;
  prep_minutes: number;
  travel_minutes: number;
  eta_minutes: number;
  cancel_reason: string | null;
  already_cancelled: boolean;
  refund_status: RefundStatus;
  refund?: RefundSummary | null;
  created_at: string;
  updated_at: string;
}

export interface OrderListResponse {
  items: OrderResponse[];
  total: number;
  limit: number;
  offset: number;
  has_more: boolean;
}

export interface CancelOrderRequest {
  reason?: string | null;
}

export interface ChatRequest {
  message: string;
  conversation_id?: string | null;
  approval_action?: ChatApprovalAction | null;
  confirmation_id?: string | null;
  explicit_cart_consent?: boolean | null;
  idempotency_key?: string | null;
}

export interface ChatToolTraceItem {
  tool_call_id: string;
  name: string;
  is_error: boolean;
  blocked_by_gate: boolean;
  error_code: string | null;
  status_code: number | null;
  untrusted_data: boolean;
}

export interface ChatPendingConfirmation {
  confirmation_hash_prefix: string | null;
  quoted_total: number;
  expires_at: string;
  requires_reconfirmation: boolean;
  reconfirmation_threshold_inr: number;
  budget_exceeded: boolean;
}

export interface ChatResponse {
  conversation_id: string;
  reply: string;
  tool_trace: ChatToolTraceItem[];
  confirmation_id: string | null;
  pending_confirmation: ChatPendingConfirmation | null;
  requires_confirmation: boolean;
  requires_reconfirmation: boolean;
  safety_notices: string[];
  untrusted_sources_seen: string[];
  provider: string;
  model: string;
  halted_reason: string | null;
}

export interface ConversationSummary {
  id: string;
  title: string;
  message_count: number;
  created_at: string;
}

export interface ConversationListResponse {
  items: ConversationSummary[];
  total: number;
  limit: number;
  offset: number;
  has_more: boolean;
}

export interface ConversationMessageResponse {
  id: string;
  role: "user" | "assistant" | "tool";
  content: Record<string, unknown>;
  created_at: string;
}

export interface ConversationDetailResponse {
  id: string;
  title: string;
  created_at: string;
  messages: ConversationMessageResponse[];
}
