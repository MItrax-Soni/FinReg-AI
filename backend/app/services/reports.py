"""Report generation (PDF via ReportLab, CSV, XLSX via openpyxl).

Every report is assembled from live database state into a common structure (metadata,
methodology, sections with paragraphs/tables) and then rendered. Generated files are stored
with a checksum and listed in the report history.
"""
from __future__ import annotations

import csv
import hashlib
import io
import uuid
from collections import Counter
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import (AuditChecklistItem, AuditFinding, AuditRecord, ComplianceAssessment, ComplianceFinding,
                        Organization, OrganizationObligation, RegulatoryDocument, RemediationTask, Report,
                        RiskAssessment, User)
from app.services.audit_assistant import facts, recurring_weaknesses

settings = get_settings()

REPORT_TYPES = {
    "regulatory_change_impact": "Regulatory Change Impact Report",
    "gap_assessment": "Compliance Gap Assessment Report",
    "obligation_register": "Regulatory Obligation Register",
    "risk_assessment": "Risk Assessment Report",
    "audit_findings": "Audit Findings Report",
    "remediation_progress": "Remediation Progress Report",
    "executive_summary": "Executive Compliance Summary",
}
DISCLAIMER = ("Prepared by FinReg AI as decision support. Assessments reflect documentary analysis and configurable "
              "project methodologies; they are not legal opinions, regulator approvals or compliance certifications. "
              "AI-generated findings marked 'pending' have not been validated by a human reviewer.")


def _table(columns, rows):
    return {"columns": columns, "rows": [[("" if v is None else v) for v in r] for r in rows]}


def build(db: Session, org: Organization, report_type: str, params: dict, user: User) -> dict:
    if report_type not in REPORT_TYPES:
        raise ValueError("Unknown report type")
    days = int(params.get("period_days", 90))
    end = date.today()
    start = end - timedelta(days=days)
    jur = params.get("jurisdiction")
    data = {"title": REPORT_TYPES[report_type], "organization": org.name, "org_origin": org.data_origin,
            "period": f"{start.isoformat()} to {end.isoformat()}", "jurisdiction": jur or ", ".join(org.jurisdictions or []),
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
            "generated_by": f"{user.full_name} ({user.role.display_name})", "sections": [], "methodology": ""}
    fn = globals()[f"_r_{report_type}"]
    fn(db, org, data, start, end, jur, params)
    if org.data_origin == "synthetic_demo":
        data["sections"].insert(0, {"heading": "Data notice", "paragraphs": [
            "This organisation is a SYNTHETIC DEMONSTRATION entity. Its policies, findings, risks and audit records are "
            "synthetic. Regulatory text and update records are retrieved from official sources."]})
    return data


def _r_regulatory_change_impact(db, org, data, start, end, jur, params):
    q = select(RegulatoryDocument).where(RegulatoryDocument.publication_date >= start)
    if jur:
        q = q.where(RegulatoryDocument.jurisdiction == jur)
    docs = db.scalars(q.order_by(RegulatoryDocument.publication_date.desc())).all()
    sev = Counter(d.severity for d in docs)
    data["methodology"] = ("Updates retrieved from official feeds/APIs (Federal Register API, RBI and SEBI RSS, eCFR/RBI "
                           "version checks). Severity uses FinReg AI's transparent additive rules (document type, topic "
                           "impact, mandatory language, effective-date proximity, amendment of tracked regulations).")
    data["sections"].append({"heading": "Key findings", "paragraphs": [
        f"{len(docs)} regulatory updates were published in the period: " + ", ".join(f"{k}: {v}" for k, v in sev.most_common()) + "."]})
    data["sections"].append({"heading": "Updates by severity", "table": _table(
        ["Published", "Authority", "Type", "Severity", "Title", "Effective", "Source"],
        [[d.publication_date, d.authority.code, d.doc_type, d.severity, d.title[:140], d.effective_date, d.url]
         for d in sorted(docs, key=lambda d: ["Critical", "High", "Medium", "Low", "Informational"].index(d.severity))[:150]])})
    rationale = [[d.title[:80], d.severity, "; ".join(f"{f['detail']} ({f['weight']:+g})" for f in d.severity_factors)]
                 for d in docs if d.severity in ("Critical", "High")][:40]
    data["sections"].append({"heading": "Severity rationale (Critical/High)", "table": _table(["Update", "Severity", "Factors"], rationale)})


