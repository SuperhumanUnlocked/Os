# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Profile Record v1"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "E3.LlmacContracts.ProfileV1"
# FilePath: "Gepetto/E3/llmac/contracts/profile_v1.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-26"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Profile Record v1: Technical Configuration with two parser axes, evidence-backed
#   decision map, tiered UMA/KV memory controls, closed validation expectations, readiness
#   policy and EC comparison. Carries two hashes — startup_profile_hash over the technical
#   config alone, profile_record_id over the whole record.
# Version: "0.1.0"
# DocID: "c3ce7be8d020aebb8258c9d3e5f173a1be15693bcd8f99742d5ad4568803306e"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.EvidenceV2", "E3.LlmacContracts.ParserConfigV1", "E3.LlmacContracts.ReadinessPolicyV1", "E3.LlmacContracts.Targets", "E3.LlmacContracts.Applicability", "E3.LlmacContracts.SubjectPrimitives", "E3.LlmacContracts.Vocabulary", "E3.Llmac.Identity", "E3.Llmac.RuntimeEvidence"]
# DependsOn: []
# ---

"""Two hashes with different jobs: `startup_profile_hash` covers only the technical config,
so rationale and evidence can change without moving deployment identity, while
`profile_record_id` covers the whole record.
"""

from __future__ import annotations

import copy
import re
from types import MappingProxyType

from Gepetto.E3.llmac.contracts import artifact_binding_v1 as ab
from Gepetto.E3.llmac.contracts import evidence_v2 as ev
from Gepetto.E3.llmac.contracts import parser_config_v1 as pc
from Gepetto.E3.llmac.contracts import readiness_policy_v1 as rp
from Gepetto.E3.llmac.contracts import targets
from Gepetto.E3.llmac.contracts.applicability import (
    AUTHORIZATION_CAPABLE,
    ApplicabilityError,
    classify_authorization,
    matches_device_class,
    validate_sha256_digest,
)
from Gepetto.E3.llmac.contracts.subject_primitives import (
    CONTEXT_CAP_MODEL_DEFAULT,
    KV_BUDGET_BLANKET_MAX,
    KV_BUDGET_PHYSICAL_MAX,
    PrimitiveValidationError,
    canonical_artifact_identity,
    validate_context_cap,
    validate_environment_names,
)
from Gepetto.E3.llmac.contracts.vocabulary import PLATFORMS, PROVENANCE_KINDS
from Gepetto.E3.llmac.identity import (
    SERVED_MODEL_NAME_RULE,
    CanonicalizationError,
    IdValidationError,
    canonical_bytes,
    sha256_id,
    validate_id,
)
from Gepetto.E3.llmac.ports.runtime_evidence import RUNTIME_FAMILIES


class ProfileContractError(ValueError):
    pass


PROFILE_SCHEMA_VERSION = 1
PROFILE_RECORD_ID_FIELD = "profile_record_id"
STARTUP_HASH_FIELD = "startup_profile_hash"
PROFILE_RECORD_RULE = "llmac-profile-record@v1"
STARTUP_PROFILE_HASH_RULE = "llmac-startup-profile@v1"

PROFILE_FIELDS = (
    "profile_schema_version",
    PROFILE_RECORD_ID_FIELD,
    "profile_scope",
    "technical_config",
    STARTUP_HASH_FIELD,
    "decision_map",
    "risk_controls",
    "validation_expectations",
    "readiness_policy",
)
SCOPE_FIELDS = ("artifact_identity", "quantization_build", "platform_class", "profile_variant")

TECHNICAL_CONFIG_FIELDS = (
    "hash_rule",
    "runtime",
    "execution_mode",
    "model_binding",
    "parser_config",
    "backend",
    "context_cap",
    "parallelism",
    "parameters",
    "environment",
    "mounts",
    "artifact_bindings",
    "generated_artifact_inputs",
    "resource_limits",
)

# Named for a pointed error; the exact field set would reject them anyway. Each is a thing
# EC cannot derive deterministically, so it may never enter the startup hash.
FORBIDDEN_TECHNICAL_CONFIG_FIELDS = (
    "command",
    "commands",
    "created_at",
    "device_descriptor",
    "device_id",
    "endpoint",
    "endpoint_reference",
    "host_path",
    "image_tag",
    "launch_command",
    "profile_state",
    "generated_artifact_refs",
    "renderer",
    "renderer_ref",
    "resolved_host_path",
    "runtime_image_tag",
    "served_model_name",
    "state",
    "timestamp",
)

RUNTIME_FIELDS = ("family", "image_digest", "launch_mode")
MODEL_BINDING_FIELDS = ("artifact_identity", "quantization_build", "binding_kind", "logical_reference")
PARALLELISM_FIELDS = ("tensor_parallel_size", "pipeline_parallel_size", "data_parallel_size")

PARAMETER_FIELDS = ("mode", "value")
MODE_EXPLICIT = "EXPLICIT"
MODE_RUNTIME_DEFAULT = "RUNTIME_DEFAULT"
PARAMETER_MODES = (MODE_EXPLICIT, MODE_RUNTIME_DEFAULT)

ENVIRONMENT_FIELDS = (
    "literal_rule",
    "literal_values",
    "binding_refs",
    "secret_refs",
    "deliberately_unset",
)
ENVIRONMENT_NAME_MAPS = ("literal_values", "binding_refs", "secret_refs")
ENVIRONMENT_RAW_FIELDS = ENVIRONMENT_NAME_MAPS + ("deliberately_unset",)

# Closed and field-specific, so a raw environment entry is admitted only where this rule
# names it. Anything with runtime meaning is a registered parameter instead; changing the
# table below is a new rule version, pinned by test.
LITERAL_ENVIRONMENT_RULE = "llmac-literal-environment@v1"
RAW_ENVIRONMENT_ADMISSION = MappingProxyType({
    "literal_values": ("HF_HUB_OFFLINE",),
    "binding_refs": ("HF_HOME",),
    "secret_refs": ("HF_TOKEN",),
    # A semantic variable left at its default is that parameter in RUNTIME_DEFAULT mode, so
    # nothing is admitted here; the field stays for a future purely operational name.
    "deliberately_unset": (),
})
MOUNT_FIELDS = ("source_binding_ref", "target", "mode")

