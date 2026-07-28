# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Campaign Preparation v1"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "E3.LlmacContracts.CampaignPreparationV1"
# FilePath: "Gepetto/E3/llmac/contracts/campaign_preparation_v1.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-27"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Runtime Column Preparation and Candidate Admission Decision: tamper-evident record
#   digests, business identities that exclude metadata and justification, canonical
#   deviation and subject-selector ordering, and the operator-only admission gate.
# Version: "0.1.0"
# DocID: "354495141384b77ce413ee597b3817df5fe44f9a917af0221048533c051ddb29"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.Applicability", "E3.LlmacContracts.EvidenceV2", "E3.LlmacContracts.SubjectPrimitives", "E3.LlmacContracts.Vocabulary", "E3.Llmac.Identity", "E3.Llmac.RuntimeEvidence"]
# DependsOn: []
# ---

"""Two hashes with different jobs: the business id covers only what makes the object that
object, so a tag, a timestamp or a rationale can change without moving it, while
`record_digest` covers everything else and makes in-place edits detectable before ingest.
"""

from __future__ import annotations

import re
from datetime import datetime

from Gepetto.E3.llmac.contracts import evidence_v2 as ev
from Gepetto.E3.llmac.contracts.applicability import (
    ApplicabilityError,
    validate_sha256_digest,
    validate_subject_selector,
)
from Gepetto.E3.llmac.contracts.subject_primitives import (
    PrimitiveValidationError,
    canonical_artifact_identity,
)
from Gepetto.E3.llmac.contracts.vocabulary import PLATFORMS
from Gepetto.E3.llmac.identity import (
    CanonicalizationError,
    IdValidationError,
    canonical_bytes,
    sha256_id,
    validate_id,
)
from Gepetto.E3.llmac.ports.runtime_evidence import RUNTIME_FAMILIES


class CampaignPreparationError(ValueError):
    pass


COLUMN_SCHEMA_VERSION = 1
CANDIDATE_DECISION_SCHEMA_VERSION = 1

RECORD_DIGEST_FIELD = "record_digest"
COLUMN_ID_FIELD = "column_id"
CANDIDATE_DECISION_ID_FIELD = "candidate_decision_id"

RECORD_DIGEST_RULE = "llmac-preparation-record-digest@v1"
COLUMN_ID_RULE = "llmac-column-id@v1"
CANDIDATE_DECISION_ID_RULE = "llmac-candidate-decision-id@v1"

# ----------------------------------------------------------------- Runtime Column
COLUMN_FIELDS = (
    "column_schema_version",
    COLUMN_ID_FIELD,
    RECORD_DIGEST_FIELD,
    "supersedes",
    "pass_kind",
    "parent_column_id",
    "pass_scope",
    "platform_class",
    "runtime_family",
    "baseline_runtime_version",
    "baseline_image_tag",
    "baseline_image_digest",
    "image_deviations",
    "runtime_evidence_manifest_refs",
    "device_descriptor_ref",
    "storage_headroom_observation_ref",
    "parser_inventory",
    "launch_mechanism_inventory",
    "runtime_issue_sweep_ref",
    "candidate_decision_refs",
    "opened_at",
    "authority_ref",
    "column_verdict",
    "blockers",
)

# The identity inputs, in the order the rule states them. Tag, timestamp, authority,
# inventories, verdict and blockers are deliberately absent: none of them makes a column
# a different column.
COLUMN_IDENTITY_FIELDS = (
    "platform_class",
    "runtime_family",
    "baseline_runtime_version",
    "baseline_image_digest",
    "canonical_image_deviations",
    "pass_kind",
    "pass_scope",
    "column_schema_version",
)

# Named for a pointed error; the exact field set would reject them anyway. Each is lifecycle
# or downstream truth that an append-only specification must never carry.
FORBIDDEN_COLUMN_FIELDS = (
    "active_hypothesis_id",
    "attempt_events",
    "attempts",
    "authorization",
    "budget_remaining",
    "cells",
    "closed_at",
    "handoff",
    "hypothesis_authorization_ref",
    "prepared_run",
    "profile_record_id",
    "state",
    "status",
    "updated_at",
)

