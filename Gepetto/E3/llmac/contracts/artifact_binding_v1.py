# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Artifact Binding v1"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "E3.LlmacContracts.ArtifactBindingV1"
# FilePath: "Gepetto/E3/llmac/contracts/artifact_binding_v1.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-28"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Two Profile inputs a start depends on but does not produce: immutable artifact
#   bindings, each a pre-assembled file pinned by content digest and container target,
#   and structured renderer inputs for artifacts a renderer will generate. Owns the
#   generated-role vocabulary and the closed mount-mode pair both sides are checked against.
# Version: "0.1.0"
# DocID: "0030438430f96752d5dd2b46d273f5403da8951f499d8328926df370d49d90ad"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.Applicability"]
# DependsOn: []
# ---

"""A binding names bytes that already exist; a renderer input names structure a renderer
will turn into bytes. Neither carries the bytes, and nothing here reads a file, resolves a
host path or serializes anything.
"""

from __future__ import annotations

import re

from Gepetto.E3.llmac.contracts.applicability import ApplicabilityError, validate_sha256_digest


class ArtifactBindingError(ValueError):
    pass


ARTIFACT_BINDING_FIELDS = (
    "artifact_role",
    "artifact_ref",
    "content_sha256",
    "container_target",
    "mode",
)
# The three axes that must each be unique: two bindings sharing any one of them make the
# consumer's lookup ambiguous, whichever axis it happens to key on.
BINDING_UNIQUE_FIELDS = ("artifact_ref", "artifact_role", "container_target")

GENERATED_INPUT_FIELDS = ("artifact_role", "renderer_input")
ROLE_TRT_AUTODEPLOY_CONFIG = "TRT_AUTODEPLOY_CONFIG"
# The projected start script. Like every generated role, what is bound is the structured
# identity of the bytes — role, target, digest — and never the bytes themselves.
ROLE_LAUNCH_SCRIPT = "LAUNCH_SCRIPT"
GENERATED_ARTIFACT_ROLES = (ROLE_LAUNCH_SCRIPT, ROLE_TRT_AUTODEPLOY_CONFIG)
# The same two members the Resolved Launch narrowed its mounts to; a mount and the binding it
# resolves are cross-checked field for field, so one vocabulary cannot be the wider of the two.
MOUNT_MODES = ("ro", "rw")

_TOKEN_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._+-]*\Z")
# Restricted opaque reference token; consumers must never execute or implicitly dereference it.
_REFERENCE_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._:/-]*\Z")
_MOUNT_SEGMENT_RE = re.compile(r"\A[A-Za-z0-9._-]+\Z")

# What a renderer input may never contain. Placement, addressing and bytes belong to the
# renderer and the device; a structured input that already decided them is a hidden setting.
_ABSOLUTE_PATH_RE = re.compile(r"\A(?:[A-Za-z]:[\\/]|[\\/])")
_URL_RE = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://|\A[A-Za-z0-9.-]+:\d{1,5}\Z")
_DIGEST_RE = re.compile(r"(?:\bsha256:|\b[0-9a-f]{64}\b)")
_SHELL_RE = re.compile(r"[\s;|&$`<>(){}*?!\[\]~^]|--")
_YAML_RE = re.compile(r"\A---|\n|\r|^\s*[A-Za-z_][\w.-]*:\s", re.MULTILINE)


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ArtifactBindingError(message)


def _require_mapping(value: object, label: str) -> dict:
    _require(isinstance(value, dict), f"{label} must be a mapping, got {type(value).__name__}")
    return value  # type: ignore[return-value]


def _require_list(value: object, label: str) -> list:
    _require(isinstance(value, list), f"{label} must be a list, got {type(value).__name__}")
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


def _require_reference(value: object, label: str) -> str:
    _require(
        isinstance(value, str) and bool(_REFERENCE_RE.fullmatch(value)),
        f"{label} must be a strict non-executable reference, got {value!r}",
    )
    return value  # type: ignore[return-value]


def _require_digest(value: object, label: str) -> str:
    try:
        return validate_sha256_digest(value, label)
    except ApplicabilityError as exc:
        raise ArtifactBindingError(str(exc)) from exc


def validate_container_target(value: object, label: str) -> str:
    """Absolute, canonical, POSIX. A relative or traversing target is not one place."""
    _require(isinstance(value, str) and bool(value), f"{label} must be a non-empty string, got {value!r}")
    _require("\\" not in value, f"{label} must use POSIX separators, got {value!r}")  # type: ignore[operator]
    _require(
        not re.match(r"\A[A-Za-z]:", value),  # type: ignore[arg-type]
        f"{label} must be a container path, not a host drive path: {value!r}",
    )
    _require(value.startswith("/"), f"{label} must be an absolute container path, got {value!r}")  # type: ignore[union-attr]
    for segment in value.split("/")[1:]:  # type: ignore[union-attr]
        _require(segment not in (".", ".."), f"{label} must not contain a '.' or '..' segment: {value!r}")
        _require(bool(segment), f"{label} must not contain an empty path segment: {value!r}")
        _require(
            bool(_MOUNT_SEGMENT_RE.fullmatch(segment)),
            f"{label} segment {segment!r} contains disallowed characters",
        )
    return value  # type: ignore[return-value]


