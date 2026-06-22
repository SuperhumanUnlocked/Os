# ---
# Header_Standard: "V1.4"
# Title: "Denied-Reason Failure-Class Contract"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Contracts.DeniedReasons"
# FilePath: "Gepetto/EC/file_service/contracts/denied_reasons.py"
# Layer: "Contract"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   Single source for the denied-branch reason -> failure_class mapping.
#   The OperationRouter (producer) sets RoutedReadResult.failure_class from
#   this map so the denied read wire is self-describing; the S5 decode layer
#   uses the same base table as its reason-decode fallback. String values
#   only (no FailureClass import) -- BL-076 relocates the taxonomy to a
#   neutral home and swaps these literals for direct references.
# DocID: "bl075c-denied-reasons-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""Denied-branch reason -> failure_class contract (BL-075 Addendum C).

The S1 AccessService collapses resolver codes into stable ``reason`` strings
before the wire (sometimes prefixed ``"<token>: <detail>"``). This module is
the single home for mapping those reason tokens onto the canonical
``FailureClass`` *string values*, so two consumers stay in lockstep:

  * the M2 OperationRouter (producer) sets ``failure_class`` on a denied
    ``RoutedReadResult`` -- the denied read wire becomes self-describing;
  * the S5 ``tool_decode`` layer uses the same base table as the fallback when
    a wire response carries no explicit ``failure_class`` (BL-075).

Values are string literals, not ``FailureClass`` members: this module imports
nothing from ``workerbee`` (where the enum currently lives) to keep the
dependency direction clean. A test asserts every value is a real FailureClass
member. BL-076 (Failure Taxonomy Consolidation) relocates the enum to a
neutral home, replaces these literals with direct references, and retires that
membership test.

``failure_class_for_denied_reason`` returns ``None`` for an unmapped or missing
reason -- the producer then omits the field (wire byte-identical to before).
This is a deliberate contrast to the decode-layer fallback, which maps an
unmapped reason to ``UNKNOWN`` because the worker must always resolve a class.
"""

from __future__ import annotations


# Denied-branch reason token -> canonical FailureClass value (string literal).
# Mirrors the S5 tool_decode base table; this is the single producer/consumer
# source. Keys are the stable reason prefixes the AccessService emits.
BASE_DENIED_REASON_FAILURE_CLASS_MAP: dict[str, str] = {
    "workspace_boundary_violation": "workspace_boundary_violation",
    "outside_client_root": "workspace_boundary_violation",
    "file_not_found": "file_not_found",
    "invalid_path": "invalid_path",
    "workspace_root_invalid": "client_root_unverifiable",
    "path_validation_error": "path_validation_error",
    "is_directory": "is_directory",
    "not_a_directory": "not_a_directory",
}


def reason_key(reason: str | None) -> str:
    """Normalize a denied reason to its mapping key: the token before the
    first ``":"``, stripped. Empty string for a missing reason."""
    if not reason:
        return ""
    return reason.split(":", 1)[0].strip()


def failure_class_for_denied_reason(reason: str | None) -> str | None:
    """Map a denied-branch reason to its canonical failure_class string, or
    ``None`` when the reason is unmapped or missing. ``None`` tells the producer
    to omit the wire field -- identity/Gate-0a reasons stay unclassified here
    (BL-062 owns them)."""
    return BASE_DENIED_REASON_FAILURE_CLASS_MAP.get(reason_key(reason))
