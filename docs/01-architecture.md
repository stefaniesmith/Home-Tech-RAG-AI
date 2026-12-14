# Architecture

Home Tech Help separates model interpretation from deterministic access and
document lifecycle rules. Chat and ingestion share services and storage, but run
through different request and worker lifecycles. The diagrams below describe the
implemented system.

## Why retrieval fits this product

The source of an operating instruction is usually a passage in an appliance manual,
not a row that can be answered by aggregation alone. The pipeline extracts passages
once, retains their physical page provenance, and embeds them for similarity search.
At question time the system retrieves relevant text for the model to explain.
This avoids sending an entire manual for every question, but retrieval can miss
useful material and generation can misinterpret it. Source references and
finalization make the result inspectable; they do not prove semantic correctness.

Structured SQL still has a central role: device ownership, current manual selection,
passage text and publication state require exact checks rather than model guesses.
This division explains why the application uses both PostgreSQL and Qdrant.

## System boundaries

```mermaid
flowchart LR
    Browser --> UI[React / Vite or Nginx]
    UI --> API[FastAPI routes and services]
    API --> SQL[(PostgreSQL application metadata)]
    API --> Graph[LangGraph assistant / tools / finalize]
    Graph --> SDK[ChatProvider / direct OpenAI SDK]
    SDK --> OpenAI[OpenAI]
    Graph --> CP[(PostgreSQL checkpoints)]
    Graph --> Retrieval[Authorized retrieval service]
    API --> Retrieval
    Retrieval --> SQL
    Retrieval --> Q[(Qdrant vectors)]
    Retrieval --> OpenAI
    API --> S3[(SeaweedFS PDFs)]
    Worker[Ingestion worker] --> SQL
    Worker --> S3
    Worker --> Q
    Worker --> OpenAI
```

## Request lifecycle

The same-origin browser sends a cookie; mutations carry Origin and CSRF. API
routes validate HTTP schemas and services/repositories enforce live resource
access. A chat request authorizes private metadata and acquires a conversation
advisory lock before streaming. LangGraph resumes checkpoint history, resets
turn evidence, invokes the model and authorized tools, then finalizes citations.
Only finalized history is authoritative; completion replaces provisional prose.
Owned clients/checkpointer and the lock are closed on completion/failure.

Uploads take a separate path: authorized staging URL → browser PUT → completion
inspection → SQL enqueue → worker lease → extraction/chunking/embedding/indexing
→ guarded publication → retryable cleanup. See [pipeline](05-ingestion-pipeline.md).

## Component responsibilities

Paths below are under `backend/src/hometech`. Services currently contain SQL and
transaction logic as well as using shared repository access helpers; this is not
a strict repository-only persistence design. Finalization also queries current
source availability directly.

| Component | Responsibility / actual code |
| --- | --- |
| HTTP | `api/routes`, `api/dependencies`: schemas, session, Origin/CSRF, transport |
| Domain services / repositories | `services`, `repositories/resources.py`: ownership and transactions |
| Graph | `agent/graph.py`, `finalization.py`: bounded orchestration and source policy |
| Model | `agent/model.py`, `history.py`, `prompts/system.md`: SDK conversion and context |
| Persistence | `agent/persistence.py`: library checkpoint setup and lifecycle |
| Retrieval | `retrieval/service.py`: vector filtering and SQL evidence validation |
| Worker | `ingestion/worker.py`, `jobs.py`: durable claims, lease and publication |
| Storage | `storage/s3.py`: private bucket and browser-reachable capabilities |
| Diagnostics | `core/tracing.py`: metadata diagnostics and optional OTLP |

## Authoritative data and conversation identity

PostgreSQL owns identity, permissions, active references and passage text. Qdrant
is rebuildable candidate indexing, never authoritative evidence. Conversation rows
hold ownership/title/device metadata; LangGraph checkpoints hold messages/state.
See [access](02-auth-and-authorization.md), [database](03-database.md), and
[data handling](04-data-handling.md).

## What crosses a boundary

The browser receives safe conversation history and citation metadata, not raw
checkpoint/tool state. The model receives current tool results, not storage or
database credentials. Qdrant returns candidates, not authoritative passage text.
The worker can prepare a generation without making it active. Each handoff has
an explicit validation/publication step because work can fail or resources can
change between operations.

For example, replacing a manual while a question is running can invalidate retrieved
sources. Retrieval reloads candidates from SQL and finalization rechecks cited
availability before saving. The answer may fall back instead of presenting a stale
reference. Historical messages are retained separately from current eligibility.

## Decisions

| Decision | Reason | Tradeoff |
| --- | --- | --- |
| PostgreSQL jobs, no separate queue | Durable enqueue shares the upload transaction; SKIP LOCKED supports claims | Polling, lease renewal and retry maintenance remain application responsibilities |
| Rebuildable Qdrant index | SQL controls ownership, text and current publication generation | Retrieval must validate candidates again; indexing is not a distributed SQL transaction |
| Explicit finalization node | Availability/citation checks happen after model output and before visible history | Provisional prose can be replaced; syntax checks cannot establish semantic grounding |
| S3-compatible SeaweedFS | Private local object storage with a prebuilt pinned `4.56` image and boto3 boundary | Hosting/security and migration to a remote S3 service need deployment configuration |

## Local runtime and initialization

Python 3.13 / Node 24 and locked uv/pnpm dependencies support reproducible installs.
Compose initialization runs migrations, checkpoint setup, runtime grants and bucket
initialization before API readiness. Worker and Phoenix are optional profiles;
all published ports bind localhost. API lifespan owns shared infrastructure clients.
