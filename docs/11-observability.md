# Observability

Observability answers operational questions such as where a turn spent its time,
whether retrieval failed, and whether a completed request was replayed. It does
not measure whether an answer is correct. Logs and optional traces describe execution
without changing permissions, answer policy or checkpoint state.

Two channels serve different needs: ordinary diagnostics remain available without
a collector, while enabled traces connect nested operations in Phoenix. Automatic instrumentation can capture inputs and outputs for debugging.

## Ordinary diagnostics

Ordinary JSON diagnostics use the `hometech.diagnostics` logger and remain active
with tracing disabled. Turn IDs and conversation IDs correlate graph work; job IDs,
generation IDs and attempt numbers correlate worker work. Events include elapsed
milliseconds and success, failure or cancellation. Caught turn/job failures have
separate sanitized failure events. No exception messages or stack traces are
recorded by these diagnostics. Use `docker compose logs backend worker`.

## Optional local setup

Optional local [Phoenix 22.1.0](https://github.com/Arize-ai/phoenix/releases/tag/arize-phoenix-v22.1.0)
receives OTLP HTTP traces. Start only the optional service:

```sh
docker compose --profile observability up -d phoenix
```

Open http://localhost:6006. Set `TRACING_ENABLED=true` in the checkout's `.env`,
then recreate backend/worker processes. Host Python uses
`TRACING_ENDPOINT=http://localhost:6006/v1/traces`; Compose overrides that with
`http://phoenix:6006/v1/traces`. The project is `home-tech-help-local`, configurable
with `TRACING_PROJECT`. Starting Phoenix alone does not enable application export.
Tracing is false by default and creates no exporter in disabled mode. There is
no readiness dependency on Phoenix. A missing collector drops diagnostic exports;
it does not change chat or ingestion results. Phoenix `register()` configures batched export using OpenTelemetry defaults.
Shutdown drains the queue and can take time if the collector is unavailable.

## Trace boundaries and content policy

Explicit spans cover turn execution, graph advancement, assistant/tool nodes,
the direct OpenAI SDK streaming call, embedding calls, authorized retrieval,
finalization and history completion. Model configuration, counts, tool rounds and
chat token usage are recorded where available. A replay is marked `replay=true`
and does not construct a model provider. Ingestion jobs start separate root
traces; the SQL queue does **not** propagate API trace context. Trace IDs never
enter checkpoints or permission decisions. Authorization/login routes have no
automatic HTTP instrumentation.

Phoenix `register()` enables installed OpenInference instrumentors for LangGraph/
LangChain and the direct OpenAI SDK. Manual spans share the same provider and can
contain automatic spans. A chat trace may look like this (the exact hierarchy depends
on the request):

```text
turn (manual)
  graph (manual)
    LangGraph execution (automatic)
      graph.assistant (manual)
        sdk.chat (manual)
          OpenAI call (automatic)
      graph.tools (manual)
        retrieval (manual)
```

Automatic spans can include user messages, prompts, manual passages, and tool
inputs and outputs. Treat Phoenix storage as sensitive. Do not add credentials,
API keys, database URLs, or authorization headers to trace attributes. Do not
expose Phoenix publicly without authentication and access controls. HTTP and
ASGI instrumentation are not enabled. Existing manual spans and ordinary
diagnostics record selected metadata only.

Spans help locate slow retrieval, tool failures, SDK failures and finalization
work. They are diagnostic evidence, **not answer-accuracy scores**. Traces are separate from checkpoint history and are not inputs to answer policy.

## Investigating an execution

Start with `docker compose logs --tail=100 backend worker` for sanitized turn/job
events. Correlate a turn by conversation/request ID, or a job by job/generation/
attempt. With export enabled, inspect the corresponding hierarchy in Phoenix:
turn preparation/replay, graph advancement and its assistant/tool work, SDK or
retrieval boundaries, finalization and history completion. Worker jobs are separate
roots rather than children of the upload request.

A slow retrieval span suggests work in query embedding, vector search or SQL
revalidation; it does not identify a semantically bad passage. A replay without
model construction is expected. An absent trace can mean export was disabled or
lost, so it is not proof that no work ran. Collector availability is not a prerequisite for application results.

Readiness failures use separate exception logging. The metadata-only contract covers ordinary diagnostics and manual spans, not automatic spans or third-party process logs. No embedding
cost accounting, automatic retention, lossless export or queue context propagation
is implemented. See [data handling](04-data-handling.md) for retained operational data.

## Storage and stopping

Phoenix stores traces, including potentially sensitive inputs and outputs, in the
separate Compose `phoenix_data` named volume (SQLite). Treat trace content and
correlation IDs as private operational data. Local Phoenix has no application account authorization; ports
bind only to localhost. Compose explicitly sets PHOENIX_ENABLE_AUTH=false
for this local-only service; Phoenix 22 otherwise enables auth on container listeners. There is no automatic retention or expiry policy.
Application manual/conversation deletion does not delete traces.

Stop with `docker compose --profile observability stop phoenix`. Disable export
and recreate backend/worker before clearing trace storage. To clear **only**
traces, remove the stopped service container with
`docker compose --profile observability rm -f phoenix`, inspect
`docker volume ls --filter label=com.docker.compose.volume=phoenix_data`, and
remove only the volume belonging to this checkout using `docker volume rm NAME`.
Do not use `docker compose down -v`: that also removes application data.
