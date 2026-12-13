"""Reserve Bank of India adapter.

* Update feed: RBI's public RSS feeds (notifications, press releases).
* Full text: individual Master Direction / notification pages linked from RBI, fetched one at
  a time at a low rate. RBI's robots.txt is not served to automated clients (WAF page), so
  there is no machine-readable disallow; we restrict ourselves to the published feeds and the
  specific document pages they reference.
* Version history: RBI's "Previous Versions" pages (``NotificationPreVersion.aspx``).

RBI content is © Reserve Bank of India. FinReg AI caches it locally for research with
attribution and a link to the original; see docs/REGULATORY_DATA_SOURCES.md.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime

from bs4 import BeautifulSoup

from ai_engine.ingestion.base import FeedItem, SourceAdapter, SourceAccessError
from ai_engine.preprocessing.extract import sha256

BASE = "https://www.rbi.org.in"
FEEDS = {
    "notifications": f"{BASE}/notifications_rss.xml",
    "press_releases": f"{BASE}/pressreleases_rss.xml",
}

_MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"


@dataclass
class RBIDocument:
    title: str
    url: str
    ref_numbers: list[str]
    issue_date: date | None
    updated_as_on: date | None
    paragraphs: list[tuple[str, str]]
    retrieved_at: datetime
    checksum: str
    raw_html: bytes = field(repr=False, default=b"")


@dataclass
class RBIVersionRef:
    hist_id: str
    updated_as_on: date
    url: str


def decode_feed_bytes(data: bytes) -> str:
    """RBI feeds declare UTF-8 but sometimes contain cp1252 bytes (e.g. en dashes)."""
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


class RBIAdapter(SourceAdapter):
    code = "rbi"
    authority = "RBI"
    jurisdiction = "IN"
    ingestion_method = "rss_feed"
    description = "RBI public RSS feeds (notifications, press releases) and linked document pages."

    def list_updates(self, since: date | None = None, limit: int = 50) -> list[FeedItem]:
        import feedparser

        items: list[FeedItem] = []
        for feed_name, url in FEEDS.items():
            r = self.client.get(url, respect_robots=False)  # published RSS feed
            text = decode_feed_bytes(r.content)
            parsed = feedparser.parse(text)
            for e in parsed.entries[:limit]:
                pub = _rss_date(e.get("published", ""))
                if since and pub and pub < since:
                    continue
                summary_html = e.get("summary", "")
                summary_text = re.sub(r"\s+", " ", BeautifulSoup(summary_html, "lxml").get_text(" ")).strip()
                refs = re.findall(r"RBI/[\w./-]+|[A-Z]{2,}\.[\w.]+No\.?\s?[\w./-]+|[A-Z]{3,}\.[A-Z.]+\.\d+/[\d./-]+", summary_text)
                link = e.get("link", "")
                m = re.search(r"[?&](?:Id|prid)=(\d+)", link, re.I)
                ext = f"RBI:{feed_name}:{m.group(1)}" if m else f"RBI:{feed_name}:{sha256(link.encode())[:16]}"
                items.append(FeedItem(
                    external_id=ext, authority="RBI", jurisdiction="IN",
                    title=re.sub(r"\s+", " ", e.get("title", "")).strip(), url=link,
                    doc_type=_rbi_doc_type(feed_name, e.get("title", "")),
                    publication_date=pub, abstract=summary_text[:1200], ingestion_method="rss_feed",
                    raw={"feed": feed_name, "reference_numbers": refs},
                ))
        return items

    # -- full text -------------------------------------------------------
    def fetch_document(self, url: str) -> RBIDocument:
        r = self.client.get(url, respect_robots=True)
        return parse_rbi_html(r.content, url)

    def list_versions(self, direction_id: int) -> list[RBIVersionRef]:
        url = f"{BASE}/Scripts/NotificationPreVersion.aspx?id={direction_id}"
        r = self.client.get(url, respect_robots=True)
        soup = BeautifulSoup(r.content, "lxml")
        out = []
        for a in soup.find_all("a"):
            href = a.get("href") or ""
            m = re.search(r"Histid=(\d+)", href, re.I)
            label = a.get_text(" ", strip=True)
            d = _parse_any_date(label)
            if m and d:
                out.append(RBIVersionRef(hist_id=m.group(1), updated_as_on=d,
                                         url=f"{BASE}/Scripts/NotificationPreVersion.aspx?id={direction_id}&Histid={m.group(1)}"))
        return sorted(out, key=lambda v: v.updated_as_on)


def parse_rbi_html(html: bytes, url: str) -> RBIDocument:
    soup = BeautifulSoup(html, "lxml")
    container = None
    tbl = soup.find("table", class_="td")
    if tbl is not None:
        container = tbl.find("td")
    if container is None:
        tds = soup.find_all("td")
        if not tds:
            raise SourceAccessError("RBI page has no content table; layout may have changed")
        container = max(tds, key=lambda t: len(t.get_text()))
    title = ""
    for el in container.find_all(class_="head", limit=8):
        t = re.sub(r"\s+", " ", el.get_text(" ", strip=True))
        if re.search(r"Directions?|Reserve Bank of India|Circular|Guidelines|Master", t) and not re.match(r"Chapter", t, re.I):
            title = t
            break
    header_text = " ".join(p.get_text(" ", strip=True) for p in container.find_all("p", limit=4))
    refs = re.findall(r"RBI/[\w./-]+|\b[A-Z]{2,}(?:\.[A-Z]+)+\.(?:REC\.)?(?:No\.)?\s?\d+/[\d./-]+", header_text)
    updated = re.search(r"Updated as on ([A-Za-z]+ \d{1,2}, \d{4})", title)
    paragraphs: list[tuple[str, str]] = []
    seen_toc = False
    for child in container.children:
        name = getattr(child, "name", None)
        if not name:
            continue
        if name == "table" and ("Table of Contents" in child.get_text()[:200] or child.get_text(" ", strip=True).startswith("Index")):
            seen_toc = True
            continue
        cls = child.get("class") or []
        if name == "p" and "head" in cls:
            paragraphs.append((child.get_text(" ", strip=True), "heading"))
        elif name == "p":
            t = child.get_text(" ", strip=True)
            if t and "Previous Versions" not in t:
                paragraphs.append((t, "text"))
        elif name in ("ul", "ol"):
            for li in child.find_all("li"):
                paragraphs.append((li.get_text(" ", strip=True), "text"))
        elif name == "table":
            for row in child.find_all("tr"):
                cells = [c.get_text(" ", strip=True) for c in row.find_all(["td", "th"])]
                if any(cells):
                    paragraphs.append((" | ".join(c for c in cells if c), "text"))
        elif name == "div":
            t = child.get_text(" ", strip=True)
            if t:
                paragraphs.append((t, "text"))
    # Drop the masthead paragraphs (reference numbers, date, title) which precede the body.
    body_start = 0
    for i, (t, k) in enumerate(paragraphs):
        if k == "heading":
            body_start = i
            break
    paragraphs = paragraphs[body_start:]
    issue = _parse_any_date(header_text)
    return RBIDocument(
        title=re.sub(r"\s*\(Updated as on [^)]*\)", "", title).strip() or "RBI document",
        url=url, ref_numbers=list(dict.fromkeys(refs)), issue_date=issue,
        updated_as_on=_parse_any_date(updated.group(1)) if updated else None,
        paragraphs=paragraphs, retrieved_at=datetime.now(timezone.utc), checksum=sha256(html), raw_html=html,
    )


def _rbi_doc_type(feed: str, title: str) -> str:
    if feed == "press_releases":
        return "Press Release"
    t = title.lower()
    if "master direction" in t or "directions," in t or "directions" in t:
        return "Amendment Directions" if "amendment" in t else ("Repeal Directions" if "repeal" in t else "Directions")
    if "circular" in t:
        return "Circular"
    return "Notification"


def _rss_date(s: str) -> date | None:
    if not s:
        return None
    try:
        return parsedate_to_datetime(s).date()
    except (TypeError, ValueError):
        return _parse_any_date(s)


def _parse_any_date(s: str) -> date | None:
    m = re.search(rf"({_MONTHS}|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.? (\d{{1,2}}),? (\d{{4}})", s)
    if m:
        mon = m.group(1)[:3]
        try:
            return datetime.strptime(f"{mon} {m.group(2)} {m.group(3)}", "%b %d %Y").date()
        except ValueError:
            return None
    m = re.search(rf"(\d{{1,2}}) ({_MONTHS}),? (\d{{4}})", s)
    if m:
        return datetime.strptime(f"{m.group(1)} {m.group(2)} {m.group(3)}", "%d %B %Y").date()
    return None
