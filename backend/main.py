import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.routing import Route

from .database import Base, SessionLocal, engine
from .mcp_server import create_mcp_app, create_mcp_server
from .routers.auth import auth_router, eval_router
from .routers.cart import cart_router, orders_router
from .routers.chat import chat_router
from .routers.group_orders import group_router
from .routers.restaurants import restaurants_router
from .services import (
    AuthErrorCode,
    CatalogErrorCode,
    ChatErrorCode,
    ErrorCode,
    GroupErrorCode,
    ServiceError,
)

logging.basicConfig(level=logging.INFO)

_STATUS = {
    AuthErrorCode.INVALID_TOKEN: 401,
    AuthErrorCode.INVALID_CREDENTIALS: 401,
    AuthErrorCode.EMAIL_TAKEN: 409,
    AuthErrorCode.VALIDATION_ERROR: 422,
    CatalogErrorCode.RESTAURANT_NOT_FOUND: 404,
    CatalogErrorCode.DISH_NOT_FOUND: 404,
    CatalogErrorCode.ORDER_NOT_FOUND: 404,
    ErrorCode.RESTAURANT_CLOSED: 409,
    ErrorCode.NOT_CANCELLABLE: 409,
    ErrorCode.CROSS_RESTAURANT_CONFLICT: 409,
    ErrorCode.HIGH_VALUE_RECONFIRM_REQUIRED: 409,
    ErrorCode.ALLERGEN_VIOLATION: 422,
    ErrorCode.DIET_VIOLATION: 422,
    ErrorCode.OUT_OF_DELIVERY_AREA: 422,
    ChatErrorCode.SESSION_NOT_FOUND: 404,
    ChatErrorCode.SESSION_BUSY: 409,
    ChatErrorCode.LLM_UNAVAILABLE: 503,
    GroupErrorCode.GROUP_NOT_FOUND: 404,
    GroupErrorCode.NOT_GROUP_HOST: 403,
    GroupErrorCode.GROUP_NOT_OPEN: 409,
    GroupErrorCode.GROUP_FULL: 409,
}


mcp_server = create_mcp_server(SessionLocal)
mcp_app = create_mcp_app(mcp_server)


@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(engine)
    async with mcp_server.session_manager.run():
        yield


app = FastAPI(title="Twiggy Genie", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(eval_router)
app.include_router(restaurants_router)
app.include_router(cart_router)
app.include_router(orders_router)
app.include_router(chat_router)
app.include_router(group_router)
app.state.mcp_app = mcp_app
# Routes, not app.mount("/"): a mount there changes how REST 404s, 405s and slashes behave.
app.router.routes.extend(Route(route.path, endpoint=mcp_app) for route in mcp_app.routes)


def _error(status: int, code: str, message: str, headers: dict | None = None) -> JSONResponse:
    return JSONResponse(
        {"error": {"code": code, "message": message}}, status_code=status, headers=headers
    )


@app.exception_handler(ServiceError)
def service_error(_: Request, exc: ServiceError):
    headers = {"WWW-Authenticate": "Bearer"} if exc.code == AuthErrorCode.INVALID_TOKEN else None
    return _error(_STATUS.get(exc.code, 400), exc.code.value, exc.message, headers)


@app.exception_handler(RequestValidationError)
def validation_error(_: Request, exc: RequestValidationError):
    # Location and message only: the submitted values may include a password.
    message = "; ".join(
        f"{'.'.join(str(part) for part in err['loc'])}: {err['msg']}" for err in exc.errors()
    )
    return _error(422, AuthErrorCode.VALIDATION_ERROR.value, message)


@app.get("/api/health")
def health():
    return {"status": "ok"}


# The built React app, when present (production). In development Vite serves it.
_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"

if _DIST.is_dir():
    app.mount("/assets", StaticFiles(directory=_DIST / "assets"), name="assets")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(_DIST / "index.html")
