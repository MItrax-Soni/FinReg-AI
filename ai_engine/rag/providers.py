"""LLM provider abstraction.

Providers implement ``generate_json(system, user, schema)``. Application code never imports a
vendor SDK directly; it calls :func:`get_provider`. Supported:

* ``anthropic`` — Claude via the official ``anthropic`` SDK (structured JSON output).
* ``gemini``    — Google Gemini via its REST API.
* ``extractive``— no generative model; the RAG pipeline assembles answers from verbatim
  retrieved text. Always available, so the platform never depends on a paid API.

``LLM_PROVIDER=auto`` (default) selects the first provider with credentials configured.
"""
from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass

import httpx

from ai_engine.config import settings

log = logging.getLogger(__name__)


class LLMError(RuntimeError):
    pass


class LLMRefusal(LLMError):
    pass


@dataclass
class LLMResult:
    data: dict
    provider: str
    model: str
    latency_ms: int
    usage: dict


class LLMProvider:
    name = "base"
    model = ""
    generative = True

    def available(self) -> bool:
        raise NotImplementedError

    def generate_json(self, system: str, user: str, schema: dict, max_tokens: int = 16000) -> LLMResult:
        raise NotImplementedError


class AnthropicProvider(LLMProvider):
    name = "anthropic"

    def __init__(self):
        self.model = settings.anthropic_model
        self._client = None

    def available(self) -> bool:
        if os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN"):
            return True
        # Opt-in only: the SDK can also resolve credentials from an `ant auth login` profile. We only probe for
        # that when the operator explicitly sets LLM_PROVIDER=anthropic, so "auto" never starts billing silently.
        if settings.llm_provider.lower() != "anthropic":
            return False
        try:
            self._get_client()
            return True
        except Exception:  # noqa: BLE001 - no resolvable credentials
            self._client = None
            return False

    def _get_client(self):
        if self._client is None:
            import anthropic

            self._client = anthropic.Anthropic()  # credentials resolved from the environment
        return self._client

    def generate_json(self, system: str, user: str, schema: dict, max_tokens: int = 16000) -> LLMResult:
        import anthropic

        client = self._get_client()
        t0 = time.time()
        kwargs = dict(
            model=self.model, max_tokens=max_tokens, system=system,
            messages=[{"role": "user", "content": user}],
            output_config={"effort": settings.anthropic_effort, "format": {"type": "json_schema", "schema": schema}},
        )
        try:
            if settings.anthropic_fallbacks:
                try:
                    resp = client.beta.messages.create(betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs)
                except anthropic.BadRequestError as exc:
                    log.warning("Fallback-enabled request rejected (%s); retrying without fallbacks", exc.message)
                    resp = client.messages.create(**kwargs)
            else:
                resp = client.messages.create(**kwargs)
        except anthropic.AuthenticationError as exc:
            raise LLMError("Anthropic authentication failed — check ANTHROPIC_API_KEY") from exc
        except anthropic.RateLimitError as exc:
            raise LLMError("Anthropic rate limit reached after retries") from exc
        except anthropic.APIStatusError as exc:
            raise LLMError(f"Anthropic API error {exc.status_code}: {exc.message}") from exc
        except anthropic.APIConnectionError as exc:
            raise LLMError("Could not reach the Anthropic API") from exc
        if resp.stop_reason == "refusal":
            cat = getattr(getattr(resp, "stop_details", None), "category", None)
            raise LLMRefusal(f"Model declined the request (category: {cat})")
        if resp.stop_reason == "max_tokens":
            raise LLMError("Model output truncated at max_tokens")
        text = next((b.text for b in resp.content if b.type == "text"), None)
        if text is None:
            raise LLMError("No text block in model response")
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise LLMError("Model returned invalid JSON") from exc
        usage = {"input_tokens": resp.usage.input_tokens, "output_tokens": resp.usage.output_tokens}
        return LLMResult(data, self.name, getattr(resp, "model", self.model), int((time.time() - t0) * 1000), usage)


class GeminiProvider(LLMProvider):
    name = "gemini"

    def __init__(self):
        self.model = settings.gemini_model

    def available(self) -> bool:
        return bool(os.getenv("GEMINI_API_KEY"))

    def generate_json(self, system: str, user: str, schema: dict, max_tokens: int = 16000) -> LLMResult:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user + "\n\nReturn JSON conforming to this JSON Schema:\n" + json.dumps(schema)}]}],
            "generationConfig": {"responseMimeType": "application/json", "maxOutputTokens": max_tokens},
        }
        t0 = time.time()
        try:
            r = httpx.post(url, json=body, headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"]}, timeout=120)
        except httpx.HTTPError as exc:
            raise LLMError(f"Could not reach Gemini API: {exc}") from exc
        if r.status_code != 200:
            raise LLMError(f"Gemini API error {r.status_code}: {r.text[:300]}")
        payload = r.json()
        cands = payload.get("candidates") or []
        if not cands:
            raise LLMRefusal(f"Gemini returned no candidates: {payload.get('promptFeedback')}")
        text = "".join(p.get("text", "") for p in cands[0].get("content", {}).get("parts", []))
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise LLMError("Gemini returned invalid JSON") from exc
        um = payload.get("usageMetadata", {})
        return LLMResult(data, self.name, self.model, int((time.time() - t0) * 1000),
                         {"input_tokens": um.get("promptTokenCount"), "output_tokens": um.get("candidatesTokenCount")})


class ExtractiveProvider(LLMProvider):
    """Marker provider: tells the RAG pipeline to build answers from verbatim evidence only."""

    name = "extractive"
    model = "extractive-v1 (no generative model)"
    generative = False

    def available(self) -> bool:
        return True


_PROVIDERS = {"anthropic": AnthropicProvider, "gemini": GeminiProvider, "extractive": ExtractiveProvider}


def get_provider(name: str | None = None) -> LLMProvider:
    choice = (name or settings.llm_provider or "auto").lower()
    if choice == "auto":
        for cand in ("anthropic", "gemini"):
            p = _PROVIDERS[cand]()
            if p.available():
                return p
        return ExtractiveProvider()
    if choice not in _PROVIDERS:
        raise ValueError(f"Unknown LLM_PROVIDER '{choice}'")
    p = _PROVIDERS[choice]()
    if not p.available():
        log.warning("LLM provider '%s' has no credentials; using extractive mode", choice)
        return ExtractiveProvider()
    return p


def provider_status() -> dict:
    p = get_provider()
    return {"active": p.name, "model": p.model, "generative": p.generative,
            "configured": {n: cls().available() for n, cls in _PROVIDERS.items()}}
