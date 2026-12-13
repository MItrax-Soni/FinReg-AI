"""Audit Center, evidence repository and the AI Audit & Risk Assistant."""
from __future__ import annotations

from datetime import date
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ai_engine.preprocessing.extract import sha256
from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import CurrentUser, require
from app.models import (AIInteraction, AuditChecklistItem, AuditFinding, AuditRecord, ComplianceFinding, EvidenceDocument,
                        Regulation, User)
from app.repositories.scoped import get_owned, scoped
from app.schemas import serializers as S
from app.services import activity, audit_assistant
from app.services.policies import UploadError, store_file, validate_upload

router = APIRouter(tags=["audits"])
settings = get_settings()
EVIDENCE_TYPES = {".pdf", ".docx", ".txt", ".csv", ".md", ".xlsx", ".png", ".jpg", ".jpeg"}
LINK_TYPES = {"checklist_item", "remediation_task", "audit_finding", "register_entry", "finding", None}


def _next_code(db: Session, org_id: int) -> str:
    n = db.scalar(select(func.count(AuditRecord.id)).where(AuditRecord.organization_id == org_id)) or 0
    return f"AUD-{date.today().year}-{n + 1:03d}"


@router.get("/audits")
def list_audits(db: Session = Depends(get_db), cu: CurrentUser = Depends(require("audits:read"))):
    audits = db.scalars(scoped(AuditRecord, cu.org_id).order_by(AuditRecord.created_at.desc())).all()
    out = []
    for a in audits:
        items = db.scalars(select(AuditChecklistItem).where(AuditChecklistItem.audit_id == a.id)).all()
        nf = db.scalar(select(func.count(AuditFinding.id)).where(AuditFinding.audit_id == a.id)) or 0
        out.append({**S.audit(a), "checklist_total": len(items),
                    "checklist_done": sum(1 for i in items if i.status in ("satisfactory", "exception")),
                    "exceptions": sum(1 for i in items if i.status == "exception"), "findings": nf})
    return out


class AuditIn(BaseModel):
    title: str = Field(min_length=3, max_length=300)
    audit_type: str = Field(default="internal", pattern="^(internal|regulatory_readiness|thematic)$")
    scope: str = Field(default="", max_length=8000)
    regulation_ids: list[int] = Field(default_factory=list, max_length=30)
    lead_auditor_id: int | None = None
    planned_start: date | None = None
    planned_end: date | None = None
    generate_checklist: bool = True


@router.post("/audits")
def create_audit(body: AuditIn, request: Request, db: Session = Depends(get_db), cu: CurrentUser = Depends(require("audits:manage"))):
    if body.lead_auditor_id:
        get_owned(db, User, body.lead_auditor_id, cu.org_id)
    regs = db.scalars(select(Regulation.id).where(Regulation.id.in_(body.regulation_ids))).all()
    a = AuditRecord(organization_id=cu.org_id, code=_next_code(db, cu.org_id), title=body.title, audit_type=body.audit_type,
                    scope=body.scope, regulation_ids=list(regs), lead_auditor_id=body.lead_auditor_id or cu.id,
                    planned_start=body.planned_start, planned_end=body.planned_end)
    db.add(a)
    db.commit()
    n = audit_assistant.generate_checklist(db, a) if body.generate_checklist and regs else 0
    activity.record(db, "audit.create", org_id=cu.org_id, user_id=cu.id, entity_type="audit", entity_id=a.id,
                    details={"checklist_items": n}, request=request)
    return {**S.audit(a), "checklist_items_generated": n}


@router.get("/audits/{aid}")
def audit_detail(aid: int, db: Session = Depends(get_db), cu: CurrentUser = Depends(require("audits:read"))):
    a = get_owned(db, AuditRecord, aid, cu.org_id)
    items = db.scalars(select(AuditChecklistItem).where(AuditChecklistItem.audit_id == a.id).order_by(AuditChecklistItem.order_index)).all()
    findings = db.scalars(select(AuditFinding).where(AuditFinding.audit_id == a.id).order_by(AuditFinding.id)).all()
    ev_ids = {e for i in items for e in (i.evidence_ids or [])}
    evid = db.scalars(scoped(EvidenceDocument, cu.org_id).where(EvidenceDocument.id.in_(ev_ids))).all() if ev_ids else []
    regs = db.scalars(select(Regulation).where(Regulation.id.in_(a.regulation_ids or []))).all()
    return {**S.audit(a), "regulations": [S.regulation(r) for r in regs], "checklist": [S.checklist_item(i) for i in items],
            "findings": [S.audit_finding(f) for f in findings], "evidence": [S.evidence(e) for e in evid],
            "missing_evidence": audit_assistant.missing_evidence(db, cu.org_id, a.id)}


class AuditUpdateIn(BaseModel):
    status: str | None = Field(default=None, pattern="^(planned|fieldwork|reporting|closed)$")
    summary: str | None = Field(default=None, max_length=20000)
    scope: str | None = Field(default=None, max_length=8000)
    planned_end: date | None = None


