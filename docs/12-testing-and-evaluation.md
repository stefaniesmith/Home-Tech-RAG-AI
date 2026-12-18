# Testing and evaluation

Tests establish application contracts; evaluations measure retrieval and assess
answers against labelled synthetic scenarios. These need different evidence. Deterministic fake
providers make failure paths reproducible, real infrastructure exercises storage
and permission boundaries, and live embeddings test whether questions retrieve
the expected passages. Passing one layer does not establish the others.

Execution instructions live with their owning suites: [ordinary tests](../backend/tests/README.md)
and [live retrieval and answer evaluation](../backend/evaluation/README.md). This document
describes how those suites are implemented and why they are separated.

## Test boundaries and provider policy

| Layer | Implementation | Evidence |
| --- | --- | --- |
| Fast contracts | Backend pytest and frontend component/unit tests with fake providers | Validation, policy, parsing, UI state, and failure behavior |
| PostgreSQL integration | Unique disposable schemas with generated PDFs and fake embeddings | Authorization, transactions, publication, replay, locks, and checkpoints |
| Qdrant integration | Real vector server with disposable resources and fake vectors | Ownership/generation filtering and scoped vector deletion |
| Ingestion recovery | Isolated Compose stack, real upload and workers, fake embeddings | Publication, retry, and recovery across PostgreSQL, object storage, and Qdrant |
| Live retrieval evaluation | Real embeddings, temporary account, uploaded synthetic manuals | Retrieval hits and ranking against explicit evidence labels |
| Live answer evaluation | Conversation API and DeepEval judges on synthetic scenarios | Exploratory grounding, correctness, relevancy and citation availability |

