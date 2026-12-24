"""Shared FastAPI dependencies."""
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from . import services
from .database import get_db
from .models import User

_bearer = HTTPBearer(auto_error=False)  # services raises our own error shape


def get_bearer_token(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> str | None:
    """The raw token, for callers that act on the user's behalf (the chat agent)."""
    return credentials.credentials if credentials else None


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> User:
    return services.resolve_user_from_token(db, credentials.credentials if credentials else None)
