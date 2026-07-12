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
#   36-char hyphenated) or invalid. No I/O, no store, no caller-gate coupling —
#   the caller rejects anything non-canonical. Reason codes are the
#   ExecuteErrorDTO.error values M2's boundaries return on a hard reject.
# DocID: "m2-correlation-contract-001"
# Visibility: "Visible"
# ---

"""Correlation ID contract — canonical UUIDv4 vs invalid."""

from __future__ import annotations

import re
from enum import Enum

# Canonical: lowercase 36-char hyphenated UUIDv4 — version nibble fixed at 4,
# variant nibble one of 8/9/a/b. Uppercase is NOT canonical (single generation
# point emits lowercase; anything else is a broken contract, not normalized).
_CANONICAL_RE = re.compile(
    r"\A[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}\Z"
)


class CorrelationFormat(str, Enum):
    """Classification of a correlation_id value."""

    CANONICAL = "canonical"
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
    return CorrelationFormat.INVALID
