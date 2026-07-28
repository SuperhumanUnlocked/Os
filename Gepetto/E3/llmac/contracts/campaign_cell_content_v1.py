# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Campaign Cell Content v1"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "E3.LlmacContracts.CampaignCellContentV1"
# FilePath: "Gepetto/E3/llmac/contracts/campaign_cell_content_v1.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-27"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   What a Campaign Cell binds itself to: six-component Profile Input certified through an
#   ephemeral AP-3 Profile Record, evidence-bound confounders, one-path retry options, and
#   the manifest/reach closure that follows every Derived Assertion to its transitive inputs.
# Version: "0.1.0"
# DocID: "9359b6432d5c12d4f5a9c01b6f880faedc7bd128033837cab442bbb2c053fbb9"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.EvidenceV2", "E3.LlmacContracts.ManifestV2", "E3.LlmacContracts.ProfileV1", "E3.LlmacContracts.Targets", "E3.LlmacContracts.Vocabulary", "E3.Llmac.Identity"]
# DependsOn: []
# ---

"""Content is only this cell's content if it reaches this cell's Runtime Target. Every
binding is resolved against one supplied Evidence corpus and its SEALED manifests, and a
derivation is followed to its roots: manifesting a conclusion says nothing about its inputs.
AP-3 still owns record kinds, decision support and what a derivation rule means.
"""

from __future__ import annotations

import copy

from Gepetto.E3.llmac.contracts import evidence_v2 as ev
from Gepetto.E3.llmac.contracts import manifest_v2 as mf
from Gepetto.E3.llmac.contracts import profile_v1 as pf
from Gepetto.E3.llmac.contracts import targets
from Gepetto.E3.llmac.contracts.vocabulary import PLATFORMS
from Gepetto.E3.llmac.identity import CanonicalizationError, IdValidationError, canonical_bytes, validate_id


class CampaignCellContentError(ValueError):
    pass


# The six AP-3 Profile Record components a cell may carry. Identity and hashes are derived
# on the fly, never serialized: a cell states the inputs, the Profile Record states itself.
PROFILE_INPUT_FIELDS = (
    "profile_scope",
    "technical_config",
    "decision_map",
    "risk_controls",
    "validation_expectations",
    "readiness_policy",
)
FORBIDDEN_PROFILE_INPUT_FIELDS = (
    "created_at",
    "generated_artifact_refs",
    "profile_record_id",
    "profile_schema_version",
    "profile_state",
    "resolved_launch_ref",
    "startup_profile_hash",
    "state",
    "status",
    "updated_at",
)

# Where an evidence binding may appear anywhere inside a Profile Input.
PROFILE_INPUT_EVIDENCE_KEYS = ("derivation_record_ids", "evidence_record_ids")

CONFOUNDER_FIELDS = ("description", "evidence_record_ids")
RETRY_OPTION_FIELDS = ("load_bearing_change", "evidence_record_ids", "rationale")
# A retry option is pre-harvested material. Anything that only exists once a hypothesis is
# authored or attempted would make the option set carry lifecycle state.
FORBIDDEN_RETRY_OPTION_FIELDS = (
    "attempt_id",
    "authorized_at",
    "hypothesis_id",
    "ordinal",
    "startup_profile_hash",
)

# Identity axes a retry option may never move: a different artifact, quantization build,
# runtime family or image is a different cell, not a retry of this one.
RETRY_FROZEN_PATHS = (
    "model_binding.artifact_identity",
    "model_binding.quantization_build",
    "runtime.family",
    "runtime.image_digest",
)
PARAMETER_PATH_PREFIX = "parameters."


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise CampaignCellContentError(message)


def _require_mapping(value: object, label: str) -> dict:
    _require(isinstance(value, dict), f"{label} must be a mapping, got {type(value).__name__}")
    return value  # type: ignore[return-value]


def _require_exact_fields(block: dict, fields: tuple, label: str) -> None:
    unknown = sorted(set(block) - set(fields))
    _require(not unknown, f"{label} has unknown field(s): {', '.join(unknown)}")
    missing = [name for name in fields if name not in block]
    _require(not missing, f"{label} missing required field(s): {', '.join(missing)}")


