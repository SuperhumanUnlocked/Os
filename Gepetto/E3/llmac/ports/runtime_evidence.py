"""Protocol/DTO/error contracts only: runtime evidence capture (concept §3.8)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

EVIDENCE_ACQUISITION_MANUAL_VERIFIED = "MANUAL_VERIFIED"
EVIDENCE_ACQUISITIONS = (EVIDENCE_ACQUISITION_MANUAL_VERIFIED,)

RUNTIME_FAMILY_VLLM = "vllm"
RUNTIME_FAMILY_SGLANG = "sglang"
RUNTIME_FAMILY_TRTLLM = "trtllm"
RUNTIME_FAMILIES = (RUNTIME_FAMILY_VLLM, RUNTIME_FAMILY_SGLANG, RUNTIME_FAMILY_TRTLLM)

# Single source for loopback identity — S1 only ever measures a locally hosted subject.
# The canonical address (validation) plus the hostnames a client may dial (runtime).
LOOPBACK_HOST = "127.0.0.1"
LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")

# A stated fact, not a missing value: the runtime provably never emits the line.
LEGITIMATELY_ABSENT = "LEGITIMATELY_ABSENT"

# How strongly the log backs a claim, on either the parser or the backend axis.
# ML C5 wants registration evidence; an args echo is the runtime repeating the
# request back, which is weaker. One vocabulary, both axes.
EVIDENCE_KIND_REGISTRATION = "registration_confirmed"
EVIDENCE_KIND_ARGS_ECHO = "requested_args_echo"
EVIDENCE_KINDS = (
    EVIDENCE_KIND_REGISTRATION,
    EVIDENCE_KIND_ARGS_ECHO,
    LEGITIMATELY_ABSENT,
)

EXTRACTION_FAILURE_CLASSES = ("TELEMETRY_INCOMPLETE", "WRONG_RUNTIME", "MALFORMED")

# What the snapshot asked for. Evidence requirements are relative to it: a runtime
# cannot confirm a parser nobody requested, nor a MoE kernel a dense model never loads.
NO_PARSER_REQUESTED = "none"

# A backend expectation that names the runtime's own execution backend rather than a
# specific kernel — a kernel selection line is then not required evidence.
FAMILY_BACKEND_EXPECTATIONS = ("vllm", "sglang", "trtllm", "pytorch")


def parser_requested(expected_parser: object) -> bool:
    return bool(expected_parser) and str(expected_parser).casefold() != NO_PARSER_REQUESTED


def kernel_backend_expected(expected_backend: object) -> bool:
    return (
        bool(expected_backend)
        and str(expected_backend).casefold() not in FAMILY_BACKEND_EXPECTATIONS
    )


@dataclass(frozen=True)
class LineRef:
    """Every extracted value keeps a pointer back to the line that carried it."""

    line_number: int
    text: str


@dataclass(frozen=True)
class RawFileRef:
    relative_path: str
    sha256: str
    byte_size: int


@dataclass(frozen=True)
class EvidenceProvenance:
    source_path: str
    capture_command: str
    captured_at: str
    evidence_acquisition: str
    operator_note: str = ""


@dataclass(frozen=True)
class EvidenceExpectation:
    """The subject's own claim, carried into extraction so requirements can be relative to it."""

    expected_backend: str | None = None
    expected_parser: str | None = None


@dataclass(frozen=True)
class ExtractionResult:
    runtime_family: str
    runtime_version: str
    model_reference: str
    container_release: str | None = None
    model_revision: str | None = None
    quantization: str | None = None
    # Every format the log announced, in order. A mixed-precision checkpoint names more
    # than one, and then `quantization` is None rather than an arbitrary pick.
    quantization_detections: tuple[str, ...] = ()
    active_moe_backend: str | None = None
    backend_candidate_list: tuple[str, ...] = ()
    candidate_list_trustworthy: bool = True
    active_attention_backend: str | None = None
    active_linear_backend: str | None = None
    active_execution_backend: str | None = None
    reasoning_parser: str | None = None
    tool_parser: str | None = None
    parser_evidence_kind: str = EVIDENCE_KIND_ARGS_ECHO
    backend_evidence_kind: str = EVIDENCE_KIND_ARGS_ECHO
    fp4_compat_warning: bool = False
    line_refs: tuple[LineRef, ...] = ()


@dataclass(frozen=True)
class ExtractionFailure:
    runtime_family: str
    failure_class: str
    message: str
    missing_fields: tuple[str, ...] = ()


@dataclass(frozen=True)
class IngestedEvidence:
    bundle_path: str
    files: tuple[RawFileRef, ...] = ()
    provenance: EvidenceProvenance | None = None
    extraction: ExtractionResult | None = None
    device_state: dict = field(default_factory=dict)


class IngestError(RuntimeError):
    """Ingestion could not produce an extraction — loud and typed, never a silent empty record.

    Carries the stage that failed and the parser's own failure classification so the
    operator sees *why* (wrong runtime, malformed log, missing telemetry), not a blank.
    """

    def __init__(self, stage: str, failure: ExtractionFailure):
        self.stage = stage
        self.failure_class = failure.failure_class
        self.runtime_family = failure.runtime_family
        self.missing_fields = tuple(failure.missing_fields)
        detail = failure.message
        if failure.missing_fields:
            detail += f" (missing: {', '.join(failure.missing_fields)})"
        super().__init__(f"ingest failed at stage={stage}: {failure.failure_class}: {detail}")


@runtime_checkable
class RuntimeEvidencePort(Protocol):
    def ingest(
        self,
        bundle: str,
        init_log_path: str,
        device_state_path: str,
        expectation: EvidenceExpectation | None = None,
    ) -> IngestedEvidence: ...
