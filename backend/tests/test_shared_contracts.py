"""Stable public JSON and legacy checkpoint contracts; no external providers."""

import json
from datetime import UTC, datetime
from uuid import UUID

import pytest
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from pydantic import ValidationError

from hometech.agent.stream import event
from hometech.models.conversations import ConversationHistory
from hometech.models.devices import DeviceCreate, UploadTicket
from hometech.models.enums import DocumentStatus, JobStatus, Ownership, ToolName
from hometech.models.retrieval import RetrievedPassage, SourceMetadata

IDENTIFIER = "00000000-0000-4000-8000-000000000001"


def test_domain_values_keep_existing_wire_and_database_spellings():
    assert json.loads(json.dumps(list(DocumentStatus))) == [
        "uploading",
        "awaiting_processing",
        "processing",
        "ready",
        "failed",
    ]
    assert json.loads(json.dumps(list(JobStatus))) == [
        "queued",
        "running",
        "succeeded",
        "failed",
        "cancelled",
    ]
    assert json.loads(json.dumps(list(Ownership))) == ["household", "personal"]
    assert json.loads(json.dumps(list(ToolName))) == ["get_user_devices", "search_manual"]
    with pytest.raises(ValidationError):
        DeviceCreate(
            name="TV", category="Home electronics", manufacturer="Maker", ownership="public"
        )


def test_registered_source_metadata_contains_strings_and_excludes_passage_text_and_scores():
    passage = RetrievedPassage(
        chunk_id=IDENTIFIER,
        document_id=IDENTIFIER,
        device_id=IDENTIFIER,
        device_name="TV",
        filename="tv.pdf",
        page_number=22,
        section=None,
        text="Private passage text",
        score=0.9,
    )
    source = SourceMetadata.from_passage(passage).model_dump()
    assert source == {
        "chunk_id": IDENTIFIER,
        "document_id": IDENTIFIER,
        "device_id": IDENTIFIER,
        "device_name": "TV",
        "filename": "tv.pdf",
        "page_number": 22,
        "section": None,
    }
    serializer = JsonPlusSerializer(allowed_msgpack_modules=[])
    state = {
        "messages": [
            {
                "role": "assistant",
                "content": "Use gloves.[S1]",
                "citations": [{"label": "S1", **source}],
            }
        ],
        "sources": {"S1": source},
    }
    assert serializer.loads_typed(serializer.dumps_typed(state)) == state


def test_legacy_source_without_section_and_http_timestamp_spelling_are_preserved():
    legacy = {
        "id": IDENTIFIER,
        "title": "Legacy conversation",
        "device_id": None,
        "created_at": "2026-12-04T10:00:00+00:00",
        "updated_at": "2026-12-04T10:00:00+00:00",
        "messages": [
            {
                "id": "answer",
                "turn_id": "turn",
                "role": "assistant",
                "content": "Use gloves.[S1]",
                "citations": [
                    {
                        "label": "S1",
                        "chunk_id": IDENTIFIER,
                        "document_id": IDENTIFIER,
                        "device_id": IDENTIFIER,
                        "device_name": "TV",
                        "filename": "tv.pdf",
                        "page_number": 22,
                        "available": False,
                    }
                ],
            }
        ],
    }
    history = ConversationHistory.model_validate(legacy)
    assert history.model_dump(mode="json", exclude_unset=True) == legacy
    framed = event({"type": "complete", "conversation": history})
    assert framed.startswith("data: ") and framed.endswith("\n\n")
    payload = json.loads(framed.removeprefix("data: ").strip())
    assert payload["conversation"]["messages"] == legacy["messages"]
    # SSE already used str(datetime), whereas HTTP metadata used isoformat().
    assert payload["conversation"]["created_at"] == "2026-12-04 10:00:00+00:00"


def test_upload_ticket_preserves_the_existing_timestamp_and_header_contract():
    expiry = datetime(2026, 12, 5, 10, tzinfo=UTC)
    ticket = UploadTicket(
        document_id=UUID(IDENTIFIER),
        upload_url="https://example.test/upload",
        headers={"Content-Type": "application/pdf"},
        expires_at=expiry,
    )
    assert ticket.model_dump(mode="json") == {
        "document_id": IDENTIFIER,
        "upload_url": "https://example.test/upload",
        "headers": {"Content-Type": "application/pdf"},
        "expires_at": expiry.isoformat(),
    }
