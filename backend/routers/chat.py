"""POST /api/chat: the Genie agent as Server-Sent Events."""
import json

from fastapi import APIRouter, Depends, Request
from sse_starlette.sse import EventSourceResponse
from starlette.background import BackgroundTask

from .. import agent, llm, schemas, services
from ..database import SessionLocal
from ..deps import get_bearer_token

chat_router = APIRouter(prefix="/api/chat", tags=["chat"])


def get_session_factory():
    return SessionLocal


def get_mcp_app(request: Request):
    return request.app.state.mcp_app


def get_provider_factory():
    return llm.get_provider


@chat_router.post("")
def chat(
    body: schemas.ChatIn,
    token: str | None = Depends(get_bearer_token),
    session_factory=Depends(get_session_factory),
    mcp_app=Depends(get_mcp_app),
    provider_factory=Depends(get_provider_factory),
):
    # Everything that can fail with an HTTP status happens before the stream starts.
    with session_factory() as db:
        user = services.resolve_user_from_token(db, token)
        provider = provider_factory()
        state = services.claim_chat_session(db, user, body.session_id)

    turn = agent.run_turn(session_factory, mcp_app, provider, token, state, body.message)

    async def stream():
        async for event, data in turn:
            yield {"event": event, "data": json.dumps(data, ensure_ascii=False)}

    # A dropped connection leaves the turn suspended; closing it releases the session.
    async def close():  # Starlette does not see `turn.aclose` itself as async
        await turn.aclose()

    return EventSourceResponse(stream(), background=BackgroundTask(close))
