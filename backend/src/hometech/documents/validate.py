"""Bounded PDF inspection in a subprocess; no OCR, embeddings, or indexing."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import cast

from hometech.models.documents import InspectionResult
from hometech.services.errors import ApplicationError


def validate_pdf(data: bytes, *, max_pages: int, timeout: int) -> int:
    """Bound PDF inspection in a subprocess and translate parser failures into public errors."""
    if b"%PDF-" not in data[:1024]:
        raise ApplicationError(422, "The file is not a readable PDF.")
    with tempfile.TemporaryDirectory(prefix="hometech-pdf-") as directory:
        path = Path(directory) / "manual.pdf"
        path.write_bytes(data)
        try:
            result = subprocess.run(
                [sys.executable, "-m", "hometech.documents.validate", str(path), str(max_pages)],
                capture_output=True,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as error:
            raise ApplicationError(
                422, "This PDF took too long to inspect. Try a simpler PDF."
            ) from error
    if result.returncode != 0:
        raise ApplicationError(422, "This PDF could not be inspected within the supported limits.")
    try:
        inspection = cast(InspectionResult, json.loads(result.stdout))
    except (ValueError, UnicodeDecodeError) as error:
        raise ApplicationError(422, "This PDF could not be inspected.") from error
    if "error" in inspection:
        raise ApplicationError(422, inspection["error"])
    return inspection["page_count"]


def inspect_file(path: str, max_pages: int) -> InspectionResult:
    # The worker is disposable: parser resource exhaustion must not take down the API.
    """Inspect text availability and page count within disposable parser resource limits."""
    if sys.platform.startswith("linux"):
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (512 * 1024 * 1024, 512 * 1024 * 1024))
        resource.setrlimit(resource.RLIMIT_CPU, (15, 20))
    import pdfplumber
    from pdfminer.pdfdocument import PDFPasswordIncorrect

    try:
        with pdfplumber.open(path) as pdf:
            if pdf.doc.encryption is not None:
                return {"error": "Password-protected PDFs are not supported."}
            count = len(pdf.pages)
            if not 1 <= count <= max_pages:
                return {"error": f"Use a PDF with between 1 and {max_pages} pages."}
            for page in pdf.pages:
                text = page.extract_text() or ""
                page.close()
                if text.strip():
                    return {"page_count": count}
            return {
                "error": "This PDF has no extractable text. Scanned manuals need OCR, which is not supported yet."
            }
    except PDFPasswordIncorrect:
        return {"error": "Password-protected PDFs are not supported."}
    except Exception:
        return {"error": "The file is not a readable PDF."}


if __name__ == "__main__":
    print(json.dumps(inspect_file(sys.argv[1], int(sys.argv[2]))))
