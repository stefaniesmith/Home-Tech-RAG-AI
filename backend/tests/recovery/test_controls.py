"""Exercise test controls against real worker processes and backing services."""

import json
import os
import time
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import httpx
import pytest
from pdf_fixtures import pdf_bytes
from qdrant_client import QdrantClient, models
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from support.control import Controls

from hometech.core.config import Settings
from hometech.db.models import Device, Document, DocumentChunk, IngestionJob


def test_failure_rules_are_worker_scoped_and_shared(tmp_path):
    first = Controls(str(tmp_path))
    second = Controls(str(tmp_path))
    document = str(uuid4())
    first.configure(document, worker="worker-a", failures=1)
    context = {"document_id": document, "worker": "worker-b", "generation": "one"}
    second.checkpoint(context, "embedding_started")
    assert first.events(document, "embedding_started") == []
    context["worker"] = "worker-a"
    with pytest.raises(RuntimeError, match="Injected embedding failure"):
        second.checkpoint(context, "embedding_started")
    first.checkpoint(context, "embedding_started")
    assert [
        event["injected_failure"] for event in first.events(document, "embedding_started")
    ].count(True) == 1


def wait_until(check, timeout=120):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = check()
        if result:
            return result
        time.sleep(0.25)
    raise AssertionError("Timed out waiting for recovery test condition")


def upload_manual(client, controls, device_id, **rule):
    headers = {"X-CSRF-Token": client.get("/api/auth/session").json()["csrf_token"]}
    data = pdf_bytes(pages=3)
    response = client.post(
        f"/api/devices/{device_id}/manuals/upload-url",
        headers=headers,
        json={"filename": "manual.pdf", "file_size": len(data)},
    )
    assert response.status_code == 201, response.text
    ticket = response.json()
    document_id = UUID(ticket["document_id"])
    controls.configure(document_id, **rule)
    assert (
        httpx.put(
            ticket["upload_url"], headers=ticket["headers"], content=data, timeout=20
        ).status_code
        == 200
    )
    response = client.post(f"/api/documents/{document_id}/complete", headers=headers, json={})
    assert response.status_code == 200, response.text
    return document_id


def submit(client, controls, **rule):
    response = client.post(
        "/api/auth/register",
        json={
            "first_name": "Test",
            "last_name": "User",
            "email": f"{uuid4().hex}@example.com",
            "password": "several memorable words together",
        },
    )
    assert response.status_code == 201, response.text
    headers = {"X-CSRF-Token": response.json()["csrf_token"]}
    response = client.post(
        "/api/devices",
        headers=headers,
        json={"name": "Test", "category": "Kitchen appliances", "manufacturer": "Test"},
    )
    assert response.status_code == 201, response.text
    device_id = UUID(response.json()["id"])
    return device_id, upload_manual(client, controls, device_id, **rule)