PASS_BASE = "BASE"
PASS_SUPPLEMENTAL = "SUPPLEMENTAL"
PASS_KINDS = (PASS_BASE, PASS_SUPPLEMENTAL)

PASS_SCOPE_FIELDS = ("subject_selectors",)

DEVIATION_FIELDS = (
    "runtime_version",
    "image_tag",
    "image_digest",
    "classification",
    "subject_selectors",
    "rationale",
    "evidence_record_ids",
)
# A deviation's contribution to `column_id`. The version is a Runtime Target axis, so two
# builds of one digest are two deviations; the tag, rationale and evidence justify without
# identifying. Field order here is cosmetic — sort precedence lives in `_deviation_order`.
DEVIATION_IDENTITY_FIELDS = ("runtime_version", "image_digest", "classification", "subject_selectors")

VENDOR_REQUIRED = "VENDOR_REQUIRED"
OUT_OF_VENDOR_SPEC = "OUT_OF_VENDOR_SPEC"
DEVIATION_CLASSIFICATIONS = (OUT_OF_VENDOR_SPEC, VENDOR_REQUIRED)

COLUMN_READY = "COLUMN_READY"
# Column-wide only. BLOCKED_CATALOG and BLOCKED_PROFILE describe one cell's downstream
# bindings, so a column that claimed them would be reporting a verdict it cannot hold.
COLUMN_BLOCKERS = (
    "BLOCKED_CANDIDACY",
    "BLOCKED_CONFLICT",
    "BLOCKED_DESCRIPTOR",
    "BLOCKED_DEVICE",
    "BLOCKED_ENVIRONMENT",
    "BLOCKED_EVIDENCE",
    "BLOCKED_STORAGE",
)
COLUMN_VERDICTS = (COLUMN_READY,) + COLUMN_BLOCKERS

COLUMN_TOKEN_LISTS = ("parser_inventory", "launch_mechanism_inventory")
COLUMN_ID_LISTS = ("runtime_evidence_manifest_refs", "candidate_decision_refs")
COLUMN_NULLABLE_REFS = (
    "device_descriptor_ref",
    "runtime_issue_sweep_ref",
    "storage_headroom_observation_ref",
)
# What COLUMN_READY additionally demands beyond an empty blocker list. The sweep ref is in
# here because Stage 0-2 harvest is not complete without the runtime issue sweep.
COLUMN_READY_REQUIRED_REFS = (
    "device_descriptor_ref",
    "runtime_issue_sweep_ref",
    "storage_headroom_observation_ref",
)
COLUMN_READY_REQUIRED_LISTS = ("candidate_decision_refs", "runtime_evidence_manifest_refs")

# ----------------------------------------------------------------- Candidate Admission
CANDIDATE_DECISION_FIELDS = (
    "candidate_decision_schema_version",
    CANDIDATE_DECISION_ID_FIELD,
    RECORD_DIGEST_FIELD,
    "supersedes",
    "artifact_identity",
    "platform_class",
    COLUMN_ID_FIELD,
    "profile_variant",
    "operational_role_hypotheses",
    "evidence_record_ids",
    "decision",
    "rationale",
    "authority_ref",
)

CANDIDATE_DECISION_IDENTITY_FIELDS = (
    "artifact_identity",
    "platform_class",
    COLUMN_ID_FIELD,
    "profile_variant",
    "candidate_decision_schema_version",
)

# Admission is an operator act over an artifact, never a projection of where evidence
# happened to be gathered; an evidence-target slot here would invite exactly that inference.
FORBIDDEN_CANDIDATE_FIELDS = (
    "admitted",
    "cell_id",
    "evidence_manifest_digests",
    "evidence_runtime_targets",
    "image_digest",
    "manifest_digest",
    "runtime_family",
    "runtime_target",
    "runtime_targets",
    "state",
    "status",
    "updated_at",
)

ADMITTED = "ADMITTED"
DEFERRED = "DEFERRED"
EVIDENCE_ONLY = "EVIDENCE_ONLY"
EXCLUDED = "EXCLUDED"
CANDIDATE_DECISIONS = (ADMITTED, DEFERRED, EVIDENCE_ONLY, EXCLUDED)
# Only these two bind the campaign, so only these two need an authorizing actor.
AUTHORIZING_DECISIONS = (ADMITTED, EXCLUDED)
PROPOSABLE_DECISIONS = (DEFERRED, EVIDENCE_ONLY)

