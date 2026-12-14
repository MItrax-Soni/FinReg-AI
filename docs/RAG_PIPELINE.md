# RAG Pipeline (AI Regulation Copilot)

Implementation: `ai_engine/retrieval/hybrid.py`, `ai_engine/rag/{copilot,citations,safety,providers}.py`,
API `POST /api/v1/copilot/ask`.

```mermaid
flowchart TD
  Q[User question + optional filters<br/>jurisdiction · authority · category · regulation] --> RW[Follow-up rewrite<br/>prepends previous question for short follow-ups]
  RW --> QA[Query analysis<br/>comparative? jurisdictions mentioned?]
  QA -->|comparative US vs IN| BAL[Balanced search per jurisdiction]
  QA --> BM[BM25 over clause chunks]
  QA --> DN[Dense cosine bge-small<br/>numpy or pgvector HNSW]
  BM --> RRF[Reciprocal-rank fusion k=60]
  DN --> RRF
  BAL --> RRF
  RRF --> RR[Cross-encoder rerank<br/>ms-marco-MiniLM-L6-v2]
  RR --> EV{Evidence sufficient?<br/>rerank prob ≥ 0.02 or lexical coverage ≥ 0.25}
  EV -->|no| INS[Insufficient evidence answer<br/>with what was searched]
  EV -->|yes| SAFE[Injection screening + escape<br/>wrap as &lt;source id=S#&gt; data blocks]
  SAFE --> GEN{Provider}
  GEN -->|anthropic / gemini| LLM[Structured JSON answer<br/>key points cite S# + quote]
  GEN -->|extractive / failure| EXT[Extractive answer<br/>best-supported sentences]
  LLM --> VAL[Citation validation]
  EXT --> VAL
  VAL --> OUT[Answer · key points with support status ·<br/>interpretation · implications · sources ·<br/>confidence · disclaimer]
  OUT --> LOG[(ai_interactions:<br/>query, response, provider, chunks, flags, latency)]
```

## Indexing

* **Unit:** one chunk per regulatory clause (`document_chunks`), embedded as `"{regulation title}. {heading}. {text}"`
  (max 2,000 chars) so short list items keep their context.
* **Metadata on every chunk:** regulation id/title/citation, clause ref, authority, jurisdiction, category, version
  label, publication/effective dates, official source URL, verification status.
* **Lifecycle:** built at startup in a background thread (`build_index_on_startup`), rebuilt after ingestion or a
  manual upload, or from *Administration → System status → Rebuild*. While building, `/copilot/ask` returns 503
  instead of answering from a partial index.
* **Vector backend:** in-memory numpy matrix on SQLite; on PostgreSQL vectors are written to `chunk_vectors` and
  searched with pgvector (HNSW, cosine).

## Answer format

Every answer has: **answer**, **key regulatory points** (each with `source_ids`, optional verbatim `quote`, and a
`support_status` of supported / weak / uncited), **interpretation**, **practical compliance implications**,
**sources** (authority, regulation, citation, clause, version, dates, official URL, verification status),
**follow-up questions**, **confidence** (High/Medium/Low with reasons), **validation metrics** and the
**disclaimer**. The UI shows `[S#]` chips that open the retrieved clause in a source inspector.

## Citation validation (`citations.py`)

For each key point: drop source ids that were not retrieved (counted in `citation_validity`); verify the quote is
present in the cited source (fuzzy, normalised); compute support = 0.4·lexical overlap + 0.6·scaled embedding
similarity (or ≥ 0.75 when the quote verifies). `support ≥ 0.5` → *supported*; valid citation but lower → *weak*;
no valid citation → *uncited*. Groundedness = share of supported key points. Citations are never invented: the
sources list is built only from retrieved chunks that a key point actually cites.

## Prompt-injection defences (`safety.py`)

Retrieved and uploaded text is scanned for six pattern families — override instructions, role reassignment,
fake system/role tags, prompt exfiltration, action requests (“mark all findings as compliant”), output
manipulation. Matches are replaced with `[⚠ neutralised: possible embedded instruction]`, `<`/`>` are escaped so a
document cannot close its `<source>` block, flags are returned to the UI and logged. The system prompt states
sources are untrusted data. The Copilot has no tools and cannot change any record. The demo policy
`meridian_outsourcing_policy` contains a deliberate injection appendix to exercise this path.

## Evaluation

`data/evaluation/retrieval_gold.json`: 32 answerable questions with expected regulations + 5 unanswerable ones.
Latest results (regulation-level relevance) — hybrid: Recall@1 1.00, MRR@10 1.00, nDCG@10 0.981; BM25 only:
Recall@1 0.938. Copilot (extractive): citation validity 1.00, expected regulation cited 0.969, groundedness 0.969,
unanswerable correctly flagged 5/5. See [TESTING_REPORT](TESTING_REPORT.md) for caveats (small, developer-written
gold set).
