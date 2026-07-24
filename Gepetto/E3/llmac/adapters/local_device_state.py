"""Manual S1 implementation of the device state port for the local device (concept §3.8)."""

from __future__ import annotations

import json
from pathlib import Path

from Gepetto.E3.llmac.ports.device_state import (
    DEVICE_STATE_FIELDS,
    DeviceState,
    DeviceStateError,
)


class LocalDeviceState:
    """Reads an operator-captured JSON snapshot. S1 never probes the device itself."""

    def capture(self, source_path: str) -> DeviceState:
        path = Path(source_path)
        if not path.is_file():
            raise DeviceStateError(f"device state capture not found: {source_path}")
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise DeviceStateError(f"device state capture is unreadable: {source_path}") from exc

        if not isinstance(payload, dict):
            raise DeviceStateError("device state capture must be a JSON object")
        missing = [name for name in DEVICE_STATE_FIELDS if not payload.get(name)]
        if missing:
            raise DeviceStateError(
                f"device state capture missing required field(s): {', '.join(missing)}"
            )

        readings = payload.get("readings", {})
        if not isinstance(readings, dict):
            raise DeviceStateError("device state 'readings' must be an object")

        return DeviceState(
            device_id=payload["device_id"],
            captured_at=payload["captured_at"],
            capture_command=payload["capture_command"],
            readings=readings,
        )
