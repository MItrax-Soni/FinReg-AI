"""Regulatory intelligence service: load/process regulations, versions, clauses, obligations."""
from __future__ import annotations

import logging
import re
from collections import Counter
from datetime import date, datetime

import numpy as np
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ai_engine.change_detection.diff import compare_versions
from ai_engine.classification.taxonomy import load_taxonomy
from ai_engine.classification.topics import classify_batch
from ai_engine.compliance_matching.obligations import extract_from_clause, inheritance_context
from ai_engine.embeddings.embedder import get_embedder
from ai_engine.preprocessing.ner import summarise_entities
from ai_engine.preprocessing.segment import segment_regulation
from app.models import (DocumentChunk, OrganizationObligation, RegulatoryAuthority, RegulatoryClause,
                        RegulatoryObligation, RegulatorySource, Regulation, RegulationVersion)

log = logging.getLogger(__name__)

AUTHORITIES = [
    ("RBI", "Reserve Bank of India", "IN", "https://www.rbi.org.in/", "rss_feed", "RSS feeds + linked document pages; robots.txt not served to automated clients."),
    ("SEBI", "Securities and Exchange Board of India", "IN", "https://www.sebi.gov.in/", "rss_feed", "Public RSS feed; robots.txt permits access."),
    ("IRDAI", "Insurance Regulatory and Development Authority of India", "IN", "https://irdai.gov.in/", "manual_upload", "robots.txt disallows all automated access — manual upload only."),
    ("FIU-IND", "Financial Intelligence Unit – India", "IN", "https://fiuindia.gov.in/", "manual_upload", "Site rejects automated clients (WAF) — manual upload only."),
    ("NPCI", "National Payments Corporation of India", "IN", "https://www.npci.org.in/", "manual_upload", "No public machine-readable feed verified — manual upload."),
    ("MOF-IN", "Ministry of Finance (India)", "IN", "https://finmin.gov.in/", "manual_upload", "No public machine-readable feed verified — manual upload."),
    ("FINCEN", "Financial Crimes Enforcement Network", "US", "https://www.fincen.gov/", "official_api", "Federal Register API (updates) + eCFR API (31 CFR text)."),
    ("SEC", "Securities and Exchange Commission", "US", "https://www.sec.gov/", "official_api", "Federal Register API + eCFR API (17 CFR)."),
    ("FRB", "Board of Governors of the Federal Reserve System", "US", "https://www.federalreserve.gov/", "official_api", "Federal Register API + eCFR API (12 CFR)."),
    ("OCC", "Office of the Comptroller of the Currency", "US", "https://www.occ.gov/", "official_api", "Federal Register API + eCFR API (12 CFR)."),
    ("FDIC", "Federal Deposit Insurance Corporation", "US", "https://www.fdic.gov/", "official_api", "Federal Register API + eCFR API (12 CFR)."),
    ("FINRA", "Financial Industry Regulatory Authority", "US", "https://www.finra.org/", "manual_upload", "FINRA rules are not in the CFR/Federal Register — manual upload."),
    ("CFPB", "Consumer Financial Protection Bureau", "US", "https://www.consumerfinance.gov/", "official_api", "Federal Register API + eCFR API (12 CFR)."),
    ("TREASURY", "U.S. Department of the Treasury", "US", "https://home.treasury.gov/", "official_api", "Federal Register API."),
]

SOURCES = [
    # code, authority, name, method, endpoint, automated, interval
    *[(f"federal_register:{a.lower()}", a, f"Federal Register — {a}", "official_api",
       "https://www.federalregister.gov/api/v1/documents.json", True, 360)
      for a in ("FINCEN", "SEC", "CFPB", "OCC", "FDIC", "FRB", "TREASURY")],
    ("rbi", "RBI", "RBI notifications & press releases (RSS)", "rss_feed", "https://www.rbi.org.in/notifications_rss.xml", True, 360),
    ("sebi", "SEBI", "SEBI RSS feed", "rss_feed", "https://www.sebi.gov.in/sebirss.xml", True, 360),
    ("amendments", "FINCEN", "Tracked regulation amendment check (eCFR versions, RBI previous versions)", "official_api",
     "https://www.ecfr.gov/api/versioner/v1/versions", True, 1440),
    ("irdai_manual", "IRDAI", "IRDAI — manual upload", "manual_upload", "", False, 0),
    ("fiu_manual", "FIU-IND", "FIU-IND — manual upload", "manual_upload", "", False, 0),
    ("finra_manual", "FINRA", "FINRA rules — manual upload", "manual_upload", "", False, 0),
    ("npci_manual", "NPCI", "NPCI — manual upload", "manual_upload", "", False, 0),
]


