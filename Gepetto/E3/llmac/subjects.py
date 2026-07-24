"""Measurement subject snapshot contract (concept §3.2, ML A1).

A snapshot is the frozen, hashable description of what was measured. It must
be complete enough that subject_id and startup_profile_hash are reproducible
from it alone, and must never carry a secret or an executable string.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from Gepetto.E3.llmac.identity import (
    SERVED_MODEL_NAME_RULE,
    IdValidationError,
    derive_served_model_name,
    sha256_id,
)
from Gepetto.E3.llmac.ports.runtime_evidence import LOOPBACK_HOST

SNAPSHOT_SCHEMA_VERSION = 2

# v1 is closed: every committed snapshot carries api_identity, so an unmigrated document is
# neither readable nor runnable. A future migration widens this tuple for its own window.
SNAPSHOT_SCHEMA_VERSIONS = (SNAPSHOT_SCHEMA_VERSION,)

API_IDENTITY_FIELD = "api_identity"
API_IDENTITY_FIELDS = ("rule", "served_model_name")

SNAPSHOT_ORIGINS = ("MANUAL_PRP",)
PROFILE_HASH_AUTHORITIES = ("MANUAL_PRP", "W5_PROFILE")

PROVENANCE_SOURCES = (
    "runtime_default_verified",
    "installed_profile",
    "ec_reference",
    "publisher_card",
    "vendor_playbook",
    "operator_ruling",
    "w2_hypothesis",
)

# A harvested number carries the publisher's own authority, which is what lets a
# ceiling-first run start above the blanket guard; an operator's number does not.
VENDOR_HARVESTED_SOURCES = ("publisher_card", "vendor_playbook")

# Where an artifact came from is part of what it is: the same bytes pulled from the hub and
# from a local mirror are different subjects, because only one of them has a publisher behind it.
ARTIFACT_SCHEMES = ("hf", "local", "registry")

CONTEXT_CAP_MODEL_DEFAULT = "model_default"

KV_BUDGET_BLANKET_MAX = 0.85
KV_BUDGET_PHYSICAL_MAX = 0.95

FREEZE_WATCH_FIELD = "freeze_watch"

# The cap guards operator-chosen numbers. A W5-generated profile carries its own
# measured authority, so it is bound by ordering and evidence, not by this ceiling.
KV_CAP_AUTHORITY = "MANUAL_PRP"

SNAPSHOT_FIELDS = (
    "snapshot_schema_version",
    "snapshot_origin",
    "subject_descriptor",
    "device_id",
    "profile_reference",
    "startup_profile_hash",
    "profile_hash_authority",
    "launch_reference",
    "endpoint_reference",
    "readiness_budget",
    "context_cap",
    "sampling_regime_defaults",
    "evidence_provenance",
    "qualification_eligible",
    API_IDENTITY_FIELD,
)

RUNTIME_FAMILIES = ("vllm", "sglang", "trtllm")

SUBJECT_DESCRIPTOR_FIELDS = (
    "runtime_family",
    "model_repo",
    "model_revision",
    "artifact_identity",
    "local_artifact_reference",
    "quantization_build",
    "runtime_image_tag",
    "runtime_image_digest",
    "execution_mode",
    "expected_backend",
    "expected_parser",
)

LAUNCH_DESCRIPTOR_FIELDS = (
    "runtime_image_tag",
    "runtime_image_digest",
    "launch_params",
    "environment_names",
    "mounts",
    "model_path",
    "model_revision",
    "parser",
    "backend",
    "context_cap",
    "endpoint_reference",
    "device_id",
)

TRT_DUAL_IDENTITY_FIELDS = ("container_release", "trtllm_version")

# Optional: per-runtime readiness/probe paths are snapshot data, so the client
# never derives them. Absent stays legal — the driver simply skips those steps.
SNAPSHOT_URL_FIELDS = ("readiness_url", "probe_url", "models_url")

URL_SCHEMES = ("http", "https")

# Allowlist is stricter than a metachar denylist: a procedure ID never needs
# anything outside this set, and nothing here is shell-active.
_REFERENCE_RE = re.compile(r"\A[A-Za-z0-9._:@/-]+\Z")
_DOTTED_QUAD_RE = re.compile(r"\A\d{1,3}(?:\.\d{1,3}){3}\Z")
_ENV_NAME_RE = re.compile(r"\A[A-Za-z_][A-Za-z0-9_]*\Z")

# Location may carry path separators, a revision never does.
_ARTIFACT_LOCATION_RE = re.compile(r"\A[A-Za-z0-9._/-]+\Z")
_ARTIFACT_REVISION_RE = re.compile(r"\A[A-Za-z0-9._-]+\Z")


class SubjectValidationError(ValueError):
    """Snapshot or launch descriptor violates the §3.2 contract."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise SubjectValidationError(message)