def _reject_forbidden(block: dict, forbidden: tuple, label: str, because: str) -> None:
    present = sorted(set(block) & set(forbidden))
    _require(not present, f"{label} must not carry {because}: {', '.join(present)}")


def _require_text(value: object, label: str) -> str:
    _require(
        isinstance(value, str) and bool(value.strip()),
        f"{label} must be a non-empty string, got {value!r}",
    )
    return value  # type: ignore[return-value]


def _require_canonical(value: object, label: str) -> object:
    try:
        canonical_bytes(value)
    except CanonicalizationError as exc:
        raise CampaignCellContentError(f"{label} is not canonicalizable: {exc}") from exc
    return value


def _require_sorted_unique_ids(value: object, label: str, *, allow_empty: bool = True) -> list:
    _require(isinstance(value, list), f"{label} must be a list, got {type(value).__name__}")
    if not allow_empty:
        _require(bool(value), f"{label} must not be empty")
    for index, entry in enumerate(value):  # type: ignore[arg-type]
        try:
            validate_id(entry)
        except IdValidationError as exc:
            raise CampaignCellContentError(f"{label}[{index}] must be a bare sha256 id: {exc}") from exc
    _require(len(set(value)) == len(value), f"{label} must not repeat an id: {value!r}")  # type: ignore[arg-type]
    _require(list(value) == sorted(value), f"{label} must be sorted: {value!r}")  # type: ignore[arg-type]
    return value  # type: ignore[return-value]


def _require_sorted_unique_canonical(value: object, label: str) -> list:
    """Order carries no meaning here, so canonical form is what sorts and deduplicates."""
    keys = [canonical_bytes(entry).decode("utf-8") for entry in value]  # type: ignore[arg-type]
    _require(len(set(keys)) == len(keys), f"{label} must not repeat an entry: {value!r}")
    _require(keys == sorted(keys), f"{label} must be sorted by canonical form: {value!r}")
    return value  # type: ignore[return-value]


# ----------------------------------------------------------------- evidence corpus
def index_evidence(evidence_records: object) -> dict:
    _require(
        isinstance(evidence_records, (list, tuple)),
        f"evidence_records must be a list, got {type(evidence_records).__name__}",
    )
    supplied: dict[str, dict] = {}
    for record in evidence_records:  # type: ignore[union-attr]
        try:
            validated = ev.validate_record(record)
        except ev.EvidenceContractError as exc:
            raise CampaignCellContentError(f"evidence_records holds an invalid record: {exc}") from exc
        record_id = validated[ev.RECORD_ID_FIELD]
        _require(
            record_id not in supplied, f"evidence_records supplies duplicate record_id {record_id}"
        )
        supplied[record_id] = validated
    return supplied


def manifested_record_ids(manifests: object) -> set:
    """Only a SEALED manifest can vouch for a record a cell binds itself to."""
    _require(
        isinstance(manifests, (list, tuple)),
        f"manifests must be a list, got {type(manifests).__name__}",
    )
    covered: set = set()
    for manifest in manifests:  # type: ignore[union-attr]
        try:
            validated = mf.validate_manifest(manifest)
        except mf.ManifestContractError as exc:
            raise CampaignCellContentError(f"manifests holds an invalid manifest: {exc}") from exc
        _require(
            validated["manifest_state"] == mf.STATE_SEALED,
            f"manifest {validated[mf.DIGEST_FIELD]} is {validated['manifest_state']}; only a "
            f"{mf.STATE_SEALED} manifest may vouch for evidence",
        )
        covered |= set(validated["record_ids"])
    return covered


def _require_bound_evidence(
    record_ids, label: str, runtime_target: dict, evidence: dict, covered: set, platform_class: str
) -> None:
    """Resolvable, manifested, and actually about this cell's Runtime Target."""
    for record_id in record_ids:
        _require(
            record_id in evidence,
            f"{label} names {record_id}, which was not supplied as an Evidence Record",
        )
        _require(
            record_id in covered,
            f"{label} names {record_id}, which no supplied SEALED manifest carries",
        )
        _require(
            mf.applicability_covers_target(
                evidence[record_id]["applicability"], runtime_target, platform_class
            ),
            f"{label} names {record_id}, whose applicability does not reach runtime_target "
            f"{runtime_target['runtime_family']} {runtime_target['runtime_version']} on "
            f"{platform_class}",
        )


