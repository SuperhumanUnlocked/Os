# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Rendered Launch v1"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "E3.LlmacContracts.RenderedLaunchV1"
# FilePath: "Gepetto/E3/llmac/contracts/rendered_launch_v1.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-29"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Rendered Launch v1: the COMMAND_READY emission a Profile Record and a Resolved Launch
#   Descriptor render into — one argv, its entrypoint length, non-secret environment and
#   unresolved secret bindings, digested over the payload alone. Carries the input-identity
#   and determinism proofs and the drift classification; renders nothing itself.
# Version: "0.1.0"
# DocID: "e7bf76c3cc8bd383bae90b7b51e262839f329a040d83da6e5862e341da134814"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.ResolvedLaunchV1", "E3.LlmacContracts.SubjectPrimitives", "E3.Llmac.Identity", "E3.Llmac.RuntimeEvidence"]
# DependsOn: []
# ---

"""Emission never feeds back: this record states what a renderer produced, and the two
sealed inputs stay untouched. The payload is the whole contract — a generated_at stamp or
an invocation note belongs to whatever prints it, never to the bytes that get digested.
"""

from __future__ import annotations

import re

from Gepetto.E3.llmac.contracts import resolved_launch_v1 as rl
from Gepetto.E3.llmac.contracts.subject_primitives import (
    PrimitiveValidationError,
    validate_environment_names,
)
from Gepetto.E3.llmac.identity import (
    CanonicalizationError,
    IdValidationError,
    canonical_bytes,
    sha256_id,
    validate_id,
)
from Gepetto.E3.llmac.ports.runtime_evidence import RUNTIME_FAMILIES


class RenderedLaunchError(ValueError):
    pass


RENDERED_LAUNCH_SCHEMA_VERSION = 1
RENDERED_DIGEST_FIELD = "rendered_digest"
RENDERED_LAUNCH_RULE = "llmac-rendered-launch@v1"

RENDERED_LAUNCH_FIELDS = (
    "rendered_launch_schema_version",
    "startup_profile_hash",
    "profile_record_id",
    "resolved_launch_hash",
    "renderer_id",
    "renderer_version",
    "runtime_family",
    "render_status",
    "argv",
    "entrypoint_len",
    "environment",
    "secret_bindings",
    RENDERED_DIGEST_FIELD,
)

BARE_ID_FIELDS = ("startup_profile_hash", "profile_record_id", "resolved_launch_hash")
RENDERER_FIELDS = ("renderer_id", "renderer_version")

STATUS_COMMAND_READY = "COMMAND_READY"
# Named only so it can be refused by name: an executable claim needs the container surface
# and secret materialization that W6-B owns, and this record can never make it.
STATUS_EXECUTABLE = "EXECUTABLE"
RENDER_STATUSES = (STATUS_COMMAND_READY,)

SECRET_BINDING_FIELDS = ("ref", "destination", "name")
DESTINATION_ENVIRONMENT = "ENVIRONMENT"
# Same reason: an argv secret is a resolved value on a command line, which is exactly what
# W6-A refuses to be able to produce.
DESTINATION_ARGV = "ARGV"
SECRET_DESTINATIONS = (DESTINATION_ENVIRONMENT,)

DRIFT_NONE = "NONE"
DRIFT_PAYLOAD_TAMPERED = "PAYLOAD_TAMPERED"
DRIFT_INPUT_CHANGED = "INPUT_CHANGED"
DRIFT_RENDERER_CHANGED = "RENDERER_CHANGED"
DRIFT_RENDERER_DRIFT = "RENDERER_DRIFT"
DRIFT_NONDETERMINISTIC_RENDER = "NONDETERMINISTIC_RENDER"
# Declaration order is evaluation order: a tampered payload makes every later question
# meaningless, and a changed renderer explains a divergence that drift would misattribute.
DRIFT_ORDER = (
    DRIFT_PAYLOAD_TAMPERED,
    DRIFT_INPUT_CHANGED,
    DRIFT_RENDERER_CHANGED,
    DRIFT_NONDETERMINISTIC_RENDER,
    DRIFT_RENDERER_DRIFT,
)
DRIFT_CLASSES = (DRIFT_NONE,) + DRIFT_ORDER

