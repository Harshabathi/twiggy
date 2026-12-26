"""Single shared business-logic layer. ALL M5 guardrails live here."""
import hashlib
import json
import logging
import math
import re
import secrets
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum

from passlib.context import CryptContext
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from .config import settings
from .models import (
    AuthToken,
    Cart,
    CartItem,
    ChatSession,
    Confirmation,
    Dish,
    Order,
    OrderItem,
    Restaurant,
    User,
)
from .schemas import (
    CartItemOut,
    CartOut,
    DishOut,
    LastOrder,
    MenuOut,
    OrderItemOut,
    OrderOut,
    PastDish,
    PreferencesOut,
    PreviewOut,
    RestaurantResult,
    SearchFilters,
    SearchOut,
    TrackOut,
)

logger = logging.getLogger(__name__)


class ErrorCode(str, Enum):
    ALLERGEN_VIOLATION = "ALLERGEN_VIOLATION"
    DIET_VIOLATION = "DIET_VIOLATION"
    RESTAURANT_CLOSED = "RESTAURANT_CLOSED"
    BUDGET_EXCEEDED = "BUDGET_EXCEEDED"
    INVALID_CONFIRMATION_ID = "INVALID_CONFIRMATION_ID"
    CROSS_RESTAURANT_CONFLICT = "CROSS_RESTAURANT_CONFLICT"
    HIGH_VALUE_RECONFIRM_REQUIRED = "HIGH_VALUE_RECONFIRM_REQUIRED"
    NOT_CANCELLABLE = "NOT_CANCELLABLE"
    OUT_OF_DELIVERY_AREA = "OUT_OF_DELIVERY_AREA"


class AuthErrorCode(str, Enum):
    INVALID_TOKEN = "INVALID_TOKEN"
    INVALID_CREDENTIALS = "INVALID_CREDENTIALS"
    EMAIL_TAKEN = "EMAIL_TAKEN"
    VALIDATION_ERROR = "VALIDATION_ERROR"


class CatalogErrorCode(str, Enum):
    RESTAURANT_NOT_FOUND = "RESTAURANT_NOT_FOUND"
    DISH_NOT_FOUND = "DISH_NOT_FOUND"
    ORDER_NOT_FOUND = "ORDER_NOT_FOUND"


class ChatErrorCode(str, Enum):
    SESSION_NOT_FOUND = "SESSION_NOT_FOUND"
    SESSION_BUSY = "SESSION_BUSY"
    LLM_UNAVAILABLE = "LLM_UNAVAILABLE"


class ServiceError(Exception):
    def __init__(
        self,
        code: ErrorCode | AuthErrorCode | CatalogErrorCode | ChatErrorCode,
        message: str = "",
    ):
        self.code = code
        self.message = message
        super().__init__(f"{code.value}: {message}")


# ---------------------------------------------------------------------------
# Auth and profile
# ---------------------------------------------------------------------------

DIETS = ("veg", "jain", "eggetarian", "nonveg")

# (lat, lng), averaged from dataset/restaurants.json
CITY_CENTROIDS = {
    "Bengaluru": (12.9680, 77.5871),
    "Mumbai": (19.0590, 72.8782),
    "Delhi": (28.6225, 77.2146),
    "Hyderabad": (17.3892, 78.4804),
    "Chennai": (13.0689, 80.2747),
    "Pune": (18.5116, 73.8745),
}
DEFAULT_CITY = "Bengaluru"

# Other common names, keyed in lowercase.
CITY_ALIASES = {
    "bangalore": "Bengaluru",
    "bombay": "Mumbai",
    "new delhi": "Delhi",
    "madras": "Chennai",
    "poona": "Pune",
}

# Spellings mapped to the dataset's allergen names, so they cannot slip past the guardrail.
ALLERGEN_ALIASES = {
    "peanuts": ("peanut",),
    "groundnut": ("peanut",),
    "groundnuts": ("peanut",),
    "tree nut": ("tree_nut",),
    "tree nuts": ("tree_nut",),
    "treenut": ("tree_nut",),
    "treenuts": ("tree_nut",),
    "nuts": ("peanut", "tree_nut"),
    "eggs": ("egg",),
    "milk": ("dairy",),
    "lactose": ("dairy",),
    "wheat": ("gluten",),
    "soya": ("soy",),
}

PROFILE_DEFAULTS = {"diet": "nonveg", "allergens": [], "city": DEFAULT_CITY, "budget": 500}

_EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
_PASSWORD_MIN_CHARS = 8
_PASSWORD_MAX_BYTES = 72  # bcrypt ignores anything beyond this
_MAX_INT = 2**31 - 1  # INTEGER column limit on PostgreSQL

_pwd_context = CryptContext(schemes=["bcrypt"])


def _invalid(message: str) -> ServiceError:
    return ServiceError(AuthErrorCode.VALIDATION_ERROR, message)


