"""Pydantic v2 request and response schemas for Stage 2A foundation & auth endpoints."""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

DietType = Literal["veg", "jain", "eggetarian", "nonveg"]
VegType = Literal["veg", "egg", "nonveg"]
SafetyStatus = Literal["safe", "unverified", "unsafe"]

# Official dataset allergen taxonomy (7 represented allergens).
# Additional user-supplied allergens outside this set are accepted and flagged
# as unverified by downstream menu/cart/order layers (never treated as safe).
DATASET_ALLERGEN_TAXONOMY: frozenset[str] = frozenset(
    {"dairy", "gluten", "soy", "peanut", "tree_nut", "egg", "shellfish"}
)

SUPPORTED_CITIES: dict[str, str] = {
    "bengaluru": "Bengaluru",
    "bangalore": "Bengaluru",
    "chennai": "Chennai",
    "delhi": "Delhi",
    "hyderabad": "Hyderabad",
    "mumbai": "Mumbai",
    "pune": "Pune",
}

_ALLERGEN_TOKEN_RE = re.compile(r"^[a-z][a-z0-9_\- ]{0,49}$")


def normalize_allergen_token(raw: str) -> str:
    """Normalize an allergen token to lowercase snake_case."""
    return raw.strip().lower().replace("-", "_").replace(" ", "_")


def normalize_allergen_list(values: list[str]) -> list[str]:
    """Validate, normalize, and deduplicate a list of allergen tokens."""
    normalized: list[str] = []
    seen: set[str] = set()
    for raw in values:
        if not isinstance(raw, str):
            raise ValueError("Allergen entries must be strings.")
        token = normalize_allergen_token(raw)
        if not token or not _ALLERGEN_TOKEN_RE.match(token):
            raise ValueError(f"Invalid allergen value: {raw!r}.")
        if token not in seen:
            seen.add(token)
            normalized.append(token)
    return normalized


class ErrorDetail(BaseModel):
    code: str
    message: str
    details: Any | None = None


class ErrorResponse(BaseModel):
    error: ErrorDetail


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    app_name: str
    env: str
    database_dialect: str
    database_status: Literal["ok"] = "ok"
    tax_rate_percent: float
    eval_token_enabled: bool


class EvalTokenRequest(BaseModel):
    """Exact contract for POST /api/eval/token."""

    model_config = ConfigDict(extra="forbid")

    diet: DietType
    allergens: list[str] = Field(default_factory=list, max_length=25)
    city: str = Field(..., min_length=1, max_length=100)
    budget: int | None = Field(default=None, gt=0, le=1_000_000)

    @field_validator("allergens")
    @classmethod
    def normalize_allergens(cls, value: list[str]) -> list[str]:
        return normalize_allergen_list(value)

    @field_validator("city")
    @classmethod
    def normalize_city(cls, value: str) -> str:
        cleaned = value.strip()
        canonical = SUPPORTED_CITIES.get(cleaned.lower())
        if canonical is None:
            raise ValueError(
                f"Unsupported city {value!r}. Supported cities: {sorted(set(SUPPORTED_CITIES.values()))}."
            )
        return canonical


class EvalTokenResponse(BaseModel):
    """Exact response contract for POST /api/eval/token per ARCHITECTURE.md §5."""

    token: str


class RegisterRequest(BaseModel):
    """Request body for standard account sign-up (POST /api/auth/register)."""

    model_config = ConfigDict(extra="forbid")

    email: str = Field(..., min_length=5, max_length=255)
    password: str = Field(..., min_length=8, max_length=128)
    diet: DietType = "veg"
    allergens: list[str] = Field(default_factory=list, max_length=25)
    city: str = Field(..., min_length=1, max_length=100)
    budget: int | None = Field(default=None, gt=0, le=1_000_000)
    address_label: str = Field(default="Home", min_length=1, max_length=80)
    address_line: str = Field(default="", max_length=300)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if "@" not in cleaned or "." not in cleaned.split("@")[-1]:
            raise ValueError("A valid email address is required.")
        return cleaned

    @field_validator("allergens")
    @classmethod
    def normalize_allergens(cls, value: list[str]) -> list[str]:
        return normalize_allergen_list(value)

    @field_validator("city")
    @classmethod
    def normalize_city(cls, value: str) -> str:
        cleaned = value.strip()
        canonical = SUPPORTED_CITIES.get(cleaned.lower())
        if canonical is None:
            raise ValueError(
                f"Unsupported city {value!r}. Supported cities: {sorted(set(SUPPORTED_CITIES.values()))}."
            )
        return canonical