def _r_gap_assessment(db, org, data, start, end, jur, params):
    aid = params.get("assessment_id")
    q = select(ComplianceAssessment).where(ComplianceAssessment.organization_id == org.id, ComplianceAssessment.status == "completed")
    a = db.scalar(q.where(ComplianceAssessment.id == aid)) if aid else db.scalar(q.order_by(ComplianceAssessment.completed_at.desc()))
    if not a:
        raise ValueError("No completed assessment available")
    fs = db.scalars(select(ComplianceFinding).where(ComplianceFinding.assessment_id == a.id).order_by(ComplianceFinding.risk_score.desc())).all()
    data["title"] += f" — {a.name}"
    data["methodology"] = (f"Methodology {a.methodology_version}: hybrid matching of extracted regulatory obligations to policy "
                           "sections (semantic similarity, lexical overlap, taxonomy alignment) and element-level coverage "
                           "checks. Status rules are documented in COMPLIANCE_ENGINE.md. " + a.summary.get("scoring_note", ""))
    data["sections"].append({"heading": "Key findings", "paragraphs": [
        f"Overall documentary score {a.overall_score} / 100; evidence coverage {a.coverage}%. Status counts: "
        + ", ".join(f"{k}: {v}" for k, v in a.summary.get("status_counts", {}).items()) + ".",
        f"Critical findings: {a.summary.get('critical_findings', 0)}. Missing control elements: {a.summary.get('missing_controls', 0)}."]})
    data["sections"].append({"heading": "Findings", "table": _table(
        ["Ref", "Status", "Risk", "Missing elements", "Evidence (policy section)", "Recommended action", "Review"],
        [[f"{f.regulatory_reference.get('citation')} {f.regulatory_reference.get('clause')}", f.status, f"{f.risk_level} ({f.risk_score})",
          "; ".join(e["label"] for e in f.missing_elements), "; ".join(f"{e['section_ref']} {e['section_title']}" for e in f.evidence[:2]),
          f.recommended_action[:300], f"{f.reviewer_status}" + (f" — {f.reviewer_notes[:80]}" if f.reviewer_notes else "")]
         for f in fs])})
    reviewed = [f for f in fs if f.reviewer_status != "pending"]
    reviewers = {f.reviewed_by_id for f in reviewed if f.reviewed_by_id}
    names = [u.full_name for u in db.scalars(select(User).where(User.id.in_(reviewers)))] if reviewers else []
    data["sections"].append({"heading": "Reviewer information", "paragraphs": [
        f"{len(reviewed)} of {len(fs)} findings reviewed by: {', '.join(names) or 'none yet'}."]})


def _r_obligation_register(db, org, data, start, end, jur, params):
    rows = db.scalars(select(OrganizationObligation).where(OrganizationObligation.organization_id == org.id)).all()
    if jur:
        rows = [r for r in rows if r.obligation.regulation.jurisdiction == jur]
    data["methodology"] = "Obligations extracted from official regulatory text (rule-based modal analysis) and assigned in the register."
    data["sections"].append({"heading": "Key findings", "paragraphs": [
        f"{len(rows)} obligations in the register. Status: " + ", ".join(f"{k}: {v}" for k, v in Counter(r.status for r in rows).most_common()) + "."]})
    data["sections"].append({"heading": "Register", "table": _table(
        ["ID", "Authority", "Citation", "Clause", "Description", "Business unit", "Owner", "Frequency", "Due", "Next review", "Status", "Evidence"],
        [[r.id, r.obligation.regulation.authority.code, r.obligation.regulation.citation, r.obligation.clause_ref,
          r.obligation.description[:220], r.business_unit, r.owner.full_name if r.owner else "", r.frequency, r.due_date,
          r.next_review_at, r.status, r.evidence_status] for r in rows])})


