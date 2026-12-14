"""Idempotent cleanup callable by the API, CLI, and future ingestion worker."""

from __future__ import annotations

from typing import TYPE_CHECKING

from hometech.core.limits import MAINTENANCE_BATCH_SIZE, UPLOAD_CLEANUP_GRACE_SECONDS

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import Engine, or_, select
from sqlalchemy.orm import Session

from hometech.core.config import Settings
from hometech.db.models import Device, Document
from hometech.db.session import create_database_engine
from hometech.models.enums import DocumentStatus
from hometech.services.devices import mark_deleted
from hometech.storage.s3 import create_s3_client

logger = logging.getLogger(__name__)


def cleanup_one(db: Session, document_id: UUID, settings: Settings, s3: S3Client) -> None:
    """Lock the device before metadata changes and commit cleanup only after successful deletion."""
    document = db.get(Document, document_id)
    if document is None:
        return
    # Lock the device first, exactly as upload completion and deletion do.
    if document.device_id:
        device = db.scalar(
            select(Device).where(Device.id == document.device_id).with_for_update(skip_locked=True)
        )
        if device is None:
            db.rollback()
            return
    document = db.get(Document, document_id, populate_existing=True)
    if document is None:
        return
    now = datetime.now(UTC)
    expired = document.upload_expires_at + timedelta(seconds=UPLOAD_CLEANUP_GRACE_SECONDS) <= now
    if (
        expired
        and document.processing_status == DocumentStatus.UPLOADING
        and document.deleted_at is None
    ):
        mark_deleted(document)
    try:
        if document.cleanup_pending:
            s3.delete_object(Bucket=settings.s3_bucket, Key=document.storage_key)
        if document.cleanup_pending or (
            document.staging_cleaned_at is None
            and (
                expired
                or document.processing_status
                in {
                    DocumentStatus.AWAITING_PROCESSING,
                    DocumentStatus.PROCESSING,
                    DocumentStatus.READY,
                }
            )
        ):
            s3.delete_object(Bucket=settings.s3_bucket, Key=document.staging_key)
            if expired:
                document.staging_cleaned_at = now
                document.cleanup_pending = False
        db.commit()
    except Exception:
        db.rollback()
        logger.warning("Document cleanup will need retry: %s", document_id)


def cleanup_documents(
    engine: Engine, settings: Settings, s3: S3Client, document_ids: list[UUID] | None = None
) -> None:
    """Process a bounded cleanup batch with independent retryable document transactions."""
    with Session(engine) as db:
        if document_ids is None:
            cutoff = datetime.now(UTC) - timedelta(seconds=UPLOAD_CLEANUP_GRACE_SECONDS)
            document_ids = list(
                db.scalars(
                    select(Document.id)
                    .where(
                        or_(
                            Document.cleanup_pending.is_(True),
                            (
                                Document.staging_cleaned_at.is_(None)
                                & (Document.upload_expires_at < cutoff)
                            ),
                        )
                    )
                    .order_by(Document.updated_at)
                    .limit(MAINTENANCE_BATCH_SIZE)
                )
            )
        for document_id in document_ids:
            cleanup_one(db, document_id, settings, s3)


if __name__ == "__main__":
    settings = Settings()
    engine = create_database_engine(settings)
    s3 = create_s3_client(settings)
    try:
        cleanup_documents(engine, settings, s3)
    finally:
        s3.close()
        engine.dispose()
