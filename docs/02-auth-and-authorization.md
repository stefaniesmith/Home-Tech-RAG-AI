# Authentication and authorization

## Identity and sharing model

A household is the sharing boundary for equipment, not a shared login. Each person
has an account and one household membership. A session identifies the signed-in
person, while current membership determines access to shared resources. Personal
devices and all conversations remain tied to the individual.

For example, two members may both consult a dishwasher manual but cannot read each
other's conversations or personal phone manuals. Authentication answers who is
making the request; authorization answers whether that person can use this resource.
Both checks remain backend responsibilities regardless of what the model requests.

## Sessions and invitations

Identity comes from the HttpOnly `hometech_session` cookie, never model arguments.
Passwords use Argon2id; PostgreSQL stores SHA-256 hashes of random session and
invitation tokens. Sessions have an absolute configurable 168-hour lifetime.
Login rotates the browser's previous session; logout revokes it. Expired sessions
are rejected. Secure cookies must be enabled for HTTPS deployments.

Ordinary registration creates one household and membership atomically. Invited
registration consumes an unexpired single-use token in that same transaction,
without creating another household. Defaults are 48 hours; a failed registration
rolls consumption back. Links are copy-and-share capabilities, not email-bound.
Preview does not consume them. Existing users cannot move households. Invitations
use a URL fragment and POST preview to avoid tokens in server request URLs.

## Authentication sequence

```mermaid
sequenceDiagram
    participant B as Browser
    participant A as API
    participant S as PostgreSQL
    B->>A: Register/login + allowed Origin
    A->>S: Verify hash / commit user, membership and session hash
    A-->>B: HttpOnly SameSite=Lax cookie + CSRF JSON
    B->>A: Cookie (+ Origin/CSRF on mutation)
    A->>S: Resolve unexpired session and current membership
    A-->>B: Authorized response or 401/403/404
    B->>A: Logout + Origin/CSRF
    A->>S: Delete session
    A-->>B: Expire cookie
```

## Request boundary

`api/dependencies.py` resolves the cookie and live membership on each authenticated
request. Protected GETs require the session but no CSRF header. POST/PATCH/DELETE mutations
require an exact allowed `Origin` plus the session's `X-CSRF-Token`; public login,
registration and invitation preview require Origin alone. SameSite=Lax complements
these checks. Tokens stay in React memory; no localStorage credential is used.
Missing/expired identity returns 401; Origin/CSRF failure returns 403. Atomic SQL
rate limits return 429 (Retry-After 60). See [API contracts](08-api.md).

## Resource access and enforcement

| Resource | Access rule |
| --- | --- |
| Household devices/manuals | Current household membership |
| Personal devices/manuals | Current individual owner only |
| Conversations/history/turns | Individual user, even within a household |
| Invitations/member list | Current household; no other members' email disclosure |

Repositories apply SQL ownership scopes; inaccessible resource IDs return 404.
Runtime grants are database privileges, not tenant isolation: there is no RLS.
See [database setup](03-database.md). Device ownership cannot be transferred.

History reads authorize metadata before opening checkpoints. Every turn supplies
current server identity; checkpoints cannot restore trusted permissions. Tool
wrappers refresh live session/membership, enforce selected-device scope, then call
authorized services. Retrieval filters vectors and rechecks active SQL documents,
generation and ownership before returning SQL passage text. Finalization rechecks
cited source availability. See [agent](06-agent.md) and [tools](07-tools.md).

Upload/download URLs are short-lived storage capabilities issued only after access
checks. Browser storage requests omit app cookies; a previously issued URL can
remain usable until expiry. Deletion removes current eligibility before physical
cleanup, not historical checkpoints. See [data handling](04-data-handling.md).

Email verification, password recovery, account deletion, membership administration,
invitation revocation and deployment edge protection remain unsupported. Local
Phoenix has separate localhost-only access without application authentication;
never treat its IDs as permission credentials.

## Allowed and denied cases

| Target | Read / edit / delete / download / search / device chat |
| --- | --- |
| Own personal device and manual | Allowed |
| Another member's personal device/manual | Denied, including same household |
| Current household device/manual | Allowed to all current members |
| Unrelated household device/manual | Denied |
| Own conversation history/turn | Allowed |
| Another member's conversation | Denied, regardless of device sharing |

## Trust boundary and verification

Decision: backend access checks stay outside model reasoning. Reason: IDs and
retrieved/checkpointed content are untrusted permission claims. Tradeoff: repeated
SQL checks are required at tool, retrieval and finalization boundaries.

Verification maps to [auth integration tests](../backend/tests/test_auth_integration.py)
(Origin/CSRF, expiry, invitation races and ownership),
[device integration tests](../backend/tests/test_devices_integration.py)
(manual capabilities), [ingestion tests](../backend/tests/test_ingestion.py)
(retrieval revalidation), [conversation tests](../backend/tests/test_conversations.py)
(private history) and [tool tests](../backend/tests/test_agent_tools.py)
(live membership/session refresh). PostgreSQL tests require an explicit test URL;
these are regression contracts, not a security audit or production-readiness claim.
Implementation starts at [request dependencies](../backend/src/hometech/api/dependencies.py)
and [resource queries](../backend/src/hometech/repositories/resources.py).
