"""Conversation presentation and framework-compatible checkpoint dictionaries."""

from datetime import datetime
from typing import Literal, NotRequired, TypedDict
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_serializer, field_validator

from hometech.core.limits import MAX_MESSAGE_CHARACTERS, MAX_MESSAGE_TOKENS
from hometech.ingestion.pipeline import tokenizer
from hometech.models.base import StrictModel
from hometech.models.retrieval import SourceMetadata


class ConversationView(BaseModel):
    """Private conversation metadata; messages are owned by the checkpointer."""

    model_config = ConfigDict(from_attributes=True)
    id: UUID
    title: str
    device_id: UUID | None
    created_at: datetime
    updated_at: datetime

    @field_serializer("created_at", "updated_at", when_used="json")
    def serialize_timestamp(self, value: datetime) -> str:
        """Retain the HTTP API's existing ISO timestamp spelling."""
        return value.isoformat()


class CitationView(SourceMetadata):
    """A saved citation annotated with its current availability."""

    label: str
    available: bool


class MessageView(BaseModel):
    """Only user and finalized assistant messages are exposed to the UI."""

    id: str
    role: Literal["user", "assistant"]
    content: str
    turn_id: str
    citations: list[CitationView]


class ConversationHistory(ConversationView):
    """Conversation metadata and reauthorized, visible checkpoint messages."""

    messages: list[MessageView]


class ToolFunction(TypedDict):
    """Preserve the provider's function name and JSON-encoded arguments."""

    name: str
    arguments: str


class ToolCall(TypedDict):
    """Keep the SDK tool-call identifier and function envelope in plain dictionaries."""

    id: str
    type: Literal["function"]
    function: ToolFunction


class CheckpointSource(TypedDict):
    """Retain text-free source provenance with legacy optional section metadata."""

    chunk_id: str
    document_id: str
    device_id: str
    device_name: str
    filename: str
    page_number: int
    section: NotRequired[str | None]


class CheckpointCitation(CheckpointSource):
    """Attach a turn-local label to plain saved source metadata."""

    label: str


class CheckpointMessage(TypedDict):
    """Keep checkpoint fields and plain-string values compatible with saved history."""

    role: Literal["user", "assistant", "tool"]
    id: NotRequired[str]
    turn_id: NotRequired[str]
    content: NotRequired[str | None]
    tool_calls: NotRequired[list[ToolCall]]
    tool_call_id: NotRequired[str]
    name: NotRequired[str]
    reply_kind: NotRequired[str]
    citations: NotRequired[list[CheckpointCitation]]


class GraphState(TypedDict):
    """Describe plain checkpoint state without introducing serialized model instances."""

    messages: list[CheckpointMessage]
    turn_id: str
    sources: dict[str, CheckpointSource]
    rounds: int
    answer: CheckpointMessage | None


class GraphUpdate(TypedDict, total=False):
    """Describe partial node updates without resetting unrelated checkpoint fields."""

    messages: list[CheckpointMessage]
    sources: dict[str, CheckpointSource]
    rounds: int
    answer: CheckpointMessage


class StatusEvent(TypedDict):
    """Report a human-readable stage independently of answer prose."""

    type: Literal["status"]
    text: str


class DeltaEvent(TypedDict):
    """Carry only the next parsed human-facing text fragment."""

    type: Literal["delta"]
    text: str


ProgressEvent = StatusEvent | DeltaEvent


class ConversationCreate(StrictModel):
    """Accept an optional device context without client-supplied ownership."""

    device_id: UUID | None = None


class MessageRequest(StrictModel):
    """Pair bounded user text with a stable caller-provided retry identity."""

    message: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARACTERS)
    request_id: UUID

    @field_validator("message")
    @classmethod
    def clean_message(cls, value: str) -> str:
        """Trim and reject empty or oversized questions before acquiring turn resources."""
        value = value.strip()
        if not value or len(tokenizer().encode(value, disallowed_special=())) > MAX_MESSAGE_TOKENS:
            raise ValueError("Enter a message of at most 2,000 tokens")
        return value


class CompleteEvent(TypedDict):
    """Replace provisional prose with authoritative saved conversation history."""

    type: Literal["complete"]
    conversation: ConversationHistory


class ErrorEvent(TypedDict):
    """Describe a sanitized streaming failure that clients can recover from."""

    type: Literal["error"]
    status: int
    message: str


StreamEvent = ProgressEvent | CompleteEvent | ErrorEvent
