"""Owned resource cleanup must survive partial setup without contacting providers."""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI

from hometech.agent import stream
from hometech.agent.tools import register_passages
from hometech.core.config import Settings
from hometech.models.retrieval import RetrievedPassage


@pytest.mark.parametrize("failed", ["ChatModel", "OpenAIEmbedder", "VectorIndex", None])
def test_owned_chat_resources_close_on_partial_construction_and_normal_exit(monkeypatch, failed):
    created = []
    closed = []

    def factory(name):
        def construct(_settings):
            if name == failed:
                raise RuntimeError("Synthetic constructor failure")
            created.append(name)
            return SimpleNamespace(close=lambda: closed.append(name))

        return construct

    for name in ["ChatModel", "OpenAIEmbedder", "VectorIndex"]:
        monkeypatch.setattr(stream, name, factory(name))
    if failed:
        with pytest.raises(RuntimeError, match="Synthetic constructor failure"):
            with stream.chat_resources(FastAPI(), Settings(_env_file=None)):
                pytest.fail("A failed constructor must not yield resources")
    else:
        with stream.chat_resources(FastAPI(), Settings(_env_file=None)):
            assert closed == []
    assert closed == list(reversed(created))


def test_borrowed_chat_resources_are_not_closed_or_reconstructed(monkeypatch):
    app = FastAPI()
    closed = []
    supplied = tuple(SimpleNamespace(close=lambda: closed.append(True)) for _ in range(3))
    app.state.chat_resources = supplied

    def forbidden(_settings):
        raise AssertionError("Borrowed resources must not construct real providers")

    for name in ["ChatModel", "OpenAIEmbedder", "VectorIndex"]:
        monkeypatch.setattr(stream, name, forbidden)
    with stream.chat_resources(app, Settings(_env_file=None)) as resources:
        assert resources is supplied
    assert closed == []


def test_repeated_retrieval_reuses_source_labels_without_retaining_passage_text():
    passage = RetrievedPassage(
        chunk_id=uuid4(),
        document_id=uuid4(),
        device_id=uuid4(),
        device_name="TV",
        filename="manual.pdf",
        page_number=22,
        section=None,
        text="Private reference",
        score=0.8,
    )
    sources = {}
    first = register_passages([passage], sources)
    second = register_passages([passage], sources)
    assert first[0].source_id == second[0].source_id == "S1"
    assert len(sources) == 1
    assert "text" not in sources["S1"] and "score" not in sources["S1"]
