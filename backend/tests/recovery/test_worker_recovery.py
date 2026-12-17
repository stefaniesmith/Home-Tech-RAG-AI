"""Crash workers at confirmed boundaries and verify guarded recovery."""

import json
import os
from datetime import UTC, datetime
from uuid import UUID

import httpx
import pytest
from qdrant_client import QdrantClient, models
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from support.control import Controls
from support.docker import worker_action
from test_controls import submit, wait_until

from hometech.core.config import Settings
from hometech.db.models import Device, Document, DocumentChunk, IngestionJob
from hometech.models.auth import AuthContext
from hometech.retrieval.index import VectorIndex
from hometech.retrieval.service import search


class QueryEmbeddings:
    def __init__(self, dimensions):
        self.dimensions = dimensions

    def embed(self, texts):
        return [[1.0] + [0.0] * (self.dimensions - 1) for _ in texts]

    def close(self):
        pass


def points(qdrant, collection, generation):
    result, offset = qdrant.scroll(
        collection,
        scroll_filter=models.Filter(
            must=[models.FieldCondition(key="index_id", match=models.MatchValue(value=generation))]
        ),
        limit=1000,
        with_payload=False,
    )
    assert offset is None
    return {UUID(str(point.id)) for point in result}


@pytest.mark.parametrize("stage", ["embedding_started", "vectors_written"])
def test_crash_and_reclaim(stage):
    settings = Settings(_env_file=None)
    controls = Controls()
    engine = create_engine(settings.database_url)
    qdrant = QdrantClient(url=settings.qdrant_url)
    index = VectorIndex(settings, qdrant)
    killed = None
    document_id = None
    with httpx.Client(
        base_url=os.environ["RECOVERY_API_URL"],
        headers={"Origin": "http://localhost:5173"},
        timeout=20,
    ) as client:
        try:
            device_id, document_id = submit(client, controls, pause=[stage])
            session = client.get("/api/auth/session").json()
            auth = AuthContext(
                UUID(session["user"]["id"]),
                UUID(session["household"]["id"]),
                "test",
                session["csrf_token"],
            )
            first = wait_until(lambda: next(iter(controls.events(document_id, stage)), None))
            old_generation = first["generation"]
            peer = "worker-b" if first["worker"] == "worker-a" else "worker-a"
            wait_until(lambda: (controls.root / f"idle-{peer}.json").exists())
            with Session(engine) as db:
                job = db.get(IngestionJob, UUID(first["job_id"]))
                assert job.state == "running" and str(job.lease_token) == old_generation
                assert job.attempts == 1
                collection = job.collection
                doc = db.get(Document, document_id)
                assert (
                    doc.index_run_id is None
                    and db.get(Device, device_id).active_document_id is None
                )
                assert (
                    search(
                        db,
                        auth,
                        settings,
                        "manual",
                        QueryEmbeddings(settings.embedding_dimensions),
                        index,
                        device_id=device_id,
                    )
                    == []
                )
            old_points = points(qdrant, collection, old_generation)
            assert (len(old_points) >= 3) if stage == "vectors_written" else not old_points
            worker_action(first["worker"], "kill")
            killed = first["worker"]
            killed_at = datetime.now(UTC).isoformat()
            assert worker_action(killed, "status")["state"] == "exited"
            with Session(engine) as db:
                job = db.get(IngestionJob, UUID(first["job_id"]))
                expires = job.lease_expires_at
                assert job.state == "running" and str(job.lease_token) == old_generation

            def reclaimed():
                return next(
                    (
                        event
                        for event in controls.events(document_id, stage)
                        if event["generation"] != old_generation
                    ),
                    None,
                )

            second = wait_until(reclaimed, timeout=120)
            assert datetime.fromisoformat(second["time"]) >= expires
            assert second["worker"] == peer and second["attempt"] == 2
            assert second["paused"]
            claims = controls.events(document_id, "claimed")
            second_claim = next(
                item for item in claims if item["generation"] == second["generation"]
            )
            assert datetime.fromisoformat(second_claim["time"]) >= expires
            with Session(engine) as db:
                job = db.get(IngestionJob, UUID(first["job_id"]))
                assert job.state == "running" and str(job.lease_token) == second["generation"]
                assert job.attempts == 2
                assert db.get(Document, document_id).index_run_id is None
                assert (
                    search(
                        db,
                        auth,
                        settings,
                        "manual",
                        QueryEmbeddings(settings.embedding_dimensions),
                        index,
                        device_id=device_id,
                    )
                    == []
                )
            if stage == "vectors_written":
                assert points(qdrant, collection, old_generation) == old_points
                assert len(points(qdrant, collection, second["generation"])) >= 3
            controls.release(document_id, stage)

            def published():
                with Session(engine) as db:
                    job = db.get(IngestionJob, UUID(first["job_id"]))
                    return job.state == "succeeded"

            wait_until(published)
            with Session(engine) as db:
                job = db.get(IngestionJob, UUID(first["job_id"]))
                doc = db.get(Document, document_id)
                assert str(job.lease_token) == second["generation"] and job.attempts == 2
                assert str(doc.index_run_id) == second["generation"]
                assert db.get(Device, device_id).active_document_id == document_id
                assert db.get(Device, device_id).pending_document_id is None
                chunk_ids = set(
                    db.scalars(
                        select(DocumentChunk.id).where(
                            DocumentChunk.document_id == document_id,
                            DocumentChunk.index_id == doc.index_run_id,
                        )
                    )
                )
                assert len(chunk_ids) == doc.chunk_count and len(chunk_ids) >= 3
                assert points(qdrant, collection, second["generation"]) == chunk_ids
                passages = search(
                    db,
                    auth,
                    settings,
                    "manual",
                    QueryEmbeddings(settings.embedding_dimensions),
                    index,
                    device_id=device_id,
                )
                assert passages and {passage.chunk_id for passage in passages} <= chunk_ids
            wait_until(lambda: not points(qdrant, collection, old_generation))
            assert len(controls.events(document_id, "claimed")) == 2
            assert worker_action(killed, "status")["state"] == "exited"
            print(
                json.dumps(
                    {
                        "stage": stage,
                        "job": first["job_id"],
                        "killed_worker": killed,
                        "killed_at": killed_at,
                        "expired_at": expires.isoformat(),
                        "old_generation": old_generation,
                        "recovery_worker": peer,
                        "reclaimed_at": second_claim["time"],
                        "new_generation": second["generation"],
                    }
                )
            )
        finally:
            if document_id is not None:
                controls.release(document_id, stage)
            if killed:
                worker_action(killed, "start")
            index.close()
            engine.dispose()
