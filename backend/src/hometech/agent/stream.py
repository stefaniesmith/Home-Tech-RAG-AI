"""One durable graph turn per conversation, with client-supplied retry identity."""

import hashlib
import json
import logging
from collections.abc import Generator, Iterator
from contextlib import ExitStack, closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from time import monotonic
from typing import Any, cast
from uuid import UUID

from fastapi import FastAPI
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph.state import CompiledStateGraph
from pydantic import BaseModel
from sqlalchemy import Connection, Engine, text
from sqlalchemy.orm import Session

from hometech.agent.context import ToolContext
from hometech.agent.graph import build_graph
from hometech.agent.model import ChatModel
from hometech.agent.persistence import checkpointer
from hometech.core.config import Settings
from hometech.core.limits import CONVERSATION_TITLE_LENGTH, GRAPH_RECURSION_LIMIT
from hometech.core.tracing import diagnostic, fields, mark_failure, observed
from hometech.models.conversations import (
    CheckpointMessage,
    ConversationHistory,
    ErrorEvent,
    GraphState,
    MessageRequest,
    ProgressEvent,
    StreamEvent,
)
from hometech.models.providers import ChatProvider, EmbeddingProvider, IndexProvider
from hometech.repositories.resources import get_conversation
from hometech.retrieval.embeddings import OpenAIEmbedder
from hometech.retrieval.index import VectorIndex
from hometech.services.auth import AuthContext, authenticate
from hometech.services.conversations import history
from hometech.services.errors import ApplicationError

logger = logging.getLogger(__name__)
ChatGraph = CompiledStateGraph[GraphState, ToolContext, GraphState, GraphState]
ChatResources = tuple[ChatProvider, EmbeddingProvider, IndexProvider]


@dataclass(frozen=True)
class PreparedTurn:
    """Authorized input for a fresh turn, or the existing result to replay."""

    auth: AuthContext
    device_id: UUID | None
    messages: list[CheckpointMessage]
    replay: ConversationHistory | None = None


def event(value: StreamEvent) -> str:
    """Frame SSE JSON while preserving legacy datetime and checkpoint spellings."""
    return "data: " + json.dumps(value, default=serialize_event_value) + "\n\n"


def serialize_event_value(value: object) -> object:
    """Dump response models without inserting optional fields absent in old history."""
    return value.model_dump(exclude_unset=True) if isinstance(value, BaseModel) else str(value)


def lock_turn(engine: Engine, conversation_id: UUID) -> tuple[Connection, int]:
    """Acquire a session advisory lock; the streaming generator owns its release."""
    key = int.from_bytes(hashlib.sha256(str(conversation_id).encode()).digest()[:8], signed=True)
    connection = engine.connect().execution_options(isolation_level="AUTOCOMMIT")
    try:
        if not connection.scalar(text("SELECT pg_try_advisory_lock(:key)"), {"key": key}):
            raise ApplicationError(409, "This conversation already has a response in progress.")
    except BaseException:
        connection.close()
        raise
    return connection, key


def unlock_turn(connection: Connection, key: int) -> None:
    """Release the advisory lock and its connection even if unlocking raises."""
    try:
        connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": key})
    finally:
        connection.close()


def prepare_turn(
    engine: Engine,
    cookie: str | None,
    conversation_id: UUID,
    body: MessageRequest,
    graph: ChatGraph,
    config: RunnableConfig,
) -> PreparedTurn:
    """Authorize and resolve retry identity before constructing any paid provider.

    Completed requests replay. Incomplete requests restart from their input with
    no stale tool state. Only first-question title assignment commits here.
    """
    with Session(engine, expire_on_commit=False) as db:
        auth = authenticate(db, cookie)
        conversation = get_conversation(db, conversation_id, user_id=auth.user_id)
        prior = cast(GraphState, graph.get_state(config).values).get("messages", [])
        turn_id = str(body.request_id)
        completed = any(
            m.get("turn_id") == turn_id and m["role"] == "assistant" and "citations" in m
            for m in prior
        )
        submitted = next(
            (m for m in prior if m.get("turn_id") == turn_id and m["role"] == "user"), None
        )
        if submitted and submitted["content"] != body.message:
            raise ApplicationError(409, "Use a new request ID for a different message.")
        if completed:
            return PreparedTurn(
                auth, conversation.device_id, [], history(db, auth, conversation_id, graph)
            )
        messages = [m for m in prior if m.get("turn_id") != turn_id]
        messages.append(
            {"id": turn_id, "turn_id": turn_id, "role": "user", "content": body.message}
        )
        if conversation.title == "New conversation":
            conversation.title = " ".join(body.message.split())[:CONVERSATION_TITLE_LENGTH]
            db.commit()
        return PreparedTurn(auth, conversation.device_id, messages)


