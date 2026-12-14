# Synthetic retrieval coverage and evidence review

Reviewed 2026-12-05 against the published selectable-text PDFs: all 29 pages read
through extraction and rendered page overviews inspected. Questions were drafted
from the published content before choosing passage markers. No editable manual
sources, author notes or answer key were used. No manual artifacts were changed.
No document ambiguity, contradiction or extraction defect was identified in this
review. A PDF line break required a shorter marker for wm-11; this is a label
format constraint, not a document defect.

The fixtures have no separate version labels. Their verified PDF-byte SHA-256
values identify the exact revisions (manifest page counts also checked):

| Model | Pages | SHA-256 |
| --- | --- | --- |
| RV100 | 10 | `0c2274fad61e7f2587cdb169670f4b141e74301ecc4cce5e664945f459f7c4fc` |
| WM200 | 10 | `32f30f072dddd9b2d86595695c6ec79da089931622018596db792cfdf0ca4e82` |
| MW300 | 9 | `8d97ea43fcf7d7c2a12bd4af520d8768138bb87a188fe6a5749ee468d786afa2` |

There are 12 answerable retrieval cases per device, 36 total. “Harder” describes
conditional or compound wording, not measured difficulty. Each case's complete
local topic is available on its labeled page; passage hits still cannot certify
that an answer uses every fact on that page.

| Case | Physical page | Topic; question style; intended difficulty |
| --- | --- | --- |
| rv-01 | 3 | Dock clearance; numeric procedure; straightforward |
| rv-02 | 3 | Offline operation; capability exception; straightforward |
| rv-03 | 4 | Mapping; expectation correction; straightforward |
| rv-04 | 4 | Mapped recharge; conditional behaviour; harder |
| rv-05 | 5 | Schedules; exception; straightforward |
| rv-06 | 5 | Quiet hours; exception; straightforward |
| rv-07 | 6 | Carpet response; conditional behaviour; harder |
| rv-08 | 7 | Mop filling; prohibited material; straightforward |
| rv-09 | 7 | Mop recharge exception; symptom procedure; harder |
| rv-10 | 8 | Filter care; procedure and timing; harder |
| rv-11 | 9 | Lost position; table troubleshooting; straightforward |
| rv-12 | 10 | Storage; maintenance interval; harder |
| wm-01 | 2 | Installation; numeric constraint; straightforward |
| wm-02 | 3 | Control lock; persistence and procedure; harder |
| wm-03 | 4 | Cycle guide; table limits; straightforward |
| wm-04 | 4 | Cycle selection; exception; straightforward |
| wm-05 | 5 | Spin settings; expectation correction; straightforward |
| wm-06 | 5 | Option restriction; symptom explanation; harder |
| wm-07 | 6 | Detergent; conditional choice; straightforward |
| wm-08 | 7 | Door interlock; symptom explanation; harder |
| wm-09 | 7 | Delay semantics; expectation correction; straightforward |
| wm-10 | 8 | Drum care; interval and procedure; harder |
| wm-11 | 9 | Drain filter; stop condition; harder |
| wm-12 | 10 | Fault code; table troubleshooting; straightforward |
| mw-01 | 2 | Placement; numeric constraint; straightforward |
| mw-02 | 3 | Pause; resumption exception; straightforward |
| mw-03 | 3 | Control lock; symptom procedure; straightforward |
| mw-04 | 4 | Power guide; table numeric lookup; straightforward |
| mw-05 | 4 | Time extension; mode exception; harder |
| mw-06 | 5 | Defrost; numeric rejection and alternative; harder |
| mw-07 | 5 | Defrost; symptom procedure; harder |
| mw-08 | 6 | Containers; table restriction; straightforward |
| mw-09 | 7 | Turntable care; unsupported method; straightforward |
| mw-10 | 7 | Waveguide cover; stop condition; harder |
| mw-11 | 8 | Timer; concurrency restriction; straightforward |
| mw-12 | 9 | Specifications; table distinction; harder |

## Validation and scoring limits

