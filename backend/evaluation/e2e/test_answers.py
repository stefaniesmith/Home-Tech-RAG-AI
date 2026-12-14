"""Evaluate final conversation responses against existing manual scenarios."""

import json
from pathlib import Path
from time import perf_counter
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import select
from sqlalchemy.orm import Session

from hometech.agent import model as agent_model
from hometech.agent import tools as agent_tools
from hometech.core.security import COOKIE_NAME
from hometech.db.models import Device, Document, User
from hometech.db.session import create_database_engine
from hometech.main import create_app
from hometech.services.auth import issue_session

SCENARIOS = json.loads((Path(__file__).parent / "scenarios.json").read_text())


def measure_relevancy(metric, case, scores, record_property):
    """Record an informational judge result without changing the quality gate."""
    try:
        metric.measure(case)
    except Exception as error:
        scores[metric.__name__] = {
            "score": None,
            "reason": None,
            "cost_usd": metric.evaluation_cost,
            "error": type(error).__name__,
            "informational": True,
        }
        record_property("Answer Relevancy_error", type(error).__name__)
    else:
        scores[metric.__name__] = {
            "score": metric.score,
            "reason": metric.reason,
            "cost_usd": metric.evaluation_cost,
            "informational": True,
        }
        record_property("Answer Relevancy_score", metric.score)
        record_property("Answer Relevancy_reason", metric.reason or "")


@pytest.fixture(scope="session")
def answer_client(evaluation_account):
    settings, email = evaluation_account
    engine = create_database_engine(settings)
    try:
        with Session(engine) as db:
            user = db.scalar(select(User).where(User.email == email))
            assert user is not None
            cookie = issue_session(db, user, settings, None)
            db.commit()
            device_ids = dict(
                db.execute(
                    select(Document.filename, Device.id).join(
                        Device, Document.device_id == Device.id
                    )
                ).all()
            )
    finally:
        engine.dispose()
    app = create_app(settings)
    app.state.chat_checkpointer = InMemorySaver()
    with TestClient(app, headers={"Origin": settings.app_origins[0]}) as client:
        client.cookies.set(COOKIE_NAME, cookie)
        yield client, device_ids, settings


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda case: case["id"])
def test_answer(scenario, answer_model, answer_client, monkeypatch, record_property, request):
    # Import after disabling DeepEval telemetry and supplying the configured judge key.
    client, devices, settings = answer_client
    settings = settings.model_copy(update={"openai_model": answer_model})
    client.app.state.settings = settings
    judge_model = request.config.getoption("--judge-model")
    usage = []
    runs = getattr(request.config, "_answer_runs", None)
    if runs is None:
        request.config._answer_runs = runs = {}
    row = runs.setdefault(answer_model, {}).setdefault(scenario["id"], {"id": scenario["id"]})
    row.update(
        usage=usage, metrics={}, question=scenario["question"], expected=scenario["expected"]
    )
    original_fields = agent_model.fields

    def capture_fields(**fields):
        if "input_tokens" in fields:
            usage.append(fields)
        original_fields(**fields)

    monkeypatch.setattr(agent_model, "fields", capture_fields)
    monkeypatch.setenv("DEEPEVAL_TELEMETRY_OPT_OUT", "YES")
    monkeypatch.setenv("OPENAI_API_KEY", settings.openai_api_key.get_secret_value())
    from deepeval.metrics import AnswerRelevancyMetric, FaithfulnessMetric, GEval
    from deepeval.test_case import LLMTestCase, SingleTurnParams

    captured = []
    original_search = agent_tools.search

    def capture(*args, **kwargs):
        passages = original_search(*args, **kwargs)
        captured.extend(p.text for p in passages)
        return passages

    monkeypatch.setattr(agent_tools, "search", capture)
    session = client.get("/api/auth/session")
    session.raise_for_status()
    headers = {"X-CSRF-Token": session.json()["csrf_token"]}
    conversation = client.post(
        "/api/conversations", headers=headers, json={"device_id": str(devices[scenario["source"]])}
    )
    conversation.raise_for_status()
    started = perf_counter()
    response = client.post(
        f"/api/conversations/{conversation.json()['id']}/messages",
        headers=headers,
        json={"message": scenario["question"], "request_id": str(uuid4())},
    )
    response.raise_for_status()
    seconds = perf_counter() - started
    events = [
        json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")
    ]
    assert events and events[-1]["type"] == "complete", f"Turn failed: {events[-1:]!r}"
    answer = events[-1]["conversation"]["messages"][-1]
    assert answer["role"] == "assistant" and answer["content"]
    row.update(
        answer=answer["content"],
        seconds=seconds,
        citations_available=bool(answer["citations"])
        and all(c["available"] for c in answer["citations"]),
    )
    assert captured, "No manual passages reached the assistant"
    case = LLMTestCase(
        input=scenario["question"],
        actual_output=answer["content"],
        expected_output=scenario["expected"],
        retrieval_context=captured,
    )
    metrics = [
        FaithfulnessMetric(threshold=0.8, model=judge_model, async_mode=False),
        GEval(
            name="Scenario correctness",
            threshold=0.8,
            model=judge_model,
            evaluation_params=[
                SingleTurnParams.INPUT,
                SingleTurnParams.ACTUAL_OUTPUT,
                SingleTurnParams.EXPECTED_OUTPUT,
            ],
            criteria="Check that the answer includes all required facts and conditions in the expected output, and does not recommend any prohibited action.",
            async_mode=False,
        ),
    ]
    failures = []
    if not answer["citations"] or any(not c["available"] for c in answer["citations"]):
        failures.append("Manual answer is missing available citations")
    scores = row["metrics"]
    for metric in metrics:
        metric.measure(case)
        scores[metric.__name__] = {
            "score": metric.score,
            "reason": metric.reason,
            "cost_usd": metric.evaluation_cost,
        }
        record_property(f"{metric.__name__}_score", metric.score)
        record_property(f"{metric.__name__}_reason", metric.reason or "")
        if not metric.is_successful():
            failures.append(f"{metric.__name__}: {metric.score} ({metric.reason})")
    measure_relevancy(
        AnswerRelevancyMetric(model=judge_model, async_mode=False), case, scores, record_property
    )
    row["passed"] = not failures
    assert not failures, "\n".join(failures)
