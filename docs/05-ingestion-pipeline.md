# Manual uploads and ingestion pipeline

The pipeline turns a private PDF into page-aware, permission-checked evidence.
Upload acceptance and searchable publication are separate commits: a valid PDF
can be stored and downloaded before any provider work runs.

## Pipeline stages

```mermaid
flowchart LR
    Upload[Presigned staging upload] --> Validate[Bounded PDF inspection]
    Validate --> Enqueue[Seal PDF / SQL enqueue]
    Enqueue --> Claim[Worker claim / renewable lease]
    Claim --> Extract[Extract and chunk by page]
    Extract --> Embed[Embed and index attempt generation]
    Embed --> Publish[Guarded SQL publication]
    Publish --> Cleanup[Retry object/vector cleanup]
```

## Why acceptance and publication are separate

A successful browser upload means bytes reached storage; it does not establish
that those bytes are a readable manual or that their index is complete. Completion
validates and seals the PDF, then commits a durable job. A worker does the expensive
extraction and provider work later. The app can acknowledge storage without holding
a browser request open throughout ingestion, and a replacement need not interrupt
access to an already ready manual.

## Upload and validation

Use pdfplumber (MIT) for PDF inspection and page-based extraction. It
provides text and layout information without requiring the application to adopt
a copyleft licence. Package-supplied license files remain in installed
distributions. Extraction quality depends on the PDF layout; tables and complex reading orders
are not guaranteed to be preserved.

The browser uploads directly to private S3-compatible storage using a five-minute
presigned PUT to a backend-generated staging key. The signature binds the declared
length and PDF content type. The completion endpoint authenticates and authorizes
the document again, checks stored size, downloads at most the configured limit,
and validates the actual bytes. A disposable subprocess opens the PDF, rejects
encryption, checks the page limit, and requires some extractable text. Scanned,
image-only PDFs are rejected; OCR is not supported. This is format inspection, not a
malware-sanitization claim.

Defaults are 25 MiB (26,214,400 bytes), 500 pages, and a 20-second inspection
wall-clock timeout. Linux additionally limits the parser subprocess to 512 MiB
of address space and 15/20 seconds of CPU time. PDF parsing does not run inside
the API process. Accepted files are re-saved from the inspected bytes to a
separate final key. Reusing the staging URL cannot mutate the accepted PDF.
SHA-256 and page count are stored with document metadata.

## Manual lifecycle

- Uploaded, validated PDFs begin `awaiting_processing`; they are not searchable until ingestion publishes them.
- `devices.pending_document_id` refers to the accepted PDF awaiting ingestion.
  With no ready manual, the UI presents this as the current manual.
- A new pending upload replaces the old pending PDF only after validation succeeds.
- `devices.active_document_id` is reserved for a successfully ingested manual.
  If one exists, it stays active while a replacement awaits processing. Ingestion
  switches it atomically after successful indexing; the upload API never does so.
- Failed replacements preserve the previous manual. Completion is idempotent;
  a validation failure requires a new upload. Failed ingestion can retry the sealed PDF.
- One unexpired unfinished upload per device is allowed. It can be completed or
  cancelled explicitly. Validation failure is shown beside the existing manual.

Deletion clears manual availability in PostgreSQL immediately and attempts S3
cleanup afterward. Device deletion preserves conversations and clears their
device foreign key. Document tombstones retain storage keys so physical cleanup
can be retried even after a device is gone. All lifecycle changes lock the device
first, preventing an in-flight completion from resurrecting deleted content.
Downloads require current permission and an active/pending document reference.
Previously issued download URLs are capabilities valid for up to 60 seconds;
physical deletion normally invalidates them sooner.

## Cleanup

The API performs best-effort cleanup after successful completion, rejected validation, and deletion.
Run retry/abandoned-upload cleanup from `backend` with:

```bash
uv run python -m hometech.documents.cleanup
```

Or from the repository root:

```bash
docker compose exec backend uv run --no-sync python -m hometech.documents.cleanup
```

Cleanup is idempotent and processes up to 100 candidate records per invocation.
Failures leave retryable metadata. Staging cleanup is checked again after the
upload URL expires plus a 60-second grace period, because an unexpired URL can be
replayed after an earlier deletion. Expired unfinished uploads are made unavailable
and their objects removed. Tombstones are retained; automatic metadata retention
policies are not implemented. The optional worker retries S3 and vector cleanup each
processing loop. Failed vector cleanup keeps a separate retry flag. Stale vectors
cannot authorize content: retrieval checks the published generation in PostgreSQL.

## Worker extraction and indexing

A lease gives one attempt temporary authority to finish a job. Each attempt writes
a distinct generation so partial or stale work can be discarded without damaging
the active manual. Publication is the point at which the completed generation
becomes usable; external writes before that point are preparation, not availability.

