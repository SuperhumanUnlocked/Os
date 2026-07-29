# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Launch Script Projection v1"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "E3.LlmacContracts.LaunchScriptProjectionV1"
# FilePath: "Gepetto/E3/llmac/contracts/launch_script_projection_v1.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-29"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Launch Script Projection v1: the SCRIPT_READY manifest a projected start script is
#   identified by — upstream digests, the device it is bound to, the projector that emitted
#   it and the digest of the emitted bytes. Identity flows one way, so no binding is named.
#   Reads the Resolved Launch only through its hash ref; the G5 surface belongs to the
#   projection adapter, which checks completeness of the container facts at projection time.
# Version: "0.1.0"
# DocID: "374987ad35b02953de8fc45b9443d73cf9f325c3cd27a927082ace62960d8807"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.RenderedLaunchV1", "E3.LlmacContracts.Applicability", "E3.LlmacContracts.SubjectPrimitives", "E3.Llmac.Identity"]
# DependsOn: []
# ---

"""A projection states what a projector emitted; it never says the script ran. The status
ladder is COMMAND_READY, then SCRIPT_READY here, then a verified one only a stage that can
observe a start may set — so this record refuses that claim by name.

One-way identity: the manifest identifies the upstream records, the projector and the script
bytes, and an artifact binding references the manifest. Naming a binding here would close the
loop and make both sides uncomputable until the other exists.
"""

from __future__ import annotations

import re

from Gepetto.E3.llmac.contracts import rendered_launch_v1 as rd
from Gepetto.E3.llmac.contracts.applicability import ApplicabilityError, validate_sha256_digest
from Gepetto.E3.llmac.contracts.subject_primitives import (
    PrimitiveValidationError,
    validate_device_id,
)
from Gepetto.E3.llmac.identity import (
    CanonicalizationError,
    IdValidationError,
    canonical_bytes,
    sha256_id,
    validate_id,
)


class LaunchScriptProjectionError(ValueError):
    pass


LAUNCH_SCRIPT_PROJECTION_SCHEMA_VERSION = 1
PROJECTION_DIGEST_FIELD = "projection_digest"
LAUNCH_SCRIPT_PROJECTION_RULE = "llmac-launch-script-projection@v1"
LABEL = "launch_script_projection"

LAUNCH_SCRIPT_PROJECTION_FIELDS = (
    "launch_script_projection_schema_version",
    "rendered_launch_digest",
    "resolved_launch_hash",
    "device_id",
    "projector_id",
    "projector_version",
    "shell_dialect",
    "script_content_digest",
    "projection_status",
    PROJECTION_DIGEST_FIELD,
)

# Both name a canonical record, so both are bare ids like the digests they quote.
BARE_ID_FIELDS = ("rendered_launch_digest", "resolved_launch_hash")
PROJECTOR_FIELDS = ("projector_id", "projector_version")

DIALECT_BASH = "BASH"
SHELL_DIALECTS = (DIALECT_BASH,)

STATUS_SCRIPT_READY = "SCRIPT_READY"
# Named only so it can be refused by name: a verified claim needs the device projection and
# the observation of a start, and neither is reachable from a manifest.
STATUS_EXECUTABLE_VERIFIED = "EXECUTABLE_VERIFIED"
PROJECTION_STATUSES = (STATUS_SCRIPT_READY,)

# What SCRIPT_READY rests on. Checkable before the payload is sealed, so an assembler can
# refuse an incomplete claim without first computing a digest over it.
COMPLETENESS_FIELDS = (
    "device_id",
    "projector_id",
    "projector_version",
    "script_content_digest",
)

# D-B7''. A field naming the binding would make the manifest and the binding each wait for
# the other's digest; the guard is a substring because any spelling of it is the same cycle.
FORBIDDEN_FIELD_MARKER = "binding"

# The projector is pinned the way every other emitter in the estate is.
_TOKEN_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._+-]*\Z")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise LaunchScriptProjectionError(message)


def _require_mapping(value: object, label: str) -> dict:
    _require(isinstance(value, dict), f"{label} must be a mapping, got {type(value).__name__}")
    return value  # type: ignore[return-value]


def _require_exact_fields(block: dict, fields: tuple, label: str) -> None:
    unknown = sorted(set(block) - set(fields))
    _require(not unknown, f"{label} has unknown field(s): {', '.join(unknown)}")
    missing = [name for name in fields if name not in block]
    _require(not missing, f"{label} missing required field(s): {', '.join(missing)}")


def _require_token(value: object, label: str) -> str:
    _require(
        isinstance(value, str) and bool(_TOKEN_RE.fullmatch(value)),
        f"{label} must be a strict token, got {value!r}",
    )
    return value  # type: ignore[return-value]


def _require_bare_id(value: object, label: str) -> str:
    try:
        return validate_id(value)
    except IdValidationError as exc:
        raise LaunchScriptProjectionError(f"{label} must be a bare sha256 id: {exc}") from exc


