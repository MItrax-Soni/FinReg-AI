"""Model → JSON serializers (explicit field lists; no accidental leakage of internal columns)."""
from __future__ import annotations

from datetime import date, datetime


def _iso(v):
    return v.isoformat() if isinstance(v, (date, datetime)) else v


def user(u, include_perms: bool = False) -> dict:
    d = {"id": u.id, "email": u.email, "full_name": u.full_name, "title": u.title, "role": u.role.name,
         "role_display": u.role.display_name, "organization_id": u.organization_id, "is_active": u.is_active,
         "last_login_at": _iso(u.last_login_at)}
    if include_perms:
        d["permissions"] = sorted(p.code for p in u.role.permissions)
    return d


def org(o) -> dict:
    return {"id": o.id, "name": o.name, "slug": o.slug, "entity_type": o.entity_type, "jurisdictions": o.jurisdictions,
            "business_units": o.business_units, "data_origin": o.data_origin}


def authority(a) -> dict:
    return {"id": a.id, "code": a.code, "name": a.name, "jurisdiction": a.jurisdiction, "website": a.website,
            "ingestion_method": a.ingestion_method, "access_notes": a.access_notes}


def regulation(r, detail: bool = False) -> dict:
    d = {"id": r.id, "key": r.key, "title": r.title, "citation": r.citation, "authority": r.authority.code,
         "authority_name": r.authority.name, "jurisdiction": r.jurisdiction, "category": r.category, "topics": r.topics,
         "document_url": r.document_url, "publication_date": _iso(r.publication_date), "effective_date": _iso(r.effective_date),
         "last_updated_date": _iso(r.last_updated_date), "verification_status": r.verification_status,
         "document_status": r.document_status, "ingestion_method": r.ingestion_method,
         "applicable_entities": r.applicable_entities, "current_version_id": r.current_version_id}
    if detail:
        d.update(summary=r.summary, entities=r.entities, warnings=r.warnings, date_semantics=r.date_semantics,
                 source_system=r.source_system, category_source=r.category_source)
    return d


def version(v) -> dict:
    return {"id": v.id, "regulation_id": v.regulation_id, "version_label": v.version_label, "version_date": _iso(v.version_date),
            "is_current": v.is_current, "source_url": v.source_url, "api_url": v.api_url, "retrieved_at": _iso(v.retrieved_at),
            "checksum": v.checksum, "source_note": v.source_note, "clause_count": v.clause_count,
            "change_summary": v.change_summary, "severity": v.severity}


def clause(c) -> dict:
    return {"id": c.id, "clause_ref": c.clause_ref, "heading": c.heading, "text": c.text, "order_index": c.order_index,
            "level": c.level, "topics": c.topics, "entities": c.entities}


def obligation(o) -> dict:
    return {"id": o.id, "code": o.code, "regulation_id": o.regulation_id, "citation": o.regulation.citation,
            "regulation_title": o.regulation.title, "authority": o.regulation.authority.code,
            "jurisdiction": o.regulation.jurisdiction, "clause_ref": o.clause_ref, "description": o.description,
            "subject": o.subject, "modality": o.modality, "topics": o.topics, "elements": o.elements, "frequency": o.frequency,
            "deadlines": o.deadlines, "thresholds": o.thresholds, "extraction_method": o.extraction_method,
            "confidence": o.confidence, "assessable": o.assessable, "is_active": o.is_active}


def update(d) -> dict:
    return {"id": d.id, "external_id": d.external_id, "title": d.title, "url": d.url, "doc_type": d.doc_type,
            "authority": d.authority.code, "jurisdiction": d.jurisdiction, "publication_date": _iso(d.publication_date),
            "effective_date": _iso(d.effective_date), "abstract": d.abstract, "retrieved_at": _iso(d.retrieved_at),
            "ingestion_method": d.ingestion_method, "verification_status": d.verification_status, "topics": d.topics,
            "entities": d.entities, "severity": d.severity, "severity_score": d.severity_score,
            "severity_factors": d.severity_factors, "regulation_id": d.regulation_id, "processing_status": d.processing_status,
            "checksum": d.checksum, "data_origin": d.data_origin, "raw_metadata": d.raw_metadata}


