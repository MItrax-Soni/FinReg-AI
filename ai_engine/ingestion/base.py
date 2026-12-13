"""Shared ingestion primitives: a polite HTTP client and the adapter interface.

The :class:`PoliteClient` enforces the data-access rules from the project brief:
* identifies itself honestly (no browser impersonation),
* checks ``robots.txt`` before fetching non-API pages and refuses disallowed paths,
* rate-limits per host and retries transient failures with exponential backoff.
"""
from __future__ import annotations

import hashlib
import time
import urllib.robotparser
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Optional
from urllib.parse import urlparse

import httpx

from ai_engine.config import settings


class SourceAccessError(RuntimeError):
    """The source refused access, or access is not permitted (robots, WAF, HTTP error)."""


@dataclass
class FeedItem:
    """A regulatory update discovered from a feed or API listing."""

    external_id: str
    authority: str
    jurisdiction: str
    title: str
    url: str
    doc_type: str
    publication_date: Optional[date] = None
    effective_date: Optional[date] = None
    abstract: str = ""
    ingestion_method: str = "official_api"
    raw: dict = field(default_factory=dict)


@dataclass
class RawDocument:
    """Fetched document content plus full provenance."""

    url: str
    content: bytes
    content_type: str
    retrieved_at: datetime
    checksum: str
    ingestion_method: str


@dataclass
class _HostState:
    last_request: float = 0.0
    robots: Optional[urllib.robotparser.RobotFileParser] = None
    robots_status: str = "unknown"


class PoliteClient:
    def __init__(self, user_agent: str | None = None, min_interval_s: float | None = None,
                 max_retries: int = 3, timeout_s: float = 45.0, transport: httpx.BaseTransport | None = None):
        self.user_agent = user_agent or settings.http_user_agent
        self.min_interval_s = settings.http_min_interval_s if min_interval_s is None else min_interval_s
        self.max_retries = max_retries
        self._hosts: dict[str, _HostState] = {}
        self._client = httpx.Client(
            headers={"User-Agent": self.user_agent, "Accept-Encoding": "gzip, deflate"},
            timeout=timeout_s, follow_redirects=True, transport=transport,
        )

    def close(self):
        self._client.close()

    # -- robots ---------------------------------------------------------
    def robots_status(self, url: str) -> str:
        """Return 'allowed', 'disallowed', or 'unavailable' (robots.txt could not be read)."""
        host = urlparse(url).netloc
        st = self._hosts.setdefault(host, _HostState())
        if st.robots is None and st.robots_status == "unknown":
            robots_url = f"{urlparse(url).scheme}://{host}/robots.txt"
            try:
                r = self._client.get(robots_url)
                ctype = r.headers.get("content-type", "")
                if r.status_code == 200 and "text/plain" in ctype:
                    rp = urllib.robotparser.RobotFileParser()
                    rp.parse(r.text.splitlines())
                    st.robots = rp
                    st.robots_status = "parsed"
                else:
                    st.robots_status = "unavailable"
            except httpx.HTTPError:
                st.robots_status = "unavailable"
        if st.robots is None:
            return "unavailable"
        return "allowed" if st.robots.can_fetch(self.user_agent, url) else "disallowed"

    # -- fetching --------------------------------------------------------
    def get(self, url: str, *, params: dict | None = None, respect_robots: bool = True,
            accept: str | None = None) -> httpx.Response:
        if respect_robots and self.robots_status(url) == "disallowed":
            raise SourceAccessError(f"robots.txt disallows {url}")
        host = urlparse(url).netloc
        st = self._hosts.setdefault(host, _HostState())
        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            wait = st.last_request + self.min_interval_s - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            st.last_request = time.monotonic()
            try:
                headers = {"Accept": accept} if accept else None
                r = self._client.get(url, params=params, headers=headers)
            except httpx.HTTPError as exc:
                last_exc = exc
            else:
                if r.status_code in (429, 500, 502, 503, 504):
                    last_exc = SourceAccessError(f"HTTP {r.status_code} from {host}")
                elif r.status_code >= 400:
                    raise SourceAccessError(f"HTTP {r.status_code} from {url}")
                elif _looks_like_waf_block(r):
                    raise SourceAccessError(f"{host} rejected the automated request (WAF block page)")
                else:
                    return r
            if attempt < self.max_retries:
                time.sleep(min(2 ** attempt * 2, 20))
        raise SourceAccessError(f"Failed after {self.max_retries + 1} attempts: {last_exc}")

    def fetch_document(self, url: str, ingestion_method: str, respect_robots: bool = True) -> RawDocument:
        r = self.get(url, respect_robots=respect_robots)
        return RawDocument(
            url=str(r.url), content=r.content, content_type=r.headers.get("content-type", ""),
            retrieved_at=datetime.now(timezone.utc), checksum=hashlib.sha256(r.content).hexdigest(),
            ingestion_method=ingestion_method,
        )


def _looks_like_waf_block(r: httpx.Response) -> bool:
    if "text/html" not in r.headers.get("content-type", ""):
        return False
    head = r.text[:600].lower()
    return ("request rejected" in head or "unauthorised access" in head or "unauthorized access" in head) and len(r.content) < 3000


class SourceAdapter:
    """Interface implemented by every regulatory source adapter."""

    code: str = ""
    authority: str = ""
    jurisdiction: str = ""
    ingestion_method: str = "official_api"
    description: str = ""

    def __init__(self, client: PoliteClient | None = None):
        self.client = client or PoliteClient()

    def list_updates(self, since: date | None = None, limit: int = 50) -> list[FeedItem]:
        raise NotImplementedError

    def access_policy(self) -> dict:
        return {"method": self.ingestion_method, "automated": True, "notes": self.description}
