"""Provider interface and bounded JSON-over-HTTP transport."""

from __future__ import annotations

import json
import math
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

MAX_RESPONSE_BYTES = 2 * 1024 * 1024


class ProviderError(RuntimeError):
    """A sanitized failure safe for extraction diagnostics."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())


def _retry_after(value):
    try:
        return float(int(value)) if value.isdecimal() else (
            parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds()
    except (ValueError, TypeError, OverflowError):
        return 0


@dataclass(frozen=True)
class Completion:
    text: str
    provider: str
    model: str

    @property
    def name(self):
        return f"{self.provider}:{self.model}" if self.provider and self.provider != "stub" and self.model else self.model


def model_identity(name):
    provider, separator, model = name.partition(":")
    if not separator:
        return ("stub" if name == "stub-test-client" else ""), name
    return provider, model


class ModelClient:
    """Common provider interface with the original raw-text method retained."""

    name = "base"

    def complete_json(self, system: str, user: str) -> str:
        raise NotImplementedError

    def complete(self, system: str, user: str) -> Completion:
        provider, model = model_identity(self.name)
        return Completion(self.complete_json(system, user), provider, model)


class JsonModelClient(ModelClient):
    error_type = ProviderError

    def __init__(self, *, timeout, attempts, transport=None):
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("provider timeout must be finite and positive")
        if type(attempts) is not int or not 1 <= attempts <= 5:
            raise ValueError("provider attempts must be an integer in [1, 5]")
        self.timeout = timeout
        self.attempts = attempts
        self.transport = transport or self._live_transport

    def _post(self, url, payload, headers=None):
        request = urllib.request.Request(
            url, data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", **(headers or {})}, method="POST",
        )
        with _opener.open(request, timeout=self.timeout) as response:
            body = response.read(MAX_RESPONSE_BYTES + 1)
        if len(body) > MAX_RESPONSE_BYTES:
            raise self.error_type("provider response exceeded size limit")
        try:
            return json.loads(body)
        except (ValueError, RecursionError):
            raise self.error_type("provider returned a malformed HTTP JSON body") from None

    def _request(self, payload):
        for attempt in range(self.attempts):
            retryable = False
            delay = 0.25 * (2 ** attempt)
            try:
                return self.transport(payload)
            except urllib.error.HTTPError as exc:
                message = f"provider returned HTTP {exc.code}"
                retryable = exc.code in {408, 429} or 500 <= exc.code <= 599
                retry_after = exc.headers.get("Retry-After", "") if exc.headers else ""
                delay = max(delay, _retry_after(retry_after))
                if delay > 60:
                    raise self.error_type(f"{message}; retry window exceeds 60 seconds") from None
                exc.close()
            except (TimeoutError, ConnectionError, urllib.error.URLError):
                message, retryable = "provider connection failed or timed out", True
            except ProviderError:
                raise
            except Exception as exc:
                message = f"provider request failed ({type(exc).__name__})"
            if not retryable or attempt + 1 == self.attempts:
                raise self.error_type(message)
            time.sleep(delay)

    def _result(self, body, content):
        if not isinstance(content, str) or not content.strip():
            raise self.error_type("provider returned empty or non-text completion content")
        reported_model = body.get("model")
        model = reported_model if isinstance(reported_model, str) and reported_model.strip() else self.model
        return Completion(content, self.provider, model)

    def complete_json(self, system, user):
        return self.complete(system, user).text


def messages(system, user):
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


class OllamaClient(JsonModelClient):
    provider = "ollama"

    def __init__(self, model, host="http://localhost:11434", timeout=120, seed=42, *, attempts=2, transport=None):
        super().__init__(timeout=timeout, attempts=attempts, transport=transport)
        if not model or not model.strip():
            raise ValueError("an Ollama model must be configured")
        self.model = model
        if "://" not in host:
            host = "http://" + host
        endpoint = urlsplit(host)
        if (endpoint.scheme not in {"http", "https"} or endpoint.hostname not in {"localhost", "127.0.0.1", "::1"}
                or endpoint.username or endpoint.password or endpoint.path not in {"", "/"}
                or endpoint.query or endpoint.fragment):
            raise ValueError("Ollama must use a loopback HTTP endpoint")
        if endpoint.port is not None and not 1 <= endpoint.port <= 65535:
            raise ValueError("Ollama endpoint port is outside the valid range")
        self.host = host.rstrip("/")
        self.seed = seed
        self.max_tokens = int(os.environ.get("OLLAMA_MAX_OUTPUT_TOKENS", "768"))
        if self.max_tokens < 1:
            raise ValueError("Ollama output limit must be positive")
        self.name = f"ollama:{model}"

    def ping(self) -> bool:
        try:
            with _opener.open(self.host + "/api/tags", timeout=min(5, self.timeout)) as response:
                return response.status == 200
        except OSError:
            return False

    def _live_transport(self, payload):
        return self._post(self.host + "/api/chat", payload)

    def complete(self, system, user, *, schema=None):
        body = self._request({
            "model": self.model, "messages": messages(system, user),
            "format": schema or "json", "stream": False,
            "options": {"temperature": 0, "seed": self.seed, "num_predict": self.max_tokens},
        })
        try:
            content = body["message"]["content"]
        except (KeyError, TypeError):
            raise ProviderError("unexpected Ollama response shape") from None
        if body.get("done_reason") == "length":
            raise ProviderError("Ollama completion was truncated")
        return self._result(body, content)


class StubClient(ModelClient):
    name = "stub-test-client"

    def __init__(self, canned_text="[]"):
        self.canned_text = canned_text

    def complete_json(self, system, user):
        return self.canned_text
