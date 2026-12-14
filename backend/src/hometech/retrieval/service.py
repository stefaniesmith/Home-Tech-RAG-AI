"""Reusable authorized retrieval, independent of answer generation or LangGraph."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from hometech.core.config import Settings
from hometech.core.limits import MAX_SEARCH_TOKENS
from hometech.core.tracing import fields, observed
from hometech.db.models import Device, Document, DocumentChunk
from hometech.ingestion.pipeline import collection_name, fingerprint, tokenizer
from hometech.models.enums import DocumentStatus
from hometech.models.providers import EmbeddingProvider, IndexProvider, SearchHit
from hometech.models.retrieval import RetrievedPassage
from hometech.repositories.resources import accessible_devices, get_device
from hometech.services.auth import AuthContext
from hometech.services.errors import ApplicationError


def ready_documents(context: AuthContext, settings: Settings) -> Select[Document]:
    """Select authorized active generations matching the current pipeline and collection."""
    return (
        select(Document)
        .join(Device, Device.active_document_id == Document.id)
        .where(
            Document.device_id == Device.id,
            Device.id.in_(
                accessible_devices(context.user_id, context.household_id).with_only_columns(
                    Device.id
                )
            ),
            Document.deleted_at.is_(None),
            Document.processing_status == DocumentStatus.READY,
            Document.pipeline_fingerprint == fingerprint(settings),
            Document.index_run_id.is_not(None),
            Document.index_collection == collection_name(settings),
        )
    )


@observed("retrieval", "RETRIEVER")
def search(
    db: Session,
    context: AuthContext,
    settings: Settings,
    query: str,
    embedder: EmbeddingProvider,
    index: IndexProvider,
    *,
    device_id: UUID | None = None,
) -> list[RetrievedPassage]:
    """Search authorized current generations, then recheck SQL before returning text.

    The read transaction is committed before embedding; authorization and document
    publication must be checked again after external vector search returns.
    """
    if device_id:
        get_device(db, device_id, user_id=context.user_id, household_id=context.household_id)
    if len(tokenizer().encode(query, disallowed_special=())) > MAX_SEARCH_TOKENS:
        raise ApplicationError(422, "Please use a shorter search question.")
    statement = ready_documents(context, settings)
    if device_id:
        statement = statement.where(Device.id == device_id)
    documents = list(db.scalars(statement))
    if not documents:
        return []
    # Release the read transaction before a potentially slow external request.
    runs = [document.index_run_id for document in documents if document.index_run_id is not None]
    db.commit()
    vector = embedder.embed([query])[0]
    hits = index.search(
        collection_name(settings), vector, context, runs, device_id, settings.retrieval_top_k
    )
    result = load_authorized_passages(db, context, settings, hits, device_id)
    fields(result_count=len(result))
    return result


def load_authorized_passages(
    db: Session,
    context: AuthContext,
    settings: Settings,
    hits: Sequence[SearchHit],
    device_id: UUID | None,
) -> list[RetrievedPassage]:
    """Recheck current SQL ownership/publication after vector search, retaining hit order.

    Vector payloads never supply text. Invalid point IDs and results whose device,
    active generation, or availability changed during retrieval are discarded.
    """
    ids = []
    for hit in hits:
        try:
            ids.append(UUID(str(hit.id)))
        except ValueError:
            continue
    if not ids:
        return []
    # Do not trust vector payloads. Recheck current ownership, active generation, and deletion
    # together in SQL, loading text only from authoritative rows in this final query.
    rows = db.execute(
        select(DocumentChunk, Document, Device)
        .join(Document, Document.id == DocumentChunk.document_id)
        .join(Device, Device.id == Document.device_id)
        .where(
            DocumentChunk.id.in_(ids),
            DocumentChunk.index_id == Document.index_run_id,
            Document.id.in_(ready_documents(context, settings).with_only_columns(Document.id)),
            *([Device.id == device_id] if device_id else []),
        )
    ).all()
    by_id = {chunk.id: (chunk, doc, device) for chunk, doc, device in rows}
    result: list[RetrievedPassage] = []
    for hit in hits:
        try:
            row = by_id.get(UUID(str(hit.id)))
        except ValueError:
            continue
        if row is None:
            continue
        chunk, doc, device = row
        result.append(
            RetrievedPassage(
                chunk_id=chunk.id,
                document_id=doc.id,
                device_id=device.id,
                device_name=device.name,
                filename=doc.filename,
                page_number=chunk.page_number,
                section=chunk.section,
                text=chunk.text,
                score=hit.score,
            )
        )
    return result
