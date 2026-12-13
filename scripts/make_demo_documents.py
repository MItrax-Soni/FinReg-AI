"""Render the synthetic demo policies (Markdown sources) into DOCX / PDF / TXT files.

The resulting files exercise each upload/extraction path of the policy pipeline.
Usage:  python scripts/make_demo_documents.py
"""
from __future__ import annotations

import re
from pathlib import Path

from docx import Document
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "data" / "demo" / "policies"
OUT = ROOT / "data" / "demo" / "generated"

FORMATS = {
    "meridian_kyc_policy": "docx",
    "meridian_aml_program": "pdf",
    "meridian_information_security_policy": "txt",
    "meridian_outsourcing_policy": "docx",
    "kestrel_privacy_safeguards_policy": "pdf",
    "kestrel_books_records_procedures": "txt",
}


def blocks(md: str):
    for raw in md.split("\n\n"):
        line = raw.strip()
        if not line:
            continue
        m = re.match(r"^(#+)\s+(.*)$", line)
        if m:
            yield ("h", len(m.group(1)), m.group(2))
        else:
            yield ("p", 0, re.sub(r"\s+", " ", line))


def to_docx(md: str, path: Path):
    doc = Document()
    for kind, level, text in blocks(md):
        if kind == "h":
            doc.add_heading(text, level=0 if level == 1 else min(level - 1, 3))
        else:
            doc.add_paragraph(text)
    doc.save(path)


def to_pdf(md: str, path: Path):
    styles = getSampleStyleSheet()
    story = []
    for kind, level, text in blocks(md):
        safe = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        if kind == "h":
            story.append(Paragraph(safe, styles["Title" if level == 1 else "Heading2"]))
        else:
            story.append(Paragraph(safe, styles["BodyText"]))
        story.append(Spacer(1, 6))
    SimpleDocTemplate(str(path), pagesize=A4, title=path.stem, author="FinReg AI synthetic demo").build(story)


def to_txt(md: str, path: Path):
    lines = []
    for kind, level, text in blocks(md):
        lines.append(text.upper() if kind == "h" and level == 1 else text)
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> list[Path]:
    OUT.mkdir(parents=True, exist_ok=True)
    out = []
    for stem, fmt in FORMATS.items():
        md = (SRC / f"{stem}.md").read_text(encoding="utf-8")
        path = OUT / f"{stem}.{fmt}"
        {"docx": to_docx, "pdf": to_pdf, "txt": to_txt}[fmt](md, path)
        out.append(path)
        print("wrote", path.relative_to(ROOT))
    return out


if __name__ == "__main__":
    main()
