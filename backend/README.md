# Home Tech Help backend

The backend handles account/resource access, the PDF lifecycle, authorized retrieval
and private conversations. FastAPI exposes those operations; LangGraph coordinates
the model and tools, while the worker processes durable ingestion jobs separately.
The same package supplies API, worker and initialization commands.

Use Python 3.13 and uv. See the [root README](../README.md) for infrastructure and
root `.env` setup. Configuration resolves that file independently of the shell's
working directory; Compose substitutes internal service URLs for containers.

## Initialize and run locally

Start PostgreSQL, SeaweedFS and Qdrant using the root setup first. From `backend`,
install locked dependencies, migrate application tables, initialize library-owned
checkpoints, grant runtime access and configure storage, in that order. These
steps prepare persistence; starting the API does not start the ingestion worker.

```bash
uv sync --frozen
uv run alembic upgrade head
uv run python -m hometech.agent.persistence
uv run python -m hometech.db.provision
uv run python -m hometech.storage.s3
uv run uvicorn hometech.main:app --reload
```

## Quality checks

These commands need installed dependencies but no live AI provider. Tests requiring
PostgreSQL/Qdrant skip without their explicit URLs; use the dedicated infrastructure
commands in the testing guide when you need evidence for those boundaries.

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest
```

## Runtime behavior and operations

`/api/health/live` checks the API process. `/api/health/ready` checks PostgreSQL,
the private manuals bucket, and Qdrant, returning 503 if a dependency is unavailable.
Configuration reads the repository-root `.env` regardless of the working directory.
Authentication, invitations, device CRUD, and PDF manual management are implemented. See
[API contracts](../docs/08-api.md) for cookie, Origin, and CSRF requirements. The optional ingestion
worker and standalone retrieval use OpenAI embeddings only when explicitly enabled.
The conversation graph uses `OPENAI_MODEL=gpt-4.1-mini`, with PostgreSQL
checkpoints initialized by the owner-only setup command above.
Run `uv run python -m hometech.ingestion.worker` after setting your local `OPENAI_API_KEY`. Set `TEST_DATABASE_URL` to an owner-capable PostgreSQL URL to run
integration tests; they use disposable schemas and do not reset app data.

Manual validation uses pdfplumber in a bounded subprocess. Installed dependencies
retain their package-supplied license files in the backend image. For retryable
manual/object cleanup, run `uv run python -m hometech.documents.cleanup`.

Set `TEST_QDRANT_URL=http://localhost:6333` alongside `TEST_DATABASE_URL` for the
real-server disposable collection test. Ordinary tests use fake embeddings and
block live OpenAI requests. Live retrieval and answer evaluation run through the separate
separate pytest suite described below; its setup validates the dataset and PDFs
before provisioning or paid requests.

Quality verification: from the repository root, run `sh scripts/check.sh` after
frozen dependency installs. See [testing prerequisites and integration commands](tests/README.md).

## Infrastructure and paid-request boundary

Migration/checkpoint/provision commands use owner credentials (`ADMIN_DATABASE_URL`);
the API/worker use restricted `DATABASE_URL`. Root `.env` is resolved by Settings
independently of cwd; Compose overrides internal service URLs. Initialization order
above matches Compose. Storage setup needs SeaweedFS, migrations need PostgreSQL;
readiness also needs Qdrant. Lint/type/offline pytest need no running services.
The worker, configured search/chat and explicit live evaluation can make paid
requests; tests block them. Stop a container worker before running a host worker
if a single processing instance is desired. Optional tracing remains disabled by
default: [observability](../docs/11-observability.md),
[data handling](../docs/04-data-handling.md).


## Live retrieval and answer evaluation

The live pytest suite is in `evaluation/`, separate from the ordinary `tests/`
suite. From `backend/`, run:

```sh
uv run pytest evaluation \
  --junitxml=evaluation/results/junit.xml -o junit_family=legacy
```

This permits paid embedding requests and requires the configured infrastructure.
Selecting `evaluation` runs the full workflow without an additional flag; plain
`uv run pytest` selects only the ordinary tests. Benchmark manuals,
datasets, scenarios, and reports also live in `backend/evaluation/`; default paths work from either directory. See the
[evaluation guide](evaluation/README.md) for setup, teardown, and report details.