def _r_risk_assessment(db, org, data, start, end, jur, params):
    rs = db.scalars(select(RiskAssessment).where(RiskAssessment.organization_id == org.id).order_by(RiskAssessment.residual_score.desc())).all()
    cfg = (org.settings or {}).get("risk_config") or {}
    data["methodology"] = ("Risk Score = Likelihood × Impact (1–5 each, max 25). Bands: 1–4 Low, 5–9 Moderate, 10–15 High, "
                           "16–25 Critical (project conventions" + (", organisation overrides applied" if cfg else "") +
                           "). Residual risk applies control effectiveness to likelihood (80% weight) and impact (30%).")
    data["sections"].append({"heading": "Key findings", "paragraphs": [
        "Residual ratings: " + ", ".join(f"{k}: {v}" for k, v in Counter(r.residual_rating for r in rs).most_common()) + ".",
        "Categories: " + ", ".join(f"{k}: {v}" for k, v in Counter(r.category for r in rs).most_common()) + "."]})
    data["sections"].append({"heading": "Risk register", "table": _table(
        ["Code", "Title", "Category", "L", "I", "Inherent", "Ctrl eff.", "Residual", "Rating", "Owner", "Status", "Mitigation"],
        [[r.code, r.title[:100], r.category, r.likelihood, r.impact, f"{r.inherent_score} ({r.inherent_rating})",
          f"{r.control_effectiveness:.0%}", r.residual_score, r.residual_rating, r.owner.full_name if r.owner else "",
          r.status, r.mitigation[:160]] for r in rs])})


def _r_audit_findings(db, org, data, start, end, jur, params):
    audits = db.scalars(select(AuditRecord).where(AuditRecord.organization_id == org.id)).all()
    afs = db.scalars(select(AuditFinding).where(AuditFinding.organization_id == org.id)).all()
    items = db.scalars(select(AuditChecklistItem).where(AuditChecklistItem.organization_id == org.id)).all()
    data["methodology"] = "Audit checklists generated from regulatory obligations; expected evidence per FinReg AI general-practice guidance."
    data["sections"].append({"heading": "Key findings", "paragraphs": [
        f"{len(audits)} audits; {len(afs)} audit findings ({sum(1 for a in afs if a.status != 'closed')} open). "
        f"Checklist items: {len(items)} — " + ", ".join(f"{k}: {v}" for k, v in Counter(i.status for i in items).most_common()) + "."]})
    data["sections"].append({"heading": "Audit findings", "table": _table(
        ["Audit", "Finding", "Severity", "Control area", "Root cause", "Corrective action", "Status", "Due"],
        [[next((a.code for a in audits if a.id == f.audit_id), ""), f.title, f.severity, f.control_area, f.root_cause[:150],
          f.corrective_action[:200], f.status, f.due_date] for f in afs])})
    rw = recurring_weaknesses(db, org.id)
    data["sections"].append({"heading": "Recurring control weaknesses (evidence-based)", "table": _table(
        ["Element", "Topic", "Occurrences", "Assessments", "Recommended action"],
        [[w["label"], w["topic"], w["occurrences"], w["assessments"], w["recommended_action"]] for w in rw])})


