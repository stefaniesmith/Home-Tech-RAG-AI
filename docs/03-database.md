# Database

## Persistence model

PostgreSQL is the authoritative record of who can access a device, which manual
is active, and which passage generation can be retrieved. It also stores durable
processing jobs and private conversation metadata. Qdrant ranks candidate chunks;
its payloads do not replace SQL ownership or document state.

There are two persistence owners within PostgreSQL. SQLAlchemy models and Alembic
manage application tables. LangGraph's checkpointer manages message history and
graph state in its own tables. A conversation's UUID joins these two views without
duplicating messages in an application table. PostgreSQL 17 and psycopg are used.

## Identity, ownership and relationships

A user belongs to one household through `household_members`. Its user primary key
prevents a second membership; registration creates the account and membership in
one transaction. A household-owned device is shared by its members; a personal
device belongs to one user. A database check requires exactly one ownership field
on each device. Conversation ownership always remains individual, even when the
selected device is shared.

```mermaid
erDiagram
    users ||--o| household_members : membership
    households ||--o{ household_members : includes
    households o|--o{ devices : shared_owner
    users o|--o{ devices : personal_owner
    users ||--o{ conversations : private_owner
    devices o|--o{ conversations : optional_context
    devices o|--o{ documents : associated_manuals
    documents ||--o{ document_chunks : passages
    documents ||--o{ ingestion_jobs : processing_attempts
```

The diagram shows structural relationships; registration enforces a membership
for every new account. Device ownership is exclusive, and active/pending manual
references impose additional lifecycle rules described below. A document tombstone
can remain after its device is removed so cleanup can finish.

| Application tables | Purpose |
| --- | --- |
| `users`, `households`, `household_members` | Account identity, normalized unique email/Argon2id hash, and shared access boundary |
| `auth_sessions` | Hashed opaque session token, CSRF secret and absolute expiry |
| `household_invitations` | Hashed single-use token, creator, household, expiry and consumption time |
| `devices` | Identifying fields, exactly one owner, nullable icon, active/pending document references |
| `documents` | Staging/sealed object keys, upload expiry, inspected size/hash/pages, status and publication/cleanup metadata |
| `ingestion_jobs` | Queue state, attempt count, availability, renewable lease token/expiry, collection and fingerprint |
| `document_chunks` | Authoritative passage text, physical page, nullable section, token count and index generation |
| `conversations` | Private user ownership, optional device context, title and timestamps |
| `auth_rate_limits` | Atomic per-minute counters using hashed identity/action keys |

Ordinary registration creates “My household”. Invited registration atomically
consumes an unexpired invitation and joins its household. A duplicate email or
other registration failure rolls back both account creation and token consumption.
Existing accounts cannot transfer households. See [authorization](02-auth-and-authorization.md).

## Active and pending manuals

A device can have a ready active manual and a separate pending replacement. This
lets an upload be validated and processed without making existing help unavailable.
Completion assigns the accepted pending PDF; only successful ingestion assigns
the active reference. With no ready manual, the UI presents the pending document
as the current manual while it waits for processing.

These references also define eligibility: storing a document row or PDF alone does
not make it searchable. Published chunks must belong to the current active ready
document and its published generation. Document removal clears references; device
deletion clears document associations and conversation device references.
Tombstones retain keys and cleanup flags but cannot be downloaded through the API.

## Jobs, publication and concurrent work

Upload completion commits its pending reference and durable job together. The
worker backfills accepted pending uploads on startup and claims jobs with
`FOR UPDATE SKIP LOCKED`. A partial unique index permits only one queued/running
job per document. Default retries allow three attempts with bounded exponential
delay; exhausted ingestion can be retried explicitly.

Long parsing/embedding/network work does not hold a device row lock. Instead, the
worker renews a lease and writes into an attempt-specific vector generation. A
short publication transaction locks the device then job and verifies the lease,
tombstone and current pending/active reference before publishing chunks and
switching the active manual. A stale worker or a deletion race therefore cannot
publish merely because vector writes succeeded.

Documents record the published generation, collection, configuration fingerprint,
chunk count and separate vector/object cleanup flags. Cleanup preserves published
and running generations. Deletion removes SQL eligibility before physical cleanup;
failed cleanup leaves recovery metadata for another attempt. This is coordination
across SQL, S3 and Qdrant, not a distributed transaction. Detailed stages and
recovery actions are in [ingestion](05-ingestion-pipeline.md).

Conversation turns use a different lock: a PostgreSQL session advisory lock held
across one turn serializes access to that conversation's checkpoint state.
Overlapping turns return 409. This prevents competing turns from interleaving;
it does not grant access to an otherwise private conversation.

## Runtime privileges and tenant access

`ADMIN_DATABASE_URL` is the owner connection used for migrations, checkpoint setup
and role provisioning. The API and worker use restricted `DATABASE_URL`. The
runtime login has usage on `public` and CRUD on application tables, but no
superuser, database/role creation or schema-creation privilege. It cannot write
Alembic or checkpoint migration tables.

| Resource | Application access predicate |
| --- | --- |
| Devices/manuals | Current household OR individual personal owner |
| Conversations/checkpoint history | Current conversation user; metadata authorized before checkpoint reads |
| Retrieved passages | Current ownership, active ready document and published generation/profile |

These predicates isolate users within the shared runtime connection. Runtime
SQL grants restrict the process's database capabilities; they do not isolate
tenants. PostgreSQL row-level security is not implemented. Inaccessible resource
IDs return 404. Checkpoint state never supplies trusted current identity.

## Checkpoint ownership and history

The library owns `checkpoints`, `checkpoint_blobs`, `checkpoint_writes` and its
migration bookkeeping. Runtime has CRUD only on the three data tables. Library
tables are excluded from SQLAlchemy metadata and Alembic autogeneration; the
checkpointer's own setup command initializes them before runtime grants.

This lets the app authorize/list conversations using ordinary metadata while
LangGraph resumes message/tool state under the same UUID as `thread_id`. Historical
passages may remain checkpointed after manual deletion. SQL availability controls
new retrieval and citation download access, not erasure of private history.
See [data handling](04-data-handling.md) for retention limits.

## Migrations and initialization

| Migration | Application schema change |
| --- | --- |
| `0001_foundation` | Foundation baseline |
| `0002_auth_and_ownership` | Identity, households and resource ownership |
| `0003_devices_and_manuals` | Device/manual metadata and references |
| `0004_ingestion` | Durable jobs, passages and generations |
| `0005_device_icons` | Nullable `devices.icon` (`varchar(32)`); existing rows use category defaults |

Compose runs the following initialization order before the API starts. For host
commands, run from `backend` after starting infrastructure and frozen dependency
installation:

```bash
uv run alembic upgrade head
uv run python -m hometech.agent.persistence
uv run python -m hometech.db.provision
uv run python -m hometech.storage.s3
```

All four initialization steps can be repeated. The storage step creates/configures
the private bucket; it is not a database migration. Add new application tables to
ORM metadata so provisioning includes their grants. See [backend setup](../backend/README.md).

Changing bootstrap credentials in `.env` does not change an account already stored
in a PostgreSQL volume. Runtime role credentials are reapplied by provisioning;
owner account changes require a deliberate database operation. Normal shutdown
preserves volumes. Automatic tombstone retention, global index administration and
account/history erasure remain unimplemented; volume removal is not routine maintenance.