# MK joins once its authorization reference exists; until then the operator is the only
# actor kind that may bind the campaign.
AUTHORIZING_AUTHORITY_KINDS = ("OPERATOR",)

SUBJECT_SCOPE_ALL = "ALL"
SUBJECT_SCOPE_EXACT = "EXACT"
SUBJECT_SCOPE_FAMILY = "FAMILY"
SUBJECT_SCOPES = (SUBJECT_SCOPE_ALL, SUBJECT_SCOPE_EXACT, SUBJECT_SCOPE_FAMILY)

# A role hypothesis has to name work this artifact would actually do. These are the
# placeholders that read as an answer while committing to nothing.
GENERIC_ROLE_HYPOTHESES = frozenset({
    "agent",
    "ai",
    "ai assistant",
    "assistant",
    "chat",
    "chat assistant",
    "chatbot",
    "coding",
    "coding agent",
    "coding assistant",
    "general",
    "general assistant",
    "general purpose",
    "general purpose assistant",
    "general-purpose",
    "general-purpose assistant",
    "llm",
    "model",
    "reasoning",
    "tool calling",
    "tool use",
})

_TOKEN_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._+-]*\Z")
# Non-executable by construction: no whitespace, quotes, '=' or shell metacharacters.
_REFERENCE_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._:/-]*\Z")
_RFC3339_RE = re.compile(r"\A\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z\Z")
_WHITESPACE_RE = re.compile(r"\s+")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise CampaignPreparationError(message)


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


def _require_bare_id(value: object, label: str) -> str:
    try:
        return validate_id(value)
    except IdValidationError as exc:
        raise CampaignPreparationError(f"{label} must be a bare sha256 id: {exc}") from exc


def _require_digest(value: object, label: str) -> str:
    try:
        return validate_sha256_digest(value, label)
    except ApplicabilityError as exc:
        raise CampaignPreparationError(str(exc)) from exc


def _require_canonical(value: object, label: str) -> object:
    try:
        canonical_bytes(value)
    except CanonicalizationError as exc:
        raise CampaignPreparationError(f"{label} is not canonicalizable: {exc}") from exc
    return value


def _require_choice(value: object, allowed: tuple, label: str) -> object:
    _require(value in allowed, f"{label} must be one of {allowed}, got {value!r}")
    return value


def _require_int(value: object, label: str, expected: int) -> int:
    _require(
        type(value) is int and value == expected,
        f"{label} must be {expected}, got {value!r}",
    )
    return value  # type: ignore[return-value]


def _require_utc_timestamp(value: object, label: str) -> str:
    _require(
        isinstance(value, str) and bool(_RFC3339_RE.fullmatch(value)),
        f"{label} must be UTC RFC3339 at second precision ending in Z, got {value!r}",
    )
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")  # type: ignore[arg-type]
    except ValueError as exc:
        raise CampaignPreparationError(f"{label} is not a real UTC instant: {value!r} ({exc})") from exc
    return value  # type: ignore[return-value]


def _require_sorted_unique_ids(value: object, label: str, *, allow_empty: bool = True) -> list:
    _require(isinstance(value, list), f"{label} must be a list, got {type(value).__name__}")
    if not allow_empty:
        _require(bool(value), f"{label} must not be empty")
    for index, entry in enumerate(value):  # type: ignore[arg-type]
        _require_bare_id(entry, f"{label}[{index}]")
    _require(len(set(value)) == len(value), f"{label} must not repeat an id: {value!r}")  # type: ignore[arg-type]
    _require(list(value) == sorted(value), f"{label} must be sorted: {value!r}")  # type: ignore[arg-type]
    return value  # type: ignore[return-value]


def _require_sorted_unique_choices(value: object, allowed: tuple, label: str) -> list:
    _require(isinstance(value, list), f"{label} must be a list, got {type(value).__name__}")
    for index, entry in enumerate(value):  # type: ignore[arg-type]
        _require_choice(entry, allowed, f"{label}[{index}]")
    _require(len(set(value)) == len(value), f"{label} must not repeat an entry: {value!r}")  # type: ignore[arg-type]
    _require(list(value) == sorted(value), f"{label} must be sorted: {value!r}")  # type: ignore[arg-type]
    return value  # type: ignore[return-value]


