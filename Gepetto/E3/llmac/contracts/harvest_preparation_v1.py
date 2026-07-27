# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Harvest Preparation v1"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "E3.LlmacContracts.HarvestPreparationV1"
# FilePath: "Gepetto/E3/llmac/contracts/harvest_preparation_v1.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-27"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Harvest Step telemetry and Harvest Completion. A COMPLETE verdict is proved against
#   supplied Steps, Candidate, Evidence Records and SEALED manifests: summary statuses are
#   checked against actual Evidence shape and the admitted duty against EXACT applicability.
# Version: "0.1.0"
# DocID: "69e65694ad270ccdc4e89cd96c788ec9f9ef0ab1af04b63669bbb4f80a849e81"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.CampaignPreparationV1", "E3.LlmacContracts.EvidenceV2", "E3.LlmacContracts.ManifestV2", "E3.Llmac.Harvest", "E3.Llmac.Identity", "E3.Llmac.Subjects"]
# DependsOn: []
# ---

"""A summary status is a claim about Evidence Records, so COMPLETE is never taken on the
summary's word: the records are handed in and the label is checked against their actual
shape and applicability. Effective truth stays in AP-3 — nothing here resolves a conflict.
"""

from __future__ import annotations

import re
from datetime import datetime
from types import MappingProxyType

from Gepetto.E3.llmac.contracts import campaign_preparation_v1 as cprep
from Gepetto.E3.llmac.contracts import evidence_v2 as ev
from Gepetto.E3.llmac.contracts import manifest_v2 as mf
from Gepetto.E3.llmac.harvest import PLATFORMS, SOURCE_CLASSES
from Gepetto.E3.llmac.identity import (
    CanonicalizationError,
    IdValidationError,
    canonical_bytes,
    sha256_id,
    validate_id,
)
from Gepetto.E3.llmac.subjects import SubjectValidationError, canonical_artifact_identity


class HarvestPreparationError(ValueError):
    pass


HARVEST_STEP_SCHEMA_VERSION = 1
HARVEST_COMPLETION_SCHEMA_VERSION = 1

RECORD_DIGEST_FIELD = cprep.RECORD_DIGEST_FIELD
RECORD_DIGEST_RULE = cprep.RECORD_DIGEST_RULE

HARVEST_STEP_ID_FIELD = "harvest_step_id"
HARVEST_COMPLETION_ID_FIELD = "harvest_completion_id"

HARVEST_STEP_ID_RULE = "llmac-harvest-step-id@v1"
HARVEST_COMPLETION_ID_RULE = "llmac-harvest-completion-id@v1"

# ----------------------------------------------------------------- Harvest Step
HARVEST_STEP_FIELDS = (
    "harvest_step_schema_version",
    HARVEST_STEP_ID_FIELD,
    RECORD_DIGEST_FIELD,
    "supersedes",
    "sequence",
    "knowledge_domain",
    "acquisition_surface",
    "source_class",
    "targets_sought",
    "selector",
    "queries_or_argv",
    "outcome",
    "resulting_record_ids",
    "blocker",
    "started_at",
    "completed_at",
)

# What makes this the same search. Outcome, results, blocker and timing are the result of
# running it, so a re-run that finally HITs keeps the step's identity and moves its digest.
HARVEST_STEP_IDENTITY_FIELDS = (
    "sequence",
    "knowledge_domain",
    "acquisition_surface",
    "source_class",
    "targets_sought",
    "selector",
    "queries_or_argv",
    "harvest_step_schema_version",
)

DOMAIN_INTERACTION = "RUNTIME_MODEL_INTERACTION"
KNOWLEDGE_DOMAINS = ("MODEL_ARTIFACT", "RUNTIME", DOMAIN_INTERACTION)