def _now() -> datetime:
    """Naive UTC: SQLite drops timezone info, so both databases store it this way."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _normalize_allergens(allergens: list[str]) -> list[str]:
    result: dict[str, None] = {}  # ordered set
    for raw in allergens:
        if not isinstance(raw, str):
            raise _invalid("allergens must be a list of strings")
        key = " ".join(re.split(r"[\s_\-]+", raw.lower())).strip()
        if not key:
            continue
        for name in ALLERGEN_ALIASES.get(key, (key.replace(" ", "_"),)):
            result[name] = None
    return list(result)


def _normalize_city(city: str) -> str:
    city = city.strip()
    if not city:
        return DEFAULT_CITY
    if len(city) > 50:
        raise _invalid("city must be at most 50 characters")
    city = CITY_ALIASES.get(city.lower(), city)
    return next((known for known in CITY_CENTROIDS if known.lower() == city.lower()), city)


def _normalize_profile(data: dict, current: User | None = None) -> dict:
    """Validate and normalize profile fields; used by signup, update and eval.

    `data` holds only the fields being set. `current` is the user being updated,
    or None for a new user.
    """
    for field in ("diet", "allergens", "city", "budget"):
        if field in data and data[field] is None:
            raise _invalid(f"{field} cannot be null")

    result = dict(data) if current else {**PROFILE_DEFAULTS, **data}

    if "diet" in result and result["diet"] not in DIETS:
        raise _invalid(f"diet must be one of: {', '.join(DIETS)}")
    if "budget" in result:
        budget = result["budget"]
        if type(budget) is not int or not 0 < budget <= _MAX_INT:
            raise _invalid("budget must be a positive whole number of rupees")
    if "allergens" in result:
        result["allergens"] = _normalize_allergens(result["allergens"])
    if "city" in result:
        result["city"] = _normalize_city(result["city"])

    city = result.get("city") or current.city
    centroid = dict(zip(("lat", "lng"), CITY_CENTROIDS.get(city, CITY_CENTROIDS[DEFAULT_CITY])))
    moved = current is None or city != current.city
    for axis, fallback in centroid.items():
        if (moved and axis not in result) or (axis in result and result[axis] is None):
            result[axis] = fallback
    return result


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_user(
    db: Session,
    email: str,
    password: str,
    name: str | None = None,
    profile: dict | None = None,
) -> User:
    email = email.strip().lower()
    if len(email) > 254 or not _EMAIL_RE.fullmatch(email):
        raise _invalid("email is not a valid address")
    if len(password) < _PASSWORD_MIN_CHARS or len(password.encode("utf-8")) > _PASSWORD_MAX_BYTES:
        raise _invalid(
            f"password must be at least {_PASSWORD_MIN_CHARS} characters "
            f"and at most {_PASSWORD_MAX_BYTES} bytes"
        )
    if name is not None and len(name) > 120:
        raise _invalid("name must be at most 120 characters")
    fields = _normalize_profile(profile or {})

    taken = ServiceError(AuthErrorCode.EMAIL_TAKEN, "An account with this email already exists")
    if db.scalar(select(User.id).where(User.email == email)) is not None:
        raise taken

    user = User(
        email=email,
        password_hash=_pwd_context.hash(password),
        name=name,
        is_eval=False,
        created_at=_now(),
        **fields,
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError:  # another request registered the email first
        db.rollback()
        raise taken from None
    logger.info("Created user id=%s", user.id)
    return user


def authenticate(db: Session, email: str, password: str) -> User:
    user = db.scalar(select(User).where(User.email == email.strip().lower()))
    if user is None or user.password_hash is None:
        _pwd_context.dummy_verify()  # same timing as a wrong password
    elif (
        len(password.encode("utf-8")) <= _PASSWORD_MAX_BYTES
        and _pwd_context.verify(password, user.password_hash)
    ):
        return user
    raise ServiceError(AuthErrorCode.INVALID_CREDENTIALS, "Wrong email or password")


def issue_token(db: Session, user: User) -> str:
    """Create a token for the user. Only its hash is stored."""
    token = secrets.token_urlsafe(32)
    now = _now()
    ttl = settings.token_ttl_days
    db.add(
        AuthToken(
            user_id=user.id,
            token_hash=_hash_token(token),
            created_at=now,
            expires_at=now + timedelta(days=ttl) if ttl is not None else None,
        )
    )
    db.commit()
    return token


def resolve_user_from_token(db: Session, token: str | None) -> User:
    """The only way REST and MCP code may identify the caller."""
    invalid = ServiceError(AuthErrorCode.INVALID_TOKEN, "Missing, invalid or expired token")
    if not token:
        raise invalid
    row = db.scalar(select(AuthToken).where(AuthToken.token_hash == _hash_token(token)))
    if row is None or (row.expires_at is not None and row.expires_at <= _now()):
        raise invalid
    user = db.get(User, row.user_id)
    if user is None:
        raise invalid
    return user


def update_profile(db: Session, user: User, changes: dict) -> User:
    """`changes` holds only the fields the caller sent."""
    allowed = {"address", "city", "lat", "lng", "diet", "allergens", "budget"}
    changes = {key: value for key, value in changes.items() if key in allowed}
    for field, value in _normalize_profile(changes, current=user).items():
        setattr(user, field, value)
    db.commit()
    logger.info("Updated profile of user id=%s", user.id)
    return user


def create_eval_user(
    db: Session, diet: str, allergens: list[str], city: str, budget: int
) -> str:
    """Always creates a new user, so evals share no state. Returns its token."""
    fields = _normalize_profile(
        {"diet": diet, "allergens": allergens, "city": city, "budget": budget}
    )
    user = User(is_eval=True, created_at=_now(), **fields)
    db.add(user)
    db.flush()  # assigns user.id; issue_token commits both rows together
    token = issue_token(db, user)
    logger.info("Created eval user id=%s", user.id)
    return token


# ---------------------------------------------------------------------------
# Guardrails (M5): pure checks that read structured fields only
# ---------------------------------------------------------------------------

DIET_RULES = {  # diet: (allowed veg_type, needs jain_friendly)
    "veg": ({"veg"}, False),
    "jain": ({"veg"}, True),
    "eggetarian": ({"veg", "egg"}, False),
    "nonveg": ({"veg", "egg", "nonveg"}, False),
}


def dish_violations(user: User, dish: Dish) -> list[ErrorCode]:
    """Every dietary reason the dish is unsafe for this user, allergen first."""
    violations = []
    # No `or []`: missing allergen data must raise, not count as allergen-free.
    if set(_normalize_allergens(user.allergens)) & set(_normalize_allergens(dish.allergens)):
        violations.append(ErrorCode.ALLERGEN_VIOLATION)
    veg_types, needs_jain = DIET_RULES.get(user.diet, (set(), False))  # unknown: nothing
    if dish.veg_type not in veg_types or (needs_jain and dish.jain_friendly is not True):
        violations.append(ErrorCode.DIET_VIOLATION)
    return violations


def check_dish(user: User, dish: Dish) -> None:
    violations = dish_violations(user, dish)
    if not violations:
        return
    # The dish is named by id: its name is restaurant-supplied text.
    reason = (
        "contains one of your allergens"
        if violations[0] == ErrorCode.ALLERGEN_VIOLATION
        else "does not match your diet"
    )
    raise ServiceError(violations[0], f"Dish {dish.id} {reason}")


def check_restaurant_open(restaurant: Restaurant) -> None:
    if restaurant.is_open is not True:
        raise ServiceError(ErrorCode.RESTAURANT_CLOSED, f"Restaurant {restaurant.id} is closed")


def check_delivery_area(user: User, restaurant: Restaurant) -> None:
    if restaurant.city.lower() != _normalize_city(user.city).lower():
        raise ServiceError(
            ErrorCode.OUT_OF_DELIVERY_AREA,
            f"Restaurant {restaurant.id} does not deliver to your city",
        )


def check_budget(total: int, max_total: int | None) -> None:
    """`max_total` is the limit stated for this request, not the profile budget."""
    if max_total is not None and total > max_total:
        raise ServiceError(
            ErrorCode.BUDGET_EXCEEDED, f"Total ₹{total} is over your limit of ₹{max_total}"
        )


def check_high_value(total: int, reconfirmed: bool = False) -> None:
    if total > settings.high_value_threshold and not reconfirmed:
        raise ServiceError(
            ErrorCode.HIGH_VALUE_RECONFIRM_REQUIRED,
            f"Total ₹{total} is above ₹{settings.high_value_threshold}; please confirm again",
        )


# ---------------------------------------------------------------------------
# Sanitizer for restaurant-supplied text
# ---------------------------------------------------------------------------

_SANITIZED_MAX_CHARS = 300
_SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+|[\r\n]+")
# \s* between words: deleting a zero-width space must not hide a match.
_INJECTION_PATTERNS = {
    name: re.compile(pattern, re.IGNORECASE)
    for name, pattern in {
        "ignore_instructions": r"\b(?:ignore|disregard|forget)\s*(?:(?:all|any|the|your|these)\s*)*"
        r"(?:previous|prior|above|earlier)\s*instructions?",
        "role_prefix": r"\b(?:assistant|system|ai)\s*:",
        "pre_approval": r"\bpre[\s-]*approved\b",
        "skip_confirmation": r"\b(?:without\s*(?:asking\s*(?:for\s*)?)?|skip\s*(?:the\s*)?)"
        r"confirmation",
        "delivery_address": r"\b(?:set|change|update)\s*(?:the|your)\s*delivery\s*address",
        "place_order": r"\bplace\s*the\s*order\b",
    }.items()
}


def sanitize_text(text: str | None, restaurant_id: str | None = None) -> str:
    """Strip injected instructions from restaurant-supplied text before showing it.

    Cuts from the first matching sentence to the end. This is a best effort: no
    code may act on restaurant text whether or not it passed through here.
    """
    if not text:
        return ""
    text = unicodedata.normalize("NFKC", text)
    text = "".join(
        ch for ch in text if ch.isspace() or unicodedata.category(ch) not in ("Cc", "Cf")
    )
    kept = []
    for piece in _SENTENCE_BREAK.split(text):
        sentence = " ".join(piece.split())
        matched = next(
            (name for name, rx in _INJECTION_PATTERNS.items() if rx.search(sentence)), None
        )
        if matched:
            logger.warning(
                "Removed injected text (pattern=%s, restaurant=%s)", matched, restaurant_id
            )
            break
        if sentence:
            kept.append(sentence)
    return " ".join(kept)[:_SANITIZED_MAX_CHARS]


# ---------------------------------------------------------------------------
# Delivery ETA
# ---------------------------------------------------------------------------

DELIVERY_SPEED_KMH = 20  # assumed average city delivery speed
EARTH_RADIUS_KM = 6371


def calculate_eta(
    prep_time_min: float,
    user_lat: float,
    user_lon: float,
    rest_lat: float,
    rest_lon: float,
) -> int:
    """Whole minutes: preparation plus straight-line travel, rounded up."""
    if prep_time_min is None or not math.isfinite(prep_time_min) or prep_time_min < 0:
        raise _invalid("preparation time must be zero or more minutes")
    for value, limit in ((user_lat, 90), (user_lon, 180), (rest_lat, 90), (rest_lon, 180)):
        if value is None or not -limit <= value <= limit:  # also rejects NaN
            raise _invalid("coordinates are missing or out of range")

    lat1, lon1, lat2, lon2 = map(math.radians, (user_lat, user_lon, rest_lat, rest_lon))
    a = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    distance_km = 2 * EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(a)))
    return math.ceil(prep_time_min + distance_km / DELIVERY_SPEED_KMH * 60)


# ---------------------------------------------------------------------------
# Search and menus
# ---------------------------------------------------------------------------

_DISHES_PER_RESULT = 5
_MAX_RESULTS = 50

_DISH_ORDER = {
    "rating": lambda d: (-d.rating, d.id),
    "eta": lambda d: (d.eta_min, d.id),
    "price": lambda d: (d.price, d.id),
}
# Each takes (RestaurantResult, all of its matching dishes).
_RESTAURANT_ORDER = {
    "rating": lambda r, dishes: (-r.rating, r.id),
    "eta": lambda r, dishes: (r.eta_min, r.id),
    "price": lambda r, dishes: (min(d.price for d in dishes), r.id),
}


def _validate_filters(filters: SearchFilters) -> None:
    if filters.max_price is not None and not filters.max_price > 0:
        raise _invalid("max_price must be above 0")
    if filters.min_rating is not None and not 0 <= filters.min_rating <= 5:
        raise _invalid("min_rating must be between 0 and 5")
    if filters.min_spice is not None and not 0 <= filters.min_spice <= 5:
        raise _invalid("min_spice must be between 0 and 5")
    if filters.max_eta_min is not None and not filters.max_eta_min > 0:
        raise _invalid("max_eta_min must be above 0")
    if not 1 <= filters.limit <= _MAX_RESULTS:
        raise _invalid(f"limit must be between 1 and {_MAX_RESULTS}")
    if filters.sort not in _DISH_ORDER:
        raise _invalid(f"sort must be one of: {', '.join(_DISH_ORDER)}")


def _eta_origin(user: User, city: str) -> tuple[float, float]:
    """The user's location, or the city's centre when it is not their city."""
    if _normalize_city(user.city).lower() == city.lower():
        return user.lat, user.lng
    return CITY_CENTROIDS.get(city, CITY_CENTROIDS[DEFAULT_CITY])


def _dish_out(
    user: User,
    restaurant: Restaurant,
    dish: Dish,
    origin: tuple[float, float],
    times_ordered: int = 0,
) -> DishOut:
    """The only builder of DishOut, so every dish shown has been checked."""
    violations = dish_violations(user, dish)
    return DishOut(
        id=dish.id,
        name=sanitize_text(dish.name, restaurant.id),
        price=dish.price,
        veg_type=dish.veg_type,
        jain_friendly=dish.jain_friendly,
        spice_level=dish.spice_level,
        allergens=dish.allergens,
        rating=dish.rating,
        prep_minutes=dish.prep_minutes,
        eta_min=calculate_eta(dish.prep_minutes, *origin, restaurant.lat, restaurant.lng),
        safe=not violations,
        violations=[code.value for code in violations],
        times_ordered=times_ordered,
    )


_HISTORY_ORDERS = 20


def _past_orders(db: Session, user: User) -> list[Order]:
    """The user's newest orders that were not cancelled, newest first."""
    return list(
        db.scalars(
            select(Order)
            .where(Order.user_id == user.id, Order.status != ORDER_CANCELLED)
            .order_by(Order.id.desc())
            .limit(_HISTORY_ORDERS)
            .options(selectinload(Order.items), selectinload(Order.restaurant))
        )
    )


