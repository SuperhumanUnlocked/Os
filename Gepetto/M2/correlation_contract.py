# ---
# Header_Standard: "V1.4"
# Title: "Correlation ID Contract"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.M2.CorrelationContract"
# FilePath: "Gepetto/M2/correlation_contract.py"
# Layer: "Domain"
# Owner: "Mirko Kubin"
# Maturity: "1 - Emerging"
# Status: "Active"
# Summary: >
#   Pure classification of a correlation_id: canonical UUIDv4 (lowercase,
#   36-char hyphenated), the retiring legacy corr-<12hex> mint, or invalid.
#   No I/O, no store, no caller-gate coupling — the caller decides posture
#   (reject vs legacy-read) from the returned format. Reason codes are the
#   ExecuteErrorDTO.error values M2's boundaries return on a hard reject.
# DocID: "m2-correlation-contract-001"
# Visibility: "Visible"
# ---

"""Correlation ID contract — canonical UUIDv4 vs legacy vs invalid."""

from __future__ import annotations

import re
from enum import Enum

# Canonical: lowercase 36-char hyphenated UUIDv4 — version nibble fixed at 4,
# variant nibble one of 8/9/a/b. Uppercase is NOT canonical (single generation
# point emits lowercase; anything else is a broken contract, not normalized).
_CANONICAL_RE = re.compile(
    r"\A[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}\Z"
)

# Legacy mint format, read-tolerated at the result-GET boundary until AP-7
# retires it: corr- followed by exactly 12 lowercase hex.
_LEGACY_RE = re.compile(r"\Acorr-[0-9a-f]{12}\Z")


class CorrelationFormat(str, Enum):
    """Classification of a correlation_id value."""

    CANONICAL = "canonical"
    LEGACY = "legacy"
    INVALID = "invalid"


# Typed reject reason codes — carried in ExecuteErrorDTO.error.
CORRELATION_REQUIRED = "CORRELATION_REQUIRED"
CORRELATION_INVALID = "CORRELATION_INVALID"
CORRELATION_MISMATCH = "CORRELATION_MISMATCH"


class CorrelationContractError(Exception):
    """Raised at an internal M2 boundary (e.g. the S2 normalization hop) when the
    dispatched correlation is missing or non-canonical. A visible breach, never
    repaired — it traverses M2's capture hooks so the result row goes to error."""


def validate(correlation_id: str) -> CorrelationFormat:
    """Classify correlation_id. Empty/None is INVALID (the REQUIRED-vs-INVALID
    split — absent value vs present-but-malformed — belongs to the caller)."""
    if correlation_id and _CANONICAL_RE.match(correlation_id):
        return CorrelationFormat.CANONICAL
    if correlation_id and _LEGACY_RE.match(correlation_id):
        return CorrelationFormat.LEGACY
    return CorrelationFormat.INVALID
