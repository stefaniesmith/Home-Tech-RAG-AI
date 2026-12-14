"""Authorized passage and source contracts; vector payloads are never evidence."""

from uuid import UUID

from pydantic import BaseModel

from hometech.models.devices import DocumentView


class RetrievedPassage(BaseModel):
    """SQL-authoritative text and provenance returned after permission rechecks."""

    chunk_id: UUID
    document_id: UUID
    device_id: UUID
    device_name: str
    filename: str
    page_number: int
    section: str | None
    text: str
    score: float


class SearchResponse(BaseModel):
    """Standalone retrieval response, independent of answer generation."""

    passages: list[RetrievedPassage]


class SourceMetadata(BaseModel):
    """JSON-compatible source metadata retained in existing checkpoints."""

    chunk_id: str
    document_id: str
    device_id: str
    device_name: str
    filename: str
    page_number: int
    section: str | None = None

    @classmethod
    def from_passage(cls, passage: RetrievedPassage) -> "SourceMetadata":
        """Remove text/scores and serialize UUIDs before source registration."""
        return cls.model_validate(passage.model_dump(mode="json", exclude={"text", "score"}))


class ToolDeviceView(BaseModel):
    """Safe device fields exposed to the assistant; notes are deliberately excluded."""

    id: UUID
    name: str
    manufacturer: str
    model_number: str | None
    category: str
    ownership: str
    manual: DocumentView | None


class ToolPassage(SourceMetadata):
    """Attach a turn-local source label to authorized reference text."""

    source_id: str
    text: str


class ManualSearchResult(BaseModel):
    """Carry retrieved reference text and an explicit empty-result explanation."""

    passages: list[ToolPassage]
    message: str


class ToolFailure(BaseModel):
    """Expose a sanitized recoverable tool failure to the model."""

    error: str


ToolResult = list[ToolDeviceView] | ManualSearchResult | ToolFailure
