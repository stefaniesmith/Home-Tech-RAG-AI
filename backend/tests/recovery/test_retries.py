"""Exercise retry exhaustion and safe manual replacement through real workers."""

import os
import time
from uuid import UUID

import httpx
from qdrant_client import QdrantClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from support.control import Controls
from support.helpers import (
    QueryEmbeddings,
    create_device_and_submit_manual,
    point_ids_for_generation,
    upload_manual,
    wait_until,
)

from hometech.core.config import Settings
from hometech.core.limits import RETRY_BASE_SECONDS, RETRY_MAX_SECONDS, WORKER_POLL_SECONDS
from hometech.db.models import Device, Document, DocumentChunk, IngestionJob
from hometech.models.auth import AuthContext
from hometech.retrieval.index import VectorIndex
from hometech.retrieval.service import search


def get_job(db, document_id):
    return db.scalar(
        select(IngestionJob)
        .where(IngestionJob.document_id == document_id)
        .order_by(IngestionJob.created_at.desc())
    )


def wait_for_state(engine, document_id, state):
    def reached():
        with Session(engine) as db:
            job = get_job(db, document_id)
            return job.id if job is not None and job.state == state else None

    return wait_until(reached)


def test_exhausted_retries_stop_automatically():
    settings = Settings(_env_file=None)
    controls = Controls()
    engine = create_engine(settings.database_url)
    try:
        with httpx.Client(
            base_url=os.environ["RECOVERY_API_URL"],
            headers={"Origin": "http://localhost:5173"},
            timeout=20,
        ) as client:
            device_id, document_id = create_device_and_submit_manual(
                client, controls, failures=settings.ingestion_max_attempts
            )
            job_id = wait_for_state(engine, document_id, "failed")
            # Observe longer than the next hypothetical retry delay plus worker polling.
            next_delay = min(
                RETRY_MAX_SECONDS, RETRY_BASE_SECONDS * 2 ** (settings.ingestion_max_attempts - 1)
            )
            deadline = time.monotonic() + next_delay + WORKER_POLL_SECONDS * 2
            while time.monotonic() < deadline:
                with Session(engine) as db:
                    jobs = list(
                        db.scalars(
                            select(IngestionJob).where(IngestionJob.document_id == document_id)
                        )
                    )
                    doc = db.get(Document, document_id)
                    device = db.get(Device, device_id)
                    assert len(jobs) == 1 and jobs[0].id == job_id
                    assert (
                        jobs[0].state == "failed"
                        and jobs[0].attempts == settings.ingestion_max_attempts
                    )
                    assert doc.processing_status == "failed" and doc.index_run_id is None
                    assert (
                        device.active_document_id is None
                        and device.pending_document_id == document_id
                    )
                time.sleep(0.5)
            events = controls.events(document_id, "embedding_started")
            assert len(events) == settings.ingestion_max_attempts
            assert all(event["injected_failure"] for event in events)
            assert len(controls.events(document_id, "claimed")) == settings.ingestion_max_attempts
    finally:
        engine.dispose()


