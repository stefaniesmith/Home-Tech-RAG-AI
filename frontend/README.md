# Home Tech Help frontend

The frontend turns backend devices, manual states and conversation history into
an interactive workspace. It manages navigation, forms and streamed drafts; the
backend remains authoritative for access, final answers and source availability.
React, TypeScript, Vite and plain CSS provide the UI. Use Node 24 and pnpm 11.15.0.

## Run and check locally

From `frontend`, with host backend/infrastructure running:

```bash
pnpm install --frozen-lockfile
pnpm dev
pnpm check
```

## Host and container boundary

Vite proxies `/api` to `http://localhost:8000`. To change it, set
`VITE_API_TARGET` in `frontend/.env.local`. Restart Vite after changing it.
The Docker frontend uses Nginx with the same `/api` contract.

## Workflow and rendering boundaries

The UI includes accounts, household invitations, device management, and manual
upload/download/replacement/deletion. PDF uploads go directly to private S3
storage using a presigned URL; app session cookies are omitted from storage
requests. Manual statuses refresh during ingestion and failed processing can be retried.
Home, Devices, Activity, Settings, and dedicated conversations use browser
paths. Chat uses authenticated fetch SSE, persistent transcripts, and citations;
standalone retrieval remains available through the API.

Quality verification: from the repository root, run `sh scripts/check.sh` after
frozen dependency installs. See [testing prerequisites and integration commands](../docs/12-testing.md).

Host mode: start backend/infrastructure as described in the root README, then run
these commands from `frontend`. Container mode: `docker compose up --build -d`
from the root builds assets and serves Nginx on port 5173; stop that frontend
before starting Vite on the same port. No browser provider key is required.
`pnpm check` runs lint, formatting, tests, TypeScript and production build.
Feature controllers live in `src/features`; `useConversationStream` owns fetch
SSE lifecycle, `AnswerContent` renders drafts/saved Markdown, and `ManualSources`
handles authorized citation downloads. See [frontend](../docs/10-frontend.md),
[API](../docs/08-api.md) and [streaming](../docs/09-streaming.md).
