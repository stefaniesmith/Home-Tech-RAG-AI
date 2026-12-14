# Acme Home manual fixtures

Three original project-authored fictional owner manuals. They describe one robot vacuum with a mop attachment, one standalone
washing machine, and one countertop microwave. They contain no copied manual text,
third-party product imagery or logos. They describe fictional products and are not
instructions for operating real appliances.

These documents are evaluation fixtures. Evaluation and provenance wording is
kept in this README; the PDFs carry only “Fictional product manual” on their covers.
The longer fictional-product and real-appliance disclaimer belongs here rather
than in the product documentation.

The Markdown files in `sources/` are the authoritative editable documents. A line
containing `---` is a physical page boundary. The renderer supports paragraphs,
numbered procedure lines, two heading levels and pipe tables; it is intentionally
not a general-purpose Markdown engine. The finished selectable-text PDFs are in
`manuals/`; `manifest.json` inventories manufacturer, filename, page count
and SHA-256. This directory contains document artifacts and tooling only.

## Build and inspect

Use Python 3.13 and a dedicated development environment. From the repository root:

```sh
python3.13 -m venv /tmp/acme-fixture-venv
/tmp/acme-fixture-venv/bin/python -m pip install -r backend/evaluation/fixtures/requirements.txt
/tmp/acme-fixture-venv/bin/python backend/evaluation/fixtures/build_manuals.py
/tmp/acme-fixture-venv/bin/python backend/evaluation/fixtures/check_manuals.py --render /tmp/acme-manual-review
```

Installing dependencies requires package access; generation, extraction and
rendering thereafter work offline. Review each numbered PNG at full size and the
model overview sheets. Extracted page-order text is saved beside the images.
Review outputs are disposable and are not part of the frozen inventory.

For the additional application extraction/chunking check, use an environment with
both the backend's dependencies and these fixture requirements installed, and a
previously cached `cl100k_base` tokenizer. No provider calls are involved:

```sh
PYTHONPATH=backend/src /path/to/python backend/evaluation/fixtures/check_manuals.py --app-chunks
```

In this workspace the completed check used the existing backend environment and
the fixture-only packages in the root environment:

```sh
PYTHONPATH=.venv/lib/python3.13/site-packages:backend/src backend/.venv/bin/python backend/evaluation/fixtures/check_manuals.py --app-chunks --render /tmp/acme-manual-review
```

`Settings(_env_file=None)` prevents loading the repository environment file. The
check uses only local extraction and chunking; it does not construct clients,
perform ingestion, upload artifacts or access application data. Fixture packages
are development tools and are not added to the application dependency files or
runtime images.

## Reproducibility

ReportLab 4.4.9 uses invariant metadata, fixed document metadata and deterministic
compression. Page sizes, spacing, colours and explicit boundaries are fixed in the
generator. Helvetica and Helvetica-Bold are standard PDF fonts; no font files or
font licenses are added. Unchanged sources produced identical complete PDF bytes
and manifest bytes on repeated builds under Python 3.13. Pin the generation
requirements to reproduce these artifacts; byte identity across other ReportLab
or Python/zlib versions is not promised. PDF viewers may substitute standard fonts
slightly differently, so visual appearance can vary across viewers.

The checker rebuilds the PDFs and fails if bytes or manifest change. It verifies
hashes, page counts, metadata, printed page numbers, text bounds, preservation of
source words and table-cell extraction. The generator itself fails on page overflow.
It is not a substitute for visual or editorial review.

## Revision tracking and verification

Git history tracks changes to the sources, tooling and generated documents. The
manifest's SHA-256 identifies each exact PDF. No separate manual version numbers
are maintained in the sources, PDFs or manifest. After editing, regenerate the
PDFs and manifest together and repeat the offline checks and visual review.
Evaluation and provenance wording stays in this README; the PDFs retain only
“Fictional product manual” as their disclaimer.

The regenerated documents were checked offline on 2026-12-05. All 29 pages
were rendered and visually reviewed for covers, footers, tables and clipping.
Page counts remain unchanged. Extraction confirms that manual version labels,
evaluation wording and project-provenance wording are absent from PDF text.
All twelve tables pass source-cell comparisons, application extraction matches
direct pdfplumber extraction, and repeated builds preserve PDF and manifest bytes.

| Model | Pages | Extracted words including furniture | Tables | Chunks (500 / 75) | Boundary-check chunks (200 / 30) |
| --- | --- | --- | --- | --- | --- |
| RV100 | 10 | 2,552 | 4 | 10 | 22 |
| WM200 | 10 | 2,704 | 4 | 10 | 25 |
| MW300 | 9 | 2,151 | 4 | 9 | 22 |

Every page fits the default 500-token budget. The smaller-budget check exercises
splitting and overlap while checking token limits, Unicode preservation, page
association and retained page endings. Review images and text were written to
`/tmp/acme-manual-review-unversioned` using the inspection command above with that
output path. Current PDF SHA-256 values:

```text
MW300  8d97ea43fcf7d7c2a12bd4af520d8768138bb87a188fe6a5749ee468d786afa2
RV100  0c2274fad61e7f2587cdb169670f4b141e74301ecc4cce5e664945f459f7c4fc
WM200  32f30f072dddd9b2d86595695c6ec79da089931622018596db792cfdf0ca4e82
```
