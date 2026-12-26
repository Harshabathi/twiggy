"""Pydantic request/response models. Unknown fields (e.g. user_id) are ignored."""
from datetime import datetime, timezone
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

Diet = Literal["veg", "jain", "eggetarian", "nonveg"]

# The database holds naive UTC. The "date-time" output schema needs a timezone,
# and MCP clients validate results against it.
UtcDatetime = Annotated[
    datetime,
    AfterValidator(lambda v: v.replace(tzinfo=timezone.utc) if v.tzinfo is None else v),
]


class ProfileIn(BaseModel):
    address: str | None = None
    city: str | None = Field(None, max_length=50)
    lat: float | None = Field(None, ge=-90, le=90)
    lng: float | None = Field(None, ge=-180, le=180)
    diet: Diet | None = None
    allergens: list[str] | None = None
    budget: int | None = Field(None, gt=0)


class SignupIn(BaseModel):
    email: str
    password: str
    name: str | None = None
    profile: ProfileIn | None = None


class LoginIn(BaseModel):
    email: str
    password: str


class EvalTokenIn(BaseModel):
    diet: Diet
    allergens: list[str]
    city: str = Field(max_length=50)
    budget: int = Field(gt=0)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str | None
    name: str | None
    address: str | None
    city: str
    lat: float | None
    lng: float | None
    diet: Diet
    allergens: list[str]
    budget: int
    is_eval: bool
    created_at: datetime


class TokenOut(BaseModel):
    token: str
    user: UserOut


class EvalTokenOut(BaseModel):
    token: str


class SearchFilters(BaseModel):
    """Ranges are checked in services.py, so REST and MCP fail the same way."""

    city: str | None = None
    cuisine: str | None = None
    query: str | None = None
    veg_only: bool = False
    max_price: int | None = None
    min_rating: float | None = None
    min_spice: int | None = None
    max_eta_min: int | None = None
    sort: str = "rating"  # rating | eta | price
    limit: int = 10


class DishOut(BaseModel):
    id: str
    name: str
    price: int
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    rating: float
    prep_minutes: int
    eta_min: int
    safe: bool
    violations: list[str]
    matched_by: Literal["dish_name", "restaurant_name"] | None = None  # search only
    times_ordered: int = 0  # the user's past orders that had this dish


class RestaurantResult(BaseModel):
    id: str
    name: str
    cuisine: str
    city: str
    rating: float
    price_band: int
    eta_min: int
    description: str
    matching_dishes: list[DishOut]


class SearchOut(BaseModel):
    restaurants: list[RestaurantResult]
    hidden_unsafe_matches: int


class MenuOut(BaseModel):
    restaurant_id: str
    name: str
    cuisine: str
    city: str
    rating: float
    price_band: int
    description: str
    is_open: bool
    dishes: list[DishOut]


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=1000)
    session_id: str | None = Field(None, max_length=64)


class CartItemIn(BaseModel):
    dish_id: str
    quantity: int = 1
    replace_cart: bool = False


class QuantityIn(BaseModel):
    quantity: int


class PreviewIn(BaseModel):
    max_total: int | None = None


class OrderIn(BaseModel):
    confirmation_id: str
    high_value_confirmed: bool = False


class CartItemOut(BaseModel):
    dish_id: str
    name: str
    quantity: int
    unit_price: int
    line_total: int
    safe: bool
    violations: list[str]


class CartOut(BaseModel):
    restaurant_id: str | None
    restaurant_name: str | None
    items: list[CartItemOut]
    total: int
    issues: list[str]  # error codes that would block checkout


class PreviewOut(CartOut):
    confirmation_id: str
    expires_at: UtcDatetime
    delivery_address: str | None
    eta_min: int
    requires_reconfirmation: bool


class OrderItemOut(BaseModel):
    dish_id: str
    name: str
    quantity: int
    unit_price: int
    line_total: int


class OrderOut(BaseModel):
    order_id: int
    status: str
    restaurant_id: str
    restaurant_name: str
    items: list[OrderItemOut]
    total: int
    delivery_address: str | None
    created_at: UtcDatetime


class TrackOut(OrderOut):
    cancellable: bool
    next_status: str | None
    next_status_in_seconds: int | None


class GroupCreateIn(BaseModel):
    restaurant_id: str


class GroupJoinIn(BaseModel):
    code: str = Field(max_length=64)


class GroupItemOut(BaseModel):
    item_id: int
    dish_id: str
    name: str
    quantity: int
    unit_price: int
    line_total: int
    member_name: str
    mine: bool
    safe: bool  # for the person who added it
    violations: list[str]


class GroupOrderOut(BaseModel):
    group_id: int
    status: str  # OPEN | LOCKED | PLACED | CANCELLED | EXPIRED
    restaurant_id: str
    restaurant_name: str
    is_host: bool
    code: str | None  # host only
    expires_at: UtcDatetime
    items: list[GroupItemOut]
    my_total: int
    total: int
    issues: list[str]  # error codes that would block checkout
    order_status: str | None  # set once placed


class GroupPreviewOut(GroupOrderOut):
    confirmation_id: str
    confirmation_expires_at: UtcDatetime
    delivery_address: str | None
    eta_min: int
    requires_reconfirmation: bool


class PastDish(BaseModel):
    dish: DishOut  # at today's price
    restaurant_id: str
    restaurant_name: str
    times_ordered: int
    quantity: int  # in the newest order that had it
    issues: list[str]  # error codes that would stop it being ordered now


class LastOrder(BaseModel):
    order_id: int
    restaurant_id: str
    restaurant_name: str
    created_at: UtcDatetime
    items: list[PastDish]


class PreferencesOut(BaseModel):
    order_count: int
    favourite_dishes: list[PastDish]
    favourite_cuisines: list[str]
    last_order: LastOrder | None