PROOF_INPUT_IDENTITY = "INPUT_IDENTITY"
PROOF_DETERMINISM = "DETERMINISM"
# The seam, not a stub: semantic consistency compares argv against the strategy that made
# it, and that strategy lands in AP-4. No function here may claim the check.
PROOF_SEMANTIC_CONSISTENCY = "SEMANTIC_CONSISTENCY"
PROOFS = (PROOF_INPUT_IDENTITY, PROOF_DETERMINISM, PROOF_SEMANTIC_CONSISTENCY)
PROOFS_WIRED = (PROOF_INPUT_IDENTITY, PROOF_DETERMINISM)

# Same grammar the Resolved Launch pins its renderer with, so one renderer cannot be spelled
# two ways across the pair.
_TOKEN_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._+-]*\Z")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise RenderedLaunchError(message)


def _require_mapping(value: object, label: str) -> dict:
    _require(isinstance(value, dict), f"{label} must be a mapping, got {type(value).__name__}")
    return value  # type: ignore[return-value]


def _require_exact_fields(block: dict, fields: tuple, label: str) -> None:
    unknown = sorted(set(block) - set(fields))
    _require(not unknown, f"{label} has unknown field(s): {', '.join(unknown)}")
    missing = [name for name in fields if name not in block]
    _require(not missing, f"{label} missing required field(s): {', '.join(missing)}")


def _require_text(value: object, label: str) -> str:
    _require(
        isinstance(value, str) and bool(value.strip()),
        f"{label} must be a non-empty string, got {value!r}",
    )
    return value  # type: ignore[return-value]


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
        raise RenderedLaunchError(f"{label} must be a bare sha256 id: {exc}") from exc


def _require_canonical(value: object, label: str) -> object:
    try:
        canonical_bytes(value)
    except CanonicalizationError as exc:
        raise RenderedLaunchError(f"{label} is not canonicalizable: {exc}") from exc
    return value


def validate_argv(value: object, label: str = "argv") -> list:
    """One argv, entrypoint and command already joined. Delegated so a rendered command and
    a resolved descriptor cannot disagree about what an argument may be."""
    try:
        return rl.validate_argv(value, label)
    except rl.ResolvedLaunchError as exc:
        raise RenderedLaunchError(str(exc)) from exc


def validate_entrypoint_len(value: object, argv: list, label: str = "entrypoint_len") -> int:
    """The split point, not a count of anything else: everything before it is the entrypoint,
    everything from it on is the command, and an empty entrypoint names no program."""
    _require(
        isinstance(value, int) and not isinstance(value, bool),
        f"{label} must be an int, got {type(value).__name__}",
    )
    _require(value > 0, f"{label} must be greater than 0; an argv with no entrypoint runs nothing")  # type: ignore[operator]
    _require(
        value <= len(argv),  # type: ignore[operator]
        f"{label} {value!r} exceeds the {len(argv)} argument(s) argv carries",
    )
    return value  # type: ignore[return-value]


def validate_environment(value: object, label: str = "environment") -> dict:
    """Non-secret values only; a secret has no value field anywhere in this record."""
    block = _require_mapping(value, label)
    try:
        validate_environment_names(sorted(block))
    except PrimitiveValidationError as exc:
        raise RenderedLaunchError(f"{label} name is invalid: {exc}") from exc
    for name in sorted(block):
        _require(
            isinstance(block[name], str),
            f"{label}[{name}] must be a string, got {type(block[name]).__name__}",
        )
    return block


