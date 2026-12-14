"""Offline checks for comparing saved answer runs."""

import importlib.util
import json
from pathlib import Path

import pytest

PATH = Path(__file__).resolve().parents[1] / "evaluation/e2e/compare.py"
spec = importlib.util.spec_from_file_location("answer_compare", PATH)
compare = importlib.util.module_from_spec(spec)
spec.loader.exec_module(compare)


def run(model, cases, **changes):
    return {
        "format_version": 1,
        "run_id": model,
        "answer_model": model,
        "judge_model": "judge",
        "dataset_sha256": "dataset",
        "scenario_sha256": "scenarios",
        "cases": cases,
        **changes,
    }


def test_compare_matched_failed_and_missing_cases():
    a = run(
        "A",
        [
            {
                "id": "a",
                "status": "failed",
                "metrics": {"Faithfulness": {"score": 0.75, "cost_usd": 0.01}},
                "citations_available": True,
            },
            {"id": "b", "status": "error", "phase": "setup"},
        ],
    )
    b = run(
        "B",
        [
            {
                "id": "a",
                "status": "passed",
                "metrics": {"Faithfulness": {"score": 0.9, "cost_usd": 0.02}},
                "citations_available": False,
            },
            {"id": "c", "status": "passed"},
        ],
        judge_model="other",
    )
    report = compare.compare(a, b)
    assert "judge_model differs" in report
    assert "| a | failed | passed | 0.750 | 0.900" in report
    assert "| b | error | missing |" in report
    assert "| c | missing | passed |" in report
    assert "$0.010000" in report


def test_load_rejects_duplicates_and_bad_shape(tmp_path):
    path = tmp_path / "run.json"
    path.write_text(json.dumps(run("A", [{"id": "same"}, {"id": "same"}])))
    with pytest.raises(ValueError, match="duplicate"):
        compare.load_run(path)
    path.write_text(json.dumps({"format_version": 2, "cases": []}))
    with pytest.raises(ValueError, match="format_version"):
        compare.load_run(path)


def test_scenario_details_show_answers_reasons_and_distinct_inputs():
    a = run(
        "A",
        [
            {
                "id": "sc<1>",
                "status": "failed",
                "question": "Question A?",
                "expected": "Be careful",
                "answer": "First answer\nSecond line <tag>",
                "metrics": {"Faithfulness": {"score": 0.5, "reason": "Unsupported claim"}},
            }
        ],
    )
    b = run(
        "B",
        [
            {
                "id": "sc<1>",
                "status": "passed",
                "question": "Question B?",
                "expected": "Be careful",
                "answer": "Other answer",
                "metrics": {"Faithfulness": {"score": 1.0, "reason": "Grounded"}},
            },
            {"id": "missing-a", "status": "error", "error": "Setup failed"},
        ],
    )
    report = compare.compare(a, b)
    assert report.index("| Scenario |") < report.index("## Scenario details")
    assert "<summary>sc&lt;1&gt;</summary>" in report
    assert "**Question — A**" in report and "**Question — B**" in report
    assert "> Question A?" in report and "> Question B?" in report
    assert "> Be careful" in report
    assert "> First answer\n> Second line &lt;tag&gt;" in report
    assert "> Other answer" in report
    assert "> Unsupported claim" in report and "> Grounded" in report
    assert "> Setup failed" in report
    assert "> Not recorded." in report
    assert report.count("<details>") == report.count("</details>") == 2


def test_old_results_without_question_display_unavailable():
    report = compare.compare(run("A", [{"id": "x", "answer": "Saved"}]), run("B", [{"id": "x"}]))
    assert "**Question**\n\n> Not recorded." in report
    assert "**Expected behavior**\n\n> Not recorded." in report
    assert "> Saved" in report


def test_relevancy_appears_in_summary_and_reasons():
    a = run(
        "A",
        [
            {
                "id": "x",
                "metrics": {
                    "Answer Relevancy": {
                        "score": 0.4,
                        "reason": "Off topic",
                        "cost_usd": 0.01,
                    }
                },
            }
        ],
    )
    b = run("B", [{"id": "x", "metrics": {}}])
    report = compare.compare(a, b)
    assert "A relevancy | B relevancy" in report
    assert "0.400 | —" in report
    assert "> Off topic" in report


def test_informational_relevancy_records_low_score_and_error():
    from types import SimpleNamespace
    from unittest.mock import Mock

    answer_path = PATH.parent / "test_answers.py"
    answer_spec = importlib.util.spec_from_file_location("answer_evaluation", answer_path)
    module = importlib.util.module_from_spec(answer_spec)
    answer_spec.loader.exec_module(module)
    scores = {}
    record = Mock()
    metric = SimpleNamespace(
        __name__="Answer Relevancy",
        score=0.1,
        reason="Tangential",
        evaluation_cost=0.002,
        measure=Mock(),
    )
    module.measure_relevancy(metric, object(), scores, record)
    assert scores["Answer Relevancy"] == {
        "score": 0.1,
        "reason": "Tangential",
        "cost_usd": 0.002,
        "informational": True,
    }
    metric.measure.side_effect = RuntimeError("provider details")
    module.measure_relevancy(metric, object(), scores, record)
    assert scores["Answer Relevancy"]["error"] == "RuntimeError"
    assert scores["Answer Relevancy"]["score"] is None
    assert "provider details" not in str(scores)
