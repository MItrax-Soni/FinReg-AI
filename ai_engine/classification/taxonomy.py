"""Regulatory taxonomy loader with compiled patterns."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from functools import lru_cache

from ai_engine.config import TAXONOMY_PATH


@dataclass
class Element:
    code: str
    label: str
    patterns: list[re.Pattern]

    def matches(self, text: str) -> list[str]:
        hits = []
        for p in self.patterns:
            m = p.search(text)
            if m:
                hits.append(m.group(0))
        return hits


@dataclass
class Topic:
    code: str
    label: str
    criticality: int
    description: str
    keywords: list[str]
    elements: list[Element] = field(default_factory=list)
    keyword_patterns: list[tuple[str, re.Pattern]] = field(default_factory=list)


@dataclass
class Taxonomy:
    version: str
    topics: dict[str, Topic]

    def topic(self, code: str) -> Topic | None:
        return self.topics.get(code)

    def labels(self) -> dict[str, str]:
        return {c: t.label for c, t in self.topics.items()}


@lru_cache(maxsize=1)
def load_taxonomy(path: str | None = None) -> Taxonomy:
    raw = json.loads(open(path or TAXONOMY_PATH, encoding="utf-8").read())
    topics = {}
    for t in raw["topics"]:
        elements = [Element(e["code"], e["label"], [re.compile(p, re.I) for p in e["patterns"]]) for e in t.get("elements", [])]
        kw_patterns = [(k, re.compile(r"(?<![\w-])" + re.escape(k) + r"(?![\w-])", re.I)) for k in t["keywords"]]
        topics[t["code"]] = Topic(t["code"], t["label"], int(t.get("criticality", 3)), t["description"],
                                  t["keywords"], elements, kw_patterns)
    return Taxonomy(raw["version"], topics)
