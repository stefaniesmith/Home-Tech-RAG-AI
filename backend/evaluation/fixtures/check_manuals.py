"""Offline artifact checks; optional app chunking and review-image rendering."""

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import pdfplumber

ROOT = Path(__file__).resolve().parent
parser = argparse.ArgumentParser()
parser.add_argument("--render", type=Path, help="Write review PNGs outside the fixture inventory")
parser.add_argument(
    "--app-chunks",
    action="store_true",
    help="Requires backend dependencies and cached cl100k_base tokenizer",
)
args = parser.parse_args()
manifest_bytes = (ROOT / "manifest.json").read_bytes()
items = json.loads(manifest_bytes)["manuals"]
before = {item["filename"]: (ROOT / item["filename"]).read_bytes() for item in items}
subprocess.run([sys.executable, str(ROOT / "build_manuals.py")], check=True)
assert manifest_bytes == (ROOT / "manifest.json").read_bytes(), "Manifest changed on rebuild"
if args.app_chunks:
    sys.path.insert(0, str(ROOT.parents[1] / "src"))
    from hometech.core.config import Settings
    from hometech.ingestion.pipeline import chunk_pages, extract_pages

    settings = Settings(_env_file=None, chunk_size=500, chunk_overlap=75)
if args.render:
    from PIL import Image

    args.render.mkdir(parents=True, exist_ok=True)
for item in items:
    path = ROOT / item["filename"]
    data = path.read_bytes()
    assert data == before[item["filename"]], "Rebuild changed bytes"
    assert hashlib.sha256(data).hexdigest() == item["sha256"]
    extracted = []
    with pdfplumber.open(path) as pdf:
        assert len(pdf.pages) == item["physical_page_count"]
        assert pdf.metadata["Author"] == "Acme Home"
        assert pdf.metadata["Title"] == f"Acme Home {item['model']} - Owner manual"
        assert "version" not in item
        assert pdf.metadata["Subject"] == "Fictional product manual"
        images = []
        for i, page in enumerate(pdf.pages, 1):
            text = page.extract_text()
            assert text and "\ufffd" not in text
            assert not re.search(
                r"evaluation|fixture|project-authored|operating advice|\bversion\b", text, re.I
            )
            assert f"Acme Home | {item['model']}" in text
            if i == 1:
                assert text.count("Fictional product manual") == 1
                assert "Owner manual" in text
            assert text.endswith(f"{i} / {len(pdf.pages)}"), "Wrong printed page number"
            assert all(
                0 <= c["x0"] < c["x1"] <= 612 and 0 <= c["top"] < c["bottom"] <= 792
                for c in page.chars
            ), "Text outside media box"
            extracted.append({"page": i, "text": text})
            if args.render:
                image = page.to_image(resolution=110).original.convert("RGB")
                image.save(args.render / f"{item['model']}-{i:02}.png")
                image.thumbnail((459, 594))
                images.append(image)
        # Every source word must survive extraction, including table cells.
        source = (ROOT / "sources" / f"Acme-Home-{item['model']}.md").read_text()

        def words(value):
            return re.findall(r"\w+", value)

        from collections import Counter

        missing = Counter(words(source)) - Counter(words("\n".join(p["text"] for p in extracted)))
        assert not missing, missing
        tables = sum(len(p.extract_tables()) for p in pdf.pages)
        expected_tables = sum(block.startswith("|") for block in re.split(r"\n\s*\n", source))
        assert tables == expected_tables, (tables, expected_tables)
        for source_page, pdf_page in zip(source.split("\n---\n"), pdf.pages, strict=False):
            expected = [
                block
                for block in re.split(r"\n\s*\n", source_page.strip())
                if block.startswith("|")
            ]
            for block, table in zip(expected, pdf_page.extract_tables(), strict=False):
                rows = [
                    [cell.strip() for cell in line.strip("|").split("|")]
                    for line in block.splitlines()
                    if not re.fullmatch(r"[| :\-]+", line)
                ]

                def normalize(x):
                    return re.sub(r"\s+", "", x)

                assert [[normalize(c) for c in row] for row in rows] == [
                    [normalize(c or "") for c in row] for row in table
                ], "Table cell extraction differs"

        if args.render:
            sheet = Image.new("RGB", (918, 594 * ((len(images) + 1) // 2)), "white")
            for n, image in enumerate(images):
                sheet.paste(image, ((n % 2) * 459, (n // 2) * 594))
            sheet.save(args.render / f"{item['model']}-overview.png")
            (args.render / f"{item['model']}.txt").write_text(
                "\n\n".join(p["text"] for p in extracted)
            )
    result = {
        "model": item["model"],
        "pages": len(extracted),
        "words": len(words("\n".join(p["text"] for p in extracted))),
        "extractable_tables": tables,
        "stable_rebuild": True,
    }
    if args.app_chunks:
        actual = extract_pages(data, settings)
        assert actual == extracted
        chunks = chunk_pages(actual, settings)
        assert chunks and all(
            0 < c.token_count <= 500 and 1 <= c.page_number <= len(actual) for c in chunks
        )
        assert {c.page_number for c in chunks} == set(range(1, len(actual) + 1))
        assert all("\ufffd" not in c.text for c in chunks)
        small = chunk_pages(
            actual, settings.model_copy(update={"chunk_size": 200, "chunk_overlap": 30})
        )
        assert len(small) > len(actual)
        assert all(0 < c.token_count <= 200 and "\ufffd" not in c.text for c in small)
        for page in actual:
            page_chunks = [c for c in small if c.page_number == page["page"]]
            assert all(c.text in page["text"] for c in page_chunks)
            assert page_chunks[-1].text.endswith(page["text"].strip()[-20:])
        result.update(
            boundary_check_chunks=len(small),
            chunks=len(chunks),
            multi_chunk_pages=sum(
                sum(c.page_number == p["page"] for c in chunks) > 1 for p in actual
            ),
        )
    print(json.dumps(result))
