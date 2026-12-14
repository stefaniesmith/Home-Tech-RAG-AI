"""Evaluation contracts and runner coverage; providers are forbidden or replaced by fakes."""

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest
from pdf_fixtures import pdf_bytes
from pydantic import SecretStr, ValidationError
from sqlalchemy.orm import Session
from test_devices_integration import create, upload
from test_ingestion import ingestion as ingestion
from test_ingestion import process

from hometech import evaluation
from hometech.core.config import Settings
from hometech.db.models import Device, Document, Household
from hometech.models.evaluation import (
    CaseResult,
    CaseScore,
    EvaluationCase,
    EvaluationReport,
    InspectionReport,
    RetrievedScore,
    ScoringCase,
    ScoringPassage,
)


def case_data(**changes):
    return {
        "id": "clean-filter",
        "source": "manual.pdf",
        "source_sha256": "a" * 64,
        "question": "How do I clean the filter?",
        "expected_pages": [1],
        "expected_text": "clean the filter",
        **changes,
    }


def forbid_providers(monkeypatch):
    factories = [
        Mock(side_effect=AssertionError("Provider construction is forbidden")) for _ in range(2)
    ]
    monkeypatch.setattr(evaluation, "OpenAIEmbedder", factories[0])
    monkeypatch.setattr(evaluation, "VectorIndex", factories[1])
    return factories


def test_dataset_round_trip_and_synthetic_cases(tmp_path):
    path = tmp_path / "cases.jsonl"
    path.write_text("\n" + json.dumps(case_data()) + "\n\n")
    cases = evaluation.read_dataset(path)
    assert cases[0].model_dump() == case_data()
    reference = Path(__file__).resolve().parents[1] / "evaluation/retrieval/questions.jsonl"
    assert len(evaluation.read_dataset(reference)) == 36


@pytest.mark.parametrize(
    "changes",
    [
        {"id": " "},
        {"question": "\n\t"},
        {"expected_text": " "},
        {"expected_pages": []},
        {"expected_pages": [0]},
        {"expected_pages": [-1]},
        {"expected_pages": [True]},
        {"expected_pages": [1.5]},
        {"expected_pages": ["1"]},
        {"expected_pages": [1, 1]},
        {"source_sha256": "bad"},
        {"source": "../manual.pdf"},
        {"source": "/manual.pdf"},
        {"source": "sub\\manual.pdf"},
        {"source": "manual.txt"},
        {"question": "x" * 4001},
        {"unexpected": True},
    ],
)
def test_invalid_rows_report_physical_line_number_before_provider_work(
    tmp_path, monkeypatch, changes
):
    factories = forbid_providers(monkeypatch)
    path = tmp_path / "bad.jsonl"
    path.write_text(json.dumps(case_data()) + "\n\n" + json.dumps(case_data(**changes)))
    with pytest.raises(ValueError, match="line 3"):
        evaluation.read_dataset(path)
    for factory in factories:
        factory.assert_not_called()


@pytest.mark.parametrize(
    "lines, message",
    [
        ([], "at least 1"),
        ([case_data(), case_data()], "Duplicate case ID"),
        ([case_data(), case_data(id="other", source_sha256="b" * 64)], "Conflicting source hashes"),
    ],
)
def test_dataset_invariants(tmp_path, lines, message):
    path = tmp_path / "cases.jsonl"
    path.write_text("\n".join(json.dumps(row) for row in lines))
    with pytest.raises(ValueError, match=message):
        evaluation.read_dataset(path)


@pytest.mark.parametrize("row", ["{broken", "null", "[]", "{}"])
def test_invalid_json_or_shape_has_line_context(tmp_path, row):
    path = tmp_path / "cases.jsonl"
    path.write_text("\n" + row)
    with pytest.raises(ValueError, match="line 2"):
        evaluation.read_dataset(path)


def test_token_budget_for_later_case_precedes_database_and_provider_work(monkeypatch):
    forbid_providers(monkeypatch)
    database = Mock(side_effect=AssertionError("Database should not be opened"))
    monkeypatch.setattr(evaluation, "create_database_engine", database)
    cases = [
        EvaluationCase(**case_data()),
        EvaluationCase(**case_data(id="too-long", question="🙂" * 1000)),
    ]
    with pytest.raises(ValueError, match="token limit: too-long"):
        evaluation.run_dataset(cases, Settings(_env_file=None), "alice@example.com")
    database.assert_not_called()


def test_revalidates_mutated_case_instances():
    case = EvaluationCase(**case_data())
    case.expected_pages.append(0)
    with pytest.raises(ValidationError):
        evaluation.validate_cases([case])


