"""Fetch the tracked regulatory corpus from official sources into provenance-stamped snapshots.

Usage:  python scripts/fetch_corpus.py [--only KEY ...] [--max-versions N]

For each regulation in data/corpus/tracked_regulations.json this script:
  1. calls the source adapter (eCFR API / RBI pages / SEBI circular PDF),
  2. stores the raw bytes under data/corpus/raw/<key>/ (for checksum verification),
  3. writes data/corpus/snapshots/<key>.json with paragraphs + provenance for every version.
Failures are recorded in data/corpus/fetch_log.json — nothing is silently skipped.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import traceback
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ai_engine.ingestion.base import PoliteClient  # noqa: E402
from ai_engine.ingestion.ecfr import ECFRAdapter  # noqa: E402
from ai_engine.ingestion.rbi import RBIAdapter  # noqa: E402
from ai_engine.ingestion.sebi import SEBIAdapter, fetch_circular  # noqa: E402

CORPUS = ROOT / "data" / "corpus"
SNAP = CORPUS / "snapshots"
RAW = CORPUS / "raw"

JURISDICTION = {"FINCEN": "US", "SEC": "US", "OCC": "US", "FDIC": "US", "FRB": "US", "CFPB": "US",
                "RBI": "IN", "SEBI": "IN"}


def _iso(d):
    return d.isoformat() if d else None


def _fr_dates(note: str) -> list[date]:
    out = []
    for m in re.finditer(r"(Jan|Feb|Mar|Apr|May|June?|July?|Aug|Sept?|Oct|Nov|Dec)\.? (\d{1,2}), (\d{4})", note):
        mon = m.group(1)[:3]
        try:
            out.append(datetime.strptime(f"{mon} {m.group(2)} {m.group(3)}", "%b %d %Y").date())
        except ValueError:
            pass
    return out


def fetch_ecfr(spec: dict, adapter: ECFRAdapter, max_versions: int) -> dict:
    f = spec["fetch"]
    versions = adapter.list_versions(f["title"], f["section"])
    if not versions:
        raise RuntimeError("eCFR returned no versions")
    substantive = [v for v in versions if v.substantive] or versions
    chosen = substantive[-max_versions:]
    out_versions = []
    for v in chosen:
        st = adapter.fetch_section(f["title"], v.part, v.section, v.version_date)
        raw_dir = RAW / spec["key"]
        raw_dir.mkdir(parents=True, exist_ok=True)
        (raw_dir / f"{v.version_date}.xml").write_bytes(st.raw_xml)
        out_versions.append({
            "version_label": f"eCFR version effective {v.version_date}",
            "version_date": _iso(v.version_date), "amendment_date": _iso(v.amendment_date),
            "heading": st.heading, "source_url": f"https://www.ecfr.gov/on/{v.version_date}/title-{f['title']}/section-{f['section']}",
            "api_url": st.api_url, "retrieved_at": st.retrieved_at.isoformat(), "checksum": st.checksum,
            "source_note": st.source_note, "paragraphs": [[p, "text"] for p in st.paragraphs],
            "raw_path": f"raw/{spec['key']}/{v.version_date}.xml",
        })
    latest = out_versions[-1]
    fr_dates = _fr_dates(latest["source_note"])
    title = re.sub(r"^§\s*[\w.()-]+\s*", "", latest["heading"]).strip().rstrip(".")
    return {
        "citation": f"{f['title']} CFR {f['section']}", "title": title,
        "document_url": f"https://www.ecfr.gov/current/title-{f['title']}/section-{f['section']}",
        "publication_date": _iso(min(fr_dates)) if fr_dates else None,
        "effective_date": latest["version_date"], "last_updated_date": latest["amendment_date"] or latest["version_date"],
        "ingestion_method": "official_api", "source_system": "eCFR Versioner API",
        "date_semantics": "publication_date = earliest Federal Register date in the eCFR source note; effective_date = date the current eCFR version took effect.",
        "versions": out_versions,
    }


def _effective_from_text(paragraphs, issue: date | None):
    for t, _ in paragraphs[:40]:
        if re.search(r"come into (force|effect)", t, re.I):
            m = re.search(r"(?:on|from)\s+((?:January|February|March|April|May|June|July|August|September|October|November|December) \d{1,2}, \d{4})", t)
            if m:
                return datetime.strptime(m.group(1), "%B %d, %Y").date(), t
            if re.search(r"placed on the official website|with immediate effect|immediately", t, re.I):
                return issue, t
    return None, None


def fetch_rbi_direction(spec: dict, adapter: RBIAdapter, max_versions: int) -> dict:
    f = spec["fetch"]
    url = f"https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id={f['id']}"
    current = adapter.fetch_document(url)
    docs = []
    if f.get("versions"):
        refs = adapter.list_versions(f["id"])
        for ref in refs[-(max_versions - 1):] if max_versions > 1 else []:
            if current.updated_as_on and ref.updated_as_on >= current.updated_as_on:
                continue
            docs.append((ref.updated_as_on, adapter.fetch_document(ref.url), ref.url))
    docs.append((current.updated_as_on or current.issue_date, current, url))
    out_versions = []
    for vdate, d, vurl in docs:
        raw_dir = RAW / spec["key"]
        raw_dir.mkdir(parents=True, exist_ok=True)
        (raw_dir / f"{vdate}.html").write_bytes(d.raw_html)
        out_versions.append({
            "version_label": f"Updated as on {vdate}" if vdate != d.issue_date else f"As issued {vdate}",
            "version_date": _iso(vdate), "amendment_date": _iso(vdate), "heading": d.title,
            "source_url": vurl, "api_url": None, "retrieved_at": d.retrieved_at.isoformat(), "checksum": d.checksum,
            "source_note": "; ".join(d.ref_numbers), "paragraphs": [list(p) for p in d.paragraphs],
            "raw_path": f"raw/{spec['key']}/{vdate}.html",
        })
    eff, eff_text = _effective_from_text(current.paragraphs, current.issue_date)
    return {
        "citation": current.ref_numbers[0] if current.ref_numbers else f"RBI Direction id {f['id']}",
        "reference_numbers": current.ref_numbers, "title": current.title, "document_url": url,
        "publication_date": _iso(current.issue_date), "effective_date": _iso(eff), "effective_date_basis": eff_text,
        "last_updated_date": _iso(current.updated_as_on or current.issue_date),
        "ingestion_method": "official_download", "source_system": "rbi.org.in Master Directions page",
        "date_semantics": "publication_date = issue date on the RBI page; last_updated_date = 'Updated as on' date; effective_date parsed from the commencement clause when stated.",
        "versions": out_versions,
    }


def fetch_rbi_notification(spec: dict, adapter: RBIAdapter, max_versions: int) -> dict:
    url = f"https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id={spec['fetch']['id']}&Mode=0"
    d = adapter.fetch_document(url)
    raw_dir = RAW / spec["key"]
    raw_dir.mkdir(parents=True, exist_ok=True)
    vdate = d.updated_as_on or d.issue_date
    (raw_dir / f"{vdate}.html").write_bytes(d.raw_html)
    eff, eff_text = _effective_from_text(d.paragraphs, d.issue_date)
    return {
        "citation": d.ref_numbers[0] if d.ref_numbers else f"RBI Notification id {spec['fetch']['id']}",
        "reference_numbers": d.ref_numbers, "title": d.title, "document_url": url,
        "publication_date": _iso(d.issue_date), "effective_date": _iso(eff), "effective_date_basis": eff_text,
        "last_updated_date": _iso(vdate), "ingestion_method": "official_download",
        "source_system": "rbi.org.in notification page",
        "date_semantics": "publication_date = notification date on the RBI page.",
        "versions": [{
            "version_label": f"As issued {vdate}", "version_date": _iso(vdate), "amendment_date": _iso(vdate),
            "heading": d.title, "source_url": url, "api_url": None, "retrieved_at": d.retrieved_at.isoformat(),
            "checksum": d.checksum, "source_note": "; ".join(d.ref_numbers),
            "paragraphs": [list(p) for p in d.paragraphs], "raw_path": f"raw/{spec['key']}/{vdate}.html",
        }],
    }


def fetch_sebi(spec: dict, adapter: SEBIAdapter, max_versions: int) -> dict:
    c = fetch_circular(adapter, spec["fetch"]["url"])
    paras_all = [p.strip() for p in re.split(r"\n(?=\s*(?:\d{1,2}(?:\.\d{1,2})*\.?\s|\([a-z0-9]{1,4}\)\s))", c.text) if p.strip()]
    # SEBI circulars are bilingual; the Hindi text layer is not reliably extractable (legacy
    # font encodings), so only English-language paragraphs are retained. Recorded below.
    paras = [p for p in paras_all if _devanagari_ratio(p) < 0.2]
    dropped = len(paras_all) - len(paras)
    header = re.sub(r"/\s+", "/", c.text[:1500])
    ref = re.search(r"SEBI/HO/[\w/-]+/\d{4}/\d+", header) or re.search(r"SEBI/HO/[\w/-]+/\d{4}/\d+", c.text)
    return {
        "citation": ref.group(0) if ref else "SEBI circular", "title": c.title, "document_url": c.url,
        "pdf_url": c.pdf_url, "publication_date": _iso(c.issue_date), "effective_date": None,
        "last_updated_date": _iso(c.issue_date), "ingestion_method": "official_download",
        "source_system": "sebi.gov.in circular PDF",
        "date_semantics": "publication_date = circular date on the SEBI page; effective dates vary by RE category and are not parsed.",
        "warnings": (["Scanned PDF — OCR required"] if c.needs_ocr else [])
                    + ([f"{dropped} Hindi-language paragraphs excluded (bilingual PDF; English text retained)"] if dropped else []),
        "versions": [{
            "version_label": f"As issued {c.issue_date}", "version_date": _iso(c.issue_date),
            "amendment_date": _iso(c.issue_date), "heading": c.title, "source_url": c.pdf_url, "api_url": None,
            "retrieved_at": c.retrieved_at.isoformat(), "checksum": c.checksum, "source_note": ref.group(0) if ref else "",
            "paragraphs": [[p, "text"] for p in paras], "raw_path": None,
        }],
    }


def _devanagari_ratio(text: str) -> float:
    letters = [ch for ch in text if ch.isalpha()]
    if not letters:
        return 0.0
    return sum(1 for ch in letters if "\u0900" <= ch <= "\u097f") / len(letters)


FETCHERS = {"ecfr": (fetch_ecfr, ECFRAdapter), "rbi_direction": (fetch_rbi_direction, RBIAdapter),
            "rbi_notification": (fetch_rbi_notification, RBIAdapter), "sebi_circular": (fetch_sebi, SEBIAdapter)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--max-versions", type=int)
    args = ap.parse_args()
    spec_all = json.loads((CORPUS / "tracked_regulations.json").read_text(encoding="utf-8"))
    max_versions = args.max_versions or spec_all.get("max_versions", 3)
    SNAP.mkdir(parents=True, exist_ok=True)
    client = PoliteClient()
    adapters = {}
    log = []
    for spec in spec_all["regulations"]:
        if args.only and spec["key"] not in args.only:
            continue
        kind = spec["fetch"]["adapter"]
        fn, cls = FETCHERS[kind]
        adapter = adapters.setdefault(cls, cls(client))
        started = datetime.now(timezone.utc)
        try:
            data = fn(spec, adapter, max_versions)
            snap = {"key": spec["key"], "authority": spec["authority"], "jurisdiction": JURISDICTION[spec["authority"]],
                    "category": spec["category"], "category_source": "curator",
                    "applicable_entities": spec["applicable_entities"], "verification_status": "verified_official_source",
                    "snapshot_created_at": datetime.now(timezone.utc).isoformat(), **data}
            (SNAP / f"{spec['key']}.json").write_text(json.dumps(snap, indent=1, ensure_ascii=False), encoding="utf-8")
            nparas = sum(len(v["paragraphs"]) for v in snap["versions"])
            print(f"[ok]   {spec['key']:<28} versions={len(snap['versions'])} paragraphs={nparas}  {snap['title'][:70]}")
            log.append({"key": spec["key"], "status": "ok", "versions": len(snap["versions"]), "started": started.isoformat()})
        except Exception as exc:  # recorded, never hidden
            print(f"[FAIL] {spec['key']:<28} {type(exc).__name__}: {exc}")
            log.append({"key": spec["key"], "status": "failed", "error": f"{type(exc).__name__}: {exc}",
                        "trace": traceback.format_exc()[-1500:], "started": started.isoformat()})
    client.close()
    log_path = CORPUS / "fetch_log.json"
    previous = json.loads(log_path.read_text(encoding="utf-8")).get("results", []) if log_path.exists() else []
    merged = {r["key"]: r for r in previous}
    merged.update({r["key"]: r for r in log})
    log_path.write_text(json.dumps({"run_at": datetime.now(timezone.utc).isoformat(), "results": list(merged.values())}, indent=1), encoding="utf-8")
    failed = [r for r in log if r["status"] != "ok"]
    print(f"\n{len(log) - len(failed)} ok, {len(failed)} failed")


if __name__ == "__main__":
    main()
