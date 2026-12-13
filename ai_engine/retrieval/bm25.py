"""Okapi BM25 over regulatory chunks (self-contained, no external index service)."""
from __future__ import annotations

import math
import re
from collections import Counter

import numpy as np

_TOKEN = re.compile(r"[a-z0-9]+(?:[.\-/][a-z0-9]+)*")
STOPWORDS = set("""a an and are as at be by for from has have in is it its of on or that the this to was were will
with which who whom shall may must such any all other than under into upon within their there these those been being
not no if each per also our we they them what when where how does do""".split())


def _stem(tok: str) -> str:
    # Light suffix stripping — enough to conflate "customers/customer", "verified/verify".
    for suf in ("ations", "ation", "ings", "ing", "ies", "ied", "es", "ed", "s"):
        if len(tok) > len(suf) + 3 and tok.endswith(suf):
            return tok[: -len(suf)] + ("y" if suf in ("ies", "ied") else "")
    return tok


def tokenize(text: str) -> list[str]:
    toks = _TOKEN.findall(text.lower())
    out = []
    for t in toks:
        if t in STOPWORDS or len(t) < 2:
            continue
        out.append(_stem(t))
        # Index dotted citations both whole and split ("1020.220" -> "1020", "220").
        if "." in t or "-" in t:
            out.extend(p for p in re.split(r"[.\-/]", t) if len(p) > 1)
    return out


class BM25Index:
    def __init__(self, k1: float = 1.4, b: float = 0.75):
        self.k1, self.b = k1, b
        self.doc_tf: list[Counter] = []
        self.doc_len = np.zeros(0)
        self.df: Counter = Counter()
        self.avgdl = 0.0
        self.idf: dict[str, float] = {}

    def fit(self, texts: list[str]) -> "BM25Index":
        self.doc_tf = [Counter(tokenize(t)) for t in texts]
        self.doc_len = np.array([sum(tf.values()) for tf in self.doc_tf], dtype=np.float32)
        self.avgdl = float(self.doc_len.mean()) if len(self.doc_len) else 0.0
        self.df = Counter()
        for tf in self.doc_tf:
            self.df.update(tf.keys())
        n = len(self.doc_tf)
        self.idf = {t: math.log(1 + (n - df + 0.5) / (df + 0.5)) for t, df in self.df.items()}
        # Inverted index for fast scoring.
        self.postings: dict[str, list[tuple[int, int]]] = {}
        for i, tf in enumerate(self.doc_tf):
            for t, c in tf.items():
                self.postings.setdefault(t, []).append((i, c))
        return self

    def scores(self, query: str) -> np.ndarray:
        s = np.zeros(len(self.doc_tf), dtype=np.float32)
        if not self.doc_tf:
            return s
        for t in set(tokenize(query)):
            idf = self.idf.get(t)
            if idf is None:
                continue
            for i, c in self.postings[t]:
                denom = c + self.k1 * (1 - self.b + self.b * self.doc_len[i] / (self.avgdl or 1))
                s[i] += idf * c * (self.k1 + 1) / denom
        return s