def ensure_reference_data(db: Session) -> None:
    for code, name, jur, web, method, notes in AUTHORITIES:
        a = db.scalar(select(RegulatoryAuthority).where(RegulatoryAuthority.code == code))
        if not a:
            db.add(RegulatoryAuthority(code=code, name=name, jurisdiction=jur, website=web, ingestion_method=method, access_notes=notes))
    db.flush()
    auth = {a.code: a.id for a in db.scalars(select(RegulatoryAuthority))}
    for code, a, name, method, endpoint, automated, interval in SOURCES:
        if not db.scalar(select(RegulatorySource).where(RegulatorySource.code == code)):
            notes = next(n for c, *_r, n in AUTHORITIES if c == a)
            db.add(RegulatorySource(code=code, authority_id=auth[a], name=name, ingestion_method=method, endpoint=endpoint,
                                    automated=automated, enabled=automated, sync_interval_minutes=interval,
                                    access_notes=notes, last_status="never_run" if automated else "manual_only"))
    db.commit()


def authority_id(db: Session, code: str) -> int:
    a = db.scalar(select(RegulatoryAuthority).where(RegulatoryAuthority.code == code))
    if not a:
        raise ValueError(f"Unknown authority {code}")
    return a.id


def _d(v) -> date | None:
    if not v:
        return None
    return v if isinstance(v, date) else date.fromisoformat(v)


def load_snapshot(db: Session, snap: dict, compute_embeddings: bool = True) -> Regulation:
    """Create or update a regulation (and all versions) from a corpus snapshot."""
    reg = db.scalar(select(Regulation).where(Regulation.key == snap["key"]))
    if reg is None:
        reg = Regulation(key=snap["key"], authority_id=authority_id(db, snap["authority"]), title=snap["title"][:500],
                         citation=snap["citation"], jurisdiction=snap["jurisdiction"], category=snap["category"],
                         document_url=snap["document_url"], ingestion_method=snap["ingestion_method"])
        db.add(reg)
    reg.title = snap["title"][:500]
    reg.citation = snap["citation"][:200]
    reg.category_source = snap.get("category_source", "curator")
    reg.publication_date = _d(snap.get("publication_date"))
    reg.effective_date = _d(snap.get("effective_date"))
    reg.last_updated_date = _d(snap.get("last_updated_date"))
    reg.date_semantics = snap.get("date_semantics", "")
    reg.verification_status = snap.get("verification_status", "unverified")
    reg.applicable_entities = snap.get("applicable_entities", [])
    reg.source_system = snap.get("source_system", "")
    reg.warnings = snap.get("warnings", [])
    db.flush()
    existing = {v.version_date: v for v in db.scalars(select(RegulationVersion).where(RegulationVersion.regulation_id == reg.id))}
    versions_sorted = sorted(snap["versions"], key=lambda v: v["version_date"] or "")
    for vd in versions_sorted:
        vdate = _d(vd["version_date"])
        if vdate in existing and existing[vdate].checksum == vd["checksum"]:
            continue
        if vdate in existing:
            db.delete(existing[vdate])
            db.flush()
        add_version(db, reg, vd)
    db.flush()
    finalize_versions(db, reg, compute_embeddings=compute_embeddings)
    db.commit()
    return reg