def _require_mapping(value: object, label: str) -> dict:
    _require(isinstance(value, dict), f"{label} must be a mapping, got {type(value).__name__}")
    return value  # type: ignore[return-value]


def _is_int(value: object) -> bool:
    """bool subclasses int, so `True == 1` would satisfy every int contract in this file."""
    return type(value) is int


def validate_device_id(value: object) -> str:
    _require(isinstance(value, str) and bool(value), "device_id must be a non-empty string")
    _require(
        not _DOTTED_QUAD_RE.fullmatch(value),  # type: ignore[arg-type]
        f"device_id must be a stable device identity, never an IP address: {value!r}",
    )
    _require(
        bool(_REFERENCE_RE.fullmatch(value)),  # type: ignore[arg-type]
        f"device_id contains disallowed characters: {value!r}",
    )
    return value  # type: ignore[return-value]


def validate_reference(value: object, label: str) -> str:
    """Reference strings are identifiers, never executable shell fragments."""
    _require(isinstance(value, str) and bool(value), f"{label} must be a non-empty string")
    _require(
        bool(_REFERENCE_RE.fullmatch(value)),  # type: ignore[arg-type]
        f"{label} must be a procedure identifier, not an executable string: {value!r}",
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


def validate_endpoint_url(value: object, label: str) -> str:
    """Loopback-only, and screened for shell metacharacters before it is ever parsed."""
    _require(isinstance(value, str) and bool(value), f"{label} must be a non-empty string")
    _require(
        bool(_REFERENCE_RE.fullmatch(value)),  # type: ignore[arg-type]
        f"{label} contains disallowed characters: {value!r}",
    )
    parsed = urlsplit(value)  # type: ignore[arg-type]
    _require(
        parsed.scheme in URL_SCHEMES,
        f"{label} must use http or https, got {value!r}",
    )
    _require(
        parsed.hostname == LOOPBACK_HOST,
        f"{label} must point at {LOOPBACK_HOST}, got {value!r}",
    )
    return value  # type: ignore[return-value]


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
        _is_int(value) and value > 0,
        f"context_cap must be a positive int or {CONTEXT_CAP_MODEL_DEFAULT!r}, got {value!r}",
    )
    return value


def _governing_fraction(kv: object) -> float:
    """What the cap guards: the tested ceiling if one exists, otherwise the chosen value."""
    if not isinstance(kv, dict):
        return 0.0
    block = kv.get("ceiling_tested")
    number = block.get("value") if isinstance(block, dict) else kv.get("chosen")
    if isinstance(number, (int, float)) and not isinstance(number, bool):
        return float(number)
    return 0.0