def source(s) -> dict:
    return {"id": s.id, "code": s.code, "name": s.name, "authority": s.authority.code, "jurisdiction": s.authority.jurisdiction,
            "ingestion_method": s.ingestion_method, "endpoint": s.endpoint, "enabled": s.enabled, "automated": s.automated,
            "sync_interval_minutes": s.sync_interval_minutes, "last_attempt_at": _iso(s.last_attempt_at),
            "last_success_at": _iso(s.last_success_at), "next_sync_at": _iso(s.next_sync_at), "last_status": s.last_status,
            "last_error": s.last_error, "consecutive_failures": s.consecutive_failures, "access_notes": s.access_notes}


def job(j) -> dict:
    return {"id": j.id, "source": j.source.code if j.source else None, "job_type": j.job_type, "trigger": j.trigger,
            "status": j.status, "attempt": j.attempt, "started_at": _iso(j.started_at), "finished_at": _iso(j.finished_at),
            "items_found": j.items_found, "items_new": j.items_new, "error": j.error, "details": j.details}


def policy_doc(d, sections: int | None = None, controls: int | None = None) -> dict:
    return {"id": d.id, "policy_id": d.policy_id, "title": d.policy.title, "policy_type": d.policy.policy_type,
            "business_unit": d.policy.business_unit, "filename": d.filename, "mime_type": d.mime_type, "size_bytes": d.size_bytes,
            "checksum": d.checksum, "extraction_method": d.extraction_method, "page_count": d.page_count,
            "processing_status": d.processing_status, "warnings": d.warnings, "injection_flags": d.injection_flags,
            "topics": d.topics, "data_origin": d.data_origin, "created_at": _iso(d.created_at),
            "section_count": sections, "control_count": controls}


def assessment(a) -> dict:
    return {"id": a.id, "name": a.name, "jurisdiction": a.jurisdiction, "regulation_ids": a.regulation_ids,
            "policy_document_ids": a.policy_document_ids, "status": a.status, "progress": a.progress,
            "methodology_version": a.methodology_version, "llm_review": a.llm_review, "overall_score": a.overall_score,
            "coverage": a.coverage, "summary": a.summary, "error": a.error, "created_at": _iso(a.created_at),
            "started_at": _iso(a.started_at), "completed_at": _iso(a.completed_at), "data_origin": a.data_origin}


def finding(f) -> dict:
    return {"id": f.id, "assessment_id": f.assessment_id, "obligation_id": f.obligation_id, "status": f.status,
            "ai_status": f.ai_status, "risk_level": f.risk_level, "risk_score": f.risk_score, "risk_detail": f.risk_detail,
            "covered_elements": f.covered_elements, "missing_elements": f.missing_elements, "evidence": f.evidence,
            "regulatory_reference": f.regulatory_reference, "rationale": f.rationale, "recommended_action": f.recommended_action,
            "recommendation_basis": f.recommendation_basis, "confidence": f.confidence, "llm_opinion": f.llm_opinion,
            "reviewer_status": f.reviewer_status, "reviewed_by_id": f.reviewed_by_id, "reviewed_at": _iso(f.reviewed_at),
            "reviewer_notes": f.reviewer_notes, "topics": f.obligation.topics, "created_at": _iso(f.created_at)}


def register_entry(e) -> dict:
    o = e.obligation
    return {"id": e.id, "obligation_id": o.id, "obligation_code": o.code, "regulation_id": o.regulation_id,
            "citation": o.regulation.citation, "regulation_title": o.regulation.title, "authority": o.regulation.authority.code,
            "jurisdiction": o.regulation.jurisdiction, "clause_ref": o.clause_ref, "description": o.description,
            "topics": o.topics, "business_unit": e.business_unit, "owner_id": e.owner_id,
            "owner": e.owner.full_name if e.owner else None, "due_date": _iso(e.due_date), "frequency": e.frequency,
            "status": e.status, "evidence_status": e.evidence_status, "last_reviewed_at": _iso(e.last_reviewed_at),
            "next_review_at": _iso(e.next_review_at), "escalation_level": e.escalation_level, "notes": e.notes,
            "obligation_active": o.is_active, "data_origin": e.data_origin}