def _binding_order(binding: dict) -> tuple:
    return (binding["artifact_role"], binding["artifact_ref"], binding["container_target"])


def validate_artifact_binding(value: object, label: str) -> dict:
    block = _require_mapping(value, label)
    _require_exact_fields(block, ARTIFACT_BINDING_FIELDS, label)
    _require_token(block["artifact_role"], f"{label}.artifact_role")
    _require_reference(block["artifact_ref"], f"{label}.artifact_ref")
    _require_digest(block["content_sha256"], f"{label}.content_sha256")
    validate_container_target(block["container_target"], f"{label}.container_target")
    _require(
        block["mode"] in MOUNT_MODES,
        f"{label}.mode must be one of {MOUNT_MODES}, got {block['mode']!r}; the earlier "
        f"free-token form is deliberately narrowed, and a projector needs the closed set",
    )
    return block


def validate_artifact_bindings(value: object, label: str = "artifact_bindings") -> list:
    """The bytes are already assembled elsewhere; a start mounts them and changes nothing."""
    bindings = _require_list(value, label)
    keys = []
    for index, entry in enumerate(bindings):
        block = validate_artifact_binding(entry, f"{label}[{index}]")
        keys.append(_binding_order(block))
    for field in BINDING_UNIQUE_FIELDS:
        seen = [entry[field] for entry in bindings]
        duplicated = sorted({name for name in seen if seen.count(name) > 1})
        _require(
            not duplicated,
            f"{label} carries more than one binding for {field}: {', '.join(duplicated)}; "
            f"a consumer resolving by {field} would have no single answer",
        )
    _require(keys == sorted(keys), f"{label} must be sorted")
    return bindings


def bindings_by_ref(bindings) -> dict:
    return {entry["artifact_ref"]: entry for entry in bindings}


def _scan_scalar(value: object, label: str) -> None:
    if not isinstance(value, str):
        _require(
            isinstance(value, (int, float, bool)) or value is None,
            f"{label} must be structured data or a scalar, got {type(value).__name__}",
        )
        return
    _require(
        not _ABSOLUTE_PATH_RE.match(value),
        f"{label} names an absolute path {value!r}; placement is resolved at render time, "
        f"never stated in a renderer input",
    )
    _require(
        not _URL_RE.search(value),
        f"{label} names an endpoint {value!r}; addressing is deployment-local",
    )
    _require(
        not _DIGEST_RE.search(value),
        f"{label} carries a content digest {value!r}; generated bytes and their digests "
        f"stay outside the Profile",
    )
    _require(
        not _YAML_RE.search(value),
        f"{label} carries hand-authored document text {value!r}; a renderer input is "
        f"structure, never serialized YAML",
    )
    _require(
        not _SHELL_RE.search(value),
        f"{label} carries command or flag syntax {value!r}; a renderer input states values, "
        f"never a command",
    )
    # Backstop after the diagnostic checks: whatever they missed is still not a config value.
    _require_token(value, label)


def _scan_renderer_input(value: object, label: str) -> None:
    if isinstance(value, dict):
        for key in sorted(value):
            _require(isinstance(key, str), f"{label} key must be a string, got {type(key).__name__}")
            _require_token(key, f"{label} key")
            _scan_renderer_input(value[key], f"{label}.{key}")
        return
    if isinstance(value, list):
        for index, entry in enumerate(value):
            _scan_renderer_input(entry, f"{label}[{index}]")
        return
    _scan_scalar(value, label)


def validate_generated_artifact_input(value: object, label: str) -> dict:
    block = _require_mapping(value, label)
    _require_exact_fields(block, GENERATED_INPUT_FIELDS, label)
    _require(
        block["artifact_role"] in GENERATED_ARTIFACT_ROLES,
        f"{label}.artifact_role must be one of {GENERATED_ARTIFACT_ROLES}, "
        f"got {block['artifact_role']!r}",
    )
    renderer_input = _require_mapping(block["renderer_input"], f"{label}.renderer_input")
    _require(
        bool(renderer_input),
        f"{label}.renderer_input must state something; an empty input renders nothing",
    )
    _scan_renderer_input(renderer_input, f"{label}.renderer_input")
    return block


def validate_generated_artifact_inputs(value: object, label: str = "generated_artifact_inputs") -> list:
    """What a renderer is given, never what it produces — the bytes stay outside."""
    inputs = _require_list(value, label)
    roles = []
    for index, entry in enumerate(inputs):
        block = validate_generated_artifact_input(entry, f"{label}[{index}]")
        roles.append(block["artifact_role"])
    duplicated = sorted({role for role in roles if roles.count(role) > 1})
    _require(not duplicated, f"{label} carries more than one input for role(s): {', '.join(duplicated)}")
    _require(roles == sorted(roles), f"{label} must be sorted by artifact_role")
    return inputs