def bind_evidence(
    record_ids, label: str, runtime_target: dict, evidence: dict, covered: set, platform_class: str
) -> list:
    """The one binding path every carried structure goes through.

    Direct checks first, then the derivation closure: a structure that names a conclusion
    has named everything the conclusion rests on, whichever slot it sits in.
    """
    _require_bound_evidence(record_ids, label, runtime_target, evidence, covered, platform_class)
    return close_derivation_lineage(
        record_ids, label, runtime_target, evidence, covered, platform_class
    )


def close_derivation_lineage(
    record_ids, label: str, runtime_target: dict, evidence: dict, covered: set, platform_class: str
) -> list:
    """Follow every Derived Assertion to its roots.

    Manifesting a conclusion says nothing about what it was derived from, so an input that
    no manifest carries would let unvouched evidence enter through a derivation. What the
    rule means stays AP-3's question; this only closes the lineage.
    """
    pending = [
        record_id
        for record_id in record_ids
        if evidence[record_id]["record_kind"] == ev.DERIVED_ASSERTION
    ]
    visited = set(pending)
    reached: set = set()
    while pending:
        derived = pending.pop()
        for input_id in evidence[derived]["input_record_ids"]:
            _require_bound_evidence(
                [input_id],
                f"{label} derivation input of {derived}",
                runtime_target,
                evidence,
                covered,
                platform_class,
            )
            reached.add(input_id)
            if input_id in visited:
                continue
            visited.add(input_id)
            if evidence[input_id]["record_kind"] == ev.DERIVED_ASSERTION:
                pending.append(input_id)
    return sorted(reached)


# ----------------------------------------------------------------- profile input
def profile_input_evidence_ids(block: dict) -> list:
    """Every evidence id the input names, wherever a binding sits inside it."""
    found: set = set()

    def walk(node) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key in PROFILE_INPUT_EVIDENCE_KEYS and isinstance(value, list):
                    found.update(entry for entry in value if isinstance(entry, str))
                else:
                    walk(value)
        elif isinstance(node, list):
            for entry in node:
                walk(entry)

    walk(block)
    return sorted(found)


def validate_profile_input(value: object, label: str = "profile_input") -> object:
    """Shape only. Whether it is AP-3-expressible is settled by AP-3 during certification,
    which needs the evidence corpus a bare structural pass does not have."""
    if value is None:
        return None
    block = _require_mapping(value, label)
    _reject_forbidden(
        block, FORBIDDEN_PROFILE_INPUT_FIELDS, label, "Profile Record identity or state field(s)"
    )
    _require_exact_fields(block, PROFILE_INPUT_FIELDS, label)
    _require_canonical(block, label)
    return block


def ephemeral_profile(block: dict) -> dict:
    """The AP-3 Profile Record this input would become. Built to be validated and dropped:
    a cell states preparation inputs, and only the Profile Record states its own identity."""
    record = {"profile_schema_version": pf.PROFILE_SCHEMA_VERSION}
    record.update({name: block[name] for name in PROFILE_INPUT_FIELDS})
    record[pf.STARTUP_HASH_FIELD] = pf.startup_profile_hash(record["technical_config"])
    record[pf.PROFILE_RECORD_ID_FIELD] = pf.compute_profile_record_id(record)
    return record


