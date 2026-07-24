"""Manual S1 implementation of the audit port writing to a file outbox (concept §3.8)."""

from __future__ import annotations

import dataclasses
import json
import os
from pathlib import Path

from Gepetto.E3.llmac.ports.audit import (
    AUDIT_EVENT_DTOS,
    AUDIT_EVENT_TYPES,
    AuditContractError,
)

OUTBOX_DIR = "outbox"
AUDIT_LOG_NAME = "audit-events.jsonl"


class FileAuditOutbox:
    """Appends one JSON object per line. Scores cannot appear: only port DTOs are accepted."""

    def __init__(self, root: str | Path):
        self._path = Path(root) / OUTBOX_DIR / AUDIT_LOG_NAME

    @property
    def path(self) -> Path:
        return self._path

    def emit(self, event: object) -> None:
        if not isinstance(event, AUDIT_EVENT_DTOS):
            raise AuditContractError(
                f"audit events must be one of the declared port DTOs, got {type(event).__name__}"
            )
        payload = dataclasses.asdict(event)
        if payload.get("event_type") not in AUDIT_EVENT_TYPES:
            raise AuditContractError(f"unknown event_type: {payload.get('event_type')!r}")

        line = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=_encode)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with open(self._path, "a", encoding="utf-8", newline="\n") as handle:
            handle.write(line + "\n")
            handle.flush()
            os.fsync(handle.fileno())

    def read_all(self) -> list[dict]:
        if not self._path.is_file():
            return []
        with open(self._path, "r", encoding="utf-8") as handle:
            return [json.loads(line) for line in handle if line.strip()]


def _encode(value: object) -> object:
    if isinstance(value, tuple):
        return list(value)
    raise TypeError(f"unserializable audit field type: {type(value).__name__}")