def add_version(db: Session, reg: Regulation, vd: dict) -> RegulationVersion:
    clauses = segment_regulation([tuple(p) for p in vd["paragraphs"]], heading="")
    v = RegulationVersion(regulation_id=reg.id, version_label=vd["version_label"], version_date=_d(vd["version_date"]),
                          source_url=vd["source_url"], api_url=vd.get("api_url"),
                          retrieved_at=datetime.fromisoformat(vd["retrieved_at"]), checksum=vd["checksum"],
                          source_note=vd.get("source_note", "")[:4000], clause_count=len(clauses))
    db.add(v)
    db.flush()
    db.add_all([RegulatoryClause(regulation_id=reg.id, version_id=v.id, clause_ref=c.ref[:120], heading=c.heading[:500],
                                 text=c.text, order_index=c.order, level=c.level) for c in clauses])
    db.flush()
    return v


def finalize_versions(db: Session, reg: Regulation, compute_embeddings: bool = True) -> None:
    """Mark the current version, compute version diffs, (re)build clause analytics,
    obligations and retrieval chunks for the current version."""
    versions = db.scalars(select(RegulationVersion).where(RegulationVersion.regulation_id == reg.id)
                          .order_by(RegulationVersion.version_date)).all()
    if not versions:
        return
    tax = load_taxonomy()
    crit = tax.topics[reg.category].criticality if reg.category in tax.topics else 3
    prev_clauses = None
    for v in versions:
        v.is_current = False
        cl = _clauses(db, v.id)
        if prev_clauses is not None and v.change_summary is None:
            rep = compare_versions([(c.clause_ref, c.text) for c in prev_clauses], [(c.clause_ref, c.text) for c in cl],
                                   topic_criticality=crit)
            v.change_summary = {**rep.summary, "severity_factors": rep.severity["factors"], "severity_score": rep.severity["score"]}
            v.severity = rep.severity["level"]
        prev_clauses = cl
    current = versions[-1]
    current.is_current = True
    reg.current_version_id = current.id
    if reg.last_updated_date is None:
        reg.last_updated_date = current.version_date
    db.flush()
    _process_current(db, reg, current, compute_embeddings)


def _clauses(db: Session, version_id: int) -> list[RegulatoryClause]:
    return db.scalars(select(RegulatoryClause).where(RegulatoryClause.version_id == version_id)
                      .order_by(RegulatoryClause.order_index)).all()


def _process_current(db: Session, reg: Regulation, version: RegulationVersion, compute_embeddings: bool) -> None:
    clauses = _clauses(db, version.id)
    already = db.scalar(select(DocumentChunk.id).where(DocumentChunk.version_id == version.id).limit(1))
    if already:
        return
    # Old version's chunks/obligations are superseded.
    db.execute(delete(DocumentChunk).where(DocumentChunk.regulation_id == reg.id))
    texts = [f"{c.heading}. {c.text}" if c.heading else c.text for c in clauses]
    topic_results = classify_batch(texts, top_k=3) if texts else []
    for c, tr in zip(clauses, topic_results):
        # Curator category is a document-level prior: include it when the clause has weak signals.
        codes = [t.code for t in tr if t.score >= 0.2]
        if reg.category not in codes and (not codes or tr[0].score < 0.45):
            codes = [reg.category] + codes
        c.topics = codes[:3]
        c.entities = summarise_entities(c.text)
    topic_counter = Counter(t for c in clauses for t in c.topics[:1])
    reg.topics = [t for t, _ in topic_counter.most_common(4)]
    ents: dict[str, set] = {}
    for c in clauses:
        for k, vals in c.entities.items():
            if k in ("AUTHORITY", "REGULATED_ENTITY", "CITATION", "ACT"):
                ents.setdefault(k, set()).update(vals)
    reg.entities = {k: sorted(v)[:40] for k, v in ents.items()}
    reg.summary = _summary(reg, clauses)
    _rebuild_obligations(db, reg, clauses)
    emb = get_embedder() if compute_embeddings else None
    vecs = None
    if emb is not None and clauses:
        vecs = emb.encode([f"{reg.title}. {c.heading}. {c.text}"[:2000] for c in clauses])
    for i, c in enumerate(clauses):
        db.add(DocumentChunk(regulation_id=reg.id, version_id=version.id, clause_id=c.id, text=c.text,
                             token_count=len(c.text.split()),
                             embedding=vecs[i].astype(np.float32).tobytes() if vecs is not None else None,
                             embedding_model=emb.model_name if vecs is not None else None))
    db.flush()