def _certify_profile_input(
    profile_input: dict,
    cell_axes: dict,
    evidence_records,
    evidence: dict,
    covered: set,
    platform_class: str,
) -> dict:
    """AP-3 decides whether the input is expressible; this only binds it to the cell."""
    try:
        certified = pf.validate_profile(ephemeral_profile(profile_input), records=evidence_records)
    except pf.ProfileContractError as exc:
        raise CampaignCellContentError(f"profile_input is not AP-3-expressible: {exc}") from exc

    runtime_target = cell_axes["runtime_target"]
    bind_evidence(
        profile_input_evidence_ids(profile_input),
        "profile_input evidence",
        runtime_target,
        evidence,
        covered,
        platform_class,
    )

    scope = certified["profile_scope"]
    _require(
        scope["artifact_identity"] == cell_axes["artifact_identity"],
        f"profile_input.profile_scope.artifact_identity {scope['artifact_identity']!r} does not "
        f"match the cell {cell_axes['artifact_identity']!r}",
    )
    _require(
        scope["profile_variant"] == cell_axes["profile_variant"],
        f"profile_input.profile_scope.profile_variant {scope['profile_variant']!r} does not "
        f"match the cell {cell_axes['profile_variant']!r}",
    )
    _require(
        scope["platform_class"] == platform_class,
        f"profile_input.profile_scope.platform_class {scope['platform_class']!r} does not "
        f"match the bound platform {platform_class!r}",
    )
    runtime = certified["technical_config"]["runtime"]
    _require(
        runtime["family"] == runtime_target["runtime_family"],
        f"profile_input.technical_config.runtime.family {runtime['family']!r} does not match "
        f"runtime_target {runtime_target['runtime_family']!r}",
    )
    _require(
        runtime["image_digest"] == runtime_target["image_digest"],
        f"profile_input.technical_config.runtime.image_digest {runtime['image_digest']!r} does "
        f"not match runtime_target {runtime_target['image_digest']!r}",
    )
    return certified


# ----------------------------------------------------------------- confounders
def validate_known_confounders(value: object, label: str = "known_confounders") -> list:
    """Recorded before the visit, bound to the records that show them."""
    _require(isinstance(value, list), f"{label} must be a list, got {type(value).__name__}")
    for index, entry in enumerate(value):  # type: ignore[arg-type]
        block = _require_mapping(entry, f"{label}[{index}]")
        _require_exact_fields(block, CONFOUNDER_FIELDS, f"{label}[{index}]")
        _require_text(block["description"], f"{label}[{index}].description")
        _require_sorted_unique_ids(
            block["evidence_record_ids"], f"{label}[{index}].evidence_record_ids", allow_empty=False
        )
    return _require_sorted_unique_canonical(value, label)


# ----------------------------------------------------------------- retry options
def validate_retry_option_set(value: object, label: str = "retry_option_set") -> list:
    """Pre-harvested options only; selecting one is a later hypothesis, not a field here."""
    _require(isinstance(value, list), f"{label} must be a list, got {type(value).__name__}")
    for index, entry in enumerate(value):  # type: ignore[arg-type]
        item = f"{label}[{index}]"
        block = _require_mapping(entry, item)
        _reject_forbidden(
            block, FORBIDDEN_RETRY_OPTION_FIELDS, item, "hypothesis or attempt field(s)"
        )
        _require_exact_fields(block, RETRY_OPTION_FIELDS, item)
        _require_mapping(block["load_bearing_change"], f"{item}.load_bearing_change")
        _require_canonical(block["load_bearing_change"], f"{item}.load_bearing_change")
        _require(
            len(block["load_bearing_change"]) == 1,
            f"{item}.load_bearing_change must name exactly one technical_config path, got "
            f"{sorted(block['load_bearing_change'])}",
        )
        _require_sorted_unique_ids(
            block["evidence_record_ids"], f"{item}.evidence_record_ids", allow_empty=False
        )
        _require_text(block["rationale"], f"{item}.rationale")
    return _require_sorted_unique_canonical(value, label)


def resolve_config_path(technical_config: dict, path: str):
    """(found, value). Mirrors the AP-3 path grammar: a parameter key is one segment."""
    if path.startswith(PARAMETER_PATH_PREFIX):
        key = path[len(PARAMETER_PATH_PREFIX):]
        parameters = technical_config["parameters"]
        return key in parameters, parameters.get(key)
    node: object = technical_config
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            return False, None
        node = node[part]
    return True, node


def _apply_change(technical_config: dict, path: str, value) -> dict:
    """Deep copy first: a retry option describes a change, it never performs one."""
    updated = copy.deepcopy(technical_config)
    if path.startswith(PARAMETER_PATH_PREFIX):
        updated["parameters"][path[len(PARAMETER_PATH_PREFIX):]] = copy.deepcopy(value)
        return updated
    parts = path.split(".")
    node = updated
    for part in parts[:-1]:
        node = node[part]
    node[parts[-1]] = copy.deepcopy(value)
    return updated