def test_scoring_requires_page_and_text_in_the_same_passage():
    case = ScoringCase(expected_pages=[12], expected_text="clean the filter")
    assert not evaluation.score_case(
        case, [ScoringPassage(page_number=13, text="clean the filter")]
    ).hit
    passages = [
        ScoringPassage(page_number=12, text="Other text"),
        ScoringPassage(page_number=12, text="Clean the filter monthly"),
    ]
    assert evaluation.score_case(case, passages) == CaseScore(hit=True, reciprocal_rank=0.5)
    assert evaluation.score_case(case, []) == CaseScore(hit=False, reciprocal_rank=0.0)


@pytest.fixture
def local_manual(tmp_path):
    data = pdf_bytes("Clean the filter monthly.")
    (tmp_path / "manual.pdf").write_bytes(data)
    return EvaluationCase(**case_data(source_sha256=hashlib.sha256(data).hexdigest()))


def test_inspection_extracts_real_synthetic_pdf_and_serializes_without_providers(
    tmp_path, local_manual, monkeypatch
):
    factories = forbid_providers(monkeypatch)
    report = evaluation.inspect_dataset([local_manual], tmp_path, Settings(_env_file=None))
    wire = json.loads(report.model_dump_json())
    assert wire["mode"] == "offline_inspection"
    assert wire["sources"][0] == {
        "source": "manual.pdf",
        "sha256": local_manual.source_sha256,
        "pages": 1,
        "chunks": 1,
        "embedding_input_tokens": 5,
        "verified_cases": 1,
    }
    assert InspectionReport.model_validate_json(report.model_dump_json()) == report
    for factory in factories:
        factory.assert_not_called()


@pytest.mark.parametrize(
    "changes, message",
    [
        ({"source_sha256": "b" * 64}, "hash mismatch"),
        ({"expected_pages": [1, 2]}, "outside the source"),
        ({"expected_text": "not in this PDF"}, "not present after chunking"),
        ({"source": "missing.pdf"}, "missing.pdf"),
    ],
)
def test_offline_source_failures(tmp_path, local_manual, monkeypatch, changes, message):
    forbid_providers(monkeypatch)
    case = EvaluationCase(**{**local_manual.model_dump(), **changes})
    with pytest.raises((ValueError, OSError), match=message):
        evaluation.inspect_dataset([case], tmp_path, Settings(_env_file=None))


def test_source_symlink_cannot_escape_manuals_directory(tmp_path, local_manual):
    directory = tmp_path / "manuals"
    directory.mkdir()
    (directory / "manual.pdf").symlink_to(tmp_path / "manual.pdf")
    with pytest.raises(ValueError, match="stay inside"):
        evaluation.inspect_dataset([local_manual], directory, Settings(_env_file=None))


@pytest.fixture
def prepared_evaluation(client, app_db, ingestion, monkeypatch):
    storage, embedder, index, settings = ingestion
    data = pdf_bytes("Clean the filter monthly.")
    device = create(client)
    ticket, response = upload(client, storage, device, data)
    assert response.status_code == 200
    assert process(client, app_db, ingestion)
    embedder.calls.clear()
    settings = settings.model_copy(
        update={"openai_api_key": SecretStr("offline-test-key")}
    )
    monkeypatch.setattr(evaluation, "create_database_engine", lambda _: app_db[1])
    case = EvaluationCase(**case_data(source_sha256=hashlib.sha256(data).hexdigest()))
    return SimpleNamespace(
        case=case,
        settings=settings,
        engine=app_db[1],
        embedder=embedder,
        index=index,
        document_id=UUID(ticket["document_id"]),
        device_id=UUID(device["id"]),
    )


@pytest.mark.parametrize(
    "changes, message",
    [
        ({"source_sha256": "b" * 64, "source": "missing.pdf"}, "exactly one accessible"),
        ({"expected_text": "not present"}, "not present in the active source"),
        ({"expected_pages": [2]}, "outside the source"),
    ],
)
def test_all_source_requirements_precede_any_provider_construction(
    prepared_evaluation, monkeypatch, changes, message
):
    prepared = prepared_evaluation
    factories = forbid_providers(monkeypatch)
    invalid = EvaluationCase(**{**prepared.case.model_dump(), "id": "later-invalid", **changes})
    with pytest.raises(ValueError, match=message):
        evaluation.run_dataset([prepared.case, invalid], prepared.settings, "alice@example.com")
    assert prepared.embedder.calls == []
    for factory in factories:
        factory.assert_not_called()