@router.patch("/audits/{aid}")
def update_audit(aid: int, body: AuditUpdateIn, request: Request, db: Session = Depends(get_db),
                 cu: CurrentUser = Depends(require("audits:manage"))):
    a = get_owned(db, AuditRecord, aid, cu.org_id)
    ch = body.model_dump(exclude_unset=True)
    for k, v in ch.items():
        setattr(a, k, v)
    db.commit()
    activity.record(db, "audit.update", org_id=cu.org_id, user_id=cu.id, entity_type="audit", entity_id=a.id,
                    details={k: str(v)[:200] for k, v in ch.items()}, request=request)
    return S.audit(a)


@router.post("/audits/{aid}/checklist/generate")
def regenerate_checklist(aid: int, request: Request, db: Session = Depends(get_db), cu: CurrentUser = Depends(require("audits:manage"))):
    a = get_owned(db, AuditRecord, aid, cu.org_id)
    n = audit_assistant.generate_checklist(db, a)
    activity.record(db, "audit.checklist_generate", org_id=cu.org_id, user_id=cu.id, entity_type="audit", entity_id=a.id,
                    details={"added": n}, request=request)
    return {"added": n}


class ChecklistUpdateIn(BaseModel):
    status: str | None = Field(default=None, pattern="^(not_started|evidence_requested|satisfactory|exception)$")
    notes: str | None = Field(default=None, max_length=8000)
    evidence_ids: list[int] | None = None


@router.patch("/checklist-items/{item_id}")
def update_item(item_id: int, body: ChecklistUpdateIn, request: Request, db: Session = Depends(get_db),
                cu: CurrentUser = Depends(require("audits:manage"))):
    i = get_owned(db, AuditChecklistItem, item_id, cu.org_id)
    if body.evidence_ids is not None:
        for eid in body.evidence_ids:
            get_owned(db, EvidenceDocument, eid, cu.org_id)
        i.evidence_ids = body.evidence_ids
    if body.status == "satisfactory" and not (i.evidence_ids or body.notes or i.notes):
        raise HTTPException(400, "Link evidence or record notes before marking an item satisfactory")
    if body.status:
        i.status = body.status
    if body.notes is not None:
        i.notes = body.notes
    db.commit()
    activity.record(db, "audit.checklist_update", org_id=cu.org_id, user_id=cu.id, entity_type="checklist_item", entity_id=i.id,
                    details=body.model_dump(exclude_unset=True), request=request)
    return S.checklist_item(i)


class AuditFindingIn(BaseModel):
    title: str = Field(min_length=3, max_length=300)
    description: str = Field(min_length=3, max_length=8000)
    severity: str = Field(pattern="^(Low|Moderate|High|Critical)$")
    root_cause: str = Field(default="", max_length=4000)
    control_area: str = Field(default="", max_length=60)
    corrective_action: str = Field(default="", max_length=4000)
    owner_id: int | None = None
    due_date: date | None = None
    compliance_finding_id: int | None = None


@router.post("/audits/{aid}/findings")
def add_finding(aid: int, body: AuditFindingIn, request: Request, db: Session = Depends(get_db),
                cu: CurrentUser = Depends(require("audits:manage"))):
    a = get_owned(db, AuditRecord, aid, cu.org_id)
    if body.owner_id:
        get_owned(db, User, body.owner_id, cu.org_id)
    if body.compliance_finding_id:
        get_owned(db, ComplianceFinding, body.compliance_finding_id, cu.org_id)
    f = AuditFinding(organization_id=cu.org_id, audit_id=a.id, **body.model_dump())
    db.add(f)
    db.commit()
    activity.record(db, "audit.finding_create", org_id=cu.org_id, user_id=cu.id, entity_type="audit_finding", entity_id=f.id, request=request)
    return S.audit_finding(f)


class AuditFindingUpdateIn(BaseModel):
    status: str | None = Field(default=None, pattern="^(open|in_progress|closed)$")
    corrective_action: str | None = Field(default=None, max_length=4000)
    owner_id: int | None = None
    due_date: date | None = None


@router.patch("/audit-findings/{fid}")
def update_finding(fid: int, body: AuditFindingUpdateIn, request: Request, db: Session = Depends(get_db),
                   cu: CurrentUser = Depends(require("audits:manage"))):
    f = get_owned(db, AuditFinding, fid, cu.org_id)
    if body.owner_id:
        get_owned(db, User, body.owner_id, cu.org_id)
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(f, k, v)
    db.commit()
    activity.record(db, "audit.finding_update", org_id=cu.org_id, user_id=cu.id, entity_type="audit_finding", entity_id=f.id,
                    details={k: str(v) for k, v in body.model_dump(exclude_unset=True).items()}, request=request)
    return S.audit_finding(f)


