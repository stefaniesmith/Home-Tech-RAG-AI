"""Validation and retrieval scoring used by the managed pytest evaluation suite."""

import hashlib
from contextlib import ExitStack
from pathlib import Path
from time import perf_counter
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from hometech.core.config import Settings
from hometech.core.limits import MAX_SEARCH_TOKENS
from hometech.db.models import Device, DocumentChunk, HouseholdMember, User
from hometech.db.session import create_database_engine
from hometech.ingestion.pipeline import chunk_pages, extract_pages, fingerprint, tokenizer
from hometech.models.evaluation import (
    CaseResult,
    CaseScore,
    EvaluationCase,
    EvaluationDataset,
    EvaluationReport,
    InspectionReport,
    RetrievedScore,
    ScoringCase,
    ScoringPassage,
    SourceInspection,
)
from hometech.retrieval.embeddings import OpenAIEmbedder, require_rag
from hometech.retrieval.index import VectorIndex
from hometech.retrieval.service import ready_documents, search
from hometech.services.auth import AuthContext


def read_dataset(path: str | Path) -> list[EvaluationCase]:
    """Validate every JSONL row and dataset invariant, reporting physical line numbers."""
    cases: list[EvaluationCase] = []
    for line_number, line in enumerate(Path(path).read_text().splitlines(), 1):
        if not line.strip():
            continue
        try:
            cases.append(EvaluationCase.model_validate_json(line))
        except ValidationError as error:
            raise ValueError(f"{path}: line {line_number}: {error}") from error
    return validate_cases(cases)


def validate_cases(cases: list[EvaluationCase]) -> list[EvaluationCase]:
    """Check the complete dataset and question token budgets before any paid request."""
    validated = EvaluationDataset(cases=cases).cases
    for case in validated:
        if len(tokenizer().encode(case.question, disallowed_special=())) > MAX_SEARCH_TOKENS:
            raise ValueError(f"Question exceeds the search token limit: {case.id}")
    return validated


def inspect_dataset(
    cases: list[EvaluationCase], directory: str | Path, settings: Settings
) -> InspectionReport:
    """Verify local source hashes and expected passages without provider requests."""
    cases = validate_cases(cases)
    reports: list[SourceInspection] = []
    root = Path(directory).resolve()
    for filename in dict.fromkeys(case.source for case in cases):
        source_path = (root / filename).resolve()
        if not source_path.is_relative_to(root):
            raise ValueError(f"Source must stay inside the manuals directory: {filename}")
        data = source_path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        relevant = [case for case in cases if case.source == filename]
        if any(case.source_sha256 != digest for case in relevant):
            raise ValueError(f"Source hash mismatch: {filename}")
        pages = extract_pages(data, settings)
        passages = chunk_pages(pages, settings)
        for case in relevant:
            if any(page > len(pages) for page in case.expected_pages):
                raise ValueError(f"Expected page is outside the source PDF: {case.id}")
            if not any(
                p.page_number in case.expected_pages
                and case.expected_text.casefold() in p.text.casefold()
                for p in passages
            ):
                raise ValueError(f"Expected passage is not present after chunking: {case.id}")
        reports.append(
            SourceInspection(
                source=filename,
                sha256=digest,
                pages=len(pages),
                chunks=len(passages),
                embedding_input_tokens=sum(p.token_count for p in passages),
                verified_cases=len(relevant),
            )
        )
    return InspectionReport(pipeline_fingerprint=fingerprint(settings), sources=reports)


def score_case(case: ScoringCase, passages: list[ScoringPassage]) -> CaseScore:
    """Compute hit and reciprocal rank from page/text matches without model grading."""
    ranks = [
        rank
        for rank, p in enumerate(passages, 1)
        if p.page_number in case.expected_pages
        and case.expected_text.casefold() in p.text.casefold()
    ]
    return CaseScore(hit=bool(ranks), reciprocal_rank=1 / min(ranks) if ranks else 0.0)


def resolve_sources(
    db: Session, context: AuthContext, settings: Settings, cases: list[EvaluationCase]
) -> dict[str, UUID]:
    """Validate all authorized source generations and expected evidence before provider work."""
    available = list(db.execute(ready_documents(context, settings).add_columns(Device.id)).all())
    devices: dict[str, UUID] = {}
    evidence: dict[UUID, list[ScoringPassage]] = {}
    for case in cases:
        matches = [
            (doc, device_id) for doc, device_id in available if doc.file_hash == case.source_sha256
        ]
        if len(matches) != 1:
            raise ValueError(
                f"Upload and process exactly one accessible copy of {case.source} first"
            )
        doc, device_id = matches[0]
        if doc.page_count is None or any(page > doc.page_count for page in case.expected_pages):
            raise ValueError(f"Expected page is outside the source PDF: {case.id}")
        if doc.id not in evidence:
            evidence[doc.id] = [
                ScoringPassage(page_number=page, text=text)
                for page, text in db.execute(
                    select(DocumentChunk.page_number, DocumentChunk.text).where(
                        DocumentChunk.document_id == doc.id,
                        DocumentChunk.index_id == doc.index_run_id,
                    )
                )
            ]
        if not score_case(case, evidence[doc.id]).hit:
            raise ValueError(f"Expected passage is not present in the active source: {case.id}")
        devices[case.id] = device_id
    return devices


def run_dataset(cases: list[EvaluationCase], settings: Settings, email: str) -> EvaluationReport:
    """Preflight every case/source before paid retrieval; close partially created resources."""
    cases = validate_cases(cases)
    require_rag(settings)
    with ExitStack() as resources:
        engine = create_database_engine(settings)
        resources.callback(engine.dispose)
        db = resources.enter_context(Session(engine))
        user = db.scalar(select(User).where(User.email == email.strip().lower()))
        member = db.get(HouseholdMember, user.id) if user else None
        if user is None or member is None:
            raise ValueError("Choose an existing local account with a household")
        context = AuthContext(user.id, member.household_id, "local-evaluation", "")
        devices = resolve_sources(db, context, settings, cases)
        db.commit()
        embedder = OpenAIEmbedder(settings)
        resources.callback(embedder.close)
        index = VectorIndex(settings)
        resources.callback(index.close)
        rows: list[CaseResult] = []
        for case in cases:
            started = perf_counter()
            passages = search(
                db, context, settings, case.question, embedder, index, device_id=devices[case.id]
            )
            score = score_case(
                case, [ScoringPassage(page_number=p.page_number, text=p.text) for p in passages]
            )
            rows.append(
                CaseResult(
                    id=case.id,
                    hit=score.hit,
                    reciprocal_rank=score.reciprocal_rank,
                    seconds=round(perf_counter() - started, 3),
                    retrieved=[RetrievedScore(page=p.page_number, score=p.score) for p in passages],
                )
            )
        return EvaluationReport(
            pipeline_fingerprint=fingerprint(settings),
            top_k=settings.retrieval_top_k,
            cases=rows,
            hit_rate_at_k=sum(row.hit for row in rows) / len(rows),
            mean_reciprocal_rank=sum(row.reciprocal_rank for row in rows) / len(rows),
        )