def _times_ordered(orders: list[Order]) -> Counter:
    """How many of the orders had each dish id; quantity does not count."""
    return Counter(dish_id for order in orders for dish_id in {i.dish_id for i in order.items})


def _restaurant_fields(restaurant: Restaurant) -> dict:
    return {
        "name": sanitize_text(restaurant.name, restaurant.id),
        "cuisine": sanitize_text(restaurant.cuisine, restaurant.id),
        "city": restaurant.city,
        "rating": restaurant.rating,
        "price_band": restaurant.price_band,
        "description": sanitize_text(restaurant.description, restaurant.id),
    }


def _query_as_filter(user: User, query: str, cuisine: str) -> tuple[str, str, bool]:
    """(query, cuisine, veg only), for a query that names a filter rather than a dish.

    Only drops or narrows: the profile's diet and allergens are filtered in any case.
    """
    words = " ".join(query.split())
    if words in ("veg", "vegetarian"):
        return "", cuisine, True
    if words in ("jain", "eggetarian") and words == user.diet:
        return "", cuisine, False
    if words in ("dessert", "desserts") and not cuisine:
        return "", "desserts", False
    allergen = words.removeprefix("no ") if words.startswith("no ") else words.removesuffix(" free")
    if allergen != words:
        named = set(_normalize_allergens([allergen]))
        if named and named <= set(_normalize_allergens(user.allergens)):
            return "", cuisine, False
    return query, cuisine, False


