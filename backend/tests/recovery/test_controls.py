"""Exercise test controls against real worker processes and backing services."""

import json
import os
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import httpx
import pytest
from qdrant_client import QdrantClient, models
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from support.control import Controls
from support.helpers import create_device_and_submit_manual, wait_until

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
        device_id, document_id = create_device_and_submit_manual(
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
            _, document_id = create_device_and_submit_manual(client, controls, failures=1)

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
