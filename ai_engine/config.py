"""Runtime configuration for the AI engine.

The engine is a plain library: it reads a few environment variables but has no web or
database dependencies, so it can be unit-tested and reused from workers or scripts.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("FINREG_DATA_DIR", REPO_ROOT / "data"))
TAXONOMY_PATH = DATA_DIR / "taxonomy" / "regulatory_taxonomy.json"
CORPUS_DIR = DATA_DIR / "corpus"
MODELS_DIR = Path(os.getenv("FINREG_MODELS_DIR", DATA_DIR / "models"))


def _bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class EngineSettings:
    embedding_model: str = field(default_factory=lambda: os.getenv("EMBEDDING_MODEL", "BAAI/bge-small-en-v1.5"))
    reranker_model: str = field(default_factory=lambda: os.getenv("RERANKER_MODEL", "cross-encoder/ms-marco-MiniLM-L6-v2"))
    enable_dense: bool = field(default_factory=lambda: _bool("ENABLE_DENSE_RETRIEVAL", True))
    enable_reranker: bool = field(default_factory=lambda: _bool("ENABLE_RERANKER", True))
    llm_provider: str = field(default_factory=lambda: os.getenv("LLM_PROVIDER", "auto"))
    anthropic_model: str = field(default_factory=lambda: os.getenv("ANTHROPIC_MODEL", "claude-opus-5-5"))
    anthropic_effort: str = field(default_factory=lambda: os.getenv("ANTHROPIC_EFFORT", "medium"))
    anthropic_fallbacks: bool = field(default_factory=lambda: _bool("ANTHROPIC_ENABLE_FALLBACKS", True))
    gemini_model: str = field(default_factory=lambda: os.getenv("GEMINI_MODEL", "gemini-2.5-flash"))
    http_user_agent: str = field(
        default_factory=lambda: os.getenv(
            "INGESTION_USER_AGENT",
            "FinRegAI-research-client/1.0 (regulatory research; low-rate; honours robots.txt)",
        )
    )
    http_min_interval_s: float = field(default_factory=lambda: float(os.getenv("INGESTION_MIN_INTERVAL_S", "1.5")))


settings = EngineSettings()
