"""PostgreSQL job queue. Publication always locks the device before the job."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import Engine, or_, select
from sqlalchemy.orm import Session

from hometech.core.config import Settings
from hometech.core.limits import MAINTENANCE_BATCH_SIZE, RETRY_BASE_SECONDS, RETRY_MAX_SECONDS
from hometech.db.models import Device, Document, DocumentChunk, IngestionJob
from hometech.ingestion.pipeline import collection_name, fingerprint
from hometech.models.enums import DocumentStatus, JobStatus
from hometech.services.devices import mark_deleted


def enqueue(db: Session, document: Document, settings: Settings) -> IngestionJob:
    # Caller holds the device lock, serializing upload/retry/publication.
    """Stage one active job while the caller holds the device lock; do not commit here."""
    existing = db.scalar(
        select(IngestionJob).where(
            IngestionJob.document_id == document.id,
            IngestionJob.state.in_([JobStatus.QUEUED, JobStatus.RUNNING]),
        )
    )
    if existing:
        return existing
    job = IngestionJob(
        document_id=document.id,
        fingerprint=fingerprint(settings),
        collection=collection_name(settings),
    )
    db.add(job)
    return job


def discover(engine: Engine, settings: Settings) -> None:
    """Backfill manuals accepted before the job queue existed; never auto-reindex ready PDFs."""
    with Session(engine) as db:
        devices = list(
            db.scalars(
                select(Device)
                .join(Document, Device.pending_document_id == Document.id)
                .where(
                    Document.deleted_at.is_(None),
                    Document.processing_status == DocumentStatus.AWAITING_PROCESSING,
                )
                .with_for_update(of=Device, skip_locked=True)
                .limit(MAINTENANCE_BATCH_SIZE)
            )
        )
        for device in devices:
            document = (
                db.get(Document, device.pending_document_id) if device.pending_document_id else None
            )
            if document is not None:
                enqueue(db, document, settings)
        db.commit()


def claim(engine: Engine, settings: Settings) -> IngestionJob | None:
    """Commit one eligible lease and return detached metadata for the worker attempt."""
    with Session(engine, expire_on_commit=False) as db:
        now = datetime.now(UTC)
        job = db.scalar(
            select(IngestionJob)
            .where(
                or_(
                    (IngestionJob.state == JobStatus.QUEUED) & (IngestionJob.available_at <= now),
                    (IngestionJob.state == JobStatus.RUNNING)
                    & (IngestionJob.lease_expires_at <= now),
                )
            )
            .order_by(IngestionJob.available_at)
            .with_for_update(skip_locked=True)
            .limit(1)
        )
        if job is None:
            return None
        if job.attempts >= settings.ingestion_max_attempts:
            # Finalize outside this transaction with the standard device->job lock order.
            job_id, token = job.id, job.lease_token
            db.rollback()
            finish_failure(engine, job_id, token, settings, permanent=True)
            return None
        job.state = JobStatus.RUNNING
        job.attempts += 1
        job.lease_token = uuid4()
        job.lease_expires_at = now + timedelta(seconds=settings.ingestion_lease_seconds)
        db.commit()
        return job


def lock_current(
    db: Session, job_id: UUID, token: UUID | None, *, require_lease: bool = True
) -> tuple[IngestionJob, Document, Device | None] | None:
    """Lock device before job and reject superseded or expired lease tokens."""
    document_id = db.scalar(select(IngestionJob.document_id).where(IngestionJob.id == job_id))
    document = db.get(Document, document_id) if document_id else None
    if document is None:
        return None
    device = (
        db.scalar(select(Device).where(Device.id == document.device_id).with_for_update())
        if document.device_id
        else None
    )
    job = db.scalar(
        select(IngestionJob)
        .where(IngestionJob.id == job_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    document = db.get(Document, document.id, populate_existing=True)
    if (
        job is None
        or document is None
        or job.state != JobStatus.RUNNING
        or job.lease_token != token
    ):
        return None
    if require_lease and (
        job.lease_expires_at is None or job.lease_expires_at <= datetime.now(UTC)
    ):
        return None
    return job, document, device


def is_current(document: Document, device: Device | None) -> bool:
    """Check whether non-deleted metadata is still active or pending for a live device."""
    return (
        device is not None
        and document.deleted_at is None
        and document.id in {device.pending_document_id, device.active_document_id}
    )


def start_document(
    engine: Engine, job: IngestionJob, settings: Settings
) -> tuple[Document, Device] | None:
    """Commit processing state only for a current lease and matching pipeline fingerprint."""
    with Session(engine, expire_on_commit=False) as db:
        locked = lock_current(db, job.id, job.lease_token)
        if locked is None:
            return None
        current, document, device = locked
        if not is_current(document, device) or current.fingerprint != fingerprint(settings):
            current.state = JobStatus.CANCELLED
            document.vector_cleanup_pending = True
            if (
                is_current(document, device)
                and device is not None
                and document.id == device.pending_document_id
            ):
                document.processing_status = DocumentStatus.AWAITING_PROCESSING
            db.commit()
            return None
        assert device is not None
        if device.active_document_id != document.id:
            document.processing_status = DocumentStatus.PROCESSING
        document.processing_error = None
        document.vector_cleanup_pending = True
        db.commit()
        return document, device


def publish(engine: Engine, job: IngestionJob, chunks: list[DocumentChunk]) -> bool:
    """Commit passages and atomically switch the active generation under device/job locks."""
    with Session(engine) as db:
        locked = lock_current(db, job.id, job.lease_token)
        if locked is None:
            return False
        current, document, device = locked
        if not is_current(document, device):
            current.state = JobStatus.CANCELLED
            document.vector_cleanup_pending = True
            db.commit()
            return False
        assert device is not None
        old = db.get(Document, device.active_document_id) if device.active_document_id else None
        if old and old.id != document.id:
            mark_deleted(old)
        db.add_all(chunks)
        document.index_run_id = job.lease_token
        document.index_collection = job.collection
        document.pipeline_fingerprint = job.fingerprint
        document.chunk_count = len(chunks)
        document.processing_status = DocumentStatus.READY
        document.processing_error = None
        document.vector_cleanup_pending = True
        device.active_document_id = document.id
        if device.pending_document_id == document.id:
            device.pending_document_id = None
        current.state = JobStatus.SUCCEEDED
        db.commit()
        return True


def finish_failure(
    engine: Engine, job_id: UUID, token: UUID | None, settings: Settings, *, permanent: bool = False
) -> None:
    """Commit cancellation, bounded retry backoff, or final failure for the current token."""
    with Session(engine) as db:
        locked = lock_current(db, job_id, token, require_lease=False)
        if locked is None:
            return
        job, document, device = locked
        document.vector_cleanup_pending = True
        if not is_current(document, device):
            job.state = JobStatus.CANCELLED
        elif permanent or job.attempts >= settings.ingestion_max_attempts:
            assert device is not None
            job.state = JobStatus.FAILED
            if device.active_document_id != document.id:
                document.processing_status = DocumentStatus.FAILED
            document.processing_error = (
                "Manual processing failed. Retry processing or upload a different PDF."
            )
        else:
            assert device is not None
            job.state = JobStatus.QUEUED
            job.available_at = datetime.now(UTC) + timedelta(
                seconds=min(RETRY_MAX_SECONDS, RETRY_BASE_SECONDS * 2 ** (job.attempts - 1))
            )
            if device.active_document_id != document.id:
                document.processing_status = DocumentStatus.AWAITING_PROCESSING
        db.commit()
