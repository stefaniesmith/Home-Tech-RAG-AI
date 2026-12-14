"""Authorized device mutation and public manual/device presentation."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from hometech.db.models import Device, Document
from hometech.models.devices import DeviceCreate, DeviceFields, DeviceView, DocumentView
from hometech.models.enums import DocumentStatus, Ownership
from hometech.repositories.resources import accessible_devices, get_device
from hometech.services.auth import AuthContext


def document_view(document: Document) -> DocumentView:
    """Validate public metadata without exposing storage or ownership internals."""
    return DocumentView.model_validate(document)


def device_view(device: Device, documents: list[Document]) -> DeviceView:
    """Select active, pending, and failed-upload metadata without exposing storage keys."""
    documents = [doc for doc in documents if doc.deleted_at is None]
    by_id = {doc.id: doc for doc in documents}
    active = by_id.get(device.active_document_id) if device.active_document_id else None
    pending = by_id.get(device.pending_document_id) if device.pending_document_id else None
    current = active or pending
    threshold = max((doc.created_at for doc in (active, pending) if doc is not None), default=None)
    upload = next(
        (
            doc
            for doc in sorted(documents, key=lambda doc: doc.created_at, reverse=True)
            if doc.processing_status in {DocumentStatus.UPLOADING, DocumentStatus.FAILED}
            and (threshold is None or doc.created_at > threshold)
        ),
        None,
    )
    return DeviceView.model_validate(
        dict(
            id=device.id,
            name=device.name,
            category=device.category,
            icon=device.icon,
            manufacturer=device.manufacturer,
            model_number=device.model_number,
            notes=device.notes,
            ownership=Ownership.HOUSEHOLD if device.household_id else Ownership.PERSONAL,
            manual=document_view(current) if current else None,
            replacement=document_view(pending) if active and pending else None,
            upload=document_view(upload) if upload else None,
        )
    )


def list_devices(db: Session, context: AuthContext) -> list[DeviceView]:
    """List shared and personally owned devices with their visible manual metadata."""
    devices = list(
        db.scalars(
            accessible_devices(context.user_id, context.household_id).order_by(
                Device.created_at.desc(), Device.id
            )
        )
    )
    documents = (
        list(
            db.scalars(
                select(Document).where(
                    Document.device_id.in_([device.id for device in devices]),
                    Document.deleted_at.is_(None),
                )
            )
        )
        if devices
        else []
    )
    return [
        device_view(device, [doc for doc in documents if doc.device_id == device.id])
        for device in devices
    ]


def details(db: Session, context: AuthContext, device_id: UUID) -> DeviceView:
    """Load an authorized device and only its non-deleted manual records."""
    device = get_device(db, device_id, user_id=context.user_id, household_id=context.household_id)
    documents = list(
        db.scalars(
            select(Document).where(Document.device_id == device.id, Document.deleted_at.is_(None))
        )
    )
    return device_view(device, documents)


def create(db: Session, context: AuthContext, values: DeviceCreate) -> DeviceView:
    """Commit a device with exactly one owner and return its authorized presentation."""
    ownership = values.ownership
    device = Device(
        **values.model_dump(mode="json", exclude={"ownership"}),
        household_id=context.household_id if ownership == Ownership.HOUSEHOLD else None,
        owner_user_id=context.user_id if ownership == Ownership.PERSONAL else None,
    )
    db.add(device)
    db.commit()
    return details(db, context, device.id)


def edit(db: Session, context: AuthContext, device_id: UUID, values: DeviceFields) -> DeviceView:
    """Lock and commit editable fields without permitting ownership changes."""
    device = get_device(
        db, device_id, user_id=context.user_id, household_id=context.household_id, lock=True
    )
    for name, value in values.model_dump(mode="json").items():
        setattr(device, name, value)
    db.commit()
    return details(db, context, device.id)


def mark_deleted(document: Document) -> None:
    """Stage a tombstone and cleanup flags; the caller owns the commit."""
    document.deleted_at = datetime.now(UTC)
    document.cleanup_pending = True
    document.vector_cleanup_pending = True


def remove(db: Session, context: AuthContext, device_id: UUID) -> list[UUID]:
    """Tombstone manuals and commit device deletion while preserving conversation history."""
    device = get_device(
        db, device_id, user_id=context.user_id, household_id=context.household_id, lock=True
    )
    documents = list(db.scalars(select(Document).where(Document.device_id == device.id)))
    for document in documents:
        mark_deleted(document)
    db.delete(device)
    db.commit()
    return [document.id for document in documents]