The separate worker uses PostgreSQL jobs claimed with `FOR UPDATE SKIP LOCKED`.
Defaults: three attempts, exponential delay starting at five seconds, a 15-minute
renewable lease, and a two-second idle poll. Failed jobs require explicit retry
once attempts are exhausted. Startup discovers accepted PDFs from before the
queue migration. Ordinary application startup never runs the worker.

The worker verifies the sealed PDF hash, then extracts every page in a disposable
pdfplumber subprocess. Default extraction timeout is 180 seconds; Linux limits
address space to 1 GiB and CPU time to 150/170 seconds. Page numbers are physical
PDF page numbers starting at 1, which may differ from printed page labels.
Empty pages are skipped, while scanned sections in mixed PDFs remain unavailable.

Page-local chunks keep each retrieved passage tied to a physical source page.
Overlap retains nearby context across chunk boundaries, at the cost of some repeated
text and embedding work. This does not repair extraction order or make complex
tables semantically reliable.

Chunking uses `cl100k_base`, targeting at most 500 tokens with up to 75 trailing
overlap tokens. It prefers line boundaries, then word boundaries, and never
crosses pages. Long lines split on Unicode character boundaries. Sections are
nullable rather than guessed from page headers. Repeated headers, two-column
reading order, and complex tables are known extraction limitations. The public
tokenizer vocabulary is cached during image build; chunking makes no API calls.
Host-run tokenization downloads that static vocabulary on its first use.

`OpenAIEmbedder` is a replaceable boundary using `text-embedding-3-small`, 1,536
dimensions by default, with bounded batches and no SDK-level retries. Only the
worker/retrieval service calls it. The worker retries transient failures; a retry
may repeat embedding usage if an earlier attempt failed after the provider call.
No embeddings are produced by upload completion.

Qdrant collections are named by model/dimension, use cosine similarity, and have
keyword indexes on household, personal owner, device, document, and index generation
before ingestion. Payloads contain filter metadata; text remains in PostgreSQL.
Every attempt uses a unique generation, with deterministic chunk IDs within that
attempt. All acknowledged vectors must be present before a single PostgreSQL
transaction publishes the generation and replaces the old active manual.

A configuration fingerprint covers extractor/chunker version, size/overlap,
embedding model, and dimensions. Retrieval only uses matching published profiles.
Changing settings never silently re-embeds ready manuals; re-upload them for a new
profile. Queued jobs for outdated settings are cancelled and rediscovered under
the new configuration. Bump the extractor version when changing extraction logic.

## Retrieval from published generations

Search embeds the question into the same vector space and asks Qdrant for similar
chunks from eligible generations. Similarity identifies candidates, not proof that
a passage answers the question. Because permission or publication can change during
the external search, SQL eligibility is checked again before text is returned.

Search defaults to six dense results with no fixed score threshold or reranker.
It first determines authorized active ready generations in PostgreSQL, applies
household/personal and optional device filters in Qdrant, then batch-validates
returned IDs against current PostgreSQL ownership, active references, deletion,
readiness, and generation. Text is loaded only from those validated rows. A
replacement/deletion during search therefore discards stale results. No eligible
manuals means an empty result without an embedding request. No valid passages
means no evidence; the agent handles this through its current reply-kind/citation policy.

Ingestion and retrieval require a configured `OPENAI_API_KEY`.
Automated validation uses fake embeddings and blocks real OpenAI requests.
See [testing and evaluation](12-testing-and-evaluation.md) and the [evaluation dataset](../backend/evaluation/README.md).

## Recovery by stage

| Stage | Stored state / failure | Recovery owner |
| --- | --- | --- |
| Staging and validation | Expiring upload, inspected hash/pages only on acceptance; bad bytes rejected | User uploads a new valid PDF; cleanup expires abandoned keys |
| Durable enqueue | Pending reference and job committed together | Worker discovers accepted pending PDFs on startup |
| Claim/lease | Running job, attempt, renewable token and generation | Expired lease can be reclaimed; stale worker cannot publish |
| Extract/chunk/embed/index | Unique attempt generation; no active switch on partial failure | Worker retries bounded attempts, then user Retry processing |
| Publish | Device/job lock verifies lease, reference and deletion before switching | Stale/deleted attempt rejected; previous active manual preserved |
| Cleanup | Independent object/vector flags and tombstones | Worker loop or explicit cleanup command retries |

The [ingestion recovery tests](12-testing-and-evaluation.md#ingestion-recovery-tests)
exercise these worker, retry, publication, and cleanup boundaries with local services.

Deletion racing a worker prevents publication; an acknowledged vector write alone
cannot resurrect SQL eligibility. Configuration changes cancel obsolete queued
work; ready manuals need re-upload for the new fingerprint. There is no automatic
re-embedding of already ready manuals. See [data handling](04-data-handling.md).