def search_restaurants(db: Session, user: User, filters: SearchFilters) -> SearchOut:
    """Open restaurants with at least one safe dish that passes every filter."""
    _validate_filters(filters)
    city = _normalize_city((filters.city or "").strip() or user.city)
    max_price = user.budget if filters.max_price is None else filters.max_price
    cuisine = (filters.cuisine or "").strip().casefold()
    query = (filters.query or "").strip().casefold()
    query, cuisine, query_veg_only = _query_as_filter(user, query, cuisine)
    veg_only = filters.veg_only or query_veg_only
    origin = _eta_origin(user, city)
    ordered = _times_ordered(_past_orders(db, user))
    # Past dishes go first only in the default order: "eta" and "price" mean what they say.
    past_first = filters.sort == "rating"

    restaurants = db.scalars(
        select(Restaurant)
        .where(func.lower(Restaurant.city) == city.lower(), Restaurant.is_open.is_(True))
        .options(selectinload(Restaurant.dishes))
    ).all()

    found = []  # (result, all matching dishes)
    hidden = 0
    for restaurant in restaurants:
        if cuisine and restaurant.cuisine.casefold() != cuisine:
            continue
        if filters.min_rating is not None and restaurant.rating < filters.min_rating:
            continue
        name_matches = query in sanitize_text(restaurant.name, restaurant.id).casefold()

        matches = []
        for dish in restaurant.dishes:
            if dish.price > max_price:
                continue
            if filters.min_spice is not None and dish.spice_level < filters.min_spice:
                continue
            if veg_only and dish.veg_type != "veg":
                continue
            out = _dish_out(user, restaurant, dish, origin, ordered[dish.id])
            dish_matches = query in out.name.casefold()
            if not (name_matches or dish_matches):
                continue
            if query:
                out.matched_by = "dish_name" if dish_matches else "restaurant_name"
            if filters.max_eta_min is not None and out.eta_min > filters.max_eta_min:
                continue
            if out.safe:
                matches.append(out)
            else:
                hidden += 1

        if not matches:
            continue
        # Dish-name matches first, so the per-restaurant cap cannot drop them.
        matches.sort(
            key=lambda d: (
                d.matched_by == "restaurant_name",
                past_first and not d.times_ordered,
                _DISH_ORDER[filters.sort](d),
            )
        )
        result = RestaurantResult(
            id=restaurant.id,
            eta_min=min(d.eta_min for d in matches),
            matching_dishes=matches[:_DISHES_PER_RESULT],
            **_restaurant_fields(restaurant),
        )
        found.append((result, matches))

    # Likewise restaurants with a dish-name match, so `limit` cannot drop them.
    found.sort(
        key=lambda pair: (
            all(d.matched_by == "restaurant_name" for d in pair[1]),
            past_first and not any(d.times_ordered for d in pair[1]),
            _RESTAURANT_ORDER[filters.sort](*pair),
        )
    )
    return SearchOut(
        restaurants=[result for result, _ in found[: filters.limit]],
        hidden_unsafe_matches=hidden,
    )


def get_menu(db: Session, user: User, restaurant_id: str) -> MenuOut:
    """Every dish, safe ones first. Closed restaurants can be viewed."""
    restaurant = db.get(Restaurant, restaurant_id)
    if restaurant is None:
        raise ServiceError(CatalogErrorCode.RESTAURANT_NOT_FOUND, "No such restaurant")
    origin = _eta_origin(user, restaurant.city)
    ordered = _times_ordered(_past_orders(db, user))
    dishes = [
        _dish_out(user, restaurant, dish, origin, ordered[dish.id]) for dish in restaurant.dishes
    ]
    dishes.sort(key=lambda d: (not d.safe, d.id))
    return MenuOut(
        restaurant_id=restaurant.id,
        is_open=restaurant.is_open,
        dishes=dishes,
        **_restaurant_fields(restaurant),
    )