@contextmanager
def chat_resources(app: FastAPI, settings: Settings) -> Iterator[ChatResources]:
    """Close owned providers, including after partial construction; overrides are borrowed."""
    override = cast(ChatResources | None, getattr(app.state, "chat_resources", None))
    if override:
        yield override
        return
    with ExitStack() as stack:
        model = ChatModel(settings)
        stack.callback(model.close)
        embedder = OpenAIEmbedder(settings)
        stack.callback(embedder.close)
        index = VectorIndex(settings)
        stack.callback(index.close)
        yield model, embedder, index


@observed("graph", "CHAIN")
def graph_events(
    graph: ChatGraph,
    prepared: PreparedTurn,
    body: MessageRequest,
    config: RunnableConfig,
    runtime: ToolContext,
    started: float,
) -> Iterator[str]:
    """Run a bounded fresh turn and frame only custom graph progress events."""
    state: GraphState = {
        "messages": prepared.messages,
        "turn_id": str(body.request_id),
        "sources": {},
        "rounds": 0,
        "answer": None,
    }
    yield event({"type": "status", "text": "Starting response…"})
    check_turn_budget(started, runtime.settings)
    with closing(
        cast(
            Generator[Any],
            graph.stream(state, config, context=runtime, stream_mode="custom", version="v2"),
        )
    ) as parts:
        while True:
            check_turn_budget(started, runtime.settings)
            try:
                part = next(parts)
            except StopIteration:
                break
            check_turn_budget(started, runtime.settings)
            yield event(cast(ProgressEvent, part["data"]))
        # A blocking final node may finish without emitting another progress event.
        check_turn_budget(started, runtime.settings)


def check_turn_budget(started: float, settings: Settings) -> None:
    """Check elapsed time cooperatively; this cannot interrupt a blocking operation."""
    if monotonic() - started > settings.chat_turn_timeout_seconds:
        raise TimeoutError("Conversation time limit")


@observed("completion", "CHAIN")
def complete_turn(
    engine: Engine, cookie: str | None, conversation_id: UUID, graph: ChatGraph
) -> ConversationHistory:
    """Reauthorize, commit the update timestamp, then expose durable checkpoint history."""
    with Session(engine, expire_on_commit=False) as db:
        auth = authenticate(db, cookie)
        conversation = get_conversation(db, conversation_id, user_id=auth.user_id)
        conversation.updated_at = datetime.now(UTC)
        db.commit()
        return history(db, auth, conversation_id, graph)


def failure_event(error: Exception) -> ErrorEvent:
    """Expose application errors while withholding provider exceptions and private content."""
    return {
        "type": "error",
        "status": error.status_code if isinstance(error, ApplicationError) else 503,
        "message": error.detail
        if isinstance(error, ApplicationError)
        else "The response could not be completed. Reopen the conversation to check saved progress before retrying.",
    }


@observed("turn", "CHAIN")
def stream_turn(
    app: FastAPI,
    conversation_id: UUID,
    body: MessageRequest,
    cookie: str | None,
    lock: tuple[Connection, int],
) -> Iterator[str]:
    """Orchestrate replay or execution and always release the caller's conversation lock."""
    settings, engine = cast(Settings, app.state.settings), cast(Engine, app.state.engine)
    fields(turn_id=str(body.request_id), conversation_id=str(conversation_id))
    started = monotonic()
    try:
        with ExitStack() as stack:
            override = cast(
                BaseCheckpointSaver[Any] | None, getattr(app.state, "chat_checkpointer", None)
            )
            saver = (
                override
                if override is not None
                else stack.enter_context(checkpointer(settings.database_url))
            )
            graph = build_graph(saver)
            config: RunnableConfig = {
                "configurable": {"thread_id": str(conversation_id)},
                "recursion_limit": GRAPH_RECURSION_LIMIT,
            }
            prepared = prepare_turn(engine, cookie, conversation_id, body, graph, config)
            fields(replay=prepared.replay is not None)
            if prepared.replay is not None:
                yield event({"type": "complete", "conversation": prepared.replay})
                return
            check_turn_budget(started, settings)
            model, embedder, index = stack.enter_context(chat_resources(app, settings))
            runtime = ToolContext(
                engine, prepared.auth, settings, prepared.device_id, embedder, index, model
            )
            yield from graph_events(graph, prepared, body, config, runtime, started)
            check_turn_budget(started, settings)
            conversation = complete_turn(engine, cookie, conversation_id, graph)
            check_turn_budget(started, settings)
            yield event({"type": "complete", "conversation": conversation})
    except Exception as error:
        diagnostic("turn.failed", error_type=type(error).__name__)
        mark_failure()
        yield event(failure_event(error))
    finally:
        unlock_turn(*lock)