ACQUISITION_SURFACES = (
    "COMMUNITY_ARTIFACT_CARD",
    "COMMUNITY_ISSUE_OR_REPORT",
    "FORUM_OR_SOCIAL_LEAD",
    "GENERATED_RUNTIME_HELP",
    "IMAGE_EMBEDDED_DOC",
    "INDEPENDENT_EVALUATION",
    "LOCAL_OBSERVATION",
    "OFFICIAL_ARTIFACT_CARD",
    "OFFICIAL_ISSUE_OR_PR",
    "OFFICIAL_RELEASE_NOTE",
    "OFFICIAL_SOURCE_REPOSITORY",
    "OFFICIAL_WEB_DOCUMENTATION",
)

# Stage 4 is "discovery leads", and the lead surface is the only one that names them. A
# stage-4 surface may be recorded, but it can never be what makes a harvest complete.
STAGE_4_SURFACES = ("FORUM_OR_SOCIAL_LEAD",)

OUTCOME_BLOCKED = "BLOCKED"
STEP_OUTCOMES = ("BLOCKED", "HIT", "MISS", "PARTIAL")

# ----------------------------------------------------------------- Harvest Completion
HARVEST_COMPLETION_FIELDS = (
    "harvest_completion_schema_version",
    HARVEST_COMPLETION_ID_FIELD,
    RECORD_DIGEST_FIELD,
    "supersedes",
    "artifact_identity",
    "runtime_target",
    "platform_class",
    "profile_variant",
    "candidate_decision_id",
    "candidate_decision_ref",
    "harvest_step_refs",
    "evidence_manifest_refs",
    "source_class_results",
    "issue_sweep_ref",
    "runtime_model_interaction_result",
    "conflict_refs",
    "unresolved_profile_questions",
    "terminal_blocker",
    "verdict",
)

# Reading refs stay out: which exact predecessor reading a completion was written against
# is content, not identity. Two readings of one scope share an id and differ by digest.
HARVEST_COMPLETION_IDENTITY_FIELDS = (
    "artifact_identity",
    "runtime_target",
    "platform_class",
    "profile_variant",
    "candidate_decision_id",
    "harvest_completion_schema_version",
)

SOURCE_RESULT_FIELDS = ("status", "record_ids")
STATUS_ASSERTED = "ASSERTED"
STATUS_ABSENT_VERIFIED = "ABSENT_VERIFIED"
STATUS_SOURCE_NOT_APPLICABLE = "SOURCE_NOT_APPLICABLE"
STATUS_COVERAGE_ONLY = "COVERAGE_ONLY"
SOURCE_RESULT_STATUSES = (
    STATUS_ABSENT_VERIFIED,
    STATUS_ASSERTED,
    STATUS_COVERAGE_ONLY,
    STATUS_SOURCE_NOT_APPLICABLE,
)

# What each summary label must actually be backed by. A label that no record supports is
# the failure mode this table exists to catch.
STATUS_EVIDENCE_SHAPE = MappingProxyType({
    STATUS_ASSERTED: (ev.SOURCE_ASSERTION, ev.STATUS_FOUND),
    STATUS_ABSENT_VERIFIED: (ev.SOURCE_ASSERTION, ev.STATUS_ABSENT_VERIFIED),
    STATUS_SOURCE_NOT_APPLICABLE: (ev.SOURCE_ASSERTION, ev.STATUS_SOURCE_NOT_APPLICABLE),
    STATUS_COVERAGE_ONLY: (ev.COVERAGE_REFERENCE, None),
})

# A coverage reference proves where harvest happened, never that this exact subject was
# examined, so only these two discharge the admitted-cell duty.
EXACT_SUBJECT_STATUSES = (STATUS_ABSENT_VERIFIED, STATUS_ASSERTED)

COMPLETION_COMPLETE = "COMPLETE"
COMPLETION_BLOCKED = "BLOCKED"
COMPLETION_VERDICTS = (COMPLETION_BLOCKED, COMPLETION_COMPLETE)

COMPLETION_REQUIRED_LISTS = ("evidence_manifest_refs", "harvest_step_refs")
COMPLETION_DEPENDENCY_KINDS = ("candidate", "evidence_records", "manifests", "steps")

