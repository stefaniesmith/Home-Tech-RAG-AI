# Agent

## Purpose and responsibilities

The LangGraph agent turns a question into device lookups, authorized manual
searches and a final answer. The model interprets intent and selects tools;
deterministic code controls access, retrieval eligibility, budgets, citation
validation and saved-history visibility. The default chat model is
`gpt-4.1-mini`, configurable independently of embeddings.

| Boundary | Responsibility |
| --- | --- |
| `agent/stream.py` | Authorize/resume a turn, resolve retry identity, own resources and lock, frame progress/completion |
| `agent/graph.py` | Assistant/tool loop and tool fan-out/round limits |
| `agent/model.py` | Direct SDK streaming, structured reply parsing, tool calls and refusals |
| `agent/tools.py` | Strict tool arguments, live session refresh, selected-device scope, source registration |
| Deterministic services | Device access and permission-filtered retrieval; usable independently of the graph |
| `agent/finalization.py` | Citation normalization, reply-kind policy and current source availability |
| `agent/persistence.py` | PostgreSQL checkpoint lifecycle and safe serialization configuration |

Full tool contracts are in [tools](07-tools.md). Current permissions come from
[backend authentication](02-auth-and-authorization.md), never model arguments or
checkpointed identity.

## Turn workflow

```mermaid
flowchart LR
    START --> assistant
    assistant -->|tool calls| tools
    tools --> assistant
    assistant -->|reply or round-budget fallback| finalize
    finalize --> END
```

1. The API authorizes private conversation metadata and acquires a PostgreSQL
   session advisory lock. Unknown/inaccessible IDs cannot create a graph thread.
2. Preparation reauthenticates the cookie, reads checkpoints and resolves the
   request ID before constructing owned providers. A completed retry replays
   history; a fresh/incomplete turn starts with empty sources and zero rounds.
3. The assistant calls the model with packaged instructions and selected history.
   Tool calls run through the wrappers; their JSON results return to the model.
4. Finalization normalizes source markers, applies reply-kind rules and rechecks
   cited chunks in SQL. It saves a final assistant dictionary with citations.
5. Completion reauthenticates, updates conversation activity and returns durable
   history. The browser replaces provisional prose with that result.

The assistant emits a deterministic fallback when its tool-round budget is
exhausted. At most two calls execute per round; excess calls receive failure
results. Invalid arguments and ordinary application lookup errors become sanitized
tool errors. Session expiry and service-unavailable errors (401/503) propagate to
turn failure rather than being presented as successful lookup evidence.

## Conversation state and persistence

Application conversation rows hold private ownership, title, optional device and
timestamps. The conversation UUID is also LangGraph's `thread_id`; checkpoint
tables own messages and graph state. There is no second application messages table.

| Field | Purpose / persistence | Reset / trust |
| --- | --- | --- |
| `messages` | Plain checkpoint dictionaries containing user, assistant and tool exchanges | Accumulate across turns; content is untrusted; only safe visible history is exposed |
| `turn_id` | Request UUID stored in checkpoint state | Set for a turn; reused only for the same submitted text |
| `sources` | Text-free provenance keyed by S labels, checkpointed | Empty each new turn; current SQL availability must still be checked |
| `rounds` | Tool-round count, checkpointed | Zero each new turn; bounded by backend settings |
| `answer` | Final assistant dictionary, checkpointed | Null at turn start; populated by finalization |
| `ToolContext` | Engine, auth, settings, selected device, model/embedder/index | Runtime only, borrowed by graph nodes; never serialized or restored as permissions |

Checkpoint dictionaries retain plain strings and JSON-compatible metadata rather
than provider objects. `ReplyKind` is a Python StrEnum but serializes its string
value. Unknown legacy fields are stripped at the provider boundary. The
checkpointer uses an empty custom-type allowlist and no pickle fallback; owner-only
setup and runtime grants are described in [database](03-database.md).

Historical tool messages may retain passages. Removing a manual stops new
retrieval but does not erase checkpoints or historical answers. History annotates
citations with current availability; unavailable sources have no download action.
See [data handling](04-data-handling.md). Citation downloads retrieve the authorized
original PDF; inline PDF preview/page navigation is not implemented.

