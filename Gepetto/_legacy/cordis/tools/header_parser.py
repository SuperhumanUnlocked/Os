"""
header_parser.py
WP-2: Extract and validate YAML headers for CORDIS ingestion.

Public API:
- extract_header(text) -> (header_dict | None, (start, end) | None)
- validate_header(header) -> (ok: bool, violations: list[str])

Notes:
- Only the FIRST '--- ... ---' block is considered.
- Batch wrapper ':HEADER_YAML' is supported (we still just take first '--- ... ---').
- No auto-fixing. Violations must be handled by caller (skip with reason).
"""

from __future__ import annotations
import re
from typing import Tuple, Dict, List, Optional

try:
    import yaml  # PyYAML
except Exception as e:
    raise RuntimeError("PyYAML is required for header_parser.py") from e

# Canonical component pattern (identical in docs + validators)
COMPONENT_PATTERN = r'^[A-Z][A-Za-z0-9]+(?:\.[A-Z][A-Za-z0-9]+){1,2}$'
_component_re = re.compile(COMPONENT_PATTERN)

# DocTypes where C4_Level is required
C4_REQUIRED_FOR = {"Code", "Config", "Diagram", "ADR", "Spec", "Test"}

# Enumerations (keine dogmatische Polizei, aber gute Leitplanken)
VALID_DOC_TYPES = {
    "Code", "Config", "Diagram", "ADR", "Spec", "Test",
    "CI", "Guide", "Policy", "Log", "Philosophy", "Overview", "Data"
}
VALID_SYSTEM = {"Gepetto", "CORDIS", "E3", "M2", "Epoptis", "MK", "Infrastructure", "Meta"}
VALID_LAYER = {"Presentation", "Orchestration", "Validation", "Data", "Storage", "Infrastructure"}
VALID_VISIBILITY = {"Visible", "Hidden", "Shadow", "Synthetic"}

# Strict DocID: 32–64 lowercase hex
_docid_re = re.compile(r"^[0-9a-f]{32,64}$")

# --- Extraction ---

_YAML_BLOCK_RE = re.compile(
    r"(?s)---\s*(.*?)\s*---"
)

def extract_header(text: str) -> Tuple[Optional[Dict], Optional[Tuple[int, int]]]:
    """
    Return parsed YAML header dict and (start, end) slice for the header region.
    If none found, returns (None, None).
    """
    if not text:
        return None, None

    # Fast path: find first '--- ... ---' block anywhere (covers standard + batch wrapper)
    m = _YAML_BLOCK_RE.search(text)
    if not m:
        return None, None

    start = m.start()
    end = m.end()
    yaml_src = m.group(1)

    try:
        data = yaml.safe_load(yaml_src)
        if not isinstance(data, dict):
            # Non-dict YAML isn't a valid header for our purposes
            return None, None
        return data, (start, end)
    except Exception:
        # Broken YAML means: not a valid header
        return None, None

# --- Validation ---

def _len_summary_ok(s: str) -> bool:
    # ≤ 320 chars after basic normalization (no newlines magic; we take it as-is)
    return len(s.strip()) <= 320

def validate_header(header: Dict) -> Tuple[bool, List[str]]:
    """
    Validate required fields and constraints.
    Returns (ok, violations).
    Violations are stable machine-friendly strings.
    """
    violations: List[str] = []

    # Required minimal fields (must exist, empty allowed for some)
    required = [
        "Header_Standard", "Title", "DocType", "System", "Component",
        "FilePath", "Layer", "Owner", "Maturity", "Status",
        "Summary", "DocID", "Visibility", "Calls", "DependsOn"
    ]
    for k in required:
        if k not in header:
            violations.append(f"missing:{k}")

    # Short-circuit if core keys missing
    # still run a few safe checks to surface more issues in one pass
    doc_type = header.get("DocType")
    system = header.get("System")
    component = header.get("Component")
    layer = header.get("Layer")
    summary = header.get("Summary", "")
    docid = header.get("DocID", "")
    visibility = header.get("Visibility")

    # DocType constraints
    if doc_type is not None and doc_type not in VALID_DOC_TYPES:
        violations.append(f"invalid:DocType:{doc_type}")

    # System enum (soft guardrail)
    if system is not None and system not in VALID_SYSTEM:
        violations.append(f"invalid:System:{system}")

    # Layer enum
    if layer is not None and layer not in VALID_LAYER:
        violations.append(f"invalid:Layer:{layer}")

    # Component pattern
    if component is not None:
        if not isinstance(component, str) or not _component_re.match(component):
            violations.append("invalid:Component")

    # Summary length
    if summary is not None:
        if not isinstance(summary, str) or not _len_summary_ok(summary):
            violations.append("invalid:SummaryLength")

    # DocID strict lowercase hex
    if docid is not None:
        if not isinstance(docid, str) or not _docid_re.match(docid):
            violations.append("invalid:DocID")

    # Visibility
    if visibility is not None and visibility not in VALID_VISIBILITY:
        violations.append(f"invalid:Visibility:{visibility}")

    # C4_Level required for certain DocTypes
    if doc_type in C4_REQUIRED_FOR:
        if "C4_Level" not in header or not header.get("C4_Level"):
            violations.append("missing:C4_Level")
        else:
            if header["C4_Level"] not in {"System", "Container", "Component"}:
                violations.append(f"invalid:C4_Level:{header['C4_Level']}")

    # Calls / DependsOn must be lists (empty allowed)
    for arr_key in ("Calls", "DependsOn"):
        val = header.get(arr_key)
        if val is None:
            # already marked missing above
            pass
        elif not isinstance(val, list):
            violations.append(f"invalid:{arr_key}:not_list")

    ok = len(violations) == 0
    return ok, violations