# Blocker vocabulary is shared with the Cell contract; a terminal blocker fixes the cell
# verdict, so it is drawn from the same closed set.
CELL_BLOCKERS = (
    "BLOCKED_CANDIDACY",
    "BLOCKED_CATALOG",
    "BLOCKED_CONFLICT",
    "BLOCKED_DESCRIPTOR",
    "BLOCKED_DEVICE",
    "BLOCKED_ENVIRONMENT",
    "BLOCKED_EVIDENCE",
    "BLOCKED_PROFILE",
    "BLOCKED_STORAGE",
)

_TOKEN_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._+-]*\Z")
_REFERENCE_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._:/-]*\Z")
_RFC3339_RE = re.compile(r"\A\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z\Z")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise HarvestPreparationError(message)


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
        raise HarvestPreparationError(f"{label} must be a bare sha256 id: {exc}") from exc


def _require_choice(value: object, allowed: tuple, label: str) -> object:
    _require(value in allowed, f"{label} must be one of {allowed}, got {value!r}")
    return value


def _require_int(value: object, label: str, expected: int) -> int:
    _require(type(value) is int and value == expected, f"{label} must be {expected}, got {value!r}")
    return value  # type: ignore[return-value]


def _require_canonical(value: object, label: str) -> object:
    try:
        canonical_bytes(value)
    except CanonicalizationError as exc:
        raise HarvestPreparationError(f"{label} is not canonicalizable: {exc}") from exc
    return value


def _require_utc_timestamp(value: object, label: str) -> str:
    _require(
        isinstance(value, str) and bool(_RFC3339_RE.fullmatch(value)),
        f"{label} must be UTC RFC3339 at second precision ending in Z, got {value!r}",
    )
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")  # type: ignore[arg-type]
    except ValueError as exc:
        raise HarvestPreparationError(f"{label} is not a real UTC instant: {value!r} ({exc})") from exc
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


def _require_sorted_unique_strings(value: object, label: str, *, allow_empty: bool = True) -> list:
    _require(isinstance(value, list), f"{label} must be a list, got {type(value).__name__}")
    if not allow_empty:
        _require(bool(value), f"{label} must not be empty")
    for index, entry in enumerate(value):  # type: ignore[arg-type]
        _require_text(entry, f"{label}[{index}]")
    _require(len(set(value)) == len(value), f"{label} must not repeat an entry: {value!r}")  # type: ignore[arg-type]
    _require(list(value) == sorted(value), f"{label} must be sorted: {value!r}")  # type: ignore[arg-type]
    return value  # type: ignore[return-value]


def _canonical_artifact(value: object, label: str) -> str:
    try:
        canonical = canonical_artifact_identity(value)
    except SubjectValidationError as exc:
        raise HarvestPreparationError(f"{label} is not a valid artifact identity: {value!r} ({exc})") from exc
    _require(
        value == canonical,
        f"{label} must already be canonical: got {value!r}, canonical is {canonical!r}",
    )
    return canonical


def validate_runtime_target(value: object, label: str = "runtime_target") -> dict:
    try:
        return mf.validate_runtime_target(value, label)
    except mf.ManifestContractError as exc:
        raise HarvestPreparationError(str(exc)) from exc


def _require_supersedes(value: object, label: str = "supersedes") -> object:
    return None if value is None else _require_bare_id(value, label)


record_content = cprep.record_content
compute_record_digest = cprep.compute_record_digest


def _identity_content(record: dict, fields: tuple, label: str) -> dict:
    block = _require_mapping(record, label)
    missing = [name for name in fields if name not in block]
    _require(not missing, f"{label} missing identity input(s): {', '.join(missing)}")
    return {name: block[name] for name in fields}


