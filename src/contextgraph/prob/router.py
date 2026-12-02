"""Groq-first routing with validated Ollama fallback for extraction callers."""

from __future__ import annotations

import os

from .client import Completion, OllamaClient, ProviderError, model_identity
from .groq_client import GroqClient
from .json_validator import validate_response


class ProvidersUnavailable(RuntimeError):
    pass


class Router:
    def __init__(self, primary, fallback=None):
        self.primary = primary
        self.fallback = fallback

    @classmethod
    def from_env(cls, *, ollama_model=None):
        key = os.environ.get("GROQ_API_KEY", "").strip()
        model = (ollama_model or os.environ.get("OLLAMA_MODEL", "")).strip()
        attempts = int(os.environ.get("LLM_MAX_ATTEMPTS", "2"))
        primary = (GroqClient(api_key=key, attempts=attempts,
                              timeout=float(os.environ.get("GROQ_TIMEOUT_SECONDS", "30"))) if key else None)
        fallback = (OllamaClient(model, host=os.environ.get("OLLAMA_HOST", "http://localhost:11434"),
                                 attempts=attempts, timeout=float(os.environ.get("OLLAMA_TIMEOUT_SECONDS", "120")))
                    if model else None)
        return cls(primary, fallback)

    def _responses(self, system, user, errors):
        for client in (self.primary, self.fallback):
            if client is None:
                continue
            try:
                if hasattr(client, "complete"):
                    result = client.complete(system, user)
                else:
                    provider, model = model_identity(client.name)
                    result = Completion(client.complete_json(system, user), provider, model)
            except Exception as exc:
                reason = str(exc) if isinstance(exc, ProviderError) else type(exc).__name__
                errors.append(f"{client.name} failed: {reason}")
                continue
            yield result
        if not errors:
            errors.append("no configured provider (set GROQ_API_KEY or OLLAMA_MODEL)")

    def complete_json(self, system, user):
        """Original unchecked raw-text API for existing integrations."""
        errors = []
        for result in self._responses(system, user, errors):
            return result.text, result.name, errors
        raise ProvidersUnavailable("; ".join(errors))

    def extract(self, system, user, *, validator=validate_response):
        """Return validated claims and diagnostics, even when every provider fails."""
        errors = []
        for completion in self._responses(system, user, errors):
            result = validator(completion.text, completion.name)
            errors.extend(f"{completion.name}: {error}" for error in result["errors"])
            if result["claims"] or not result["errors"]:
                return {**result, "errors": errors, "provider": completion.provider, "model_id": completion.model}
        return {"claims": [], "model": "", "provider": "", "model_id": "", "errors": errors}


def extract_response(router, system, user, *, validator=validate_response, fallback_name=""):
    """Accept current routers and older clients that return a text or response tuple."""
    if router is None:
        router = Router.from_env()
    if hasattr(router, "extract"):
        return router.extract(system, user, validator=validator)
    # Clients implementing the original single-provider interface can use the
    # same validation, including legacy sidecar mocks.
    if hasattr(router, "name"):
        return Router(router).extract(system, user, validator=validator)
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