def validate_secret_bindings(value: object, label: str = "secret_bindings") -> list:
    """Typed and unresolved. The destination says where a resolver would place it later —
    never that anything here resolved it."""
    _require(isinstance(value, list), f"{label} must be a list, got {type(value).__name__}")
    names, refs = [], []
    for index, entry in enumerate(value):  # type: ignore[arg-type]
        item = f"{label}[{index}]"
        block = _require_mapping(entry, item)
        _require_exact_fields(block, SECRET_BINDING_FIELDS, item)
        _require_text(block["ref"], f"{item}.ref")
        _require(
            block["destination"] != DESTINATION_ARGV,
            f"{item}.destination {DESTINATION_ARGV} is refused: a secret on a command line is "
            f"a resolved value, and W6-A renders none — whether it ever becomes legal is a "
            f"W6-B decision",
        )
        _require(
            block["destination"] in SECRET_DESTINATIONS,
            f"{item}.destination must be one of {SECRET_DESTINATIONS}, got {block['destination']!r}",
        )
        try:
            validate_environment_names([block["name"]])
        except PrimitiveValidationError as exc:
            raise RenderedLaunchError(f"{item}.name is invalid: {exc}") from exc
        names.append(block["name"])
        refs.append(block["ref"])
    duplicated = sorted({name for name in names if names.count(name) > 1})
    _require(
        not duplicated,
        f"{label} binds more than one secret to name(s): {', '.join(duplicated)}; the last "
        f"one written would silently win",
    )
    repeated = sorted({ref for ref in refs if refs.count(ref) > 1})
    _require(not repeated, f"{label} repeats reference(s): {', '.join(repeated)}")
    return value  # type: ignore[return-value]


def _validate_secret_isolation(block: dict) -> None:
    """A reference lives in exactly one place. There is no secret-ref grammar to pattern-match
    against, so the declared references themselves are what argv and environment may not carry.
    """
    refs = {entry["ref"] for entry in block["secret_bindings"]}
    if not refs:
        return
    for index, argument in enumerate(block["argv"]):
        _require(
            argument not in refs,
            f"argv[{index}] carries secret reference {argument!r}; a reference appears only "
            f"inside a typed binding",
        )
    for name in sorted(block["environment"]):
        _require(
            block["environment"][name] not in refs,
            f"environment[{name}] carries secret reference {block['environment'][name]!r}; a "
            f"reference appears only inside a typed binding",
        )
    bound = {entry["name"] for entry in block["secret_bindings"]}
    collisions = sorted(bound & set(block["environment"]))
    _require(
        not collisions,
        f"environment and secret_bindings both set variable(s): {', '.join(collisions)}",
    )


def rendered_launch_content(artifact: dict) -> dict:
    return {key: value for key, value in artifact.items() if key != RENDERED_DIGEST_FIELD}


def compute_rendered_digest(artifact: dict) -> str:
    """Rule llmac-rendered-launch@v1: the whole payload except its own digest."""
    return sha256_id(rendered_launch_content(artifact))


def validate_rendered_launch(artifact: object) -> dict:
    """Structural validation of one Rendered Launch payload. Raises on the first breach."""
    block = _require_mapping(artifact, "rendered_launch")
    _require_exact_fields(block, RENDERED_LAUNCH_FIELDS, "rendered_launch")
    _require_canonical(block, "rendered_launch")
    _require(
        type(block["rendered_launch_schema_version"]) is int
        and block["rendered_launch_schema_version"] == RENDERED_LAUNCH_SCHEMA_VERSION,
        f"unsupported rendered_launch_schema_version: {block['rendered_launch_schema_version']!r}",
    )
    for field in BARE_ID_FIELDS:
        _require_bare_id(block[field], field)
    for field in RENDERER_FIELDS:
        _require_token(block[field], field)
    _require(
        block["runtime_family"] in RUNTIME_FAMILIES,
        f"runtime_family must be one of {RUNTIME_FAMILIES}, got {block['runtime_family']!r}",
    )
    _require(
        block["render_status"] != STATUS_EXECUTABLE,
        f"render_status {STATUS_EXECUTABLE} is refused: an executable claim needs the "
        f"container surface and secret materialization W6-B owns, and this record makes "
        f"only the {STATUS_COMMAND_READY} claim",
    )
    _require(
        block["render_status"] in RENDER_STATUSES,
        f"render_status must be one of {RENDER_STATUSES}, got {block['render_status']!r}",
    )
    argv = validate_argv(block["argv"])
    validate_entrypoint_len(block["entrypoint_len"], argv)
    validate_environment(block["environment"])
    validate_secret_bindings(block["secret_bindings"])
    _validate_secret_isolation(block)

    stated = block[RENDERED_DIGEST_FIELD]
    _require_bare_id(stated, RENDERED_DIGEST_FIELD)
    computed = compute_rendered_digest(block)
    _require(
        stated == computed,
        f"{RENDERED_DIGEST_FIELD} does not reproduce from the payload content: "
        f"stated {stated!r}, computed {computed!r}",
    )
    return block


