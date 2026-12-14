"""Private conversation metadata and presentation of checkpoint-owned messages."""

from collections.abc import Iterable
from typing import cast
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from hometech.core.limits import CONVERSATION_HISTORY_LIMIT
from hometech.db.models import Conversation, Device, Document, DocumentChunk
from hometech.models.conversations import (
    CitationView,
    ConversationHistory,
    ConversationView,
    GraphState,
    MessageView,
)
from hometech.models.enums import DocumentStatus
from hometech.models.providers import CheckpointReader
from hometech.repositories.resources import accessible_devices, get_conversation, get_device
from hometech.services.auth import AuthContext


def view(conversation: Conversation) -> ConversationView:
    """Expose only private conversation metadata, excluding user ownership IDs."""
    return ConversationView.model_validate(conversation)


def create(db: Session, context: AuthContext, device_id: UUID | None = None) -> ConversationView:
    """Commit private metadata after authorizing an optional device context."""
    if device_id:
        get_device(db, device_id, user_id=context.user_id, household_id=context.household_id)
    conversation = Conversation(
        id=uuid4(), user_id=context.user_id, device_id=device_id, title="New conversation"
    )
    db.add(conversation)
    db.commit()
    return view(conversation)


def list_conversations(db: Session, context: AuthContext) -> list[ConversationView]:
    """Return bounded recent metadata scoped to the current user."""
    rows = db.scalars(
        select(Conversation)
        .where(Conversation.user_id == context.user_id)
        .order_by(Conversation.updated_at.desc(), Conversation.id)
        .limit(CONVERSATION_HISTORY_LIMIT)
    )
    return [view(row) for row in rows]


def available_sources(db: Session, context: AuthContext, ids: Iterable[str | UUID]) -> set[str]:
    """Recheck ownership, tombstones, and the current published generation in SQL."""
    ids = list(ids)
    if not ids:
        return set()
    return set(
        str(id)
        for id in db.scalars(
            select(DocumentChunk.id)
            .join(Document, Document.id == DocumentChunk.document_id)
            .join(Device, Device.active_document_id == Document.id)
            .where(
                DocumentChunk.id.in_([UUID(str(id)) for id in ids]),
                DocumentChunk.index_id == Document.index_run_id,
                Document.device_id == Device.id,
                Document.deleted_at.is_(None),
                Document.processing_status == DocumentStatus.READY,
                Device.id.in_(
                    accessible_devices(context.user_id, context.household_id).with_only_columns(
                        Device.id
                    )
                ),
            )
        )
    )


def history(
    db: Session, context: AuthContext, conversation_id: UUID, graph: CheckpointReader
) -> ConversationHistory:
    """Read legacy dictionary checkpoints and reauthorize every visible citation."""
    conversation = get_conversation(db, conversation_id, user_id=context.user_id)
    state = cast(
        GraphState, graph.get_state({"configurable": {"thread_id": str(conversation.id)}}).values
    )
    messages = [
        message.copy()
        for message in state.get("messages", [])
        if message["role"] in {"user", "assistant"}
        and not message.get("tool_calls")
        and (message["role"] == "user" or "citations" in message)
        and message.get("content")
    ]
    ids = {source["chunk_id"] for message in messages for source in message.get("citations", [])}
    available = available_sources(db, context, ids)
    result: list[MessageView] = []
    for message in messages:
        result.append(
            MessageView.model_validate(
                {
                    "id": message["id"],
                    "role": message["role"],
                    "content": message["content"],
                    "turn_id": message["turn_id"],
                    "citations": [
                        CitationView.model_validate(
                            {**source, "available": source["chunk_id"] in available}
                        )
                        for source in message.get("citations", [])
                    ],
                }
            )
        )
    return ConversationHistory(**view(conversation).model_dump(), messages=result)