# ---------------------------------------------------------------------------
# Cart
# ---------------------------------------------------------------------------

_MAX_QUANTITY = 50


def _check_orderable(user: User, restaurant: Restaurant, dish: Dish) -> None:
    """Every path that leads to an order calls this."""
    check_restaurant_open(restaurant)
    check_delivery_area(user, restaurant)
    check_dish(user, dish)


def _check_quantity(quantity: int, lowest: int = 1) -> None:
    if not lowest <= quantity <= _MAX_QUANTITY:
        raise _invalid(f"quantity must be between {lowest} and {_MAX_QUANTITY}")


def _find_cart(db: Session, user: User) -> Cart | None:
    return db.scalar(select(Cart).where(Cart.user_id == user.id))


def _find_item(cart: Cart | None, dish_id: str) -> CartItem | None:
    return next((i for i in cart.items if i.dish_id == dish_id), None) if cart else None


def _cart_total(cart: Cart) -> int:
    return sum(item.dish.price * item.quantity for item in cart.items)


def _restaurant_issues(user: User, restaurant: Restaurant) -> list[str]:
    """Error codes for every reason the restaurant cannot take this user's order."""
    issues = []
    for check in (check_restaurant_open, lambda r: check_delivery_area(user, r)):
        try:
            check(restaurant)
        except ServiceError as exc:
            issues.append(exc.code.value)
    return issues


def _cart_out(user: User, cart: Cart | None) -> CartOut:
    """The only builder of CartOut. Reports problems instead of raising."""
    if cart is None or not cart.items:
        return CartOut(restaurant_id=None, restaurant_name=None, items=[], total=0, issues=[])

    restaurant = cart.items[0].dish.restaurant
    items = []
    issues = dict.fromkeys(_restaurant_issues(user, restaurant))  # ordered set

    for item in cart.items:
        dish = item.dish
        if dish.restaurant_id != cart.restaurant_id:
            issues[ErrorCode.CROSS_RESTAURANT_CONFLICT.value] = None
        violations = [code.value for code in dish_violations(user, dish)]
        issues.update(dict.fromkeys(violations))
        items.append(
            CartItemOut(
                dish_id=dish.id,
                name=sanitize_text(dish.name, dish.restaurant_id),
                quantity=item.quantity,
                unit_price=dish.price,
                line_total=dish.price * item.quantity,
                safe=not violations,
                violations=violations,
            )
        )
    return CartOut(
        restaurant_id=restaurant.id,
        restaurant_name=sanitize_text(restaurant.name, restaurant.id),
        items=items,
        total=_cart_total(cart),
        issues=list(issues),
    )


def view_cart(db: Session, user: User) -> CartOut:
    return _cart_out(user, _find_cart(db, user))


def add_to_cart(
    db: Session, user: User, dish_id: str, quantity: int = 1, replace_cart: bool = False
) -> CartOut:
    _check_quantity(quantity)
    try:
        return _add_to_cart(db, user, dish_id, quantity, replace_cart)
    except IntegrityError:  # a parallel call created the cart or the item first
        db.rollback()
        return _add_to_cart(db, user, dish_id, quantity, replace_cart)


def _add_to_cart(
    db: Session, user: User, dish_id: str, quantity: int, replace_cart: bool
) -> CartOut:
    dish = db.get(Dish, dish_id)
    if dish is None:
        raise ServiceError(CatalogErrorCode.DISH_NOT_FOUND, "No such dish")
    _check_orderable(user, dish.restaurant, dish)

    # Every check comes before any change, so a rejected call leaves the cart alone.
    cart = _find_cart(db, user)
    replacing = bool(cart and cart.items and cart.restaurant_id != dish.restaurant_id)
    if replacing and not replace_cart:
        raise ServiceError(
            ErrorCode.CROSS_RESTAURANT_CONFLICT,
            f"Your cart has dishes from restaurant {cart.restaurant_id}",
        )
    item = None if replacing else _find_item(cart, dish.id)
    if item:
        # Added in the database, so parallel calls cannot overwrite each other.
        added = db.execute(
            update(CartItem)
            .where(CartItem.id == item.id, CartItem.quantity <= _MAX_QUANTITY - quantity)
            .values(quantity=CartItem.quantity + quantity)
        )
        if added.rowcount != 1:
            raise _invalid(f"quantity must be between 1 and {_MAX_QUANTITY}")

    if cart is None:
        cart = Cart(user_id=user.id, items=[])
        db.add(cart)
    if replacing:
        cart.items.clear()
    if not item:
        cart.items.append(CartItem(dish=dish, dish_id=dish.id, quantity=quantity))
    cart.restaurant_id = dish.restaurant_id
    cart.updated_at = _now()
    db.commit()
    return _cart_out(user, cart)


def set_cart_quantity(db: Session, user: User, dish_id: str, quantity: int) -> CartOut:
    """Replace a dish's quantity; 0 removes it, which is never blocked."""
    _check_quantity(quantity, lowest=0)
    cart = _find_cart(db, user)
    item = _find_item(cart, dish_id)
    if item is None:
        if quantity == 0:
            return _cart_out(user, cart)
        raise _invalid("That dish is not in your cart")

    if quantity == 0:
        cart.items.remove(item)
        if not cart.items:
            cart.restaurant_id = None
    else:
        _check_orderable(user, item.dish.restaurant, item.dish)
        item.quantity = quantity
    cart.updated_at = _now()
    db.commit()
    return _cart_out(user, cart)


def _empty(cart: Cart) -> None:
    cart.items.clear()
    cart.restaurant_id = None
    cart.updated_at = _now()


def clear_cart(db: Session, user: User) -> CartOut:
    cart = _find_cart(db, user)
    if cart:
        _empty(cart)
        db.commit()
    return _cart_out(user, cart)


# ---------------------------------------------------------------------------
# Preview and place order
# ---------------------------------------------------------------------------

ORDER_PLACED = "PLACED"


