# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Shared Subject Primitives"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "E3.LlmacContracts.SubjectPrimitives"
# FilePath: "Gepetto/E3/llmac/contracts/subject_primitives.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-28"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Artifact-identity grammar, device-id, environment-name and context-cap validation plus
#   the UMA budget ceilings that Snapshot, Profile and Resolved Launch must apply
#   identically. Behaviour and messages are unchanged from subjects.py, which re-exports.
# Version: "0.1.0"
# DocID: "1eaafd0ef003f2c4e41e9b5caf09675f932fe45708b8fd29ddd32537475bb417"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""Primitives three schemas share, owned by none of them. The Snapshot schema stays in
`subjects.py`; only the grammar and bounds that a Profile and a Resolved Launch must apply
the same way live here, so a newer contract never reaches into the S1 snapshot module.
"""

from __future__ import annotations

import re

CONTEXT_CAP_MODEL_DEFAULT = "model_default"

KV_BUDGET_BLANKET_MAX = 0.85
KV_BUDGET_PHYSICAL_MAX = 0.95

TRT_DUAL_IDENTITY_FIELDS = ("container_release", "trtllm_version")

# Where an artifact came from is part of what it is: the same bytes pulled from the hub and
# from a local mirror are different subjects, because only one of them has a publisher behind it.
ARTIFACT_SCHEMES = ("hf", "local", "registry")

# Allowlist is stricter than a metachar denylist: a procedure ID never needs
# anything outside this set, and nothing here is shell-active.
REFERENCE_RE = re.compile(r"\A[A-Za-z0-9._:@/-]+\Z")
_DOTTED_QUAD_RE = re.compile(r"\A\d{1,3}(?:\.\d{1,3}){3}\Z")
_ENV_NAME_RE = re.compile(r"\A[A-Za-z_][A-Za-z0-9_]*\Z")

# Location may carry path separators, a revision never does.
_ARTIFACT_LOCATION_RE = re.compile(r"\A[A-Za-z0-9._/-]+\Z")
_ARTIFACT_REVISION_RE = re.compile(r"\A[A-Za-z0-9._-]+\Z")


class PrimitiveValidationError(ValueError):
    """A shared subject/profile/launch primitive rejected its input."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise PrimitiveValidationError(message)


def is_int(value: object) -> bool:
    """bool subclasses int, so `True == 1` would satisfy every int contract using this."""
    return type(value) is int


def validate_device_id(value: object) -> str:
    _require(isinstance(value, str) and bool(value), "device_id must be a non-empty string")
    _require(
        not _DOTTED_QUAD_RE.fullmatch(value),  # type: ignore[arg-type]
        f"device_id must be a stable device identity, never an IP address: {value!r}",
    )
    _require(
        bool(REFERENCE_RE.fullmatch(value)),  # type: ignore[arg-type]
        f"device_id contains disallowed characters: {value!r}",
    )
    return value  # type: ignore[return-value]


def parse_artifact_identity(value: object) -> dict:
    """Grammar is `<scheme>:<location>@<revision>`, exactly one of each separator."""
    _require(isinstance(value, str) and bool(value), "artifact_identity must be a non-empty string")
    text: str = value  # type: ignore[assignment]
    _require(
        not any(character.isspace() for character in text),
        f"artifact_identity must not contain whitespace: {text!r}",
    )
    _require(".." not in text, f"artifact_identity must not contain '..': {text!r}")
    _require(
        text.count(":") == 1,
        f"artifact_identity must carry exactly one ':' separating scheme from location: {text!r}",
    )
    _require(
        text.count("@") == 1,
        f"artifact_identity must carry exactly one '@' separating location from revision: {text!r}",
    )

    raw_scheme, _, rest = text.partition(":")
    scheme = raw_scheme.lower()
    _require(
        scheme in ARTIFACT_SCHEMES,
        f"artifact_identity scheme must be one of {ARTIFACT_SCHEMES}, got {raw_scheme!r}",
    )
    location, _, revision = rest.partition("@")
    _require(bool(location), f"artifact_identity location must be non-empty: {text!r}")
    _require(bool(revision), f"artifact_identity revision must be non-empty: {text!r}")
    _require(
        bool(_ARTIFACT_LOCATION_RE.fullmatch(location)),
        f"artifact_identity location contains disallowed characters: {location!r}",
    )
    _require(
        all(location.split("/")),
        f"artifact_identity location must not have an empty path segment: {location!r}",
    )
    _require(
        bool(_ARTIFACT_REVISION_RE.fullmatch(revision)),
        f"artifact_identity revision contains disallowed characters: {revision!r}",
    )
    return {"scheme": scheme, "location": location, "revision": revision}


def canonical_artifact_identity(value: object) -> str:
    """The reconstruction is what gets hashed, so two spellings of one artifact cannot fork it."""
    parts = parse_artifact_identity(value)
    return f"{parts['scheme']}:{parts['location']}@{parts['revision']}"


def validate_environment_names(value: object) -> list[str]:
    """Names only — a value-bearing entry is how secrets leak into a hash."""
    _require(isinstance(value, list), "environment_names must be a list")
    names: list[str] = []
    for entry in value:  # type: ignore[union-attr]
        _require(
            isinstance(entry, str),
            f"environment_names entries must be strings, got {type(entry).__name__}",
        )
        _require(
            "=" not in entry,
            f"environment_names must carry names only, found value-bearing entry: {entry!r}",
        )
        _require(
            bool(_ENV_NAME_RE.fullmatch(entry)),
            f"environment_names entry is not a valid env var name: {entry!r}",
        )
        names.append(entry)
    _require(names == sorted(names), "environment_names must be sorted before serialization")
    return names


def validate_context_cap(value: object) -> object:
    """Omission is a validation error; 'model_default' must be stated explicitly."""
    if value == CONTEXT_CAP_MODEL_DEFAULT:
        return value
    _require(
        is_int(value) and value > 0,
        f"context_cap must be a positive int or {CONTEXT_CAP_MODEL_DEFAULT!r}, got {value!r}",
    )
    return value
