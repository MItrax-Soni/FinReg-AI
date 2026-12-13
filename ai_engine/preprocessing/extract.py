"""Text extraction for PDF, DOCX, HTML, TXT and CSV inputs.

Every extractor returns an :class:`ExtractedDocument` that records *how* the text was
obtained so downstream components (and users) can judge reliability: e.g. a PDF without a
text layer is flagged ``needs_ocr`` instead of silently producing an empty document.
"""
from __future__ import annotations

import csv
import hashlib
import io
import re
from dataclasses import dataclass, field
from typing import Optional

SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md", ".csv", ".html", ".htm", ".xml"}

# Magic-byte signatures used to reject files whose content does not match their extension.
_SIGNATURES = {
    ".pdf": [b"%PDF"],
    ".docx": [b"PK\x03\x04"],
}


class ExtractionError(ValueError):
    """Raised when a document cannot be parsed or fails validation."""


@dataclass
class ExtractedDocument:
    text: str
    method: str
    page_count: Optional[int] = None
    headings: list[tuple[int, str]] = field(default_factory=list)  # (level, text) from DOCX styles
    needs_ocr: bool = False
    warnings: list[str] = field(default_factory=list)
    checksum: str = ""


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def validate_signature(filename: str, data: bytes) -> str:
    ext = _ext(filename)
    if ext not in SUPPORTED_EXTENSIONS:
        raise ExtractionError(f"Unsupported file type '{ext}'. Supported: {', '.join(sorted(SUPPORTED_EXTENSIONS))}")
    sigs = _SIGNATURES.get(ext)
    if sigs and not any(data.startswith(s) for s in sigs):
        raise ExtractionError(f"File content does not match its '{ext}' extension")
    if ext in {".txt", ".md", ".csv", ".html", ".htm", ".xml"}:
        # Reject binary payloads masquerading as text.
        sample = data[:4096]
        if b"\x00" in sample:
            raise ExtractionError("Text file contains binary data")
    return ext


def _ext(filename: str) -> str:
    m = re.search(r"(\.[A-Za-z0-9]+)$", filename or "")
    return m.group(1).lower() if m else ""


def extract(filename: str, data: bytes) -> ExtractedDocument:
    ext = validate_signature(filename, data)
    if ext == ".pdf":
        doc = _extract_pdf(data)
    elif ext == ".docx":
        doc = _extract_docx(data)
    elif ext in {".html", ".htm"}:
        doc = ExtractedDocument(text=html_to_text(data.decode("utf-8", errors="replace")), method="html")
    elif ext == ".xml":
        doc = ExtractedDocument(text=html_to_text(data.decode("utf-8", errors="replace")), method="xml")
    elif ext == ".csv":
        doc = _extract_csv(data)
    else:
        doc = ExtractedDocument(text=_decode(data), method="plain_text")
    doc.checksum = sha256(data)
    doc.text = normalise_whitespace(doc.text)
    if not doc.text.strip() and not doc.needs_ocr:
        doc.warnings.append("No extractable text found")
    return doc


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _extract_pdf(data: bytes) -> ExtractedDocument:
    import pymupdf

    try:
        pdf = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:  # pragma: no cover - library error types vary
        raise ExtractionError(f"Unreadable PDF: {exc}") from exc
    pages = []
    empty_pages = 0
    for page in pdf:
        txt = page.get_text("text")
        if len(txt.strip()) < 20:
            empty_pages += 1
        pages.append(txt)
    doc = ExtractedDocument(text="\n\n".join(pages), method="pdf_text_layer", page_count=len(pages))
    if pages and empty_pages / len(pages) > 0.5:
        ocr_text = _try_ocr(pdf)
        if ocr_text:
            doc.text, doc.method = ocr_text, "pdf_ocr"
        else:
            doc.needs_ocr = True
            doc.warnings.append(
                f"{empty_pages}/{len(pages)} pages have no text layer (scanned document). "
                "OCR engine not available; install Tesseract to enable OCR."
            )
    return doc


def _try_ocr(pdf) -> str:
    """OCR via PyMuPDF's Tesseract integration when Tesseract is installed."""
    try:
        out = []
        for page in pdf:
            tp = page.get_textpage_ocr(full=True)
            out.append(page.get_text("text", textpage=tp))
        return "\n\n".join(out)
    except Exception:
        return ""


def _extract_docx(data: bytes) -> ExtractedDocument:
    import docx

    try:
        d = docx.Document(io.BytesIO(data))
    except Exception as exc:
        raise ExtractionError(f"Unreadable DOCX: {exc}") from exc
    lines: list[str] = []
    headings: list[tuple[int, str]] = []
    for p in d.paragraphs:
        text = p.text.strip()
        if not text:
            continue
        style = (p.style.name or "").lower() if p.style is not None else ""
        m = re.match(r"heading (\d)", style)
        if m or style == "title":
            level = int(m.group(1)) if m else 0
            headings.append((level, text))
            lines.append(f"\n{'#' * max(level, 1)} {text}\n")
        else:
            lines.append(text)
    for table in d.tables:
        for row in table.rows:
            lines.append(" | ".join(c.text.strip() for c in row.cells))
    return ExtractedDocument(text="\n".join(lines), method="docx", headings=headings)


def _extract_csv(data: bytes) -> ExtractedDocument:
    text = _decode(data)
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        return ExtractedDocument(text="", method="csv")
    header, body = rows[0], rows[1:]
    lines = []
    for r in body:
        lines.append("; ".join(f"{h}: {v}" for h, v in zip(header, r) if v))
    return ExtractedDocument(text="\n".join(lines), method="csv")


_BLOCK_TAGS = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "table", "section", "article", "td", "th"}


def html_to_text(html: str) -> str:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "noscript", "nav", "header", "footer", "form", "iframe"]):
        tag.decompose()
    for tag in soup.find_all(_BLOCK_TAGS):
        tag.insert_before("\n")
        tag.insert_after("\n")
    return soup.get_text()


def normalise_whitespace(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace(" ", " ")
    text = re.sub(r"[ \t\f\v]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()
