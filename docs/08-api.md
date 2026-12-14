# API contracts

FastAPI exposes OpenAPI at `/docs`. Same-origin `/api` routes are proxied by Vite
and Nginx. No OpenAI key or model calls are required for authentication.

## Health, accounts and households

Public registration/login/preview require allowed Origin but no session. Session,
logout and household operations require authentication; logout/invitation creation
also require CSRF. Readiness/liveness are public and perform no AI calls.

| Endpoint | Behavior |
| --- | --- |
| `GET /api/health/live` | API process responds with 200. |
| `GET /api/health/ready` | Checks PostgreSQL, private S3 bucket access, and Qdrant; returns 200 or 503. |
| `POST /api/auth/register` | First name, last name, email, password, optional invitation token; creates account and session (201). |
| `POST /api/auth/login` | Email/password; rotates the current browser's session. |
| `GET /api/auth/session` | Current user, household, member count, and CSRF token; 401 if signed out or expired. |
| `POST /api/auth/logout` | Invalidates the current session and clears its cookie (204). |
| `POST /api/household/invitations` | Creates a new single-use invitation for the authenticated household (201). |
| `POST /api/invitations/preview` | Token in JSON body; returns household name and expiry, without member identities. |
| `GET /api/household/members` | Current household member names and a current-user flag, without other users' emails. |

Registration accepts `name` (1–80 nonblank characters), validated `email`
(normalized case-insensitively), and `password` (15–128 characters). Login accepts
existing passwords up to 128 characters. Validation errors do not echo submitted
passwords or tokens. Registration/login bodies reject extra fields such as user
or household IDs. Authentication responses use `Cache-Control: no-store`.

## Request conventions and protection

Request/ordinary response bodies are JSON; identifiers are UUIDs and timestamps
are ISO 8601 strings. Strict request models reject unknown fields. Successful
browser responses are validated at runtime while tolerating additional response
fields. OpenAPI `/docs` exposes complete field schemas.

Protected GETs need the session cookie. POST/PATCH/DELETE mutations require an
exact allowed Origin plus `X-CSRF-Token`, except pre-authentication registration,
login and preview, which require Origin alone. Non-browser callers supply these
headers too. Resource authorization is independent of Origin/CSRF protection;
inaccessible IDs return 404. See [authentication and authorization](02-auth-and-authorization.md)
for cookie/hash, invitation and ownership lifecycles.

Rate limits use atomic SQL counters per minute: registration 10/client address,
login 20/client address, invitation preview 30/client address, creation 10/user,
manual search 30/user and chat 20/user. Exceeded limits return 429 with
`Retry-After: 60`. Old counters are pruned on attempts; arbitrary forwarded headers
are not trusted. Deployment-specific proxy/edge throttling remains outside this
local setup.

## Device and manual endpoints

All routes require a current session. Mutations also require Origin and CSRF
protection; UUIDs never override household/personal scopes. Ownership defaults to
household at creation, and edit requests cannot transfer ownership. Device names,
manufacturer, category, optional model, notes, and icon are validated server-side.
`icon` is a nullable curated identifier (for example `microwave` or `tv-minimal`);
omitted/null means the category default. Device list/detail/create/edit responses
include it. Arbitrary identifiers, SVG markup, and URLs are rejected.

| Endpoint | Behavior |
| --- | --- |
| `GET /api/devices` | Shared household and own personal devices with manual status. |
| `POST /api/devices` | Create a device, with no manual required (201). |
| `GET /api/devices/{id}` | Authorized device details. |
| `PATCH /api/devices/{id}` | Replace editable device fields; ownership fields are rejected. |
| `DELETE /api/devices/{id}` | Remove device and manual availability; preserve conversations (204). |
| `GET /api/manuals/upload-policy` | Configured byte/page limits for the UI. |
| `POST /api/devices/{id}/manuals/upload-url` | Filename and file size → document ID, PUT URL, headers, expiry (201). |
| `POST /api/documents/{id}/complete` | Inspect uploaded bytes, seal accepted PDF, return status. |
| `GET /api/documents/{id}/download-url` | Authorized short-lived attachment download URL. |
| `DELETE /api/devices/{id}/manual` | Remove current, replacement, and unfinished manual uploads (204). |
| `DELETE /api/documents/{id}` | Cancel/dismiss an unfinished or failed upload (204). |

### Device and capability shapes

Create/PATCH editable fields are `name`, `category`, `manufacturer`, nullable
`model_number`, `notes` and `icon`; name/category/manufacturer are required.
Name/manufacturer/model are bounded to 120 characters, notes to 4,000. Create
also accepts `ownership` (household default); PATCH rejects ownership fields.

A device response adds `id`, `ownership` and nullable `manual`, `replacement`,
`upload` slots. A manual view contains `id`, `filename`, `file_size`, nullable
`page_count`, `processing_status`, nullable `processing_error`, and `created_at`.
Upload policy returns `{max_bytes,max_pages}`. Upload tickets return
`{document_id,upload_url,headers,expires_at}`; download tickets return `{url}`.

Synthetic create request:

```json
{"name":"Washer","category":"Laundry appliances","manufacturer":"Acme Home","model_number":"WM200","ownership":"household"}
```

