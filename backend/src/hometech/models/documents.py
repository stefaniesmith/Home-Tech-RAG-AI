"""Plain JSON records exchanged with the bounded PDF subprocesses."""

from typing import TypedDict


class ExtractedPage(TypedDict):
    """Text from one physical PDF page; page numbers are one-based."""

    page: int
    text: str


class InspectionResult(TypedDict, total=False):
    """Inspector output contains either a page count or a public validation error."""

    page_count: int
    error: str
