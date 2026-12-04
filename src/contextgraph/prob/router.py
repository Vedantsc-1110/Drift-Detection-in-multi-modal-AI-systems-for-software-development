"""Groq-first routing with validated Ollama fallback for extraction callers."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from collections import OrderedDict
from contextlib import closing
from pathlib import Path

from .client import Completion, JsonModelClient, OllamaClient, ProviderError, model_identity
from .groq_client import DEFAULT_MODEL_ID, GroqClient
from .json_validator import response_schema, validate_response


class ProvidersUnavailable(RuntimeError):
    pass


class Router:
    def __init__(self, primary, fallback=None, *, cache_path=None):
        self.primary = primary
        self.fallback = fallback
        self.cache_path = Path(cache_path) if cache_path else None
        self._cache = OrderedDict()

    @classmethod
    def from_env(cls, *, ollama_model=None, allow_external=False):
        key = os.environ.get("GROQ_API_KEY", "").strip()
        model = (ollama_model or os.environ.get("OLLAMA_MODEL", "")).strip()
        groq_model = os.environ.get("GROQ_MODEL", "").strip() or DEFAULT_MODEL_ID
        strict_setting = os.environ.get("GROQ_STRICT_SCHEMA")
        strict_schema = groq_model == DEFAULT_MODEL_ID if strict_setting is None else strict_setting == "1"
        attempts = int(os.environ.get("LLM_MAX_ATTEMPTS", "2"))
        primary = (GroqClient(model=groq_model, api_key=key, attempts=attempts,
                              timeout=float(os.environ.get("GROQ_TIMEOUT_SECONDS", "30")),
                              strict_schema=strict_schema)
                   if key and allow_external else None)
        fallback = (OllamaClient(model, host=os.environ.get("OLLAMA_HOST", "http://localhost:11434"),
                                 attempts=attempts, timeout=float(os.environ.get("OLLAMA_TIMEOUT_SECONDS", "120")))
                    if model else None)
        return cls(primary, fallback, cache_path=os.environ.get("CONTEXTGRAPH_LLM_CACHE"))

    def _cached(self, key, completion=None):
        if completion is None and key in self._cache:
            self._cache.move_to_end(key)
            return self._cache[key]
        if completion is not None:
            self._cache[key] = completion
            self._cache.move_to_end(key)
            if len(self._cache) > 128:
                self._cache.popitem(last=False)
        if not self.cache_path:
            return None
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            descriptor = os.open(self.cache_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(descriptor)
        with closing(sqlite3.connect(self.cache_path, timeout=3)) as conn, conn:
            conn.execute("CREATE TABLE IF NOT EXISTS completions "
                         "(request TEXT PRIMARY KEY, provider TEXT, model TEXT, response TEXT)")
            if completion is not None:
                conn.execute("INSERT OR REPLACE INTO completions VALUES (?, ?, ?, ?)",
                             (key, completion.provider, completion.model, completion.text))
                conn.execute("DELETE FROM completions WHERE rowid IN "
                             "(SELECT rowid FROM completions ORDER BY rowid DESC LIMIT -1 OFFSET 2048)")
                return None
            row = conn.execute("SELECT response, provider, model FROM completions WHERE request=?", (key,)).fetchone()
            return Completion(*row) if row else None

    def _responses(self, system, user, errors, schema=None):
        for client in (self.primary, self.fallback):
            if client is None:
                continue
            key = None
            try:
                if schema is not None and isinstance(client, JsonModelClient):
                    parameters = [client.name, getattr(client, "host", ""), getattr(client, "seed", None),
                                  getattr(client, "max_tokens", None),
                                  getattr(client, "strict_schema", False), schema, system, user]
                    key = hashlib.sha256(json.dumps(parameters, sort_keys=True).encode()).hexdigest()
                    try:
                        cached = self._cached(key)
                    except (OSError, sqlite3.Error):
                        errors.append("local completion cache could not be read")
                        cached = None
                    if cached is not None:
                        yield cached, key, True
                        continue
                    result = client.complete(system, user, schema=schema)
                elif hasattr(client, "complete"):
                    result = client.complete(system, user)
                else:
                    provider, model = model_identity(client.name)
                    result = Completion(client.complete_json(system, user), provider, model)
            except Exception as exc:
                reason = str(exc) if isinstance(exc, ProviderError) else type(exc).__name__
                errors.append(f"{client.name} failed: {reason}")
                continue
            yield result, key, False
        if not errors:
            errors.append("no configured provider (set OLLAMA_MODEL or authorize Groq and set GROQ_API_KEY)")

    def complete_json(self, system, user):
        """Original unchecked raw-text API for existing integrations."""
        errors = []
        for result, _, _ in self._responses(system, user, errors):
            return result.text, result.name, errors
        raise ProvidersUnavailable("; ".join(errors))

    def extract(self, system, user, *, validator=validate_response, located=None, schema=None):
        """Return validated claims and diagnostics, even when every provider fails."""
        errors = []
        if located is not None:
            schema = response_schema(located)
        for completion, cache_key, cached in self._responses(system, user, errors, schema):
            result = (validate_response(completion.text, completion.name, strict=True, document=located)
                      if located is not None and cache_key is not None
                      else validator(completion.text, completion.name))
            errors.extend(f"{completion.name}: {error}" for error in result["errors"])
            if not result["errors"] or (schema is None and result["claims"]):
                if cache_key and not cached and not result["errors"]:
                    try:
                        self._cached(cache_key, completion)
                    except (OSError, sqlite3.Error):
                        errors.append("local completion cache could not be written")
                return {**result, "errors": errors, "provider": completion.provider,
                        "model_id": completion.model, "cached": cached}
        return {"claims": [], "model": "", "provider": "", "model_id": "", "errors": errors}


def extract_response(router, system, user, *, validator=validate_response, fallback_name="", located=None):
    """Accept current routers and older clients that return a text or response tuple."""
    if router is None:
        router = Router.from_env()
    if isinstance(router, Router):
        return router.extract(system, user, validator=validator, located=located)
    if hasattr(router, "extract"):
        return router.extract(system, user, validator=validator)
    # Clients implementing the original single-provider interface can use the
    # same validation, including legacy sidecar mocks.
    if hasattr(router, "name"):
        return Router(router).extract(system, user, validator=validator,
                                      located=located if isinstance(router, JsonModelClient) else None)
    try:
        raw = router.complete_json(system, user)
    except Exception as exc:
        return {"claims": [], "model": "", "provider": "", "model_id": "", "errors": [type(exc).__name__]}
    name, errors = fallback_name, []
    if isinstance(raw, tuple):
        raw, name, errors = raw
    provider, model = model_identity(name)
    result = validator(raw, name)
    return {**result, "provider": provider, "model_id": model, "errors": [*errors, *result["errors"]]}