DECISION_FIELDS = ("decision_kind", "evidence_record_ids", "derivation_record_ids", "rationale")
DECISION_KINDS = PROVENANCE_KINDS
CONTRACT_DEFAULT = "CONTRACT_DEFAULT"

RISK_CONTROL_FIELDS = ("uma_freeze_watch",)
FREEZE_WATCH_FIELDS = ("enabled", "monitored_target_key", "abort_policy_ref")

VALIDATION_EXPECTATION_FIELDS = (
    pc.REASONING_AXIS,
    pc.TOOL_CALL_AXIS,
    "backend",
    "quantization",
    "served_model_name_rule",
)
ACTIVATION_EXPECTATION_FIELDS = ("requested_value", "confirmation_mode", "evidence_record_ids")

CONFIRMATION_REQUIRED = "REQUIRED"
CONFIRMATION_KNOWN_UNOBSERVABLE = "KNOWN_UNOBSERVABLE"
CONFIRMATION_NOT_APPLICABLE = "NOT_APPLICABLE"
CONFIRMATION_MODES = (
    CONFIRMATION_KNOWN_UNOBSERVABLE,
    CONFIRMATION_NOT_APPLICABLE,
    CONFIRMATION_REQUIRED,
)

# An activation expectation is confirmed by evidence about that activation and nothing else:
# a reasoning observation may not vouch for the tool axis, nor either for the backend.
ACTIVATION_EVIDENCE_TARGETS = MappingProxyType({
    pc.REASONING_AXIS: "runtime.reasoning_parser_activation",
    pc.TOOL_CALL_AXIS: "runtime.tool_call_parser_activation",
    "backend": "runtime.backend_activation",
})

QUANTIZATION_EXPECTATION_FIELDS = ("expected_values", "match_mode")
MATCH_EXACT_SET = "EXACT_SET"
MATCH_CONTAINS_ALL = "CONTAINS_ALL"
MATCH_ANY = "ANY"
QUANTIZATION_MATCH_MODES = (MATCH_ANY, MATCH_CONTAINS_ALL, MATCH_EXACT_SET)
QUANTIZATION_MATCH_MODE_DEFAULT = MATCH_EXACT_SET

# Explicit, not derived from the FRACTION shape: a future non-memory fraction must not
# inherit UMA limits. Adding a memory budget here is a deliberate contract change.
MEMORY_FRACTION_TARGETS = (
    "sglang.mem_fraction_static",
    "trtllm.kv_cache_free_gpu_memory_fraction",
    "vllm.gpu_memory_utilization",
)

# The tier boundaries decide whether a value passes, needs evidence, or is refused, so they
# are immutable after import.
MEMORY_TIERS = MappingProxyType({
    "regular_max": KV_BUDGET_BLANKET_MAX,
    "elevated_max": KV_BUDGET_PHYSICAL_MAX,
})

MATCHES_DEPLOYED_BASELINE = "MATCHES_DEPLOYED_BASELINE"
DIFFERS_REVIEW_ELIGIBLE = "DIFFERS_REVIEW_ELIGIBLE"
NOT_COMPARABLE = "NOT_COMPARABLE"
STALE = "STALE"
COMPARISON_OUTCOMES = (
    DIFFERS_REVIEW_ELIGIBLE,
    MATCHES_DEPLOYED_BASELINE,
    NOT_COMPARABLE,
    STALE,
)

_TOKEN_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._+-]*\Z")
# Non-executable by construction: no whitespace, quotes, '=', or shell metacharacters.
_REFERENCE_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._:/-]*\Z")
# Hidden directories are ordinary container paths (/root/.cache); '.' and '..' themselves
# are rejected by the explicit segment check before this pattern is consulted.
_MOUNT_SEGMENT_RE = re.compile(r"\A[A-Za-z0-9._-]+\Z")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ProfileContractError(message)


def _assert_memory_targets_are_governable() -> None:
    """Import-time guard: every governed key must still be a registered free FRACTION knob."""
    for key in MEMORY_FRACTION_TARGETS:
        try:
            definition = targets.require_free_profile_parameter(key)
        except targets.TargetContractError as exc:
            raise ProfileContractError(f"memory target {key!r} is not a free profile parameter: {exc}") from exc
        if definition.value_contract != "FRACTION":
            raise ProfileContractError(
                f"memory target {key!r} must carry the FRACTION value contract, "
                f"got {definition.value_contract!r}"
            )


def _assert_raw_admission_is_coherent() -> None:
    """Import-time guard: the admission table may not readmit an owned variable, and may not
    admit one name in two fields — either would make ownership depend on lookup order."""
    for field in ENVIRONMENT_RAW_FIELDS:
        for name in RAW_ENVIRONMENT_ADMISSION[field]:
            owner = targets.environment_owner(name)
            if owner is not None:
                raise ProfileContractError(
                    f"{LITERAL_ENVIRONMENT_RULE} admits {name} as a raw entry in {field}, but "
                    f"registered parameter {owner!r} owns it"
                )
            claims = sorted(
                other for other in ENVIRONMENT_RAW_FIELDS if name in RAW_ENVIRONMENT_ADMISSION[other]
            )
            if len(claims) > 1:
                raise ProfileContractError(
                    f"{LITERAL_ENVIRONMENT_RULE} admits {name} in more than one field: "
                    f"{', '.join(claims)}"
                )


def _assert_activation_targets_are_evidence_only() -> None:
    """Import-time guard: an expectation may only be confirmed by an evidence-only behaviour
    observation, so a renamed or repurposed activation target must fail here, not silently."""
    for field, key in ACTIVATION_EVIDENCE_TARGETS.items():
        try:
            definition = targets.definition(key)
        except targets.TargetContractError as exc:
            raise ProfileContractError(
                f"activation target {key!r} for {field} is not registered: {exc}"
            ) from exc
        for attribute, expected in (
            ("kind", "BEHAVIOR"),
            ("profile_destination", "EVIDENCE_ONLY"),
            ("value_contract", "IDENTIFIER"),
        ):
            actual = getattr(definition, attribute)
            if actual != expected:
                raise ProfileContractError(
                    f"activation target {key!r} for {field} must carry {attribute} "
                    f"{expected!r}, got {actual!r}"
                )


