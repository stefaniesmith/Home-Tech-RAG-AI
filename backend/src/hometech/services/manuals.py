"""Authorize PDF capabilities and atomically stage validated manual replacements."""

from __future__ import annotations

import hashlib
import logging
from contextlib import closing
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, NoReturn
from urllib.parse import quote
from uuid import UUID, uuid4

from hometech.core.limits import DOWNLOAD_URL_TTL_SECONDS

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

from botocore.exceptions import BotoCoreError, ClientError
from sqlalchemy import select
from sqlalchemy.orm import Session

from hometech.core.config import Settings
from hometech.db.models import Device, Document
from hometech.documents.validate import validate_pdf
from hometech.models.devices import DocumentView, DownloadTicket, UploadTicket
from hometech.models.enums import DocumentStatus
from hometech.repositories.resources import accessible_devices, get_device
from hometech.services.auth import AuthContext
from hometech.services.devices import document_view, mark_deleted
from hometech.services.errors import ApplicationError
from hometech.storage.s3 import create_s3_client

logger = logging.getLogger(__name__)


def get_document(db: Session, context: AuthContext, document_id: UUID) -> tuple[Document, Device]:
    """Authorize a manual and lock its device before refreshing document metadata."""
    device_id = db.scalar(
        select(Document.device_id)
        .join(Device, Device.id == Document.device_id)
        .where(
            Document.id == document_id,
            Document.deleted_at.is_(None),
            Device.id.in_(
                accessible_devices(context.user_id, context.household_id).with_only_columns(
                    Device.id
                )
            ),
        )
    )
    if device_id is None:
        raise ApplicationError(404, "Manual not found.")
    device = get_device(
        db, device_id, user_id=context.user_id, household_id=context.household_id, lock=True
    )
    document = db.get(Document, document_id, populate_existing=True)
    if document is None or document.deleted_at is not None or document.device_id != device.id:
        raise ApplicationError(404, "Manual not found.")
    return document, device


def begin_upload(
    db: Session,
    context: AuthContext,
    device_id: UUID,
    settings: Settings,
    *,
    filename: str,
    file_size: int,
) -> UploadTicket:
    """Lock the device, reject overlapping uploads, and commit a staging upload capability."""
    device = get_device(
        db, device_id, user_id=context.user_id, household_id=context.household_id, lock=True
    )
    if file_size > settings.max_manual_bytes:
        raise ApplicationError(
            422, f"Choose a PDF no larger than {settings.max_manual_bytes // (1024 * 1024)} MB."
        )
    now = datetime.now(UTC)
    existing = db.scalar(
        select(Document.id).where(
            Document.device_id == device.id,
            Document.deleted_at.is_(None),
            Document.processing_status == DocumentStatus.UPLOADING,
            Document.upload_expires_at > now,
        )
    )
    if existing:
        raise ApplicationError(
            409, "An upload is already in progress. Complete or cancel it before starting another."
        )
    document_id = uuid4()
    document = Document(
        id=document_id,
        device_id=device.id,
        filename=filename,
        file_size=file_size,
        staging_key=f"uploads/{document_id}.pdf",
        storage_key=f"manuals/{document_id}.pdf",
        upload_expires_at=now + timedelta(seconds=settings.upload_url_ttl_seconds),
    )
    with closing(create_s3_client(settings, public=True)) as client:
        url = client.generate_presigned_url(
            "put_object",
            Params={
                "Bucket": settings.s3_bucket,
                "Key": document.staging_key,
                "ContentType": "application/pdf",
                "ContentLength": file_size,
            },
            ExpiresIn=settings.upload_url_ttl_seconds,
        )
    db.add(document)
    db.commit()
    return UploadTicket(
        document_id=document.id,
        upload_url=url,
        headers={"Content-Type": "application/pdf"},
        expires_at=document.upload_expires_at,
    )


def complete_upload(
    db: Session, context: AuthContext, document_id: UUID, settings: Settings, s3: S3Client
) -> tuple[DocumentView, list[UUID]]:
    """Idempotently seal an accepted PDF and commit pending publication without replacing ready text."""
    document, device = get_document(db, context, document_id)
    if document.processing_status in {
        DocumentStatus.AWAITING_PROCESSING,
        DocumentStatus.PROCESSING,
        DocumentStatus.READY,
    } or (document.processing_status == DocumentStatus.FAILED and document.file_hash is not None):
        # A later ingestion failure must not make successful upload completion non-idempotent.
        return document_view(document), []
    if document.processing_status == DocumentStatus.FAILED:
        raise ApplicationError(
            409, "This upload failed. Choose the file again to start a new upload."
        )
    if document.upload_expires_at <= datetime.now(UTC):
        reject(db, document, "The upload expired. Choose the file again.")
    data, page_count = seal_upload(db, document, settings, s3)
    obsolete = publish_upload(db, document, device, settings, data, page_count)
    return document_view(document), obsolete