def _require_digest(value: object, label: str) -> str:
    try:
        return validate_sha256_digest(value, label)
    except ApplicabilityError as exc:
        raise LaunchScriptProjectionError(str(exc)) from exc


def _require_canonical(value: object, label: str) -> object:
    try:
        canonical_bytes(value)
    except CanonicalizationError as exc:
        raise LaunchScriptProjectionError(f"{label} is not canonicalizable: {exc}") from exc
    return value


def verify_script_ready(payload: object) -> dict:
    """The completeness claim on its own, before or after the payload is sealed.

    In v1 the set below is coextensive with the required fields, so this cannot fail where the
    structural validation passes. It is named anyway because the ladder's next status extends
    exactly this set, and an assembler needs to refuse an incomplete claim pre-seal.
    """
    block = _require_mapping(payload, LABEL)
    status = block.get("projection_status")
    _require(
        status != STATUS_EXECUTABLE_VERIFIED,
        f"projection_status {STATUS_EXECUTABLE_VERIFIED} is refused: a verified claim needs the "
        f"device projection W11 owns and the observation of a start W8 owns, and this record "
        f"makes only the {STATUS_SCRIPT_READY} claim",
    )
    _require(
        status in PROJECTION_STATUSES,
        f"projection_status must be one of {PROJECTION_STATUSES}, got {status!r}",
    )
    _require(
        block.get("shell_dialect") in SHELL_DIALECTS,
        f"shell_dialect must be one of {SHELL_DIALECTS}, got {block.get('shell_dialect')!r}",
    )
    missing = [field for field in COMPLETENESS_FIELDS if field not in block]
    _require(
        not missing,
        f"{STATUS_SCRIPT_READY} states no {', '.join(missing)}; the claim is that every "
        f"precondition is present, so a missing one is not a smaller claim but a false one",
    )
    try:
        validate_device_id(block["device_id"])
    except PrimitiveValidationError as exc:
        raise LaunchScriptProjectionError(f"device_id is invalid: {exc}") from exc
    for field in PROJECTOR_FIELDS:
        _require_token(block[field], field)
    _require_digest(block["script_content_digest"], "script_content_digest")
    return {field: block[field] for field in COMPLETENESS_FIELDS}


def launch_script_projection_content(manifest: dict) -> dict:
    return {key: value for key, value in manifest.items() if key != PROJECTION_DIGEST_FIELD}


def compute_projection_digest(manifest: dict) -> str:
    """Rule llmac-launch-script-projection@v1: the whole payload except its own digest."""
    return sha256_id(launch_script_projection_content(manifest))


def validate_launch_script_projection(manifest: object) -> dict:
    """Structural validation of one projection payload. Raises on the first breach."""
    block = _require_mapping(manifest, LABEL)
    _require_exact_fields(block, LAUNCH_SCRIPT_PROJECTION_FIELDS, LABEL)
    _require_canonical(block, LABEL)
    _require(
        type(block["launch_script_projection_schema_version"]) is int
        and block["launch_script_projection_schema_version"]
        == LAUNCH_SCRIPT_PROJECTION_SCHEMA_VERSION,
        f"unsupported launch_script_projection_schema_version: "
        f"{block['launch_script_projection_schema_version']!r}",
    )
    for field in BARE_ID_FIELDS:
        _require_bare_id(block[field], field)
    verify_script_ready(block)

    stated = block[PROJECTION_DIGEST_FIELD]
    _require_bare_id(stated, PROJECTION_DIGEST_FIELD)
    computed = compute_projection_digest(block)
    _require(
        stated == computed,
        f"{PROJECTION_DIGEST_FIELD} does not reproduce from the payload content: "
        f"stated {stated!r}, computed {computed!r}",
    )
    return block


def verify_projection_identity(
    manifest: object, *, rendered_launch: object, profile: object, resolved_launch: object
) -> dict:
    """Both upstream refs recomputed from the supplied records rather than read off them.

    The rendered artifact certifies its own inputs first, so a manifest cannot inherit the
    identity of a payload that does not itself reproduce.
    """
    block = validate_launch_script_projection(manifest)
    try:
        certified = rd.verify_input_identity(
            rendered_launch, profile=profile, resolved_launch=resolved_launch
        )
    except rd.RenderedLaunchError as exc:
        raise LaunchScriptProjectionError(
            f"the supplied rendered launch does not certify: {exc}"
        ) from exc
    _require(
        block["rendered_launch_digest"] == certified[rd.RENDERED_DIGEST_FIELD],
        f"rendered_launch_digest does not match the supplied rendered launch: manifest "
        f"{block['rendered_launch_digest']!r}, artifact "
        f"{certified[rd.RENDERED_DIGEST_FIELD]!r}",
    )
    _require(
        block["resolved_launch_hash"] == certified["resolved_launch_hash"],
        f"resolved_launch_hash does not match the supplied rendered launch: manifest "
        f"{block['resolved_launch_hash']!r}, artifact {certified['resolved_launch_hash']!r}",
    )
    return block