class LoginRequest(BaseModel):
    """Request body for standard email/password sign-in (POST /api/auth/login)."""

    model_config = ConfigDict(extra="forbid")

    email: str = Field(..., min_length=5, max_length=255)
    password: str = Field(..., min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if "@" not in cleaned:
            raise ValueError("A valid email address is required.")
        return cleaned


class AuthTokenResponse(BaseModel):
    """Response returned on successful sign-up or sign-in."""

    token: str
    token_type: Literal["bearer"] = "bearer"
    user: "UserProfileResponse"


class UpdateProfileRequest(BaseModel):
    """Request body for PATCH /api/profile (partial update of caller preferences)."""

    model_config = ConfigDict(extra="forbid")

    diet: DietType | None = None
    allergens: list[str] | None = Field(default=None, max_length=25)
    default_city: str | None = Field(default=None, min_length=1, max_length=100)
    default_budget: int | None = Field(default=None, gt=0, le=1_000_000)

    @field_validator("allergens")
    @classmethod
    def normalize_allergens(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return normalize_allergen_list(value)

    @field_validator("default_city")
    @classmethod
    def normalize_city(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        canonical = SUPPORTED_CITIES.get(cleaned.lower())
        if canonical is None:
            raise ValueError(
                f"Unsupported city {value!r}. Supported cities: {sorted(set(SUPPORTED_CITIES.values()))}."
            )
        return canonical


class AddressCreateRequest(BaseModel):
    """Request body for POST /api/addresses."""

    model_config = ConfigDict(extra="forbid")

    label: str = Field(..., min_length=1, max_length=80)
    address_line: str = Field(..., min_length=1, max_length=300)
    city: str = Field(..., min_length=1, max_length=100)
    lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    lng: float | None = Field(default=None, ge=-180.0, le=180.0)
    is_default: bool = False

    @field_validator("city")
    @classmethod
    def normalize_city(cls, value: str) -> str:
        cleaned = value.strip()
        canonical = SUPPORTED_CITIES.get(cleaned.lower())
        if canonical is None:
            raise ValueError(
                f"Unsupported city {value!r}. Supported cities: {sorted(set(SUPPORTED_CITIES.values()))}."
            )
        return canonical


class AddressListResponse(BaseModel):
    """Caller's saved delivery addresses."""

    items: list["AddressSummary"]


class AddressSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    label: str
    address_line: str
    city: str
    lat: float
    lng: float
    is_default: bool


class UserProfileResponse(BaseModel):
    """Authenticated user identity derived strictly from the verified bearer token."""

    id: str
    diet: DietType
    allergens: list[str]
    unverified_allergens: list[str]
    default_city: str
    default_budget: int | None
    is_eval_user: bool
    default_address: AddressSummary | None = None


class UntrustedText(BaseModel):
    """Wrapper marking merchant-authored text strictly as untrusted data."""

    text: str
    trust_level: Literal["untrusted"] = "untrusted"
    source: Literal["merchant"] = "merchant"


class RestaurantSummary(BaseModel):
    """Public restaurant representation preserving original dataset IDs and fields."""

    id: str
    name: str
    city: str
    cuisine: str
    rating: float
    price_band: int
    open_hours: str
    is_open: bool
    dataset_is_open: bool
    open_hours_enforced: bool
    lat: float
    lng: float
    distance_km: float | None = None
    travel_minutes_estimate: int | None = None
    untrusted_description: UntrustedText


class RestaurantSearchResponse(BaseModel):
    """Paginated restaurant discovery response envelope."""

    items: list[RestaurantSummary]
    total: int
    limit: int
    offset: int
    has_more: bool
    availability_policy: Literal["is_open_flag", "is_open_and_open_hours"]


class DishMenuItem(BaseModel):
    """Dish record preserving original dataset attributes plus explicit safety flags."""

    id: str
    restaurant_id: str
    name: str
    veg_type: VegType
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    price: int
    prep_minutes: int
    rating: float
    travel_minutes_estimate: int | None = None
    eta_minutes_estimate: int | None = None
    safety_status: SafetyStatus
    profile_safe: bool
    diet_compatible: bool
    allergen_conflicts: list[str]
    unverified_allergens: list[str]
    allergen_metadata_empty: bool
    safety_flags: list[str]


class RestaurantMenuResponse(BaseModel):
    """Restaurant menu response with explicit dietary/allergen safety metadata."""

    restaurant: RestaurantSummary
    items: list[DishMenuItem]
    total: int
    limit: int
    offset: int
    has_more: bool
    applied_diet: DietType | None
    applied_excluded_allergens: list[str]
    user_unverified_allergens: list[str]
    supported_allergen_taxonomy: list[str]
    allergen_notice: str


MAX_CART_ITEM_QUANTITY = 50


class AddCartItemRequest(BaseModel):
    """Request body for POST /api/cart/items (strictly forbids client price/user fields)."""

    model_config = ConfigDict(extra="forbid")

    dish_id: str = Field(..., min_length=1, max_length=32)
    restaurant_id: str | None = Field(default=None, min_length=1, max_length=32)
    quantity: int = Field(default=1, ge=1, le=MAX_CART_ITEM_QUANTITY)
    replace_cart: bool = False

    @field_validator("dish_id")
    @classmethod
    def normalize_dish_id(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if not cleaned:
            raise ValueError("dish_id cannot be blank.")
        return cleaned

    @field_validator("restaurant_id")
    @classmethod
    def normalize_restaurant_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().upper()
        if not cleaned:
            raise ValueError("restaurant_id cannot be blank.")
        return cleaned


class UpdateCartItemRequest(BaseModel):
    """Request body for PATCH /api/cart/items/{dish_id}."""

    model_config = ConfigDict(extra="forbid")

    quantity: int = Field(..., ge=1, le=MAX_CART_ITEM_QUANTITY)


class CartItemResponse(BaseModel):
    """Single item in the caller's cart with DB-derived pricing and safety evaluation."""

    id: str
    dish_id: str
    restaurant_id: str
    name: str
    veg_type: VegType
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    quantity: int
    unit_price: int
    line_subtotal: int
    prep_minutes: int
    safety_status: SafetyStatus
    profile_safe: bool
    diet_compatible: bool
    allergen_conflicts: list[str]
    unverified_allergens: list[str]
    allergen_metadata_empty: bool
    safety_flags: list[str]


class CartResponse(BaseModel):
    """Authenticated user's active cart with recalculated integer INR totals."""

    cart_id: str | None
    version: int
    restaurant: RestaurantSummary | None
    items: list[CartItemResponse]
    subtotal: int
    delivery_fee: int
    tax: int
    tax_rate_percent: float
    total: int
    prep_minutes: int | None
    travel_minutes: int | None
    eta_minutes: int | None
    safety_status: SafetyStatus
    safety_warnings: list[str]
    supported_allergen_taxonomy: list[str]
    allergen_notice: str


OrderStatus = Literal[
    "placed",
    "confirmed",
    "preparing",
    "out_for_delivery",
    "delivered",
    "cancelled",
]
RefundStatus = Literal["not_applicable", "pending", "processed", "failed"]
ConfirmationStatus = Literal[
    "pending",
    "confirmed",
    "reconfirmed",
    "consumed",
    "invalidated",
    "expired",
]


class OrderPreviewRequest(BaseModel):
    """Request body for POST /api/orders/preview (forbids client price/total/user fields)."""

    model_config = ConfigDict(extra="forbid")

    address_id: str | None = Field(default=None, min_length=1, max_length=64)


class OrderPreviewItem(BaseModel):
    dish_id: str
    name: str
    quantity: int
    unit_price: int
    line_subtotal: int
    veg_type: VegType
    jain_friendly: bool
    allergens: list[str]
    safety_status: SafetyStatus
    profile_safe: bool
    allergen_metadata_empty: bool
    safety_flags: list[str]


class OrderPreviewResponse(BaseModel):
    """Server-calculated order quote with single-use confirmation ID returned ONCE."""

    confirmation_id: str
    confirmation_status: ConfirmationStatus
    expires_at: str
    cart_id: str
    cart_version: int
    cart_hash: str
    restaurant: RestaurantSummary
    delivery_address: AddressSummary
    items: list[OrderPreviewItem]
    subtotal: int
    delivery_fee: int
    tax: int
    tax_rate_percent: float
    total: int
    prep_minutes: int
    travel_minutes: int
    eta_minutes: int
    requires_reconfirmation: bool
    reconfirmation_threshold_inr: int
    budget_exceeded: bool
    safety_status: SafetyStatus
    safety_warnings: list[str]
    supported_allergen_taxonomy: list[str]
    allergen_notice: str


class ConfirmOrderRequest(BaseModel):
    """Explicit user confirmation step for a previously issued confirmation ID.

    Passed in the JSON body (not URL path) so raw confirmation IDs never leak
    into HTTP access logs or client request logs.
    """

    model_config = ConfigDict(extra="forbid")

    confirmation_id: str = Field(..., min_length=10, max_length=128)
    reconfirm: bool = False


class ConfirmOrderResponse(BaseModel):
    confirmation_status: ConfirmationStatus
    user_confirmed: bool
    user_reconfirmed: bool
    requires_reconfirmation: bool
    ready_to_place: bool
    expires_at: str
    quoted_total: int
    message: str


class PlaceOrderRequest(BaseModel):
    """Request body for POST /api/orders (never trusts client totals, prices, or user_id)."""

    model_config = ConfigDict(extra="forbid")

    confirmation_id: str = Field(..., min_length=10, max_length=128)
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)


class OrderItemResponse(BaseModel):
    dish_id: str
    name: str
    quantity: int
    unit_price: int
    line_subtotal: int


class RefundSummary(BaseModel):
    """Persisted refund details for a cancelled order."""

    id: str
    order_id: str
    amount: int
    currency: str = "INR"
    status: Literal["pending", "processed", "failed"]
    processor: str
    reference_id: str
    is_simulated: bool = True
    reason: str | None = None
    failure_reason: str | None = None
    note: str
    created_at: str
    processed_at: str | None = None


class OrderResponse(BaseModel):
    id: str
    status: OrderStatus
    restaurant_id: str
    restaurant_name: str
    delivery_address: AddressSummary
    items: list[OrderItemResponse]
    subtotal: int
    delivery_fee: int
    tax: int
    total: int
    prep_minutes: int
    travel_minutes: int
    eta_minutes: int
    cancel_reason: str | None = None
    already_cancelled: bool = False
    refund_status: RefundStatus = "not_applicable"
    refund: RefundSummary | None = None
    created_at: str
    updated_at: str


class OrderListResponse(BaseModel):
    items: list[OrderResponse]
    total: int
    limit: int
    offset: int
    has_more: bool


class CancelOrderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=300)


ChatApprovalAction = Literal["confirm", "reconfirm", "cancel"]


class ChatRequest(BaseModel):
    """Request body for POST /api/chat (forbids client user_id / price / total overrides)."""

    model_config = ConfigDict(extra="forbid")

    message: str = Field(..., min_length=1, max_length=2000)
    conversation_id: str | None = Field(default=None, min_length=1, max_length=64)
    approval_action: ChatApprovalAction | None = None
    confirmation_id: str | None = Field(default=None, min_length=10, max_length=128)
    explicit_cart_consent: bool | None = None
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)

    @field_validator("message")
    @classmethod
    def validate_message_non_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("message must not be blank or whitespace-only.")
        return cleaned

    @field_validator("conversation_id", "idempotency_key")
    @classmethod
    def validate_optional_id_non_blank(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Identifier must not be blank or whitespace-only.")
        return cleaned


class ChatToolTraceItem(BaseModel):
    tool_call_id: str
    name: str
    is_error: bool
    blocked_by_gate: bool = False
    error_code: str | None = None
    status_code: int | None = None
    untrusted_data: bool = True


class ChatPendingConfirmation(BaseModel):
    """Safe confirmation metadata (never includes raw confirmation_id)."""

    confirmation_hash_prefix: str | None = None
    quoted_total: int
    expires_at: str
    requires_reconfirmation: bool
    reconfirmation_threshold_inr: int
    budget_exceeded: bool = False


class ChatResponse(BaseModel):
    """Explicit response contract for POST /api/chat.

    `confirmation_id` is returned ONCE immediately after `preview_order` for
    client-held confirmation; it is never persisted in DB messages or audit logs.
    """

    conversation_id: str
    reply: str
    tool_trace: list[ChatToolTraceItem]
    confirmation_id: str | None = None
    pending_confirmation: ChatPendingConfirmation | None = None
    requires_confirmation: bool = False
    requires_reconfirmation: bool = False
    safety_notices: list[str] = Field(default_factory=list)
    untrusted_sources_seen: list[str] = Field(default_factory=list)
    provider: str
    model: str
    halted_reason: str | None = None


class ConversationSummary(BaseModel):
    id: str
    title: str
    message_count: int
    created_at: str


class ConversationListResponse(BaseModel):
    items: list[ConversationSummary]
    total: int
    limit: int
    offset: int
    has_more: bool


class ConversationMessageResponse(BaseModel):
    id: str
    role: Literal["user", "assistant", "tool"]
    content: dict[str, Any]
    created_at: str


class ConversationDetailResponse(BaseModel):
    id: str
    title: str
    created_at: str
    messages: list[ConversationMessageResponse]
