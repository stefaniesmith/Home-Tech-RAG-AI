"""Offline tracing contracts and optional synthetic collector smoke evidence."""

import json
import os
from contextlib import nullcontext
from types import SimpleNamespace as NS
from uuid import uuid4

import pytest
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from hometech.core import tracing as t
from hometech.core.config import Settings


@pytest.fixture
def spans(monkeypatch):
    exporter = InMemorySpanExporter()
    provider = TracerProvider(
        resource=Resource.create(
            {
                "openinference.project.name": "home-tech-batch6-smoke",
            }
        ),
        shutdown_on_exit=False,
    )
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    if endpoint := os.environ.get("HOMETECH_SMOKE_COLLECTOR"):
        provider.add_span_processor(
            SimpleSpanProcessor(OTLPSpanExporter(endpoint=endpoint, timeout=1))
        )
    monkeypatch.setattr(t, "_provider", provider)
    yield exporter
    provider.shutdown()


@pytest.mark.parametrize(
    "failure", ["slow_event", "slow_end", "provider", "disconnect", "slow_complete", None]
)
def test_actual_stream_cleanup_and_privacy(monkeypatch, spans, failure):
    from test_turn_budget import test_turn_failure_and_disconnect_release_owned_resources_and_lock

    test_turn_failure_and_disconnect_release_owned_resources_and_lock(monkeypatch, failure)
    result = spans.get_finished_spans()
    root = next(s for s in result if s.name == "turn")
    graph = next(s for s in result if s.name == "graph")
    assert graph.parent.span_id == root.context.span_id
    assert root.status.is_ok == (failure is None)
    dumped = str([(s.attributes, s.events, s.status.description) for s in result])
    assert "private provider payload" not in dumped
    assert "draft" not in dumped
    assert root.attributes["replay"] is False


def test_disabled_repeat_initialization(monkeypatch):
    monkeypatch.setattr(t, "_provider", None)
    monkeypatch.setattr(t, "_users", 0)

    def forbidden(*args, **kwargs):
        pytest.fail("disabled mode allocated exporter")

    monkeypatch.setattr(t, "register", forbidden)
    close = t.initialize(Settings(_env_file=None))
    close()
    close()
    assert t._provider is None


def test_enabled_lifecycle(monkeypatch):
    monkeypatch.setattr(t, "_provider", None)
    monkeypatch.setattr(t, "_users", 0)
    provider = TracerProvider(shutdown_on_exit=False)
    calls = []

    def fake_register(**kwargs):
        calls.append(kwargs)
        return provider

    monkeypatch.setattr(t, "register", fake_register)
    settings = Settings(_env_file=None, tracing_enabled=True)
    close1, close2 = t.initialize(settings), t.initialize(settings)
    original = t._provider
    close1()
    close1()
    assert t._provider is original
    close2()
    assert t._provider is None
    assert t._users == 0
    assert len(calls) == 1
    assert calls[0]["auto_instrument"] is True
    assert calls[0]["batch"] is True
    assert calls[0]["endpoint"] == settings.tracing_endpoint
    assert calls[0]["project_name"] == settings.tracing_project


def test_suppression_and_logging_failure(monkeypatch, spans):
    @t.observed("fake")
    def fake(prompt, token):
        t.fields(result_count=2, prompt=prompt)
        raise ValueError(token)

    monkeypatch.setattr(
        t.logger, "info", lambda *args: (_ for _ in ()).throw(RuntimeError("handler"))
    )
    with pytest.raises(ValueError):
        fake("PRIVATE PROMPT", "PRIVATE TOKEN")
    span = spans.get_finished_spans()[0]
    assert dict(span.attributes) == {"openinference.span.kind": "CHAIN", "result_count": 2}
    assert not span.events
    assert span.status.description is None


def test_unavailable_collector(monkeypatch):
    monkeypatch.setattr(t, "_provider", None)
    monkeypatch.setattr(t, "_users", 0)
    close = t.initialize(
        Settings(
            _env_file=None, tracing_enabled=True, tracing_endpoint="http://127.0.0.1:1/v1/traces"
        )
    )
    with t.operation("collector.unavailable"):
        pass
    close()
    assert t._provider is None


def test_synthetic_failed_job(monkeypatch, spans, caplog):
    from hometech.ingestion import worker

    job = NS(id=uuid4(), lease_token=uuid4(), document_id=uuid4(), attempts=2)
    monkeypatch.setattr(worker.jobs, "claim", lambda *a: job)
    monkeypatch.setattr(worker, "heartbeat", lambda *a: nullcontext())

    def fail(*args):
        with t.operation("synthetic.extraction"):
            raise ValueError("PRIVATE MANUAL")

    monkeypatch.setattr(worker.jobs, "start_document", fail)
    finished = []
    monkeypatch.setattr(worker.jobs, "finish_failure", lambda *a, **kw: finished.append(True))
    monkeypatch.setattr(
        worker, "Session", lambda *a: nullcontext(NS(execute=lambda *a: None, commit=lambda: None))
    )
    with caplog.at_level("INFO", logger="hometech.diagnostics"):
        assert worker.process_one(object(), Settings(_env_file=None), object(), object(), object())
    assert finished
    result = spans.get_finished_spans()
    child, root = result
    assert child.parent.span_id == root.context.span_id
    assert root.attributes["attempt"] == 2
    assert root.attributes["generation_id"] == str(job.lease_token)
    assert not root.status.is_ok
    assert "PRIVATE MANUAL" not in caplog.text
    records = [json.loads(r.message) for r in caplog.records if r.name == "hometech.diagnostics"]
    assert any(r.get("job_id") == str(job.id) for r in records)


