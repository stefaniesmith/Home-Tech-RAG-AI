"""Normalize citation syntax without inventing or resolving source identifiers."""

import re

GROUP = re.compile(
    r"\[(?:sources?\s*:\s*)?(S\d+(?:\s*(?:[,;]|and)\s*S\d+)*)\s*\]",
    re.IGNORECASE,
)


def normalize_citations(text: str) -> str:
    """Canonicalize [source: S1, S3] and [S1, S3] into [S1] [S3].

    Unknown identifiers are preserved for rejection by the normal availability
    checks. Arbitrary bracketed prose and page numbers are not treated as sources.
    """
    return GROUP.sub(
        lambda match: " ".join(f"[{id.upper()}]" for id in re.findall(r"S\d+", match[1], re.I)),
        text,
    )
