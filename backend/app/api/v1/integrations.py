"""Machine-to-machine endpoints for n8n workflows (authenticated with X-Service-Token).

These endpoints only *trigger* work the platform already performs on its schedule (source sync,
deadline scan) or *read* aggregate data. They cannot resolve findings, close tasks or change
compliance statuses: those actions always require an authorised human user.
"""
from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import require_service_token
from app.models import ComplianceFinding, Organization, RegulatoryDocument, RegulatorySource, RemediationTask
from app.services import ingestion
from app.services.monitoring import scan_deadlines

router = APIRouter(prefix="/integrations/n8n", tags=["integrations"], dependencies=[Depends(require_service_token)])


@router.post("/sync/{code}")
def sync(code: str, db: Session = Depends(get_db)):
    src = db.scalar(select(RegulatorySource).where(RegulatorySource.code == code))
    if not src or not src.automated:
        raise HTTPException(404, "Automated source not found")
    job = ingestion.sync_source(db, src, trigger="n8n")
    return {"job_id": job.id, "status": job.status, "items_found": job.items_found, "items_new": job.items_new, "error": job.error}


@router.post("/sync-due")
def sync_due(db: Session = Depends(get_db)):
    out = []
    for src in ingestion.due_sources(db):
        job = ingestion.sync_source(db, src, trigger="n8n")
        out.append({"source": src.code, "status": job.status, "items_new": job.items_new})
    return {"synced": out}


@router.post("/deadline-scan")
def deadline_scan(db: Session = Depends(get_db)):
    return scan_deadlines(db)


@router.get("/critical-updates")
def critical_updates(hours: int = 24, db: Session = Depends(get_db)):
    since = date.today() - timedelta(days=max(1, hours // 24))
    rows = db.scalars(select(RegulatoryDocument).where(RegulatoryDocument.severity.in_(["Critical", "High"]),
                                                       RegulatoryDocument.publication_date >= since)).all()
    return [{"id": d.id, "title": d.title, "authority": d.authority.code, "severity": d.severity, "url": d.url,
             "publication_date": d.publication_date.isoformat() if d.publication_date else None} for d in rows]


@router.get("/digest")
def digest(db: Session = Depends(get_db)):
    """Per-organisation counts for a weekly e-mail/Slack digest (no document contents)."""
    today = date.today()
    out = []
    for org in db.scalars(select(Organization)):
        tasks = db.scalars(select(RemediationTask).where(RemediationTask.organization_id == org.id,
                                                         RemediationTask.status.in_(["open", "in_progress"]))).all()
        pending = db.scalars(select(ComplianceFinding.id).where(ComplianceFinding.organization_id == org.id,
                                                                ComplianceFinding.reviewer_status == "pending")).all()
        out.append({"organization": org.name, "open_tasks": len(tasks),
                    "overdue_tasks": sum(1 for t in tasks if t.due_date and t.due_date < today),
                    "findings_pending_review": len(pending)})
    return {"generated_for": today.isoformat(), "organizations": out}