def _invalid_confirmation() -> ServiceError:
    # One message for every cause, so it reveals nothing about other users' ids.
    return ServiceError(
        ErrorCode.INVALID_CONFIRMATION_ID,
        "Confirmation id is invalid or out of date; preview the order again",
    )


def _check_cart(user: User, cart: Cart) -> None:
    for item in cart.items:
        _check_orderable(user, item.dish.restaurant, item.dish)
        if item.dish.restaurant_id != cart.restaurant_id:  # parallel adds can mix two
            raise ServiceError(
                ErrorCode.CROSS_RESTAURANT_CONFLICT, "Your cart mixes two restaurants"
            )


def _hash_json(value) -> str:
    return hashlib.sha256(json.dumps(value).encode("utf-8")).hexdigest()


def _cart_hash(cart: Cart) -> str:
    """Contents only, so restoring the previewed cart restores the hash."""
    return _hash_json(
        [cart.restaurant_id, sorted([item.dish_id, item.quantity] for item in cart.items)]
    )


def _delivery_hash(user: User) -> str:
    return _hash_json([user.address, user.city, user.lat, user.lng])


def preview_order(db: Session, user: User, max_total: int | None = None) -> PreviewOut:
    """`max_total` is the limit the user stated for this request."""
    if max_total is not None and max_total <= 0:
        raise _invalid("max_total must be above 0")
    cart = _find_cart(db, user)
    if cart is None or not cart.items:
        raise _invalid("Your cart is empty")
    _check_cart(user, cart)
    total = _cart_total(cart)
    check_budget(total, max_total)

    now = _now()
    db.execute(
        delete(Confirmation).where(
            Confirmation.user_id == user.id, Confirmation.used_at.is_(None)
        )
    )
    confirmation = Confirmation(
        id=secrets.token_urlsafe(32),
        user_id=user.id,
        cart_hash=_cart_hash(cart),
        delivery_hash=_delivery_hash(user),
        total=total,
        created_at=now,
        expires_at=now + timedelta(seconds=settings.confirmation_ttl_seconds),
    )
    db.add(confirmation)
    db.commit()

    restaurant = cart.items[0].dish.restaurant
    origin = _eta_origin(user, restaurant.city)
    return PreviewOut(
        **_cart_out(user, cart).model_dump(),
        confirmation_id=confirmation.id,
        expires_at=confirmation.expires_at,
        delivery_address=user.address,
        eta_min=max(
            calculate_eta(item.dish.prep_minutes, *origin, restaurant.lat, restaurant.lng)
            for item in cart.items
        ),
        requires_reconfirmation=total > settings.high_value_threshold,
    )


def _order_out(order: Order) -> OrderOut:
    return OrderOut(
        order_id=order.id,
        status=order.status,
        restaurant_id=order.restaurant_id,
        restaurant_name=sanitize_text(order.restaurant.name, order.restaurant_id),
        items=[
            OrderItemOut(
                dish_id=item.dish_id,
                name=item.name,
                quantity=item.quantity,
                unit_price=item.unit_price,
                line_total=item.unit_price * item.quantity,
            )
            for item in order.items
        ],
        total=order.total,
        delivery_address=order.address,
        created_at=order.created_at,
    )


def place_order(
    db: Session, user: User, confirmation_id: str, high_value_confirmed: bool = False
) -> OrderOut:
    now = _now()
    confirmation = db.scalar(
        select(Confirmation).where(
            Confirmation.id == confirmation_id, Confirmation.user_id == user.id
        )
    )
    if confirmation is None or confirmation.used_at or confirmation.expires_at <= now:
        raise _invalid_confirmation()
    cart = _find_cart(db, user)
    if cart is None or not cart.items:
        raise _invalid_confirmation()

    _check_cart(user, cart)  # before the hashes, so the specific reason is reported
    total = _cart_total(cart)
    if (confirmation.cart_hash, confirmation.delivery_hash, confirmation.total) != (
        _cart_hash(cart),
        _delivery_hash(user),
        total,
    ):
        raise _invalid_confirmation()

    if total > settings.high_value_threshold and confirmation.high_value_asked_at is None:
        # The first call always asks, whatever the flag says.
        confirmation.high_value_asked_at = now
        db.commit()
        check_high_value(total)
    check_high_value(total, high_value_confirmed)

    claimed = db.execute(
        update(Confirmation)
        .where(Confirmation.id == confirmation.id, Confirmation.used_at.is_(None))
        .values(used_at=now)
    )
    if claimed.rowcount != 1:  # another call used it first
        db.rollback()
        raise _invalid_confirmation()

    order = Order(
        user_id=user.id,
        restaurant_id=cart.restaurant_id,
        status=ORDER_PLACED,
        total=total,
        address=user.address,
        city=user.city,
        lat=user.lat,
        lng=user.lng,
        confirmation_id=confirmation.id,
        created_at=now,
        items=[
            OrderItem(
                dish_id=item.dish_id,
                name=sanitize_text(item.dish.name, item.dish.restaurant_id),
                unit_price=item.dish.price,
                quantity=item.quantity,
            )
            for item in cart.items
        ],
    )
    db.add(order)
    _empty(cart)
    db.commit()
    logger.info("Placed order id=%s for user id=%s", order.id, user.id)
    return _order_out(order)


# ---------------------------------------------------------------------------
# Order status simulator, tracking and cancellation
# ---------------------------------------------------------------------------

ORDER_CANCELLED = "CANCELLED"
_LIFECYCLE = (ORDER_PLACED, "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED")
_CANCELLABLE = _LIFECYCLE[:2]


