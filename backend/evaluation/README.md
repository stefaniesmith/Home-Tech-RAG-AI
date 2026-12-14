# Retrieval and answer evaluation

The evaluation suite uses fictional [Acme Home manuals](fixtures/README.md) to
measure retrieval and assess final answers. It runs separately from ordinary
backend tests and sends synthetic text to OpenAI. See the checked-in
[example model comparison](example-comparison.md) for results and limitations.

## Run

Configure PostgreSQL, S3, Qdrant and `OPENAI_API_KEY` using
backend settings. `ADMIN_DATABASE_URL` must permit CREATE/DROP SCHEMA. From
`backend/`:

```sh
uv run pytest evaluation/retrieval  # 36 retrieval questions
uv run pytest evaluation/e2e    # 3 answer scenarios
uv run pytest evaluation            # both; shares setup
```

These commands incur paid provider usage: embeddings for retrieval, plus answer
generation and judge calls for answers. Plain `uv run pytest` selects the ordinary
offline test suite, not these evaluations. Missing settings or services cause
errors. For JUnit, add `--junitxml=evaluation/results/junit.xml -o junit_family=legacy`.
Default asset paths work regardless of the working directory.

## Benchmark and lifecycle

The [retrieval dataset](retrieval/questions.jsonl) has 36 questions, 12 per
fictional manual. Every case identifies a source hash, physical page(s), and an
expected text marker. [Coverage notes](retrieval/coverage.md) document evidence
and fixture revisions. The [scenario specifications](e2e/scenarios.md)
describe 11 answer scenarios; sc-03, sc-07, and sc-11 are executable.

The shared pytest fixture validates the dataset, PDF hashes, page bounds, and
expected text after extraction/chunking before provisioning or paid requests.
It then creates an isolated PostgreSQL schema and temporary account, uploads one
manual per device, and runs ingestion synchronously. It uses application services
for upload; answer cases exercise the conversation API with an in-memory
checkpointer. A separate worker is not required.

Teardown attempts to remove the run's vectors and staging/sealed S3 objects, then
drops its private schema, including account and session. Cleanup errors fail the
run while remaining cleanup actions still execute. Forced termination can bypass
teardown. This fixture is not a general account-deletion feature.

## Retrieval metrics

A retrieval hit requires an expected page and text marker in the same passage,
ignoring text case. Each question is a pytest case. JSON and Markdown reports
include hit rate at configured k, Hit@1/3/6, mean reciprocal rank of the first
match, timing, and returned page/score metadata. A cutoff above configured top-k
is unavailable rather than estimated.

An earlier live run passed 36/36 at top-k 6: Hit@1 **80.56%**, Hit@3 **97.22%**,
Hit@6 **100%**, and MRR **0.885**. Fingerprint:
`9024fe3cd7d006e3a876f6b8cb163d1aa24e78ac3605e53488a7d3dc387def61`.
Fixed-cutoff scores were calculated from its recorded ranks. These are historical
results for that dataset and configuration, not a guarantee for a fresh run.

## End-to-end answer metrics

The `e2e/` suite runs each scenario through the conversation API and captures
the passages returned by the search tool. It uses an in-memory checkpointer and
service-level manual setup; it does not exercise the browser upload flow. DeepEval's direct **Faithfulness** and custom **G-Eval scenario
correctness** metrics use a 0.8 threshold. Missing or unavailable citations also
fail the case. **Answer Relevancy** scores whether the answer addresses the
question; its score and errors are informational and do not affect pass/fail.
The judge defaults to `gpt-4.1-mini`. Its scores and reasons are model judgments;
review them against the question and manual, especially for safety-related facts.

Compare assistant models with a fixed judge:

```sh
uv run pytest evaluation/e2e --answer-model gpt-4.1-mini \
  --answer-model gpt-6-luna --judge-model gpt-4.1-mini
```

The assistant otherwise uses `OPENAI_MODEL`. Luna uses reasoning effort `none`
for Chat Completions tool calling. The judge receives the synthetic question,
answer, expected facts and retrieved passages; DeepEval telemetry is disabled.

## Reports and comparison

Generated artifacts are ignored under `evaluation/results/`. Retrieval writes JSON
and Markdown after the batch completes; optional JUnit captures case outcomes.
Answer evaluation writes one JSON file per assistant model under a unique
`evaluation/results/answer-runs/<run-id>/` directory printed at session end.
It records questions, expected behavior, answers, scores, judge reasons, usage,
model names, benchmark metadata, and errors. A setup failure is recorded when
pytest can report it; forced termination can prevent the report. Run without
pytest-xdist because reporting is session-local.

Compare two saved answer runs without provider calls:

```sh
uv run python evaluation/e2e/compare.py \
  evaluation/results/answer-runs/RUN_A/model-1.json \
  evaluation/results/answer-runs/RUN_B/model-1.json \
  --output evaluation/results/comparison.md
```

Replace the example paths with the printed filenames. The report includes a
summary table and collapsible answers and judge reasons. It flags missing cases
and mismatched or missing judge, dataset/scenario hashes, pipeline fingerprint,
and top-k. Matching metadata alone cannot prove all conditions are equivalent.
Legacy per-case result directories can be compared, with missing provenance
marked unavailable. Judge cost is an estimate; the comparison does not estimate
assistant or embedding cost. Logs and reports can contain answer content and
errors, so review any artifact before sharing it.

Options: `--eval-dataset` and `--eval-manuals` select other inputs; `--eval-output`
sets the output basename, with answer run directories placed beside it. Explicit
relative overrides resolve from the current working directory. Answer scenarios
require the named fictional sources.

## Limits

Exact markers are narrow relevance labels: another valid passage can be scored
as a miss. The three answer scenarios and LLM judges provide exploratory evidence,
not a broad measure of accuracy. The suites do not establish unscoped device
routing, multi-turn behavior, or whether each citation semantically supports its
claim. Fictional manuals do not establish real-world performance. Ordinary tests
separately exercise deterministic authorization, validation, and failure paths.
See [testing and evaluation design](../../docs/12-testing-and-evaluation.md).
