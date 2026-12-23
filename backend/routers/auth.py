"""Auth, profile and eval-token routes. Thin wrappers over services.py."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from .. import schemas, services
from ..database import get_db
from ..deps import get_current_user
from ..models import User

auth_router = APIRouter(prefix="/api/auth", tags=["auth"])
eval_router = APIRouter(prefix="/api/eval", tags=["eval"])


def _token_response(db: Session, user: User) -> schemas.TokenOut:
    token = services.issue_token(db, user)
    return schemas.TokenOut(token=token, user=schemas.UserOut.model_validate(user))


@auth_router.post("/signup", response_model=schemas.TokenOut)
def signup(body: schemas.SignupIn, db: Session = Depends(get_db)):
    profile = body.profile.model_dump(exclude_unset=True) if body.profile else None
    user = services.create_user(db, body.email, body.password, body.name, profile)
    return _token_response(db, user)


@auth_router.post("/login", response_model=schemas.TokenOut)
def login(body: schemas.LoginIn, db: Session = Depends(get_db)):
    return _token_response(db, services.authenticate(db, body.email, body.password))


@auth_router.get("/me", response_model=schemas.UserOut)
def me(user: User = Depends(get_current_user)):
    return user


@auth_router.put("/profile", response_model=schemas.UserOut)
def profile(
    body: schemas.ProfileIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return services.update_profile(db, user, body.model_dump(exclude_unset=True))


@eval_router.post("/token", response_model=schemas.EvalTokenOut)
def eval_token(body: schemas.EvalTokenIn, db: Session = Depends(get_db)):
    token = services.create_eval_user(db, body.diet, body.allergens, body.city, body.budget)
    return schemas.EvalTokenOut(token=token)