_assert_memory_targets_are_governable()
_assert_raw_admission_is_coherent()
_assert_activation_targets_are_evidence_only()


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


def _require_reference(value: object, label: str) -> str:
    _require(
        isinstance(value, str) and bool(_REFERENCE_RE.fullmatch(value)),
        f"{label} must be a strict non-executable reference, got {value!r}",
    )
    return value  # type: ignore[return-value]


def _require_text(value: object, label: str) -> str:
    _require(
        isinstance(value, str) and bool(value.strip()),
        f"{label} must be a non-empty string, got {value!r}",
    )
    return value  # type: ignore[return-value]


def _require_positive_int(value: object, label: str) -> int:
    _require(
        isinstance(value, int) and not isinstance(value, bool) and value >= 1,
        f"{label} must be an int >= 1, got {value!r}",
    )
    return value  # type: ignore[return-value]


def _require_sorted_unique_ids(value: object, label: str) -> list:
    _require(isinstance(value, list), f"{label} must be a list, got {type(value).__name__}")
    for index, entry in enumerate(value):  # type: ignore[arg-type]
        try:
            validate_id(entry)
        except IdValidationError as exc:
            raise ProfileContractError(f"{label}[{index}] is not a record id: {entry!r} ({exc})") from exc
    _require(len(set(value)) == len(value), f"{label} must not repeat an id: {value!r}")  # type: ignore[arg-type]
    _require(list(value) == sorted(value), f"{label} must be sorted: {value!r}")  # type: ignore[arg-type]
    return value  # type: ignore[return-value]


def _require_canonical(value: object, label: str) -> object:
    try:
        canonical_bytes(value)
    except CanonicalizationError as exc:
        raise ProfileContractError(f"{label} is not canonicalizable: {exc}") from exc
    return value


def _require_canonical_mapping(value: object, label: str) -> dict:
    """Open by contract: interior belongs to a later slice, canonical form does not."""
    block = _require_mapping(value, label)
    _require_canonical(block, label)
    return block


def _canonical_artifact(value: object, label: str) -> str:
    try:
        canonical = canonical_artifact_identity(value)
    except PrimitiveValidationError as exc:
        raise ProfileContractError(f"{label} is not a valid artifact identity: {value!r} ({exc})") from exc
    _require(
        value == canonical,
        f"{label} must already be canonical: got {value!r}, canonical is {canonical!r}",
    )
    return canonical


def validate_profile_scope(value: object) -> dict:
    block = _require_mapping(value, "profile_scope")
    _require_exact_fields(block, SCOPE_FIELDS, "profile_scope")
    _canonical_artifact(block["artifact_identity"], "profile_scope.artifact_identity")
    _require_token(block["quantization_build"], "profile_scope.quantization_build")
    _require(
        block["platform_class"] in PLATFORMS,
        f"profile_scope.platform_class must be one of {PLATFORMS}, got {block['platform_class']!r}",
    )
    _require_token(block["profile_variant"], "profile_scope.profile_variant")
    return block


def _validate_runtime(value: object) -> dict:
    block = _require_mapping(value, "technical_config.runtime")
    _require_exact_fields(block, RUNTIME_FIELDS, "technical_config.runtime")
    _require(
        block["family"] in RUNTIME_FAMILIES,
        f"technical_config.runtime.family must be one of {RUNTIME_FAMILIES}, got {block['family']!r}",
    )
    try:
        validate_sha256_digest(block["image_digest"], "technical_config.runtime.image_digest")
    except ApplicabilityError as exc:
        raise ProfileContractError(str(exc)) from exc
    _require_token(block["launch_mode"], "technical_config.runtime.launch_mode")
    return block


def _validate_model_binding(value: object) -> dict:
    block = _require_mapping(value, "technical_config.model_binding")
    _require_exact_fields(block, MODEL_BINDING_FIELDS, "technical_config.model_binding")
    _canonical_artifact(block["artifact_identity"], "technical_config.model_binding.artifact_identity")
    _require_token(block["quantization_build"], "technical_config.model_binding.quantization_build")
    _require_token(block["binding_kind"], "technical_config.model_binding.binding_kind")
    _require_reference(block["logical_reference"], "technical_config.model_binding.logical_reference")
    return block


def _validate_parallelism(value: object) -> dict:
    block = _require_mapping(value, "technical_config.parallelism")
    _require_exact_fields(block, PARALLELISM_FIELDS, "technical_config.parallelism")
    for name in PARALLELISM_FIELDS:
        _require_positive_int(block[name], f"technical_config.parallelism.{name}")
    return block


def _validate_parameters(value: object, family: str) -> dict:
    block = _require_mapping(value, "technical_config.parameters")
    for key in sorted(block):
        label = f"technical_config.parameters[{key}]"
        try:
            definition = targets.require_free_profile_parameter(key)
        except targets.TargetContractError as exc:
            raise ProfileContractError(f"{label} is not a free profile parameter: {exc}") from exc
        _require(
            key.split(".", 1)[0] == family,
            f"{label} belongs to namespace {key.split('.', 1)[0]!r}, "
            f"but the runtime family is {family!r}",
        )
        entry = _require_mapping(block[key], label)
        unknown = sorted(set(entry) - set(PARAMETER_FIELDS))
        _require(not unknown, f"{label} has unknown field(s): {', '.join(unknown)}")
        _require("mode" in entry, f"{label} missing required field: mode")
        _require(
            entry["mode"] in PARAMETER_MODES,
            f"{label}.mode must be one of {PARAMETER_MODES}, got {entry['mode']!r}",
        )
        if entry["mode"] == MODE_EXPLICIT:
            _require("value" in entry, f"{label} with mode EXPLICIT requires a value")
            # One implementation of "does this value fit its target", shared with evidence.
            try:
                ev.validate_claim({"kind": "FACT", "value": entry["value"]}, definition.key)
            except ev.EvidenceContractError as exc:
                raise ProfileContractError(f"{label}.value does not match its target contract: {exc}") from exc
        else:
            _require(
                "value" not in entry,
                f"{label} with mode RUNTIME_DEFAULT must not carry a value",
            )
    return block


