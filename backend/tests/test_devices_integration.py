import io
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Event
from urllib.parse import urlparse
from uuid import UUID

import pytest
from botocore.exceptions import ClientError
from pdf_fixtures import pdf_bytes
from sqlalchemy.orm import Session
from test_auth_integration import invitation, register

from hometech.db.models import Conversation, Device, Document
from hometech.documents.cleanup import cleanup_documents
from hometech.documents.validate import validate_pdf
from hometech.services.errors import ApplicationError


class Storage:
    def __init__(self):
        self.files = {}
        self.fail_delete = False

    def head_object(self, *, Key, **kwargs):
        if Key not in self.files:
            raise ClientError({"Error": {"Code": "404"}}, "HeadObject")
        return {"ContentLength": len(self.files[Key])}

    def get_object(self, *, Key, **kwargs):
        return {"Body": io.BytesIO(self.files[Key])}

    def put_object(self, *, Key, Body, **kwargs):
        self.files[Key] = bytes(Body)

    def delete_object(self, *, Key, **kwargs):
        if self.fail_delete:
            raise RuntimeError("storage offline")
        self.files.pop(Key, None)

    def close(self):
        pass


@pytest.fixture
def storage(client):
    client.app.state.s3.close()
    client.app.state.s3 = Storage()
    return client.app.state.s3


def headers(client):
    return {"X-CSRF-Token": client.get("/api/auth/session").json()["csrf_token"]}


