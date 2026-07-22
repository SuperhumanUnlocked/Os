"""Protocol/DTO/error contracts only: device state inspection (concept §3.8)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

DEVICE_STATE_FIELDS = ("device_id", "captured_at", "capture_command")


@dataclass(frozen=True)
class DeviceState:
    device_id: str
    captured_at: str
    capture_command: str
    readings: dict = field(default_factory=dict)


class DeviceStateError(ValueError):
    """Captured device state is missing or malformed."""


@runtime_checkable
class DeviceStatePort(Protocol):
    def capture(self, source_path: str) -> DeviceState: ...