Offline inspection passed all 36 cases, with 10 / 10 / 9 pages and chunks for
RV100 / WM200 / MW300 at the default 500-token size and 75-token overlap.
The pipeline fingerprint was
`9024fe3cd7d006e3a876f6b8cb163d1aa24e78ac3605e53488a7d3dc387def61`.
This fingerprint includes extraction version, chunk settings, embedding model and
dimensions; it does not mean embeddings were generated. Reports stay ignored in
`backend/evaluation/results/`. A second inspection used `Settings(_env_file=None)` and
forbade embedder, vector-index and database construction with raising mocks.
All manifest hashes/page counts and all marker-page associations were checked
against actual PDF bytes and application chunks.

Table-derived labels were reviewed against the visible table and extracted row:
wm-03 (Wool load, temperatures, spin), wm-12 (D04/action), mw-04 (P70/output),
mw-08 (ceramic/metallic trim), mw-12 (electrical input), and rv-11
(Position lost/action). At current settings each page is a single chunk. A hit on
one short marker therefore does not prove correct table interpretation or support
for the whole answer; wm-03, for example, needs the row's load AND spin values.

Alternative relevant passages were assessed explicitly:

| Cases | Alternative evidence and possible false misses |
| --- | --- |
| rv-02 | p10 lists connectivity but not the offline-button exception; it is only partial evidence. |
| rv-09 | p5 says the carrier blocks schedules, but p7 is needed for the low-battery mop recovery. |
| rv-10 | p2 identifies washable/non-washable filters; p8 adds drying and refitting. p2 alone is partial. |
| rv-11 | p4 gives the full lost-position recovery in prose; the p9 table marker will miss that useful passage. |
| wm-02 | p3 has lock procedure and persistence; p7 only requires unlocking before pause. |
| wm-03 | p5 states Wool's default spin but not load; p4 provides both. |
| wm-08 | p3 explains the door symbol, but p7 supplies the conditional reasons it stays locked. |
| wm-10 | p4 says Drum Clean must be empty, but p8 adds frequency. |
| wm-11 | p7 refers to cooled-water filter access; p9 supplies the blocked emergency-hose stop condition. |
| wm-12 | p5 discusses unbalanced-load recovery without naming D04; p10 explicitly links code to action. |
| mw-02 | p9's “Cooking paused” row gives a valid resume procedure; only the p3 marker is scored. |
| mw-03 | p9 gives a valid LOC unlock in a table; its different wording/page scores as a miss. |
| mw-08 | p2's prohibition on metal also supports rejecting a metallic rim; only p6 is labeled. |
| mw-10 | p2 says leave the fixed cover in place, but p7 explicitly requires service for burning. |
| mw-12 | p4 distinguishes nominal output from input, while p9 supplies the actual input rating. |

Other cases have their direct complete support on the labeled page; there may
still be unenumerated relevant passages. No alternate-page list was padded with
pages that lack the same marker. The scorer accepts any one matching passage,
not all pages or all facts. Multi-section requirements remain in the future
scenario specifications. Smaller chunks can separate relevant facts or break a
marker: revalidate after pipeline or PDF changes.

Coverage is curated and limited: setup, care, constraints, faults and exceptions,
with some overlap in concepts across devices. It does not comprehensively test
every safety instruction, option, language, device type, OCR, retrieval routing,
conversation behaviour, refusal, answer completeness or answer correctness.
Controlled original fictional documents do not establish broad real-world
relevance. At the time of this coverage review, no live scores were claimed and
all 11 scenarios were specifications. Three scenarios were subsequently added to
the answer suite; see the [evaluation guide](../README.md) for current coverage and
the recorded example.

The acceptance command was run as documented in the evaluation README, with
`UV_CACHE_DIR=/tmp/hometech-eval-uv-cache` and `uv run --offline` in this sandbox
because the usual uv cache is outside its permitted write paths. Existing cached
backend dependencies were sufficient; no dependency or service changes were needed.
`backend/.venv/bin/pytest backend/tests/test_evaluation.py -q` finished with
44 passed and 15 skipped (PostgreSQL integration cases require
`TEST_DATABASE_URL`).
No live API, embedding, ingestion or chat calls were made.