@pytest.mark.parametrize(
    "state", ["deleted", "stale", "pending", "inactive", "unauthorized", "wrong-generation"]
)
def test_ineligible_sources_are_rejected_before_providers(prepared_evaluation, monkeypatch, state):
    prepared = prepared_evaluation
    factories = forbid_providers(monkeypatch)
    with Session(prepared.engine) as db:
        doc = db.get(Document, prepared.document_id)
        device = db.get(Device, prepared.device_id)
        if state == "deleted":
            from datetime import UTC, datetime

            doc.deleted_at = datetime.now(UTC)
        elif state == "stale":
            doc.pipeline_fingerprint = "b" * 64
        elif state == "pending":
            doc.processing_status = "processing"
        elif state == "inactive":
            device.active_document_id = None
        elif state == "wrong-generation":
            doc.index_collection = "obsolete-collection"
        else:
            household = Household(name="Other household")
            db.add(household)
            db.flush()
            device.household_id = household.id
        db.commit()
    with pytest.raises(ValueError, match="exactly one accessible"):
        evaluation.run_dataset([prepared.case], prepared.settings, "alice@example.com")
    for factory in factories:
        factory.assert_not_called()


def test_fake_retrieval_report_and_resource_cleanup(prepared_evaluation, monkeypatch):
    prepared = prepared_evaluation
    close_embedder, close_index = Mock(), Mock()
    monkeypatch.setattr(
        evaluation,
        "OpenAIEmbedder",
        lambda _: SimpleNamespace(embed=prepared.embedder.embed, close=close_embedder),
    )
    monkeypatch.setattr(
        evaluation,
        "VectorIndex",
        lambda _: SimpleNamespace(search=prepared.index.search, close=close_index),
    )
    report = evaluation.run_dataset([prepared.case], prepared.settings, " ALICE@example.com ")
    assert report.hit_rate_at_k == report.mean_reciprocal_rank == 1
    assert report.cases[0].id == prepared.case.id
    assert report.cases[0].retrieved[0].page == 1
    assert prepared.embedder.calls == [[prepared.case.question]]
    wire = json.loads(report.model_dump_json())
    assert set(wire) == {
        "mode",
        "pipeline_fingerprint",
        "top_k",
        "cases",
        "hit_rate_at_k",
        "hit_rate_at_1",
        "hit_rate_at_3",
        "hit_rate_at_6",
        "mean_reciprocal_rank",
    }
    assert set(wire["cases"][0]) == {"id", "hit", "reciprocal_rank", "seconds", "retrieved"}
    assert set(wire["cases"][0]["retrieved"][0]) == {"page", "score"}
    assert "Clean the filter" not in report.model_dump_json()
    assert EvaluationReport.model_validate_json(report.model_dump_json()) == report
    close_embedder.assert_called_once()
    close_index.assert_called_once()


def test_partial_provider_construction_closes_embedder_and_engine(prepared_evaluation, monkeypatch):
    prepared = prepared_evaluation
    closed = Mock()
    dispose = Mock(wraps=prepared.engine.dispose)
    monkeypatch.setattr(prepared.engine, "dispose", dispose)
    monkeypatch.setattr(evaluation, "OpenAIEmbedder", lambda _: SimpleNamespace(close=closed))
    monkeypatch.setattr(
        evaluation, "VectorIndex", Mock(side_effect=RuntimeError("offline index failure"))
    )
    with pytest.raises(RuntimeError, match="offline index failure"):
        evaluation.run_dataset([prepared.case], prepared.settings, "alice@example.com")
    closed.assert_called_once()
    dispose.assert_called_once()
    assert prepared.embedder.calls == []


@pytest.mark.parametrize(
    "model, data",
    [
        (CaseScore, {"hit": True, "reciprocal_rank": 0}),
        (CaseScore, {"hit": False, "reciprocal_rank": 0.5}),
        (CaseScore, {"hit": "true", "reciprocal_rank": 1}),
        (RetrievedScore, {"page": 1, "score": float("nan")}),
        (RetrievedScore, {"page": 0, "score": 0.5}),
        (RetrievedScore, {"page": 1, "score": float("inf")}),
        (
            CaseResult,
            {"id": "c", "hit": False, "reciprocal_rank": 0, "seconds": -1, "retrieved": []},
        ),
        (
            EvaluationReport,
            {
                "pipeline_fingerprint": "a" * 64,
                "top_k": 1,
                "cases": [],
                "hit_rate_at_k": 0,
                "mean_reciprocal_rank": 0,
            },
        ),
    ],
)
def test_report_contracts_reject_invalid_metrics(model, data):
    with pytest.raises(ValidationError):
        model.model_validate(data)


def test_duplicate_accessible_sources_are_rejected_before_providers(
    prepared_evaluation, client, app_db, ingestion, monkeypatch
):
    prepared = prepared_evaluation
    storage = ingestion[0]
    device = create(client, name="Duplicate")
    upload(client, storage, device, pdf_bytes("Clean the filter monthly."))
    assert process(client, app_db, ingestion)
    prepared.embedder.calls.clear()
    factories = forbid_providers(monkeypatch)
    with pytest.raises(ValueError, match="exactly one accessible"):
        evaluation.run_dataset([prepared.case], prepared.settings, "alice@example.com")
    assert prepared.embedder.calls == []
    for factory in factories:
        factory.assert_not_called()