# ----------------------------------------------------------------- Harvest Step
def harvest_step_identity_content(step: dict) -> dict:
    """Rule llmac-harvest-step-id@v1: the search, not what running it produced."""
    return _identity_content(step, HARVEST_STEP_IDENTITY_FIELDS, "harvest_step")


def compute_harvest_step_id(step: dict) -> str:
    return sha256_id(harvest_step_identity_content(step))


def is_stage_4_surface(surface: object) -> bool:
    return surface in STAGE_4_SURFACES


def _validate_harvest_step_body(block: dict) -> dict:
    _require_exact_fields(block, HARVEST_STEP_FIELDS, "harvest_step")
    _require_canonical(block, "harvest_step")
    _require_int(
        block["harvest_step_schema_version"],
        "harvest_step_schema_version",
        HARVEST_STEP_SCHEMA_VERSION,
    )
    _require_supersedes(block["supersedes"])
    _require(
        type(block["sequence"]) is int and block["sequence"] >= 1,
        f"sequence must be an int >= 1, got {block['sequence']!r}",
    )
    _require_choice(block["knowledge_domain"], KNOWLEDGE_DOMAINS, "knowledge_domain")
    _require_choice(block["acquisition_surface"], ACQUISITION_SURFACES, "acquisition_surface")
    _require_choice(block["source_class"], SOURCE_CLASSES, "source_class")
    _require_sorted_unique_strings(block["targets_sought"], "targets_sought", allow_empty=False)
    try:
        cprep.validate_subject_selectors(block["selector"], "selector", allow_empty=False)
    except cprep.CampaignPreparationError as exc:
        raise HarvestPreparationError(f"selector is invalid: {exc}") from exc
    _require_sorted_unique_strings(block["queries_or_argv"], "queries_or_argv", allow_empty=False)

    outcome = _require_choice(block["outcome"], STEP_OUTCOMES, "outcome")
    _require_sorted_unique_ids(block["resulting_record_ids"], "resulting_record_ids")
    if outcome == OUTCOME_BLOCKED:
        _require_text(block["blocker"], "blocker")
    else:
        _require(
            block["blocker"] is None,
            f"outcome {outcome} forbids a blocker, got {block['blocker']!r}",
        )

    started = _require_utc_timestamp(block["started_at"], "started_at")
    completed = _require_utc_timestamp(block["completed_at"], "completed_at")
    _require(
        completed >= started,
        f"completed_at must not precede started_at, got {completed!r} < {started!r}",
    )
    return block


