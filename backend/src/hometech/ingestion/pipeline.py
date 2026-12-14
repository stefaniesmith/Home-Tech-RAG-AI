"""Versioned, page-aware text processing shared by ingestion and evaluation."""

import hashlib
import json
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import cast

import tiktoken

from hometech.core.config import Settings
from hometech.models.documents import ExtractedPage


@lru_cache(maxsize=1)
def tokenizer() -> tiktoken.Encoding:
    """Cache the tokenizer shared by chunk budgets and request/history limits."""
    return tiktoken.get_encoding("cl100k_base")


def fingerprint(settings: Settings) -> str:
    """Identify the extraction/chunk/embedding configuration for generation compatibility."""
    value = {
        "version": "pdfplumber-pages-v1",
        "size": settings.chunk_size,
        "overlap": settings.chunk_overlap,
        "model": settings.embedding_model,
        "dimensions": settings.embedding_dimensions,
    }
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def collection_name(settings: Settings) -> str:
    """Derive a stable vector collection from embedding model and dimensions."""
    model = hashlib.sha256(settings.embedding_model.encode()).hexdigest()[:12]
    return f"manuals_{model}_{settings.embedding_dimensions}"


@dataclass(frozen=True)
class Passage:
    """Represent one page-aware chunk with its exact token count and optional section."""

    page_number: int
    text: str
    token_count: int
    section: str | None = None


def chunk_pages(pages: list[ExtractedPage], settings: Settings) -> list[Passage]:
    """Greedy line/paragraph boundaries; long lines split on Unicode characters.

    Overlap is a trailing window of at most N tokens within the same page.
    No headings are inferred from capitalization or page headers.
    """
    encoding = tokenizer()
    result = []
    for page in pages:
        text = re.sub(r"[ \t]+", " ", page["text"]).strip()
        if not text:
            continue
        start = 0
        while start < len(text):
            # Binary search a Unicode-safe prefix that fits the token budget.
            low, high = start + 1, len(text)
            end = start
            while low <= high:
                middle = (low + high) // 2
                if (
                    len(encoding.encode(text[start:middle], disallowed_special=()))
                    <= settings.chunk_size
                ):
                    end = middle
                    low = middle + 1
                else:
                    high = middle - 1
            if end == start:
                raise ValueError("A character exceeded the chunk token budget")
            if end < len(text):
                # Prefer a complete line, then a word, provided the chunk is not tiny.
                boundary = text.rfind("\n", start + (end - start) // 2, end)
                if boundary < 0:
                    boundary = text.rfind(" ", start + (end - start) // 2, end)
                if boundary > start:
                    end = boundary + 1
            content = text[start:end].strip()
            # BPE token counts are not strictly monotonic across prefix boundaries.
            while len(encoding.encode(content, disallowed_special=())) > settings.chunk_size:
                end -= 1
                content = text[start:end].strip()
            if content:
                result.append(
                    Passage(
                        page["page"], content, len(encoding.encode(content, disallowed_special=()))
                    )
                )
            if end >= len(text):
                break
            # Character boundaries avoid replacement characters from partial UTF-8 tokens.
            tokens = encoding.encode(text[start:end], disallowed_special=())
            tail = (
                encoding.decode(tokens[-settings.chunk_overlap :]) if settings.chunk_overlap else ""
            )
            while tail and (
                not text[start:end].endswith(tail)
                or len(encoding.encode(tail, disallowed_special=())) > settings.chunk_overlap
            ):
                tail = tail[1:]
            start = max(start + 1, end - len(tail))
    return result


def extract_pages(data: bytes, settings: Settings) -> list[ExtractedPage]:
    """Run bounded extraction outside the API process and load its plain JSON records."""
    with tempfile.TemporaryDirectory(prefix="hometech-extract-") as directory:
        source, output = Path(directory) / "manual.pdf", Path(directory) / "pages.json"
        source.write_bytes(data)
        try:
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "hometech.ingestion.pipeline",
                    str(source),
                    str(output),
                    str(settings.max_manual_pages),
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=settings.pdf_extraction_timeout_seconds,
                check=False,
            )
        except subprocess.TimeoutExpired as error:
            raise ValueError("PDF extraction exceeded the processing time limit.") from error
        if result.returncode != 0 or not output.exists():
            raise ValueError("PDF extraction failed within the supported limits.")
        return cast(list[ExtractedPage], json.loads(output.read_text()))


def extract_file(source: str, output: str, max_pages: int) -> None:
    """Write one text record per physical PDF page within parser resource limits."""
    if sys.platform.startswith("linux"):
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (1024**3, 1024**3))
        resource.setrlimit(resource.RLIMIT_CPU, (150, 170))
    import pdfplumber

    pages: list[ExtractedPage] = []
    with pdfplumber.open(source) as pdf:
        if pdf.doc.encryption or len(pdf.pages) > max_pages:
            raise ValueError("Unsupported PDF")
        for number, page in enumerate(pdf.pages, 1):
            pages.append({"page": number, "text": page.extract_text() or ""})
            page.close()
    Path(output).write_text(json.dumps(pages))


if __name__ == "__main__":
    extract_file(sys.argv[1], sys.argv[2], int(sys.argv[3]))
