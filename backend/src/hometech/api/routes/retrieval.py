"""Authorized retrieval and ingestion-retry HTTP adapters."""

import logging
from uuid import UUID

from fastapi import APIRouter, Request, Response
from pydantic import Field, field_validator

from hometech.api.dependencies import CsrfCheck, CurrentUser, Database, throttle
from hometech.api.schemas.auth import StrictModel
from hometech.core.limits import MAX_SEARCH_CHARACTERS, SEARCH_RATE_LIMIT
from hometech.ingestion.jobs import enqueue
from hometech.models.devices import DocumentView
from hometech.models.enums import DocumentStatus
from hometech.models.retrieval import SearchResponse
from hometech.retrieval import service
from hometech.retrieval.embeddings import OpenAIEmbedder, require_rag
from hometech.retrieval.index import VectorIndex
from hometech.services.devices import document_view
from hometech.services.errors import ApplicationError
from hometech.services.manuals import get_document

router = APIRouter(prefix="/api", tags=["manual retrieval"])
logger = logging.getLogger(__name__)


class SearchRequest(StrictModel):
    """Validate standalone search text and optional authorized device context."""

    query: str = Field(min_length=1, max_length=MAX_SEARCH_CHARACTERS)
    device_id: UUID | None = None

    @field_validator("query")
    @classmethod
    def clean_query(cls, value: str) -> str:
        """Trim whitespace and reject an otherwise empty question."""
        if not value.strip():
            raise ValueError("Enter a search question")
        return value.strip()


@router.post("/manuals/search", response_model=SearchResponse)
def search(
    body: SearchRequest,
    request: Request,
    response: Response,
    db: Database,
    context: CurrentUser,
    _: CsrfCheck,
) -> SearchResponse:
    """Own temporary provider clients around permission-filtered retrieval."""
    response.headers["Cache-Control"] = "no-store"
    settings = request.app.state.settings
    # Tests inject fake embedding/index objects and never construct a real API client.
    resources = getattr(request.app.state, "retrieval_resources", None)
    if resources:
        throttle(request, db, "manual-search", SEARCH_RATE_LIMIT, identity=str(context.user_id))
        return SearchResponse(
            passages=service.search(
                db, context, settings, body.query, *resources, device_id=body.device_id
            )
        )
    require_rag(settings)
    throttle(request, db, "manual-search", SEARCH_RATE_LIMIT, identity=str(context.user_id))
    embedder, index = OpenAIEmbedder(settings), VectorIndex(settings)
    try:
        return SearchResponse(
            passages=service.search(
                db, context, settings, body.query, embedder, index, device_id=body.device_id
            )
        )
    except ApplicationError:
        raise
    except Exception as error:
        logger.warning("Manual search failed (%s)", type(error).__name__)
        raise ApplicationError(
            503, "Manual search is temporarily unavailable. Please try again."
        ) from error
    finally:
        index.close()
        embedder.close()


@router.post("/documents/{document_id}/retry")
def retry(
    document_id: UUID, request: Request, db: Database, context: CurrentUser, _: CsrfCheck
) -> DocumentView:
    """Requeue only accepted current PDFs under the existing device lock and commit."""
    document, device = get_document(db, context, document_id)
    if (
        document.id not in {device.active_document_id, device.pending_document_id}
        or document.file_hash is None
    ):
        raise ApplicationError(409, "Upload a valid PDF before retrying processing.")
    if document.processing_status not in {
        DocumentStatus.FAILED,
        DocumentStatus.AWAITING_PROCESSING,
        DocumentStatus.PROCESSING,
    }:
        raise ApplicationError(409, "This manual does not need a processing retry.")
    enqueue(db, document, request.app.state.settings)
    if document.processing_status == DocumentStatus.FAILED:
        document.processing_status = DocumentStatus.AWAITING_PROCESSING
        document.processing_error = None
    db.commit()
    return document_view(document)