def validate_harvest_step(value: object) -> dict:
    """Structural validation of one Harvest Step. Raises on the first breach."""
    block = _require_mapping(value, "harvest_step")
    _validate_harvest_step_body(block)

    stated_id = block[HARVEST_STEP_ID_FIELD]
    _require_bare_id(stated_id, HARVEST_STEP_ID_FIELD)
    computed = compute_harvest_step_id(block)
    _require(
        stated_id == computed,
        f"{HARVEST_STEP_ID_FIELD} does not reproduce from its identity inputs: "
        f"stated {stated_id!r}, computed {computed!r}",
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


def seal_harvest_step(draft: object) -> dict:
    """Return a new record carrying both stamps. The draft is never mutated."""
    block = _require_mapping(draft, "harvest_step")
    sealed = dict(block)
    sealed[HARVEST_STEP_ID_FIELD] = None
    sealed[RECORD_DIGEST_FIELD] = None
    _validate_harvest_step_body(sealed)
    sealed[HARVEST_STEP_ID_FIELD] = compute_harvest_step_id(sealed)
    sealed[RECORD_DIGEST_FIELD] = compute_record_digest(sealed)
    return validate_harvest_step(sealed)


# ----------------------------------------------------------------- Harvest Completion
def harvest_completion_identity_content(completion: dict) -> dict:
    """Rule llmac-harvest-completion-id@v1: the exact scope the harvest was performed for."""
    return _identity_content(
        completion, HARVEST_COMPLETION_IDENTITY_FIELDS, "harvest_completion"
    )


def compute_harvest_completion_id(completion: dict) -> str:
    return sha256_id(harvest_completion_identity_content(completion))


def validate_source_class_result(value: object, label: str) -> dict:
    block = _require_mapping(value, label)
    _require_exact_fields(block, SOURCE_RESULT_FIELDS, label)
    _require_choice(block["status"], SOURCE_RESULT_STATUSES, f"{label}.status")
    _require_sorted_unique_ids(block["record_ids"], f"{label}.record_ids")
    return block


def validate_source_class_results(value: object, label: str = "source_class_results") -> dict:
    """Exactly the four AP-3 source classes; a missing class is an unanswered question."""
    block = _require_mapping(value, label)
    _require_exact_fields(block, tuple(sorted(SOURCE_CLASSES)), label)
    for source_class in sorted(SOURCE_CLASSES):
        validate_source_class_result(block[source_class], f"{label}.{source_class}")
    return block


def referenced_evidence_ids(completion: dict) -> list:
    """Every Evidence Record this completion points at, from any of its three slots."""
    found = set(completion["conflict_refs"])
    found |= set(completion["runtime_model_interaction_result"]["record_ids"])
    for source_class in sorted(SOURCE_CLASSES):
        found |= set(completion["source_class_results"][source_class]["record_ids"])
    return sorted(found)


def _validate_harvest_completion_body(block: dict) -> dict:
    _require_exact_fields(block, HARVEST_COMPLETION_FIELDS, "harvest_completion")
    _require_canonical(block, "harvest_completion")
    _require_int(
        block["harvest_completion_schema_version"],
        "harvest_completion_schema_version",
        HARVEST_COMPLETION_SCHEMA_VERSION,
    )
    _require_supersedes(block["supersedes"])
    artifact = _canonical_artifact(block["artifact_identity"], "artifact_identity")
    target = validate_runtime_target(block["runtime_target"])
    _require(
        target["subject_ref"]["artifact_identity"] == artifact,
        f"runtime_target.subject_ref.artifact_identity {target['subject_ref']['artifact_identity']!r} "
        f"does not match artifact_identity {artifact!r}",
    )
    _require_choice(block["platform_class"], PLATFORMS, "platform_class")
    _require_token(block["profile_variant"], "profile_variant")
    _require(
        target["profile_variant"] == block["profile_variant"],
        f"runtime_target.profile_variant {target['profile_variant']!r} does not match "
        f"profile_variant {block['profile_variant']!r}",
    )
    _require_bare_id(block["candidate_decision_id"], "candidate_decision_id")
    _require_bare_id(block["candidate_decision_ref"], "candidate_decision_ref")

    for field in COMPLETION_REQUIRED_LISTS:
        _require_sorted_unique_ids(block[field], field)
    validate_source_class_results(block["source_class_results"])
    if block["issue_sweep_ref"] is not None:
        _require_reference(block["issue_sweep_ref"], "issue_sweep_ref")
    validate_source_class_result(
        block["runtime_model_interaction_result"], "runtime_model_interaction_result"
    )
    _require_sorted_unique_ids(block["conflict_refs"], "conflict_refs")
    _require_sorted_unique_strings(
        block["unresolved_profile_questions"], "unresolved_profile_questions"
    )

    verdict = _require_choice(block["verdict"], COMPLETION_VERDICTS, "verdict")
    if verdict == COMPLETION_BLOCKED:
        _require_choice(block["terminal_blocker"], CELL_BLOCKERS, "terminal_blocker")
        return block

    _require(
        block["terminal_blocker"] is None,
        f"{COMPLETION_COMPLETE} forbids a terminal_blocker, got {block['terminal_blocker']!r}",
    )
    _require(
        not block["unresolved_profile_questions"],
        f"{COMPLETION_COMPLETE} forbids unresolved_profile_questions, got "
        f"{block['unresolved_profile_questions']!r}",
    )
    empty = [name for name in COMPLETION_REQUIRED_LISTS if not block[name]]
    _require(not empty, f"{COMPLETION_COMPLETE} requires non-empty: {', '.join(empty)}")
    _require(
        block["issue_sweep_ref"] is not None,
        f"{COMPLETION_COMPLETE} requires a bound issue_sweep_ref",
    )
    uncovered = [
        source_class
        for source_class in sorted(SOURCE_CLASSES)
        if not block["source_class_results"][source_class]["record_ids"]
    ]
    _require(
        not uncovered,
        f"{COMPLETION_COMPLETE} requires a record for every source class; empty: "
        f"{', '.join(uncovered)}",
    )
    _require(
        bool(block["runtime_model_interaction_result"]["record_ids"]),
        f"{COMPLETION_COMPLETE} requires a record for runtime_model_interaction_result",
    )
    return block


def _resolve_steps(block: dict, steps: object) -> dict:
    """Steps are addressed by record_digest: a business id names the search, not the reading."""
    _require(isinstance(steps, (list, tuple)), f"steps must be a list, got {type(steps).__name__}")
    supplied: dict[str, dict] = {}
    for step in steps:  # type: ignore[union-attr]
        validated = validate_harvest_step(step)
        digest = validated[RECORD_DIGEST_FIELD]
        _require(digest not in supplied, f"steps supplies duplicate {RECORD_DIGEST_FIELD} {digest}")
        supplied[digest] = validated
    missing = sorted(set(block["harvest_step_refs"]) - set(supplied))
    _require(
        not missing,
        f"harvest_step_refs names step reading(s) that were not supplied: {', '.join(missing)}",
    )
    return supplied


def _referenced_steps(block: dict, supplied: dict) -> list:
    return [supplied[digest] for digest in sorted(block["harvest_step_refs"])]


def _cross_check_candidate(block: dict, candidate: object) -> dict:
    """Both the business id and the exact reading must match; either alone is forgeable."""
    try:
        decision = cprep.validate_candidate_decision(candidate)
    except cprep.CampaignPreparationError as exc:
        raise HarvestPreparationError(f"candidate_decision is invalid: {exc}") from exc
    _require(
        decision[cprep.CANDIDATE_DECISION_ID_FIELD] == block["candidate_decision_id"],
        f"candidate_decision_id {block['candidate_decision_id']!r} does not match the supplied "
        f"decision {decision[cprep.CANDIDATE_DECISION_ID_FIELD]!r}",
    )
    _require(
        decision[RECORD_DIGEST_FIELD] == block["candidate_decision_ref"],
        f"candidate_decision_ref {block['candidate_decision_ref']!r} does not match the supplied "
        f"decision reading {decision[RECORD_DIGEST_FIELD]!r}",
    )
    for field in ("artifact_identity", "platform_class", "profile_variant"):
        _require(
            decision[field] == block[field],
            f"{field} does not match the supplied candidate decision: harvest_completion "
            f"{block[field]!r}, decision {decision[field]!r}",
        )
    return decision


def _index_evidence(evidence_records: object) -> dict:
    _require(
        isinstance(evidence_records, (list, tuple)),
        f"evidence_records must be a list, got {type(evidence_records).__name__}",
    )
    supplied: dict[str, dict] = {}
    for record in evidence_records:  # type: ignore[union-attr]
        try:
            validated = ev.validate_record(record)
        except ev.EvidenceContractError as exc:
            raise HarvestPreparationError(f"evidence_records holds an invalid record: {exc}") from exc
        record_id = validated[ev.RECORD_ID_FIELD]
        _require(record_id not in supplied, f"evidence_records supplies duplicate record_id {record_id}")
        supplied[record_id] = validated
    return supplied


def _index_manifests(block: dict, manifests: object) -> set:
    """Only a SEALED manifest can vouch for a record, and only a named one may be consulted."""
    _require(
        isinstance(manifests, (list, tuple)),
        f"manifests must be a list, got {type(manifests).__name__}",
    )
    digests: set = set()
    covered: set = set()
    for manifest in manifests:  # type: ignore[union-attr]
        try:
            validated = mf.validate_manifest(manifest)
        except mf.ManifestContractError as exc:
            raise HarvestPreparationError(f"manifests holds an invalid manifest: {exc}") from exc
        _require(
            validated["manifest_state"] == mf.STATE_SEALED,
            f"manifest {validated[mf.DIGEST_FIELD]} is {validated['manifest_state']}; only a "
            f"{mf.STATE_SEALED} manifest may vouch for evidence",
        )
        digest = validated[mf.DIGEST_FIELD]
        _require(digest not in digests, f"manifests supplies duplicate manifest_digest {digest}")
        digests.add(digest)
        covered |= set(validated["record_ids"])
    declared = set(block["evidence_manifest_refs"])
    unnamed = sorted(digests - declared)
    _require(
        not unnamed,
        f"manifests supplies manifest(s) the completion does not name: {', '.join(unnamed)}",
    )
    absent = sorted(declared - digests)
    _require(
        not absent,
        f"evidence_manifest_refs names manifest(s) that were not supplied: {', '.join(absent)}",
    )
    return covered


def _check_result_shape(result: dict, label: str, evidence: dict, source_class=None) -> None:
    kind, status = STATUS_EVIDENCE_SHAPE[result["status"]]
    for record_id in result["record_ids"]:
        record = evidence[record_id]
        _require(
            record["record_kind"] == kind,
            f"{label} claims {result['status']} but {record_id} is a {record['record_kind']}, "
            f"not a {kind}",
        )
        if status is not None:
            _require(
                record["status"] == status,
                f"{label} claims {result['status']} but {record_id} carries status "
                f"{record['status']!r}, not {status!r}",
            )
        if source_class is not None:
            _require(
                record.get("source_class") == source_class,
                f"{label} is the {source_class} result but {record_id} carries source_class "
                f"{record.get('source_class')!r}",
            )


def _check_exact_subject(result: dict, label: str, evidence: dict, artifact: str) -> None:
    """The admitted duty is discharged by real EXACT applicability, never by the label."""
    _require(
        result["status"] in EXACT_SUBJECT_STATUSES,
        f"an {cprep.ADMITTED} cell requires exact-subject evidence for {label}: status must be "
        f"one of {EXACT_SUBJECT_STATUSES}, got {result['status']!r}",
    )
    for record_id in result["record_ids"]:
        subject = evidence[record_id]["applicability"]["subject"]
        _require(
            subject["scope"] == "EXACT" and subject.get("artifact_identity") == artifact,
            f"an {cprep.ADMITTED} cell requires exact-subject evidence for {label}: {record_id} "
            f"applies to {subject!r}, not EXACT {artifact!r}",
        )


def _prove_completion(block: dict, steps, candidate, evidence_records, manifests) -> None:
    supplied_steps = _resolve_steps(block, steps)
    decision = _cross_check_candidate(block, candidate)
    evidence = _index_evidence(evidence_records)
    covered = _index_manifests(block, manifests)

    referenced = referenced_evidence_ids(block)
    unresolved = sorted(set(referenced) - set(evidence))
    _require(
        not unresolved,
        f"evidence_records does not supply referenced record(s): {', '.join(unresolved)}",
    )
    outside = sorted(set(referenced) - covered)
    _require(
        not outside,
        f"referenced record(s) are not carried by any supplied SEALED manifest: {', '.join(outside)}",
    )

    for source_class in sorted(SOURCE_CLASSES):
        result = block["source_class_results"][source_class]
        _check_result_shape(result, f"source_class_results.{source_class}", evidence, source_class)
    interaction = block["runtime_model_interaction_result"]
    _check_result_shape(interaction, "runtime_model_interaction_result", evidence)

    emitted: set = set()
    for step in _referenced_steps(block, supplied_steps):
        if step["knowledge_domain"] == DOMAIN_INTERACTION:
            emitted |= set(step["resulting_record_ids"])
    unemitted = sorted(set(interaction["record_ids"]) - emitted)
    _require(
        not unemitted,
        f"runtime_model_interaction_result names record(s) no referenced "
        f"{DOMAIN_INTERACTION} step emitted: {', '.join(unemitted)}",
    )

    _require(
        any(
            not is_stage_4_surface(step["acquisition_surface"])
            for step in _referenced_steps(block, supplied_steps)
        ),
        f"{COMPLETION_COMPLETE} cannot rest on stage-4 discovery leads alone; every referenced "
        f"step carries an acquisition_surface in {STAGE_4_SURFACES}",
    )

    if decision["decision"] != cprep.ADMITTED:
        return
    artifact = block["artifact_identity"]
    _check_exact_subject(
        block["source_class_results"]["known_issues"],
        "source_class_results.known_issues",
        evidence,
        artifact,
    )
    _check_exact_subject(interaction, "runtime_model_interaction_result", evidence, artifact)


def validate_harvest_completion(
    value: object, *, steps=None, candidate=None, evidence_records=None, manifests=None
) -> dict:
    """A COMPLETE verdict is a claim about records this one does not contain, so it may only
    be certified against all four dependency classes. BLOCKED validates on what is supplied."""
    block = _require_mapping(value, "harvest_completion")
    _validate_harvest_completion_body(block)

    stated_id = block[HARVEST_COMPLETION_ID_FIELD]
    _require_bare_id(stated_id, HARVEST_COMPLETION_ID_FIELD)
    computed = compute_harvest_completion_id(block)
    _require(
        stated_id == computed,
        f"{HARVEST_COMPLETION_ID_FIELD} does not reproduce from its identity inputs: "
        f"stated {stated_id!r}, computed {computed!r}",
    )
    stated_digest = block[RECORD_DIGEST_FIELD]
    _require_bare_id(stated_digest, RECORD_DIGEST_FIELD)
    computed_digest = compute_record_digest(block)
    _require(
        stated_digest == computed_digest,
        f"{RECORD_DIGEST_FIELD} does not reproduce from the record content: "
        f"stated {stated_digest!r}, computed {computed_digest!r}",
    )

    # Cross-checks last: a record must be internally coherent before it is compared to
    # anything else, so tampering is reported as tampering and not as a mismatch.
    supplied = {
        "candidate": candidate,
        "evidence_records": evidence_records,
        "manifests": manifests,
        "steps": steps,
    }
    if block["verdict"] == COMPLETION_COMPLETE:
        absent = [name for name in COMPLETION_DEPENDENCY_KINDS if supplied[name] is None]
        _require(
            not absent,
            f"{COMPLETION_COMPLETE} cannot be certified without the dependency class(es): "
            f"{', '.join(absent)}",
        )
        _prove_completion(block, steps, candidate, evidence_records, manifests)
        return block

    if steps is not None:
        _resolve_steps(block, steps)
    if candidate is not None:
        _cross_check_candidate(block, candidate)
    return block


def seal_harvest_completion(
    draft: object, *, steps=None, candidate=None, evidence_records=None, manifests=None
) -> dict:
    """Return a new record carrying both stamps. The draft is never mutated."""
    block = _require_mapping(draft, "harvest_completion")
    sealed = dict(block)
    sealed[HARVEST_COMPLETION_ID_FIELD] = None
    sealed[RECORD_DIGEST_FIELD] = None
    _validate_harvest_completion_body(sealed)
    sealed[HARVEST_COMPLETION_ID_FIELD] = compute_harvest_completion_id(sealed)
    sealed[RECORD_DIGEST_FIELD] = compute_record_digest(sealed)
    return validate_harvest_completion(
        sealed,
        steps=steps,
        candidate=candidate,
        evidence_records=evidence_records,
        manifests=manifests,
    )
