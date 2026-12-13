"""Regulatory update ingestion: scheduled/manual feed syncs, amendment checks, manual uploads.

Every run is recorded as an ``IngestionJob``; source sync state (last success, next run,
failures) lives on ``RegulatorySource`` and is displayed as-is in the UI — the platform shows
actual synchronisation timestamps rather than claiming to be real-time.
"""
from __future__ import annotations

import logging
import re
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_engine.classification.severity import classify_update
from ai_engine.classification.topics import classify_batch
from ai_engine.ingestion.base import FeedItem, PoliteClient, SourceAccessError
from ai_engine.ingestion.ecfr import ECFRAdapter
from ai_engine.ingestion.federal_register import FederalRegisterAdapter
from ai_engine.ingestion.rbi import RBIAdapter
from ai_engine.ingestion.sebi import SEBIAdapter
from ai_engine.preprocessing.extract import extract, sha256
from ai_engine.preprocessing.ner import summarise_entities
from app.integrations.n8n import emit_event
from app.models import (IngestionJob, Organization, RegulatoryDocument, RegulatorySource, Regulation,
                        RegulationVersion, utcnow)
from app.services import activity, regulatory

log = logging.getLogger(__name__)


def _adapter_for(source: RegulatorySource, client: PoliteClient):
    if source.code.startswith("federal_register:"):
        return FederalRegisterAdapter(source.code.split(":", 1)[1].upper(), client)
    if source.code == "rbi":
        return RBIAdapter(client)
    if source.code == "sebi":
        return SEBIAdapter(client)
    return None


def _tracked_citations(db: Session) -> dict[str, int]:
    out = {}
    for r in db.scalars(select(Regulation)):
        m = re.match(r"(\d+) CFR ([\d.]+)", r.citation)
        if m:
            out[f"{m.group(1)}:{m.group(2).split('.')[0]}"] = r.id  # title:part
    return out


def _affects_tracked(item: FeedItem, tracked: dict[str, int], db: Session) -> int | None:
    for ref in item.raw.get("cfr_references", []) or []:
        key = f"{ref.get('title')}:{ref.get('part')}"
        if key in tracked:
            return tracked[key]
    if item.authority == "RBI":
        t = item.title.lower()
        for r in db.scalars(select(Regulation).where(Regulation.jurisdiction == "IN")):
            core = re.sub(r"\(updated.*?\)|,? ?\d{4}$", "", r.title.lower()).strip()
            if core and core[:60] in t:
                return r.id
    return None


def upsert_feed_items(db: Session, source: RegulatorySource | None, items: list[FeedItem], today: date | None = None) -> tuple[int, list[RegulatoryDocument]]:
    tracked = _tracked_citations(db)
    new_docs = []
    texts = [f"{i.title}. {i.abstract}" for i in items]
    topic_res = classify_batch(texts, top_k=3) if texts else []
    for item, topics in zip(items, topic_res):
        existing = db.scalar(select(RegulatoryDocument).where(RegulatoryDocument.external_id == item.external_id))
        topic_codes = [t.code for t in topics if t.score >= 0.2]
        reg_id = _affects_tracked(item, tracked, db)
        sev = classify_update(doc_type=item.doc_type, title=item.title, abstract=item.abstract, topics=topic_codes,
                              effective_date=item.effective_date, today=today, affects_tracked_regulation=reg_id is not None)
        checksum = sha256(f"{item.title}|{item.abstract}|{item.effective_date}".encode())
        if existing:
            if existing.checksum != checksum:
                existing.title, existing.abstract, existing.effective_date = item.title[:1000], item.abstract, item.effective_date
                existing.checksum, existing.retrieved_at = checksum, utcnow()
            continue
        doc = RegulatoryDocument(
            external_id=item.external_id, authority_id=regulatory.authority_id(db, item.authority), regulation_id=reg_id,
            source_id=source.id if source else None, title=item.title[:1000], url=item.url, doc_type=item.doc_type,
            jurisdiction=item.jurisdiction, publication_date=item.publication_date, effective_date=item.effective_date,
            abstract=item.abstract, checksum=checksum, ingestion_method=item.ingestion_method,
            verification_status="verified_official_source", topics=topic_codes,
            entities=summarise_entities(f"{item.title}. {item.abstract}"), severity=sev.level, severity_score=sev.score,
            severity_factors=sev.factors, raw_metadata=item.raw, data_origin="official_source")
        db.add(doc)
        new_docs.append(doc)
    db.flush()
    return len(new_docs), new_docs