def _require_within_tier(name: str, number: float, source: object) -> None:
    _require(
        number <= KV_BUDGET_PHYSICAL_MAX,
        f"kv_budget: {name} ({number}) exceeds the physical maximum {KV_BUDGET_PHYSICAL_MAX}",
    )
    if number > KV_BUDGET_BLANKET_MAX:
        _require(
            source in VENDOR_HARVESTED_SOURCES,
            f"kv_budget: {name} ({number}) exceeds the blanket maximum {KV_BUDGET_BLANKET_MAX} "
            f"and is sourced {source!r}; only a vendor-harvested value "
            f"({', '.join(VENDOR_HARVESTED_SOURCES)}) may go higher",
        )


def kv_budget_needs_freeze_watch(provenance: object, *, profile_hash_authority: str) -> bool:
    """Above the blanket guard on vendor authority alone — such a run is watched, not assumed."""
    if profile_hash_authority != KV_CAP_AUTHORITY or not isinstance(provenance, dict):
        return False
    record = (provenance.get("parameters") or {}).get("kv_budget")
    if not isinstance(record, dict):
        return False
    return _governing_fraction(record.get("value")) > KV_BUDGET_BLANKET_MAX


def validate_kv_budget(
    value: object, *, profile_hash_authority: str = KV_CAP_AUTHORITY, source: object = None
) -> dict:
    """Ordering always binds; under MANUAL_PRP the value passes a blanket/harvested/physical tier."""
    kv = _require_mapping(value, "kv_budget")
    cap_applies = profile_hash_authority == KV_CAP_AUTHORITY
    for field in ("floor_declared", "ceiling_tested", "chosen"):
        _require(field in kv, f"kv_budget missing required field: {field}")

    floor = kv["floor_declared"]
    chosen = kv["chosen"]
    for name, number in (("floor_declared", floor), ("chosen", chosen)):
        _require(
            isinstance(number, (int, float)) and not isinstance(number, bool),
            f"kv_budget.{name} must be numeric, got {type(number).__name__}",
        )

    ceiling_block = kv["ceiling_tested"]
    ceiling = None
    if ceiling_block is not None:
        block = _require_mapping(ceiling_block, "kv_budget.ceiling_tested")
        for field in ("value", "evidence_run_ref"):
            _require(field in block, f"kv_budget.ceiling_tested missing required field: {field}")
        ceiling = block["value"]
        _require(
            isinstance(ceiling, (int, float)) and not isinstance(ceiling, bool),
            "kv_budget.ceiling_tested.value must be numeric",
        )
        _require(
            isinstance(block["evidence_run_ref"], str) and bool(block["evidence_run_ref"]),
            "kv_budget.ceiling_tested.value requires a non-empty evidence_run_ref",
        )

    _require(floor <= chosen, f"kv_budget: floor_declared ({floor}) must be <= chosen ({chosen})")
    if ceiling is not None:
        _require(chosen <= ceiling, f"kv_budget: chosen ({chosen}) must be <= ceiling_tested ({ceiling})")
    if cap_applies:
        name, governing = ("ceiling_tested", ceiling) if ceiling is not None else ("chosen", chosen)
        _require_within_tier(name, governing, source)
    return kv


def validate_parameter_provenance(
    value: object, *, profile_hash_authority: str = KV_CAP_AUTHORITY
) -> dict:
    block = _require_mapping(value, "parameter_provenance")
    for field in ("parameters", "deliberately_unset"):
        _require(field in block, f"parameter_provenance missing required field: {field}")

    parameters = _require_mapping(block["parameters"], "parameter_provenance.parameters")
    for name, entry in parameters.items():
        record = _require_mapping(entry, f"parameter_provenance.parameters.{name}")
        for field in ("value", "source", "note"):
            _require(field in record, f"parameter_provenance.parameters.{name} missing field: {field}")
        _require(
            record["source"] in PROVENANCE_SOURCES,
            f"parameter_provenance.parameters.{name}.source invalid: {record['source']!r}",
        )
        if name == "kv_budget":
            validate_kv_budget(
                record["value"],
                profile_hash_authority=profile_hash_authority,
                source=record["source"],
            )

    unset = block["deliberately_unset"]
    _require(isinstance(unset, list), "parameter_provenance.deliberately_unset must be a list")
    for entry in unset:  # type: ignore[union-attr]
        record = _require_mapping(entry, "parameter_provenance.deliberately_unset entry")
        for field in ("name", "reason"):
            _require(field in record, f"deliberately_unset entry missing field: {field}")
        _require(
            isinstance(record["reason"], str) and bool(record["reason"]),
            f"deliberately_unset.{record.get('name')!r} requires a non-empty reason",
        )
    return block