def _require_sorted_unique_tokens(value: object, label: str) -> list:
    _require(isinstance(value, list), f"{label} must be a list, got {type(value).__name__}")
    for index, entry in enumerate(value):  # type: ignore[arg-type]
        _require_token(entry, f"{label}[{index}]")
    _require(len(set(value)) == len(value), f"{label} must not repeat an entry: {value!r}")  # type: ignore[arg-type]
    _require(list(value) == sorted(value), f"{label} must be sorted: {value!r}")  # type: ignore[arg-type]
    return value  # type: ignore[return-value]


def _canonical_artifact(value: object, label: str) -> str:
    try:
        canonical = canonical_artifact_identity(value)
    except PrimitiveValidationError as exc:
        raise CampaignPreparationError(f"{label} is not a valid artifact identity: {value!r} ({exc})") from exc
    _require(
        value == canonical,
        f"{label} must already be canonical: got {value!r}, canonical is {canonical!r}",
    )
    return canonical


def selector_order(selector: dict) -> str:
    """Canonical byte form, so two spellings of one selector cannot order differently."""
    return canonical_bytes(selector).decode("utf-8")


def subject_matches_selector(selector: dict, artifact_identity: str, model_family: str) -> bool:
    """Closed matching, shared by every AP-4 contract that resolves a selector against a
    subject. One rule in one place: a subject that reaches a cell must also reach its sweep."""
    scope = selector["scope"]
    if scope == SUBJECT_SCOPE_ALL:
        return True
    if scope == SUBJECT_SCOPE_EXACT:
        return selector.get("artifact_identity") == artifact_identity
    return selector.get("model_family") == model_family


def any_selector_matches(selectors, artifact_identity: str, model_family: str) -> bool:
    return any(
        subject_matches_selector(selector, artifact_identity, model_family)
        for selector in selectors
    )


def validate_subject_selectors(value: object, label: str, *, allow_empty: bool = True) -> list:
    """Sorted and unique by canonical form; the selector grammar itself stays where it lives."""
    _require(isinstance(value, list), f"{label} must be a list, got {type(value).__name__}")
    if not allow_empty:
        _require(bool(value), f"{label} must not be empty")
    keys = []
    for index, entry in enumerate(value):  # type: ignore[arg-type]
        try:
            validate_subject_selector(entry)
        except ApplicabilityError as exc:
            raise CampaignPreparationError(f"{label}[{index}] is not a valid subject selector: {exc}") from exc
        keys.append(selector_order(entry))
    _require(len(set(keys)) == len(keys), f"{label} must not repeat a selector: {value!r}")
    _require(keys == sorted(keys), f"{label} must be sorted by canonical selector form: {value!r}")
    return value  # type: ignore[return-value]


def validate_pass_scope(value: object, *, allow_empty: bool = True) -> dict:
    block = _require_mapping(value, "pass_scope")
    _require_exact_fields(block, PASS_SCOPE_FIELDS, "pass_scope")
    validate_subject_selectors(
        block["subject_selectors"], "pass_scope.subject_selectors", allow_empty=allow_empty
    )
    return block


def validate_authority_ref(value: object, label: str = "authority_ref") -> dict:
    try:
        return ev.validate_authority(value)
    except ev.EvidenceContractError as exc:
        raise CampaignPreparationError(f"{label} is invalid: {exc}") from exc


def deviation_identity(deviation: dict) -> dict:
    return {name: deviation[name] for name in DEVIATION_IDENTITY_FIELDS}


def _deviation_order(deviation: dict) -> tuple:
    """Digest, classification, selectors, then version as the tie-breaker."""
    return (
        deviation["image_digest"],
        deviation["classification"],
        canonical_bytes(deviation["subject_selectors"]).decode("utf-8"),
        deviation["runtime_version"],
    )


def _deviation_identity_key(deviation: dict) -> str:
    """Uniqueness reads the whole projection, so a later identity field cannot slip past."""
    return canonical_bytes(deviation_identity(deviation)).decode("utf-8")