## Prompt and model context

`agent/prompts/system.md` is a packaged UTF-8 resource. Its loader validates named
reply-kind/device slots and substitutes them without interpreting literal JSON
braces. The prompt instructs device clarification when needed, fresh retrieval
for operating instructions and an honest response when documentation is insufficient.
These instructions guide the model; the policy limits below describe enforcement.

`agent/history.py` selects a contiguous suffix of complete user/finalized-assistant
pairs, with matching turn IDs (including legacy pairs with both IDs absent).
Abandoned questions, incomplete drafts and historical tool results are excluded.
If a recent pair exceeds the remaining budget, selection stops rather than skipping
to older pairs. Full checkpoint history is retained independently of model context.

The default 6,000-token historical-text budget excludes system text, tool schemas,
the provider envelope and all current-turn messages. Current tool calls/results
remain intact. Only `role`, `content`, `tool_calls` and `tool_call_id` are sent for
stored messages; citation metadata, reply kinds and checkpoint fields stay local.
This is not a total provider-request token cap. Summarization and long-history
pagination are not implemented.

| Limit | Current default / fixed bound |
| --- | --- |
| User question | 8,000 characters and 2,000 tokens |
| Model output | 1,200 tokens |
| Historical text | 6,000 tokens |
| Tool execution | Four rounds, at most two calls per round |
| Turn elapsed budget | 180 seconds, cooperative |
| SDK network operations | 60-second timeout, no automatic SDK retries |

Titles derive from the first question; no separate title/summarization model call
is made. The [streaming guide](09-streaming.md) inventories blocking operations
that can overrun the cooperative budget.

## Finalization and policy limits

The same model response supplies structured `{kind, text}`. Finalization
normalizes `[source: S1, S3]` and `[S1, S3]` into separate markers; it never invents
source IDs. References preserve first appearance, reject unknown labels and must
still be available in SQL before the answer is saved.

| Reply kind | Deterministic evidence gate |
| --- | --- |
| `manual_answer`, missing or unknown kind | Current source map and valid source markers required; no evidence produces a fallback |
| `device_information` | Requires a current-turn device tool result containing a JSON list, including an empty list; otherwise uses the manual-answer gate |
| `clarification`, `unavailable_information`, `social` | No manual-evidence gate |

The intended policy requires fresh evidence for actual manual instructions.
**Known limitation:** instructions mislabeled as conversational kinds can pass
without evidence. Neither valid markers nor a model-selected kind proves claim
support. The device lookup gate also does not verify each statement against the
returned devices.

[Policy tests](../backend/tests/test_answer_policy.py) characterize these branches,
historical versus fresh evidence and source removal with offline doubles. They
are deterministic regressions, not measured answer-quality evaluations.

## Streaming, retries and failure

The SDK parses the structured stream and emits only its text field, never the JSON
envelope. The graph withholds draft deltas until current-turn sources exist;
conversational replies without sources appear on completion. Drafts remain
provisional and can be replaced by finalization. See the exact
[wire contract](09-streaming.md).

A completed request ID replays saved history without constructing providers.
Reusing it with different text produces an in-stream 409. An incomplete retry
removes prior messages for that ID and restarts from its user input without stale
tool evidence; it can repeat provider usage. The mounted composer retains retry
identity, but navigation/reload loses it. Overlapping turns return HTTP 409.

Cooperative budget checks surround graph advancement and durable completion,
including graph termination without a progress event. They cannot interrupt
synchronous SDK, retrieval, SQL or checkpoint work. Failure/closure closes the graph
iterator and owned clients/checkpointer, then releases the lock. An answer may
already be saved when completion fails or expiry is detected; reopen history
before retrying. Browser disconnect does not guarantee provider-cost cancellation.

## Model integration

LangGraph owns orchestration and checkpoints. Its assistant calls the direct OpenAI
SDK through the `ChatProvider`/`ChatModel` adapter, which handles structured parsing,
text-only emission, tool and refusal handling, transport timeouts, explicit cleanup
and checkpoint-compatible conversion. SDK retries are disabled. Optional Phoenix
tracing instruments this path. [Offline SDK transport tests](../backend/tests/test_reply_adapter.py)
exercise the adapter contracts without live requests.
