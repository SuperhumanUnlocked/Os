"""Pure fixture-tested TensorRT-LLM init-log extraction, fail-fast (§3.4).

Dual identity is mandatory: the container release and the TRT-LLM version are
different facts and neither substitutes for the other. Tool-parser absence is a
stated fact here; whether it invalidates a run is validity.py's ruling.
"""

from __future__ import annotations

import re

from Gepetto.E3.gate.ports.runtime_evidence import (
    LEGITIMATELY_ABSENT,
    RUNTIME_FAMILY_TRTLLM,
    ExtractionFailure,
    ExtractionResult,
    LineRef,
)

_CONTAINER_RE = re.compile(r"^NVIDIA Release (\S+)")
_VERSION_RE = re.compile(r"\[TensorRT-LLM\] TensorRT LLM version:\s*(\S+)")
_PREFETCH_RE = re.compile(r"Prefetching (\S+?/snapshots/[0-9a-f]+)/")
_SNAPSHOT_REV_RE = re.compile(r"/snapshots/([0-9a-f]{8,})")
_KV_QUANT_RE = re.compile(r'KV cache quantization set to "([^"]+)"')
_NVFP4_RE = re.compile(r"trtllm::(nvfp4)_gemm")
_MODEL_DEFAULTS_RE = re.compile(r"Applied model defaults for (\S+?):")
_REASONING_RE = re.compile(r"reasoning_parser['\"]?[=:]\s*['\"]?(\S+?)['\"]?[,\s]")

MODEL_SOURCE_LOCAL_SNAPSHOT = "local_hf_snapshot"

MANDATORY_FIELDS = ("container_release", "runtime_version", "model_reference")


def parse(text: str) -> ExtractionResult | ExtractionFailure:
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
        elif (match := _VERSION_RE.search(line)) and "runtime_version" not in found:
            found["runtime_version"] = match.group(1)
            refs.append(LineRef(number, line))
        elif (match := _PREFETCH_RE.search(line)) and "model_reference" not in found:
            found["model_reference"] = match.group(1)
            found["model_source_mode"] = MODEL_SOURCE_LOCAL_SNAPSHOT
            if revision := _SNAPSHOT_REV_RE.search(match.group(1)):
                found["model_revision"] = revision.group(1)
            refs.append(LineRef(number, line))
        elif (match := _KV_QUANT_RE.search(line)) and "kv_cache_quantization" not in found:
            found["kv_cache_quantization"] = match.group(1)
            refs.append(LineRef(number, line))
        elif (match := _NVFP4_RE.search(line)) and "quantization" not in found:
            found["quantization"] = match.group(1)
            refs.append(LineRef(number, line))
        elif (match := _MODEL_DEFAULTS_RE.search(line)) and "model_architecture" not in found:
            found["model_architecture"] = match.group(1)
            refs.append(LineRef(number, line))
        elif (match := _REASONING_RE.search(line)) and "reasoning_parser" not in found:
            found["reasoning_parser"] = match.group(1)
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
        quantization=found.get("quantization"),  # type: ignore[arg-type]
        # rc21 emits no tool-parser registration at all; that is a fact about the
        # runtime, not a gap in this capture.
        tool_parser=LEGITIMATELY_ABSENT,
        reasoning_parser=found.get("reasoning_parser", LEGITIMATELY_ABSENT),  # type: ignore[arg-type]
        parser_evidence_kind=LEGITIMATELY_ABSENT,
        # No MoE/attention selection record exists in either capture. Provisional:
        # the fixtures are sectioned extracts, not full logs.
        backend_evidence_kind=LEGITIMATELY_ABSENT,
        backend_evidence_provisional=True,
        line_refs=tuple(refs),
    )
