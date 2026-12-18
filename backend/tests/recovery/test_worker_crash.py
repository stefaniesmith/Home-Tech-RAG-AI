"""End-to-end smoke test for the isolated recovery environment."""

import hashlib
import os
import time
from uuid import UUID

import boto3
import httpx
from pdf_fixtures import pdf_bytes
from qdrant_client import QdrantClient, models
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from hometech.core.config import Settings
from hometech.db.models import Device, Document, DocumentChunk, IngestionJob


def test_upload_and_publish():
    settings = Settings(_env_file=None)
    data = pdf_bytes(pages=3)
    client = httpx.Client(
        base_url=os.environ["RECOVERY_API_URL"],
        headers={"Origin": "http://localhost:5173"},
        timeout=20,
    )
    engine = create_engine(settings.database_url)
    qdrant = QdrantClient(url=settings.qdrant_url)
    s3 = boto3.client(
        "s3",
        endpoint_url=settings.s3_endpoint_url,
        aws_access_key_id=settings.s3_access_key,
        aws_secret_access_key=settings.s3_secret_key.get_secret_value(),
        region_name=settings.s3_region,
    )
    try:
        response = client.post(
            "/api/auth/register",
            json={
                "first_name": "Test",
                "last_name": "User",
                "email": "recovery@example.com",
                "password": "several memorable words together",
            },
        )
        assert response.status_code == 201, response.text
        csrf = {"X-CSRF-Token": response.json()["csrf_token"]}
        response = client.post(
            "/api/devices",
            headers=csrf,
            json={"name": "Test device", "category": "Kitchen appliances", "manufacturer": "Test"},
        )
        assert response.status_code == 201, response.text
        device_id = UUID(response.json()["id"])
        response = client.post(
            f"/api/devices/{device_id}/manuals/upload-url",
            headers=csrf,
            json={"filename": "manual.pdf", "file_size": len(data)},
        )
        assert response.status_code == 201, response.text
        ticket = response.json()
        response = httpx.put(
            ticket["upload_url"], headers=ticket["headers"], content=data, timeout=20
        )
        assert response.status_code == 200
        document_id = UUID(ticket["document_id"])
        response = client.post(f"/api/documents/{document_id}/complete", headers=csrf, json={})
        assert response.status_code == 200, response.text
        deadline = time.monotonic() + 120
        while True:
            with Session(engine) as db:
                job = db.scalar(select(IngestionJob).where(IngestionJob.document_id == document_id))
                assert job is not None
                state = job.state
                if state == "succeeded":
                    document = db.get(Document, document_id)
                    device = db.get(Device, device_id)
                    assert document is not None and device is not None
                    assert device.active_document_id == document_id
                    assert device.pending_document_id is None
                    assert document.processing_status == "ready"
                    assert document.index_run_id == job.lease_token
                    ids = set(
                        db.scalars(
                            select(DocumentChunk.id).where(
                                DocumentChunk.document_id == document_id,
                                DocumentChunk.index_id == document.index_run_id,
                            )
                        )
                    )
                    assert len(ids) == document.chunk_count and len(ids) >= 3
                    points, _ = qdrant.scroll(
                        document.index_collection,
                        scroll_filter=models.Filter(
                            must=[
                                models.FieldCondition(
                                    key="index_id",
                                    match=models.MatchValue(value=str(document.index_run_id)),
                                )
                            ]
                        ),
                        limit=1000,
                        with_payload=False,
                    )
                    assert {UUID(str(point.id)) for point in points} == ids
                    assert document.file_hash == hashlib.sha256(data).hexdigest()
                    body = s3.get_object(Bucket=settings.s3_bucket, Key=document.storage_key)[
                        "Body"
                    ]
                    assert hashlib.sha256(body.read()).hexdigest() == document.file_hash
                    body.close()
                    break
                assert state not in {"failed", "cancelled"}, f"Job ended in {state}"
            assert time.monotonic() < deadline, f"Timed out waiting for ingestion; state={state}"
            time.sleep(1)
    finally:
        client.close()
        qdrant.close()
        s3.close()
        engine.dispose()
