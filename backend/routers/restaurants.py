"""Search and menu routes. Thin wrappers over services.py."""
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from .. import schemas, services
from ..database import get_db
from ..deps import get_current_user
from ..models import User

restaurants_router = APIRouter(prefix="/api/restaurants", tags=["restaurants"])


@restaurants_router.get("", response_model=schemas.SearchOut)
def search(
    filters: Annotated[schemas.SearchFilters, Query()],
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return services.search_restaurants(db, user, filters)


@restaurants_router.get("/{restaurant_id}/menu", response_model=schemas.MenuOut)
def menu(
    restaurant_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return services.get_menu(db, user, restaurant_id)