def _r_remediation_progress(db, org, data, start, end, jur, params):
    ts = db.scalars(select(RemediationTask).where(RemediationTask.organization_id == org.id)).all()
    today = date.today()
    st = Counter(t.status for t in ts)
    overdue = [t for t in ts if t.due_date and t.due_date < today and t.status in ("open", "in_progress")]
    data["methodology"] = "Remediation tasks tracked from findings, risks, obligations and audit findings; overdue = past due and not completed."
    data["sections"].append({"heading": "Key findings", "paragraphs": [
        f"{len(ts)} tasks: " + ", ".join(f"{k}: {v}" for k, v in st.most_common()) + f". {len(overdue)} overdue."]})
    data["sections"].append({"heading": "Tasks", "table": _table(
        ["ID", "Title", "Source", "Priority", "Assignee", "Due", "Status", "Escalation", "Completed"],
        [[t.id, t.title[:120], t.source_type, t.priority, t.assignee.full_name if t.assignee else "", t.due_date, t.status,
          t.escalation_level, t.completed_at.date() if t.completed_at else ""] for t in ts])})


def _r_executive_summary(db, org, data, start, end, jur, params):
    f = facts(db, org.id)
    from app.services.dashboard import summary as dash

    d = dash(db, org.id)
    data["methodology"] = "Aggregated from live platform data: assessments, findings, risks, obligations, remediation and regulatory feeds."
    data["sections"].append({"heading": "Key findings", "paragraphs": [
        f"Compliance health index: {d['kpis']['compliance_health']} (methodology: mean documentary score of the latest assessment per scope).",
        f"Open findings: {d['kpis']['open_findings']}; critical risks: {d['kpis']['critical_risks']}; "
        f"regulatory changes (30 days): {d['kpis']['regulatory_changes_30d']}; pending actions: {d['kpis']['pending_actions']}.",
        "Recurring weaknesses: " + (", ".join(f"{w['label']} ({w['occurrences']}×)" for w in f["recurring_weaknesses"]) or "none identified") + "."]})
    data["sections"].append({"heading": "Upcoming deadlines", "table": _table(
        ["Due", "Item", "Owner", "Status"], [[x["due"], x["title"][:120], x.get("owner") or "", x["status"]] for x in d["upcoming_deadlines"]])})
    data["sections"].append({"heading": "Recommendations", "paragraphs": [
        "Prioritise remediation of critical-risk findings and complete human review of pending AI-generated findings.",
        "Basis: derived from the figures above (general recommendation)."]})


# ---------------------------------------------------------------------------
# Renderers
# ---------------------------------------------------------------------------
def render_pdf(data: dict) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=14 * mm, rightMargin=14 * mm, topMargin=14 * mm,
                            bottomMargin=14 * mm, title=data["title"], author="FinReg AI")
    ss = getSampleStyleSheet()
    h1 = ParagraphStyle("h1", parent=ss["Title"], fontSize=17, textColor=colors.HexColor("#0B1B33"), alignment=0)
    h2 = ParagraphStyle("h2", parent=ss["Heading2"], fontSize=12, textColor=colors.HexColor("#0E7490"))
    body = ParagraphStyle("b", parent=ss["BodyText"], fontSize=8.5, leading=11)
    cell = ParagraphStyle("c", parent=body, fontSize=7, leading=8.5)
    small = ParagraphStyle("s", parent=body, fontSize=7, textColor=colors.HexColor("#555555"))
    esc = lambda s: str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")  # noqa: E731
    story = [Paragraph(esc(data["title"]), h1),
             Paragraph(f"<b>Organisation:</b> {esc(data['organization'])} &nbsp; <b>Period:</b> {esc(data['period'])} &nbsp; "
                       f"<b>Jurisdiction:</b> {esc(data['jurisdiction'])}", body),
             Paragraph(f"<b>Generated:</b> {esc(data['generated_at'])} by {esc(data['generated_by'])}", body), Spacer(1, 6),
             Paragraph("Assessment methodology", h2), Paragraph(esc(data["methodology"]), body)]
    width = doc.width
    for s in data["sections"]:
        story.append(Paragraph(esc(s["heading"]), h2))
        for p in s.get("paragraphs", []):
            story.append(Paragraph(esc(p), body))
        t = s.get("table")
        if t and t["rows"]:
            ncol = len(t["columns"])
            rows = [[Paragraph(f"<b>{esc(c)}</b>", cell) for c in t["columns"]]] + \
                   [[Paragraph(esc(v)[:600], cell) for v in r] for r in t["rows"]]
            tbl = LongTable(rows, colWidths=[width / ncol] * ncol, repeatRows=1)
            tbl.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0B1B33")),
                                     ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                                     ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#C9D3E0")),
                                     ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F3F6FA")]),
                                     ("VALIGN", (0, 0), (-1, -1), "TOP")]))
            story.append(tbl)
        elif t:
            story.append(Paragraph("No records.", small))
        story.append(Spacer(1, 4))
    story += [Spacer(1, 8), Paragraph(esc(DISCLAIMER), small)]

    def footer(canvas, d):
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(colors.HexColor("#777777"))
        canvas.drawString(14 * mm, 8 * mm, f"FinReg AI · {data['title']} · {data['organization']}")
        canvas.drawRightString(d.pagesize[0] - 14 * mm, 8 * mm, f"Page {d.page}")

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()


