"""
---
Header_Standard: "V1.4"
Title: "Failure Classifier"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "os_organism.EC.DeviceAgents"
FilePath: "os_organism/EC/device_agents/app/core/classifier.py"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: >
  Classifies container failures into stable signatures with severity levels.
  Used by /report-failure pipeline between docker_inspector and capability_store.
  Returns match_fields per signature so the store knows what constitutes
  "the same failure combo".
DocID: "classifier-2940-001"
Visibility: "Visible"
Calls: []
DependsOn:
  - "os_organism.EC.DeviceAgents"
Phase: "2.9.6.4"
---

Purpose: Classify runtime failures into 4 signatures for the Capability Store.
Design: ChatGPT (signatures), Claude (implementation + priority order), Mirko (review).

Priority order matters:
  1. NO_ATTENTION_BACKEND — most specific, our primary bfloat16 use case (HARD)
  2. INVALID_FLAG_OR_VALUE — specific CLI rejection (HARD)
  3. OOM_KILLED — can co-occur with other issues, check last (SOFT)
  4. UNKNOWN_CRASH — catch-all (SOFT)

Severity philosophy:
  HARD = reproducibly dead for this digest + param combo. Block on next attempt.
  SOFT = might be timing/memory/transient. Warn but allow retry.
"""

from __future__ import annotations

import logging
import re
from typing import FrozenSet, List, Optional, Tuple

from pydantic import BaseModel, Field

from ..platform.linux.container_inspector import DockerInspectResult

logger = logging.getLogger("spark-agent.classifier")


# ---------------------------------------------------------------------------
# Signature Constants
# ---------------------------------------------------------------------------

SIG_NO_ATTENTION_BACKEND = "NO_ATTENTION_BACKEND"
SIG_INVALID_FLAG_OR_VALUE = "INVALID_FLAG_OR_VALUE"
SIG_OOM_KILLED = "OOM_KILLED"
SIG_UNKNOWN_CRASH = "UNKNOWN_CRASH"

SEV_HARD = "HARD"
SEV_SOFT = "SOFT"


# ---------------------------------------------------------------------------
# Result Model
# ---------------------------------------------------------------------------

class ClassificationResult(BaseModel):
    """Output of classify_failure(). Feeds directly into capability_store.upsert_failure()."""
    signature: str = Field(..., description="One of the SIG_* constants")
    severity: str = Field(..., description="HARD or SOFT")
    message: str = Field(default="", description="Single-line human-readable summary")
    match_fields: List[str] = Field(
        default_factory=list,
        description="Which effective_params fields define this failure combo for store matching",
    )
    matched_pattern: Optional[str] = Field(
        default=None,
        description="The needle pattern that triggered classification (for evidence)",
    )
    classified_from: Optional[str] = Field(
        default=None,
        description="Which log window matched: 'head', 'tail', or None",
    )


# ---------------------------------------------------------------------------
# Pattern Matching Helpers
# ---------------------------------------------------------------------------

# vLLM colours its process prefix ("ESC[0;36m(EngineCore_DP0 pid=188)ESC[0;0m"),
# so a level after that prefix is only visible once the escapes are gone.
_ANSI_ESCAPE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")

# "LEVEL MM-DD HH:MM:SS" after an optional "(EngineCore… pid=N)" prefix.
_LOG_LEVEL = re.compile(
    r"^(?:\([^)]*\)\s*)?"
    r"(DEBUG|INFO|WARNING|ERROR|CRITICAL)\s+\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}\b"
)

# Lines at these levels report what the runtime CHOSE, never what failed:
# vLLM logs "Using FLASHINFER attention backend ..." at INFO on every healthy
# start, and a HARD verdict on such a line blocks a working profile.
_INFORMATIONAL_LEVELS: FrozenSet[str] = frozenset({"DEBUG", "INFO"})


def _strip_ansi(text: str) -> str:
    return _ANSI_ESCAPE.sub("", text)


