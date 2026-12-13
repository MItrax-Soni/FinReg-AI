"""Seed FinReg AI with the verified regulatory corpus and SYNTHETIC demo organisations.

What is real and what is synthetic:
  * Regulations, versions and clauses: loaded from data/corpus/snapshots, fetched from official
    sources by scripts/fetch_corpus.py (verification_status = verified_official_source).
  * Regulatory update feed: (a) amendment events of tracked regulations, derived from the official
    version history; (b) a live sync of the Federal Register / RBI / SEBI feeds attempted at seed time
    (failures are recorded as failed ingestion jobs, never replaced by invented items).
  * Organisations, users, policies, register assignments, due dates, risks, tasks, audits and
    evidence: SYNTHETIC demo records (data_origin = synthetic_demo).

Usage:
  python scripts/seed_demo.py [--reset] [--no-sync] [--no-embeddings]
Environment: DEMO_PASSWORD (default documented in README), DATABASE_URL (optional).
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]

from sqlalchemy import select  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.database import Base, SessionLocal, engine  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.models import (AuditChecklistItem, AuditFinding, AuditRecord, ComplianceFinding, EvidenceDocument,  # noqa: E402
                        Organization, OrganizationObligation, RegulatoryDocument, RegulatoryObligation, RegulatorySource,
                        Regulation, RegulationVersion, RemediationTask, Role, User)
from app.services import assessments, audit_assistant, ingestion, regulatory, risk as risk_svc, simulation  # noqa: E402
from app.services.bootstrap import bootstrap  # noqa: E402
from app.services.index import build_index  # noqa: E402
from app.services.monitoring import next_review, scan_deadlines  # noqa: E402
from app.services.policies import store_file, upload_policy  # noqa: E402

DEMO_PASSWORD = os.environ.get("DEMO_PASSWORD", "FinReg-Demo-2026!")
SNAPSHOTS = ROOT / "data" / "corpus" / "snapshots"
GENERATED = ROOT / "data" / "demo" / "generated"
rng = random.Random(20261213)

ORGS = [
    {"name": "Meridian Global Bank (Synthetic Demo)", "slug": "meridian", "entity_type": "bank", "domain": "meridianbank.example.com",
     "jurisdictions": ["US", "IN"],
     "business_units": ["Retail Banking", "Corporate Banking", "Payments", "Digital Lending", "Treasury", "Technology"],
     "users": [("admin", "Avery Admin", "Platform Administrator"), ("cco", "Priya Raman", "Chief Compliance Officer"),
               ("compliance_analyst", "Daniel Okafor", "Senior Compliance Analyst"), ("risk_manager", "Mei Lin", "Head of Operational Risk"),
               ("internal_auditor", "Rahul Verma", "Internal Audit Manager"), ("viewer", "Sam Viewer", "Board Observer")]},
    {"name": "Kestrel Securities LLC (Synthetic Demo)", "slug": "kestrel", "entity_type": "broker_dealer", "domain": "kestrelsec.example.com",
     "jurisdictions": ["US"], "business_units": ["Brokerage Operations", "Wealth Management", "Technology"],
     "users": [("admin", "Jordan Admin", "Platform Administrator"), ("cco", "Elena Brooks", "Chief Compliance Officer"),
               ("compliance_analyst", "Marcus Hale", "Compliance Analyst")]},
]

POLICIES = {
    "meridian": [("meridian_kyc_policy.docx", "Customer Due Diligence and KYC Policy", "kyc", "Retail Banking"),
                 ("meridian_aml_program.pdf", "Anti-Money Laundering Program", "aml", "Retail Banking"),
                 ("meridian_information_security_policy.txt", "Information Security Policy", "information_security", "Technology"),
                 ("meridian_outsourcing_policy.docx", "Outsourcing of Financial Services Policy", "outsourcing", "Corporate Banking")],
    "kestrel": [("kestrel_privacy_safeguards_policy.pdf", "Customer Information Safeguards and Privacy Policy", "privacy", "Brokerage Operations"),
                ("kestrel_books_records_procedures.txt", "Books and Records Retention Procedures", "operations_sop", "Brokerage Operations")],
}

ASSESSMENTS = {
    "meridian": [
        ("KYC / CDD gap assessment — RBI KYC Directions & FinCEN CIP/CDD", ["in-rbi-13141", "us-31cfr1020.220", "us-31cfr1010.230"], ["meridian_kyc_policy"]),
        ("AML program assessment — Bank Secrecy Act", ["us-31cfr1020.210", "us-31cfr1020.320", "us-31cfr1010.311", "us-31cfr1010.410"], ["meridian_aml_program"]),
        ("Cyber incident notification & information security", ["us-12cfr53.3", "us-12cfr225.302", "us-12cfr304.23", "in-rbi-13163"], ["meridian_information_security_policy"]),
        ("Outsourcing of financial services — RBI Directions", ["in-rbi-13139"], ["meridian_outsourcing_policy"]),
        ("Digital lending readiness — RBI Digital Lending Directions 2025", ["in-rbi-12848"], ["meridian_kyc_policy", "meridian_information_security_policy"]),
    ],
    "kestrel": [
        ("Regulation S-P & identity theft red flags", ["us-17cfr248.30", "us-17cfr248.201"], ["kestrel_privacy_safeguards_policy"]),
        ("Books and records — Rule 17a-4", ["us-17cfr240.17a-4"], ["kestrel_books_records_procedures"]),
    ],
}


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def load_corpus(db, compute_embeddings: bool) -> None:
    files = sorted(SNAPSHOTS.glob("*.json"))
    for i, f in enumerate(files, 1):
        snap = json.loads(f.read_text(encoding="utf-8"))
        t0 = time.time()
        reg = regulatory.load_snapshot(db, snap, compute_embeddings=compute_embeddings)
        log(f"  [{i}/{len(files)}] {reg.key}: {len(snap['versions'])} version(s) in {time.time() - t0:.1f}s")
    # Amendment events from official version history → regulatory update feed.
    for reg in db.scalars(select(Regulation)):
        versions = db.scalars(select(RegulationVersion).where(RegulationVersion.regulation_id == reg.id)
                              .order_by(RegulationVersion.version_date)).all()
        for v in versions[1:]:
            ext = f"VERSION:{reg.key}:{v.version_date}"
            if db.scalar(select(RegulatoryDocument.id).where(RegulatoryDocument.external_id == ext)):
                continue
            cs = v.change_summary or {}
            db.add(RegulatoryDocument(
                external_id=ext, authority_id=reg.authority_id, regulation_id=reg.id,
                title=f"Amended version: {reg.citation} — {reg.title[:300]} ({v.version_label})", url=v.source_url,
                doc_type="Amendment (version history)", jurisdiction=reg.jurisdiction, publication_date=v.version_date,
                abstract=(f"Version comparison with the previous official version: {cs.get('added', 0)} clause(s) added, "
                          f"{cs.get('removed', 0)} removed, {cs.get('modified', 0)} modified."),
                retrieved_at=v.retrieved_at, checksum=v.checksum, ingestion_method=reg.ingestion_method,
                verification_status=reg.verification_status, topics=reg.topics, severity=v.severity or "Informational",
                severity_score=float(cs.get("severity_score", 0) or 0), severity_factors=cs.get("severity_factors", []),
                raw_metadata={"version_id": v.id, "source": "official version history"}, data_origin="official_source"))
    db.commit()


def ensure_org(db, spec: dict) -> Organization:
    org = db.scalar(select(Organization).where(Organization.slug == spec["slug"]))
    if not org:
        org = Organization(name=spec["name"], slug=spec["slug"], entity_type=spec["entity_type"], jurisdictions=spec["jurisdictions"],
                           business_units=spec["business_units"], data_origin="synthetic_demo", settings={})
        db.add(org)
        db.flush()
    roles = {r.name: r for r in db.scalars(select(Role))}
    for role, name, title in spec["users"]:
        email = f"{role.replace('_', '.')}@{spec['domain']}"
        if not db.scalar(select(User).where(User.email == email)):
            db.add(User(organization_id=org.id, email=email, full_name=name, title=title,
                        hashed_password=hash_password(DEMO_PASSWORD), role_id=roles[role].id))
    db.commit()
    return org


def users_by_role(db, org) -> dict[str, User]:
    return {u.role.name: u for u in db.scalars(select(User).where(User.organization_id == org.id))}


def seed_org(db, spec: dict) -> None:
    org = ensure_org(db, spec)
    users = users_by_role(db, org)
    analyst = users.get("compliance_analyst")
    if db.scalar(select(OrganizationObligation.id).where(OrganizationObligation.organization_id == org.id).limit(1)):
        log(f"  {org.name}: already seeded — skipping workflow data")
        return
    docs = {}
    for fname, title, ptype, bu in POLICIES[spec["slug"]]:
        data = (GENERATED / fname).read_bytes()
        d = upload_policy(db, org_id=org.id, user_id=analyst.id, filename=fname, data=data, title=title, policy_type=ptype,
                          business_unit=bu, data_origin="synthetic_demo")
        docs[Path(fname).stem] = d
        log(f"  policy {fname}: {d.extraction_method}, topics={d.topics}, injection_flags={len(d.injection_flags)}")

    regs = {r.key: r for r in db.scalars(select(Regulation))}
    owners = [u for u in users.values() if u.role.name in ("cco", "compliance_analyst", "risk_manager")] or list(users.values())
    today = date.today()
    # Obligation register for every regulation in scope (synthetic owners/due dates).
    for _, reg_keys, _ in ASSESSMENTS[spec["slug"]]:
        for key in reg_keys:
            for o in db.scalars(select(RegulatoryObligation).where(RegulatoryObligation.regulation_id == regs[key].id,
                                                                   RegulatoryObligation.is_active.is_(True),
                                                                   RegulatoryObligation.assessable.is_(True))):
                if db.scalar(select(OrganizationObligation.id).where(OrganizationObligation.organization_id == org.id,
                                                                     OrganizationObligation.obligation_id == o.id)):
                    continue
                due = today + timedelta(days=rng.choice([-45, -21, -9, -3, 4, 9, 13, 25, 40, 60, 75, 90, 120, 150, 180]))
                db.add(OrganizationObligation(organization_id=org.id, obligation_id=o.id, owner_id=rng.choice(owners).id,
                                              business_unit=rng.choice(spec["business_units"]), due_date=due,
                                              frequency=o.frequency or "annual", next_review_at=next_review(o.frequency or "annual", today),
                                              data_origin="synthetic_demo"))
    db.commit()

    for name, reg_keys, doc_keys in ASSESSMENTS[spec["slug"]]:
        t0 = time.time()
        a = assessments.start(db, org_id=org.id, user_id=analyst.id, name=name, regulation_ids=[regs[k].id for k in reg_keys],
                              policy_document_ids=[docs[k].id for k in doc_keys], background=False, data_origin="synthetic_demo")
        db.refresh(a)
        log(f"  assessment '{name}': {a.status} score={a.overall_score} {a.summary.get('status_counts')} ({time.time() - t0:.1f}s)")

    cco = users.get("cco")
    findings = db.scalars(select(ComplianceFinding).where(ComplianceFinding.organization_id == org.id)
                          .order_by(ComplianceFinding.risk_score.desc())).all()
    # Synthetic reviewer activity: approve some high-risk gap findings, create risks & remediation tasks.
    gaps = [f for f in findings if f.status in ("Non-Compliant", "Partially Compliant")]
    for f in gaps[:8]:
        assessments.review(db, f, user_id=cco.id, decision="approved", status=None,
                           notes="Synthetic demo review: gap confirmed against policy text.")
        r = risk_svc.from_finding(db, f, owner_id=users.get("risk_manager", cco).id)
        due = today + timedelta(days=rng.choice([-12, -4, 10, 21, 30, 45]))
        db.add(RemediationTask(organization_id=org.id, title=f"Remediate {f.regulatory_reference.get('citation')} "
                                                             f"{f.regulatory_reference.get('clause')}: {', '.join(e['label'] for e in f.missing_elements) or f.status}"[:300],
                               description=f.recommended_action, source_type="finding", source_id=f.id, finding_id=f.id,
                               assignee_id=analyst.id, priority={"Critical": "Critical", "High": "High"}.get(f.risk_level, "Medium"),
                               due_date=due, status=rng.choice(["open", "in_progress"]), data_origin="synthetic_demo"))
        log(f"    finding #{f.id} {f.status} → risk {r.code} ({r.residual_rating})")
    db.commit()

    manual_risks = [
        ("Third-party core banking provider concentration", "Third-Party Risk", 3, 4, 0.4,
         "Single vendor hosts core banking for both jurisdictions; exit plan not documented."),
        ("Mule account activity through digital onboarding", "AML/KYC Risk", 4, 4, 0.3,
         "Rapid account opening via V-CIP increases exposure to money-mule accounts."),
        ("Ransomware disruption of payment systems", "Cybersecurity Risk", 3, 5, 0.5,
         "Payments platform dependency on on-premise infrastructure; DR tested twice yearly."),
    ] if spec["slug"] == "meridian" else [
        ("Unauthorized access to customer brokerage accounts", "Data Privacy Risk", 3, 4, 0.4,
         "Credential-stuffing attempts observed industry-wide; incident response program not documented."),
    ]
    for title, cat, L, I, ce, desc in manual_risks:
        risk_svc.create(db, org.id, title=title, description=desc + " (Synthetic demo risk.)", category=cat, likelihood=L, impact=I,
                        control_effectiveness=ce, owner_id=users.get("risk_manager", cco).id, data_origin="synthetic_demo",
                        factors=[{"factor": "analyst_judgement", "detail": "Synthetic demo scenario"}])

    # Audit with generated checklist, synthetic evidence and audit findings.
    auditor = users.get("internal_auditor", cco)
    first_regs = [regs[k].id for k in ASSESSMENTS[spec["slug"]][0][1]]
    audit = AuditRecord(organization_id=org.id, code=f"AUD-{today.year}-001",
                        title="KYC & CDD thematic review" if spec["slug"] == "meridian" else "Regulation S-P readiness review",
                        audit_type="thematic", scope="Synthetic demo audit of documented controls against selected obligations.",
                        regulation_ids=first_regs, status="fieldwork", lead_auditor_id=auditor.id,
                        planned_start=today - timedelta(days=14), planned_end=today + timedelta(days=30), data_origin="synthetic_demo")
    db.add(audit)
    db.commit()
    n = audit_assistant.generate_checklist(db, audit, max_items=25)
    items = db.scalars(select(AuditChecklistItem).where(AuditChecklistItem.audit_id == audit.id).order_by(AuditChecklistItem.order_index)).all()
    for i, item in enumerate(items[:6]):
        content = (f"SYNTHETIC DEMO EVIDENCE\nAudit {audit.code} — checklist item {item.id}\n"
                   f"Sample walkthrough notes for: {item.requirement[:200]}\n").encode()
        path, mime = store_file(org.id, f"walkthrough_{item.id}.txt", content, "evidence")
        ev = EvidenceDocument(organization_id=org.id, filename=f"walkthrough_{item.id}.txt", description="Synthetic walkthrough notes",
                              mime_type=mime, size_bytes=len(content), checksum=__import__("hashlib").sha256(content).hexdigest(),
                              storage_path=path, linked_type="checklist_item", linked_id=item.id, uploaded_by_id=analyst.id,
                              data_origin="synthetic_demo")
        db.add(ev)
        db.flush()
        item.evidence_ids = [ev.id]
        item.status = "satisfactory" if i % 3 else "exception"
        item.notes = "Synthetic demo walkthrough."
    for item in items[6:10]:
        item.status = "evidence_requested"
    db.commit()
    for f in gaps[:2]:
        db.add(AuditFinding(organization_id=org.id, audit_id=audit.id, title=f"Documentation gap: {f.regulatory_reference.get('citation')} {f.regulatory_reference.get('clause')}"[:300],
                            description=f"Audit confirmed compliance finding #{f.id}: {', '.join(e['label'] for e in f.missing_elements) or f.status}.",
                            severity=f.risk_level if f.risk_level in ("Low", "Moderate", "High", "Critical") else "Moderate",
                            root_cause="Policy not updated following regulatory change.", control_area=(f.obligation.topics or [""])[0],
                            corrective_action=f.recommended_action, owner_id=analyst.id, due_date=today + timedelta(days=45),
                            compliance_finding_id=f.id, data_origin="synthetic_demo"))
    db.commit()
    log(f"  audit {audit.code}: {n} checklist items")

    simulation.run(db, org_id=org.id, user_id=analyst.id,
                   title="Hypothetical: re-KYC of high-risk customers every year",
                   change_text="Regulated entities shall carry out periodic updation of KYC of high risk customers at least once every year "
                               "and shall complete the updation within 30 days of the due date.",
                   jurisdiction="IN" if "IN" in spec["jurisdictions"] else "US", authority="RBI" if "IN" in spec["jurisdictions"] else None)


def live_sync(db) -> None:
    for src in db.scalars(select(RegulatorySource).where(RegulatorySource.automated.is_(True), RegulatorySource.code != "amendments")):
        job = ingestion.sync_source(db, src, trigger="seed")
        log(f"  sync {src.code}: {job.status} found={job.items_found} new={job.items_new} {('error=' + job.error[:120]) if job.error else ''}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reset", action="store_true", help="drop and recreate all tables (SQLite/dev only)")
    ap.add_argument("--no-sync", action="store_true", help="skip live feed sync")
    ap.add_argument("--no-embeddings", action="store_true", help="skip dense embeddings (BM25-only retrieval)")
    args = ap.parse_args()
    settings = get_settings()
    if args.reset:
        if not settings.is_sqlite and settings.environment == "production":
            sys.exit("Refusing to reset a production database")
        Base.metadata.drop_all(engine)
    t0 = time.time()
    with SessionLocal() as db:
        bootstrap(db)
        if not settings.is_sqlite:
            Base.metadata.create_all(engine)  # no-op when migrations already applied
        log("Loading verified regulatory corpus…")
        load_corpus(db, compute_embeddings=not args.no_embeddings)
        for spec in ORGS:
            log(f"Seeding {spec['name']}…")
            seed_org(db, spec)
        if not args.no_sync:
            log("Attempting live sync of official feeds (failures are recorded, not hidden)…")
            live_sync(db)
        log("Running deadline scan…")
        log(f"  {scan_deadlines(db)}")
    log("Building retrieval index…")
    log(f"  {build_index()}")
    log(f"Done in {time.time() - t0:.0f}s. Demo password: set via DEMO_PASSWORD (default documented in README).")


if __name__ == "__main__":
    main()
