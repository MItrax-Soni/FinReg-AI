"""SEBI adapter — public RSS feed (https://www.sebi.gov.in/sebirss.xml).

SEBI's robots.txt permits general access. The feed mixes circulars, regulations, orders and
press releases; the document type is derived from the URL path.
"""
from __future__ import annotations

import re
from datetime import date, datetime

from ai_engine.ingestion.base import FeedItem, SourceAdapter

FEED = "https://www.sebi.gov.in/sebirss.xml"

_TYPE_BY_PATH = [
    ("/legal/circulars/", "Circular"),
    ("/legal/master-circulars/", "Master Circular"),
    ("/legal/regulations/", "Regulations"),
    ("/legal/rules/", "Rules"),
    ("/legal/guidelines/", "Guidelines"),
    ("/reports-and-statistics/", "Report"),
    ("/media-and-notifications/press-releases/", "Press Release"),
    ("/media/press-releases/", "Press Release"),
    ("/enforcement/orders/", "Enforcement Order"),
    ("/enforcement/", "Enforcement Action"),
    ("/filings/", "Filing"),
]


class SEBIAdapter(SourceAdapter):
    code = "sebi"
    authority = "SEBI"
    jurisdiction = "IN"
    ingestion_method = "rss_feed"
    description = "SEBI public RSS feed (circulars, regulations, orders, press releases)."

    def list_updates(self, since: date | None = None, limit: int = 50) -> list[FeedItem]:
        import feedparser

        r = self.client.get(FEED, respect_robots=True)
        parsed = feedparser.parse(r.content)
        items = []
        for e in parsed.entries[:limit]:
            link = e.get("link", "")
            pub = _sebi_date(e.get("published", ""))
            if since and pub and pub < since:
                continue
            m = re.search(r"_(\d+)\.html", link)
            items.append(FeedItem(
                external_id=f"SEBI:{m.group(1) if m else link}", authority="SEBI", jurisdiction="IN",
                title=re.sub(r"\s+", " ", e.get("title", "")).strip(), url=link,
                doc_type=next((t for p, t in _TYPE_BY_PATH if p in link), "Notice"),
                publication_date=pub, abstract=re.sub(r"\s+", " ", e.get("summary", "")).strip()[:1200],
                ingestion_method="rss_feed",
            ))
        return items


def _sebi_date(s: str) -> date | None:
    m = re.match(r"(\d{1,2}) (\w{3}), (\d{4})", s.strip())
    if not m:
        return None
    try:
        return datetime.strptime(f"{m.group(1)} {m.group(2)} {m.group(3)}", "%d %b %Y").date()
    except ValueError:
        return None


class SEBICircular:
    """A SEBI circular: landing-page metadata plus the text of the attached official PDF."""

    def __init__(self, title: str, url: str, pdf_url: str, issue_date: date | None, text: str,
                 page_count: int | None, retrieved_at, checksum: str, needs_ocr: bool):
        self.title, self.url, self.pdf_url, self.issue_date = title, url, pdf_url, issue_date
        self.text, self.page_count, self.retrieved_at, self.checksum, self.needs_ocr = text, page_count, retrieved_at, checksum, needs_ocr


def fetch_circular(adapter: SEBIAdapter, url: str) -> SEBICircular:
    from bs4 import BeautifulSoup

    from ai_engine.ingestion.base import SourceAccessError
    from ai_engine.preprocessing.extract import extract

    page = adapter.client.get(url, respect_robots=True)
    soup = BeautifulSoup(page.content, "lxml")
    title = soup.find("h1").get_text(" ", strip=True) if soup.find("h1") else ""
    date_el = soup.find(class_="date_value")
    issue = None
    if date_el:
        try:
            issue = datetime.strptime(date_el.get_text(" ", strip=True).strip("| "), "%b %d, %Y").date()
        except ValueError:
            issue = None
    pdf_url = None
    for tag in soup.find_all(["iframe", "a", "embed"]):
        src = tag.get("src") or tag.get("href") or ""
        m = re.search(r"(https?://[^\s\"']+?\.pdf)", src, re.I)
        if m:
            pdf_url = m.group(1)
            break
    if not pdf_url:
        raise SourceAccessError(f"No PDF attachment found on {url}")
    raw = adapter.client.fetch_document(pdf_url, ingestion_method="official_download")
    doc = extract("circular.pdf", raw.content)
    return SEBICircular(title=title, url=url, pdf_url=pdf_url, issue_date=issue, text=doc.text,
                        page_count=doc.page_count, retrieved_at=raw.retrieved_at, checksum=raw.checksum,
                        needs_ocr=doc.needs_ocr)