def _log_level(line: str) -> Optional[str]:
    """The line's log level, or None when the line carries none in the
    recognised format (tracebacks, bare exception lines, foreign output)."""
    match = _LOG_LEVEL.match(_strip_ansi(line).strip())
    return match.group(1) if match else None


def _first_matching_line(
    logs: str, needles: List[str], skip_levels: FrozenSet[str] = frozenset()
) -> Optional[Tuple[str, str]]:
    """
    The first log line containing a needle (case-insensitive), as
    (line truncated to 500 chars, needle), or None.

    A line whose level is in `skip_levels` is never a match. A line with no
    recognisable level is always considered: a bare `ValueError: ...` is
    exactly how the genuine failure appears.
    """
    if not logs:
        return None
    for raw in logs.splitlines():
        line = _strip_ansi(raw).strip()
        if not line:
            continue
        if skip_levels and _log_level(line) in skip_levels:
            continue
        lower = line.lower()
        for needle in needles:
            if needle.lower() in lower:
                return line[:500], needle
    return None


def _find_evidence_line(logs: str, needles: List[str]) -> Optional[str]:
    match = _first_matching_line(logs, needles)
    return match[0] if match else None


# ---------------------------------------------------------------------------
# Signature-specific needle sets (for message extraction)
# ---------------------------------------------------------------------------

_NEEDLES_ATTENTION = [
    "no valid attention backend",
    "kv_cache_dtype not supported",
    "kv_cache_dtype is not supported",
    "not supported with fp8 checkpoints",
    "kv-cache is not supported",
]

_NEEDLES_INVALID_FLAG = [
    "unrecognized arguments",
    "invalid choice",
    "unknown argument",
    "no such option",
]

_NEEDLES_OOM = [
    "cuda out of memory",
    "out of memory",
    "cublas status alloc failed",
]

_NEEDLES_GENERIC_ERROR = [
    "valueerror",
    "runtimeerror",
    "exception",
    "fatal",
]

# Proxy signal: vLLM parent reports child-process crash, root cause logged earlier
_PROXY_ENGINE_CORE_FAILED = "engine core initialization failed"


# ---------------------------------------------------------------------------
# Head+Tail Search Helper
# ---------------------------------------------------------------------------

def _search_head_tail(
    head: str,
    tail: str,
    needles: List[str],
    skip_levels: FrozenSet[str] = frozenset(),
) -> Tuple[bool, Optional[str], Optional[str], Optional[str]]:
    """
    Search head then tail, line by line, for needles.

    Returns:
        (found, evidence_line, source, matched_needle)
        source: "head" | "tail" | None
        matched_needle: the needle found on evidence_line
    """
    for source, text in [("head", head), ("tail", tail)]:
        match = _first_matching_line(text, needles, skip_levels)
        if match:
            line, needle = match
            return True, line, source, needle
    return False, None, None, None


# ---------------------------------------------------------------------------
# Main Classification Function
# ---------------------------------------------------------------------------

