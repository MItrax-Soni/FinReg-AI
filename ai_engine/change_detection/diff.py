"""Regulation version comparison.

Aligns clauses between two versions (by reference first, then by text similarity to catch
renumbering), classifies each as added / removed / modified / renumbered / unchanged, and for
modified clauses produces a word-level diff plus semantic change signals:

* numeric threshold / amount changes (e.g. "$3,000" → "$5,000", "36 hours" → "72 hours")
* date changes
* obligation modality changes ("may" → "shall" = strengthened; reverse = weakened)
"""
from __future__ import annotations

import difflib
import re
from dataclasses import asdict, dataclass, field

from ai_engine.classification.severity import classify_change

_NUM = re.compile(r"(?:\$|₹|Rs\.?\s?)?\d[\d,]*(?:\.\d+)?(?:\s?(?:%|percent|per cent|lakh|crore|million|billion|hours?|days?|months?|years?))?", re.I)
_DATE = re.compile(r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},\s+\d{4}\b|\b\d{4}-\d{2}-\d{2}\b")
_STRONG = re.compile(r"\b(shall|must|is required to|are required to)\b", re.I)
_WEAK = re.compile(r"\b(may|should|is encouraged to|can)\b", re.I)


@dataclass
class ClauseChange:
    change_type: str  # added | removed | modified | renumbered | unchanged
    old_ref: str | None
    new_ref: str | None
    old_text: str | None
    new_text: str | None
    similarity: float = 1.0
    diff: list[dict] = field(default_factory=list)
    signals: list[dict] = field(default_factory=list)


@dataclass
class ChangeReport:
    summary: dict
    severity: dict
    changes: list[ClauseChange]

    def to_dict(self, include_unchanged: bool = False) -> dict:
        return {
            "summary": self.summary, "severity": self.severity,
            "changes": [asdict(c) for c in self.changes if include_unchanged or c.change_type != "unchanged"],
        }


def _norm_ref(ref: str) -> str:
    return re.sub(r"\s*(¶\d+|\[cont\. \d+\])", "", ref or "").strip()


def _norm_text(t: str) -> str:
    return re.sub(r"\s+", " ", t or "").strip()


def word_diff(old: str, new: str) -> list[dict]:
    a, b = old.split(), new.split()
    sm = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    out = []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            out.append({"op": "equal", "text": " ".join(a[i1:i2])})
        else:
            if i2 > i1:
                out.append({"op": "delete", "text": " ".join(a[i1:i2])})
            if j2 > j1:
                out.append({"op": "insert", "text": " ".join(b[j1:j2])})
    return out


def change_signals(old: str, new: str) -> list[dict]:
    sig = []
    old_nums = set(m.group(0).strip() for m in _NUM.finditer(old) if len(m.group(0).strip()) > 1)
    new_nums = set(m.group(0).strip() for m in _NUM.finditer(new) if len(m.group(0).strip()) > 1)
    if old_nums != new_nums:
        rem, add = sorted(old_nums - new_nums), sorted(new_nums - old_nums)
        if rem or add:
            sig.append({"type": "threshold_change", "removed": rem[:8], "added": add[:8]})
    od, nd = set(_DATE.findall(old)), set(_DATE.findall(new))
    if od != nd:
        sig.append({"type": "date_change", "removed": sorted(od - nd), "added": sorted(nd - od)})
    os_, ns = len(_STRONG.findall(old)), len(_STRONG.findall(new))
    ow, nw = len(_WEAK.findall(old)), len(_WEAK.findall(new))
    if ns > os_ and nw <= ow:
        sig.append({"type": "obligation_strengthened", "detail": f"mandatory terms {os_}→{ns}"})
    elif ns < os_:
        sig.append({"type": "obligation_weakened", "detail": f"mandatory terms {os_}→{ns}"})
    return sig