Stored ownership identifiers and storage keys are never accepted from the client.
Document URLs are generated only after permission checks and use `no-store`
responses. The UI sends no session cookies to the S3 endpoint. Storage CORS is
configured at initialization for the explicit `APP_ORIGINS` and PUT/GET/HEAD;
credentials remain backend-only. See the [ingestion guide](05-ingestion-pipeline.md) for staging replay,
replacement, validation bounds, and cleanup behavior.


## Manual retrieval and processing retries

- `POST /api/documents/{id}/retry`: session, Origin, and CSRF required. Retries
  accepted current PDFs in failed/awaiting_processing/processing state; an existing active job
  is reused. A failed upload without validated bytes cannot be retried this way.
- `POST /api/manuals/search`: session, Origin, and CSRF required. Body:
  `{"query": "How do I clean the filter?", "device_id": null}`.
  An inaccessible device returns 404. Query length is limited to 4,000 characters
  and 1,024 tokens. Search is limited to 30 requests per minute per user. Top-k comes from backend configuration, six by default.
- Search returns `{"passages": [...]}`; each passage includes `chunk_id`,
  `document_id`, `device_id`, `device_name`, `filename`, physical `page_number`,
  nullable `section`, `text`, and cosine `score`. This endpoint generates no answer.
- Responses use `Cache-Control: no-store`. Disabled/unconfigured search returns
  503; no eligible ready manuals returns an empty list without a provider call.
- Manual states include `processing`. Failed ingestion retains the accepted
  PDF for download/retry; validation failures still require a new upload.


## Conversations

All conversation routes enforce private user ownership, including between members
of the same household. Unauthorized IDs return 404. GET responses use no-store;
POST routes require Origin and CSRF.

| Endpoint | Behavior |
| --- | --- |
| `GET /api/conversations` | Up to 100 private metadata rows, newest updated first. |
| `POST /api/conversations` | Optional `device_id`; verify device access and create metadata (201). |
| `GET /api/conversations/{id}` | Metadata and safe checkpoint transcript, with current citation availability. |
| `POST /api/conversations/{id}/messages` | `{message, request_id}`; fetch SSE stream with progress, prose, completion, or error events. |

### Conversation and history shapes

Create accepts `{}` or an optional nullable `device_id`. Metadata responses use
`{id,title,device_id,created_at,updated_at}`. Detail adds `messages`, containing only
visible user/final assistant entries with `id`, `role`, `content`, `turn_id` and
`citations`. Internal tool traffic is not exposed.

A citation contains label, chunk/document/device IDs, device name, filename,
physical page number, optional nullable section and current `available` flag.
Household member responses contain `{id,name,is_you}` and no other users' emails.

A message is nonblank, at most 8,000 characters/2,000 tokens; `request_id` is a UUID.
Chat is limited to 20 turns per minute per user. Disabled/unconfigured chat returns
503. A concurrent turn in the same conversation returns 409. Completed duplicate
request IDs replay; changing a request ID's message is rejected in the stream.
The API never accepts user/household/thread configuration from the model/client.
See [streaming](09-streaming.md) for framing, retries, and disconnect behavior.

The browser validates successful session, device/manual, upload/download ticket,
and conversation responses at runtime in `frontend/src/lib/parsers.ts` before
returning typed values. A malformed required field produces a controlled error
without including the response payload. A malformed device list is an error,
not an empty list. HTTP conversation history and SSE completion share the same
validator, including message roles and citation metadata; legacy absent/null
citation sections and additional fields remain accepted. HTTP errors retain their status, including 401 for expired sessions.

## Practical authenticated sequence

From the root, use synthetic credentials in your own disposable local account:

```sh
curl --fail-with-body -c /tmp/hometech-doc-cookie -H 'Origin: http://localhost:5173' -H 'Content-Type: application/json' -d '{"first_name":"Example","last_name":"User","email":"example@example.test","password":"example-password-only-123"}' http://localhost:8000/api/auth/register
curl --fail-with-body -b /tmp/hometech-doc-cookie http://localhost:8000/api/auth/session
```

The session response is `{user:{id,name,email},household:{id,name,member_count},
csrf_token}`. Copy its CSRF value into the next command locally (never publish it):

```sh
curl --fail-with-body -b /tmp/hometech-doc-cookie -H 'Origin: http://localhost:5173' -H 'X-CSRF-Token: REPLACE_WITH_SESSION_TOKEN' -H 'Content-Type: application/json' -d '{}' http://localhost:8000/api/conversations
```

## Status and failure behavior

| Status / event | Meaning |
| --- | --- |
| 200 / 201 / 204 | Successful read/change, creation, or bodyless deletion/logout |
| 401 | Missing/expired identity |
| 403 | Origin or CSRF failure |
| 404 | Unknown or inaccessible resource |
| 409 | Lifecycle or overlapping-turn conflict |
| 410 | Invalid, expired or consumed invitation |
| 422 | Schema or PDF validation failure |
| 429 | Rate limit reached |
| 503 | Dependency/provider unavailable or AI configuration disabled |
| SSE error | Failure after streaming began; includes sanitized message/status |

Application errors use `{"detail":"user-safe message"}`; validation errors use the same string-detail shape listing invalid field names
without submitted values. Provider response bodies are not exposed. Pre-stream
HTTP errors differ from post-start sanitized SSE errors; request-ID text conflicts
are in-stream 409. Replay is a saved result, not a new provider invocation.
See [access rules](02-auth-and-authorization.md) and [data handling](04-data-handling.md).