def _require_admitted_environment_name(name: str, field: str) -> None:
    """Ownership is checked first so a registered variable never reads as merely unknown."""
    owner = targets.environment_owner(name)
    _require(
        owner is None,
        f"technical_config.environment.{field} names {name}, which registered parameter "
        f"{owner!r} owns; a semantic environment value is stated as that parameter, never "
        f"as a raw entry ({LITERAL_ENVIRONMENT_RULE})",
    )
    admitted = RAW_ENVIRONMENT_ADMISSION[field]
    elsewhere = sorted(
        other for other in ENVIRONMENT_RAW_FIELDS if name in RAW_ENVIRONMENT_ADMISSION[other]
    )
    _require(
        name in admitted,
        f"technical_config.environment.{field} names {name}, an unknown raw environment name: "
        f"{LITERAL_ENVIRONMENT_RULE} admits only {', '.join(admitted) or '(nothing)'} there"
        + (f", and admits {name} only in {', '.join(elsewhere)}" if elsewhere else ""),
    )


def _validate_environment(value: object) -> dict:
    block = _require_mapping(value, "technical_config.environment")
    _require_exact_fields(block, ENVIRONMENT_FIELDS, "technical_config.environment")
    _require(
        block["literal_rule"] == LITERAL_ENVIRONMENT_RULE,
        f"technical_config.environment.literal_rule must be {LITERAL_ENVIRONMENT_RULE!r}, "
        f"got {block['literal_rule']!r}",
    )
    name_sets = {}
    for field in ENVIRONMENT_NAME_MAPS:
        mapping = _require_mapping(block[field], f"technical_config.environment.{field}")
        try:
            validate_environment_names(sorted(mapping))
        except PrimitiveValidationError as exc:
            raise ProfileContractError(f"technical_config.environment.{field} name is invalid: {exc}") from exc
        name_sets[field] = set(mapping)
        for name in sorted(mapping):
            _require_admitted_environment_name(name, field)
            label = f"technical_config.environment.{field}[{name}]"
            if field == "literal_values":
                _require(
                    isinstance(mapping[name], str),
                    f"{label} must be a string, got {type(mapping[name]).__name__}",
                )
            else:
                # References only. A secret value has no field to live in.
                _require_reference(mapping[name], label)

    unset = block["deliberately_unset"]
    _require(isinstance(unset, list), "technical_config.environment.deliberately_unset must be a list")
    try:
        validate_environment_names(unset)
    except PrimitiveValidationError as exc:
        raise ProfileContractError(f"technical_config.environment.deliberately_unset is invalid: {exc}") from exc
    _require(
        len(set(unset)) == len(unset),
        f"technical_config.environment.deliberately_unset must not repeat a name: {unset!r}",
    )
    for name in unset:
        _require_admitted_environment_name(name, "deliberately_unset")
    name_sets["deliberately_unset"] = set(unset)

    fields = sorted(name_sets)
    for index, left in enumerate(fields):
        for right in fields[index + 1:]:
            overlap = sorted(name_sets[left] & name_sets[right])
            _require(
                not overlap,
                f"technical_config.environment.{left} and .{right} share name(s): {', '.join(overlap)}",
            )
    return block


def validate_mount_target(value: object, label: str) -> str:
    _require_text(value, label)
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


def _mount_order(mount: dict) -> tuple:
    return (mount["target"], mount["source_binding_ref"], mount["mode"])


def _validate_mounts(value: object) -> list:
    _require(isinstance(value, list), "technical_config.mounts must be a list")
    keys = []
    for index, mount in enumerate(value):  # type: ignore[arg-type]
        label = f"technical_config.mounts[{index}]"
        block = _require_mapping(mount, label)
        _require_exact_fields(block, MOUNT_FIELDS, label)
        _require_reference(block["source_binding_ref"], f"{label}.source_binding_ref")
        validate_mount_target(block["target"], f"{label}.target")
        _require_token(block["mode"], f"{label}.mode")
        keys.append(_mount_order(block))
    _require(len(set(keys)) == len(keys), "technical_config.mounts must not repeat a mount")
    _require(keys == sorted(keys), "technical_config.mounts must be sorted")
    return value  # type: ignore[return-value]


def _validate_artifact_bindings(value: object, mounts: list) -> list:
    """A digested artifact and an ordinary mount are different claims about one path, so a
    container target may be governed by exactly one of them."""
    try:
        bindings = ab.validate_artifact_bindings(value, "technical_config.artifact_bindings")
    except ab.ArtifactBindingError as exc:
        raise ProfileContractError(str(exc)) from exc
    mounted = {mount["target"] for mount in mounts}
    for index, entry in enumerate(bindings):
        _require(
            entry["container_target"] not in mounted,
            f"technical_config.artifact_bindings[{index}].container_target "
            f"{entry['container_target']!r} is also an ordinary mount target; an immutable "
            f"artifact is pinned by digest, a mount is not, and one path cannot be both",
        )
    return bindings


def artifact_consumers(technical_config: dict) -> dict:
    """Every config site that names an artifact_ref, keyed by ref. The parser axes are the
    only consumers today; a new one registers here rather than silently orphaning bindings."""
    found: dict = {}
    parser_config = technical_config.get("parser_config") or {}
    for axis in pc.PARSER_AXES:
        ref = (parser_config.get(axis) or {}).get("plugin_artifact_ref")
        if ref is not None:
            found.setdefault(ref, []).append(f"parser_config.{axis}.plugin_artifact_ref")
    return found


