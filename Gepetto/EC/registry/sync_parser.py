# ---
# Header_Standard: "V1.4"
# Title: "S0 Registry Profile Script Sync Parser"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry"
# FilePath: "Gepetto/EC/registry/sync_parser.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Pure parser for runtime start-script metadata blocks (BL-032 AP-b2). Reads Spark/profiles/*_start.sh, extracts canonical GEPETTO PROFILE METADATA YAML block, validates against PROFILE_METADATA_SPEC v1.2 (block + body MODEL=/PORT= contracts + header/body consistency)."
# DocID: "f1e2d3c4b5a69788776655443322110a"
# Visibility: "Visible"
# Calls: []
# DependsOn: ["pip:pyyaml@6.0.1"]
# ---
"""
S0 Registry Profile Script Sync Parser (BL-032 AP-b2).

Parses runtime start-scripts (Spark/profiles/*_start.sh) for the canonical
GEPETTO PROFILE METADATA block, validates the block fields, validates the
body's MODEL= and PORT= literal assignments, and verifies header/body
consistency. Returns a ProfileMetadata DTO on success.

Pure parser:
  - No DB interaction.
  - No filesystem mutation.
  - Caller (AP-b3 admin sync-profiles) orchestrates store updates.

Reference: workspace/PROFILE_METADATA_SPEC.md v1.2.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import yaml


# =====================================================================
# Constants — block recognition (spec §2)
# =====================================================================

_BLOCK_PATTERN = re.compile(
    r"^# ┌─ GEPETTO PROFILE METADATA ─\s*$(.*?)^# └──\s*$",
    re.MULTILINE | re.DOTALL,
)


# =====================================================================
# Constants — header field validation (spec §3)
# =====================================================================

_PROFILE_ALIAS_REGEX = re.compile(
    r"^[a-z0-9]+\.[a-z]+\.[a-z0-9]+(\.[a-z0-9]+)?$"
)
_SEGMENT_REGEX = re.compile(r"^[a-z0-9]+$")
_VALID_RUNTIMES = ("vllm", "trt", "ollama", "sglang")

_MANDATORY_FIELDS = (
    "profile_alias",
    "device_id",
    "model_alias",
    "model_handle",
    "runtime",
    "container_image",
    "port",
)


# =====================================================================
# Constants — body contracts (spec §5, §6)
# =====================================================================

# Finder = broad: catches column-0 plus indented and keyword-prefixed
# variants so they can be reported as `*_body_invalid` rather than missed.
# Rationale: spec §5.3 explicitly forbids these forms; reporting "missing"
# instead of "invalid" would mislead the operator.
_MODEL_FINDER = re.compile(
    r"^[ \t]*(?:export[ \t]+|declare[ \t]+|readonly[ \t]+|local[ \t]+)?MODEL=",
    re.MULTILINE,
)
# Strict = full-line, column-0 plain assignment. Value forbids $, `, \\
# (catches expansions, command substitutions, backslash escapes).
# Trailing pattern allows whitespace + optional comment to EOL.
_MODEL_STRICT_DQ = re.compile(r'^MODEL="([^"$`\\]+)"\s*(#.*)?$')
_MODEL_STRICT_SQ = re.compile(r"^MODEL='([^'$`\\]+)'\s*(#.*)?$")
_MODEL_STRICT_UQ = re.compile(r"^MODEL=([^\s\"'$`\\#]+)\s*(#.*)?$")
_MODEL_STRICT = (_MODEL_STRICT_DQ, _MODEL_STRICT_SQ, _MODEL_STRICT_UQ)

_PORT_FINDER = re.compile(
    r"^[ \t]*(?:export[ \t]+|declare[ \t]+|readonly[ \t]+|local[ \t]+)?PORT=",
    re.MULTILINE,
)
_PORT_STRICT_DQ = re.compile(r'^PORT="(\d+)"\s*(#.*)?$')
_PORT_STRICT_SQ = re.compile(r"^PORT='(\d+)'\s*(#.*)?$")
_PORT_STRICT_UQ = re.compile(r"^PORT=(\d+)\s*(#.*)?$")
_PORT_STRICT = (_PORT_STRICT_DQ, _PORT_STRICT_SQ, _PORT_STRICT_UQ)

_PORT_MIN = 1024
_PORT_MAX = 65535


# =====================================================================
# Exception
# =====================================================================


class SyncError(Exception):
    """Raised when parsing a profile script fails.

    Contract:
      - `code`: machine-stable identifier from spec §10 Error Matrix
        (e.g. 'missing_field:port', 'body_header_mismatch:model_handle').
        Stable across versions for programmatic dispatch.
      - `message`: human-readable detail. May include values; may change.
      - `script_path`: always set; identifies the failing script.
      - `detail`: optional structured additional data. For mismatch cases
        contains {'header': ..., 'body': ...} for diagnostic display.
    """

    def __init__(
        self,
        code: str,
        message: str,
        *,
        script_path: Path,
        detail: Optional[dict[str, Any]] = None,
    ) -> None:
        self.code = code
        self.message = message
        self.script_path = script_path
        self.detail: dict[str, Any] = detail or {}
        super().__init__(f"{code}: {message} ({script_path})")


# =====================================================================
# Data Transfer Object
# =====================================================================


@dataclass(frozen=True)
class ProfileMetadata:
    """Successfully parsed and validated metadata block.

    Frozen — immutable parser output. Consumed by AP-b3 admin CLI to
    produce store updates. NOT a DB-persistent dataclass; lives in the
    parser module by design (see WP_BL-032 AP-b2 design).
    """

    # Mandatory (spec §3)
    profile_alias: str
    device_id: str
    model_alias: str
    model_handle: str
    runtime: str
    container_image: str
    port: int

    # Optional (spec §4)
    notes: Optional[str] = None
    last_updated: Optional[str] = None
    generated_from_s0: bool = False


# =====================================================================
# Public API — utility
# =====================================================================


def is_profile_script(path: Path) -> bool:
    """True iff `path` is a profile start-script per spec §1.1.

    Conditions:
      - filename ends with '_start.sh'
      - direct parent directory is named 'profiles'

    Helper scripts (vllm_stop.sh, install_*.sh) and any '*_start.sh'
    file outside a 'profiles/' directory return False.
    """
    return path.name.endswith("_start.sh") and path.parent.name == "profiles"


# =====================================================================
# Public API — parser
# =====================================================================


def parse_profile_script(path: Path) -> Optional[ProfileMetadata]:
    """Parse a runtime start-script for its canonical metadata block.

    Returns:
        ProfileMetadata: successfully parsed and validated.
        None:            no metadata block found. Caller decides treatment
                         (silent skip in normal mode, hard-fail under
                         --verify-all for profile scripts; spec §10 #1/#1').

    Raises:
        SyncError: any hard-fail condition from spec §10 (codes #2-#13).
    """
    content = path.read_text(encoding="utf-8")

    block_text = _find_block(content, path)
    if block_text is None:
        return None

    data = _parse_yaml(block_text, path)
    _validate_header(data, path)

    body_model = _extract_body_var(
        content=content,
        path=path,
        var_name="MODEL",
        finder=_MODEL_FINDER,
        strict_patterns=_MODEL_STRICT,
        missing_code="model_body_missing",
        invalid_code="model_body_invalid",
    )
    body_port_str = _extract_body_var(
        content=content,
        path=path,
        var_name="PORT",
        finder=_PORT_FINDER,
        strict_patterns=_PORT_STRICT,
        missing_code="port_body_missing",
        invalid_code="port_body_invalid",
    )
    body_port = _validate_port_value(body_port_str, path)

    _validate_consistency(data, body_model, body_port, path)

    # Coerce optional string fields. YAML 1.1 parses unquoted ISO dates as
    # datetime.date objects; coerce to ISO string to match DTO type contract.
    # Same defensive coercion for `notes` (operator may write a non-string).
    notes_raw = data.get("notes")
    notes = str(notes_raw) if notes_raw is not None else None
    last_updated_raw = data.get("last_updated")
    last_updated = str(last_updated_raw) if last_updated_raw is not None else None

    return ProfileMetadata(
        profile_alias=data["profile_alias"],
        device_id=data["device_id"],
        model_alias=data["model_alias"],
        model_handle=data["model_handle"],
        runtime=data["runtime"],
        container_image=data["container_image"],
        port=int(data["port"]),
        notes=notes,
        last_updated=last_updated,
        generated_from_s0=bool(data.get("generated_from_s0", False)),
    )


# =====================================================================
# Internal — block extraction
# =====================================================================


def _find_block(content: str, path: Path) -> Optional[str]:
    """Locate the metadata block. Strip the '# ' prefix per line.

    Returns None if no block found (silent skip — spec §10 #1).
    Raises SyncError(duplicate_block) if more than one block exists.
    """
    matches = _BLOCK_PATTERN.findall(content)
    if not matches:
        return None
    if len(matches) > 1:
        raise SyncError(
            "duplicate_block",
            f"Found {len(matches)} GEPETTO PROFILE METADATA blocks; expected exactly one.",
            script_path=path,
        )
    return _strip_comment_prefix(matches[0])


def _strip_comment_prefix(raw: str) -> str:
    """Strip exactly '# ' (two characters) from each line.

    NOT lstrip() — see spec §2.2 (preserves intentional indentation for
    forward-compat with future nested YAML structures).
    Empty comment lines ('#' alone) become empty lines.
    """
    lines = raw.strip("\n").split("\n")
    out = []
    for line in lines:
        if line == "#":
            out.append("")
        elif line.startswith("# "):
            out.append(line[2:])
        else:
            # Malformed inside-block line — pass through; YAML parser will
            # surface the actual problem with line number.
            out.append(line)
    return "\n".join(out)


# =====================================================================
# Internal — YAML parse
# =====================================================================


def _parse_yaml(block_text: str, path: Path) -> dict[str, Any]:
    """YAML-load the stripped block via safe_load.

    Raises SyncError(yaml_parse_error) on parse failure or non-dict result.
    """
    try:
        data = yaml.safe_load(block_text)
    except yaml.YAMLError as e:
        raise SyncError(
            "yaml_parse_error",
            f"Block YAML failed to parse: {e}",
            script_path=path,
        ) from e
    if not isinstance(data, dict):
        raise SyncError(
            "yaml_parse_error",
            f"Block content must be a YAML mapping, got {type(data).__name__}.",
            script_path=path,
        )
    return data


# =====================================================================
# Internal — header validation
# =====================================================================


def _validate_header(data: dict[str, Any], path: Path) -> None:
    """Validate mandatory fields, regexes, runtime enum, range, and
    cross-field alias-segment consistency. Raises on first failure.
    """
    # Presence (spec §10 #3)
    for field in _MANDATORY_FIELDS:
        if field not in data:
            raise SyncError(
                f"missing_field:{field}",
                f"Mandatory field '{field}' is missing from metadata block.",
                script_path=path,
            )

    # profile_alias regex (spec §10 #4)
    alias = data["profile_alias"]
    if not isinstance(alias, str) or not _PROFILE_ALIAS_REGEX.match(alias):
        raise SyncError(
            "field_invalid:profile_alias",
            f"profile_alias '{alias}' does not match required pattern.",
            script_path=path,
        )

    # Segment regexes (device_id, model_alias)
    for field in ("device_id", "model_alias"):
        value = data[field]
        if not isinstance(value, str) or not _SEGMENT_REGEX.match(value):
            raise SyncError(
                f"field_invalid:{field}",
                f"{field} '{value}' must match ^[a-z0-9]+$.",
                script_path=path,
            )

    # Runtime enum
    runtime = data["runtime"]
    if runtime not in _VALID_RUNTIMES:
        raise SyncError(
            "field_invalid:runtime",
            f"runtime '{runtime}' is not one of {list(_VALID_RUNTIMES)}.",
            script_path=path,
        )

    # port type + range. bool is subclass of int — exclude explicitly.
    port = data["port"]
    if isinstance(port, bool) or not isinstance(port, int) \
            or not (_PORT_MIN <= port <= _PORT_MAX):
        raise SyncError(
            "field_invalid:port",
            f"port {port!r} must be an integer in {_PORT_MIN}..{_PORT_MAX}.",
            script_path=path,
        )

    # Cross-field: alias segments must equal field values (spec §10 #5)
    parts = alias.split(".")
    # alias is guaranteed 3 or 4 parts by _PROFILE_ALIAS_REGEX
    expected = {
        "device_id": parts[0],
        "runtime": parts[1],
        "model_alias": parts[2],
    }
    for field, exp in expected.items():
        if data[field] != exp:
            raise SyncError(
                f"alias_segment_mismatch:{field}",
                f"profile_alias segment '{exp}' does not match {field}='{data[field]}'.",
                script_path=path,
                detail={
                    "alias": alias,
                    "field": field,
                    "alias_segment": exp,
                    "field_value": data[field],
                },
            )


# =====================================================================
# Internal — body extraction (generic two-stage validator)
# =====================================================================


def _extract_body_var(
    *,
    content: str,
    path: Path,
    var_name: str,
    finder: re.Pattern[str],
    strict_patterns: tuple[re.Pattern[str], ...],
    missing_code: str,
    invalid_code: str,
) -> str:
    """Two-stage body-variable extractor (spec §5/§6).

    Stage 1 (finder, broad): catches indented and keyword-prefixed forms
        so they can be reported as `*_body_invalid` not `*_body_missing`.
    Stage 2 (strict): full-line regex per quote-form, captures the value.
    Stage 3 (uniqueness): exactly one finder match expected.

    Returns the captured string value (unparsed).
    Raises SyncError on any failure.
    """
    matches = finder.findall(content)
    if not matches:
        raise SyncError(
            missing_code,
            f"No {var_name}= assignment found in script body.",
            script_path=path,
        )
    if len(matches) > 1:
        raise SyncError(
            f"duplicate_body_assignment:{var_name}",
            f"Found {len(matches)} {var_name}= assignments; expected exactly one.",
            script_path=path,
        )

    # Re-scan for the actual line; apply strict patterns.
    for line in content.splitlines():
        if finder.match(line):
            for pattern in strict_patterns:
                m = pattern.match(line)
                if m:
                    return m.group(1)
            raise SyncError(
                invalid_code,
                f"{var_name}= line violates strict rule: {line!r}",
                script_path=path,
            )
    # Defensive: should be unreachable since finder matched once above.
    raise SyncError(
        missing_code,
        f"{var_name}= line found by finder but not on second scan (parser bug?).",
        script_path=path,
    )


def _validate_port_value(raw: str, path: Path) -> int:
    """Convert captured PORT= digits to int and range-check. spec §6.3."""
    try:
        port = int(raw)
    except ValueError as e:
        raise SyncError(
            "port_body_invalid",
            f"PORT body value '{raw}' is not a valid integer.",
            script_path=path,
        ) from e
    if not (_PORT_MIN <= port <= _PORT_MAX):
        raise SyncError(
            "port_body_invalid",
            f"PORT body value {port} out of range {_PORT_MIN}..{_PORT_MAX}.",
            script_path=path,
        )
    return port


# =====================================================================
# Internal — header/body consistency (spec §7)
# =====================================================================


def _validate_consistency(
    data: dict[str, Any],
    body_model: str,
    body_port: int,
    path: Path,
) -> None:
    """Verify header values match body literal values."""
    if data["model_handle"] != body_model:
        raise SyncError(
            "body_header_mismatch:model_handle",
            f"Header model_handle '{data['model_handle']}' does not match "
            f"body MODEL='{body_model}'.",
            script_path=path,
            detail={"header": data["model_handle"], "body": body_model},
        )
    if int(data["port"]) != body_port:
        raise SyncError(
            "body_header_mismatch:port",
            f"Header port {data['port']} does not match body PORT={body_port}.",
            script_path=path,
            detail={"header": int(data["port"]), "body": body_port},
        )