def validate_image_deviation(value: object, label: str = "image_deviation") -> dict:
    """A deviation names one exact image and the subjects it exists for, plus its warrant."""
    block = _require_mapping(value, label)
    _require_exact_fields(block, DEVIATION_FIELDS, label)
    _require_token(block["runtime_version"], f"{label}.runtime_version")
    _require_reference(block["image_tag"], f"{label}.image_tag")
    _require_digest(block["image_digest"], f"{label}.image_digest")
    _require_choice(block["classification"], DEVIATION_CLASSIFICATIONS, f"{label}.classification")
    validate_subject_selectors(
        block["subject_selectors"], f"{label}.subject_selectors", allow_empty=False
    )
    _require_text(block["rationale"], f"{label}.rationale")
    _require_sorted_unique_ids(block["evidence_record_ids"], f"{label}.evidence_record_ids")
    return block


def validate_image_deviations(value: object, label: str = "image_deviations") -> list:
    _require(isinstance(value, list), f"{label} must be a list, got {type(value).__name__}")
    keys = []
    identities = []
    for index, entry in enumerate(value):  # type: ignore[arg-type]
        validate_image_deviation(entry, f"{label}[{index}]")
        keys.append(_deviation_order(entry))
        identities.append(_deviation_identity_key(entry))
    _require(
        len(set(identities)) == len(identities),
        f"{label} must not repeat a deviation identity",
    )
    _require(
        keys == sorted(keys),
        f"{label} must be sorted by image digest, classification, selectors, then runtime version",
    )
    return value  # type: ignore[return-value]


def canonical_image_deviations(deviations: list) -> list:
    """The identity projection, ordered by the rule's own sort key."""
    return [deviation_identity(entry) for entry in sorted(deviations, key=_deviation_order)]


# ----------------------------------------------------------------- digests and identities
def record_content(record: dict) -> dict:
    """Everything the digest commits to; the digest cannot contain itself."""
    return {key: value for key, value in record.items() if key != RECORD_DIGEST_FIELD}


def compute_record_digest(record: dict) -> str:
    """Rule llmac-preparation-record-digest@v1: the whole record except its own digest."""
    return sha256_id(record_content(record))


def column_identity_content(column: dict) -> dict:
    """Rule llmac-column-id@v1. Tag, timestamp and justification are outside by design."""
    block = _require_mapping(column, "column_preparation")
    missing = [name for name in COLUMN_IDENTITY_FIELDS if name != "canonical_image_deviations" and name not in block]
    _require(not missing, f"column_preparation missing identity input(s): {', '.join(missing)}")
    _require("image_deviations" in block, "column_preparation missing identity input(s): image_deviations")
    content = {name: block[name] for name in COLUMN_IDENTITY_FIELDS if name != "canonical_image_deviations"}
    content["canonical_image_deviations"] = canonical_image_deviations(block["image_deviations"])
    return content


def compute_column_id(column: dict) -> str:
    return sha256_id(column_identity_content(column))


def candidate_decision_identity_content(decision: dict) -> dict:
    """Rule llmac-candidate-decision-id@v1. The verdict is outside: a superseding record
    changes the reading of one candidate, not which candidate it is."""
    return {name: decision[name] for name in CANDIDATE_DECISION_IDENTITY_FIELDS}


def compute_candidate_decision_id(decision: dict) -> str:
    return sha256_id(candidate_decision_identity_content(decision))


def _require_supersedes(value: object, label: str = "supersedes") -> object:
    """Self-supersession needs no guard: the digest commits to this field, so a record
    naming its own digest would need a sha256 fixed point."""
    return None if value is None else _require_bare_id(value, label)


