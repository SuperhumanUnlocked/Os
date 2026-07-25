"""Pure fixture-tested vLLM init-log extraction, fail-fast (§3.4)."""

from __future__ import annotations

import ast
import re

from Gepetto.E3.llmac.ports.runtime_evidence import (
    EVIDENCE_KIND_ARGS_ECHO,
    EVIDENCE_KIND_REGISTRATION,
    RUNTIME_FAMILY_VLLM,
    EvidenceExpectation,
    ExtractionFailure,
    ExtractionResult,
    LineRef,
    kernel_backend_expected,
    parser_requested,
)

# Entrypoint and command are Launch-Descriptor fields (W5 AP-3), never parser input.

# NGC images print a standalone version banner; non-NGC images name the version only
# inside the engine-init record, so both spellings are load-bearing.
_VERSION_RE = re.compile(r"vLLM Version (\S+)")
_ENGINE_INIT_MARKER = "Initializing a V1 LLM engine"
_ENGINE_INIT_VERSION_RE = re.compile(rf"{_ENGINE_INIT_MARKER} \(v(\S+?)\) with config")

# WRONG_RUNTIME must mean "not vLLM at all", never "vLLM without a MoE layer": a dense
# model emits neither of the first two and still starts an engine.
RUNTIME_MARKERS = ("vLLM Version", "NvFp4 MoE backend", _ENGINE_INIT_MARKER)
_CONTAINER_RE = re.compile(r"^NVIDIA Release (\S+)")
_NON_DEFAULT_ARGS_RE = re.compile(r"non-default args:\s*(\{.*\})\s*$")
_MODEL_PATH_RE = re.compile(r"replace model_id \[([^\]]+)\] to model_path \[([^\]]+)\]")
_SNAPSHOT_RE = re.compile(r"/snapshots/([0-9a-f]{8,})")
# The `(quant_algo=...)` suffix is optional: some builds drop it, and the format token is
# the only field every build emits. Line numbers vary by build and are never anchored on.
_QUANT_RE = re.compile(r"Detected ModelOpt (\S+) checkpoint(?:\s*\(quant_algo=([^)]+)\))?")
_MOE_RE = re.compile(
    r"Using '([^']+)' NvFp4 MoE backend out of potential backends: (\[[^\]]*\])"
)
_ATTENTION_RE = re.compile(
    r"Using (\S+) attention backend out of potential backends"
    r"|Using AttentionBackendEnum\.(\S+) backend"
)
_LINEAR_RE = re.compile(r"Using (\S+) for NVFP4 GEMM")
_FP4_COMPAT_RE = re.compile(r"does not have native support for FP4 computation")

# Always required: the log must identify the runtime and the artifact it loaded.
BASE_MANDATORY_FIELDS = ("runtime_version", "model_reference")
# Required only when the subject asked for them (see _required_fields).
CONDITIONAL_MANDATORY_FIELDS = ("active_moe_backend", "tool_parser")
MANDATORY_FIELDS = BASE_MANDATORY_FIELDS + CONDITIONAL_MANDATORY_FIELDS


def _required_fields(expectation: EvidenceExpectation | None) -> tuple[str, ...]:
    """A dense model emits no MoE line and an unflagged start registers no parser.

    No expectation means the caller cannot say what was asked for, so the strict
    reading applies.
    """
    if expectation is None:
        return MANDATORY_FIELDS
    required = list(BASE_MANDATORY_FIELDS)
    if kernel_backend_expected(expectation.expected_backend):
        required.append("active_moe_backend")
    if parser_requested(expectation.expected_parser):
        required.append("tool_parser")
    return tuple(required)


def _version_match(line: str) -> re.Match[str] | None:
    return _VERSION_RE.search(line) or _ENGINE_INIT_VERSION_RE.search(line)


