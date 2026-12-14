"""Offline deterministic renderer for the Acme Home Markdown sources."""

import hashlib
import json
import re
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib.colors import HexColor
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph, Table, TableStyle

ROOT = Path(__file__).resolve().parent
TEAL = HexColor("#087e83")
INK = HexColor("#23343c")
STYLES = {
    "body": ParagraphStyle(
        "body", fontName="Helvetica", fontSize=11, leading=16, textColor=INK, spaceAfter=10
    ),
    "h1": ParagraphStyle(
        "h1", fontName="Helvetica-Bold", fontSize=26, leading=31, textColor=TEAL, spaceAfter=20
    ),
    "h2": ParagraphStyle(
        "h2", fontName="Helvetica-Bold", fontSize=14, leading=19, textColor=INK, spaceAfter=9
    ),
    "cell": ParagraphStyle("cell", fontName="Helvetica", fontSize=9, leading=13, textColor=INK),
}


def blocks(page):
    return re.split(r"\n\s*\n", page.strip())


def build(source):
    model = source.stem.split("-")[-1]
    text = source.read_text()
    pages = text.split("\n---\n")
    target = ROOT / "manuals" / f"{source.stem}-manual.pdf"
    c = canvas.Canvas(str(target), pagesize=(612, 792), invariant=1, pageCompression=1)
    c.setTitle(f"Acme Home {model} - Owner manual")
    c.setAuthor("Acme Home")
    c.setSubject("Fictional product manual")
    for number, page in enumerate(pages, 1):
        c.setFillColor(TEAL)
        c.rect(0, 770, 612, 22, fill=1, stroke=0)
        c.setFont("Helvetica-Bold", 9)
        c.setFillColor(INK)
        c.drawString(48, 745, f"ACME HOME  /  {model}")
        y = 706
        for block in blocks(page):
            lines = block.splitlines()
            if lines[0].startswith("|"):
                rows = [
                    [
                        Paragraph(escape(cell.strip()), STYLES["cell"])
                        for cell in line.strip("|").split("|")
                    ]
                    for line in lines
                    if not re.fullmatch(r"[| :\-]+", line)
                ]
                widths = [516 / len(rows[0])] * len(rows[0])
                obj = Table(rows, colWidths=widths, hAlign="LEFT")
                obj.setStyle(
                    TableStyle(
                        [
                            ("BACKGROUND", (0, 0), (-1, 0), HexColor("#d9eeee")),
                            ("VALIGN", (0, 0), (-1, -1), "TOP"),
                            ("LEFTPADDING", (0, 0), (-1, -1), 8),
                            ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                            ("TOPPADDING", (0, 0), (-1, -1), 7),
                            ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                            ("GRID", (0, 0), (-1, -1), 0.4, HexColor("#bdd0d1")),
                        ]
                    )
                )
                after = 14
            else:
                style = (
                    "h1" if block.startswith("# ") else "h2" if block.startswith("## ") else "body"
                )
                value = re.sub(r"^#{1,2} ", "", block)
                obj = Paragraph(escape(value).replace("\n", "<br/>"), STYLES[style])
                after = STYLES[style].spaceAfter
            _, height = obj.wrap(516, 650)
            if y - height < 65:
                raise ValueError(f"{model} page {number}: content exceeds page ({y - height:.1f})")
            obj.drawOn(c, 48, y - height)
            y -= height + after
        c.setStrokeColor(TEAL)
        c.line(48, 48, 564, 48)
        c.setFont("Helvetica", 8)
        c.setFillColor(INK)
        c.drawString(48, 33, f"Acme Home | {model}")
        c.drawRightString(564, 33, f"{number} / {len(pages)}")
        c.showPage()
    c.save()
    return {
        "manufacturer": "Acme Home",
        "model": model,
        "filename": str(target.relative_to(ROOT)),
        "physical_page_count": len(pages),
        "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
    }


if __name__ == "__main__":
    (ROOT / "manuals").mkdir(exist_ok=True)
    inventory = [build(p) for p in sorted((ROOT / "sources").glob("Acme-Home-*.md"))]
    (ROOT / "manifest.json").write_text(json.dumps({"manuals": inventory}, indent=2) + "\n")