The ordinary backend suite in `backend/tests/` blocks OpenAI embedding, chat, and
response calls through an autouse fixture. This keeps its results independent of
provider availability, cost, and model variation. Infrastructure tests use real
PostgreSQL and Qdrant where mocks would not establish transaction or filtering
behavior; fake vectors still keep these tests independent of semantic quality.
The [ingestion recovery tests](#ingestion-recovery-tests) exercise the upload,
worker, and publication lifecycle across separate services.

The live suite is a sibling in `backend/evaluation/`, outside default pytest
`testpaths`. It has its own fixtures. Explicitly selecting the suite with
`uv run pytest evaluation` from `backend/` runs both suites, including paid
embedding, answer-generation and judge calls, without an additional flag. The ordinary test command excludes
this suite. Missing configuration or services produce errors rather than skipped
cases. Pytest is the single evaluation entry point; validation remains an internal
setup step.

## Ingestion recovery tests

The recovery suite uses synthetic PDFs, PostgreSQL, S3-compatible storage, Qdrant,
and two worker containers. Test-only controls pause a known attempt or inject an
embedding failure; pytest runs on the host and can stop a worker in the isolated
Compose project. The production queue, lease renewal, and publication logic run
against real local services.

| Condition | Evidence checked |
| --- | --- |
| Worker remains alive | Its lease renews while the peer polls; the original attempt publishes |
| Worker dies during embedding | A peer reclaims the job after lease expiry and publishes a new generation |
| Worker dies after vector writes | Unpublished vectors remain ineligible; the peer publishes a complete generation and stale vectors are cleaned up |
| Embedding failure and exhausted retries | A transient failure retries after its scheduled time; exhausted jobs remain failed through an observation window |
| Replacement fails | The previous manual remains available; an explicit retry publishes the replacement and old vectors are cleaned up |

The suite uses fake embeddings and synthetic PDFs. Its results demonstrate local
recovery behavior; they do not establish production capacity or retrieval quality.
See the [test guide](../backend/tests/README.md#ingestion-recovery-tests) for
commands, artifacts, and workflow instructions.

## Isolation and CI decisions

Database integration tests allocate unique schemas and remove only their own
resources. The real Qdrant test similarly isolates its vector resources. Local
integration runs use dedicated disposable services rather than application
volumes, avoiding interference with a developer's accounts and manuals.

Missing test URLs cause explicit skips for optional local integration tests.
Required modes (`--require-postgres`, `--require-qdrant`) reject missing URLs and
fail if cases skip, preventing an unavailable integration tier from appearing green.
Connection errors and assertion failures remain failures.

The [quality workflow](../.github/workflows/ci.yml) defines separate backend and
frontend jobs plus required PostgreSQL and Qdrant integration jobs. The root check
script runs lint, formatting, types, and ordinary tests; it does not start services
or run the paid evaluation. Hosted workflow execution and local command results
are separate evidence. Deployment smoke checks establish startup, readiness,
initialization idempotence, and persistence; they do not measure answer quality.

## Coverage by responsibility

| Boundary | Representative tests | What they establish |
| --- | --- | --- |
| HTTP identity/resource access | `test_auth_integration.py`, `test_devices_integration.py` | Origin/CSRF, membership, scoped CRUD, PDF capabilities |
| Document lifecycle | `test_ingestion.py`, `test_storage.py` | Lease/publication, replacement/deletion, filtering and storage contracts |
| Agent/context/provider | `test_agent_tools.py`, `test_agent_history.py`, `test_reply_adapter.py` | Strict tools, fresh auth, history budgets, SDK parsing over fake transport |
| Finalization/turn lifecycle | `test_answer_policy.py`, `test_turn_budget.py`, `test_conversations.py` | Citation gates, cleanup, replay, locking and private history |
| Evaluation implementation | `test_evaluation.py` | Dataset preflight, deterministic scoring, report validation, and resource failure paths |
| Tracing | `test_tracing.py` | Manual-span metadata suppression, lifecycle, failures and fake-provider span hierarchy |
| Frontend | `src/**/*.test.ts`, `src/**/*.test.tsx` | HTTP/SSE contracts, stream replacement, retry identity, forms, navigation, focus and citations |

Backend filenames are relative to `backend/tests/`; frontend paths to `frontend/`.
Optional [observability](11-observability.md) checks establish metadata export and
manual-span content suppression. Automatic traces may contain content. Traces
diagnose execution; they do not score correctness.

## Evaluation lifecycle

The session-scoped pytest fixture validates the full dataset before provisioning
resources or making paid requests. JSONL parsing rejects unknown fields, duplicate
IDs, conflicting source hashes, invalid pages, and over-budget questions. PDF
preflight verifies hashes, extraction, page bounds, expected text after chunking,
and containment within the supplied manuals directory. This prevents an invalid
later case from causing earlier queries to incur usage.

Setup creates a private PostgreSQL schema using the configured administrative
connection, registers a temporary account through the application service, and
creates one device per source. It uploads each PDF to S3 staging, completes the
upload, and runs ingestion synchronously. This avoids manual preparation and a
separate worker. Tables come from ORM metadata, so this setup does not verify
migrations or the browser/HTTP upload path; those have separate coverage.

Retrieval preflight then checks active, authorized sources under the current
pipeline and collection, using authoritative SQL chunks for expected evidence.
Each question is scoped to its source device. Consequently, this benchmark
isolates passage retrieval and does not test device selection.

An `ExitStack` registers cleanup alongside resource creation so failures during
setup or retrieval still release owned resources. Teardown attempts document
vector and staging/sealed object deletion, then drops the private schema,
including its account and session. External cleanup errors fail the run while
other cleanup actions continue. Forced process termination bypasses teardown;
this fixture is not a general account-deletion implementation.

## Scoring and reporting decisions

The default benchmark has 36 questions across three original fictional manuals.
Each label specifies expected physical PDF pages and a text marker. A hit requires
both an expected page and that marker in the same passage, ignoring text case.
Deterministic evidence checks avoid adding an LLM judge's cost and variability.

Hit@1, Hit@3, and Hit@6 measure the fraction of questions whose first match falls
within each cutoff. Reciprocal rank is `1 / first matching rank`, or zero for a
miss; mean reciprocal rank summarizes ordering across questions. The report also
retains hit rate at the configured retrieval depth. Cutoffs above that depth are
unavailable rather than estimated from an incomplete result list. All these
metrics use the same retrieved passages without extra provider requests.

The fixture retrieves the full dataset once before per-question assertions. Each
question becomes a separate pytest quality gate, so a miss fails its own case
without preventing scoring of the rest. Setup/query exceptions appear as pytest
errors. JSON and Markdown are written after a completed batch; interrupted batches
do not produce partial reports. Optional JUnit integrates the cases with CI tools.

Retrieval reports include the pipeline fingerprint, configured retrieval depth, query
timing, and returned page/score metadata. They exclude passage text and account
details. Validated report models reject non-finite scores and out-of-range rates.
The fingerprint helps identify pipeline changes when comparing runs; it does not
freeze provider behavior. Generated reports are ignored local artifacts; a reviewed synthetic example and
recorded results are linked from the [evaluation README](../backend/evaluation/README.md).

## Evidence limits

A labelled marker is a narrow relevance judgement: another useful passage can
be counted as a miss. Synthetic fixtures make evidence reproducible but do not
establish broad real-world performance. The `e2e/` answer suite runs three documented
single-turn scenarios through the real
conversation API. It captures search-tool passages and uses direct DeepEval
faithfulness and G-Eval correctness judges, plus a citation availability check.
DeepEval Answer Relevancy separately scores whether the response addresses the
question. It is informational and neither a low score nor a judge error changes
the existing pass/fail gate; its reason and any error type are recorded.
It does not independently establish whether each citation supports its claim,
assess unscoped routing, or score multi-turn conversations. The other documented
scenarios remain unexecuted specifications.

Ordinary tests cover the evaluator's validation, scoring, authorization, and
failure handling using generated PDFs and fake providers. A separate live audit
verified account/manual creation and post-teardown absence of the temporary
schema, S3 objects, and vectors. That recorded audit is distinct from the regular
fixture's cleanup attempts; it is not an automatic post-deletion assertion on
every run. Recorded live retrieval scores likewise describe a particular run,
not a guarantee for future configurations.


Answer evaluation stores a unique JSON run artifact per assistant model at pytest
session end, including early errors and completed judge results. A separate local
comparison command reads two artifacts and produces a Markdown table without
provider calls. It flags mismatched or missing judge, dataset/scenario hashes,
pipeline fingerprint and retrieval depth; matching metadata alone cannot establish
that all conditions are equivalent. Partial runs can omit unobserved token usage,
and forced termination can prevent artifact creation. See the
[evaluation guide](../backend/evaluation/README.md) for commands.