def render_csv(data: dict) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([data["title"]])
    w.writerow(["Organisation", data["organization"], "Period", data["period"], "Jurisdiction", data["jurisdiction"],
                "Generated", data["generated_at"], "By", data["generated_by"]])
    w.writerow(["Methodology", data["methodology"]])
    for s in data["sections"]:
        w.writerow([])
        w.writerow([s["heading"]])
        for p in s.get("paragraphs", []):
            w.writerow([p])
        if s.get("table"):
            w.writerow(s["table"]["columns"])
            w.writerows(s["table"]["rows"])
    w.writerow([])
    w.writerow([DISCLAIMER])
    return buf.getvalue().encode("utf-8-sig")


def render_xlsx(data: dict) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws.append([data["title"]])
    ws["A1"].font = Font(bold=True, size=14)
    for k in ("organization", "period", "jurisdiction", "generated_at", "generated_by", "methodology"):
        ws.append([k.replace("_", " ").title(), data[k]])
    for s in data["sections"]:
        for p in s.get("paragraphs", []):
            ws.append([s["heading"], p])
    ws.append(["Disclaimer", DISCLAIMER])
    ws.column_dimensions["A"].width = 22
    ws.column_dimensions["B"].width = 120
    for s in data["sections"]:
        t = s.get("table")
        if not t:
            continue
        sh = wb.create_sheet(s["heading"][:28].replace("/", "-").replace(":", ""))
        sh.append(t["columns"])
        for c in sh[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="0B1B33")
        for r in t["rows"]:
            sh.append([v if isinstance(v, (int, float)) else str(v) for v in r])
        for col in sh.columns:
            sh.column_dimensions[col[0].column_letter].width = min(60, max(10, max(len(str(c.value or "")) for c in col[:50]) + 2))
            for c in col[1:]:
                c.alignment = Alignment(wrap_text=True, vertical="top")
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


RENDERERS = {"pdf": render_pdf, "csv": render_csv, "xlsx": render_xlsx}


def generate(db: Session, org: Organization, user: User, report_type: str, fmt: str, params: dict) -> Report:
    if fmt not in RENDERERS:
        raise ValueError("format must be pdf, csv or xlsx")
    data = build(db, org, report_type, params, user)
    content = RENDERERS[fmt](data)
    rel = f"org_{org.id}/{report_type}_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}.{fmt}"
    path = settings.report_dir / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    r = Report(organization_id=org.id, report_type=report_type, title=data["title"], format=fmt, parameters=params,
               file_path=rel, size_bytes=len(content), checksum=hashlib.sha256(content).hexdigest(), generated_by_id=user.id)
    db.add(r)
    db.commit()
    return r