def test_barriers_and_heartbeat():
    settings = Settings(_env_file=None)
    controls = Controls()
    engine = create_engine(settings.database_url)
    qdrant = QdrantClient(url=settings.qdrant_url)
    with httpx.Client(
        base_url=os.environ["RECOVERY_API_URL"],
        headers={"Origin": "http://localhost:5173"},
        timeout=20,
    ) as client:
        device_id, document_id = submit(
            client, controls, pause=["embedding_started", "vectors_written"]
        )
        try:
            event = wait_until(
                lambda: next(iter(controls.events(document_id, "embedding_started")), None)
            )
            with Session(engine) as db:
                job = db.get(IngestionJob, UUID(event["job_id"]))
                assert job.state == "running" and str(job.lease_token) == event["generation"]
                initial_expiry = job.lease_expires_at
                assert job.attempts == 1
            # Wait beyond the original lease expiry, observing actual wall-clock expiry.
            wait_until(
                lambda: datetime.now(UTC) > initial_expiry + timedelta(seconds=2), timeout=100
            )
            with Session(engine) as db:
                job = db.get(IngestionJob, UUID(event["job_id"]))
                assert job.state == "running" and str(job.lease_token) == event["generation"]
                assert job.attempts == 1 and job.lease_expires_at > datetime.now(UTC)
            assert len(controls.events(document_id, "claimed")) == 1
            peer = "worker-b" if event["worker"] == "worker-a" else "worker-a"

            def peer_polled_after_expiry():
                path = controls.root / f"idle-{peer}.json"
                if not path.exists():
                    return False
                return datetime.fromisoformat(json.loads(path.read_text())["time"]) > initial_expiry

            wait_until(peer_polled_after_expiry, timeout=10)
            with Session(engine) as db:
                job = db.get(IngestionJob, UUID(event["job_id"]))
                assert job.state == "running"
                assert str(job.lease_token) == event["generation"]
                assert job.attempts == 1
            assert len(controls.events(document_id, "claimed")) == 1
            controls.release(document_id, "embedding_started")
            written = wait_until(
                lambda: next(iter(controls.events(document_id, "vectors_written")), None)
            )
            assert written["generation"] == event["generation"]
            with Session(engine) as db:
                job = db.get(IngestionJob, UUID(event["job_id"]))
                document = db.get(Document, document_id)
                device = db.get(Device, device_id)
                assert job.state == "running" and document.index_run_id is None
                assert device.active_document_id is None
                assert not db.scalars(
                    select(DocumentChunk.id).where(DocumentChunk.document_id == document_id)
                ).all()
                points, _ = qdrant.scroll(
                    job.collection,
                    scroll_filter=models.Filter(
                        must=[
                            models.FieldCondition(
                                key="index_id", match=models.MatchValue(value=event["generation"])
                            )
                        ]
                    ),
                    limit=100,
                    with_payload=False,
                )
                assert len(points) >= 3
            controls.release(document_id, "vectors_written")

            def succeeded():
                with Session(engine) as db:
                    return db.get(IngestionJob, UUID(event["job_id"])).state == "succeeded"

            wait_until(succeeded)
            with Session(engine) as db:
                job = db.get(IngestionJob, UUID(event["job_id"]))
                document = db.get(Document, document_id)
                assert db.get(Device, device_id).active_document_id == document_id
                assert str(job.lease_token) == event["generation"]
                assert job.attempts == 1
                assert str(document.index_run_id) == event["generation"]
            assert len(controls.events(document_id, "claimed")) == 1
        finally:
            controls.release(document_id, "embedding_started")
            controls.release(document_id, "vectors_written")
            qdrant.close()
            engine.dispose()


def test_scoped_transient_failure():
    settings = Settings(_env_file=None)
    controls = Controls()
    engine = create_engine(settings.database_url)
    try:
        with httpx.Client(
            base_url=os.environ["RECOVERY_API_URL"],
            headers={"Origin": "http://localhost:5173"},
            timeout=20,
        ) as client:
            _, document_id = submit(client, controls, failures=1)

            def queued_retry():
                with Session(engine) as db:
                    job = db.scalar(
                        select(IngestionJob).where(IngestionJob.document_id == document_id)
                    )
                    return (
                        job.available_at
                        if job and job.state == "queued" and job.attempts == 1
                        else None
                    )

            available_at = wait_until(queued_retry)

            def succeeded():
                with Session(engine) as db:
                    job = db.scalar(
                        select(IngestionJob).where(IngestionJob.document_id == document_id)
                    )
                    return job is not None and job.state == "succeeded" and job.attempts == 2

            wait_until(succeeded)
            events = controls.events(document_id, "embedding_started")
            assert len(events) == 2
            assert sum(event["injected_failure"] for event in events) == 1
            assert len({event["generation"] for event in events}) == 2
            second = next(
                event for event in controls.events(document_id, "claimed") if event["attempt"] == 2
            )
            assert datetime.fromisoformat(second["time"]) >= available_at
    finally:
        engine.dispose()