def _summary(reg: Regulation, clauses: list[RegulatoryClause]) -> str:
    """Extractive summary: first substantive clause + count of obligations (no LLM)."""
    first = next((c.text for c in clauses if len(c.text) > 120 and not c.clause_ref.startswith("preamble")), clauses[0].text if clauses else "")
    return re.sub(r"\s+", " ", first)[:600]


def _rebuild_obligations(db: Session, reg: Regulation, clauses: list[RegulatoryClause]) -> None:
    existing = {o.code: o for o in db.scalars(select(RegulatoryObligation).where(RegulatoryObligation.regulation_id == reg.id))}
    seen = set()
    texts_by_ref = {c.clause_ref: c.text for c in clauses}
    for c in clauses:
        cand = extract_from_clause(c.clause_ref, c.text, c.heading, c.topics,
                                   inherited_from=inheritance_context(c.clause_ref, texts_by_ref))
        if not cand:
            continue
        code = f"{reg.key}:{_norm_ref(c.clause_ref)}"[:80]
        if code in seen:
            continue
        seen.add(code)
        o = existing.get(code) or RegulatoryObligation(code=code, regulation_id=reg.id)
        o.clause_id, o.clause_ref = c.id, c.clause_ref
        o.description, o.subject, o.modality = cand.text, cand.subject[:300], cand.modality
        o.topics, o.elements = c.topics, cand.elements
        o.frequency, o.deadlines, o.thresholds = cand.frequency, cand.deadlines, cand.thresholds
        o.confidence = cand.confidence
        o.assessable = bool(cand.elements) and len(cand.text) > 60
        o.is_active = True
        if code not in existing:
            db.add(o)
    for code, o in existing.items():
        if code not in seen:
            # Clause no longer present in the current version: retire, keep history/links.
            o.is_active = False
    db.flush()


def _norm_ref(ref: str) -> str:
    return re.sub(r"\s+", "", ref)


def compare(db: Session, reg: Regulation, from_id: int, to_id: int, org_id: int | None = None) -> dict:
    v_from, v_to = db.get(RegulationVersion, from_id), db.get(RegulationVersion, to_id)
    if not v_from or not v_to or v_from.regulation_id != reg.id or v_to.regulation_id != reg.id:
        raise ValueError("Versions do not belong to this regulation")
    tax = load_taxonomy()
    crit = tax.topics[reg.category].criticality if reg.category in tax.topics else 3
    rep = compare_versions([(c.clause_ref, c.text) for c in _clauses(db, from_id)],
                           [(c.clause_ref, c.text) for c in _clauses(db, to_id)], topic_criticality=crit)
    out = rep.to_dict()
    changed_refs = {_norm_ref(c.new_ref or c.old_ref or "") for c in rep.changes if c.change_type in ("added", "modified", "removed")}
    impacted = []
    for o in db.scalars(select(RegulatoryObligation).where(RegulatoryObligation.regulation_id == reg.id)):
        if _norm_ref(o.clause_ref) in changed_refs:
            entry = {"obligation_id": o.id, "code": o.code, "clause_ref": o.clause_ref, "description": o.description[:300],
                     "is_active": o.is_active, "register_entries": []}
            if org_id:
                for ro in db.scalars(select(OrganizationObligation).where(OrganizationObligation.organization_id == org_id,
                                                                         OrganizationObligation.obligation_id == o.id)):
                    entry["register_entries"].append({"id": ro.id, "status": ro.status,
                                                      "owner": ro.owner.full_name if ro.owner else None})
            impacted.append(entry)
    out["impacted_obligations"] = impacted
    out["from_version"] = {"id": v_from.id, "label": v_from.version_label, "date": v_from.version_date}
    out["to_version"] = {"id": v_to.id, "label": v_to.version_label, "date": v_to.version_date}
    return out
