"""Federal Register API adapter — the US regulatory update feed.

https://www.federalregister.gov/developers/documentation/api/v1 — public, keyless JSON API.
Each agency is queried separately so the feed can be filtered by regulator.
"""
from __future__ import annotations

from datetime import date

from ai_engine.ingestion.base import FeedItem, SourceAdapter

BASE = "https://www.federalregister.gov/api/v1/documents.json"

AGENCY_SLUGS = {
    "FINCEN": "financial-crimes-enforcement-network",
    "SEC": "securities-and-exchange-commission",
    "CFPB": "consumer-financial-protection-bureau",
    "OCC": "comptroller-of-the-currency",
    "FDIC": "federal-deposit-insurance-corporation",
    "FRB": "federal-reserve-system",
    "TREASURY": "treasury-department",
}

FIELDS = ["title", "publication_date", "effective_on", "type", "document_number", "html_url",
          "pdf_url", "abstract", "agencies", "cfr_references", "action", "dates", "significant"]


class FederalRegisterAdapter(SourceAdapter):
    jurisdiction = "US"
    ingestion_method = "official_api"

    def __init__(self, authority: str, client=None):
        super().__init__(client)
        if authority not in AGENCY_SLUGS:
            raise ValueError(f"Unknown Federal Register agency {authority}")
        self.authority = authority
        self.code = f"federal_register:{authority.lower()}"
        self.description = f"Federal Register API — documents from {AGENCY_SLUGS[authority]}"

    def list_updates(self, since: date | None = None, limit: int = 50) -> list[FeedItem]:
        params: list[tuple[str, str]] = [
            ("per_page", str(min(limit, 100))), ("order", "newest"),
            ("conditions[agencies][]", AGENCY_SLUGS[self.authority]),
            # Rules, proposed rules and notices are the regulatory-relevant document types.
            ("conditions[type][]", "RULE"), ("conditions[type][]", "PRORULE"), ("conditions[type][]", "NOTICE"),
        ]
        if since:
            params.append(("conditions[publication_date][gte]", since.isoformat()))
        params += [("fields[]", f) for f in FIELDS]
        r = self.client.get(BASE, params=params, respect_robots=False)
        items = []
        for d in r.json().get("results", []):
            items.append(FeedItem(
                external_id=f"FR:{d['document_number']}", authority=self.authority, jurisdiction="US",
                title=d.get("title", "").strip(), url=d.get("html_url", ""),
                doc_type=d.get("type") or "Notice",
                publication_date=_d(d.get("publication_date")), effective_date=_d(d.get("effective_on")),
                abstract=(d.get("abstract") or "").strip(), ingestion_method=self.ingestion_method,
                raw={"document_number": d.get("document_number"), "pdf_url": d.get("pdf_url"),
                     "cfr_references": d.get("cfr_references") or [], "action": d.get("action"),
                     "dates": d.get("dates"), "significant": d.get("significant"),
                     "agencies": [a.get("name") for a in d.get("agencies") or [] if a.get("name")]},
            ))
        return items


def _d(v):
    return date.fromisoformat(v) if v else None