def _is_trt(descriptor: dict) -> bool:
    """Declared family only — vLLM's FLASHINFER_TRTLLM kernel is not a TRT runtime."""
    return descriptor.get("runtime_family") == "trtllm"


def validate_subject_descriptor(value: object) -> dict:
    descriptor = _require_mapping(value, "subject_descriptor")
    missing = [name for name in SUBJECT_DESCRIPTOR_FIELDS if name not in descriptor]
    _require(not missing, f"subject_descriptor missing required field(s): {', '.join(missing)}")
    _require(
        descriptor["runtime_family"] in RUNTIME_FAMILIES,
        f"runtime_family must be one of {RUNTIME_FAMILIES}, got {descriptor['runtime_family']!r}",
    )
    parse_artifact_identity(descriptor["artifact_identity"])
    if _is_trt(descriptor):
        absent = [name for name in TRT_DUAL_IDENTITY_FIELDS if not descriptor.get(name)]
        _require(
            not absent,
            f"TRT subject requires dual identity, missing: {', '.join(absent)}",
        )
    return descriptor


def validate_launch_descriptor(value: object) -> dict:
    descriptor = _require_mapping(value, "launch_descriptor")
    missing = [name for name in LAUNCH_DESCRIPTOR_FIELDS if name not in descriptor]
    _require(not missing, f"launch_descriptor missing required field(s): {', '.join(missing)}")
    validate_environment_names(descriptor["environment_names"])
    validate_context_cap(descriptor["context_cap"])
    validate_device_id(descriptor["device_id"])
    validate_reference(descriptor["endpoint_reference"], "launch_descriptor.endpoint_reference")
    return descriptor


def startup_profile_hash(launch_descriptor: dict) -> str:
    return sha256_id(validate_launch_descriptor(launch_descriptor))


def _subject_id_axes(snapshot: dict) -> dict:
    """ML A1 fixes which axes identify a subject; the rest of the snapshot is context."""
    descriptor = snapshot["subject_descriptor"]
    return {
        "artifact_identity": canonical_artifact_identity(descriptor["artifact_identity"]),
        "artifact_quant": descriptor["quantization_build"],
        "runtime_image_digest": descriptor["runtime_image_digest"],
        "execution_mode": descriptor["execution_mode"],
        "parser_backend": {
            "parser": descriptor["expected_parser"],
            "backend": descriptor["expected_backend"],
        },
        "startup_profile_hash": snapshot["startup_profile_hash"],
        "device_id": snapshot["device_id"],
    }


def derived_api_identity(snapshot: dict) -> dict:
    """The v2 projection block, recomputed from the snapshot's own identity axes."""
    return {
        "rule": SERVED_MODEL_NAME_RULE,
        "served_model_name": derive_served_model_name(
            snapshot["subject_descriptor"], sha256_id(_subject_id_axes(snapshot))
        ),
    }


