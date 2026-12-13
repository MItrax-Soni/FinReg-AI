"""Element-level evaluation of the gap engine against the developer-written answer key.

Positive class = a control element the answer key says is ABSENT from a policy (a real gap).
For each (document, element) pair in the answer key, the engine's verdict is read from the
findings of the assessments that used that document:
  * "covered"  — the element appears in covered_elements of at least one finding;
  * "gap"      — it appears only in missing_elements;
  * "untested" — no assessed obligation required that element (excluded from metrics).

Caveat: the answer key and demo policies were written by the developer, and the element-semantic
threshold was calibrated on this same set, so these numbers are optimistic and small-sample.
"""
from __future__ import annotations

import json
from pathlib import Path

from ai_engine.config import DATA_DIR

ANSWER_KEY = DATA_DIR / "demo" / "ANSWER_KEY.json"


def evaluate(findings_by_doc: dict[str, list[dict]]) -> dict:
    """findings_by_doc: document stem -> list of findings ({covered_elements, missing_elements})."""
    key = json.loads(ANSWER_KEY.read_text(encoding="utf-8"))
    rows, tp, fp, fn, tn = [], 0, 0, 0, 0
    for stem, spec in key["documents"].items():
        fs = findings_by_doc.get(stem, [])
        covered = {e["code"] for f in fs for e in f.get("covered_elements", [])}
        missing = {e["code"] for f in fs for e in f.get("missing_elements", [])}
        truth = {c: "gap" for c in spec["absent_elements"]} | {c: "covered" for c in spec["present_elements"]}
        for code, expected in truth.items():
            verdict = "covered" if code in covered else ("gap" if code in missing else "untested")
            rows.append({"document": stem, "element": code, "expected": expected, "engine": verdict})
            if verdict == "untested":
                continue
            if expected == "gap":
                tp += verdict == "gap"
                fn += verdict == "covered"
            else:
                fp += verdict == "gap"
                tn += verdict == "covered"
    tested = tp + fp + fn + tn
    prec = tp / (tp + fp) if tp + fp else None
    rec = tp / (tp + fn) if tp + fn else None
    f1 = 2 * prec * rec / (prec + rec) if prec and rec else None
    return {
        "task": "gap_detection_element_level",
        "metrics": {"gap_precision": prec, "gap_recall": rec, "gap_f1": f1, "accuracy": (tp + tn) / tested if tested else None,
                    "tp": tp, "fp": fp, "fn": fn, "tn": tn, "tested_pairs": tested,
                    "untested_pairs": sum(1 for r in rows if r["engine"] == "untested")},
        "rows": rows,
        "caveat": ("Developer-written synthetic policies and answer key (n small); the semantic element threshold was "
                   "calibrated on this set. Treat as a regression check, not an accuracy claim."),
    }


def main_from_db(db) -> dict:
    from sqlalchemy import select

    from app.models import ComplianceAssessment, ComplianceFinding, PolicyDocument

    by_doc: dict[str, list[dict]] = {}
    docs = {d.id: Path(d.filename).stem for d in db.scalars(select(PolicyDocument))}
    for a in db.scalars(select(ComplianceAssessment).where(ComplianceAssessment.status == "completed")):
        fs = db.scalars(select(ComplianceFinding).where(ComplianceFinding.assessment_id == a.id)).all()
        for did in a.policy_document_ids:
            stem = docs.get(did)
            if stem and len(a.policy_document_ids) == 1:  # single-document assessments only, for attribution
                by_doc.setdefault(stem, []).extend(
                    {"covered_elements": f.covered_elements, "missing_elements": f.missing_elements} for f in fs)
    return evaluate(by_doc)
