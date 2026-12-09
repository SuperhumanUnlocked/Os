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
