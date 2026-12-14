# Data handling

A manual produces several kinds of data: original PDF bytes, extracted text,
embeddings, citations and possibly passages retained in a private conversation.
These copies serve different purposes and do not share a single deletion lifecycle.
Deleting the current manual removes it from use before every physical copy has
necessarily been removed; it does not erase previous conversations.

This guide follows that data from upload to provider calls and retained history.
It describes application behavior, not a legal privacy policy or an erasure guarantee.
Access rules are in [authentication and authorization](02-auth-and-authorization.md).

## Data inventory

| Data | Destination and purpose | Deletion/retention |
| --- | --- | --- |
| Account, password hash, household, device fields | PostgreSQL application tables | No account deletion workflow |
| Sessions/invitations | SQL token hashes and expiry; CSRF session secret | Logout revokes session; expired sessions pruned on successful login/register; no general retention scheduler |
| Original PDFs | Private SeaweedFS S3 bucket, staging then sealed key | Superseded/deleted/abandoned objects removed through retryable cleanup |
| Extracted passages | SQL document_chunks with physical page and generation | Cleanup follows publication/deletion lifecycle |
| Embeddings and filter metadata | Qdrant rebuildable collection | Obsolete generations deleted asynchronously |
| Conversation ownership/title/device context | SQL conversations | No history/account deletion API |
| Messages, tool passages, graph state, citations | PostgreSQL LangGraph checkpoints | Retained private history, including historical passages after manual deletion |
| Diagnostics | Process logs | Operator-managed retention |
| Optional trace metadata | Phoenix SQLite in phoenix_data | No automatic retention; separate trace-only removal |

## Provider boundary

Storing a PDF locally does not make the complete assistance workflow local.
Extraction runs on the application's machine; embeddings and answer generation
send selected text to the configured external provider. These paths are enabled
separately from ordinary account and document-management operations.


RAG defaults disabled. Ingestion sends extracted manual chunks to OpenAI embeddings;
search sends the search question. Chat sends packaged system instructions, selected
device context, bounded historical user/final assistant text, current messages,
tool schemas, authorized device identifying fields/manual metadata, and retrieved
passages. Device notes are excluded by the tool view. Provider responses return
through the direct SDK adapter; no separate title or summarization call is made.
Embeddings contain no original PDF bytes, but passages disclose document content.
Provider-side retention is outside this application's local deletion mechanisms.
Never put provider keys in Vite/browser configuration.

## Local versus provider flow

```mermaid
flowchart LR
    PDF[Browser PDF] --> S3[Local private storage]
    S3 --> Extract[Local pdfplumber extraction]
    Extract --> Chunks[Local SQL passages]
    Chunks --> Embed[OpenAI embeddings]
    Embed --> Vectors[Local Qdrant]
    Question[Question] --> QueryEmbed[OpenAI query embedding]
    QueryEmbed --> Retrieve[Local authorized retrieval]
    Retrieve --> Chat[OpenAI chat: instructions/history/tool passages]
    Chat --> History[Local private checkpoints]
```

Provider senders are `retrieval/embeddings.py` (chunk/query text) and
`agent/model.py` (chat context). Source-map metadata excludes passage text, but
checkpointed tool messages retain passage text. Extraction itself is local.
A missing or blank `OPENAI_API_KEY` rejects real search/chat before provider construction;
keyless registration/devices/uploads/downloads remain available. Worker startup is
explicit via the ingestion profile; stopping only the worker does not disable API
search/chat. Removing the API key does not erase any stored documents or history.
Chat and embedding model settings are independent, and all keys stay backend-only.

## Manual lifecycle and source access

Presigned PUT URLs authorize staging uploads; completion inspects actual PDF bytes
in a bounded subprocess before sealing/enqueueing. Original active PDFs remain
available while replacements process. Successful publication switches SQL references
before old vector/object cleanup. Failed replacements retain the old manual.
Deletion tombstones documents and stops current retrieval before retryable physical
cleanup. Tombstones/jobs can remain; no fixed retention duration is implemented.
See [ingestion and recovery](05-ingestion-pipeline.md).

Historical answers/checkpoints are not erased by deleting a manual. Old citations
remain visible with current availability checked, and unavailable sources lose
download controls. Fresh instructions require current retrieval under the agent's
implemented policy gates; semantic correctness still depends on the model.
Signed download URLs last 60 seconds and can remain usable until expiry. Downloads
are authorized anew when requesting a URL, not on every storage byte read.

## Logs and tracing

Ordinary diagnostics and manual spans contain metadata only. Automatic LangChain and OpenAI traces can capture prompts, messages, manual passages, and tool inputs and outputs. Treat trace storage as sensitive. IDs, timings and counts are also private operational data. See [observability](11-observability.md) for boundaries and trace deletion. Traces do not enter checkpoints and manual deletion does not erase traces.

## Local persistence

Compose stores SQL, PDFs, vectors and optional traces in `postgres_data`,
`seaweedfs_data`, `qdrant_data`, and `phoenix_data`. Ordinary `docker compose down`
preserves these volumes. Volume removal deliberately erases local data and is not
routine maintenance. No backup creation/erasure or account/history purge is
implemented. Private reference PDFs and generated reports stay excluded from Git
and Docker build contexts; users supply their own reference manuals. See the
[evaluation guide](../backend/evaluation/README.md) for artifact scope.

## Replacement and deletion outcomes

| Operation | Access removal / cleanup scheduling | Physical deletion / retained history |
| --- | --- | --- |
| Replacement pending or failed | Old active remains eligible | Old PDF/vectors retained; new accepted PDF retryable |
| Replacement publishes | Old document loses eligibility, cleanup queued | Best-effort deletion retried; history/checkpoints retained |
| Manual deletion | References cleared/tombstoned immediately, cleanup attempted | Objects/vectors may remain until successful retry; old citations unavailable |
| Device deletion | Device removed, manuals tombstoned | Conversation device FK cleared, private transcript retained |
| Abandoned upload | Expiry cleanup removes eligibility | Staging deletion rechecked after URL expiry/grace |
| Trace deletion | Independent of manual/account access | Only selected Phoenix volume removed; no history erasure |

Application SQL records are authoritative and scoped by current identity;
Qdrant points are derived and never authorize reads. Ingestion jobs/tombstones are
SQL recovery records with no automatic expiry. Retrieval reports include case IDs,
source hashes, pipeline settings, timings, and retrieved page/score metadata.
Answer run artifacts and comparison reports can also contain questions, expected
behavior, generated answers, judge reasons, model names, token usage, and errors;
error details may contain sensitive information. The live judge receives the
question, answer, expected facts, and retrieved passages. Generated reports remain
ignored local artifacts; inspect them before sharing. The checked-in example uses
fictional manuals and curated synthetic output. Test PDFs are synthetic; local
private manuals remain excluded from Git and image build contexts.
See [evaluation limits](../backend/evaluation/README.md). Storage, device, ingestion,
conversation and evaluation tests verify deterministic contracts; fake-provider
results do not establish live quality.