def test_wrong_chunk_generation_is_not_valid_evidence(prepared_evaluation, monkeypatch):
    prepared = prepared_evaluation
    factories = forbid_providers(monkeypatch)
    with Session(prepared.engine) as db:
        doc = db.get(Document, prepared.document_id)
        doc.index_run_id = uuid4()
        db.commit()
    with pytest.raises(ValueError, match="not present in the active source"):
        evaluation.run_dataset([prepared.case], prepared.settings, "alice@example.com")
    for factory in factories:
        factory.assert_not_called()


def test_missing_account_precedes_provider_construction(prepared_evaluation, monkeypatch):
    prepared = prepared_evaluation
    factories = forbid_providers(monkeypatch)
    with pytest.raises(ValueError, match="existing local account"):
        evaluation.run_dataset([prepared.case], prepared.settings, "missing@example.com")
    for factory in factories:
        factory.assert_not_called()


def test_retrieval_failure_closes_all_owned_resources(prepared_evaluation, monkeypatch):
    prepared = prepared_evaluation
    close_embedder, close_index = Mock(), Mock()
    monkeypatch.setattr(
        evaluation, "OpenAIEmbedder", lambda _: SimpleNamespace(close=close_embedder)
    )
    monkeypatch.setattr(evaluation, "VectorIndex", lambda _: SimpleNamespace(close=close_index))
    monkeypatch.setattr(
        evaluation, "search", Mock(side_effect=RuntimeError("offline retrieval failure"))
    )
    with pytest.raises(RuntimeError, match="offline retrieval failure"):
        evaluation.run_dataset([prepared.case], prepared.settings, "alice@example.com")
    close_embedder.assert_called_once()
    close_index.assert_called_once()


def test_managed_preflight_failure_never_provisions(tmp_path, local_manual, monkeypatch):
    from hometech import evaluation_lifecycle

    database = Mock(side_effect=AssertionError("Must preflight before provisioning"))
    monkeypatch.setattr(evaluation_lifecycle, "create_database_engine", database)
    invalid = EvaluationCase(**{**local_manual.model_dump(), "source_sha256": "b" * 64})
    with pytest.raises(ValueError, match="hash mismatch"):
        with evaluation_lifecycle.prepared_account([invalid], tmp_path, Settings(_env_file=None)):
            pytest.fail("Invalid fixture must never yield")
    database.assert_not_called()


def test_managed_requires_rag_before_provisioning(tmp_path, local_manual, monkeypatch):
    from hometech import evaluation_lifecycle

    database = Mock(side_effect=AssertionError("Must require RAG before provisioning"))
    monkeypatch.setattr(evaluation_lifecycle, "create_database_engine", database)
    with pytest.raises(Exception, match="not configured"):
        with evaluation_lifecycle.prepared_account(
            [local_manual], tmp_path, Settings(_env_file=None, openai_api_key=None)
        ):
            pytest.fail("Unconfigured RAG must never yield")
    database.assert_not_called()


@pytest.mark.parametrize("top_k", [1, 2, 3, 5, 6, 10])
def test_hit_rates_at_fixed_cutoffs_and_report_round_trip(top_k):
    ranks = [1, 2, 3, 4, 6, 7, None]
    rows = [
        CaseResult(
            id=str(rank),
            hit=rank is not None and rank <= top_k,
            reciprocal_rank=1 / rank if rank is not None and rank <= top_k else 0.0,
            seconds=0.0,
            retrieved=[],
        )
        for rank in ranks
    ]
    report = EvaluationReport(
        pipeline_fingerprint="a" * 64,
        top_k=top_k,
        cases=rows,
        hit_rate_at_k=sum(row.hit for row in rows) / len(rows),
        mean_reciprocal_rank=sum(row.reciprocal_rank for row in rows) / len(rows),
    )
    assert report.hit_rate_at_1 == 1 / 7
    assert report.hit_rate_at_3 == (3 / 7 if top_k >= 3 else None)
    assert report.hit_rate_at_6 == (5 / 7 if top_k >= 6 else None)
    assert EvaluationReport.model_validate_json(report.model_dump_json()) == report
    wire = report.model_dump()
    wire["hit_rate_at_1"] = 0.0
    with pytest.raises(ValidationError, match="disagrees"):
        EvaluationReport.model_validate(wire)


def test_fixed_cutoff_hit_rates_for_all_misses():
    report = EvaluationReport(
        pipeline_fingerprint="a" * 64,
        top_k=6,
        cases=[CaseResult(id="miss", hit=False, reciprocal_rank=0.0, seconds=0.0, retrieved=[])],
        hit_rate_at_k=0.0,
        mean_reciprocal_rank=0.0,
    )
    assert report.hit_rate_at_1 == report.hit_rate_at_3 == report.hit_rate_at_6 == 0.0