# ---------------------------------------------------------------- AI Audit & Risk Assistant
@router.get("/audit-assistant/insights")
def insights(db: Session = Depends(get_db), cu: CurrentUser = Depends(require("audits:read"))):
    return {"missing_evidence": audit_assistant.missing_evidence(db, cu.org_id)[:100],
            "recurring_weaknesses": audit_assistant.recurring_weaknesses(db, cu.org_id),
            "corrective_actions": audit_assistant.corrective_actions(db, cu.org_id),
            "facts": audit_assistant.facts(db, cu.org_id),
            "basis_legend": {"finding_evidence": "Derived from recorded compliance findings in this organisation",
                             "checklist_state": "Derived from audit checklist status and linked evidence",
                             "taxonomy_rule": "General practice guidance from the control taxonomy — not organisation-specific evidence"}}


@router.post("/audit-assistant/summary")
def summary(request: Request, db: Session = Depends(get_db), cu: CurrentUser = Depends(require("audits:read", "copilot:use"))):
    out = audit_assistant.management_summary(db, cu.org_id)
    db.add(AIInteraction(organization_id=cu.org_id, user_id=cu.id, interaction_type="audit_assistant", query="management_summary",
                         response={k: v for k, v in out.items() if k != "facts"}, provider=out.get("provider", ""),
                         model=out.get("model", ""), mode=out.get("mode", "")))
    db.commit()
    activity.record(db, "audit_assistant.summary", org_id=cu.org_id, user_id=cu.id, details={"mode": out.get("mode")}, request=request)
    return out


# ---------------------------------------------------------------- evidence repository
@router.get("/evidence")
def list_evidence(linked_type: str | None = None, linked_id: int | None = None, db: Session = Depends(get_db),
                  cu: CurrentUser = Depends(require("evidence:read"))):
    q = scoped(EvidenceDocument, cu.org_id)
    if linked_type:
        q = q.where(EvidenceDocument.linked_type == linked_type)
    if linked_id:
        q = q.where(EvidenceDocument.linked_id == linked_id)
    return [S.evidence(e) for e in db.scalars(q.order_by(EvidenceDocument.created_at.desc()))]


@router.post("/evidence")
async def upload_evidence(request: Request, file: UploadFile = File(...), description: str = Form("", max_length=2000),
                          linked_type: str | None = Form(None), linked_id: int | None = Form(None),
                          db: Session = Depends(get_db), cu: CurrentUser = Depends(require("evidence:upload"))):
    if linked_type not in LINK_TYPES:
        raise HTTPException(400, "Invalid linked_type")
    data = await file.read(settings.max_upload_mb * 1024 * 1024 + 1)
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise HTTPException(413, f"File exceeds {settings.max_upload_mb} MB limit")
    try:
        validate_upload(file.filename or "", data, EVIDENCE_TYPES)
    except UploadError as exc:
        raise HTTPException(400, str(exc))
    path, mime = store_file(cu.org_id, file.filename or "evidence", data, "evidence")
    e = EvidenceDocument(organization_id=cu.org_id, filename=Path(file.filename or "evidence").name[:300], description=description,
                         mime_type=mime, size_bytes=len(data), checksum=sha256(data), storage_path=path, linked_type=linked_type,
                         linked_id=linked_id, uploaded_by_id=cu.id)
    db.add(e)
    db.commit()
    if linked_type == "checklist_item" and linked_id:
        item = db.get(AuditChecklistItem, linked_id)
        if item and item.organization_id == cu.org_id:
            item.evidence_ids = list(item.evidence_ids or []) + [e.id]
            db.commit()
    activity.record(db, "evidence.upload", org_id=cu.org_id, user_id=cu.id, entity_type="evidence", entity_id=e.id,
                    details={"filename": e.filename, "linked": f"{linked_type}:{linked_id}"}, request=request)
    return S.evidence(e)


@router.get("/evidence/{eid}/download")
def download_evidence(eid: int, request: Request, db: Session = Depends(get_db), cu: CurrentUser = Depends(require("evidence:read"))):
    e = get_owned(db, EvidenceDocument, eid, cu.org_id)
    path = (settings.upload_dir / e.storage_path).resolve()
    if not str(path).startswith(str(Path(settings.upload_dir).resolve())) or not path.exists():
        raise HTTPException(404, "File not available")
    activity.record(db, "evidence.download", org_id=cu.org_id, user_id=cu.id, entity_type="evidence", entity_id=e.id, request=request)
    return FileResponse(path, filename=e.filename, media_type=e.mime_type)


@router.post("/evidence/{eid}/verify")
def verify_evidence(eid: int, request: Request, db: Session = Depends(get_db), cu: CurrentUser = Depends(require("audits:manage"))):
    e = get_owned(db, EvidenceDocument, eid, cu.org_id)
    if e.uploaded_by_id == cu.id:
        raise HTTPException(403, "Evidence must be verified by someone other than the uploader")
    e.verified = True
    db.commit()
    activity.record(db, "evidence.verify", org_id=cu.org_id, user_id=cu.id, entity_type="evidence", entity_id=e.id, request=request)
    return S.evidence(e)
