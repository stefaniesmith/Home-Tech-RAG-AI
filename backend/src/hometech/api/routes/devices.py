"""Thin HTTP adapters for authorized devices and manual capabilities."""

import logging
from uuid import UUID

from fastapi import APIRouter, Request, Response

from hometech.api.dependencies import CsrfCheck as CsrfCheck
from hometech.api.dependencies import CurrentUser, Database
from hometech.api.schemas.devices import (
    DeviceCreate,
    DeviceFields,
    DeviceView,
    DocumentView,
    UploadRequest,
)
from hometech.documents.cleanup import cleanup_documents
from hometech.models.devices import DownloadTicket, UploadPolicy, UploadTicket
from hometech.services import devices, manuals
from hometech.services.errors import ApplicationError

router = APIRouter(prefix="/api", tags=["devices and manuals"])
logger = logging.getLogger(__name__)


def cleanup(request: Request, ids: list[UUID] | None = None) -> None:
    """Attempt post-commit physical cleanup without undoing committed unavailability."""
    try:
        cleanup_documents(
            request.app.state.engine, request.app.state.settings, request.app.state.s3, ids
        )
    except Exception:
        # Availability changes were already committed. Keep cleanup retryable.
        logger.warning("Manual cleanup will need retry.")


@router.get("/manuals/upload-policy")
def upload_policy(request: Request, context: CurrentUser) -> UploadPolicy:
    """Expose configured PDF size/page limits to authenticated clients."""
    settings = request.app.state.settings
    return UploadPolicy(max_bytes=settings.max_manual_bytes, max_pages=settings.max_manual_pages)


@router.get("/devices", response_model=list[DeviceView])
def list_devices(response: Response, db: Database, context: CurrentUser) -> list[DeviceView]:
    """Return only accessible device presentations with caching disabled."""
    response.headers["Cache-Control"] = "no-store"
    return devices.list_devices(db, context)


@router.post("/devices", response_model=DeviceView, status_code=201)
def create_device(
    body: DeviceCreate, db: Database, context: CurrentUser, _: CsrfCheck
) -> DeviceView:
    """Create a shared or personal device from validated editable fields."""
    return devices.create(db, context, body)


@router.get("/devices/{device_id}", response_model=DeviceView)
def device_details(
    device_id: UUID, response: Response, db: Database, context: CurrentUser
) -> DeviceView:
    """Return an authorized device or a non-disclosing not-found response."""
    response.headers["Cache-Control"] = "no-store"
    return devices.details(db, context, device_id)


@router.patch("/devices/{device_id}", response_model=DeviceView)
def edit_device(
    device_id: UUID, body: DeviceFields, db: Database, context: CurrentUser, _: CsrfCheck
) -> DeviceView:
    """Apply validated identifying fields while rejecting ownership transfers."""
    return devices.edit(db, context, device_id, body)


@router.delete("/devices/{device_id}", status_code=204)
def delete_device(
    device_id: UUID, request: Request, db: Database, context: CurrentUser, _: CsrfCheck
) -> None:
    """Commit device/manual unavailability before attempting retryable physical cleanup."""
    cleanup(request, devices.remove(db, context, device_id))


@router.post("/devices/{device_id}/manuals/upload-url", status_code=201)
def upload_url(
    device_id: UUID,
    body: UploadRequest,
    request: Request,
    response: Response,
    db: Database,
    context: CurrentUser,
    _: CsrfCheck,
) -> UploadTicket:
    """Issue a staging upload capability only for the authorized device."""
    response.headers["Cache-Control"] = "no-store"
    return manuals.begin_upload(
        db, context, device_id, request.app.state.settings, **body.model_dump()
    )


@router.post("/documents/{document_id}/complete", response_model=DocumentView)
def complete(
    document_id: UUID, request: Request, db: Database, context: CurrentUser, _: CsrfCheck
) -> DocumentView:
    """Commit accepted-upload state before retryable obsolete-object cleanup."""
    try:
        result, obsolete = manuals.complete_upload(
            db, context, document_id, request.app.state.settings, request.app.state.s3
        )
    except ApplicationError as error:
        if error.status_code == 422:
            cleanup(request, [document_id])
        raise
    # Staging cleanup and obsolete pending replacements are retryable.
    db.commit()
    cleanup(request, [document_id, *obsolete])
    return result


@router.get("/documents/{document_id}/download-url")
def download(
    document_id: UUID, request: Request, response: Response, db: Database, context: CurrentUser
) -> DownloadTicket:
    """Issue a short-lived authorized attachment URL without caching it."""
    response.headers["Cache-Control"] = "no-store"
    return manuals.download_url(db, context, document_id, request.app.state.settings)


@router.delete("/devices/{device_id}/manual", status_code=204)
def remove_manual(
    device_id: UUID, request: Request, db: Database, context: CurrentUser, _: CsrfCheck
) -> None:
    """Commit current/pending manual tombstones before cleanup."""
    cleanup(request, manuals.remove_manual(db, context, device_id))


@router.delete("/documents/{document_id}", status_code=204)
def cancel(
    document_id: UUID, request: Request, db: Database, context: CurrentUser, _: CsrfCheck
) -> None:
    """Tombstone an abandoned upload and attempt physical cleanup after committing."""
    manuals.cancel_upload(db, context, document_id)
    cleanup(request, [document_id])
