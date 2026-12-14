"""All provider results are fake. Database fixtures use disposable schemas."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError
from qdrant_client import QdrantClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from test_auth_integration import invitation, register
from test_devices_integration import Storage, create, headers, upload

from hometech.core.config import Settings
from hometech.db.models import Document, DocumentChunk, IngestionJob
from hometech.ingestion import jobs
from hometech.ingestion.pipeline import chunk_pages, collection_name, fingerprint
from hometech.ingestion.worker import cleanup_vectors, process_one
from hometech.retrieval.index import VectorIndex


class FakeEmbeddings:
    def __init__(self, dimensions=1536):
        self.calls = []
        self.dimensions = dimensions
        self.fail = False
        self.after_embed = None

    def embed(self, texts):
        self.calls.append(texts)
        if self.after_embed:
            self.after_embed()
        if self.fail:
            raise RuntimeError("offline provider")
        return [[1.0] + [0.0] * (self.dimensions - 1) for _ in texts]


@pytest.fixture
def ingestion(client):
    client.app.state.s3.close()
    storage = Storage()
    client.app.state.s3 = storage
    settings = client.app.state.settings
    embedder = FakeEmbeddings()
    index = VectorIndex(settings, QdrantClient(":memory:"))
    client.app.state.retrieval_resources = embedder, index
    register(client)
    try:
        yield storage, embedder, index, settings
    finally:
        index.close()


def process(client, app_db, ingestion, **kwargs):
    storage, embedder, index, settings = ingestion
    return process_one(app_db[1], settings, storage, embedder, index, **kwargs)


def search(client, **kwargs):
    return client.post(
        "/api/manuals/search",
        json={"query": "How do I clean it?", **kwargs},
        headers=headers(client),
    )


def test_chunking_is_page_aware_unicode_safe_and_configurable():
    settings = Settings(_env_file=None, chunk_size=50, chunk_overlap=8)
    pages = [
        {"page": 1, "text": ("A long café paragraph with 漢字 and emoji 🏠.\n" * 24)},
        {"page": 2, "text": "Second page only."},
        {"page": 3, "text": "  "},
    ]
    chunks = chunk_pages(pages, settings)
    assert len(chunks) > 3
    assert {c.page_number for c in chunks} == {1, 2}
    assert all(0 < c.token_count <= 50 and "\ufffd" not in c.text for c in chunks)
    assert chunks[-1].text == "Second page only."
    assert chunks == chunk_pages(pages, settings)
    assert fingerprint(settings) != fingerprint(settings.model_copy(update={"chunk_overlap": 0}))
    with pytest.raises(ValidationError):
        Settings(_env_file=None, chunk_size=50, chunk_overlap=50)


def test_ingestion_publication_and_search(client, app_db, ingestion):
    storage, embedder, index, settings = ingestion
    device = create(client)
    ticket, response = upload(client, storage, device)
    assert response.status_code == 200
    with Session(app_db[1]) as db:
        assert db.scalar(select(func.count()).select_from(IngestionJob)) == 1
    assert search(client).json() == {"passages": []}
    assert embedder.calls == []
    assert process(client, app_db, ingestion)
    view = client.get(f"/api/devices/{device['id']}").json()
    assert view["manual"]["processing_status"] == "ready"
    passages = search(client).json()["passages"]
    assert passages and passages[0]["page_number"] == 1
    assert passages[0]["document_id"] == ticket["document_id"]
    assert passages[0]["text"]
    with Session(app_db[1]) as db:
        doc = db.get(Document, UUID(ticket["document_id"]))
        assert doc.chunk_count == 1 and doc.index_run_id
        assert db.scalar(select(IngestionJob.state)) == "succeeded"
    cleanup_vectors(app_db[1], index)
    assert len(search(client).json()["passages"]) == 1


def test_retry_keeps_old_manual_until_replacement_ready(client, app_db, ingestion):
    storage, embedder, index, settings = ingestion
    device = create(client)
    old, _ = upload(client, storage, device)
    process(client, app_db, ingestion)
    new, _ = upload(client, storage, device)
    embedder.fail = True
    assert process(client, app_db, ingestion)
    with Session(app_db[1]) as db:
        job = db.scalar(
            select(IngestionJob).where(IngestionJob.document_id == UUID(new["document_id"]))
        )
        job.attempts = settings.ingestion_max_attempts
        job.available_at = datetime.now(UTC) - timedelta(seconds=1)
        job.state = "running"
        job.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()
    process(client, app_db, ingestion)
    view = client.get(f"/api/devices/{device['id']}").json()
    assert view["manual"]["id"] == old["document_id"]
    assert view["replacement"]["processing_status"] == "failed"
    assert (
        client.post(
            f"/api/documents/{new['document_id']}/complete", json={}, headers=headers(client)
        ).status_code
        == 200
    )
    embedder.fail = False
    assert search(client).json()["passages"][0]["document_id"] == old["document_id"]
    retry = client.post(
        f"/api/documents/{new['document_id']}/retry", json={}, headers=headers(client)
    )
    assert retry.status_code == 200
    assert process(client, app_db, ingestion)
    view = client.get(f"/api/devices/{device['id']}").json()
    assert view["manual"]["id"] == new["document_id"] and view["replacement"] is None
    assert {p["document_id"] for p in search(client).json()["passages"]} == {new["document_id"]}
    cleanup_vectors(app_db[1], index)
    assert index.client.count(collection_name(settings), exact=True).count == 1


def test_deleted_while_embedding_never_publishes(client, app_db, ingestion):
    storage, embedder, index, settings = ingestion
    device = create(client)
    ticket, _ = upload(client, storage, device)
    embedder.after_embed = lambda: client.delete(
        f"/api/devices/{device['id']}/manual", headers=headers(client)
    )
    assert process(client, app_db, ingestion)
    embedder.after_embed = None
    assert search(client).json()["passages"] == []
    with Session(app_db[1]) as db:
        doc = db.get(Document, UUID(ticket["document_id"]))
        assert doc.deleted_at is not None and doc.index_run_id is None
    cleanup_vectors(app_db[1], index)
    assert index.client.count(collection_name(settings), exact=True).count == 0


def test_post_retrieval_check_discards_deleted_document(client, app_db, ingestion):
    storage, embedder, index, settings = ingestion
    device = create(client)
    upload(client, storage, device)
    process(client, app_db, ingestion)
    original = index.search

    def stale(*args, **kwargs):
        results = original(*args, **kwargs)
        assert (
            client.delete(
                f"/api/devices/{device['id']}/manual", headers=headers(client)
            ).status_code
            == 204
        )
        return results

    index.search = stale
    assert search(client).json()["passages"] == []


def test_stale_lease_cannot_publish(client, app_db, ingestion):
    storage, embedder, index, settings = ingestion
    device = create(client)
    upload(client, storage, device)
    first = jobs.claim(app_db[1], settings)
    with Session(app_db[1]) as db:
        db.get(IngestionJob, first.id).lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()
    second = jobs.claim(app_db[1], settings)
    assert first.lease_token != second.lease_token
    assert jobs.publish(app_db[1], first, []) is False
    assert jobs.start_document(app_db[1], second, settings)


def test_authorized_household_and_personal_search(client, app_db, ingestion):
    storage, embedder, index, settings = ingestion
    token = invitation(client)
    shared = create(client, name="Shared")
    personal = create(client, name="Private", ownership="personal")
    for device in [shared, personal]:
        upload(client, storage, device)
        process(client, app_db, ingestion)
    assert len(search(client).json()["passages"]) == 2
    register(client, "bob@example.com", invitation_token=token)
    assert {p["device_id"] for p in search(client).json()["passages"]} == {shared["id"]}
    assert search(client, device_id=personal["id"]).status_code == 404
    assert (
        client.post(
            f"/api/documents/{client.get('/api/devices').json()[0]['manual']['id']}/retry",
            json={},
            headers=headers(client),
        ).status_code
        == 409
    )
    register(client, "outsider@example.com")
    before = len(embedder.calls)
    assert search(client).json()["passages"] == []
    assert len(embedder.calls) == before


def test_forged_vector_hit_never_exposes_other_users_text(client, app_db, ingestion):
    storage, embedder, index, settings = ingestion
    private = create(client, ownership="personal")
    upload(client, storage, private)
    process(client, app_db, ingestion)
    with Session(app_db[1]) as db:
        private_chunk = db.scalar(select(DocumentChunk.id))
    register(client, "outsider@example.com")
    own = create(client)
    upload(client, storage, own)
    process(client, app_db, ingestion)
    index.search = lambda *args: [SimpleNamespace(id=private_chunk, score=1.0)]
    assert search(client).json()["passages"] == []


def test_retry_idempotency_and_bad_upload_not_retryable(client, app_db, ingestion):
    storage, _, _, _ = ingestion
    device = create(client)
    ticket, _ = upload(client, storage, device)
    for _ in range(2):
        assert (
            client.post(
                f"/api/documents/{ticket['document_id']}/retry", json={}, headers=headers(client)
            ).status_code
            == 200
        )
    with Session(app_db[1]) as db:
        assert db.scalar(select(func.count()).select_from(IngestionJob)) == 1
    bad, response = upload(client, storage, create(client), data=b"x" * 100)
    assert response.status_code == 422
    assert (
        client.post(
            f"/api/documents/{bad['document_id']}/retry", json={}, headers=headers(client)
        ).status_code
        == 409
    )


def test_disabled_search_never_constructs_provider(client, monkeypatch):
    register(client)
    monkeypatch.setattr(
        "hometech.api.routes.retrieval.OpenAIEmbedder",
        lambda _: pytest.fail("Provider constructed while disabled"),
    )
    assert search(client).status_code == 503
    assert client.post("/api/manuals/search", json={"query": "x"}).status_code == 403


def test_missing_key_fails_before_worker_can_claim():
    from hometech.retrieval.embeddings import require_rag
    from hometech.services.errors import ApplicationError

    for key in (None, "", "   "):
        with pytest.raises(ApplicationError):
            require_rag(Settings(_env_file=None, openai_api_key=key))

    require_rag(Settings(_env_file=None, openai_api_key="test-key"))


def test_legacy_pending_manual_discovery(client, app_db, ingestion):
    from sqlalchemy import delete

    storage, _, _, settings = ingestion
    device = create(client)
    upload(client, storage, device)
    with Session(app_db[1]) as db:
        db.execute(delete(IngestionJob))
        db.commit()
    jobs.discover(app_db[1], settings)
    jobs.discover(app_db[1], settings)
    with Session(app_db[1]) as db:
        assert db.scalar(select(func.count()).select_from(IngestionJob)) == 1
    assert process(client, app_db, ingestion)


def test_real_qdrant_filtering_and_cleanup(client, app_db, ingestion):
    import os

    url = os.environ.get("TEST_QDRANT_URL")
    if not url:
        pytest.skip("Set TEST_QDRANT_URL for a disposable server collection test")
    storage, embedder, _, settings = ingestion
    configured = settings.model_copy(update={"embedding_model": f"offline-test-{uuid4().hex}"})
    client.app.state.settings = configured
    index = VectorIndex(configured, QdrantClient(url=url))
    client.app.state.retrieval_resources = embedder, index
    collection = collection_name(configured)
    try:
        token = invitation(client)
        shared = create(client, name="Shared")
        private = create(client, name="Private", ownership="personal")
        for device in [shared, private]:
            upload(client, storage, device)
            assert process_one(app_db[1], configured, storage, embedder, index)
        payload_schema = index.client.get_collection(collection).payload_schema
        assert {
            "household_id",
            "owner_user_id",
            "device_id",
            "document_id",
            "index_id",
        } <= payload_schema.keys()
        assert len(search(client).json()["passages"]) == 2
        register(client, "bob@example.com", invitation_token=token)
        assert {p["device_id"] for p in search(client).json()["passages"]} == {shared["id"]}
        assert (
            client.delete(
                f"/api/devices/{shared['id']}/manual", headers=headers(client)
            ).status_code
            == 204
        )
        assert search(client).json()["passages"] == []
        cleanup_vectors(app_db[1], index)
        assert index.client.count(collection, exact=True).count == 1
    finally:
        if index.client.collection_exists(collection):
            index.client.delete_collection(collection)
        index.close()


def test_vector_cleanup_failure_is_retryable(client, app_db, ingestion, monkeypatch):
    storage, _, index, _ = ingestion
    device = create(client)
    ticket, _ = upload(client, storage, device)
    process(client, app_db, ingestion)
    assert (
        client.delete(f"/api/devices/{device['id']}/manual", headers=headers(client)).status_code
        == 204
    )
    original = index.cleanup

    def fail(*args):
        raise RuntimeError("storage offline")

    monkeypatch.setattr(index, "cleanup", fail)
    cleanup_vectors(app_db[1], index)
    with Session(app_db[1]) as db:
        assert db.get(Document, UUID(ticket["document_id"])).vector_cleanup_pending
    monkeypatch.setattr(index, "cleanup", original)
    cleanup_vectors(app_db[1], index)
    with Session(app_db[1]) as db:
        assert not db.get(Document, UUID(ticket["document_id"])).vector_cleanup_pending


def test_search_throttle_does_not_call_embeddings_without_evidence(client, ingestion, monkeypatch):
    # Fix the rate-limit window so slow CI/container builds cannot cross a minute boundary.
    monkeypatch.setattr(
        "hometech.api.dependencies.time", SimpleNamespace(time=lambda: 1_800_000_000)
    )
    _, embedder, _, _ = ingestion
    for _ in range(30):
        assert search(client).status_code == 200
    response = search(client)
    assert response.status_code == 429
    assert response.headers["Retry-After"] == "60"
    assert embedder.calls == []