# ----------------------------------------------------------------- Runtime Column
def _validate_column_body(block: dict) -> dict:
    _reject_forbidden(block, FORBIDDEN_COLUMN_FIELDS, "column_preparation", "lifecycle or downstream field(s)")
    _require_exact_fields(block, COLUMN_FIELDS, "column_preparation")
    _require_canonical(block, "column_preparation")
    _require_int(block["column_schema_version"], "column_schema_version", COLUMN_SCHEMA_VERSION)
    _require_supersedes(block["supersedes"])

    pass_kind = _require_choice(block["pass_kind"], PASS_KINDS, "pass_kind")
    supplemental = pass_kind == PASS_SUPPLEMENTAL
    validate_pass_scope(block["pass_scope"], allow_empty=not supplemental)
    if supplemental:
        _require(
            block["parent_column_id"] is not None,
            f"pass_kind {PASS_SUPPLEMENTAL} requires a parent_column_id",
        )
        _require_bare_id(block["parent_column_id"], "parent_column_id")
    else:
        _require(
            block["parent_column_id"] is None,
            f"pass_kind {PASS_BASE} forbids a parent_column_id, got {block['parent_column_id']!r}",
        )

    _require_choice(block["platform_class"], PLATFORMS, "platform_class")
    _require_choice(block["runtime_family"], RUNTIME_FAMILIES, "runtime_family")
    _require_token(block["baseline_runtime_version"], "baseline_runtime_version")
    _require_reference(block["baseline_image_tag"], "baseline_image_tag")
    _require_digest(block["baseline_image_digest"], "baseline_image_digest")
    validate_image_deviations(block["image_deviations"])

    for field in COLUMN_ID_LISTS:
        _require_sorted_unique_ids(block[field], field)
    for field in COLUMN_TOKEN_LISTS:
        _require_sorted_unique_tokens(block[field], field)
    for field in COLUMN_NULLABLE_REFS:
        if block[field] is not None:
            _require_reference(block[field], field)

    _require_utc_timestamp(block["opened_at"], "opened_at")
    validate_authority_ref(block["authority_ref"])

    verdict = _require_choice(block["column_verdict"], COLUMN_VERDICTS, "column_verdict")
    _require_sorted_unique_choices(block["blockers"], COLUMN_BLOCKERS, "blockers")
    if verdict == COLUMN_READY:
        _require(not block["blockers"], f"{COLUMN_READY} forbids blockers, got {block['blockers']!r}")
        missing = [name for name in COLUMN_READY_REQUIRED_REFS if block[name] is None]
        _require(not missing, f"{COLUMN_READY} requires bound reference(s): {', '.join(missing)}")
        empty = [name for name in COLUMN_READY_REQUIRED_LISTS if not block[name]]
        _require(not empty, f"{COLUMN_READY} requires non-empty: {', '.join(empty)}")
    else:
        _require(bool(block["blockers"]), f"column_verdict {verdict} requires at least one blocker")
    return block


def validate_column_preparation(value: object) -> dict:
    """Structural validation of one Runtime Column Preparation. Raises on the first breach."""
    block = _require_mapping(value, "column_preparation")
    _validate_column_body(block)

    stated_id = block[COLUMN_ID_FIELD]
    _require_bare_id(stated_id, COLUMN_ID_FIELD)
    computed_id = compute_column_id(block)
    _require(
        stated_id == computed_id,
        f"{COLUMN_ID_FIELD} does not reproduce from its identity inputs: "
        f"stated {stated_id!r}, computed {computed_id!r}",
    )

    stated_digest = block[RECORD_DIGEST_FIELD]
    _require_bare_id(stated_digest, RECORD_DIGEST_FIELD)
    computed_digest = compute_record_digest(block)
    _require(
        stated_digest == computed_digest,
        f"{RECORD_DIGEST_FIELD} does not reproduce from the record content: "
        f"stated {stated_digest!r}, computed {computed_digest!r}",
    )
    return block


def seal_column_preparation(draft: object) -> dict:
    """Return a new record carrying both stamps. The draft is never mutated."""
    block = _require_mapping(draft, "column_preparation")
    sealed = dict(block)
    sealed[COLUMN_ID_FIELD] = None
    sealed[RECORD_DIGEST_FIELD] = None
    _validate_column_body(sealed)
    sealed[COLUMN_ID_FIELD] = compute_column_id(sealed)
    sealed[RECORD_DIGEST_FIELD] = compute_record_digest(sealed)
    return validate_column_preparation(sealed)


# ----------------------------------------------------------------- Candidate Admission
def normalize_role_hypothesis(value: str) -> str:
    return _WHITESPACE_RE.sub(" ", value).strip().lower()