def evidence_targets_path(record: dict, path: str) -> bool:
    """Support is read through the Target Definition registry, never from prose."""
    target_key = record.get("target_key")
    if target_key is None:
        return False
    if path.startswith(PARAMETER_PATH_PREFIX):
        return target_key == path[len(PARAMETER_PATH_PREFIX):]
    try:
        return targets.first_class_field(target_key) == "technical_config." + path
    except targets.TargetContractError:
        return False


def _certify_retry_option(
    option: dict,
    item: str,
    base: dict,
    runtime_target: dict,
    evidence: dict,
    covered: set,
    platform_class: str,
) -> None:
    change = option["load_bearing_change"]
    path = next(iter(change))
    _require_text(path, f"{item}.load_bearing_change key")
    found, current = resolve_config_path(base, path)
    _require(
        found,
        f"{item}.load_bearing_change names {path!r}, which is not a path in the cell's "
        "profile_input technical_config",
    )

    updated = _apply_change(base, path, change[path])
    try:
        pf.validate_technical_config(updated)
    except pf.ProfileContractError as exc:
        raise CampaignCellContentError(
            f"{item}.load_bearing_change does not produce a valid technical_config: {exc}"
        ) from exc
    _require(
        updated != base,
        f"{item}.load_bearing_change leaves {path!r} at its current value {current!r}",
    )
    for frozen in RETRY_FROZEN_PATHS:
        _require(
            resolve_config_path(updated, frozen)[1] == resolve_config_path(base, frozen)[1],
            f"{item}.load_bearing_change moves {frozen}, which is a cell identity axis, not a "
            "retry option",
        )

    bind_evidence(
        option["evidence_record_ids"],
        f"{item}.evidence_record_ids",
        runtime_target,
        evidence,
        covered,
        platform_class,
    )
    unsupported = sorted(
        record_id
        for record_id in option["evidence_record_ids"]
        if not evidence_targets_path(evidence[record_id], path)
    )
    _require(
        not unsupported,
        f"{item}.evidence_record_ids names record(s) that do not target {path!r} through the "
        f"Target Definition registry: {', '.join(unsupported)}",
    )


# ----------------------------------------------------------------- entry point
def evidence_bound_claims(block: dict) -> list:
    """Which carried structures need an evidence corpus before they can be believed."""
    carried = []
    if block["profile_input"] is not None:
        carried.append("profile_input")
    if block["known_confounders"]:
        carried.append("known_confounders")
    if block["retry_option_set"]:
        carried.append("retry_option_set")
    return carried


def certify_cell_content(
    cell_axes: dict, evidence_records, manifests, platform_class: object
) -> None:
    """Everything the cell binds itself to, checked against the same evidence corpus.

    `platform_class` must be a real device class: an ALL-platform record reaches every
    target, so a missing platform would let unbound evidence certify anything.
    """
    _require(
        platform_class is not None,
        "cell content cannot be certified without a bound platform_class; supply a valid "
        "Column or Candidate",
    )
    _require(
        platform_class in PLATFORMS,
        f"platform_class must be one of {PLATFORMS}, got {platform_class!r}",
    )
    evidence = index_evidence(evidence_records)
    covered = manifested_record_ids(manifests)
    runtime_target = cell_axes["runtime_target"]

    for index, confounder in enumerate(cell_axes["known_confounders"]):
        bind_evidence(
            confounder["evidence_record_ids"],
            f"known_confounders[{index}].evidence_record_ids",
            runtime_target,
            evidence,
            covered,
            platform_class,
        )

    if cell_axes["profile_input"] is None:
        _require(
            not cell_axes["retry_option_set"],
            "retry_option_set names changes to a profile_input the cell does not carry",
        )
        return

    certified = _certify_profile_input(
        cell_axes["profile_input"], cell_axes, evidence_records, evidence, covered, platform_class
    )
    base = certified["technical_config"]
    for index, option in enumerate(cell_axes["retry_option_set"]):
        _certify_retry_option(
            option,
            f"retry_option_set[{index}]",
            base,
            runtime_target,
            evidence,
            covered,
            platform_class,
        )
