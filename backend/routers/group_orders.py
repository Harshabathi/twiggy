"""Group order routes. Thin wrappers over services.py."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from .. import schemas, services
from ..database import get_db
from ..deps import get_current_user
from ..models import User

group_router = APIRouter(prefix="/api/group-orders", tags=["group orders"])


@group_router.post("", response_model=schemas.GroupOrderOut)
def create(
    body: schemas.GroupCreateIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return services.create_group_order(db, user, body.restaurant_id)


@group_router.post("/join", response_model=schemas.GroupOrderOut)
def join(
    body: schemas.GroupJoinIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return services.join_group_order(db, user, body.code)


@group_router.get("/{group_id}", response_model=schemas.GroupOrderOut)
def view(group_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return services.view_group_order(db, user, group_id)


@group_router.put("/{group_id}/items/{dish_id}", response_model=schemas.GroupOrderOut)
def set_item(
    group_id: int,
    dish_id: str,
    body: schemas.QuantityIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return services.set_group_item(db, user, group_id, dish_id, body.quantity)


@group_router.delete("/{group_id}/items/{item_id}", response_model=schemas.GroupOrderOut)
def remove_item(
    group_id: int,
    item_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return services.remove_group_item(db, user, group_id, item_id)


@group_router.post("/{group_id}/preview", response_model=schemas.GroupPreviewOut)
def preview(
    group_id: int,
    body: schemas.PreviewIn | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return services.preview_group_order(db, user, group_id, body.max_total if body else None)


@group_router.post("/{group_id}/unlock", response_model=schemas.GroupOrderOut)
def unlock(group_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return services.unlock_group_order(db, user, group_id)


@group_router.post("/{group_id}/place", response_model=schemas.OrderOut)
def place(
    group_id: int,
    body: schemas.OrderIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return services.place_group_order(
        db, user, group_id, body.confirmation_id, body.high_value_confirmed
    )


@group_router.post("/{group_id}/cancel", response_model=schemas.GroupOrderOut)
def cancel(group_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return services.cancel_group_order(db, user, group_id)
