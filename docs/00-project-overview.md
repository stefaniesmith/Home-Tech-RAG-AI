# Home Tech Help — Project overview

## Product

Home Tech Help is a conversational assistant for the technology and appliances
people use at home. Users keep their devices and PDF manuals together, ask
questions in everyday language, and return to earlier conversations for follow-up
help. Manual-based answers include references to the relevant document and PDF
pages so users can check the source themselves.

Typical questions include:

- “How do I clean the filter in my washing machine?”
- “What does this error code on my dishwasher mean?”
- “How do I turn on the parental controls on my TV?”
- “Which setting does the manual recommend for this task?”

These illustrate the intended use, not verified answers for particular appliances.
What the assistant can support depends on the manuals available and the model's
interpretation of the retrieved passages. When documentation is missing or the
device is unclear, the assistant is instructed to explain the limitation or ask
a clarifying question. Its current enforcement limits are described below.

The application combines document retrieval with conversation: it finds relevant
passages in accessible manuals, supplies them to the model, and presents the
answer alongside source references. Users do not need to understand embeddings,
vector search or agent tools to use it.

## Who it serves

Home Tech Help is for people who want help finding and understanding instructions
for their household equipment. A household can share appliances and their manuals,
while individuals can keep personal devices private. The interface uses familiar
screens, plain language and visible processing/error feedback to make these
workflows approachable without requiring technical knowledge.

The product centers on using the devices people already own. It does not require
a connected appliance or smart-home integration, and it does not automatically
find manuals on the internet. Users provide the documents they want to consult.

## Typical user journeys

### Add a device and make its manual searchable

A user creates an account, adds a washing machine under Devices, and optionally
uploads its PDF manual. The device can be saved without a manual. With AI
processing configured and the worker running, an accepted PDF is extracted,
chunked and indexed in the background. The UI shows its processing status and
marks it Ready after successful publication.

From device details, the user chooses Ask about this device. The conversation
carries that device context into manual search. The assistant can provide steps
with inline source badges; the user can inspect the cited filename/page references
and download the original manual. An embedded PDF viewer is not implemented.

### Ask from Home and continue a conversation

A user enters a question on Home, optionally selecting a device. Starting a
conversation does not require a registered or selected device. When no device is
selected, the assistant can look up accessible devices and search their ready
manuals; the prompt asks it to clarify when multiple devices fit. Starting without
a manual does not provide documented evidence for device-specific instructions.

The user might ask “How do I clean the filter?”, then follow with “Where is it
located?” or “I've already checked that—what does the manual say next?” The
conversation retains history for follow-ups, with a bounded selection sent to the
model. Fresh manual evidence is requested for new instructions rather than
accepting an earlier assistant answer as documentation.

The user can reopen the conversation from Activity or the sidebar after leaving
the page. Questions and final answers persist privately; sharing a device does
not share its users' conversations.

### Share household equipment while keeping personal devices private

An account normally creates a household. From Settings, a member can create and
copy an expiring, single-use invitation link for another person to register into
that household. No invitation email is sent. Existing accounts cannot use an
invitation to change households.

Members can access shared household devices and their manuals. A personally owned
device, such as a phone, is visible only to its owner. These rules apply to API
operations, retrieval and source downloads, independently of the model's choices.

### Replace a manual or recover from processing failure

A user uploads a replacement PDF from device details. The existing ready manual
stays available while the replacement processes. Successful publication switches
to the new manual; a failed replacement preserves the old one and shows recovery
controls. Failed ingestion of an accepted PDF can be retried without uploading
its bytes again. A rejected PDF requires a new valid upload.

Deleting a manual removes it from current retrieval eligibility, with physical
object/vector cleanup retried as needed. Earlier private answers remain in history;
references to unavailable source passages are marked unavailable. Deleting a
device also preserves conversation history, clearing its device association.

## Implemented capabilities

| Capability | Current behavior |
| --- | --- |
| Accounts and household sharing | Registration, sign-in/out, persistent cookie sessions, member listing and copy-and-share invitations |
| Device management | Household or personal ownership, identifying fields, notes, curated icons and optional manual |
| Manual management | Direct presigned PDF upload, bounded validation, download, replacement, deletion and processing retry |
| Background ingestion | Durable PostgreSQL jobs, page-aware extraction/chunking, embeddings, vector indexing and guarded publication |
| Authorized retrieval | Dense search across accessible ready manuals, optional device scope and SQL revalidation of passage availability |
| Conversational help | LangGraph tool loop, device lookup, manual search, configurable model, streamed progress/prose and finalized answers |
| Sources and history | Inline citation badges, grouped manual/page references, authorized downloads and private persistent follow-ups |
| Browser experience | Home, Devices, Activity, Settings and Conversation routes, responsive navigation, keyboard focus handling and safe Markdown rendering |
| Diagnostics | Metadata-only logs and optional local Phoenix traces, with tracing export disabled by default |