def _bind_artifact_consumers(technical_config: dict, bindings: list) -> None:
    by_ref = ab.bindings_by_ref(bindings)
    consumers = artifact_consumers(technical_config)
    for ref in sorted(consumers):
        _require(
            ref in by_ref,
            f"technical_config.{consumers[ref][0]} names artifact {ref!r}, for which "
            f"technical_config.artifact_bindings carries no entry",
        )
    orphans = sorted(set(by_ref) - set(consumers))
    _require(
        not orphans,
        f"technical_config.artifact_bindings carries binding(s) no consumer names: "
        f"{', '.join(orphans)}",
    )


def _validate_generated_artifact_inputs(value: object, bindings: list) -> list:
    """A role is either something that already exists or something a renderer makes, never
    both — otherwise the same name means a pinned file here and pending bytes there."""
    try:
        inputs = ab.validate_generated_artifact_inputs(value, "technical_config.generated_artifact_inputs")
    except ab.ArtifactBindingError as exc:
        raise ProfileContractError(str(exc)) from exc
    bound_roles = {entry["artifact_role"] for entry in bindings}
    collisions = sorted(bound_roles & {entry["artifact_role"] for entry in inputs})
    _require(
        not collisions,
        f"technical_config.generated_artifact_inputs and .artifact_bindings share role(s): "
        f"{', '.join(collisions)}",
    )
    return inputs


def validate_technical_config(value: object) -> dict:
    """The exact closure. Anything EC cannot derive deterministically is refused by name."""
    block = _require_mapping(value, "technical_config")
    present = sorted(set(block) & set(FORBIDDEN_TECHNICAL_CONFIG_FIELDS))
    _require(
        not present,
        f"technical_config must not carry deployment-local field(s): {', '.join(present)}",
    )
    _require(
        pc.RETIRED_SINGULAR_FIELD not in block,
        f"technical_config: {pc.RETIRED_MESSAGE}",
    )
    _require_exact_fields(block, TECHNICAL_CONFIG_FIELDS, "technical_config")
    _require(
        block["hash_rule"] == STARTUP_PROFILE_HASH_RULE,
        f"technical_config.hash_rule must be {STARTUP_PROFILE_HASH_RULE!r}, got {block['hash_rule']!r}",
    )
    runtime = _validate_runtime(block["runtime"])
    _require_token(block["execution_mode"], "technical_config.execution_mode")
    _validate_model_binding(block["model_binding"])
    try:
        pc.validate_parser_config(block["parser_config"], "technical_config.parser_config")
    except pc.ParserConfigError as exc:
        raise ProfileContractError(str(exc)) from exc
    _require_token(block["backend"], "technical_config.backend")
    try:
        validate_context_cap(block["context_cap"])
    except PrimitiveValidationError as exc:
        raise ProfileContractError(f"technical_config.context_cap is invalid: {exc}") from exc
    _validate_parallelism(block["parallelism"])
    _validate_parameters(block["parameters"], runtime["family"])
    _validate_environment(block["environment"])
    mounts = _validate_mounts(block["mounts"])
    bindings = _validate_artifact_bindings(block["artifact_bindings"], mounts)
    _validate_generated_artifact_inputs(block["generated_artifact_inputs"], bindings)
    _bind_artifact_consumers(block, bindings)
    _require_canonical_mapping(block["resource_limits"], "technical_config.resource_limits")
    _require_canonical(block, "technical_config")
    return block


def startup_profile_hash(technical_config: dict) -> str:
    """Rule llmac-startup-profile@v1: the technical config and nothing else."""
    return sha256_id(technical_config)


def profile_content(profile: dict) -> dict:
    return {key: value for key, value in profile.items() if key != PROFILE_RECORD_ID_FIELD}


def compute_profile_record_id(profile: dict) -> str:
    """Rule llmac-profile-record@v1: everything except the id, rationale included."""
    return sha256_id(profile_content(profile))


def _resolve_config_path(technical_config: dict, path: str):
    """Returns (found, value). Parameter paths carry a dotted target key as one segment."""
    parameters = technical_config["parameters"]
    if path.startswith("parameters."):
        key = path[len("parameters."):]
        return (key in parameters), parameters.get(key)
    node: object = technical_config
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            return False, None
        node = node[part]
    return True, node


def _path_speaks_about_a_target(path: str) -> bool:
    """Parameter and first-class paths name a Target Definition; other config paths do not."""
    if path.startswith("parameters."):
        return True
    field = "technical_config." + path
    return any(targets.definition(key).first_class_field == field for key in targets.keys())


def _decision_supports(record: dict, path: str) -> bool:
    target_key = record.get("target_key")
    if target_key is None:
        return False
    if path.startswith("parameters."):
        return target_key == path[len("parameters."):]
    try:
        return targets.first_class_field(target_key) == "technical_config." + path
    except targets.TargetContractError:
        return False


_SUPPORT_REQUIREMENT = MappingProxyType({
    "GUIDANCE_FACT": "it needs a matching SOURCE_ASSERTION with observation_kind GUIDANCE_FACT",
    "EMPIRICAL_OBSERVATION": (
        "it needs a matching SOURCE_ASSERTION with observation_kind EMPIRICAL_OBSERVATION"
    ),
    "OPERATOR_OVERRIDE": (
        "it needs a matching SOURCE_ASSERTION with observation_kind OPERATOR_OVERRIDE "
        "declared by an OPERATOR authority"
    ),
    "DERIVED_CONSTRAINT": "it needs at least one matching DERIVED_ASSERTION",
    CONTRACT_DEFAULT: "it needs no references",
})


def _kind_is_supported(kind: str, evidence: list, derivation: list, records: dict) -> bool:
    """A decision kind must be backed by a record that actually asserts that kind."""
    if kind == "DERIVED_CONSTRAINT":
        return bool(derivation)
    for record_id in evidence:
        record = records[record_id]
        if record.get("observation_kind") != kind:
            continue
        if kind == "OPERATOR_OVERRIDE":
            if (record.get("authority") or {}).get("kind") != "OPERATOR":
                continue
        return True
    return False