def classify_failure(
    inspect_result: DockerInspectResult,
    logs_head: str,
    logs_tail: str,
) -> ClassificationResult:
    """
    Classify a container failure into one of 4 signatures.

    Args:
        inspect_result: Result from DockerInspector.inspect()
        logs_head: First ~80 lines of container logs (child-process errors)
        logs_tail: Last ~120 lines of container logs (exit reasons)

    Returns:
        ClassificationResult with signature, severity, message, match_fields,
        matched_pattern, and classified_from.

    Priority order (most specific first):
        1. NO_ATTENTION_BACKEND  (HARD) — our bfloat16 + NVFP4 case
        2. INVALID_FLAG_OR_VALUE (HARD) — CLI rejects the parameter
        3. OOM_KILLED            (SOFT) — memory exhaustion
        4. UNKNOWN_CRASH         (SOFT) — catch-all (NOT stored)
    """
    combined = logs_head + "\n" + logs_tail

    # --- Edge case: container still running (HEALTH_TIMEOUT with hung process) ---
    if inspect_result.running and inspect_result.exit_code in (None, 0):
        msg = _find_evidence_line(combined, _NEEDLES_GENERIC_ERROR)
        return ClassificationResult(
            signature=SIG_UNKNOWN_CRASH,
            severity=SEV_SOFT,
            message=msg or "Container still running but not responding (possible deadlock/hang)",
            match_fields=[],
        )

    # --- 1. NO_ATTENTION_BACKEND (HARD) ---
    found, msg, source, pattern = _search_head_tail(
        logs_head, logs_tail, _NEEDLES_ATTENTION, _INFORMATIONAL_LEVELS,
    )
    if found:
        return ClassificationResult(
            signature=SIG_NO_ATTENTION_BACKEND,
            severity=SEV_HARD,
            message=msg or "No valid attention backend found for selected configuration",
            match_fields=["kv_cache_dtype", "dtype", "quantization"],
            matched_pattern=pattern,
            classified_from=source,
        )

    # --- 2. INVALID_FLAG_OR_VALUE (HARD) ---
    found, msg, source, pattern = _search_head_tail(
        logs_head, logs_tail, _NEEDLES_INVALID_FLAG, _INFORMATIONAL_LEVELS,
    )
    if found:
        return ClassificationResult(
            signature=SIG_INVALID_FLAG_OR_VALUE,
            severity=SEV_HARD,
            message=msg or "Invalid CLI flag or value rejected by runtime",
            match_fields=["kv_cache_dtype", "dtype", "quantization", "max_model_len"],
            matched_pattern=pattern,
            classified_from=source,
        )

    # --- 3. OOM_KILLED (SOFT) ---
    if inspect_result.oom_killed:
        found, msg, _, pattern = _search_head_tail(logs_head, logs_tail, _NEEDLES_OOM)
        return ClassificationResult(
            signature=SIG_OOM_KILLED,
            severity=SEV_SOFT,
            message=msg or "Out of memory during startup (docker OOMKilled flag)",
            match_fields=[
                "max_model_len", "gpu_memory_utilization",
                "kv_cache_dtype", "dtype", "quantization",
            ],
            matched_pattern=pattern,
            classified_from="inspect",
        )

    found, msg, source, pattern = _search_head_tail(logs_head, logs_tail, _NEEDLES_OOM)
    if found:
        return ClassificationResult(
            signature=SIG_OOM_KILLED,
            severity=SEV_SOFT,
            message=msg or "Out of memory during startup (log pattern)",
            match_fields=[
                "max_model_len", "gpu_memory_utilization",
                "kv_cache_dtype", "dtype", "quantization",
            ],
            matched_pattern=pattern,
            classified_from=source,
        )

    # --- 4. UNKNOWN_CRASH (SOFT) — catch-all, NOT stored ---
    exit_info = ""
    if inspect_result.exit_code is not None and inspect_result.exit_code != 0:
        exit_info = f" (exit_code={inspect_result.exit_code})"

    # Proxy signal: vLLM parent says "Engine core initialization failed"
    # Root cause was in child-process logs, likely caught in head window above.
    # If we're here, classifier missed it → log diagnostic hint.
    if _PROXY_ENGINE_CORE_FAILED in combined.lower():
        logger.warning(
            "Proxy signal detected: '%s' — root cause likely outside capture window "
            "or unrecognized pattern. Review head logs for child-process errors.",
            _PROXY_ENGINE_CORE_FAILED,
        )

    msg = _find_evidence_line(combined, _NEEDLES_GENERIC_ERROR)
    return ClassificationResult(
        signature=SIG_UNKNOWN_CRASH,
        severity=SEV_SOFT,
        message=msg or f"Startup failed{exit_info}",
        match_fields=[
            "kv_cache_dtype", "dtype", "quantization",
            "max_model_len", "gpu_memory_utilization",
        ],
    )