def risk(r) -> dict:
    return {"id": r.id, "code": r.code, "title": r.title, "description": r.description, "category": r.category,
            "likelihood": r.likelihood, "impact": r.impact, "inherent_score": r.inherent_score, "inherent_rating": r.inherent_rating,
            "control_effectiveness": r.control_effectiveness, "residual_likelihood": r.residual_likelihood,
            "residual_impact": r.residual_impact, "residual_score": r.residual_score, "residual_rating": r.residual_rating,
            "owner_id": r.owner_id, "owner": r.owner.full_name if r.owner else None, "status": r.status, "mitigation": r.mitigation,
            "finding_id": r.finding_id, "explanation": r.explanation, "model_version": r.model_version,
            "priority_score": r.priority_score, "history": r.history, "data_origin": r.data_origin,
            "created_at": _iso(r.created_at), "updated_at": _iso(r.updated_at)}


def task(t) -> dict:
    return {"id": t.id, "title": t.title, "description": t.description, "source_type": t.source_type, "source_id": t.source_id,
            "finding_id": t.finding_id, "assignee_id": t.assignee_id, "assignee": t.assignee.full_name if t.assignee else None,
            "priority": t.priority, "due_date": _iso(t.due_date), "status": t.status, "escalation_level": t.escalation_level,
            "completed_at": _iso(t.completed_at), "completion_notes": t.completion_notes, "verified_by_id": t.verified_by_id,
            "evidence_ids": t.evidence_ids, "data_origin": t.data_origin, "created_at": _iso(t.created_at)}


def audit(a) -> dict:
    return {"id": a.id, "code": a.code, "title": a.title, "audit_type": a.audit_type, "scope": a.scope,
            "regulation_ids": a.regulation_ids, "status": a.status, "lead_auditor_id": a.lead_auditor_id,
            "planned_start": _iso(a.planned_start), "planned_end": _iso(a.planned_end), "summary": a.summary,
            "data_origin": a.data_origin, "created_at": _iso(a.created_at)}


def checklist_item(i) -> dict:
    return {"id": i.id, "audit_id": i.audit_id, "obligation_id": i.obligation_id, "requirement": i.requirement,
            "expected_evidence": i.expected_evidence, "basis": i.basis, "status": i.status, "evidence_ids": i.evidence_ids,
            "notes": i.notes, "order_index": i.order_index}


def audit_finding(f) -> dict:
    return {"id": f.id, "audit_id": f.audit_id, "title": f.title, "description": f.description, "severity": f.severity,
            "root_cause": f.root_cause, "control_area": f.control_area, "corrective_action": f.corrective_action,
            "status": f.status, "owner_id": f.owner_id, "due_date": _iso(f.due_date),
            "compliance_finding_id": f.compliance_finding_id, "data_origin": f.data_origin, "created_at": _iso(f.created_at)}


def evidence(e) -> dict:
    return {"id": e.id, "filename": e.filename, "description": e.description, "mime_type": e.mime_type, "size_bytes": e.size_bytes,
            "checksum": e.checksum, "linked_type": e.linked_type, "linked_id": e.linked_id, "verified": e.verified,
            "uploaded_by_id": e.uploaded_by_id, "data_origin": e.data_origin, "created_at": _iso(e.created_at)}


def notification(n) -> dict:
    return {"id": n.id, "type": n.type, "severity": n.severity, "title": n.title, "body": n.body, "link": n.link,
            "read": n.read_at is not None, "created_at": _iso(n.created_at)}


def report(r) -> dict:
    return {"id": r.id, "report_type": r.report_type, "title": r.title, "format": r.format, "parameters": r.parameters,
            "size_bytes": r.size_bytes, "checksum": r.checksum, "generated_by_id": r.generated_by_id, "created_at": _iso(r.created_at)}


def activity_log(a) -> dict:
    return {"id": a.id, "user_id": a.user_id, "action": a.action, "entity_type": a.entity_type, "entity_id": a.entity_id,
            "details": a.details, "ip_address": a.ip_address, "request_id": a.request_id, "outcome": a.outcome,
            "created_at": _iso(a.created_at)}


def simulation(s) -> dict:
    return {"id": s.id, "title": s.title, "scenario": s.scenario, "result": s.result, "data_origin": s.data_origin,
            "created_at": _iso(s.created_at)}


def model_eval(m) -> dict:
    return {"id": m.id, "model_name": m.model_name, "model_version": m.model_version, "task": m.task, "metrics": m.metrics,
            "dataset": m.dataset, "data_provenance": m.data_provenance, "notes": m.notes, "evaluated_at": _iso(m.evaluated_at)}
