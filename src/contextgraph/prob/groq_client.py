"""Groq chat completion adapter. The transport remains injectable."""

from __future__ import annotations

import os

from .client import JsonModelClient, ProviderError, messages

ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"
MODEL_ID = "llama-3.3-70b-versatile"
DEFAULT_MODEL_ID = "openai/gpt-oss-120b"
EXTRACTED_BY = "llama-3.3-70b"


class GroqError(ProviderError):
    pass


class GroqClient(JsonModelClient):
    provider = "groq"
    error_type = GroqError

    def __init__(self, model=None, api_key=None, timeout=30, transport=None, *, attempts=2, strict_schema=False):
        super().__init__(timeout=timeout, attempts=attempts, transport=transport)
        self.model = model or os.environ.get("GROQ_MODEL") or MODEL_ID
        self.name = f"groq:{self.model}"
        self.api_key = os.environ.get("GROQ_API_KEY", "") if api_key is None else api_key
        self.strict_schema = strict_schema

    def _live_transport(self, payload):
        if not self.api_key:
            raise GroqError("GROQ_API_KEY is not set")
        return self._post(ENDPOINT, payload, {"Authorization": f"Bearer {self.api_key}"})

    def complete(self, system, user, *, schema=None):
        response_format = {"type": "json_object"}
        if schema is not None and self.strict_schema:
            response_format = {"type": "json_schema", "json_schema": {
                "name": "enterprise_claims", "strict": True, "schema": schema}}
        body = self._request({
            "model": self.model, "messages": messages(system, user),
            "temperature": 0, "response_format": response_format,
        })
        try:
            choice = body["choices"][0]
            content = choice["message"]["content"]
        except (KeyError, IndexError, TypeError):
            raise GroqError("unexpected Groq response shape") from None
        if choice.get("finish_reason") in {"length", "content_filter"} or choice["message"].get("refusal"):
            raise GroqError("Groq completion was truncated or filtered")
        return self._result(body, content)