def test_failed_replacement_preserves_manual_until_explicit_retry():
    settings = Settings(_env_file=None)
    controls = Controls()
    engine = create_engine(settings.database_url)
    index = VectorIndex(settings, QdrantClient(url=settings.qdrant_url))
    replacement_id = None
    try:
        with httpx.Client(
            base_url=os.environ["RECOVERY_API_URL"],
            headers={"Origin": "http://localhost:5173"},
            timeout=20,
        ) as client:
            # Publish the original manual and capture its indexed generation.
            device_id, old_id = create_device_and_submit_manual(client, controls)
            wait_for_state(engine, old_id, "succeeded")
            session = client.get("/api/auth/session").json()
            auth = AuthContext(
                UUID(session["user"]["id"]),
                UUID(session["household"]["id"]),
                "test",
                session["csrf_token"],
            )
            with Session(engine) as db:
                old = db.get(Document, old_id)
                old_generation = old.index_run_id
                collection = old.index_collection
                old_chunks = set(
                    db.scalars(
                        select(DocumentChunk.id).where(
                            DocumentChunk.document_id == old_id,
                            DocumentChunk.index_id == old_generation,
                        )
                    )
                )
                assert (
                    old_chunks
                    and point_ids_for_generation(index.client, collection, str(old_generation))
                    == old_chunks
                )

            def assert_old_available():
                with Session(engine) as db:
                    device = db.get(Device, device_id)
                    old = db.get(Document, old_id)
                    assert (
                        device.active_document_id == old_id and old.index_run_id == old_generation
                    )
                    assert old.processing_status == "ready" and old.deleted_at is None
                    if replacement_id:
                        replacement = db.get(Document, replacement_id)
                        assert replacement.index_run_id is None
                    passages = search(
                        db,
                        auth,
                        settings,
                        "manual",
                        QueryEmbeddings(settings.embedding_dimensions),
                        index,
                        device_id=device_id,
                    )
                    assert passages and {item.document_id for item in passages} == {old_id}
                    assert {item.chunk_id for item in passages} <= old_chunks
                assert (
                    point_ids_for_generation(index.client, collection, str(old_generation))
                    == old_chunks
                )

            # Exhaust replacement attempts while checking that the original stays available.
            replacement_id = upload_manual(
                client,
                controls,
                device_id,
                failures=settings.ingestion_max_attempts,
                pause=["embedding_started"],
            )
            first = wait_until(
                lambda: next(iter(controls.events(replacement_id, "embedding_started")), None)
            )
            assert first["paused"] and first["injected_failure"]
            assert_old_available()
            controls.release(replacement_id, "embedding_started")
            observed_attempts = set()

            def observe_attempts():
                for event in controls.events(replacement_id, "embedding_started"):
                    if event["attempt"] not in observed_attempts:
                        assert event["injected_failure"]
                        assert_old_available()
                        observed_attempts.add(event["attempt"])

            def replacement_failed():
                observe_attempts()
                with Session(engine) as db:
                    job = get_job(db, replacement_id)
                    return job.id if job and job.state == "failed" else None

            failed_job_id = wait_until(replacement_failed)
            # The final event can arrive between the last scan and the SQL read.
            observe_attempts()
            assert observed_attempts == set(range(1, settings.ingestion_max_attempts + 1))
            assert_old_available()
            with Session(engine) as db:
                failed_job = db.get(IngestionJob, failed_job_id)
                assert failed_job.attempts == settings.ingestion_max_attempts
                assert db.get(Document, replacement_id).processing_status == "failed"
                assert db.get(Device, device_id).pending_document_id == replacement_id
            # Retry explicitly and verify the replacement becomes active.
            controls.configure(replacement_id, failures=0)
            headers = {"X-CSRF-Token": session["csrf_token"]}
            response = client.post(
                f"/api/documents/{replacement_id}/retry", headers=headers, json={}
            )
            assert response.status_code == 200, response.text

            def new_job_succeeded():
                with Session(engine) as db:
                    jobs = list(
                        db.scalars(
                            select(IngestionJob).where(IngestionJob.document_id == replacement_id)
                        )
                    )
                    return next(
                        (
                            job.id
                            for job in jobs
                            if job.id != failed_job_id and job.state == "succeeded"
                        ),
                        None,
                    )

            new_job_id = wait_until(new_job_succeeded)
            with Session(engine) as db:
                job = db.get(IngestionJob, new_job_id)
                new = db.get(Document, replacement_id)
                device = db.get(Device, device_id)
                assert job.attempts == 1 and new.processing_status == "ready"
                assert (
                    new.index_run_id == job.lease_token
                    and device.active_document_id == replacement_id
                )
                assert device.pending_document_id is None
                chunks = set(
                    db.scalars(
                        select(DocumentChunk.id).where(
                            DocumentChunk.document_id == replacement_id,
                            DocumentChunk.index_id == new.index_run_id,
                        )
                    )
                )
                assert len(chunks) == new.chunk_count and len(chunks) >= 3
                assert (
                    point_ids_for_generation(
                        index.client, new.index_collection, str(new.index_run_id)
                    )
                    == chunks
                )
                passages = search(
                    db,
                    auth,
                    settings,
                    "manual",
                    QueryEmbeddings(settings.embedding_dimensions),
                    index,
                    device_id=device_id,
                )
                assert passages and {item.document_id for item in passages} == {replacement_id}
                assert {item.chunk_id for item in passages} <= chunks
            wait_until(
                lambda: not point_ids_for_generation(index.client, collection, str(old_generation))
            )
    finally:
        if replacement_id is not None:
            controls.release(replacement_id, "embedding_started")
        index.close()
        engine.dispose()
