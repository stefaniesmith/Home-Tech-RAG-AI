"""Cooperative elapsed-time failures must retain cleanup and sanitized framing."""

from contextlib import contextmanager
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI

from hometech.agent import stream
from hometech.core.config import Settings
from hometech.models.conversations import MessageRequest


@pytest.mark.parametrize(
    "failure", ["slow_event", "slow_end", "provider", "disconnect", "slow_complete", None]
)
def test_turn_failure_and_disconnect_release_owned_resources_and_lock(monkeypatch, failure):
    clock = [0.0]
    closed = []
    app = FastAPI()
    app.state.settings = Settings(_env_file=None)
    app.state.engine = object()

    @contextmanager
    def saver(*args):
        try:
            yield object()
        finally:
            closed.append("checkpointer")

    monkeypatch.setattr(stream, "checkpointer", saver)
    body = MessageRequest(message="Hello", request_id=uuid4())
    prepared = SimpleNamespace(replay=None, auth=object(), device_id=None, messages=[])

    class Graph:
        def stream(self, *args, **kwargs):
            try:
                if failure == "provider":
                    raise RuntimeError("private provider payload")
                if failure == "slow_event":
                    clock[0] = 181
                yield {"data": {"type": "delta", "text": "draft"}}
                if failure == "slow_end":
                    clock[0] = 181
            finally:
                closed.append("graph")

    @contextmanager
    def resources(*args):
        try:
            yield object(), object(), object()
        finally:
            closed.append("providers")

    monkeypatch.setattr(stream, "monotonic", lambda: clock[0])
    monkeypatch.setattr(stream, "build_graph", lambda saver: Graph())
    monkeypatch.setattr(stream, "prepare_turn", lambda *args: prepared)
    monkeypatch.setattr(stream, "chat_resources", resources)
    monkeypatch.setattr(stream, "unlock_turn", lambda *args: closed.append("lock"))
    finalized = []

    def complete(*args):
        finalized.append(True)
        if failure == "slow_complete":
            clock[0] = 181
        return {"id": "saved"}

    monkeypatch.setattr(stream, "complete_turn", complete)
    events = stream.stream_turn(app, uuid4(), body, None, (object(), 1))
    if failure == "disconnect":
        next(events)
        next(events)
        events.close()
        assert not finalized
    else:
        frames = "".join(events)
        if failure:
            assert '"type": "error"' in frames
            assert '"status": 503' in frames
            assert "private provider payload" not in frames
            assert '"type": "complete"' not in frames
            assert bool(finalized) == (failure == "slow_complete")
        else:
            assert '"type": "complete"' in frames
            assert finalized
    assert closed == ["graph", "providers", "checkpointer", "lock"]


def test_budget_expired_before_provider_construction(monkeypatch):
    app = FastAPI()
    app.state.settings = Settings(_env_file=None)
    app.state.engine = object()
    app.state.chat_checkpointer = object()
    clock = iter([0.0, 181.0])
    released = []
    monkeypatch.setattr(stream, "monotonic", lambda: next(clock))
    monkeypatch.setattr(stream, "build_graph", lambda saver: object())
    monkeypatch.setattr(stream, "prepare_turn", lambda *args: SimpleNamespace(replay=None))
    monkeypatch.setattr(stream, "unlock_turn", lambda *args: released.append(True))

    def forbidden(*args):
        pytest.fail("Expired turn constructed a provider")

    monkeypatch.setattr(stream, "chat_resources", forbidden)
    frames = "".join(
        stream.stream_turn(
            app, uuid4(), MessageRequest(message="Hi", request_id=uuid4()), None, (object(), 1)
        )
    )
    assert '"type": "error"' in frames
    assert released == [True]
