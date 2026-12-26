"""Cart, preview and order routes. Thin wrappers over services.py."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from .. import schemas, services
from ..database import get_db
from ..deps import get_current_user
from ..models import User

cart_router = APIRouter(prefix="/api/cart", tags=["cart"])
orders_router = APIRouter(prefix="/api/orders", tags=["orders"])


@cart_router.get("", response_model=schemas.CartOut)
def view(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return services.view_cart(db, user)


@cart_router.post("/items", response_model=schemas.CartOut)
def add(
    body: schemas.CartItemIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return services.add_to_cart(db, user, body.dish_id, body.quantity, body.replace_cart)


@cart_router.put("/items/{dish_id}", response_model=schemas.CartOut)
def set_quantity(
    dish_id: str,
    body: schemas.QuantityIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return services.set_cart_quantity(db, user, dish_id, body.quantity)


@cart_router.delete("", response_model=schemas.CartOut)
def clear(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return services.clear_cart(db, user)


@cart_router.post("/preview", response_model=schemas.PreviewOut)
def preview(
    body: schemas.PreviewIn | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return services.preview_order(db, user, body.max_total if body else None)


@orders_router.post("", response_model=schemas.OrderOut)
def place(
    body: schemas.OrderIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return services.place_order(db, user, body.confirmation_id, body.high_value_confirmed)


@orders_router.get("/latest", response_model=schemas.TrackOut)
def track_latest(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return services.track_order(db, user)


# Before "/{order_id}", which would otherwise take "preferences" as an id.
@orders_router.get("/preferences", response_model=schemas.PreferencesOut)
def preferences(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return services.get_preferences(db, user)


@orders_router.get("/{order_id}", response_model=schemas.TrackOut)
def track(order_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return services.track_order(db, user, order_id)


@orders_router.post("/{order_id}/cancel", response_model=schemas.TrackOut)
def cancel(order_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return services.cancel_order(db, user, order_id)
