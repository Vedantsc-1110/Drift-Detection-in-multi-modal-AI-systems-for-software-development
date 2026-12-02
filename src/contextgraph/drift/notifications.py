"""Delivery adapters. Implementations should deduplicate on the supplied operation ID."""

from typing import Protocol


class Notifier(Protocol):
    def notify(self, operation_id: str, agent: str, decision: dict) -> dict: ...
    def deliver(self, operation_id: str, agent: str, patch: dict) -> dict: ...
    def request_resume(self, operation_id: str, agent: str, checkpoint: dict) -> dict: ...


class LocalNotifier:
    """The orchestration event log is a durable local outbox with no external runner."""

    def notify(self, operation_id, agent, decision):
        return {"status": "queued", "adapter": "local-outbox", "operation_id": operation_id}

    def deliver(self, operation_id, agent, patch):
        return {"status": "queued", "adapter": "local-outbox", "operation_id": operation_id}

    def request_resume(self, operation_id, agent, checkpoint):
        return {"status": "queued", "adapter": "local-outbox", "operation_id": operation_id}
