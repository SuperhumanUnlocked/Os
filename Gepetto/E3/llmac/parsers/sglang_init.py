"""Pure fixture-tested SGLang init-log extraction, fail-fast (§3.4).

SGLang logs carry no INFO/WARNING level marker — records are `[timestamp] message`,
so extraction anchors on message text, never on a level token.
"""

from __future__ import annotations

import re

from Gepetto.E3.llmac.ports.runtime_evidence import (
    EVIDENCE_KIND_ARGS_ECHO,
    EVIDENCE_KIND_REGISTRATION,
    RUNTIME_FAMILY_SGLANG,
    EvidenceExpectation,
    ExtractionFailure,
    ExtractionResult,
    LineRef,
    parser_requested,
)

_VERSION_RE = re.compile(r"^SGLang Version (\S+)")
_SERVER_ARGS_RE = re.compile(r"server_args=ServerArgs\((.*)\)\s*$")
_SNAPSHOT_PATH_RE = re.compile(r"Found local HF snapshot for (\S+) at (\S+)")
_SNAPSHOT_REV_RE = re.compile(r"/snapshots/([0-9a-f]{8,})")
_LOAD_COMPLETE_RE = re.compile(r"Load weight end\..*quant=(\S+?),\s*quant_algo=(\S+?),")
_ATTENTION_RE = re.compile(r"Attention backend not specified\. Use (\S+) backend by default")
_LINEAR_RE = re.compile(r"Using (hybrid linear attention) backend for hybrid GDN models")

BASE_MANDATORY_FIELDS = ("runtime_version", "model_reference", "quantization")
MANDATORY_FIELDS = BASE_MANDATORY_FIELDS + ("tool_parser",)


def _required_fields(expectation: EvidenceExpectation | None) -> tuple[str, ...]:
    """An unflagged start registers no parser; no expectation means the strict reading."""
    if expectation is None:
        return MANDATORY_FIELDS
    if parser_requested(expectation.expected_parser):
        return MANDATORY_FIELDS
    return BASE_MANDATORY_FIELDS


def _server_arg(dump: str, key: str) -> str | None:
    match = re.search(rf"\b{re.escape(key)}='([^']*)'", dump)
    if match:
        return match.group(1)
    return None if re.search(rf"\b{re.escape(key)}=None\b", dump) is None else None


def parse(
    text: str, expectation: EvidenceExpectation | None = None
) -> ExtractionResult | ExtractionFailure:
    if not isinstance(text, str) or not text.strip():
        return ExtractionFailure(RUNTIME_FAMILY_SGLANG, "MALFORMED", "empty log text")

    if "SGLang" not in text and "server_args=ServerArgs" not in text:
        return ExtractionFailure(
            RUNTIME_FAMILY_SGLANG, "WRONG_RUNTIME", "no SGLang markers found in log text"
        )

    refs: list[LineRef] = []
    found: dict[str, object] = {}

    for number, line in enumerate(text.splitlines(), start=1):
        if (match := _VERSION_RE.match(line)) and "runtime_version" not in found:
            found["runtime_version"] = match.group(1)
            refs.append(LineRef(number, line))
        elif (match := _SERVER_ARGS_RE.search(line)) and "tool_parser" not in found:
            dump = match.group(1)
            found["tool_parser"] = _server_arg(dump, "tool_call_parser")
            found["reasoning_parser"] = _server_arg(dump, "reasoning_parser")
            found["requested_quantization"] = _server_arg(dump, "quantization")
            found["attention_backend_requested"] = _server_arg(dump, "attention_backend")
            refs.append(LineRef(number, _truncate(line)))
        elif (match := _SNAPSHOT_PATH_RE.search(line)) and "model_reference" not in found:
            found["model_reference"] = match.group(2)
            if revision := _SNAPSHOT_REV_RE.search(match.group(2)):
                found["model_revision"] = revision.group(1)
            refs.append(LineRef(number, line))
        elif (match := _LOAD_COMPLETE_RE.search(line)) and "quantization" not in found:
            # Confirmed-active quantization, as distinct from the ServerArgs request.
            found["quantization"] = match.group(1)
            found["quant_algo"] = match.group(2)
            refs.append(LineRef(number, line))
        elif (match := _ATTENTION_RE.search(line)) and "active_attention_backend" not in found:
            found["active_attention_backend"] = match.group(1)
            refs.append(LineRef(number, line))
        elif (match := _LINEAR_RE.search(line)) and "active_linear_backend" not in found:
            found["active_linear_backend"] = match.group(1)
            refs.append(LineRef(number, line))

    missing = tuple(name for name in _required_fields(expectation) if not found.get(name))
    if missing:
        return ExtractionFailure(
            RUNTIME_FAMILY_SGLANG,
            "TELEMETRY_INCOMPLETE",
            f"SGLang init log lacks required evidence: {', '.join(missing)}",
            missing,
        )

    return ExtractionResult(
        runtime_family=RUNTIME_FAMILY_SGLANG,
        runtime_version=found["runtime_version"],  # type: ignore[arg-type]
        model_reference=found["model_reference"],  # type: ignore[arg-type]
        model_revision=found.get("model_revision"),  # type: ignore[arg-type]
        quantization=found["quantization"],  # type: ignore[arg-type]
        active_attention_backend=found.get("active_attention_backend"),  # type: ignore[arg-type]
        active_linear_backend=found.get("active_linear_backend"),  # type: ignore[arg-type]
        reasoning_parser=found.get("reasoning_parser"),  # type: ignore[arg-type]
        tool_parser=found.get("tool_parser"),  # type: ignore[arg-type]
        parser_evidence_kind=EVIDENCE_KIND_ARGS_ECHO,
        # SGLang names the backend it defaulted to, which is an active-selection record.
        backend_evidence_kind=EVIDENCE_KIND_REGISTRATION,
        line_refs=tuple(refs),
    )


def _truncate(line: str, limit: int = 200) -> str:
    """The ServerArgs dump is one multi-KB record; the ref points at it, not copies it."""
    return line if len(line) <= limit else line[:limit] + "…"
