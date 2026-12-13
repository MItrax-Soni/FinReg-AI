from __future__ import annotations

import threading
from datetime import date

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import SessionLocal, get_db
from app.core.security import CurrentUser, require
from app.models import IngestionJob, RegulatorySource, Regulation
from app.repositories.scoped import paginate
from app.schemas import serializers as S
from app.services import activity, ingestion
from app.services.index import build_in_background, index_status
from app.services.policies import UploadError, validate_upload

router = APIRouter(prefix="/ingestion", tags=["ingestion"])
_running: set[str] = set()


@router.get("/sources")
def sources(db: Session = Depends(get_db), cu: CurrentUser = Depends(require("regulations:read"))):
    rows = db.scalars(select(RegulatorySource).order_by(RegulatorySource.automated.desc(), RegulatorySource.code)).all()
    return {"sources": [S.source(s) | {"sync_running": s.code in _running} for s in rows], "index": index_status()}


def _sync_bg(code: str, trigger: str):
    try:
        with SessionLocal() as db:
            src = db.scalar(select(RegulatorySource).where(RegulatorySource.code == code))
            ingestion.sync_source(db, src, trigger=trigger)
    finally:
        _running.discard(code)


@router.post("/sources/{code}/sync")
def sync(code: str, request: Request, db: Session = Depends(get_db), cu: CurrentUser = Depends(require("regulations:ingest"))):
    src = db.scalar(select(RegulatorySource).where(RegulatorySource.code == code))
    if not src:
        raise HTTPException(404, "Source not found")
    if not src.automated:
        raise HTTPException(400, "This source is manual-upload only (automated access not permitted or not available)")
    if code in _running:
        raise HTTPException(409, "A sync for this source is already running")
    _running.add(code)
    threading.Thread(target=_sync_bg, args=(code, "manual"), daemon=True).start()
    activity.record(db, "ingestion.sync_requested", org_id=cu.org_id, user_id=cu.id, entity_type="source", entity_id=code, request=request)
    return {"status": "started", "source": code}


@router.get("/jobs")
def jobs(page: int = 1, page_size: int = 30, status: str | None = None, db: Session = Depends(get_db),
         cu: CurrentUser = Depends(require("regulations:read"))):
    q = select(IngestionJob)
    if status:
        q = q.where(IngestionJob.status == status)
    return paginate(db, q.order_by(IngestionJob.started_at.desc()), page, page_size, S.job)


@router.post("/jobs/{job_id}/retry")
def retry(job_id: int, request: Request, db: Session = Depends(get_db), cu: CurrentUser = Depends(require("regulations:ingest"))):
    j = db.get(IngestionJob, job_id)
    if not j or not j.source:
        raise HTTPException(404, "Retryable job not found")
    if j.status != "failed":
        raise HTTPException(400, "Only failed jobs can be retried")
    return sync(j.source.code, request, db, cu)


@router.post("/upload")
async def upload_regulation(request: Request, file: UploadFile = File(...), title: str = Form(..., max_length=500),
                            authority: str = Form(...), category: str = Form(...), citation: str = Form(""),
                            document_url: str = Form(""), publication_date: date | None = Form(None),
                            effective_date: date | None = Form(None), db: Session = Depends(get_db),
                            cu: CurrentUser = Depends(require("regulations:ingest"))):
    data = await file.read()
    try:
        validate_upload(file.filename or "", data, {".pdf", ".docx", ".txt", ".html", ".htm", ".md"})
        reg = ingestion.manual_upload(db, filename=file.filename or "upload.txt", data=data, title=title, authority_code=authority,
                                      category=category, citation=citation, document_url=document_url,
                                      publication_date=publication_date, effective_date=effective_date,
                                      user_id=cu.id, org_id=cu.org_id)
    except (UploadError, ValueError) as exc:
        raise HTTPException(400, str(exc))
    build_in_background()
    activity.record(db, "regulation.manual_upload", org_id=cu.org_id, user_id=cu.id, entity_type="regulation", entity_id=reg.id,
                    details={"filename": file.filename, "authority": authority}, request=request)
    return S.regulation(reg, detail=True)


@router.post("/regulations/{reg_id}/verify")
def verify(reg_id: int, request: Request, db: Session = Depends(get_db), cu: CurrentUser = Depends(require("users:manage"))):
    """Administrator attests a manually uploaded regulation was checked against the official source."""
    r = db.get(Regulation, reg_id)
    if not r:
        raise HTTPException(404, "Regulation not found")
    if r.verification_status == "verified_official_source":
        raise HTTPException(400, "Already verified from official source")
    r.verification_status = "verified_by_administrator"
    db.commit()
    activity.record(db, "regulation.verified", org_id=cu.org_id, user_id=cu.id, entity_type="regulation", entity_id=r.id, request=request)
    return S.regulation(r, detail=True)