def compare_versions(old_clauses: list[tuple[str, str]], new_clauses: list[tuple[str, str]],
                     topic_criticality: int = 3, similarity_threshold: float = 0.55) -> ChangeReport:
    """Compare two versions given as ``[(ref, text), ...]`` lists in document order."""
    old = [(_norm_ref(r), _norm_text(t), r) for r, t in old_clauses]
    new = [(_norm_ref(r), _norm_text(t), r) for r, t in new_clauses]
    changes: list[ClauseChange] = []
    used_old: set[int] = set()
    used_new: set[int] = set()

    # Pass 1: exact text match anywhere (handles pure renumbering cheaply).
    old_by_text: dict[str, list[int]] = {}
    for i, (_, t, _) in enumerate(old):
        old_by_text.setdefault(t, []).append(i)
    pairs: list[tuple[int, int]] = []
    for j, (_, t, _) in enumerate(new):
        cands = [i for i in old_by_text.get(t, []) if i not in used_old]
        if cands:
            # Prefer same ref.
            i = next((c for c in cands if old[c][0] == new[j][0]), cands[0])
            used_old.add(i)
            used_new.add(j)
            pairs.append((i, j))

    # Pass 2: same reference, different text.
    old_by_ref: dict[str, list[int]] = {}
    for i, (r, _, _) in enumerate(old):
        if i not in used_old:
            old_by_ref.setdefault(r, []).append(i)
    for j, (r, t, _) in enumerate(new):
        if j in used_new or r not in old_by_ref:
            continue
        cands = [i for i in old_by_ref[r] if i not in used_old]
        if not cands:
            continue
        i = max(cands, key=lambda c: difflib.SequenceMatcher(a=old[c][1], b=t, autojunk=False).quick_ratio())
        ratio = difflib.SequenceMatcher(a=old[i][1].split(), b=t.split(), autojunk=False).ratio()
        if ratio >= 0.3:
            used_old.add(i)
            used_new.add(j)
            pairs.append((i, j))

    # Pass 3: similarity matching for remaining clauses (renumbered + edited).
    rem_old = [i for i in range(len(old)) if i not in used_old]
    for j in [j for j in range(len(new)) if j not in used_new]:
        best, best_r = None, 0.0
        for i in rem_old:
            if i in used_old:
                continue
            q = difflib.SequenceMatcher(a=old[i][1], b=new[j][1], autojunk=False).quick_ratio()
            if q < similarity_threshold:
                continue
            r = difflib.SequenceMatcher(a=old[i][1].split(), b=new[j][1].split(), autojunk=False).ratio()
            if r > best_r:
                best, best_r = i, r
        if best is not None and best_r >= similarity_threshold:
            used_old.add(best)
            used_new.add(j)
            pairs.append((best, j))

    for i, j in pairs:
        o, n = old[i], new[j]
        if o[1] == n[1]:
            ctype = "unchanged" if o[0] == n[0] else "renumbered"
            changes.append(ClauseChange(ctype, o[2], n[2], o[1], n[1], 1.0))
        else:
            ratio = difflib.SequenceMatcher(a=o[1].split(), b=n[1].split(), autojunk=False).ratio()
            changes.append(ClauseChange("modified", o[2], n[2], o[1], n[1], round(ratio, 3),
                                        word_diff(o[1], n[1]), change_signals(o[1], n[1])))
    for i in range(len(old)):
        if i not in used_old:
            changes.append(ClauseChange("removed", old[i][2], None, old[i][1], None, 0.0))
    for j in range(len(new)):
        if j not in used_new:
            changes.append(ClauseChange("added", None, new[j][2], None, new[j][1], 0.0,
                                        signals=change_signals("", new[j][1])))

    # Order by position in the new document, removed clauses at their old position.
    new_pos = {new[j][2]: j for j in range(len(new))}
    old_pos = {old[i][2]: i for i in range(len(old))}
    changes.sort(key=lambda c: (new_pos.get(c.new_ref, old_pos.get(c.old_ref, 0) + 0.5)))

    counts = {k: sum(1 for c in changes if c.change_type == k) for k in ("added", "removed", "modified", "renumbered", "unchanged")}
    thr = sum(1 for c in changes if c.change_type == "modified" for s in c.signals if s["type"] == "threshold_change")
    strengthened = sum(1 for c in changes for s in c.signals if s["type"] == "obligation_strengthened")
    dates = sum(1 for c in changes if c.change_type == "modified" for s in c.signals if s["type"] == "date_change")
    sev = classify_change(added=counts["added"], removed=counts["removed"], modified=counts["modified"],
                          threshold_changes=thr, modal_strengthened=strengthened, date_changes=dates,
                          topic_criticality=topic_criticality)
    old_chars = sum(len(t) for _, t, _ in old) or 1
    changed_chars = sum(len(c.new_text or c.old_text or "") for c in changes if c.change_type in ("added", "removed", "modified"))
    summary = {**counts, "threshold_changes": thr, "obligations_strengthened": strengthened, "date_changes": dates,
               "old_clause_count": len(old), "new_clause_count": len(new),
               "changed_text_ratio": round(min(changed_chars / old_chars, 1.0), 3)}
    return ChangeReport(summary=summary, severity=asdict(sev), changes=changes)