def parse(
    text: str, expectation: EvidenceExpectation | None = None
) -> ExtractionResult | ExtractionFailure:
    if not isinstance(text, str) or not text.strip():
        return ExtractionFailure(RUNTIME_FAMILY_VLLM, "MALFORMED", "empty log text")

    if not any(marker in text for marker in RUNTIME_MARKERS):
        return ExtractionFailure(
            RUNTIME_FAMILY_VLLM, "WRONG_RUNTIME", "no vLLM markers found in log text"
        )

    refs: list[LineRef] = []
    found: dict[str, object] = {}
    detections: list[str] = []

    for number, line in enumerate(text.splitlines(), start=1):
        if (match := _version_match(line)) and "runtime_version" not in found:
            found["runtime_version"] = match.group(1)
            refs.append(LineRef(number, line))
        elif (match := _CONTAINER_RE.match(line)) and "container_release" not in found:
            found["container_release"] = match.group(1)
            refs.append(LineRef(number, line))
        elif (match := _MODEL_PATH_RE.search(line)) and "model_reference" not in found:
            found["model_reference"] = match.group(2)
            if snapshot := _SNAPSHOT_RE.search(match.group(2)):
                found["model_revision"] = snapshot.group(1)
            refs.append(LineRef(number, line))
        elif (match := _MOE_RE.search(line)) and "active_moe_backend" not in found:
            found["active_moe_backend"] = match.group(1)
            found["backend_candidate_list"] = _parse_candidates(match.group(2))
            refs.append(LineRef(number, line))
        elif (match := _ATTENTION_RE.search(line)) and "active_attention_backend" not in found:
            found["active_attention_backend"] = match.group(1) or match.group(2)
            refs.append(LineRef(number, line))
        elif (match := _LINEAR_RE.search(line)) and "active_linear_backend" not in found:
            found["active_linear_backend"] = match.group(1)
            refs.append(LineRef(number, line))
        elif _FP4_COMPAT_RE.search(line):
            found["fp4_compat_warning"] = True
            refs.append(LineRef(number, line))

        # Outside the elif chain: a mixed-precision checkpoint announces one record per
        # format, so every match counts, not just the first.
        for detection in _QUANT_RE.finditer(line):
            if (token := detection.group(1).strip().upper()) and token not in detections:
                detections.append(token)
                refs.append(LineRef(number, line))

        if (match := _NON_DEFAULT_ARGS_RE.search(line)) and "tool_parser" not in found:
            args = _parse_args(match.group(1))
            if args is not None:
                found["tool_parser"] = args.get("tool_call_parser")
                found["reasoning_parser"] = args.get("reasoning_parser")
                refs.append(LineRef(number, line))

    missing = tuple(name for name in _required_fields(expectation) if not found.get(name))
    if missing:
        return ExtractionFailure(
            RUNTIME_FAMILY_VLLM,
            "TELEMETRY_INCOMPLETE",
            f"vLLM init log lacks required evidence: {', '.join(missing)}",
            missing,
        )

    candidates = found.get("backend_candidate_list", ())
    # One distinct format is an answer; several is a mixed-precision checkpoint the log
    # never resolves, and picking one would invent the value.
    quantization = detections[0] if len(detections) == 1 else None
    return ExtractionResult(
        runtime_family=RUNTIME_FAMILY_VLLM,
        runtime_version=found["runtime_version"],  # type: ignore[arg-type]
        model_reference=found["model_reference"],  # type: ignore[arg-type]
        container_release=found.get("container_release"),  # type: ignore[arg-type]
        model_revision=found.get("model_revision"),  # type: ignore[arg-type]
        quantization=quantization,
        quantization_detections=tuple(detections),
        active_moe_backend=found.get("active_moe_backend"),  # type: ignore[arg-type]
        backend_candidate_list=candidates,  # type: ignore[arg-type]
        # Window finding 6: the active backend can be absent from its own candidate
        # list, so the list is never a basis for validating the selection.
        candidate_list_trustworthy=False,
        active_attention_backend=found.get("active_attention_backend"),  # type: ignore[arg-type]
        active_linear_backend=found.get("active_linear_backend"),  # type: ignore[arg-type]
        reasoning_parser=found.get("reasoning_parser"),  # type: ignore[arg-type]
        tool_parser=found.get("tool_parser"),  # type: ignore[arg-type]
        parser_evidence_kind=EVIDENCE_KIND_ARGS_ECHO,
        # The Using-line is the runtime naming the backend it actually selected.
        backend_evidence_kind=EVIDENCE_KIND_REGISTRATION,
        fp4_compat_warning=bool(found.get("fp4_compat_warning", False)),
        line_refs=tuple(refs),
    )


def _parse_candidates(raw: str) -> tuple[str, ...]:
    parsed = _parse_args(raw)
    if isinstance(parsed, list):
        return tuple(str(item) for item in parsed)
    return ()


def _parse_args(raw: str):
    try:
        return ast.literal_eval(raw)
    except (ValueError, SyntaxError):
        return None
