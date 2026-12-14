"""Small structural provider interfaces also implemented by offline test fakes."""

from collections.abc import Callable, Sequence
from typing import Protocol
from uuid import UUID

from langchain_core.runnables import RunnableConfig
from langgraph.types import StateSnapshot
from openai.types.chat import ChatCompletionMessageParam, ChatCompletionToolUnionParam

from hometech.db.models import Device, DocumentChunk
from hometech.models.auth import AuthContext
from hometech.models.conversations import CheckpointMessage, ProgressEvent


class EmbeddingProvider(Protocol):
    """Expose ordered embeddings and explicit resource cleanup to services and test fakes."""

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Embed inputs in order without losing the one-vector-per-input contract."""
        ...

    def close(self) -> None:
        """Release resources owned by the provider adapter."""
        ...


class SearchHit(Protocol):
    """Expose only the identifier and score needed for final SQL revalidation."""

    @property
    def id(self) -> str | int | UUID:
        """Return the external point identifier for lookup in authoritative SQL rows."""
        ...

    @property
    def score(self) -> float:
        """Return the index similarity score without trusting payload text."""
        ...


class IndexProvider(Protocol):
    """Expose generation-aware vector operations and permission-filtered search."""

    def search(
        self,
        collection: str,
        vector: list[float],
        context: AuthContext,
        index_ids: Sequence[UUID],
        device_id: UUID | None,
        limit: int,
    ) -> Sequence[SearchHit]:
        """Filter ownership and allowed generations before returning point identifiers."""
        ...

    def ensure(self, collection: str) -> None:
        """Create or validate the collection and required metadata indexes."""
        ...

    def upsert(
        self,
        collection: str,
        chunks: list[DocumentChunk],
        vectors: list[list[float]],
        device: Device,
    ) -> None:
        """Publish generation-scoped points after validating count and vector dimensions."""
        ...

    def cleanup(self, collection: str, document_id: UUID, keep: Sequence[UUID]) -> None:
        """Remove obsolete document generations while retaining the supplied live attempts."""
        ...

    def close(self) -> None:
        """Release resources owned by the index adapter."""
        ...


class ChatProvider(Protocol):
    """Expose parsed assistant responses independently of the graph implementation."""

    def respond(
        self,
        messages: list[ChatCompletionMessageParam],
        tools: list[ChatCompletionToolUnionParam],
        emit: Callable[[ProgressEvent], None],
    ) -> CheckpointMessage:
        """Emit parsed prose and return plain assistant or tool-call fields."""
        ...

    def close(self) -> None:
        """Release resources owned by the chat adapter."""
        ...


class CheckpointReader(Protocol):
    """Only the graph read operation needed when presenting conversation history."""

    def get_state(self, config: "RunnableConfig") -> "StateSnapshot":
        """Read saved state without changing execution or trusting persisted permissions."""
        ...