def create(client, **extra):
    response = client.post(
        "/api/devices",
        headers=headers(client),
        json={
            "name": "Dishwasher",
            "category": "Kitchen appliances",
            "manufacturer": "Maker",
            **extra,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def begin(client, device, data, filename="manual.pdf"):
    response = client.post(
        f"/api/devices/{device['id']}/manuals/upload-url",
        headers=headers(client),
        json={"filename": filename, "file_size": len(data)},
    )
    assert response.status_code == 201, response.text
    return response.json()


def upload(client, storage, device, data=None):
    data = data if data is not None else pdf_bytes()
    ticket = begin(client, device, data)
    key = urlparse(ticket["upload_url"]).path.split("/", 2)[2]
    storage.files[key] = data
    result = client.post(
        f"/api/documents/{ticket['document_id']}/complete", headers=headers(client), json={}
    )
    return ticket, result


def test_device_crud_defaults_and_immutable_ownership(client):
    register(client)
    assert client.get("/api/devices").json() == []
    device = create(client)
    assert device["ownership"] == "household" and device["manual"] is None
    fields = {
        "name": "Changed",
        "manufacturer": "Maker",
        "category": "Other",
        "notes": "Keep this note",
    }
    assert (
        client.patch(
            f"/api/devices/{device['id']}",
            headers=headers(client),
            json={**fields, "ownership": "personal"},
        ).status_code
        == 422
    )
    changed = client.patch(f"/api/devices/{device['id']}", headers=headers(client), json=fields)
    assert changed.status_code == 200 and changed.json()["name"] == "Changed"
    assert (
        client.post(
            "/api/devices", headers=headers(client), json={**fields, "owner_user_id": device["id"]}
        ).status_code
        == 422
    )
    assert client.delete(f"/api/devices/{device['id']}", headers=headers(client)).status_code == 204
    assert client.get(f"/api/devices/{device['id']}").status_code == 404


def test_device_and_document_authorization(client, storage):
    alice = register(client).json()
    token = invitation(client)
    shared = create(client)
    personal = create(client, ownership="personal")
    shared_ticket, result = upload(client, storage, shared)
    assert result.status_code == 200
    private_ticket, result = upload(client, storage, personal)
    assert result.status_code == 200
    register(client, "bob@example.com", invitation_token=token)
    assert {row["id"] for row in client.get("/api/devices").json()} == {shared["id"]}
    assert (
        client.get(f"/api/documents/{shared_ticket['document_id']}/download-url").status_code == 200
    )
    assert client.get(f"/api/devices/{personal['id']}").status_code == 404
    assert (
        client.get(f"/api/documents/{private_ticket['document_id']}/download-url").status_code
        == 404
    )
    assert (
        client.post(
            f"/api/documents/{private_ticket['document_id']}/complete",
            headers=headers(client),
            json={},
        ).status_code
        == 404
    )
    register(client, "outsider@example.com")
    assert client.get("/api/devices").json() == []
    assert client.get(f"/api/devices/{shared['id']}").status_code == 404
    assert (
        client.delete(f"/api/devices/{shared['id']}/manual", headers=headers(client)).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/devices/{shared['id']}/manuals/upload-url",
            headers=headers(client),
            json={"filename": "x.pdf", "file_size": 500},
        ).status_code
        == 404
    )
    assert alice["household"]["id"] != client.get("/api/auth/session").json()["household"]["id"]


def test_upload_seals_validated_bytes_and_completion_is_idempotent(client, storage, app_db):
    register(client)
    device = create(client)
    original = pdf_bytes()
    ticket, result = upload(client, storage, device, original)
    assert result.status_code == 200, result.text
    assert result.json()["processing_status"] == "awaiting_processing"
    assert result.json()["page_count"] == 1
    with Session(app_db[1]) as db:
        document = db.get(Document, UUID(ticket["document_id"]))
        key, staging = document.storage_key, document.staging_key
        assert document.file_hash and storage.files[key] == original
        assert db.get(Device, UUID(device["id"])).active_document_id is None
    # A replayed PUT can change only staging, not the accepted manual.
    storage.files[staging] = b"not the checked bytes"
    again = client.post(
        f"/api/documents/{ticket['document_id']}/complete", headers=headers(client), json={}
    )
    assert again.status_code == 200 and storage.files[key] == original
    view = client.get(f"/api/devices/{device['id']}").json()
    assert view["manual"]["id"] == ticket["document_id"]
    download = client.get(f"/api/documents/{ticket['document_id']}/download-url")
    assert "/manuals/" in download.json()["url"] and "attachment" in download.json()["url"]


def test_replacement_failure_preserves_manual_and_valid_replacement_cleans_old(
    client, storage, app_db
):
    register(client)
    device = create(client)
    first, result = upload(client, storage, device)
    assert result.status_code == 200
    invalid, result = upload(client, storage, device, b"this is not a PDF")
    assert result.status_code == 422
    assert client.get(f"/api/devices/{device['id']}").json()["manual"]["id"] == first["document_id"]
    second, result = upload(client, storage, device, pdf_bytes("Replacement manual instructions."))
    assert result.status_code == 200
    view = client.get(f"/api/devices/{device['id']}").json()
    assert view["manual"]["id"] == second["document_id"] and view["upload"] is None
    assert client.get(f"/api/documents/{first['document_id']}/download-url").status_code == 404
    with Session(app_db[1]) as db:
        old = db.get(Document, UUID(first["document_id"]))
        assert old.deleted_at and old.storage_key not in storage.files


def test_ready_manual_stays_active_while_replacement_awaits_ingestion(client, storage, app_db):
    register(client)
    device = create(client)
    first, result = upload(client, storage, device)
    with Session(app_db[1]) as db:
        old = db.get(Document, UUID(first["document_id"]))
        old.processing_status = "ready"
        row = db.get(Device, UUID(device["id"]))
        row.active_document_id = old.id
        row.pending_document_id = None
        db.commit()
    second, result = upload(client, storage, device)
    view = client.get(f"/api/devices/{device['id']}").json()
    assert view["manual"]["id"] == first["document_id"]
    assert view["replacement"]["id"] == second["document_id"]


@pytest.mark.parametrize("content", [b"not PDF", pdf_bytes(""), pdf_bytes(encrypted=True)])
def test_invalid_image_only_and_encrypted_pdfs_fail(client, storage, content):
    register(client)
    device = create(client)
    _, result = upload(client, storage, device, content)
    assert result.status_code == 422
    view = client.get(f"/api/devices/{device['id']}").json()
    assert view["manual"] is None and view["upload"]["processing_status"] == "failed"


def test_size_page_limits_and_missing_object(client, storage):
    register(client)
    device = create(client)
    limit = client.app.state.settings.max_manual_bytes
    assert (
        client.post(
            f"/api/devices/{device['id']}/manuals/upload-url",
            headers=headers(client),
            json={"filename": "x.pdf", "file_size": limit + 1},
        ).status_code
        == 422
    )
    ticket = begin(client, device, b"small")
    assert (
        client.post(
            f"/api/documents/{ticket['document_id']}/complete", headers=headers(client), json={}
        ).status_code
        == 503
    )
    storage.files[urlparse(ticket["upload_url"]).path.split("/", 2)[2]] = b"different size"
    assert (
        client.post(
            f"/api/documents/{ticket['document_id']}/complete", headers=headers(client), json={}
        ).status_code
        == 422
    )
    client.app.state.settings.max_manual_pages = 1
    _, response = upload(client, storage, device, pdf_bytes(pages=2))
    assert response.status_code == 422


def test_manual_delete_and_storage_failure_are_retryable(client, storage, app_db):
    register(client)
    device = create(client)
    ticket, _ = upload(client, storage, device)
    storage.fail_delete = True
    assert (
        client.delete(f"/api/devices/{device['id']}/manual", headers=headers(client)).status_code
        == 204
    )
    assert client.get(f"/api/devices/{device['id']}").json()["manual"] is None
    assert client.get(f"/api/documents/{ticket['document_id']}/download-url").status_code == 404
    with Session(app_db[1]) as db:
        document = db.get(Document, UUID(ticket["document_id"]))
        key = document.storage_key
        assert document.cleanup_pending and key in storage.files
        document.upload_expires_at = datetime.now(UTC) - timedelta(minutes=2)
        db.commit()
    storage.fail_delete = False
    for _ in range(2):
        cleanup_documents(app_db[1], client.app.state.settings, storage)
    with Session(app_db[1]) as db:
        assert db.get(Document, UUID(ticket["document_id"])).cleanup_pending is False
    assert key not in storage.files


def test_delete_device_preserves_conversations_and_cannot_complete_old_upload(
    client, storage, app_db
):
    user = register(client).json()
    device = create(client)
    ticket = begin(client, device, pdf_bytes())
    with Session(app_db[1]) as db:
        chat = Conversation(
            title="History", user_id=UUID(user["user"]["id"]), device_id=UUID(device["id"])
        )
        db.add(chat)
        db.commit()
        chat_id = chat.id
    assert client.delete(f"/api/devices/{device['id']}", headers=headers(client)).status_code == 204
    assert (
        client.post(
            f"/api/documents/{ticket['document_id']}/complete", headers=headers(client), json={}
        ).status_code
        == 404
    )
    with Session(app_db[1]) as db:
        assert db.get(Conversation, chat_id).device_id is None
        assert db.get(Document, UUID(ticket["document_id"])).device_id is None


def test_cancel_expiry_and_abandoned_cleanup(client, storage, app_db):
    register(client)
    device = create(client)
    ticket = begin(client, device, pdf_bytes())
    assert (
        client.post(
            f"/api/devices/{device['id']}/manuals/upload-url",
            headers=headers(client),
            json={"filename": "other.pdf", "file_size": 50},
        ).status_code
        == 409
    )
    assert (
        client.delete(
            f"/api/documents/{ticket['document_id']}", headers=headers(client)
        ).status_code
        == 204
    )
    # Replay after cancellation cannot activate a document; cleanup waits out URL expiry.
    staging = urlparse(ticket["upload_url"]).path.split("/", 2)[2]
    storage.files[staging] = b"replayed"
    with Session(app_db[1]) as db:
        doc = db.get(Document, UUID(ticket["document_id"]))
        doc.upload_expires_at = datetime.now(UTC) - timedelta(minutes=2)
        db.commit()
    cleanup_documents(app_db[1], client.app.state.settings, storage)
    assert staging not in storage.files
    next_ticket = begin(client, device, pdf_bytes())
    with Session(app_db[1]) as db:
        db.get(Document, UUID(next_ticket["document_id"])).upload_expires_at = datetime.now(
            UTC
        ) - timedelta(minutes=2)
        db.commit()
    assert (
        client.post(
            f"/api/documents/{next_ticket['document_id']}/complete",
            headers=headers(client),
            json={},
        ).status_code
        == 422
    )


def test_delete_racing_completion_cannot_resurrect_manual(client, storage):
    register(client)
    device = create(client)
    content = pdf_bytes()
    ticket = begin(client, device, content)
    storage.files[urlparse(ticket["upload_url"]).path.split("/", 2)[2]] = content
    entered, release = Event(), Event()

    class GatedBody(io.BytesIO):
        def read(self, size=-1):
            entered.set()
            assert release.wait(10)
            return super().read(size)

    original_get = storage.get_object
    storage.get_object = lambda **kwargs: {"Body": GatedBody(content)}
    auth = headers(client)
    with ThreadPoolExecutor(max_workers=2) as pool:
        completing = pool.submit(
            client.post, f"/api/documents/{ticket['document_id']}/complete", headers=auth, json={}
        )
        assert entered.wait(10)
        deleting = pool.submit(client.delete, f"/api/devices/{device['id']}/manual", headers=auth)
        release.set()
        assert completing.result().status_code == 200
        assert deleting.result().status_code == 204
    storage.get_object = original_get
    assert client.get(f"/api/devices/{device['id']}").json()["manual"] is None
    assert not any(key.startswith("manuals/") for key in storage.files)


def test_pdf_validation_timeout_is_a_readable_error(monkeypatch):
    import subprocess

    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("PDF inspection", 1)

    monkeypatch.setattr(subprocess, "run", timeout)
    with pytest.raises(ApplicationError, match="too long"):
        validate_pdf(pdf_bytes(), max_pages=500, timeout=1)


@pytest.mark.parametrize("icon", ["refrigerator", "robot-vacuum", "blender", "printer"])
def test_device_icon_persistence_validation_and_automatic_reset(client, icon):
    register(client)
    automatic = create(client)
    assert automatic["icon"] is None
    device = create(client, icon=icon)
    assert client.get(f"/api/devices/{device['id']}").json()["icon"] == icon
    assert (
        next(row for row in client.get("/api/devices").json() if row["id"] == device["id"])["icon"]
        == icon
    )
    fields = {
        "name": "Fridge",
        "category": "Kitchen appliances",
        "manufacturer": "Maker",
        "icon": "router",
    }
    response = client.patch(f"/api/devices/{device['id']}", headers=headers(client), json=fields)
    assert response.status_code == 200
    assert response.json()["icon"] == "router"
    for invalid in ["unknown", "<svg>", "https://example.com/icon.svg"]:
        response = client.patch(
            f"/api/devices/{device['id']}",
            headers=headers(client),
            json={**fields, "icon": invalid},
        )
        assert response.status_code == 422
    assert client.get(f"/api/devices/{device['id']}").json()["icon"] == "router"
    response = client.patch(
        f"/api/devices/{device['id']}", headers=headers(client), json={**fields, "icon": None}
    )
    assert response.status_code == 200
    assert response.json()["icon"] is None