def validate_operational_role_hypotheses(value: object, label: str = "operational_role_hypotheses") -> list:
    """A placeholder role would let a candidate be admitted without naming any work for it."""
    _require(isinstance(value, list), f"{label} must be a list, got {type(value).__name__}")
    _require(bool(value), f"{label} must not be empty")
    for index, entry in enumerate(value):  # type: ignore[arg-type]
        _require_text(entry, f"{label}[{index}]")
        normalized = normalize_role_hypothesis(entry)
        _require(
            normalized not in GENERIC_ROLE_HYPOTHESES,
            f"{label}[{index}] is a generic placeholder, not an operational role: {entry!r}",
        )
    _require(len(set(value)) == len(value), f"{label} must not repeat an entry: {value!r}")  # type: ignore[arg-type]
    _require(list(value) == sorted(value), f"{label} must be sorted: {value!r}")  # type: ignore[arg-type]
    return value  # type: ignore[return-value]


def _validate_candidate_body(block: dict) -> dict:
    _reject_forbidden(
        block, FORBIDDEN_CANDIDATE_FIELDS, "candidate_decision", "evidence-scope or lifecycle field(s)"
    )
    _require_exact_fields(block, CANDIDATE_DECISION_FIELDS, "candidate_decision")
    _require_canonical(block, "candidate_decision")
    _require_int(
        block["candidate_decision_schema_version"],
        "candidate_decision_schema_version",
        CANDIDATE_DECISION_SCHEMA_VERSION,
    )
    _require_supersedes(block["supersedes"])
    _canonical_artifact(block["artifact_identity"], "artifact_identity")
    _require_choice(block["platform_class"], PLATFORMS, "platform_class")
    _require_bare_id(block[COLUMN_ID_FIELD], COLUMN_ID_FIELD)
    _require_token(block["profile_variant"], "profile_variant")
    validate_operational_role_hypotheses(block["operational_role_hypotheses"])
    _require_sorted_unique_ids(block["evidence_record_ids"], "evidence_record_ids")
    decision = _require_choice(block["decision"], CANDIDATE_DECISIONS, "decision")
    _require_text(block["rationale"], "rationale")
    authority = validate_authority_ref(block["authority_ref"])
    if decision in AUTHORIZING_DECISIONS:
        _require(
            authority["kind"] in AUTHORIZING_AUTHORITY_KINDS,
            f"decision {decision} requires an authority kind in {AUTHORIZING_AUTHORITY_KINDS}, "
            f"got {authority['kind']!r}; non-authorizing actors may only propose "
            f"{PROPOSABLE_DECISIONS}",
        )
    return block


def validate_candidate_decision(value: object) -> dict:
    """Structural validation of one Candidate Admission Decision. Raises on the first breach."""
    block = _require_mapping(value, "candidate_decision")
    _validate_candidate_body(block)

    stated_id = block[CANDIDATE_DECISION_ID_FIELD]
    _require_bare_id(stated_id, CANDIDATE_DECISION_ID_FIELD)
    computed_id = compute_candidate_decision_id(block)
    _require(
        stated_id == computed_id,
        f"{CANDIDATE_DECISION_ID_FIELD} does not reproduce from its identity inputs: "
        f"stated {stated_id!r}, computed {computed_id!r}",
    )

    stated_digest = block[RECORD_DIGEST_FIELD]
    _require_bare_id(stated_digest, RECORD_DIGEST_FIELD)
    computed_digest = compute_record_digest(block)
    _require(
        stated_digest == computed_digest,
        f"{RECORD_DIGEST_FIELD} does not reproduce from the record content: "
        f"stated {stated_digest!r}, computed {computed_digest!r}",
    )
    return block


def seal_candidate_decision(draft: object) -> dict:
    """Return a new record carrying both stamps. The draft is never mutated."""
    block = _require_mapping(draft, "candidate_decision")
    sealed = dict(block)
    sealed[CANDIDATE_DECISION_ID_FIELD] = None
    sealed[RECORD_DIGEST_FIELD] = None
    _validate_candidate_body(sealed)
    sealed[CANDIDATE_DECISION_ID_FIELD] = compute_candidate_decision_id(sealed)
    sealed[RECORD_DIGEST_FIELD] = compute_record_digest(sealed)
    return validate_candidate_decision(sealed)