def input_identity(profile: object, resolved_launch: object) -> dict:
    """The three hash refs, recomputed from the supplied records rather than read off them.

    Delegated to the sealed Resolved Launch validation, which recomputes the W5 rule
    (`profile_v1.startup_profile_hash` over the technical config) — the S1 snapshot rule of
    the same name never reaches this path.
    """
    try:
        descriptor = rl.validate_resolved_launch(resolved_launch, profile)
    except rl.ResolvedLaunchError as exc:
        raise RenderedLaunchError(f"the supplied inputs do not certify: {exc}") from exc
    return {
        "startup_profile_hash": descriptor["startup_profile_hash"],
        "profile_record_id": descriptor["profile_record_id"],
        "resolved_launch_hash": descriptor[rl.RESOLVED_LAUNCH_HASH_FIELD],
    }


def verify_input_identity(artifact: object, *, profile: object, resolved_launch: object) -> dict:
    """Proof 1. Every ref must be the one the supplied records actually derive."""
    block = validate_rendered_launch(artifact)
    actual = input_identity(profile, resolved_launch)
    for field in BARE_ID_FIELDS:
        _require(
            block[field] == actual[field],
            f"{field} does not match the supplied inputs: artifact {block[field]!r}, "
            f"inputs {actual[field]!r}",
        )
    return block


def classify_drift(
    artifact: object,
    *,
    profile: object,
    resolved_launch: object,
    renderer_id: object,
    renderer_version: object,
    rerender=None,
) -> str:
    """One verdict, in the declared order — the first question that fails is the answer.

    `rerender` is injected because the renderer is EC's and arrives in AP-4; without it the
    last class is unreachable and the function says so by returning the earlier verdict.
    """
    block = _require_mapping(artifact, "rendered_launch")
    _require_exact_fields(block, RENDERED_LAUNCH_FIELDS, "rendered_launch")
    if block[RENDERED_DIGEST_FIELD] != compute_rendered_digest(block):
        return DRIFT_PAYLOAD_TAMPERED

    validated = validate_rendered_launch(block)
    try:
        actual = input_identity(profile, resolved_launch)
    except RenderedLaunchError:
        return DRIFT_INPUT_CHANGED
    if any(validated[field] != actual[field] for field in BARE_ID_FIELDS):
        return DRIFT_INPUT_CHANGED

    if (validated["renderer_id"], validated["renderer_version"]) != (renderer_id, renderer_version):
        return DRIFT_RENDERER_CHANGED

    if rerender is None:
        return DRIFT_NONE
    first, second = rerender(), rerender()
    first_digest = compute_rendered_digest(_require_mapping(first, "re-rendered payload"))
    second_digest = compute_rendered_digest(_require_mapping(second, "re-rendered payload"))
    # Nondeterminism first: a renderer that disagrees with itself cannot be said to have
    # drifted towards anything, and the weaker verdict would hide the worse defect.
    if first_digest != second_digest:
        return DRIFT_NONDETERMINISTIC_RENDER
    if first_digest != validated[RENDERED_DIGEST_FIELD]:
        return DRIFT_RENDERER_DRIFT
    return DRIFT_NONE
