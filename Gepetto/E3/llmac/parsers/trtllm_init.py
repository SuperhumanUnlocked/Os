"""Pure fixture-tested TensorRT-LLM init-log extraction, fail-fast (§3.4).

Dual identity is mandatory: the container release and the TRT-LLM version are
different facts and neither substitutes for the other. Tool-parser absence is a
stated fact here; whether it invalidates a run is validity.py's ruling.
"""

from __future__ import annotations

import re

from Gepetto.E3.llmac.ports.runtime_evidence import (
    EVIDENCE_KIND_REGISTRATION,
    LEGITIMATELY_ABSENT,
    RUNTIME_FAMILY_TRTLLM,
    EvidenceExpectation,
    ExtractionFailure,
    ExtractionResult,
    LineRef,
)

_CONTAINER_RE = re.compile(r"^NVIDIA Release (\S+)")
_VERSION_RE = re.compile(r"\[TensorRT-LLM\] TensorRT LLM version:\s*(\S+)")
_EXECUTION_BACKEND_RE = re.compile(r"Using LLM with (\S+) backend")
_MODEL_RE = re.compile(r"\bmodel='([^']+)'")
_REVISION_RE = re.compile(r"\brevision='([0-9a-f]{8,})'")
_ATTN_BACKEND_RE = re.compile(r"\battn_backend='([^']+)'")
_KV_QUANT_RE = re.compile(r'kv_cache_dtype="([^"]+)"')
_REASONING_RE = re.compile(r"\breasoning_parser='([^']+)'")
_MODEL_DEFAULTS_RE = re.compile(r"Applied model defaults for (\S+?):")

MODEL_SOURCE_EFFECTIVE_CONFIG = "effective_config"

MANDATORY_FIELDS = (
    "container_release",
    "runtime_version",
    "model_reference",
    "active_execution_backend",
)


def parse(
    text: str, expectation: EvidenceExpectation | None = None
) -> ExtractionResult | ExtractionFailure:
    # Every mandatory field here is unconditional: the dual identity and the execution
    # backend are emitted whatever the subject asked for, and the tool parser is
    # LEGITIMATELY_ABSENT by construction. The expectation is accepted for a uniform
    # parser signature and is deliberately not consulted.
    if not isinstance(text, str) or not text.strip():
        return ExtractionFailure(RUNTIME_FAMILY_TRTLLM, "MALFORMED", "empty log text")

    if "TensorRT-LLM" not in text and "TRT-LLM" not in text:
        return ExtractionFailure(
            RUNTIME_FAMILY_TRTLLM, "WRONG_RUNTIME", "no TensorRT-LLM markers found in log text"
        )

    refs: list[LineRef] = []
    found: dict[str, object] = {}

    for number, line in enumerate(text.splitlines(), start=1):
        if (match := _CONTAINER_RE.match(line)) and "container_release" not in found:
            found["container_release"] = match.group(1)
            refs.append(LineRef(number, line))
            continue
        if (match := _VERSION_RE.search(line)) and "runtime_version" not in found:
            found["runtime_version"] = match.group(1)
            refs.append(LineRef(number, line))
            continue
        if (match := _EXECUTION_BACKEND_RE.search(line)) and "active_execution_backend" not in found:
            found["active_execution_backend"] = match.group(1)
            refs.append(LineRef(number, line))
            continue
        if (match := _MODEL_DEFAULTS_RE.search(line)) and "model_architecture" not in found:
            found["model_architecture"] = match.group(1)
            refs.append(LineRef(number, line))
            continue

        # The effective-config dump is a single record carrying several facts at once.
        if (match := _MODEL_RE.search(line)) and "model_reference" not in found:
            found["model_reference"] = match.group(1)
            found["model_source_mode"] = MODEL_SOURCE_EFFECTIVE_CONFIG
            if revision := _REVISION_RE.search(line):
                found["model_revision"] = revision.group(1)
            if attn := _ATTN_BACKEND_RE.search(line):
                found["active_attention_backend"] = attn.group(1)
            if reasoning := _REASONING_RE.search(line):
                found["reasoning_parser"] = reasoning.group(1)
            refs.append(LineRef(number, _truncate(line)))
            continue
        if (match := _KV_QUANT_RE.search(line)) and "kv_cache_quantization" not in found:
            found["kv_cache_quantization"] = match.group(1)
            refs.append(LineRef(number, line))

    missing = tuple(name for name in MANDATORY_FIELDS if not found.get(name))
    if missing:
        return ExtractionFailure(
            RUNTIME_FAMILY_TRTLLM,
            "TELEMETRY_INCOMPLETE",
            f"TensorRT-LLM init log lacks required evidence: {', '.join(missing)}",
            missing,
        )

    return ExtractionResult(
        runtime_family=RUNTIME_FAMILY_TRTLLM,
        runtime_version=found["runtime_version"],  # type: ignore[arg-type]
        model_reference=found["model_reference"],  # type: ignore[arg-type]
        container_release=found["container_release"],  # type: ignore[arg-type]
        model_revision=found.get("model_revision"),  # type: ignore[arg-type]
        active_execution_backend=found["active_execution_backend"],  # type: ignore[arg-type]
        active_attention_backend=found.get("active_attention_backend"),  # type: ignore[arg-type]
        # rc21 emits no tool-parser record at all; that is a fact about the runtime,
        # not a gap in this capture. reasoning_parser does appear, in the config dump.
        tool_parser=LEGITIMATELY_ABSENT,
        reasoning_parser=found.get("reasoning_parser", LEGITIMATELY_ABSENT),  # type: ignore[arg-type]
        parser_evidence_kind=LEGITIMATELY_ABSENT,
        backend_evidence_kind=EVIDENCE_KIND_REGISTRATION,
        line_refs=tuple(refs),
    )


def _truncate(line: str, limit: int = 200) -> str:
    """The effective-config dump is one multi-KB record; the ref points at it, not copies it."""
    return line if len(line) <= limit else line[:limit] + "…"