def _alert_new_documents(db: Session, docs: list[RegulatoryDocument]) -> None:
    important = [d for d in docs if d.severity in ("Critical", "High")]
    if not important:
        return
    for org in db.scalars(select(Organization)):
        for d in important:
            if d.jurisdiction not in (org.jurisdictions or []):
                continue
            activity.notify(db, org_id=org.id, title=f"{d.severity} regulatory update: {d.title[:180]}",
                            body=f"{d.authority.code} · {d.doc_type} · published {d.publication_date}",
                            type_="regulatory_update", severity=d.severity.lower(), link=f"/regulatory?update={d.id}",
                            dedupe_key=f"update:{d.id}", roles=["cco", "compliance_analyst"], commit=False)
        emit_event("regulatory_update.detected", {"organization_id": org.id, "updates": [
            {"id": d.id, "title": d.title, "severity": d.severity, "authority": d.authority.code, "url": d.url}
            for d in important if d.jurisdiction in (org.jurisdictions or [])]})


def sync_source(db: Session, source: RegulatorySource, trigger: str = "manual", client: PoliteClient | None = None) -> IngestionJob:
    job = IngestionJob(source_id=source.id, job_type="feed_sync", trigger=trigger, status="running")
    db.add(job)
    source.last_attempt_at = utcnow()
    db.commit()
    own_client = client is None
    client = client or PoliteClient()
    try:
        if source.code == "amendments":
            details = check_amendments(db, client)
            job.items_found, job.items_new, job.details = details["checked"], details["new_versions"], details
            job.status = "partial" if details["errors"] else "success"
        else:
            adapter = _adapter_for(source, client)
            if adapter is None:
                raise SourceAccessError(f"Source '{source.code}' has no automated adapter (manual upload only)")
            since = (source.last_success_at.date() - timedelta(days=7)) if source.last_success_at else date.today() - timedelta(days=120)
            items = adapter.list_updates(since=since, limit=100)
            new, docs = upsert_feed_items(db, source, items)
            job.items_found, job.items_new = len(items), new
            job.details = {"since": since.isoformat(), "new_ids": [d.id for d in docs][:200]}
            _alert_new_documents(db, docs)
            job.status = "success"
        source.last_success_at = utcnow()
        source.last_status = job.status
        source.last_error = None
        source.consecutive_failures = 0
    except Exception as exc:
        db.rollback()
        job = db.merge(job)
        source = db.merge(source)
        job.status, job.error = "failed", f"{type(exc).__name__}: {exc}"[:2000]
        source.last_status, source.last_error = "failed", job.error
        source.consecutive_failures += 1
        log.warning("Sync of %s failed: %s", source.code, exc)
        if source.consecutive_failures >= 3:
            for org in db.scalars(select(Organization)):
                activity.notify(db, org_id=org.id, title=f"Regulatory source '{source.name}' failing",
                                body=f"{source.consecutive_failures} consecutive failures. Last error: {job.error[:300]}",
                                type_="ingestion_failure", severity="high", roles=["admin"], link="/monitoring",
                                dedupe_key=f"srcfail:{source.id}:{date.today()}", commit=False)
    finally:
        if own_client:
            client.close()
    job.finished_at = utcnow()
    source.next_sync_at = utcnow() + timedelta(minutes=source.sync_interval_minutes or 360)
    db.commit()
    return job


def check_amendments(db: Session, client: PoliteClient) -> dict:
    """Detect new versions of tracked regulations at their official source and load them."""
    ecfr, rbi = ECFRAdapter(client), RBIAdapter(client)
    out = {"checked": 0, "new_versions": 0, "errors": [], "updated": []}
    for reg in db.scalars(select(Regulation).where(Regulation.ingestion_method != "manual_upload")):
        latest = db.scalar(select(RegulationVersion).where(RegulationVersion.regulation_id == reg.id,
                                                           RegulationVersion.is_current.is_(True)))
        try:
            out["checked"] += 1
            m = re.match(r"(\d+) CFR (.+)$", reg.citation)
            if m:
                versions = ecfr.list_versions(int(m.group(1)), m.group(2))
                newest = versions[-1] if versions else None
                if newest and latest and newest.version_date > latest.version_date:
                    st = ecfr.fetch_section(int(m.group(1)), newest.part, newest.section, newest.version_date)
                    regulatory.add_version(db, reg, {
                        "version_label": f"eCFR version effective {newest.version_date}", "version_date": newest.version_date.isoformat(),
                        "source_url": f"https://www.ecfr.gov/on/{newest.version_date}/title-{m.group(1)}/section-{m.group(2)}",
                        "api_url": st.api_url, "retrieved_at": st.retrieved_at.isoformat(), "checksum": st.checksum,
                        "source_note": st.source_note, "paragraphs": [[p, "text"] for p in st.paragraphs]})
                    _after_new_version(db, reg, out)
            elif reg.key.startswith("in-rbi-") and "BS_ViewMasDirections" in reg.document_url:
                doc = rbi.fetch_document(reg.document_url)
                vdate = doc.updated_as_on or doc.issue_date
                if vdate and latest and vdate > latest.version_date:
                    regulatory.add_version(db, reg, {
                        "version_label": f"Updated as on {vdate}", "version_date": vdate.isoformat(), "source_url": reg.document_url,
                        "api_url": None, "retrieved_at": doc.retrieved_at.isoformat(), "checksum": doc.checksum,
                        "source_note": "; ".join(doc.ref_numbers), "paragraphs": [list(p) for p in doc.paragraphs]})
                    _after_new_version(db, reg, out)
        except Exception as exc:
            out["errors"].append({"regulation": reg.key, "error": f"{type(exc).__name__}: {exc}"[:300]})
    db.commit()
    if out["new_versions"]:
        from app.services.index import build_in_background

        build_in_background()
    return out


