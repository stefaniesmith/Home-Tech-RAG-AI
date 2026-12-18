# Running tests

This guide contains execution commands. For implementation choices and test
boundaries, see [testing and evaluation](../../docs/12-testing-and-evaluation.md).
For paid retrieval evaluations, use the separate [evaluation guide](../evaluation/README.md).

## Quality checks and integration prerequisites

Use Python 3.13, uv, Node 24, and pnpm 11.15.0. From the repository root, install dependencies once:

```sh
(cd backend && uv sync --frozen)
(cd frontend && pnpm install --frozen-lockfile)
sh scripts/check.sh
```

The checks separate deterministic contracts from infrastructure behavior. Fake
providers make policy, parsing and failure paths repeatable without paid requests;
real SQL/vector tests exercise the persistence and filtering boundaries that a mock
cannot establish. Passing these tiers does not establish live answer quality.

The repository-root command uses explicit component directories, stops on failure, and runs
Ruff lint/format, mypy, pytest (including existing evaluation regression tests),
then frontend lint/format/tests/TypeScript/build. It does not install dependencies
or start services. If your uv cache is restricted, set `UV_CACHE_DIR` to a writable
directory. The ordinary backend test suite blocks live OpenAI embedding/chat/response
requests. Explicitly selecting the separate live suite with `pytest evaluation`
runs paid embeddings, as described in the [evaluation guide](../evaluation/README.md).

| Tier | Prerequisites | CI |
| --- | --- | --- |
| Fast checks | Frozen installs; no services or API keys | Separate backend/frontend jobs |
| PostgreSQL | Disposable PostgreSQL 17; owner-capable test URL | Required workflow job |
| Qdrant | PostgreSQL plus disposable Qdrant v1.16.3; fake vectors | Required workflow job |
| Live retrieval evaluation | Configured PostgreSQL/S3/Qdrant, RAG enabled, OpenAI key | Manual opt-in; paid requests |

Use fast checks for ordinary local changes, then opt into the infrastructure tiers
when verifying SQL/checkpoint or real vector behavior. A skipped tier is unavailable
evidence, not a passing integration check. Hosted CI status must be observed
separately from reproducing its commands locally.

Without `TEST_DATABASE_URL`, database tests explicitly skip. The real Qdrant
case also needs `TEST_QDRANT_URL`. Required modes fail for missing URLs or any
skipped cases. Connections, permissions, and assertion failures fail normally.

For local integration verification, start dedicated disposable containers (never
reuse application volumes). For example:

```sh
docker run -d --name hometech-check-pg -e POSTGRES_USER=test -e POSTGRES_PASSWORD=test -e POSTGRES_DB=hometech_test -p 127.0.0.1:55439:5432 postgres:17
docker run -d --name hometech-check-qdrant -p 127.0.0.1:56339:6333 qdrant/qdrant:v1.16.3
```

Wait for `docker exec hometech-check-pg pg_isready -U test -d hometech_test`
and `curl --fail http://localhost:56339/readyz` to succeed. From `backend`:

```sh
export TEST_DATABASE_URL=postgresql+psycopg://test:test@localhost:55439/hometech_test
export TEST_QDRANT_URL=http://localhost:56339
uv run --no-sync pytest -ra --require-postgres -k "not test_real_qdrant_filtering_and_cleanup"
uv run --no-sync pytest -ra --require-qdrant tests/test_ingestion.py::test_real_qdrant_filtering_and_cleanup
```

Tests create unique SQL schemas and Qdrant collections and remove only those
resources. PostgreSQL cases cover authorization, migrations, publication,
replay, locks, checkpoints, and evaluation contracts. The Qdrant case checks real
filtering and scoped deletion with fake embeddings. Remove only these dedicated
containers afterward: `docker rm -f -v hometech-check-pg hometech-check-qdrant`.
Do not reset the application's database or volumes.

The workflow is defined in [`.github/workflows/ci.yml`](../../.github/workflows/ci.yml); local command results
do not establish hosted GitHub Actions execution.

## Ingestion recovery tests

Install the backend's locked dependencies with `(cd backend && uv sync --frozen)`.
From the repository root, with Docker Compose available, run:

```sh
./scripts/test-ingestion-recovery.sh
```

The script runs pytest on the host and starts a uniquely named Compose project with
disposable volumes. Required service ports bind dynamically on loopback; the
workers use an internal network. It uploads a synthetic PDF through the API and
checks publication in PostgreSQL and Qdrant. The worker uses
deterministic offline embeddings; no OpenAI key is needed. Building the image
requires network access for dependencies and tokenizer data.

Each run writes JUnit outcomes, test events, container states, selected database
and vector metadata, and a summary of known service warnings under
`backend/tests/recovery/results/<project>/`. These artifacts omit raw service logs,
pytest tracebacks, document text, and credentials. The script removes its project
resources on exit; it does not use or reset the normal development volumes. The
script forwards termination signals during long-running startup commands and pytest,
then waits before collecting diagnostics and tearing down the isolated project. The
service summary records fixed categories for recognized startup errors and marks
log collection as unavailable when it fails. It scans only the last 500 log lines
per service, so it may miss errors. An error marker without a category means the
failure was not recognized; it does not include the original message.
The recovery suite is excluded from ordinary pytest collection and the script selects
it with `--run-recovery`. Pytest controls only the named workers in that project
directly through Docker Compose. The suite exercises controlled embedding and
post-index barriers, transient and exhausted embedding failures, failed manual
replacement and explicit retry, lease renewal, and worker crashes before and after
vector writes.
Crash tests kill a worker in the isolated project and verify reclaim and publication
by its peer. The suite waits for real lease expiry and takes several minutes.
Pytest has a 15-minute deadline and a skipped recovery case fails the command.

The [manual recovery workflow](../../.github/workflows/ingestion-recovery.yml) uses
the same script and uploads the diagnostics even when the test step fails. Run it
from GitHub's Actions tab using **Run workflow**, then inspect the run's artifact
and duration. It does not run automatically on pull requests; that can be
reconsidered after repeated manual runs establish its reliability and runtime.

## Integration verification

From a clean development environment:

1. `docker compose config --quiet`
2. `docker compose up --build -d`
3. Inspect `docker compose ps -a`: init exits 0, API/frontend become healthy.
4. Request `/api/health/ready` directly and via `http://localhost:5173/api/health/ready`.
5. Run `docker compose run --rm init` twice and confirm both succeed.
6. Confirm `alembic current` reports the latest migration head.
7. Write temporary markers to PostgreSQL, SeaweedFS, and Qdrant; restart the stack
   without deleting volumes; confirm markers survive, then remove only markers.
8. Stop a dependency and confirm readiness returns 503 while liveness stays 200;
   restore the dependency and confirm readiness returns 200.

Do not use `down -v` to verify persistence. It deliberately deletes stored data.