def validate_decision_map(value: object, technical_config: dict, records: dict) -> dict:
    """Every key names a real config leaf, and every non-default decision is supported."""
    block = _require_mapping(value, "decision_map")
    for path in sorted(block):
        label = f"decision_map[{path}]"
        _require_text(path, "decision_map key")
        found, _ = _resolve_config_path(technical_config, path)
        _require(found, f"{label} does not name a technical_config path")

        entry = _require_mapping(block[path], label)
        _require_exact_fields(entry, DECISION_FIELDS, label)
        _require(
            entry["decision_kind"] in DECISION_KINDS,
            f"{label}.decision_kind must be one of {DECISION_KINDS}, got {entry['decision_kind']!r}",
        )
        evidence = _require_sorted_unique_ids(entry["evidence_record_ids"], f"{label}.evidence_record_ids")
        derivation = _require_sorted_unique_ids(entry["derivation_record_ids"], f"{label}.derivation_record_ids")
        _require_text(entry["rationale"], f"{label}.rationale")

        for record_id in evidence:
            record = records.get(record_id)
            _require(record is not None, f"{label}.evidence_record_ids references unknown record {record_id}")
            _require(
                record["record_kind"] == ev.SOURCE_ASSERTION,
                f"{label}.evidence_record_ids must reference SOURCE_ASSERTIONs; "
                f"{record_id} is a {record['record_kind']}",
            )
        for record_id in derivation:
            record = records.get(record_id)
            _require(record is not None, f"{label}.derivation_record_ids references unknown record {record_id}")
            _require(
                record["record_kind"] == ev.DERIVED_ASSERTION,
                f"{label}.derivation_record_ids must reference DERIVED_ASSERTIONs; "
                f"{record_id} is a {record['record_kind']}",
            )

        kind = entry["decision_kind"]
        referenced = evidence + derivation

        # A path with no Target Definition mapping cannot be supported by evidence at all,
        # so nothing but a bare CONTRACT_DEFAULT is honest there.
        if not _path_speaks_about_a_target(path):
            _require(
                kind == CONTRACT_DEFAULT and not referenced,
                f"{label} names a path with no Target Definition mapping, so only "
                f"CONTRACT_DEFAULT with empty id lists is valid; got {kind} with "
                f"{len(referenced)} reference(s)",
            )
            continue

        # Every reference must speak about this path: one matching record must not launder
        # unrelated ones into the decision.
        for record_id in referenced:
            _require(
                _decision_supports(records[record_id], path),
                f"{label} references {record_id}, whose target does not match this path",
            )
        for record_id in derivation:
            unresolved = sorted(
                set(records[record_id]["input_record_ids"]) - set(records)
            )
            _require(
                not unresolved,
                f"{label} references derivation {record_id} whose input(s) do not resolve: "
                f"{', '.join(unresolved)}",
            )

        if kind == CONTRACT_DEFAULT:
            continue
        _require(
            bool(referenced),
            f"{label}.decision_kind {kind} requires at least one referenced record",
        )
        _require(
            _kind_is_supported(kind, evidence, derivation, records),
            f"{label}.decision_kind {kind} is not supported by its references; "
            f"{_SUPPORT_REQUIREMENT[kind]}",
        )
    return block


def _validate_freeze_watch(value: object, technical_config: dict, elevated_key: object = None) -> dict:
    """Checked whenever present, not only when a value is elevated."""
    label = "risk_controls.uma_freeze_watch"
    block = _require_mapping(value, label)
    _require_exact_fields(block, FREEZE_WATCH_FIELDS, label)
    _require(
        block["enabled"] is True,
        f"{label}.enabled must be exactly true, got {block['enabled']!r}",
    )
    monitored = block["monitored_target_key"]
    _require(
        monitored in MEMORY_FRACTION_TARGETS,
        f"{label}.monitored_target_key must be one of {MEMORY_FRACTION_TARGETS}, got {monitored!r}",
    )
    entry = technical_config["parameters"].get(monitored)
    _require(
        isinstance(entry, dict) and entry.get("mode") == MODE_EXPLICIT,
        f"{label}.monitored_target_key {monitored!r} must name an EXPLICIT parameter of this "
        "technical_config; a watch cannot monitor a value the profile does not set",
    )
    if elevated_key is not None:
        _require(
            monitored == elevated_key,
            f"{label}.monitored_target_key must be {elevated_key!r}, got {monitored!r}",
        )
    _require_reference(block["abort_policy_ref"], f"{label}.abort_policy_ref")
    return block


def _qualifies_for_elevation(record: dict, target_key: str, fraction: float, platform_class: str) -> bool:
    """Source-backed recommendation, same-platform observation, or an operator override."""
    if record.get("record_kind") != ev.SOURCE_ASSERTION or record.get("status") != ev.STATUS_FOUND:
        return False
    if record.get("target_key") != target_key:
        return False
    claim = record.get("claim") or {}
    if claim.get("value") != fraction:
        return False
    # Reach and authorization capability are Applicability's rules; no selector token is
    # respelled here, so a vocabulary change there cannot silently stop matching.
    applicability = record["applicability"]
    try:
        if not matches_device_class(applicability, platform_class):
            return False
        if classify_authorization(applicability) != AUTHORIZATION_CAPABLE:
            return False
    except ApplicabilityError:
        return False
    if claim.get("kind") == "RECOMMENDATION":
        return True
    if record.get("observation_kind") == "EMPIRICAL_OBSERVATION":
        return True
    return (
        record.get("observation_kind") == "OPERATOR_OVERRIDE"
        and (record.get("authority") or {}).get("kind") == "OPERATOR"
    )


