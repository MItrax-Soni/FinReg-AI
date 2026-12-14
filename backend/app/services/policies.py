"""Internal policy document upload and processing."""
from __future__ import annotations

import mimetypes
import uuid
from pathlib import Path

from sqlalchemy.orm import Session

from ai_engine.classification.topics import classify_batch
from ai_engine.compliance_matching.controls import extract_controls
from ai_engine.preprocessing.extract import ExtractionError, extract
from ai_engine.preprocessing.segment import segment_policy
from ai_engine.rag.safety import scan_and_neutralise
from app.core.config import get_settings
from app.models import InternalControl, OrganizationPolicy, PolicyDocument, PolicySection

settings = get_settings()
ALLOWED = {".pdf", ".docx", ".txt", ".md", ".csv"}
POLICY_TYPES = ["kyc", "aml", "information_security", "privacy", "outsourcing", "risk_management", "fraud",
                "digital_lending", "operations_sop", "internal_control", "audit_evidence", "other"]


class UploadError(ValueError):
    pass


def store_file(org_id: int, filename: str, data: bytes, kind: str) -> tuple[str, str]:
    ext = Path(filename).suffix.lower()
    # Never use the client-supplied name in the storage path.
    rel = Path(f"org_{org_id}") / kind / f"{uuid.uuid4().hex}{ext}"
    full = settings.upload_dir / rel
    full.parent.mkdir(parents=True, exist_ok=True)
    full.write_bytes(data)
    return rel.as_posix(), mimetypes.guess_type(filename)[0] or "application/octet-stream"


def validate_upload(filename: str, data: bytes, allowed: set[str] = ALLOWED) -> None:
    ext = Path(filename or "").suffix.lower()
    if ext not in allowed:
        raise UploadError(f"File type '{ext or 'unknown'}' not allowed. Allowed: {', '.join(sorted(allowed))}")
    if len(data) == 0:
        raise UploadError("File is empty")
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise UploadError(f"File exceeds {settings.max_upload_mb} MB limit")
    # Content must match the declared type (blocks e.g. an executable renamed to .pdf).
    magic = _MAGIC.get(ext)
    if magic is not None and not any(data.startswith(m) for m in magic):
        raise UploadError(f"File content does not match its '{ext}' extension")
    if ext in _TEXT_TYPES and b"\x00" in data[:8192]:
        raise UploadError("Text file contains binary content")


_MAGIC = {".pdf": [b"%PDF-"], ".docx": [b"PK\x03\x04"], ".xlsx": [b"PK\x03\x04"], ".png": [b"\x89PNG\r\n\x1a\n"],
          ".jpg": [b"\xff\xd8\xff"], ".jpeg": [b"\xff\xd8\xff"]}
_TEXT_TYPES = {".txt", ".md", ".csv", ".html", ".htm"}


def upload_policy(db: Session, *, org_id: int, user_id: int | None, filename: str, data: bytes, title: str,
                  policy_type: str, business_unit: str = "", data_origin: str = "user_upload",
                  policy_id: int | None = None) -> PolicyDocument:
    validate_upload(filename, data)
    try:
        doc = extract(filename, data)
    except ExtractionError as exc:
        raise UploadError(str(exc)) from exc
    if not doc.text.strip():
        raise UploadError("No text could be extracted" + (" (scanned PDF; OCR unavailable)" if doc.needs_ocr else ""))
    scan = scan_and_neutralise(doc.text)
    path, mime = store_file(org_id, filename, data, "policies")
    if policy_id:
        policy = db.get(OrganizationPolicy, policy_id)
        if not policy or policy.organization_id != org_id:
            raise UploadError("Policy not found")
    else:
        policy = OrganizationPolicy(organization_id=org_id, title=title[:300], policy_type=policy_type if policy_type in POLICY_TYPES else "other",
                                    business_unit=business_unit, owner_id=user_id, data_origin=data_origin)
        db.add(policy)
        db.flush()
    pd = PolicyDocument(organization_id=org_id, policy_id=policy.id, filename=Path(filename).name[:300], mime_type=mime,
                        size_bytes=len(data), checksum=doc.checksum, storage_path=path, extraction_method=doc.method,
                        extracted_text=doc.text, page_count=doc.page_count, warnings=doc.warnings,
                        injection_flags=scan.flags, uploaded_by_id=user_id, data_origin=data_origin,
                        processing_status="processing")
    db.add(pd)
    db.flush()
    sections = segment_policy(doc.text)
    topics = classify_batch([f"{s.title}. {s.text}" for s in sections], top_k=3)
    sec_rows = []
    for s, t in zip(sections, topics):
        row = PolicySection(organization_id=org_id, document_id=pd.id, section_ref=s.ref[:60], title=s.title[:300],
                            text=s.text, order_index=s.order, topics=[x.code for x in t if x.score >= 0.2])
        db.add(row)
        sec_rows.append(row)
    db.flush()
    by_ref = {(r.section_ref, r.title): r for r in sec_rows}
    for i, c in enumerate(extract_controls(sections), 1):
        sec = by_ref.get((c.section_ref[:60], c.section_title[:300]))
        db.add(InternalControl(organization_id=org_id, code=f"CTL-{pd.id}-{i:03d}", policy_document_id=pd.id,
                               section_id=sec.id if sec else None, description=c.description, control_type=c.control_type,
                               owner=c.owner, frequency=c.frequency, topics=sec.topics if sec else []))
    agg: dict[str, int] = {}
    for r in sec_rows:
        for t in r.topics[:1]:
            agg[t] = agg.get(t, 0) + 1
    pd.topics = sorted(agg, key=agg.get, reverse=True)[:4]
    pd.processing_status = "processed"
    db.commit()
    return pd
