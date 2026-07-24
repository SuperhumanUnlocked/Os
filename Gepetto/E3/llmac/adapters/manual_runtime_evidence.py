"""Manual S1 implementation of the runtime evidence port (concept §3.8).

Copies COMPLETE capture files into the bundle, then hashes what was stored —
never the source — so the index attests to the bytes the store actually holds.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from Gepetto.E3.llmac.evidence import RAW_DIR_NAME, write_raw_artifact
from Gepetto.E3.llmac.parsers import sglang_init, trtllm_init, vllm_init
from Gepetto.E3.llmac.ports.runtime_evidence import (
    EVIDENCE_ACQUISITION_MANUAL_VERIFIED,
    RUNTIME_FAMILY_SGLANG,
    RUNTIME_FAMILY_TRTLLM,
    RUNTIME_FAMILY_VLLM,
    EvidenceExpectation,
    EvidenceProvenance,
    ExtractionFailure,
    IngestedEvidence,
    IngestError,
    RawFileRef,
)

INIT_LOG_NAME = "runtime-init.log"
DEVICE_STATE_NAME = "device-state.json"

_PARSERS = {
    RUNTIME_FAMILY_VLLM: vllm_init.parse,
    RUNTIME_FAMILY_SGLANG: sglang_init.parse,
    RUNTIME_FAMILY_TRTLLM: trtllm_init.parse,
}


class ManualRuntimeEvidence:
    def __init__(self, runtime_family: str, capture_command: str, device_state_port=None):
        if runtime_family not in _PARSERS:
            raise ValueError(f"unknown runtime family: {runtime_family!r}")
        self._family = runtime_family
        self._capture_command = capture_command
        self._device_state_port = device_state_port

    def ingest(
        self,
        bundle: str,
        init_log_path: str,
        device_state_path: str,
        expectation: EvidenceExpectation | None = None,
    ) -> IngestedEvidence:
        bundle_path = Path(bundle)
        source_log = Path(init_log_path)
        source_state = Path(device_state_path)

        stored = [
            self._store(bundle_path, INIT_LOG_NAME, source_log),
            self._store(bundle_path, DEVICE_STATE_NAME, source_state),
        ]

        # Parse the STORED copy: what the bundle holds is what was assessed.
        text = (bundle_path / RAW_DIR_NAME / INIT_LOG_NAME).read_text(
            encoding="utf-8", errors="replace"
        )
        # The expectation decides which evidence is required, not the parser alone.
        outcome = _PARSERS[self._family](text, expectation)
        if isinstance(outcome, ExtractionFailure):
            # Never fall through to an empty record — a parse failure is loud and typed.
            raise IngestError("parse", outcome)

        device_state = {}
        if self._device_state_port is not None:
            captured = self._device_state_port.capture(
                str(bundle_path / RAW_DIR_NAME / DEVICE_STATE_NAME)
            )
            device_state = {
                "device_id": captured.device_id,
                "captured_at": captured.captured_at,
                "capture_command": captured.capture_command,
                "readings": captured.readings,
            }

        provenance = EvidenceProvenance(
            source_path=str(source_log),
            capture_command=self._capture_command,
            captured_at=device_state.get("captured_at", ""),
            evidence_acquisition=EVIDENCE_ACQUISITION_MANUAL_VERIFIED,
        )

        return IngestedEvidence(
            bundle_path=str(bundle_path),
            files=tuple(stored),
            provenance=provenance,
            extraction=outcome,
            device_state=device_state,
        )

    def _store(self, bundle: Path, name: str, source: Path) -> RawFileRef:
        if not source.is_file():
            raise FileNotFoundError(f"capture file not found: {source}")
        payload = source.read_bytes()
        write_raw_artifact(bundle, name, payload)
        stored_path = bundle / RAW_DIR_NAME / name
        stored_bytes = stored_path.read_bytes()
        return RawFileRef(
            relative_path=f"{RAW_DIR_NAME}/{name}",
            sha256=hashlib.sha256(stored_bytes).hexdigest(),
            byte_size=len(stored_bytes),
        )