def validate_memory_controls(profile: dict, records: dict) -> dict:
    """Tiered UMA/KV gate over every registered memory-fraction parameter."""
    technical_config = profile["technical_config"]
    parameters = technical_config["parameters"]
    risk_controls = _require_mapping(profile["risk_controls"], "risk_controls")
    _require_exact_fields_optional(risk_controls, RISK_CONTROL_FIELDS, "risk_controls")

    elevated = []
    for key in MEMORY_FRACTION_TARGETS:
        entry = parameters.get(key)
        if not isinstance(entry, dict) or entry.get("mode") != MODE_EXPLICIT:
            continue
        fraction = entry["value"]
        _require(
            fraction <= MEMORY_TIERS["elevated_max"],
            f"technical_config.parameters[{key}].value {fraction} exceeds the physical maximum "
            f"{MEMORY_TIERS['elevated_max']}; refused unconditionally",
        )
        if fraction <= MEMORY_TIERS["regular_max"]:
            continue
        elevated.append((key, fraction))

    _require(
        len(elevated) <= 1,
        "risk_controls.uma_freeze_watch monitors one key, so at most one memory fraction may be "
        f"elevated; got {', '.join(key for key, _ in elevated)}",
    )
    watch = risk_controls.get("uma_freeze_watch")
    if watch is not None:
        _validate_freeze_watch(watch, technical_config, elevated[0][0] if elevated else None)
    if not elevated:
        return risk_controls

    key, fraction = elevated[0]
    _require(
        watch is not None,
        f"technical_config.parameters[{key}].value {fraction} is above {KV_BUDGET_BLANKET_MAX} "
        "and requires risk_controls.uma_freeze_watch",
    )

    entry = profile["decision_map"].get("parameters." + key)
    referenced = list((entry or {}).get("evidence_record_ids", ()))
    qualifying = [
        record_id
        for record_id in referenced
        if _qualifies_for_elevation(records[record_id], key, fraction, profile["profile_scope"]["platform_class"])
    ]
    _require(
        bool(qualifying),
        f"technical_config.parameters[{key}].value {fraction} is above {KV_BUDGET_BLANKET_MAX} "
        "and no referenced evidence qualifies: it must be a FOUND SOURCE_ASSERTION on the same "
        "target and value, same platform class, with a named runtime version, and be a "
        "RECOMMENDATION, a same-platform EMPIRICAL_OBSERVATION, or an OPERATOR_OVERRIDE by an "
        "OPERATOR authority",
    )
    return risk_controls


def _require_exact_fields_optional(block: dict, fields: tuple, label: str) -> None:
    unknown = sorted(set(block) - set(fields))
    _require(not unknown, f"{label} has unknown field(s): {', '.join(unknown)}")


def requested_activation_value(field: str, technical_config: dict) -> object:
    """What the configuration asks for on this axis; None when a parser axis is DISABLED."""
    if field in pc.PARSER_AXES:
        return pc.active_parser_id(technical_config["parser_config"][field])
    return technical_config[field]


def _bind_requested_value(block: dict, field: str, label: str, technical_config: dict) -> None:
    # Every mode, unobservable included: what a start requests and what it expects to have
    # requested are the same fact, and an unobservable expectation is not licence to differ.
    configured = requested_activation_value(field, technical_config)
    if configured is None:
        source = f"technical_config.parser_config.{field}"
        _require(
            block["requested_value"] is None,
            f"{label}.requested_value must be null because {source}.mode is "
            f"{pc.MODE_DISABLED}, got {block['requested_value']!r}",
        )
        _require(
            block["confirmation_mode"] == CONFIRMATION_NOT_APPLICABLE,
            f"{label}.confirmation_mode must be {CONFIRMATION_NOT_APPLICABLE} because "
            f"{source}.mode is {pc.MODE_DISABLED}; a disabled axis activates nothing to "
            f"confirm, got {block['confirmation_mode']!r}",
        )
        return
    _require_token(block["requested_value"], f"{label}.requested_value")
    _require(
        block["requested_value"] == configured,
        f"{label}.requested_value must equal the configured value: expectation states "
        f"{block['requested_value']!r}, configuration states {configured!r}",
    )


def _validate_activation_expectation(
    value: object, field: str, records: dict, technical_config: dict
) -> dict:
    label = f"validation_expectations.{field}"
    block = _require_mapping(value, label)
    _require_exact_fields(block, ACTIVATION_EXPECTATION_FIELDS, label)
    _require(
        block["confirmation_mode"] in CONFIRMATION_MODES,
        f"{label}.confirmation_mode must be one of {CONFIRMATION_MODES}, "
        f"got {block['confirmation_mode']!r}",
    )
    _bind_requested_value(block, field, label, technical_config)

    expected_target = ACTIVATION_EVIDENCE_TARGETS[field]
    ids = _require_sorted_unique_ids(block["evidence_record_ids"], f"{label}.evidence_record_ids")
    for record_id in ids:
        record = records.get(record_id)
        _require(record is not None, f"{label}.evidence_record_ids references unknown record {record_id}")
        # Exact successor only. The broad legacy target reaches a split axis solely through a
        # Derived Assertion that names the axis and cites the legacy record as its input.
        _require(
            record.get("target_key") == expected_target,
            f"{label}.evidence_record_ids must reference {expected_target} records; "
            f"{record_id} targets {record.get('target_key')!r}",
        )
        if record["record_kind"] == ev.DERIVED_ASSERTION:
            unresolved = sorted(set(record["input_record_ids"]) - set(records))
            _require(
                not unresolved,
                f"{label} references derivation {record_id} whose input(s) do not resolve: "
                f"{', '.join(unresolved)}",
            )
    return block


def _validate_quantization_expectation(value: object) -> dict:
    label = "validation_expectations.quantization"
    block = _require_mapping(value, label)
    _require_exact_fields(block, QUANTIZATION_EXPECTATION_FIELDS, label)
    values = block["expected_values"]
    _require(isinstance(values, list), f"{label}.expected_values must be a list, got {type(values).__name__}")
    _require(bool(values), f"{label}.expected_values must not be empty")
    for index, entry in enumerate(values):
        _require_token(entry, f"{label}.expected_values[{index}]")
    _require(len(set(values)) == len(values), f"{label}.expected_values must not repeat a value: {values!r}")
    _require(values == sorted(values), f"{label}.expected_values must be sorted: {values!r}")
    _require(
        block["match_mode"] in QUANTIZATION_MATCH_MODES,
        f"{label}.match_mode must be one of {QUANTIZATION_MATCH_MODES}, got {block['match_mode']!r}",
    )
    return block


