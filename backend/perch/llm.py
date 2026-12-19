"""Thin, provider-agnostic LLM wrapper with a disk cache.

Providers: "anthropic" (Claude, the default) or any OpenAI-compatible chat endpoint
("groq", or "openai_compat" with PERCH_LLM_BASE_URL, e.g. a local Ollama server).

Why a cache: the demo mission is fixed, so its LLM outputs are computed once and shipped with the
deploy. The live app then works even with no API key or an exhausted quota; only new questions
and custom scenarios call the API live. Every caller has a deterministic fallback when this
returns None.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
from pathlib import Path
from typing import Any

from .config import DATA

log = logging.getLogger("perch.llm")
PROVIDER = os.getenv("PERCH_PROVIDER", "anthropic").strip().lower() or "anthropic"
DEFAULT_MODELS = {"anthropic": "claude-opus-5-5", "groq": "openai/gpt-oss-120b", "openai_compat": "llama3.2"}
BASE_URLS = {"groq": "https://api.groq.com/openai/v1"}
MODEL = os.getenv("PERCH_MODEL") or DEFAULT_MODELS.get(PROVIDER, "claude-opus-5-5")
CACHE_PATH = Path(os.getenv("PERCH_LLM_CACHE", DATA / "llm_cache.json"))


class LLM:
    def __init__(self, model: str = MODEL, cache_path: Path = CACHE_PATH, provider: str = PROVIDER):
        self.provider = provider
        self.model = model
        self.cache_path = cache_path
        self._lock = threading.Lock()
        self.cache: dict[str, Any] = {}
        if cache_path.exists():
            self.cache = json.loads(cache_path.read_text(encoding="utf-8"))
        self.client = None   # anthropic.Anthropic, or an httpx.Client for OpenAI-compatible providers
        if os.getenv("PERCH_LLM", "on") == "off":
            return
        if provider == "anthropic":
            if os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN"):
                import anthropic
                self.client = anthropic.Anthropic(max_retries=2, timeout=60)
        else:
            key = os.getenv("GROQ_API_KEY") if provider == "groq" else os.getenv("PERCH_LLM_API_KEY", "none")
            base = os.getenv("PERCH_LLM_BASE_URL") or BASE_URLS.get(provider)
            if key and base:
                import httpx
                self.client = httpx.Client(base_url=base.rstrip("/"), timeout=90,
                                           headers={"Authorization": f"Bearer {key}"})

    @classmethod
    def offline(cls) -> "LLM":
        """No API and no disk cache: for what-if runs that must not spend quota or touch the shipped cache."""
        llm = cls.__new__(cls)
        llm.provider, llm.model, llm.cache_path, llm.client = PROVIDER, MODEL, None, None
        llm._lock, llm.cache = threading.Lock(), {}
        return llm

    @property
    def display_name(self) -> str:
        if self.provider == "anthropic":
            return "Claude"
        name = self.model.split("/")[-1]
        return f"{name} via Groq" if self.provider == "groq" else name

    @property
    def label(self) -> str:
        return f"{self.provider}:{self.model}"

    def chat(self, payload: dict) -> dict:
        """POST /chat/completions on an OpenAI-compatible provider, retrying rate limits."""
        import time
        for attempt in range(4):
            r = self.client.post("/chat/completions", json={"model": self.model, **payload})
            if r.status_code == 429 and attempt < 3:
                wait = float(r.headers.get("retry-after", 2 + 3 * attempt))
                if wait > 20:   # a daily/long limit: fail now so callers fall back instead of hanging
                    raise RuntimeError(f"rate limited for {wait:.0f}s: {r.text[:200]}")
                time.sleep(wait)
                continue
            if r.status_code >= 400:
                raise RuntimeError(f"{r.status_code} {r.text[:300]}")
            return r.json()
        raise RuntimeError("rate limited")

    @property
    def live(self) -> bool:
        return self.client is not None

    def _key(self, *parts: Any) -> str:
        blob = json.dumps([self.model, *parts], sort_keys=True, default=str)
        return hashlib.sha256(blob.encode()).hexdigest()[:24]

    def _save(self) -> None:
        if self.cache_path is None:
            return
        with self._lock:
            self.cache_path.write_text(json.dumps(self.cache, indent=1, sort_keys=True), encoding="utf-8")

    def json(self, system: str, user: str, schema: dict, effort: str = "low", max_tokens: int = 4000) -> dict | None:
        """One structured-output call. Returns the parsed JSON object, or None if unavailable."""
        key = self._key("json", system, user, schema, effort)
        if key in self.cache:
            return self.cache[key]
        if not self.live:
            return None
        if self.provider != "anthropic":
            data = self._json_openai(system, user, schema)
            if data is not None:
                self.cache[key] = data
                self._save()
            return data
        import anthropic
        try:
            resp = self.client.messages.create(
                model=self.model,
                max_tokens=max_tokens,
                system=system,
                messages=[{"role": "user", "content": user}],
                output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
            )
        except anthropic.APIError as e:
            log.warning("LLM call failed: %s", e)
            return None
        if resp.stop_reason not in ("end_turn", "stop_sequence"):
            log.warning("LLM stopped with %s", resp.stop_reason)
            return None
        text = next((b.text for b in resp.content if b.type == "text"), None)
        if not text:
            return None
        data = json.loads(text)
        self.cache[key] = data
        self._save()
        return data

    def _json_openai(self, system: str, user: str, schema: dict) -> dict | None:
        msgs = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        try:
            try:
                out = self.chat({"messages": msgs, "temperature": 0.2, "response_format": {
                    "type": "json_schema", "json_schema": {"name": "result", "schema": schema, "strict": False}}})
            except RuntimeError as e:   # provider/model without json_schema: plain JSON mode + schema in the prompt
                log.info("json_schema unsupported (%s); using json_object", str(e)[:80])
                msgs[0]["content"] += "\nReply with ONLY a JSON object matching this schema:\n" + json.dumps(schema)
                out = self.chat({"messages": msgs, "temperature": 0.2, "response_format": {"type": "json_object"}})
            data = json.loads(out["choices"][0]["message"]["content"])
        except Exception as e:  # noqa: BLE001 - any provider failure falls back to the template path
            log.warning("LLM call failed: %s", e)
            return None
        missing = [k for k in schema.get("required", []) if k not in data]
        if missing:
            log.warning("LLM JSON missing %s", missing)
            return None
        return data

    def cached(self, key: str) -> Any:
        return self.cache.get(key)

    def store(self, key: str, value: Any) -> None:
        self.cache[key] = value
        self._save()


_llm: LLM | None = None


def get_llm() -> LLM:
    global _llm
    if _llm is None:
        _llm = LLM()
    return _llm