Accounts, devices and manual upload/download work without an OpenAI key.
Ingestion, search and chat require explicit AI configuration; the ingestion
worker is started separately. These features send text to OpenAI and can incur
usage charges. Local PDF storage does not mean all document content stays local.
See [data handling](04-data-handling.md).

## Design goals and principles

### Make manual-backed help easy to check

The product aims to turn relevant instructions into clear explanations while
keeping the original source within reach. Page-level provenance is retained
through extraction, retrieval, answer finalization and history rendering.
Missing documentation should produce an honest limitation rather than invented
instructions. Source labels and availability checks support this goal, but they
do not establish that every generated claim follows from a passage.

### Keep access and lifecycle rules deterministic

The model interprets a question and selects tools. Backend code determines identity,
ownership, search eligibility, upload validation, publication and source access.
Model-supplied IDs and old checkpoint state cannot establish current permissions.
Household sharing and personal conversation privacy remain separate boundaries.

### Make document processing recoverable

Upload acceptance, background processing and searchable publication are distinct
stages. Durable jobs and renewable leases allow retries; guarded publication
rejects stale work. Replacements retain the old active manual until the new one
is ready. Physical cleanup can fail and retry without restoring deleted content
to application access. PostgreSQL is authoritative; the vector index is rebuildable.

### Give each layer a clear responsibility

FastAPI handles HTTP boundaries, services manage application operations,
LangGraph orchestrates the conversation, and a direct OpenAI SDK adapter handles
provider-specific transport and parsing. React owns browser interaction and
rendering. Application metadata and LangGraph checkpoint history have separate
roles, avoiding a duplicate application messages table.

This separation makes retrieval, tools, provider conversion and finalization
independently testable. The application retains its direct SDK adapter; LangGraph
continues to own graph execution and persistence. Detailed rationale belongs in
the [architecture](01-architecture.md) and [agent](06-agent.md) guides.

### Bound work and make failures visible

History, output and tool usage have explicit limits. Saved completion replaces
provisional streamed prose, and request identity supports replay of completed
turns without another provider call. These mechanisms improve predictability;
the elapsed-time budget is cooperative and disconnect does not guarantee
cancellation of provider charges. Metadata-only diagnostics help investigate
execution without adding prompts or passages to traces.

## Technology stack

| Area | Implementation |
| --- | --- |
| Frontend | React, TypeScript, Vite and plain CSS |
| API and application logic | Python, FastAPI, Pydantic and SQLAlchemy |
| Conversation orchestration | LangGraph with PostgreSQL checkpoints |
| Models and embeddings | OpenAI through backend SDK adapters |
| Application database | PostgreSQL with Alembic migrations |
| Original PDF storage | SeaweedFS through an S3-compatible interface |
| Extraction and retrieval | pdfplumber, page-aware chunking and Qdrant vector search |
| Local runtime | Docker Compose, optional ingestion and observability profiles |
| Optional tracing | Automatic OpenInference and explicit OpenTelemetry spans exported to local Phoenix |

## Scope and limitations

The product provides device/manual management and conversational assistance
using uploaded documentation. Photo/voice input, smart-home integration, automatic
manual discovery, maintenance scheduling, parts ordering, product recommendations
and a separate visual troubleshooting workflow are outside the product scope.

Current limitations include scanned/image-only or encrypted PDFs, imperfect
extraction of complex layouts/tables, no email verification or password recovery,
and no account/history erasure or automatic retention workflow. Historical
checkpoints can retain passages after a source manual is deleted.

The intended answer policy requires current evidence for operating instructions.
A known implementation gap permits instructions mislabeled by the model as a
conversational reply kind to pass without that evidence. Valid citation syntax
also cannot prove semantic grounding. See [agent policy limits](06-agent.md#finalization-and-policy-limits).
The project evaluates passage retrieval and a small set of final answers on fictional
manuals. Judge-based results are limited and do not establish broad live answer
quality; see [evaluation usage and limits](../backend/evaluation/README.md).

## Testing and evaluation

Automated tests cover application behavior using fake providers, with separate
PostgreSQL and Qdrant integration suites. A synthetic benchmark evaluates passage
retrieval and a small set of final answers; its results do not establish broad
live answer quality. The [testing and evaluation guide](12-testing-and-evaluation.md)
describes coverage and limits, and the [test execution guide](../backend/tests/README.md)
provides commands and prerequisites.

## Documentation map

- [00 Project overview](00-project-overview.md)
- [01 Architecture](01-architecture.md)
- [02 Authentication and authorization](02-auth-and-authorization.md)
- [03 Database](03-database.md)
- [04 Data handling](04-data-handling.md)
- [05 Ingestion pipeline](05-ingestion-pipeline.md)
- [06 Agent](06-agent.md)
- [07 Tools](07-tools.md)
- [08 API](08-api.md)
- [09 Streaming](09-streaming.md)
- [10 Frontend](10-frontend.md)
- [11 Observability](11-observability.md)
- [12 Testing and evaluation](12-testing-and-evaluation.md)

Each topic guide explains its implementation decisions and tradeoffs. Start with
the [root README](../README.md) for local setup and screenshots.