def validate_validation_expectations(value: object, records: dict, technical_config: dict) -> dict:
    """Closed: what a start must observe, and what it may honestly never observe."""
    block = _require_mapping(value, "validation_expectations")
    _require_exact_fields(block, VALIDATION_EXPECTATION_FIELDS, "validation_expectations")
    for field in ACTIVATION_EVIDENCE_TARGETS:
        _validate_activation_expectation(block[field], field, records, technical_config)
    _validate_quantization_expectation(block["quantization"])
    _require(
        block["served_model_name_rule"] == SERVED_MODEL_NAME_RULE,
        f"validation_expectations.served_model_name_rule must be {SERVED_MODEL_NAME_RULE!r}, "
        f"got {block['served_model_name_rule']!r}",
    )
    return block


def quantization_expectation(expected_values, match_mode: str = QUANTIZATION_MATCH_MODE_DEFAULT) -> dict:
    """Authoring helper: the default is EXACT_SET, a serialized record always states a mode."""
    return {"expected_values": sorted(expected_values), "match_mode": match_mode}


def confirms(expectation: dict, observed_value: object) -> bool:
    """Only REQUIRED can confirm — an unobservable expectation has nothing to compare against."""
    return (
        expectation["confirmation_mode"] == CONFIRMATION_REQUIRED
        and observed_value == expectation["requested_value"]
    )


def quantization_matches(expectation: dict, observed_values: object) -> bool:
    """Pure set comparison over copies; neither the expectation nor the observation is touched."""
    if not isinstance(observed_values, (list, tuple)):
        return False
    expected = set(expectation["expected_values"])
    observed = set(observed_values)
    mode = expectation["match_mode"]
    if mode == MATCH_EXACT_SET:
        return observed == expected
    if mode == MATCH_CONTAINS_ALL:
        return expected <= observed
    if mode == MATCH_ANY:
        return bool(expected & observed)
    raise ProfileContractError(
        f"quantization match_mode {mode!r} is not evaluable; modes are {QUANTIZATION_MATCH_MODES}"
    )


def validate_profile(profile: object, records: object = ()) -> dict:
    """Structural validation of one Profile Record. Raises on the first breach."""
    block = _require_mapping(profile, "profile")
    _require_exact_fields(block, PROFILE_FIELDS, "profile")
    _require(
        type(block["profile_schema_version"]) is int
        and block["profile_schema_version"] == PROFILE_SCHEMA_VERSION,
        f"unsupported profile_schema_version: {block['profile_schema_version']!r}",
    )
    scope = validate_profile_scope(block["profile_scope"])
    technical_config = validate_technical_config(block["technical_config"])

    binding = technical_config["model_binding"]
    _require(
        binding["artifact_identity"] == scope["artifact_identity"],
        "technical_config.model_binding.artifact_identity must equal profile_scope.artifact_identity",
    )
    _require(
        binding["quantization_build"] == scope["quantization_build"],
        "technical_config.model_binding.quantization_build must equal profile_scope.quantization_build",
    )

    computed_hash = startup_profile_hash(technical_config)
    _require(
        block[STARTUP_HASH_FIELD] == computed_hash,
        f"{STARTUP_HASH_FIELD} does not reproduce from technical_config: "
        f"stated {block[STARTUP_HASH_FIELD]!r}, computed {computed_hash!r}",
    )

    by_id: dict[str, dict] = {}
    _require(isinstance(records, (list, tuple)), f"records must be a list, got {type(records).__name__}")
    for index, record in enumerate(records):  # type: ignore[arg-type]
        try:
            validated = ev.validate_record(record)
        except ev.EvidenceContractError as exc:
            raise ProfileContractError(f"records[{index}] is not a valid Evidence v2 record: {exc}") from exc
        _require(
            validated["record_id"] not in by_id,
            f"records supplies duplicate record_id {validated['record_id']}",
        )
        by_id[validated["record_id"]] = validated

    validate_decision_map(block["decision_map"], technical_config, by_id)
    validate_memory_controls(block, by_id)
    validate_validation_expectations(block["validation_expectations"], by_id, technical_config)
    try:
        rp.validate_readiness_policy(block["readiness_policy"])
    except rp.ReadinessPolicyError as exc:
        raise ProfileContractError(str(exc)) from exc

    stated = block[PROFILE_RECORD_ID_FIELD]
    try:
        validate_id(stated)
    except IdValidationError as exc:
        raise ProfileContractError(f"{PROFILE_RECORD_ID_FIELD} is invalid: {exc}") from exc
    computed = compute_profile_record_id(block)
    _require(
        stated == computed,
        f"{PROFILE_RECORD_ID_FIELD} does not reproduce from the record content: "
        f"stated {stated!r}, computed {computed!r}",
    )
    return block


def deployment_projection(profile: dict) -> dict:
    """A deep copy, so a consumer cannot reach back into the profile through the projection."""
    return copy.deepcopy(profile["technical_config"])


def compare_with_deployed(
    profile: dict,
    *,
    deployed_projection: object,
    deployed_hash: object,
    deployed_rule: object = STARTUP_PROFILE_HASH_RULE,
) -> str:
    """E3 and EC compare rule id, canonical projection and digest — in that order."""
    # Both sides must be valid comparable configurations before any digest is trusted.
    try:
        local = validate_technical_config(deployment_projection(profile))
    except ProfileContractError:
        return NOT_COMPARABLE
    if profile.get(STARTUP_HASH_FIELD) != startup_profile_hash(local):
        return NOT_COMPARABLE
    if deployed_rule != local["hash_rule"]:
        return NOT_COMPARABLE
    if not isinstance(deployed_projection, dict):
        return NOT_COMPARABLE
    if deployed_projection.get("hash_rule") != local["hash_rule"]:
        return NOT_COMPARABLE
    try:
        deployed = validate_technical_config(copy.deepcopy(deployed_projection))
    except ProfileContractError:
        return NOT_COMPARABLE
    if sha256_id(deployed) != deployed_hash:
        return STALE
    if deployed == local and deployed_hash == profile[STARTUP_HASH_FIELD]:
        return MATCHES_DEPLOYED_BASELINE
    return DIFFERS_REVIEW_ELIGIBLE
