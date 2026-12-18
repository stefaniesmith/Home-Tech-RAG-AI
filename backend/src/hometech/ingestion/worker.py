"""Run explicitly: python -m hometech.ingestion.worker [--once]."""

from __future__ import annotations

import argparse
import hashlib
from typing import TYPE_CHECKING

from hometech.core.limits import (
    MAINTENANCE_BATCH_SIZE,
    WORKER_JOIN_TIMEOUT_SECONDS,
    WORKER_POLL_SECONDS,
)

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

import logging
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from threading import Event, Thread
from uuid import UUID, uuid5

from sqlalchemy import Engine, delete, select, update
from sqlalchemy.orm import Session

from hometech.core.config import Settings
from hometech.core.tracing import diagnostic, fields, initialize, mark_failure, operation
from hometech.db.models import Device, Document, DocumentChunk, IngestionJob
from hometech.db.session import create_database_engine
from hometech.documents.cleanup import cleanup_documents
from hometech.ingestion import jobs
from hometech.ingestion.pipeline import Passage, chunk_pages, extract_pages
from hometech.models.documents import ExtractedPage
from hometech.models.enums import DocumentStatus, JobStatus
from hometech.models.providers import EmbeddingProvider, IndexProvider
from hometech.retrieval.embeddings import OpenAIEmbedder, require_rag
from hometech.retrieval.index import VectorIndex
from hometech.storage.s3 import create_s3_client

logger = logging.getLogger(__name__)


@contextmanager
def heartbeat(engine: Engine, job: IngestionJob, settings: Settings) -> Iterator[None]:
    """Renew only the current unexpired lease and stop the renewal thread on exit."""
    stop = Event()

    def refresh() -> None:
        """Renew the matching running attempt without reviving an expired lease."""
        while not stop.wait(settings.ingestion_lease_seconds / 3):
            try:
                with Session(engine) as db:
                    db.execute(
                        update(IngestionJob)
                        .where(
                            IngestionJob.id == job.id,
                            IngestionJob.lease_token == job.lease_token,
                            IngestionJob.state == JobStatus.RUNNING,
                            IngestionJob.lease_expires_at > datetime.now(UTC),
                        )
                        .values(
                            lease_expires_at=datetime.now(UTC)
                            + timedelta(seconds=settings.ingestion_lease_seconds)
                        )
                    )
                    db.commit()
            except Exception:
                logger.warning("Could not renew ingestion lease for job %s", job.id)

    thread = Thread(target=refresh, daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=WORKER_JOIN_TIMEOUT_SECONDS)


def read_sealed_pdf(s3: S3Client, settings: Settings, document: Document) -> bytes:
    """Bound the read and verify accepted bytes before extraction or embedding."""
    response = s3.get_object(Bucket=settings.s3_bucket, Key=document.storage_key)
    with closing(response["Body"]) as body:
        data = body.read(settings.max_manual_bytes + 1)
    if len(data) != document.file_size or hashlib.sha256(data).hexdigest() != document.file_hash:
        raise ValueError("The stored PDF does not match the accepted file")
    return data


def chunks_for_attempt(
    document_id: UUID, attempt_id: UUID, passages: list[Passage]
) -> list[DocumentChunk]:
    """Use attempt-scoped deterministic IDs so late writes cannot overwrite another generation."""
    return [
        DocumentChunk(
            id=uuid5(attempt_id, str(i)),
            document_id=document_id,
            index_id=attempt_id,
            ordinal=i,
            page_number=p.page_number,
            section=p.section,
            text=p.text,
            token_count=p.token_count,
        )
        for i, p in enumerate(passages)
    ]


def process_one(
    engine: Engine,
    settings: Settings,
    s3: S3Client,
    embedder: EmbeddingProvider,
    index: IndexProvider,
    *,
    extractor: Callable[[bytes, Settings], list[ExtractedPage]] = extract_pages,
    on_claim: Callable[[IngestionJob], None] | None = None,
) -> bool:
    """Process at most one claimed job and mark late vector writes for cleanup.

    After a claim commits, ``on_claim`` receives the detached job while its
    heartbeat is active, before document processing starts. Callback exceptions
    follow the same failure and retry handling as processing exceptions.
    """
    job = jobs.claim(engine, settings)
    if job is None:
        return False
    assert job.lease_token is not None
    with operation("ingestion.job"):
        fields(job_id=str(job.id), generation_id=str(job.lease_token), attempt=job.attempts)
        try:
            with heartbeat(engine, job, settings):
                if on_claim is not None:
                    on_claim(job)
                source = jobs.start_document(engine, job, settings)
                if source is None:
                    return True
                document, device = source
                data = read_sealed_pdf(s3, settings, document)
                passages = chunk_pages(extractor(data, settings), settings)
                if not passages:
                    raise ValueError("The PDF has no extractable passages")
                chunks = chunks_for_attempt(document.id, job.lease_token, passages)
                index.ensure(job.collection)
                vectors = embedder.embed([p.text for p in passages])
                index.upsert(job.collection, chunks, vectors, device)
                published = jobs.publish(engine, job, chunks)
                logger.info(
                    "Ingestion job %s: %s",
                    job.id,
                    DocumentStatus.READY if published else "superseded",
                )
        except Exception as error:
            # Provider exceptions may contain request content. Log only identifiers and class.
            diagnostic("ingestion.failed", error_type=type(error).__name__)
            mark_failure()
            jobs.finish_failure(
                engine, job.id, job.lease_token, settings, permanent=isinstance(error, ValueError)
            )
        finally:
            # Late writes from a lost lease are never published, and remain cleanup candidates.
            with Session(engine) as db:
                db.execute(
                    update(Document)
                    .where(Document.id == job.document_id)
                    .values(vector_cleanup_pending=True)
                )
                db.commit()

    return True


