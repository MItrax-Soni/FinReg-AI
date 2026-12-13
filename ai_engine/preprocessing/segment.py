"""Clause and section segmentation.

* :func:`segment_regulation` turns regulatory text into addressable clauses with a
  hierarchical reference such as ``(b)(1)(ii)`` (CFR style) or ``16(a)`` (RBI style),
  so that every citation can point at a specific clause.
* :func:`segment_policy` splits internal policy documents into heading-delimited sections.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

ROMAN = {"i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x", "xi", "xii", "xiii", "xiv", "xv", "xvi", "xvii", "xviii", "xix", "xx"}

_MARKER = re.compile(r"^\s*\(([A-Za-z]{1,5}|\d{1,3})\)\s*")
_NUMBERED = re.compile(r"^\s*(\d{1,3}(?:\.\d{1,3}){0,3})[.)]?\s+(?=[A-Z(\"'])")
_INLINE_MARKER = re.compile(r"^[^.;()]{1,140}?[—–-]\s?\((\w{1,4})\)\s")
_DOTTED = re.compile(r"^\s*([ivx]{1,5}|[a-h])\.\s+(?=[A-Z(]|[a-z]{2,})")
_HEADING_WORDS = re.compile(r"^\s*(chapter|part|section|annex|annexure|appendix|schedule)\s+([\w.-]+)", re.I)

MAX_CLAUSE_CHARS = 1800
MIN_CLAUSE_CHARS = 60


@dataclass
class Clause:
    ref: str
    text: str
    order: int
    heading: str = ""
    level: int = 0
    metadata: dict = field(default_factory=dict)


def _marker_type(tok: str, stack: list[tuple[str, str]]) -> str:
    """Classify a parenthesised marker as 'num', 'lower', 'roman' or 'upper'.

    Levels are assigned dynamically (first-seen nesting order), which handles both the CFR
    scheme ``(a)(1)(i)(A)`` and the RBI scheme ``5.(1)(i)(a)``. The letter/roman ambiguity
    for ``(i)``, ``(v)``, ``(x)`` is resolved from context.
    """
    if tok.isdigit():
        return "num"
    if tok.isupper():
        return "upper"
    low = tok.lower()
    if low not in ROMAN and re.fullmatch(r"(x{0,3})(ix|iv|v?i{0,3})[a-h]", low) and len(low) > 1:
        return "roman"  # inserted item, e.g. RBI "(via)" between (vi) and (vii)
    if low not in ROMAN:
        return "lower"
    types = [t for t, _ in stack]
    last_lower = next((v for t, v in reversed(stack) if t == "lower"), None)
    last_roman = next((v for t, v in reversed(stack) if t == "roman"), None)
    expected_letter = chr(ord(last_lower) + 1) if (last_lower and len(last_lower) == 1) else "a"
    if last_roman and _roman_next(last_roman) == low:
        return "roman"
    if len(low) == 1 and low == expected_letter and (not types or types[-1] == "lower"):
        return "lower"
    if low == "i" or last_roman:
        return "roman"
    return "lower" if len(low) == 1 else "roman"


_ROMAN_SEQ = ["i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x", "xi", "xii", "xiii", "xiv", "xv",
              "xvi", "xvii", "xviii", "xix", "xx"]


def _roman_next(r: str) -> str | None:
    try:
        return _ROMAN_SEQ[_ROMAN_SEQ.index(r) + 1]
    except (ValueError, IndexError):
        return None


def _seq_index(mtype: str, tok: str) -> float | None:
    t = tok.lower()
    if mtype == "num":
        return float(tok)
    if mtype in ("lower", "upper"):
        return float(ord(t[0]) - 96) if len(t) == 1 else None
    if mtype == "roman":
        base = re.match(r"(x{0,3}(?:ix|iv|v?i{0,3}))([a-h]?)$", t)
        if base and base.group(1) in _ROMAN_SEQ:
            return _ROMAN_SEQ.index(base.group(1)) + 1 + (0.1 * (ord(base.group(2)) - 96) if base.group(2) else 0)
    return None


def _place(stack: list[tuple[str, str]], mtype: str, tok: str) -> list[tuple[str, str]]:
    """Insert a marker into the hierarchy stack.

    Same-type markers continue the sibling sequence they follow (deepest match first); a
    first-in-sequence marker (1, i, a, A) whose type already exists higher up opens a new,
    deeper list (CFR's italic 5th/6th levels reuse the (1)/(i) styles).
    """
    idxs = [i for i, (t, _) in enumerate(stack) if t == mtype]
    if not idxs:
        return stack + [(mtype, tok)]
    cur = _seq_index(mtype, tok)
    if cur is not None:
        for i in reversed(idxs):
            prev = _seq_index(mtype, stack[i][1])
            if prev is not None and 0 < cur - prev <= 1.0:
                return stack[:i] + [(mtype, tok)]
        if cur == 1.0 and stack[-1][0] != mtype:
            return stack + [(mtype, tok)]
    return stack[: idxs[-1]] + [(mtype, tok)]


_CONTINUATION = re.compile(r"^(provided|explanation|note|illustration)\b|^[a-z]", re.I)


def segment_regulation(paragraphs, heading: str = "") -> list[Clause]:
    """Segment regulatory text into clauses with hierarchical references.

    ``paragraphs`` may be raw text, a list of strings (e.g. eCFR ``<P>`` elements), or a list
    of ``(text, kind)`` tuples where ``kind`` is ``"heading"`` or ``"text"``.
    Unmarked continuation paragraphs (provisos, explanations) are attached to the preceding
    clause so a citation always carries its qualifying text.
    """
    if isinstance(paragraphs, str):
        paragraphs = [p for p in re.split(r"\n\s*\n|\n(?=\s*(?:\(\w{1,5}\)|\d{1,3}\.\s))", paragraphs) if p.strip()]
    items = [(p, "text") if isinstance(p, str) else p for p in paragraphs]
    clauses: list[Clause] = []
    stack: list[tuple[str, str]] = []  # (marker_type, token)
    section_prefix = ""
    current_heading = heading
    pending_numbered_heading = False

    for raw, kind in items:
        para = re.sub(r"\s+", " ", raw).strip()
        if not para or re.search(r"\.{8,}", para):  # empty or table-of-contents dot leaders
            continue
        hw = _HEADING_WORDS.match(para)
        if kind == "heading" or (hw and len(para) < 160):
            current_heading = para
            hn = _NUMBERED.match(para + " X") if kind == "heading" else None
            if hn and re.match(r"^\s*\d", para):
                # Numbered heading ("2. Effective Date"): following unmarked text belongs to para 2.
                section_prefix = hn.group(1)
                stack = []
                pending_numbered_heading = True
            continue
        dotted = _DOTTED.match(para)
        if dotted and not _NUMBERED.match(para):
            para = f"({dotted.group(1)}) " + para[dotted.end():]
        rest = para
        marked = False
        num = _NUMBERED.match(rest)
        if num and not rest.startswith("("):
            section_prefix = num.group(1)
            stack = []
            rest = rest[num.end():]
            marked = True
        while True:
            m = _MARKER.match(rest)
            if not m:
                break
            tok = m.group(1)
            mtype = _marker_type(tok, stack)
            stack = _place(stack, mtype, tok)
            marked = True
            rest = rest[m.end():]
            if not rest.startswith("("):
                break
        # CFR style "(a) Heading—(1) Sub-heading. Text": the inline marker opens a sub-paragraph.
        inline = _INLINE_MARKER.match(rest)
        if marked and inline:
            tok = inline.group(1)
            mtype = _marker_type(tok, stack)
            types = [t for t, _ in stack]
            if mtype not in types:
                stack.append((mtype, tok))
        if not marked and pending_numbered_heading:
            marked = True  # first paragraph under a numbered heading starts that paragraph's clause
        pending_numbered_heading = False
        if not marked and clauses and (_CONTINUATION.match(para) or len(para) < MIN_CLAUSE_CHARS) \
                and len(clauses[-1].text) + len(para) < MAX_CLAUSE_CHARS:
            clauses[-1].text += " " + para
            continue
        ref = section_prefix + "".join(f"({t})" for _, t in stack)
        ref = ref or "preamble"
        level = len(stack) + (1 if section_prefix else 0)
        clauses.append(Clause(ref=ref, text=para, order=len(clauses), heading=current_heading, level=level))

    if clauses and all(c.ref.startswith("preamble") for c in clauses):
        # Unstructured section (no paragraph markers): reference it as the section text.
        for c in clauses:
            c.ref = c.ref.replace("preamble", "text", 1)
    return _normalise_sizes(clauses)


def _normalise_sizes(clauses: list[Clause]) -> list[Clause]:
    """Merge very short fragments into their predecessor and split oversized clauses."""
    out: list[Clause] = []
    for c in clauses:
        if len(c.text) <= MAX_CLAUSE_CHARS:
            out.append(c)
            continue
        parts = _split_sentences_into_windows(c.text, MAX_CLAUSE_CHARS)
        for i, part in enumerate(parts):
            out.append(Clause(ref=c.ref if i == 0 else f"{c.ref} [cont. {i + 1}]", text=part, order=0,
                              heading=c.heading, level=c.level, metadata={"split_part": i + 1}))
    for i, c in enumerate(out):
        c.order = i
    # Disambiguate duplicate refs (e.g. repeated unnumbered paragraphs).
    seen: dict[str, int] = {}
    for c in out:
        n = seen.get(c.ref, 0)
        seen[c.ref] = n + 1
        if n:
            c.ref = f"{c.ref} ¶{n + 1}"
    return out


_SENT_SPLIT = re.compile(r"(?<=[.;:])\s+(?=[A-Z(“\"])")


def split_sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENT_SPLIT.split(text) if s.strip()]


def _split_sentences_into_windows(text: str, limit: int) -> list[str]:
    sents = split_sentences(text)
    windows, cur = [], ""
    for s in sents:
        if cur and len(cur) + len(s) + 1 > limit:
            windows.append(cur)
            cur = s
        else:
            cur = f"{cur} {s}".strip()
    if cur:
        windows.append(cur)
    # Hard-split any single sentence that still exceeds the limit.
    final = []
    for w in windows:
        while len(w) > limit:
            cut = w.rfind(" ", 0, limit)
            cut = cut if cut > limit // 2 else limit
            final.append(w[:cut])
            w = w[cut:].strip()
        final.append(w)
    return final


# ---------------------------------------------------------------------------
# Policy documents
# ---------------------------------------------------------------------------

_POLICY_HEADING = re.compile(
    r"^(?:#{1,6}\s+(?P<md>.+)|(?P<num>\d{1,2}(?:\.\d{1,2}){0,3})\.?\s+(?P<numtitle>[A-Z][^.!?]{2,90})|(?P<caps>[A-Z][A-Z0-9 &/,'()-]{4,80}))$"
)


@dataclass
class Section:
    ref: str
    title: str
    text: str
    order: int


def segment_policy(text: str) -> list[Section]:
    """Split a policy document into sections using numbered, markdown or ALL-CAPS headings."""
    lines = [ln.strip() for ln in text.split("\n")]
    sections: list[Section] = []
    cur_title, cur_ref, buf = "Introduction", "0", []

    def flush():
        body = " ".join(b for b in buf if b).strip()
        if body:
            sections.append(Section(ref=cur_ref, title=cur_title, text=body, order=len(sections)))

    for ln in lines:
        if not ln:
            continue
        m = _POLICY_HEADING.match(ln)
        is_heading = bool(m) and len(ln) <= 100 and not ln.endswith((".", ";", ","))
        if is_heading:
            flush()
            buf = []
            if m.group("md"):
                cur_title = m.group("md").strip()
                nm = re.match(r"(\d{1,2}(?:\.\d{1,2}){0,3})\.?\s+(.*)", cur_title)
                cur_ref = nm.group(1) if nm else str(len(sections) + 1)
                if nm:
                    cur_title = nm.group(2)
            elif m.group("num"):
                cur_ref, cur_title = m.group("num"), m.group("numtitle").strip()
            else:
                cur_title, cur_ref = m.group("caps").title(), str(len(sections) + 1)
        else:
            buf.append(ln)
    flush()
    if not sections and text.strip():
        sections.append(Section(ref="1", title="Document", text=re.sub(r"\s+", " ", text).strip(), order=0))
    # Split very long sections so evidence excerpts stay precise.
    out: list[Section] = []
    for s in sections:
        if len(s.text) <= MAX_CLAUSE_CHARS:
            out.append(s)
        else:
            for i, part in enumerate(_split_sentences_into_windows(s.text, MAX_CLAUSE_CHARS)):
                out.append(Section(ref=s.ref if i == 0 else f"{s.ref}.p{i + 1}", title=s.title, text=part, order=0))
    for i, s in enumerate(out):
        s.order = i
    return out
