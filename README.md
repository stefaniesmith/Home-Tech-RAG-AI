# Home Tech Help

<img src="frontend/public/brand/logo.svg" alt="Home Tech Help logo" width="260" />

Home Tech Help helps people understand and troubleshoot household technology
through conversations grounded in their device manuals.

## Highlights

- Ask questions and get answers with page-level manual references
- Upload and manage manuals for shared household or personal devices
- Continue private conversations with streamed responses
- Invite household members to access shared devices

## From manual to answer

Start a conversation from the home screen, or select a device to narrow your question.
The examples below use fictional Acme Home manuals.

<img src="docs/screenshots/home-screen.png" alt="Home screen with three Acme Home devices and a question box" width="1000" />

Each device has a place to manage its manual and start a conversation about it.

<img src="docs/screenshots/device-details.png" alt="Acme Home microwave details and manual management" width="1000" />

Answers include page references so you can follow up in the source manual.

<img src="docs/screenshots/cited-answer.png" alt="Answer about setting the microwave clock with a manual page reference" width="1000" />

## Architecture

A question enters through the same-origin API. LangGraph asks the model which
tools it needs; services return authorized devices and current manual passages.
Finalization checks citations before saving the answer, and the browser replaces
its provisional draft with that saved history. Upload processing runs separately
in the leased ingestion worker.

```mermaid
flowchart LR
    Browser --> API[FastAPI]
    API --> Graph[LangGraph / SDK / finalize]
    Graph --> OpenAI
    API --> SQL[(PostgreSQL)]
    Graph --> SQL
    Graph --> Retrieval[Authorized retrieval]
    Retrieval --> Qdrant
    Retrieval --> SQL
    Worker[Ingestion worker] --> SQL
    Worker --> SeaweedFS
    Worker --> Qdrant
    Worker --> OpenAI
```

The storage paths have different authority: SQL decides ownership and which manual
is current, SeaweedFS keeps the PDF, and Qdrant finds candidate passages. A vector
hit alone cannot authorize an answer. See [architecture](docs/01-architecture.md)
for those boundaries and [ingestion](docs/05-ingestion-pipeline.md) for recovery.

## Project structure

- `backend` — FastAPI application, agent, ingestion worker, services and tests.
- `frontend` — React, TypeScript and Vite interface.
- `docs` — architecture, design and operational documentation.
- `backend/evaluation` — retrieval and answer evaluations and fictional manuals.

See the [project overview](docs/00-project-overview.md).

## Run locally with Docker

Prerequisites: Docker Desktop with Compose v2, Git, and internet access for the
first build. SeaweedFS uses a pinned prebuilt container image in single-process
`weed mini` mode; no object-store source compilation is required.

```bash
cp .env.example .env
docker compose up --build -d
docker compose ps -a
```

The `init` service applies migrations, initializes checkpoint tables, provisions
the runtime database role, and creates the private `manuals` bucket if absent. Successful exit (`0`) is expected. The API starts after init;
the frontend starts once API readiness succeeds. Qdrant is checked by API
readiness. The worker creates its vector collection when it processes the first manual.

| Service | Local address |
| --- | --- |
| Home Tech Help | http://localhost:5173 |
| API documentation | http://localhost:8000/docs |
| API liveness | http://localhost:8000/api/health/live |
| API readiness | http://localhost:8000/api/health/ready |
| SeaweedFS S3 endpoint | http://localhost:8333 |
| Qdrant readiness | http://localhost:6333/readyz |
| PostgreSQL | localhost:5433 |

SeaweedFS uses `S3_ACCESS_KEY` and `S3_SECRET_KEY` from `.env`. Administrative
and filer interfaces are not published. All published ports bind to localhost. The example credentials are for
local development. PostgreSQL uses port 5433 to reduce collisions with other local databases.

```bash
docker compose logs --tail=100 init backend seaweedfs
docker compose down
```

`down` preserves the named PostgreSQL, SeaweedFS, and Qdrant volumes. Start again
with `docker compose up -d`.
Account/device/upload/download flows work without an API key. To enable paid AI
features, set your backend-only `OPENAI_API_KEY` and optionally
`OPENAI_MODEL` (default `gpt-4.1-mini`) in `.env`, then run:

```sh
docker compose --profile ingestion up --build -d
```

This enables worker ingestion and API search/chat; merely stopping the worker
does not disable API provider requests. Uploaded text and questions can leave the
machine. Read [data handling](docs/04-data-handling.md) before using private manuals.
Ordinary shutdown preserves named volumes; intentional volume removal erases data.

For host development and initialization commands, see [backend](backend/README.md)
and [frontend](frontend/README.md). The root `.env` supplies host URLs; Compose
substitutes internal service endpoints. Keep `S3_PUBLIC_ENDPOINT_URL` browser-reachable.
`APP_ORIGINS` and `PUBLIC_APP_URL` must match the app address; rerun bucket
initialization after changing origins. Example credentials and localhost bindings
are for local development. Optional [tracing setup](docs/11-observability.md) is separate.

## Checks

After frozen installs (`cd backend && uv sync --frozen`, then
`cd frontend && pnpm install --frozen-lockfile`), run from the repository root:

```sh
sh scripts/check.sh
```

This runs backend Ruff lint/format, mypy, pytest, and frontend `pnpm check`.
Integration tests use explicit disposable PostgreSQL/Qdrant prerequisites; see
[test execution guide](backend/tests/README.md). No API key is needed.
The separate [ingestion recovery suite](docs/12-testing-and-evaluation.md#ingestion-recovery-tests)
tests worker crashes, retries, and guarded publication using an isolated local stack.
The workflow defines separate fast checks and required integration jobs; hosted
execution must be confirmed in GitHub Actions. `docker compose config --quiet`
validates the application Compose configuration separately.


## Evaluation

The project evaluates retrieval and final answers separately using three original
fictional manuals. The retrieval benchmark has 36 questions with explicit page
and passage markers; the answer suite uses three scenarios, pytest, and DeepEval
judges for faithfulness, scenario correctness, and informational relevancy.
Fixtures create a temporary account, ingest manuals, and attempt cleanup after
runs. These are opt-in live evaluations with paid provider calls.

An exploratory [model comparison](backend/evaluation/example-comparison.md)
recorded GPT-4.1 mini passing 2/3 answer cases and GPT-6 Luna passing 3/3, with
the same judge. It includes answers, judge reasons, and examples of missed facts
and questionable judge reasoning. Three synthetic cases and one run per model do
not establish a general model ranking. See the [evaluation guide](backend/evaluation/README.md)
for metrics, commands, and limits.

## Limitations

Ordinary automated tests establish contracts with fake providers; the small live
evaluation provides limited synthetic retrieval and answer evidence, not broad
real-world quality. The local recovery suite has completed PDF ingestion with fake
embeddings; this does not establish a successful real-provider ingestion run or
hosted CI execution. PostgreSQL/Qdrant tests require opt-in URLs.
Citation syntax and model-selected reply kinds cannot prove grounding; current
policy gaps are documented in the agent guide. Scanned/encrypted PDFs, account
recovery/deletion, history erasure and automatic retention are unsupported.
Disconnect does not guarantee cancellation of provider usage. Historical checkpoints can retain passages after source deletion. Evaluation
judges are fallible and citation availability does not prove a claim is grounded.

## Documentation

- [00 Project overview](docs/00-project-overview.md)
- [01 Architecture](docs/01-architecture.md)
- [02 Authentication and authorization](docs/02-auth-and-authorization.md)
- [03 Database](docs/03-database.md)
- [04 Data handling](docs/04-data-handling.md)
- [05 Ingestion pipeline](docs/05-ingestion-pipeline.md)
- [06 Agent](docs/06-agent.md)
- [07 Tools](docs/07-tools.md)
- [08 API](docs/08-api.md)
- [09 Streaming](docs/09-streaming.md)
- [10 Frontend](docs/10-frontend.md)
- [11 Observability](docs/11-observability.md)
- [12 Testing and evaluation](docs/12-testing-and-evaluation.md)
