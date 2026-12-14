"""Private conversation metadata, checkpoint history, and turn streaming adapters."""

from uuid import UUID

from fastapi import APIRouter, Request, Response
from fastapi.responses import StreamingResponse

from hometech.agent.graph import build_graph
from hometech.agent.persistence import checkpointer
from hometech.agent.stream import lock_turn, stream_turn
from hometech.api.dependencies import CsrfCheck, CurrentUser, Database, throttle
from hometech.core.limits import CHAT_RATE_LIMIT
from hometech.core.security import COOKIE_NAME
from hometech.models.conversations import (
    ConversationCreate,
    ConversationHistory,
    ConversationView,
    MessageRequest,
)
from hometech.repositories.resources import get_conversation
from hometech.retrieval.embeddings import require_rag
from hometech.services import conversations

router = APIRouter(prefix="/api/conversations", tags=["conversations"])


@router.get("", response_model=list[ConversationView])
def list_conversations(
    response: Response, db: Database, context: CurrentUser
) -> list[ConversationView]:
    """Return recent private metadata with caching disabled."""
    response.headers["Cache-Control"] = "no-store"
    return conversations.list_conversations(db, context)


@router.post("", response_model=ConversationView, status_code=201)
def create(
    body: ConversationCreate, db: Database, context: CurrentUser, _: CsrfCheck
) -> ConversationView:
    """Commit private metadata after validating any selected device."""
    return conversations.create(db, context, body.device_id)


@router.get(
    "/{conversation_id}", response_model=ConversationHistory, response_model_exclude_unset=True
)
def details(
    conversation_id: UUID, request: Request, response: Response, db: Database, context: CurrentUser
) -> ConversationHistory:
    """Authorize metadata before reading checkpoint-owned history and citations."""
    response.headers["Cache-Control"] = "no-store"
    get_conversation(db, conversation_id, user_id=context.user_id)
    saver = getattr(request.app.state, "chat_checkpointer", None)
    if saver is not None:
        return conversations.history(db, context, conversation_id, build_graph(saver))
    with checkpointer(request.app.state.settings.database_url) as saver:
        return conversations.history(db, context, conversation_id, build_graph(saver))


@router.post("/{conversation_id}/messages")
def message(
    conversation_id: UUID,
    body: MessageRequest,
    request: Request,
    db: Database,
    context: CurrentUser,
    _: CsrfCheck,
) -> StreamingResponse:
    """Authorize, throttle, and acquire the lock transferred to the streaming generator."""
    get_conversation(db, conversation_id, user_id=context.user_id)
    if not getattr(request.app.state, "chat_resources", None):
        require_rag(request.app.state.settings)
    throttle(request, db, "chat-turn", CHAT_RATE_LIMIT, identity=str(context.user_id))
    lock = lock_turn(request.app.state.engine, conversation_id)
    return StreamingResponse(
        stream_turn(request.app, conversation_id, body, request.cookies.get(COOKIE_NAME), lock),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