def validate_api_identity(snapshot: dict) -> dict:
    """Reproduced from source, not merely fingerprinted — a stale name cannot survive here."""
    block = _require_mapping(snapshot[API_IDENTITY_FIELD], API_IDENTITY_FIELD)
    missing = [name for name in API_IDENTITY_FIELDS if name not in block]
    _require(not missing, f"{API_IDENTITY_FIELD} missing required field(s): {', '.join(missing)}")
    _require(
        block["rule"] == SERVED_MODEL_NAME_RULE,
        f"{API_IDENTITY_FIELD}.rule must be {SERVED_MODEL_NAME_RULE!r}, got {block['rule']!r}",
    )
    try:
        expected = derived_api_identity(snapshot)["served_model_name"]
    except IdValidationError as exc:
        raise SubjectValidationError(f"{API_IDENTITY_FIELD}: {exc}") from exc
    _require(
        block["served_model_name"] == expected,
        f"{API_IDENTITY_FIELD}.served_model_name does not reproduce from the subject identity: "
        f"materialized {block['served_model_name']!r}, derived {expected!r}",
    )
    return block


def validate_snapshot(value: object) -> dict:
    snapshot = _require_mapping(value, "snapshot")
    version = snapshot.get("snapshot_schema_version")
    _require(
        _is_int(version) and version in SNAPSHOT_SCHEMA_VERSIONS,
        f"unsupported snapshot_schema_version: {version!r}",
    )
    missing = [name for name in SNAPSHOT_FIELDS if name not in snapshot]
    _require(not missing, f"snapshot missing required field(s): {', '.join(missing)}")

    _require(
        snapshot["snapshot_origin"] in SNAPSHOT_ORIGINS,
        f"snapshot_origin invalid: {snapshot['snapshot_origin']!r}",
    )
    _require(
        snapshot["profile_hash_authority"] in PROFILE_HASH_AUTHORITIES,
        f"profile_hash_authority invalid: {snapshot['profile_hash_authority']!r}",
    )
    _require(
        snapshot["qualification_eligible"] is False,
        "S1 snapshots are never qualification_eligible",
    )

    validate_subject_descriptor(snapshot["subject_descriptor"])
    validate_device_id(snapshot["device_id"])
    validate_api_identity(snapshot)
    validate_reference(snapshot["launch_reference"], "launch_reference")
    validate_reference(snapshot["endpoint_reference"], "endpoint_reference")
    validate_reference(snapshot["profile_reference"], "profile_reference")
    validate_context_cap(snapshot["context_cap"])
    for field in SNAPSHOT_URL_FIELDS:
        if snapshot.get(field):
            validate_endpoint_url(snapshot[field], field)
    validate_parameter_provenance(
        snapshot["evidence_provenance"],
        profile_hash_authority=snapshot["profile_hash_authority"],
    )

    freeze_watch = snapshot.get(FREEZE_WATCH_FIELD, False)
    _require(
        isinstance(freeze_watch, bool),
        f"{FREEZE_WATCH_FIELD} must be a bool, got {type(freeze_watch).__name__}",
    )
    if kv_budget_needs_freeze_watch(
        snapshot["evidence_provenance"],
        profile_hash_authority=snapshot["profile_hash_authority"],
    ):
        _require(
            freeze_watch,
            f"a vendor-harvested kv_budget above {KV_BUDGET_BLANKET_MAX} requires "
            f"{FREEZE_WATCH_FIELD}=true on the snapshot",
        )

    readiness = snapshot["readiness_budget"]
    _require(
        _is_int(readiness) and readiness > 0,
        f"readiness_budget must be a positive int (seconds), got {readiness!r}",
    )
    _require_mapping(snapshot["sampling_regime_defaults"], "sampling_regime_defaults")
    return snapshot


def load_snapshot_for_execution(value: object) -> dict:
    """Readable is not runnable: only a current-schema snapshot may address a live runtime."""
    snapshot = validate_snapshot(value)
    version = snapshot["snapshot_schema_version"]
    _require(
        version == SNAPSHOT_SCHEMA_VERSION,
        f"snapshot_schema_version {version!r} cannot be executed; a run requires version "
        f"{SNAPSHOT_SCHEMA_VERSION} — migrate the snapshot first",
    )
    return snapshot


def snapshot_subject_id(snapshot: dict) -> str:
    validate_snapshot(snapshot)
    return sha256_id(_subject_id_axes(snapshot))
