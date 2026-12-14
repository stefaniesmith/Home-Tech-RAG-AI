"""Qdrant contains vectors and filter metadata; passage text lives in PostgreSQL."""

from collections.abc import Sequence
from uuid import UUID

from qdrant_client import QdrantClient
from qdrant_client import models as m

from hometech.core.config import Settings
from hometech.core.limits import VECTOR_BATCH_SIZE, VECTOR_TIMEOUT_SECONDS
from hometech.db.models import Device, DocumentChunk
from hometech.services.auth import AuthContext


def match(key: str, values: Sequence[UUID]) -> m.FieldCondition:
    """Build an exact keyword filter using stable string forms of application identifiers."""
    return m.FieldCondition(key=key, match=m.MatchAny(any=[str(value) for value in values]))


class VectorIndex:
    """Store vectors and access metadata only; authoritative passage text remains in SQL."""

    def __init__(self, settings: Settings, client: QdrantClient | None = None) -> None:
        """Use a supplied client or construct a bounded-time production client."""
        self.settings = settings
        self.client = client or QdrantClient(
            url=settings.qdrant_url, timeout=VECTOR_TIMEOUT_SECONDS
        )

    def ensure(self, collection: str) -> None:
        """Idempotently create and validate vector dimensions, distance, and filter indexes."""
        if not self.client.collection_exists(collection):
            try:
                self.client.create_collection(
                    collection,
                    vectors_config=m.VectorParams(
                        size=self.settings.embedding_dimensions, distance=m.Distance.COSINE
                    ),
                )
            except Exception:
                # Another worker may have created it concurrently.
                if not self.client.collection_exists(collection):
                    raise
        params = self.client.get_collection(collection).config.params.vectors
        if (
            not isinstance(params, m.VectorParams)
            or params.size != self.settings.embedding_dimensions
            or params.distance != m.Distance.COSINE
        ):
            raise ValueError("The vector collection does not match the embedding configuration")
        for field in ("household_id", "owner_user_id", "device_id", "document_id", "index_id"):
            self.client.create_payload_index(
                collection, field, m.PayloadSchemaType.KEYWORD, wait=True
            )

    def upsert(
        self,
        collection: str,
        chunks: list[DocumentChunk],
        vectors: list[list[float]],
        device: Device,
    ) -> None:
        """Validate vector shape before writing generation-scoped points in bounded batches."""
        if len(chunks) != len(vectors) or any(
            len(v) != self.settings.embedding_dimensions for v in vectors
        ):
            raise ValueError("Embedding count or dimensions do not match the chunks")
        for offset in range(0, len(chunks), VECTOR_BATCH_SIZE):
            points = [
                m.PointStruct(
                    id=str(chunk.id),
                    vector=vector,
                    payload={
                        "document_id": str(chunk.document_id),
                        "device_id": str(device.id),
                        "index_id": str(chunk.index_id),
                        **(
                            {"household_id": str(device.household_id)}
                            if device.household_id
                            else {"owner_user_id": str(device.owner_user_id)}
                        ),
                    },
                )
                for chunk, vector in zip(
                    chunks[offset : offset + VECTOR_BATCH_SIZE],
                    vectors[offset : offset + VECTOR_BATCH_SIZE],
                    strict=True,
                )
            ]
            self.client.upsert(collection, points, wait=True)

    def search(
        self,
        collection: str,
        vector: list[float],
        context: AuthContext,
        index_ids: Sequence[UUID],
        device_id: UUID | None,
        limit: int,
    ) -> list[m.ScoredPoint]:
        """Apply ownership and generation filters before returning text-free vector hits."""
        conditions = [match("index_id", index_ids)]
        if device_id:
            conditions.append(match("device_id", [device_id]))
        permissions = m.Filter(
            should=[
                match("household_id", [context.household_id]),
                match("owner_user_id", [context.user_id]),
            ]
        )
        query_filter = m.Filter(must=[permissions, *conditions])
        return self.client.query_points(
            collection, query=vector, query_filter=query_filter, limit=limit, with_payload=False
        ).points

    def cleanup(self, collection: str, document_id: UUID, keep: Sequence[UUID]) -> None:
        """Delete obsolete document generations while retaining active or leased attempts."""
        if not self.client.collection_exists(collection):
            return
        self.client.delete(
            collection,
            m.FilterSelector(
                filter=m.Filter(
                    must=[match("document_id", [document_id])],
                    must_not=[match("index_id", keep)] if keep else None,
                )
            ),
            wait=True,
        )

    def close(self) -> None:
        """Release the vector client's transport resources."""
        self.client.close()