def _after_new_version(db: Session, reg: Regulation, out: dict) -> None:
    regulatory.finalize_versions(db, reg)
    reg.last_updated_date = date.today()
    cur = db.get(RegulationVersion, reg.current_version_id)
    out["new_versions"] += 1
    out["updated"].append({"regulation": reg.key, "version": cur.version_label, "severity": cur.severity})
    doc = RegulatoryDocument(
        external_id=f"AMEND:{reg.key}:{cur.version_date}", authority_id=reg.authority_id, regulation_id=reg.id,
        title=f"Amendment detected: {reg.title} — {cur.version_label}", url=cur.source_url, doc_type="Amendment (tracked regulation)",
        jurisdiction=reg.jurisdiction, publication_date=cur.version_date, abstract=str(cur.change_summary or {})[:1000],
        ingestion_method=reg.ingestion_method, topics=reg.topics, severity=cur.severity or "Medium",
        severity_factors=(cur.change_summary or {}).get("severity_factors", []), data_origin="official_source")
    db.add(doc)
    db.flush()
    _alert_new_documents(db, [doc])


def due_sources(db: Session) -> list[RegulatorySource]:
    now = utcnow()
    return [s for s in db.scalars(select(RegulatorySource).where(RegulatorySource.enabled.is_(True), RegulatorySource.automated.is_(True)))
            if s.next_sync_at is None or _aware(s.next_sync_at) <= now]


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def manual_upload(db: Session, *, filename: str, data: bytes, title: str, authority_code: str, category: str,
                  citation: str, document_url: str, publication_date: date | None, effective_date: date | None,
                  user_id: int, org_id: int) -> Regulation:
    """Ingest a regulatory document supplied by a user. Marked unverified until an admin verifies it."""
    doc = extract(filename, data)
    if doc.needs_ocr:
        raise ValueError("Document appears to be scanned and OCR is not available on this server")
    paragraphs = [[p, "text"] for p in re.split(r"\n\s*\n|\n(?=\s*(?:\(\w{1,5}\)|\d{1,3}(?:\.\d{1,3})*\.?\s))", doc.text) if p.strip()]
    auth = regulatory.authority_id(db, authority_code)
    from app.models import RegulatoryAuthority

    jur = db.get(RegulatoryAuthority, auth).jurisdiction
    key = f"manual-{authority_code.lower()}-{doc.checksum[:12]}"
    snap = {
        "key": key, "authority": authority_code, "jurisdiction": jur, "category": category, "category_source": "uploader",
        "applicable_entities": [], "verification_status": "unverified_manual_upload", "citation": citation or title[:120],
        "title": title, "document_url": document_url or "", "publication_date": publication_date.isoformat() if publication_date else None,
        "effective_date": effective_date.isoformat() if effective_date else None,
        "last_updated_date": publication_date.isoformat() if publication_date else None, "ingestion_method": "manual_upload",
        "source_system": f"Manual upload ({doc.method})", "date_semantics": "Dates entered by the uploader; not verified.",
        "warnings": doc.warnings + ["Manually uploaded — source not verified by FinReg AI"],
        "versions": [{"version_label": f"Uploaded {date.today()}", "version_date": (publication_date or date.today()).isoformat(),
                      "source_url": document_url or "", "api_url": None, "retrieved_at": utcnow().isoformat(),
                      "checksum": doc.checksum, "source_note": f"Uploaded by user {user_id}", "paragraphs": paragraphs}],
    }
    reg = regulatory.load_snapshot(db, snap)
    reg.ingestion_method = "manual_upload"
    job = IngestionJob(job_type="manual_upload", trigger="manual", status="success", items_found=1, items_new=1,
                       finished_at=utcnow(), details={"regulation_id": reg.id, "filename": filename, "org_id": org_id})
    db.add(job)
    db.commit()
    return reg