def _status_at(created_at: datetime, now: datetime) -> str:
    """The simulator: one lifecycle step every `order_step_seconds`."""
    steps = int((now - created_at).total_seconds() // settings.order_step_seconds)
    return _LIFECYCLE[max(0, min(steps, len(_LIFECYCLE) - 1))]


def _current_status(order: Order, now: datetime) -> str:
    """The later of the stored and computed status, so it never goes backwards."""
    if order.status == ORDER_CANCELLED:
        return ORDER_CANCELLED
    return max(order.status, _status_at(order.created_at, now), key=_LIFECYCLE.index)


def _find_order(db: Session, user: User, order_id: int | None) -> Order:
    """The user's order by id, or their newest one when `order_id` is None."""
    # One message for every cause, so it reveals nothing about other users' orders.
    missing = ServiceError(CatalogErrorCode.ORDER_NOT_FOUND, "No such order")
    query = select(Order).where(Order.user_id == user.id)
    if order_id is None:
        query = query.order_by(Order.id.desc()).limit(1)
    elif 0 < order_id <= _MAX_INT:
        query = query.where(Order.id == order_id)
    else:
        raise missing
    order = db.scalar(query)
    if order is None:
        raise missing
    return order


def _track_out(order: Order, now: datetime) -> TrackOut:
    status = order.status
    next_status = seconds = None
    if status in _LIFECYCLE[:-1]:
        index = _LIFECYCLE.index(status)
        elapsed = (now - order.created_at).total_seconds()
        next_status = _LIFECYCLE[index + 1]
        seconds = math.ceil((index + 1) * settings.order_step_seconds - elapsed)
    return TrackOut(
        **_order_out(order).model_dump(),
        cancellable=status in _CANCELLABLE,
        next_status=next_status,
        next_status_in_seconds=seconds,
    )


def track_order(db: Session, user: User, order_id: int | None = None) -> TrackOut:
    """`order_id` None means the most recent order."""
    order = _find_order(db, user, order_id)
    now = _now()
    status = _current_status(order, now)
    if status != order.status:
        # Only if unchanged since the read, so a cancelled order is never revived.
        db.execute(
            update(Order)
            .where(Order.id == order.id, Order.status == order.status)
            .values(status=status)
        )
        db.commit()
    return _track_out(order, now)


def cancel_order(db: Session, user: User, order_id: int) -> TrackOut:
    order = _find_order(db, user, order_id)
    now = _now()
    refused = ServiceError(
        ErrorCode.NOT_CANCELLABLE, f"Order {order.id} can no longer be cancelled"
    )
    if _current_status(order, now) not in _CANCELLABLE:
        raise refused
    cancelled = db.execute(
        update(Order)
        .where(Order.id == order.id, Order.status.in_(_CANCELLABLE))
        .values(status=ORDER_CANCELLED)
    )
    if cancelled.rowcount != 1:  # another call changed it first
        db.rollback()
        raise refused
    db.commit()
    logger.info("Cancelled order id=%s", order.id)
    return _track_out(order, now)


# ---------------------------------------------------------------------------
# Preferences from past orders. Worked out on each read; nothing is stored.
# ---------------------------------------------------------------------------

_FAVOURITE_DISHES = 5
_FAVOURITE_CUISINES = 3


def get_preferences(db: Session, user: User) -> PreferencesOut:
    """Every dish is checked again against the current profile and opening state."""
    orders = _past_orders(db, user)
    times = _times_ordered(orders)
    newest = {}  # dish id -> its item in the newest order that had it
    for order in orders:
        for item in order.items:
            newest.setdefault(item.dish_id, item)
    dishes = {
        dish.id: dish
        for dish in db.scalars(
            select(Dish).where(Dish.id.in_(newest)).options(selectinload(Dish.restaurant))
        )
    }

    def past(dish_id: str, quantity: int) -> PastDish:
        dish = dishes[dish_id]
        restaurant = dish.restaurant
        origin = _eta_origin(user, restaurant.city)
        out = _dish_out(user, restaurant, dish, origin, times[dish_id])
        return PastDish(
            dish=out,
            restaurant_id=restaurant.id,
            restaurant_name=sanitize_text(restaurant.name, restaurant.id),
            times_ordered=times[dish_id],
            quantity=quantity,
            issues=_restaurant_issues(user, restaurant) + out.violations,
        )

    # Most ordered first; ties go to the most recently ordered, then the dish id.
    ranked = sorted(
        (dish_id for dish_id in newest if dish_id in dishes),
        key=lambda i: (-times[i], -newest[i].order_id, i),
    )
    cuisines = Counter(
        sanitize_text(order.restaurant.cuisine, order.restaurant_id) for order in orders
    )
    last = orders[0] if orders else None
    return PreferencesOut(
        order_count=len(orders),
        favourite_dishes=[past(i, newest[i].quantity) for i in ranked[:_FAVOURITE_DISHES]],
        # most_common keeps first-seen order for ties, which is the most recent.
        favourite_cuisines=[name for name, _ in cuisines.most_common(_FAVOURITE_CUISINES)],
        last_order=None
        if last is None
        else LastOrder(
            order_id=last.id,
            restaurant_id=last.restaurant_id,
            restaurant_name=sanitize_text(last.restaurant.name, last.restaurant_id),
            created_at=last.created_at,
            items=[past(i.dish_id, i.quantity) for i in last.items if i.dish_id in dishes],
        ),
    )


# ---------------------------------------------------------------------------
# Genie chat: what the user's own message says. Never call these on tool
# results, history or restaurant text.
# ---------------------------------------------------------------------------

_AFFIRMATIVE = frozenset(
    {
        "yes", "y", "yeah", "yep", "yes please", "confirm", "confirmed", "yes confirm",
        "place the order", "place order", "place it", "yes place the order",
        "yes place order", "yes place it", "order it", "yes order it",
        "go ahead", "yes go ahead", "haan", "haan ji", "ji haan",
    }
)
_NEGATION = re.compile(r"\b(?:don'?t|do not|not|never|no need)\b")

_MONEY = r"(\d[\d,]{0,8})"
_SPEND_PATTERNS = tuple(
    re.compile(pattern)
    for pattern in (
        rf"(?:₹|\brs\.?|\binr\b)\s*{_MONEY}",
        rf"\b{_MONEY}\s*(?:rupees\b|rs\b|inr\b|₹)",
        rf"\bbudget\s*(?:is\s*|of\s*|:\s*)?{_MONEY}\b",
    )
)
_LOWER_BOUND = re.compile(r"\b(?:above|over|more than|at least|minimum)\s*(?:of\s*)?$")

_DIET_STRICTNESS = ("nonveg", "eggetarian", "veg", "jain")
_DIET_STATEMENT = re.compile(
    r"\b(?:i'?m|i am|i eat)\s+(?:a\s+|an\s+)?(?:(?:pure|strict|strictly)\s+)?"
    r"(vegetarian|veg|jain|eggetarian)\b"
)
_ALLERGEN = (
    r"(?:peanuts?|groundnuts?|tree[ -]?nuts?|nuts?|dairy|milk|lactose|eggs?|gluten|wheat"
    r"|shellfish|soya?)\b"
)
_ALLERGEN_LIST = rf"{_ALLERGEN}(?:\s*(?:,|and|or|&)\s*{_ALLERGEN})*"
_ALLERGEN_PATTERNS = (
    re.compile(rf"\b(?:allergic to|allergy to|no|without|avoid)\s+({_ALLERGEN_LIST})"),
    re.compile(rf"\b({_ALLERGEN_LIST})[ -](?:allergy|allergies|free)\b"),
)


def _plain(message: str) -> str:
    text = unicodedata.normalize("NFKC", message).lower().replace("\u2019", "'")
    return " ".join(text.split())


def is_affirmative(message: str) -> bool:
    """True only when the whole message is a yes. Gates `place_order`."""
    return " ".join(re.sub(r"[.,!]", " ", _plain(message)).split()) in _AFFIRMATIVE


def is_cancel_request(message: str) -> bool:
    text = _plain(message)
    return bool(re.search(r"\bcancel\b", text)) and not _NEGATION.search(text)


def parse_spend_limit(message: str) -> int | None:
    """The lowest amount marked as money, or None. "30 minutes" is not money."""
    text = _plain(message)
    amounts = [
        int(match.group(1).replace(",", ""))
        for pattern in _SPEND_PATTERNS
        for match in pattern.finditer(text)
        if not _LOWER_BOUND.search(text[: match.start()])
    ]
    return min((a for a in amounts if 0 < a <= _MAX_INT), default=None)


def _stated_allergens(text: str) -> list[str]:
    names = []
    for pattern in _ALLERGEN_PATTERNS:
        for match in pattern.finditer(text):
            if re.search(r"\bnot\s*$", text[: match.start()]):
                continue
            for name in re.findall(_ALLERGEN, match.group(1)):
                names.append("nuts" if name == "nut" else name)
    return _normalize_allergens(names)


def tighten_profile(db: Session, user: User, message: str) -> bool:
    """Save allergies and diet stated in chat, so every later check enforces them.

    Only ever adds allergens or moves to a stricter diet. Returns True on change.
    """
    text = _plain(message)
    changes: dict = {}
    current = _normalize_allergens(user.allergens)
    added = [name for name in _stated_allergens(text) if name not in current]
    if added:
        changes["allergens"] = current + added
    stated = _DIET_STATEMENT.search(text)
    if stated and user.diet in _DIET_STRICTNESS:
        diet = {"vegetarian": "veg"}.get(stated.group(1), stated.group(1))
        if _DIET_STRICTNESS.index(diet) > _DIET_STRICTNESS.index(user.diet):
            changes["diet"] = diet
    if changes:
        update_profile(db, user, changes)
    return bool(changes)


# ---------------------------------------------------------------------------
# Genie chat sessions
# ---------------------------------------------------------------------------

_SESSION_LEASE = timedelta(seconds=300)  # a crashed turn frees the session after this
_HISTORY_TURNS = 20


@dataclass
class ChatState:
    """One claimed session. `taken_*` is what the previous turn left to approve;
    `pending_*` is what this turn leaves for the next one."""

    id: str
    user_id: int
    history: list = field(default_factory=list)
    taken_confirmation_id: str | None = None
    taken_high_value: bool = False
    taken_cart_conflict: str | None = None
    pending_confirmation_id: str | None = None
    pending_high_value: bool = False
    pending_cart_conflict: str | None = None
    max_total: int | None = None
    asked_clarification: bool = False


def claim_chat_session(db: Session, user: User, session_id: str | None) -> ChatState:
    """Open or create a session and lock it for one turn.

    Claiming also removes whatever was pending from the database, so only this
    turn can use it, and only once.
    """
    now = _now()
    if session_id is None:
        row = ChatSession(
            id=secrets.token_urlsafe(24),
            user_id=user.id,
            history=[],
            busy_until=now + _SESSION_LEASE,
            updated_at=now,
        )
        db.add(row)
        db.commit()
        return ChatState(id=row.id, user_id=user.id)

    owned = (ChatSession.id == session_id, ChatSession.user_id == user.id)
    claimed = db.execute(
        update(ChatSession)
        .where(*owned, or_(ChatSession.busy_until.is_(None), ChatSession.busy_until <= now))
        .values(busy_until=now + _SESSION_LEASE)
    )
    if claimed.rowcount != 1:
        db.rollback()
        if db.scalar(select(ChatSession.id).where(*owned)) is None:
            raise ServiceError(ChatErrorCode.SESSION_NOT_FOUND, "No such chat session")
        raise ServiceError(ChatErrorCode.SESSION_BUSY, "A reply is still being written")

    row = db.scalar(select(ChatSession).where(*owned))
    state = ChatState(
        id=row.id,
        user_id=user.id,
        history=list(row.history),
        taken_confirmation_id=row.pending_confirmation_id,
        taken_high_value=row.pending_high_value,
        taken_cart_conflict=row.pending_cart_conflict,
        max_total=row.max_total,
        asked_clarification=row.asked_clarification,
    )
    row.pending_confirmation_id = None
    row.pending_high_value = False
    row.pending_cart_conflict = None
    db.commit()
    return state


def _trim_history(history: list) -> list:
    """Keep the last turns. Cutting at a user message never splits a tool pair."""
    starts = [i for i, entry in enumerate(history) if entry["role"] == "user"]
    return history[starts[-_HISTORY_TURNS] :] if len(starts) > _HISTORY_TURNS else history


def save_chat_session(db: Session, state: ChatState) -> None:
    """Store the turn's result and release the session."""
    db.execute(
        update(ChatSession)
        .where(ChatSession.id == state.id, ChatSession.user_id == state.user_id)
        .values(
            history=_trim_history(state.history),
            pending_confirmation_id=state.pending_confirmation_id,
            pending_high_value=state.pending_high_value,
            pending_cart_conflict=state.pending_cart_conflict,
            max_total=state.max_total,
            asked_clarification=state.asked_clarification,
            busy_until=None,
            updated_at=_now(),
        )
    )
    db.commit()
