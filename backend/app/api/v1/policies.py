from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import CurrentUser, require
from app.models import ComplianceAssessment, InternalControl, OrganizationPolicy, PolicyDocument, PolicySection
from app.repositories.scoped import get_owned, scoped
from app.schemas import serializers as S
from app.services import activity
from app.services.policies import POLICY_TYPES, UploadError, upload_policy

router = APIRouter(prefix="/policies", tags=["policies"])
settings = get_settings()


def _counts(db: Session, doc_ids: list[int]) -> tuple[dict, dict]:
    if not doc_ids:
        return {}, {}
    secs = dict(db.execute(select(PolicySection.document_id, func.count()).where(PolicySection.document_id.in_(doc_ids))
                           .group_by(PolicySection.document_id)).all())
    ctls = dict(db.execute(select(InternalControl.policy_document_id, func.count())
                           .where(InternalControl.policy_document_id.in_(doc_ids)).group_by(InternalControl.policy_document_id)).all())
    return secs, ctls


@router.get("/types")
def types(cu: CurrentUser = Depends(require("policies:read"))):
    return POLICY_TYPES


@router.get("")
def list_policies(policy_type: str | None = None, q: str | None = None, db: Session = Depends(get_db),
                  cu: CurrentUser = Depends(require("policies:read"))):
    query = scoped(PolicyDocument, cu.org_id).join(OrganizationPolicy)
    if policy_type:
        query = query.where(OrganizationPolicy.policy_type == policy_type)
    if q:
        query = query.where(OrganizationPolicy.title.ilike(f"%{q}%") | PolicyDocument.filename.ilike(f"%{q}%"))
    docs = db.scalars(query.order_by(PolicyDocument.created_at.desc())).all()
    secs, ctls = _counts(db, [d.id for d in docs])
    return [S.policy_doc(d, secs.get(d.id, 0), ctls.get(d.id, 0)) for d in docs]


@router.post("")
async def upload(request: Request, file: UploadFile = File(...), title: str = Form(..., min_length=2, max_length=300),
                 policy_type: str = Form("other"), business_unit: str = Form("", max_length=120),
                 db: Session = Depends(get_db), cu: CurrentUser = Depends(require("policies:upload"))):
    data = await file.read(settings.max_upload_mb * 1024 * 1024 + 1)
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise HTTPException(413, f"File exceeds {settings.max_upload_mb} MB limit")
    try:
        d = upload_policy(db, org_id=cu.org_id, user_id=cu.id, filename=file.filename or "", data=data, title=title,
                          policy_type=policy_type, business_unit=business_unit)
    except UploadError as exc:
        activity.record(db, "policy.upload", org_id=cu.org_id, user_id=cu.id, details={"filename": file.filename, "error": str(exc)},
                        request=request, outcome="failure")
        raise HTTPException(400, str(exc))
    activity.record(db, "policy.upload", org_id=cu.org_id, user_id=cu.id, entity_type="policy_document", entity_id=d.id,
                    details={"filename": d.filename, "size": d.size_bytes, "injection_flags": len(d.injection_flags)}, request=request)
    secs, ctls = _counts(db, [d.id])
    return S.policy_doc(d, secs.get(d.id, 0), ctls.get(d.id, 0))


@router.get("/{doc_id}")
def detail(doc_id: int, db: Session = Depends(get_db), cu: CurrentUser = Depends(require("policies:read"))):
    d = get_owned(db, PolicyDocument, doc_id, cu.org_id)
    sections = db.scalars(select(PolicySection).where(PolicySection.document_id == d.id).order_by(PolicySection.order_index)).all()
    controls = db.scalars(select(InternalControl).where(InternalControl.policy_document_id == d.id).order_by(InternalControl.id)).all()
    return {**S.policy_doc(d, len(sections), len(controls)),
            "sections": [{"id": s.id, "ref": s.section_ref, "title": s.title, "text": s.text, "topics": s.topics} for s in sections],
            "controls": [{"id": c.id, "code": c.code, "description": c.description, "control_type": c.control_type,
                          "owner": c.owner, "frequency": c.frequency, "topics": c.topics, "section_id": c.section_id,
                          "effectiveness": c.effectiveness, "extraction_method": c.extraction_method} for c in controls]}


@router.get("/{doc_id}/download")
def download(doc_id: int, request: Request, db: Session = Depends(get_db), cu: CurrentUser = Depends(require("policies:read"))):
    d = get_owned(db, PolicyDocument, doc_id, cu.org_id)
    path = (settings.upload_dir / d.storage_path).resolve()
    if not str(path).startswith(str(Path(settings.upload_dir).resolve())) or not path.exists():
        raise HTTPException(404, "File not available")
    activity.record(db, "policy.download", org_id=cu.org_id, user_id=cu.id, entity_type="policy_document", entity_id=d.id, request=request)
    return FileResponse(path, filename=d.filename, media_type=d.mime_type)


@router.delete("/{doc_id}")
def delete(doc_id: int, request: Request, db: Session = Depends(get_db), cu: CurrentUser = Depends(require("policies:upload"))):
    d = get_owned(db, PolicyDocument, doc_id, cu.org_id)
    used = [a.id for a in db.scalars(scoped(ComplianceAssessment, cu.org_id)) if d.id in (a.policy_document_ids or [])]
    if used:
        raise HTTPException(409, f"Document is referenced by assessment(s) {used}; it is retained for audit trail.")
    path = settings.upload_dir / d.storage_path
    policy = d.policy
    db.delete(d)
    db.flush()
    if not db.scalar(select(func.count()).select_from(PolicyDocument).where(PolicyDocument.policy_id == policy.id)):
        db.delete(policy)
    db.commit()
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass
    activity.record(db, "policy.delete", org_id=cu.org_id, user_id=cu.id, entity_type="policy_document", entity_id=doc_id, request=request)
    return {"ok": True}
