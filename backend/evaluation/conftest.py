"""Live evaluation suite, independent of offline backend test fixtures."""

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest

from hometech.core.config import Settings
from hometech.evaluation import read_dataset, run_dataset
from hometech.evaluation_lifecycle import prepared_account

ROOT = Path(__file__).resolve().parent


def pytest_addoption(parser):
    parser.addoption("--answer-model", action="append", default=None)
    parser.addoption("--judge-model", default="gpt-4.1-mini")
    parser.addoption("--eval-dataset", default=str(ROOT / "retrieval/questions.jsonl"))
    parser.addoption("--eval-manuals", default=str(ROOT / "fixtures/manuals"))
    parser.addoption("--eval-output", default=str(ROOT / "results/pytest"))


def pytest_generate_tests(metafunc):
    if "answer_model" in metafunc.fixturenames:
        models = metafunc.config.getoption("--answer-model") or [Settings().openai_model]
        metafunc.parametrize("answer_model", models, ids=models)
    if "evaluation_case" in metafunc.fixturenames:
        cases = read_dataset(metafunc.config.getoption("--eval-dataset"))
        metafunc.parametrize("evaluation_case", cases, ids=[case.id for case in cases])


@pytest.fixture(scope="session")
def evaluation_account(request):
    cases = read_dataset(request.config.getoption("--eval-dataset"))
    with prepared_account(
        cases, Path(request.config.getoption("--eval-manuals")), Settings()
    ) as account:
        yield account


@pytest.fixture(scope="session")
def evaluation_report(request, evaluation_account):
    cases = read_dataset(request.config.getoption("--eval-dataset"))
    settings, email = evaluation_account
    report = run_dataset(cases, settings, email)
    output = Path(request.config.getoption("--eval-output"))
    output.parent.mkdir(parents=True, exist_ok=True)
    output.with_suffix(".json").write_text(report.model_dump_json(indent=2))
    lines = [
        "# Retrieval evaluation",
        "",
        f"Pipeline: `{report.pipeline_fingerprint}`",
        f"Hit rate @{report.top_k}: {report.hit_rate_at_k:.1%}",
        *[
            f"Hit@{cutoff}: {rate:.1%}"
            if rate is not None
            else f"Hit@{cutoff}: unavailable (configured top_k={report.top_k})"
            for cutoff, rate in (
                (1, report.hit_rate_at_1),
                (3, report.hit_rate_at_3),
                (6, report.hit_rate_at_6),
            )
        ],
        f"Mean reciprocal rank: {report.mean_reciprocal_rank:.3f}",
        "",
        "| Case | Hit | Reciprocal rank | Seconds | Returned pages |",
        "| --- | --- | --- | --- | --- |",
    ]
    for row in report.cases:
        label = row.id.replace("|", r"\|").replace("\n", " ")
        pages = ", ".join(str(p.page) for p in row.retrieved)
        lines.append(
            f"| {label} | {row.hit} | {row.reciprocal_rank:.3f} | {row.seconds:.3f} | {pages} |"
        )
    output.with_suffix(".md").write_text("\n".join(lines) + "\n")
    return report


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    params = getattr(item, "callspec", None)
    if not params or "answer_model" not in params.params or "scenario" not in params.params:
        return
    model = params.params["answer_model"]
    scenario = params.params["scenario"]
    runs = getattr(item.config, "_answer_runs", None)
    if runs is None:
        item.config._answer_runs = runs = {}
    row = runs.setdefault(model, {}).setdefault(scenario["id"], {"id": scenario["id"]})
    row.update(question=scenario.get("question"), expected=scenario.get("expected"))
    if report.when == "setup" and report.failed:
        row.update(status="error", phase="setup", error=str(report.longrepr))
    elif report.when == "call":
        row["status"] = "passed" if report.passed else "failed" if report.failed else "skipped"
        if report.failed and row.get("passed") is None:
            row.update(phase="call", error=str(report.longrepr))
    elif report.when == "teardown" and report.failed:
        row["teardown_error"] = str(report.longrepr)


def pytest_sessionfinish(session, exitstatus):
    runs = getattr(session.config, "_answer_runs", {})
    if not runs:
        return
    directory = Path(session.config.getoption("--eval-output")).parent / "answer-runs"
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8]
    directory = directory / run_id
    directory.mkdir(parents=True, exist_ok=False)
    scenario_file = ROOT / "e2e/scenarios.json"
    dataset_file = Path(session.config.getoption("--eval-dataset"))
    settings = Settings()
    from hometech.ingestion.pipeline import fingerprint

    for index, (model, rows) in enumerate(runs.items(), 1):
        payload = {
            "format_version": 1,
            "run_id": run_id,
            "created_at": datetime.now(UTC).isoformat(),
            "answer_model": model,
            "judge_model": session.config.getoption("--judge-model"),
            "pipeline_fingerprint": fingerprint(settings),
            "retrieval_top_k": settings.retrieval_top_k,
            "scenario_sha256": hashlib.sha256(scenario_file.read_bytes()).hexdigest(),
            "dataset_sha256": hashlib.sha256(dataset_file.read_bytes()).hexdigest(),
            "cases": list(rows.values()),
        }
        (directory / f"model-{index}.json").write_text(json.dumps(payload, indent=2) + "\n")
    terminal = session.config.pluginmanager.get_plugin("terminalreporter")
    if terminal:
        terminal.write_line(f"Answer run results: {directory}")