def seal_upload(
    db: Session, document: Document, settings: Settings, s3: S3Client
) -> tuple[bytes, int]:
    """Inspect staging bytes and seal exactly those bytes; rejected uploads commit failure.

    The caller retains the device lock across inspection and the final write.
    Mutable staging objects are never promoted by reference.
    """
    try:
        head = s3.head_object(Bucket=settings.s3_bucket, Key=document.staging_key)
        if (
            head["ContentLength"] != document.file_size
            or head["ContentLength"] > settings.max_manual_bytes
        ):
            reject(db, document, "The uploaded file size does not match the allowed upload.")
        response = s3.get_object(Bucket=settings.s3_bucket, Key=document.staging_key)
        with closing(response["Body"]) as body:
            data = body.read(settings.max_manual_bytes + 1)
        if len(data) != document.file_size or len(data) > settings.max_manual_bytes:
            reject(db, document, "The uploaded file size does not match the allowed upload.")
        try:
            page_count = validate_pdf(
                data,
                max_pages=settings.max_manual_pages,
                timeout=settings.pdf_validation_timeout_seconds,
            )
        except ApplicationError as error:
            reject(db, document, error.detail)
        # Never promote the mutable staging object. Save exactly the bytes inspected.
        s3.put_object(
            Bucket=settings.s3_bucket,
            Key=document.storage_key,
            Body=data,
            ContentType="application/pdf",
        )
    except (BotoCoreError, ClientError) as error:
        logger.warning("Manual storage operation failed for document %s", document.id)
        raise ApplicationError(
            503,
            "The upload could not be read from storage. Try completing it again, or cancel and retry.",
        ) from error
    return data, page_count


def publish_upload(
    db: Session,
    document: Document,
    device: Device,
    settings: Settings,
    data: bytes,
    page_count: int,
) -> list[UUID]:
    """Commit pending publication and ingestion enqueue under the existing device lock.

    Obsolete pending manuals are tombstoned; the current ready manual remains
    active until the worker atomically publishes the new generation.
    """
    old_pending = (
        db.get(Document, device.pending_document_id) if device.pending_document_id else None
    )
    if old_pending and old_pending.id != document.id:
        mark_deleted(old_pending)
    document.page_count = page_count
    document.file_hash = hashlib.sha256(data).hexdigest()
    document.processing_status = DocumentStatus.AWAITING_PROCESSING
    document.processing_error = None
    device.pending_document_id = document.id
    from hometech.ingestion.jobs import enqueue

    enqueue(db, document, settings)
    db.commit()
    return [old_pending.id] if old_pending and old_pending.id != document.id else []


def reject(db: Session, document: Document, reason: str) -> NoReturn:
    """Commit failed-upload cleanup metadata before raising a public validation error."""
    document.processing_status = DocumentStatus.FAILED
    document.processing_error = reason
    document.cleanup_pending = True
    db.commit()
    raise ApplicationError(422, reason)


def remove_manual(db: Session, context: AuthContext, device_id: UUID) -> list[UUID]:
    """Lock the device and commit tombstones for current and pending manuals."""
    device = get_device(
        db, device_id, user_id=context.user_id, household_id=context.household_id, lock=True
    )
    documents = list(
        db.scalars(
            select(Document).where(Document.device_id == device.id, Document.deleted_at.is_(None))
        )
    )
    for document in documents:
        mark_deleted(document)
    device.active_document_id = None
    device.pending_document_id = None
    db.commit()
    return [document.id for document in documents]


def cancel_upload(db: Session, context: AuthContext, document_id: UUID) -> None:
    """Commit a tombstone only for an upload outside active/pending publication."""
    document, device = get_document(db, context, document_id)
    if document.id in {device.active_document_id, device.pending_document_id}:
        raise ApplicationError(409, "Use Delete manual to remove the current manual.")
    mark_deleted(document)
    db.commit()


def download_url(
    db: Session, context: AuthContext, document_id: UUID, settings: Settings
) -> DownloadTicket:
    """Authorize current manual metadata before issuing a short-lived attachment capability."""
    document, device = get_document(db, context, document_id)
    if document.id not in {
        device.active_document_id,
        device.pending_document_id,
    } or document.processing_status not in {
        DocumentStatus.AWAITING_PROCESSING,
        DocumentStatus.PROCESSING,
        DocumentStatus.READY,
        DocumentStatus.FAILED,
    }:
        raise ApplicationError(404, "Manual not found.")
    disposition = "attachment; filename*=UTF-8''" + quote(document.filename, safe="")
    with closing(create_s3_client(settings, public=True)) as client:
        url = client.generate_presigned_url(
            "get_object",
            Params={
                "Bucket": settings.s3_bucket,
                "Key": document.storage_key,
                "ResponseContentType": "application/pdf",
                "ResponseContentDisposition": disposition,
            },
            ExpiresIn=DOWNLOAD_URL_TTL_SECONDS,
        )
    return DownloadTicket(url=url)