def cleanup_vectors(engine: Engine, index: IndexProvider) -> None:
    """Lock device before cleanup and retain published and currently leased generations."""
    with Session(engine) as db:
        ids = list(
            db.scalars(
                select(Document.id)
                .where(Document.vector_cleanup_pending.is_(True))
                .limit(MAINTENANCE_BATCH_SIZE)
            )
        )
    for document_id in ids:
        try:
            with Session(engine) as db:
                document = db.get(Document, document_id)
                if document is None:
                    continue
                if document.device_id:
                    device = db.scalar(
                        select(Device)
                        .where(Device.id == document.device_id)
                        .with_for_update(skip_locked=True)
                    )
                    if device is None:
                        continue
                document = db.scalar(
                    select(Document)
                    .where(Document.id == document_id)
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
                if document is None:
                    continue
                active_jobs = list(
                    db.scalars(select(IngestionJob).where(IngestionJob.document_id == document.id))
                )
                # Keep any running attempt, including expired ones, until it is reclaimed.
                keep = [
                    j.lease_token
                    for j in active_jobs
                    if j.state == JobStatus.RUNNING and j.lease_token
                ]
                if document.deleted_at is None and document.index_run_id:
                    keep.append(document.index_run_id)
                collections = {j.collection for j in active_jobs}
                if document.index_collection:
                    collections.add(document.index_collection)
                for collection in collections:
                    index.cleanup(collection, document.id, keep)
                query = delete(DocumentChunk).where(DocumentChunk.document_id == document.id)
                if keep:
                    query = query.where(DocumentChunk.index_id.not_in(keep))
                db.execute(query)
                document.vector_cleanup_pending = False
                db.commit()
        except Exception as error:
            logger.warning("Vector cleanup pending for %s (%s)", document_id, type(error).__name__)


def run_worker(
    engine: Engine,
    settings: Settings,
    s3: S3Client,
    embedder: EmbeddingProvider,
    index: IndexProvider,
    *,
    once: bool = False,
    on_claim: Callable[[IngestionJob], None] | None = None,
    on_idle: Callable[[], None] | None = None,
) -> None:
    """Run the claim and maintenance loop with caller-owned resources.

    ``on_claim`` is passed to each processing attempt. After an empty poll and
    maintenance, ``on_idle`` runs before the idle wait; its exceptions propagate
    out of the loop. Neither callback is invoked by the normal worker entrypoint.
    """
    stop = Event()
    while True:
        jobs.discover(engine, settings)
        processed = process_one(engine, settings, s3, embedder, index, on_claim=on_claim)
        cleanup_vectors(engine, index)
        cleanup_documents(engine, settings, s3)
        if once:
            break
        if not processed:
            if on_idle is not None:
                on_idle()
            stop.wait(WORKER_POLL_SECONDS)


def main() -> None:
    """Own worker resources; require RAG configuration before claiming any jobs."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="Process at most one job and exit")
    args = parser.parse_args()
    settings = Settings()
    require_rag(settings)  # Fail before claiming any jobs when processing is disabled.
    logging.basicConfig(level=logging.INFO)
    # Never enable SDK request/response logging: PDFs and queries are private.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    engine = create_database_engine(settings)
    s3, embedder, index = (
        create_s3_client(settings),
        OpenAIEmbedder(settings),
        VectorIndex(settings),
    )
    close_tracing = initialize(settings)
    try:
        run_worker(engine, settings, s3, embedder, index, once=args.once)
    except KeyboardInterrupt:
        pass
    finally:
        index.close()
        embedder.close()
        s3.close()
        engine.dispose()
        close_tracing()


if __name__ == "__main__":
    main()
