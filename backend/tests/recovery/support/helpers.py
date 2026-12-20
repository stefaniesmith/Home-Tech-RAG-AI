"""Shared setup and polling helpers for ingestion recovery tests."""

import time
from uuid import UUID, uuid4

import httpx
from pdf_fixtures import pdf_bytes
from qdrant_client import models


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
    assert response.status_code == 201, (
        f"Creating upload URL failed: HTTP {response.status_code}: {response.text}"
    )
    ticket = response.json()
    document_id = UUID(ticket["document_id"])
    controls.configure(document_id, **rule)
    response = httpx.put(ticket["upload_url"], headers=ticket["headers"], content=data, timeout=20)
    assert response.status_code == 200, f"Manual upload failed: HTTP {response.status_code}"
    response = client.post(f"/api/documents/{document_id}/complete", headers=headers, json={})
    assert response.status_code == 200, (
        f"Completing manual upload failed: HTTP {response.status_code}: {response.text}"
    )
    return document_id


def create_device_and_submit_manual(client, controls, **rule):
    response = client.post(
        "/api/auth/register",
        json={
            "first_name": "Test",
            "last_name": "User",
            "email": f"{uuid4().hex}@example.com",
            "password": "several memorable words together",
        },
    )
    assert response.status_code == 201, (
        f"Registering test user failed: HTTP {response.status_code}: {response.text}"
    )
    headers = {"X-CSRF-Token": response.json()["csrf_token"]}
    response = client.post(
        "/api/devices",
        headers=headers,
        json={"name": "Test", "category": "Kitchen appliances", "manufacturer": "Test"},
    )
    assert response.status_code == 201, (
        f"Creating test device failed: HTTP {response.status_code}: {response.text}"
    )
    device_id = UUID(response.json()["id"])
    return device_id, upload_manual(client, controls, device_id, **rule)


class QueryEmbeddings:
    def __init__(self, dimensions):
        self.dimensions = dimensions

    def embed(self, texts):
        return [[1.0] + [0.0] * (self.dimensions - 1) for _ in texts]

    def close(self):
        pass


def point_ids_for_generation(qdrant, collection, generation):
    result, offset = qdrant.scroll(
        collection,
        scroll_filter=models.Filter(
            must=[models.FieldCondition(key="index_id", match=models.MatchValue(value=generation))]
        ),
        limit=1000,
        with_payload=False,
    )
    assert offset is None, (
        f"Expected at most 1000 points for generation {generation} in {collection}; "
        f"Qdrant returned a next-page offset: {offset}"
    )
    return {UUID(str(point.id)) for point in result}