def test_real_graph_and_sdk_with_fake_transport(monkeypatch, spans):
    from langgraph.checkpoint.memory import InMemorySaver

    from hometech.agent import finalization, graph, model
    from hometech.agent.context import ToolContext
    from hometech.agent.replies import Reply

    class Stream:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def __iter__(self):
            return iter([])

        def get_final_completion(self):
            return NS(
                usage=NS(prompt_tokens=12, completion_tokens=3, prompt_tokens_details=None),
                choices=[
                    NS(
                        message=NS(
                            tool_calls=None, refusal=None, parsed=Reply(kind="social", text="Hello")
                        )
                    )
                ],
            )

    monkeypatch.setattr(
        model, "OpenAI", lambda **kw: NS(chat=NS(completions=NS(stream=lambda **kw: Stream())))
    )
    monkeypatch.setattr(finalization, "Session", lambda *a: nullcontext(object()))
    monkeypatch.setattr(finalization, "available_sources", lambda *a: {})
    settings = Settings(_env_file=None, openai_api_key="PRIVATE KEY")
    provider = model.ChatModel(settings)
    runtime = ToolContext(object(), object(), settings, None, object(), object(), provider)
    state = {
        "messages": [{"role": "user", "content": "PRIVATE PROMPT"}],
        "turn_id": str(uuid4()),
        "sources": {},
        "rounds": 0,
        "answer": None,
    }
    with t.operation("synthetic.turn"):
        result = graph.build_graph(InMemorySaver()).invoke(
            state, {"configurable": {"thread_id": str(uuid4())}}, context=runtime
        )
    assert result["answer"]["content"] == "Hello"
    by_name = {s.name: s for s in spans.get_finished_spans()}
    assert by_name["sdk.chat"].parent.span_id == by_name["graph.assistant"].context.span_id
    assert by_name["sdk.chat"].attributes["input_tokens"] == 12
    assert by_name["finalization"].parent.span_id == by_name["synthetic.turn"].context.span_id
    dump = str([(s.attributes, s.events) for s in by_name.values()])
    assert "PRIVATE" not in dump


def test_completed_replay_has_no_model_span(monkeypatch, spans):
    from fastapi import FastAPI

    from hometech.agent import stream
    from hometech.models.conversations import MessageRequest

    app = FastAPI()
    app.state.settings = Settings(_env_file=None)
    app.state.engine = object()
    app.state.chat_checkpointer = object()
    monkeypatch.setattr(stream, "build_graph", lambda *a: object())
    monkeypatch.setattr(stream, "prepare_turn", lambda *a: NS(replay={"id": "saved"}))
    monkeypatch.setattr(stream, "unlock_turn", lambda *a: None)
    monkeypatch.setattr(
        stream, "chat_resources", lambda *a: pytest.fail("replay constructed provider")
    )
    frames = "".join(
        stream.stream_turn(
            app,
            uuid4(),
            MessageRequest(message="PRIVATE", request_id=uuid4()),
            "SECRET COOKIE",
            (object(), 1),
        )
    )
    assert "complete" in frames
    result = spans.get_finished_spans()
    assert [s.name for s in result] == ["turn"]
    assert result[0].attributes["replay"] is True


def test_automatic_graph_instrumentation(monkeypatch):
    from langgraph.graph import END, START, StateGraph
    from typing_extensions import TypedDict

    class State(TypedDict):
        message: str

    exporter = InMemorySpanExporter()
    real_register = t.register

    def register_for_test(**kwargs):
        provider = real_register(**kwargs)
        provider.add_span_processor(SimpleSpanProcessor(exporter))
        return provider

    monkeypatch.setattr(t, "register", register_for_test)
    close = t.initialize(Settings(_env_file=None, tracing_enabled=True))
    try:
        graph = StateGraph(State)
        graph.add_node("reply", lambda state: {"message": state["message"]})
        graph.add_edge(START, "reply")
        graph.add_edge("reply", END)
        with t.operation("manual.root"):
            assert graph.compile().invoke({"message": "synthetic input"}) == {
                "message": "synthetic input"
            }
        t._provider.force_flush()
        spans = exporter.get_finished_spans()
        assert any("synthetic input" in str(span.attributes) for span in spans)
        root = next(span for span in spans if span.name == "manual.root")
        assert any(span.parent and span.parent.span_id == root.context.span_id for span in spans)
    finally:
        close()
