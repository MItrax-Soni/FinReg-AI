"""eCFR (Electronic Code of Federal Regulations) adapter.

Uses the documented eCFR Versioner API (https://www.ecfr.gov/developers/documentation/api/v1),
which exposes point-in-time text for every CFR section. This gives FinReg AI *genuine*
regulation version histories for change detection.

Access note: ecfr.gov's robots.txt lists ``/api/versioner/v1/full/`` under the comment
"Don't index developer tool links" — a directive aimed at search-engine indexing of the
developer tool links. FinReg AI uses these endpoints as the documented public API (not
crawling/indexing), at a low request rate, with an identifying User-Agent. This decision is
recorded in docs/REGULATORY_DATA_SOURCES.md.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone

from lxml import etree

from ai_engine.ingestion.base import FeedItem, PoliteClient, SourceAdapter
from ai_engine.preprocessing.extract import sha256

BASE = "https://www.ecfr.gov/api/versioner/v1"


@dataclass
class SectionVersion:
    title: int
    part: str
    section: str
    version_date: date
    amendment_date: date | None
    name: str
    substantive: bool


@dataclass
class SectionText:
    citation: str
    heading: str
    paragraphs: list[str]
    source_note: str
    version_date: date
    url: str
    api_url: str
    retrieved_at: datetime
    checksum: str
    raw_xml: bytes = field(repr=False, default=b"")


class ECFRAdapter(SourceAdapter):
    code = "ecfr"
    authority = "MULTI-US"
    jurisdiction = "US"
    ingestion_method = "official_api"
    description = "eCFR Versioner API — official point-in-time CFR text (public domain)."

    def list_versions(self, title: int, section: str) -> list[SectionVersion]:
        r = self.client.get(f"{BASE}/versions/title-{title}.json", params={"section": section}, respect_robots=False)
        out = []
        for v in r.json().get("content_versions", []):
            if v.get("removed"):
                continue
            out.append(SectionVersion(
                title=title, part=v["part"], section=v["identifier"],
                version_date=date.fromisoformat(v["date"]),
                amendment_date=date.fromisoformat(v["amendment_date"]) if v.get("amendment_date") else None,
                name=re.sub(r"\s+", " ", v.get("name", "")).strip(), substantive=bool(v.get("substantive")),
            ))
        # Deduplicate on date (non-substantive re-issues share a date).
        uniq: dict[date, SectionVersion] = {}
        for v in sorted(out, key=lambda x: (x.version_date, x.substantive)):
            uniq[v.version_date] = v
        return sorted(uniq.values(), key=lambda x: x.version_date)

    def fetch_section(self, title: int, part: str, section: str, on: date) -> SectionText:
        api_url = f"{BASE}/full/{on.isoformat()}/title-{title}.xml"
        r = self.client.get(api_url, params={"part": part, "section": section}, respect_robots=False)
        return parse_section_xml(r.content, title=title, section=section, on=on, api_url=f"{api_url}?part={part}&section={section}")

    def list_updates(self, since: date | None = None, limit: int = 50) -> list[FeedItem]:  # pragma: no cover
        # Amendment monitoring for tracked sections is driven by the backend tracker, which
        # calls list_versions() for each tracked section and compares with stored versions.
        return []


def parse_section_xml(xml: bytes, *, title: int, section: str, on: date, api_url: str) -> SectionText:
    root = etree.fromstring(xml)
    head = root.find("HEAD")
    heading = _text(head) if head is not None else f"§ {section}"
    paragraphs: list[str] = []
    for el in root.iter():
        if el.tag in ("P", "FP"):
            t = _text(el)
            if t:
                paragraphs.append(t)
    cita = root.find(".//CITA")
    source_note = _text(cita) if cita is not None else ""
    return SectionText(
        citation=f"{title} CFR {section}", heading=heading, paragraphs=paragraphs, source_note=source_note,
        version_date=on, url=f"https://www.ecfr.gov/current/title-{title}/section-{section}",
        api_url=api_url, retrieved_at=datetime.now(timezone.utc), checksum=sha256(xml), raw_xml=xml,
    )


def _text(el) -> str:
    return re.sub(r"\s+", " ", "".join(el.itertext())).strip()
