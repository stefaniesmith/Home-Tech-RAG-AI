# Streaming

## Purpose and lifecycle

Streaming lets the browser show progress and provisional prose while tools and
the model work. It does not turn every received fragment into a saved answer.
Finalization may reject citations or discover that a manual changed, so the saved
completion is the authoritative result and can differ from the draft.

Chat uses a same-origin authenticated POST with a fetch-based Server-Sent Events
reader. No EventSource GET or credentials in URLs are required.

`POST /api/conversations/{id}/messages` accepts `{message, request_id}`. Origin,
CSRF, private ownership, configuration, throttling, and the per-conversation lock
are checked before returning the stream. Initial failures use normal HTTP errors;
after streaming starts, errors use the event contract below.

## Event contract

Every event is a JSON object in a `data: ...` frame followed by a blank line:

| Type | Payload | Behavior |
| --- | --- | --- |
| `status` | `text` | Progress such as checking devices or searching manuals. |
| `delta` | `text` | Provisional model prose appended to the current draft. |
| `complete` | `conversation` | Authoritative saved transcript and current citation availability. |
| `error` | `message`, optional `status` | Sanitized failure; discard partial prose and reload history. |

## Browser rendering and durable completion

Status and delta events describe work in progress. A new status clears the prior
draft in the UI; subsequent deltas build the current draft. Complete supplies the
whole visible conversation, including reauthorized citation metadata, so the browser
can replace the draft without reconstructing final text from fragments. Internal
tool messages and the structured provider envelope never become visible prose.

The reader preserves split UTF-8 characters and frames, requires a completion
event, and cancels its reader on cleanup. Completion replaces provisional text
rather than assuming that all streamed prose passed citation finalization.
Navigation aborts the browser fetch but does not guarantee cancellation of a
provider request already in progress. The server closes checkpointer/provider
resources and releases the conversation lock when its stream finishes.

## Retry and disconnect behavior

The request UUID identifies a submitted question within a conversation. A completed
retry replays saved history without provider construction; an incomplete retry can
repeat provider work. The mounted composer retains its retry ID for the same text,
but reload/navigation loses it. Inspect saved history after an uncertain failure,
especially if final persistence may already have succeeded. Changing text under
an existing ID is an in-stream 409; overlapping turns fail with HTTP 409 before
streaming. See [agent turn preparation](06-agent.md#streaming-retries-and-failure).

Nginx disables proxy buffering and uses a 240-second read timeout. Provider
requests time out after 60 seconds; the turn checks an elapsed budget between
streamed events. Heartbeat frames and resumable SSE offsets are not implemented.
No automatic model retry is performed after a stream failure.

## Time budgets and resource cleanup

The turn budget is cooperative, not a hard deadline. It starts on entry to the
stream generator and is checked after preparation (before owned providers are
constructed), before each graph advance, after each graph event, after graph
termination, and around final history completion. A slow final node is checked
even if it emits no event. Expiry produces the normal sanitized 503 error frame;
it may occur after an answer has been saved, so reopen history before retrying.
The graph iterator is closed on failure or generator closure; owned providers,
checkpointer connections, and the advisory lock are released in cleanup. Borrowed
test resources remain borrowed. Completed-request replay still bypasses providers.

Blocking-operation inventory:

| Operation | Bound and limitation |
| --- | --- |
| Chat SDK stream and query embeddings | 60-second SDK network-operation timeout, zero automatic SDK retries. A stream receiving data can run longer; this is not a total-turn wall-clock cap. |
| Qdrant HTTP operations | 30-second client timeout per operation. |
| Application SQL connection | 3-second connect timeout; SQLAlchemy pool checkout uses its default timeout. Queries, row locks, and commits have no application statement deadline. |
| Checkpoint PostgreSQL connection/read/write | No explicit application connect or statement deadline; database/network defaults apply. |
| Graph nodes, finalization, history read, resource cleanup | Synchronous work; elapsed checks cannot interrupt an in-flight call. Cleanup can itself take time. |
| Browser/proxy | Fetch abort stops the browser reader; Nginx's 240-second read timeout measures idle upstream reads, not total generation time. |

The elapsed check runs when execution returns to these boundaries. There is no
worker cancellation mechanism or guarantee that disconnect stops provider charges.
Offline fake-clock/failure tests in `backend/tests/test_turn_budget.py` verify
error framing and graph/provider/checkpointer/lock cleanup without real sleeps or
provider calls.

## Synthetic wire transcript

Send JSON with `Content-Type: application/json`, the session cookie, allowed Origin
and `X-CSRF-Token`. Response is `text/event-stream`, `Cache-Control: no-store`,
`X-Accel-Buffering: no`. No named `event:` fields or SSE IDs are used.
Zero or more status/delta frames precede a terminal complete or error. Replay may
complete without deltas; conversational replies without fresh sources appear only
on completion. EOF without complete is a failure; reload durable history.

Request body:

```json
{"message":"Hello","request_id":"00000000-0000-4000-8000-000000000002"}
```

Complete data-only stream (the saved reply is authoritative):

```text
data: {"type":"status","text":"Thinking…"}

data: {"type":"complete","conversation":{"id":"00000000-0000-4000-8000-000000000001","title":"Hello","device_id":null,"created_at":"2026-12-05T12:00:00+00:00","updated_at":"2026-12-05T12:00:01+00:00","messages":[{"id":"u1","role":"user","content":"Hello","turn_id":"00000000-0000-4000-8000-000000000002","citations":[]},{"id":"a1","role":"assistant","content":"Hello! What can I help you with?","turn_id":"00000000-0000-4000-8000-000000000002","citations":[]}]}}

```

With evidence, draft frames use `{"type":"delta","text":"..."}`. An error frame
uses `{"type":"error","status":503,"message":"Please try again."}` instead of
completion. Tool/provider envelopes never appear as prose. No resume offset exists.
See [data handling](04-data-handling.md) for retained checkpoint content.
