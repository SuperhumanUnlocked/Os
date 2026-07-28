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
#   Harvest Completion. A COMPLETE verdict is proved against supplied Steps, Candidate,
#   Evidence Records, SEALED manifests and Issue Sweep: summary statuses are checked against
#   actual Evidence shape and reach, and the admitted duty against EXACT applicability.
# Version: "0.1.0"
# DocID: "69e65694ad270ccdc4e89cd96c788ec9f9ef0ab1af04b63669bbb4f80a849e81"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.CampaignPreparationV1", "E3.LlmacContracts.EvidenceV2", "E3.LlmacContracts.HarvestStepV1", "E3.LlmacContracts.IssueSweepV1", "E3.LlmacContracts.ManifestV2", "E3.LlmacContracts.SubjectPrimitives", "E3.LlmacContracts.Vocabulary", "E3.Llmac.Identity"]
# DependsOn: []
# ---

"""A summary status is a claim about Evidence Records, so COMPLETE is never taken on the
summary's word: the records are handed in and the label is checked against their actual
shape, source class and reach. A BLOCKED reading need not be complete, but whatever it does
claim is held to the same truth. Effective truth stays in AP-3; no conflict is resolved here.
"""

from __future__ import annotations

import re
from datetime import datetime
from types import MappingProxyType

from Gepetto.E3.llmac.contracts import campaign_preparation_v1 as cprep
from Gepetto.E3.llmac.contracts import evidence_v2 as ev
from Gepetto.E3.llmac.contracts import harvest_step_v1 as hs
from Gepetto.E3.llmac.contracts import issue_sweep_v1 as iss
from Gepetto.E3.llmac.contracts import manifest_v2 as mf
from Gepetto.E3.llmac.contracts.subject_primitives import (
    PrimitiveValidationError,
    canonical_artifact_identity,
)
from Gepetto.E3.llmac.contracts.vocabulary import PLATFORMS, SOURCE_CLASSES
from Gepetto.E3.llmac.identity import (
    CanonicalizationError,
    IdValidationError,
    canonical_bytes,
    sha256_id,
    validate_id,
)


class HarvestPreparationError(ValueError):
    pass


HARVEST_COMPLETION_SCHEMA_VERSION = 1

RECORD_DIGEST_FIELD = cprep.RECORD_DIGEST_FIELD
RECORD_DIGEST_RULE = cprep.RECORD_DIGEST_RULE
HARVEST_COMPLETION_ID_FIELD = "harvest_completion_id"
HARVEST_COMPLETION_ID_RULE = "llmac-harvest-completion-id@v1"

DOMAIN_INTERACTION = hs.DOMAIN_INTERACTION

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
COMPLETION_DEPENDENCY_KINDS = (
    "candidate",
    "evidence_records",
    "issue_sweep",
    "manifests",
    "steps",
)

# What a harvest can actually conclude. Profile, catalog, device, storage, descriptor and
# candidacy are cell concerns a harvest has no view of, so they are not available here.
COMPLETION_TERMINAL_BLOCKERS = ("BLOCKED_CONFLICT", "BLOCKED_ENVIRONMENT", "BLOCKED_EVIDENCE")

# A blocked sweep fixes the completion's own blocker: the harvest stopped for that reason.
BLOCKER_BY_SWEEP_BLOCKER = MappingProxyType({
    "BLOCKED_ENVIRONMENT": "BLOCKED_ENVIRONMENT",
    "BLOCKED_EVIDENCE": "BLOCKED_EVIDENCE",
})

_TOKEN_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._+-]*\Z")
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


def _require_bare_id(value: object, label: str) -> str:
    try:
        return validate_id(value)
    except IdValidationError as exc:
        raise HarvestPreparationError(f"{label} must be a bare sha256 id: {exc}") from exc


def _require_choice(value: object, allowed: tuple, label: str) -> object:
    _require(value in allowed, f"{label} must be one of {allowed}, got {value!r}")
    return value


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
    except PrimitiveValidationError as exc:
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


record_content = cprep.record_content
compute_record_digest = cprep.compute_record_digest


def harvest_completion_identity_content(completion: dict) -> dict:
    """Rule llmac-harvest-completion-id@v1: the exact scope the harvest was performed for."""
    block = _require_mapping(completion, "harvest_completion")
    missing = [name for name in HARVEST_COMPLETION_IDENTITY_FIELDS if name not in block]
    _require(not missing, f"harvest_completion missing identity input(s): {', '.join(missing)}")
    return {name: block[name] for name in HARVEST_COMPLETION_IDENTITY_FIELDS}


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
    _require(
        type(block["harvest_completion_schema_version"]) is int
        and block["harvest_completion_schema_version"] == HARVEST_COMPLETION_SCHEMA_VERSION,
        f"harvest_completion_schema_version must be {HARVEST_COMPLETION_SCHEMA_VERSION}, got "
        f"{block['harvest_completion_schema_version']!r}",
    )
    if block["supersedes"] is not None:
        _require_bare_id(block["supersedes"], "supersedes")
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
        _require_bare_id(block["issue_sweep_ref"], "issue_sweep_ref")
    validate_source_class_result(
        block["runtime_model_interaction_result"], "runtime_model_interaction_result"
    )
    _require_sorted_unique_ids(block["conflict_refs"], "conflict_refs")
    _require_sorted_unique_strings(
        block["unresolved_profile_questions"], "unresolved_profile_questions"
    )

    verdict = _require_choice(block["verdict"], COMPLETION_VERDICTS, "verdict")
    if verdict == COMPLETION_BLOCKED:
        _require_choice(block["terminal_blocker"], COMPLETION_TERMINAL_BLOCKERS, "terminal_blocker")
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


# ----------------------------------------------------------------- dependency resolution
def _resolve_steps(block: dict, steps: object) -> dict:
    """Steps are addressed by record_digest: a business id names the search, not the reading."""
    try:
        return hs.validate_referenced_steps(block["harvest_step_refs"], steps)
    except hs.HarvestStepError as exc:
        raise HarvestPreparationError(str(exc)) from exc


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


def _index_manifests(block: dict, manifests: object, *, strict: bool = True) -> set:
    """Only a SEALED manifest can vouch for a record, and only a named one may be consulted.

    `strict` closes the set both ways for COMPLETE. A blocked reading is validated against
    whatever the caller happens to hold, so an extra manifest there is not its defect.
    """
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
    if strict:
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


def _check_evidence_reach(block: dict, evidence: dict, covered: set) -> None:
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


def _check_applicability(record: dict, record_id: str, label: str, block: dict) -> None:
    """A record that does not reach this exact Runtime Target cannot answer for its cell."""
    _require(
        mf.applicability_covers_target(
            record["applicability"], block["runtime_target"], block["platform_class"]
        ),
        f"{label} names {record_id}, whose applicability does not reach runtime_target "
        f"{block['runtime_target']['runtime_family']} {block['runtime_target']['runtime_version']} "
        f"on {block['platform_class']}",
    )


def _check_result_shape(result: dict, label: str, evidence: dict, block: dict, source_class=None) -> None:
    kind, status = STATUS_EVIDENCE_SHAPE[result["status"]]
    for record_id in result["record_ids"]:
        record = evidence[record_id]
        _check_applicability(record, record_id, label, block)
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


def _check_all_result_shapes(block: dict, evidence: dict) -> None:
    for source_class in sorted(SOURCE_CLASSES):
        _check_result_shape(
            block["source_class_results"][source_class],
            f"source_class_results.{source_class}",
            evidence,
            block,
            source_class,
        )
    _check_result_shape(
        block["runtime_model_interaction_result"],
        "runtime_model_interaction_result",
        evidence,
        block,
    )


def _check_conflict_applicability(block: dict, evidence: dict) -> None:
    """A conflict is only this cell's conflict if it reaches this cell's Runtime Target.

    Same rule as the result slots, no extra one: kind, source class, status and resolution
    stay out, because a conflict is recorded here to remain visible, not to be adjudicated.
    """
    for record_id in block["conflict_refs"]:
        _check_applicability(evidence[record_id], record_id, "conflict_refs", block)


def _check_interaction_emission(block: dict, supplied_steps: dict) -> None:
    emitted: set = set()
    for step in _referenced_steps(block, supplied_steps):
        if step["knowledge_domain"] == DOMAIN_INTERACTION:
            emitted |= set(step["resulting_record_ids"])
    unemitted = sorted(set(block["runtime_model_interaction_result"]["record_ids"]) - emitted)
    _require(
        not unemitted,
        f"runtime_model_interaction_result names record(s) no referenced "
        f"{DOMAIN_INTERACTION} step emitted: {', '.join(unemitted)}",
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


def _cross_check_issue_sweep(block: dict, issue_sweep: object, candidate, steps) -> dict:
    """The sweep must be the one this completion names, over this exact scope, certified
    against the same Candidate and step readings the completion was."""
    try:
        sweep = iss.validate_issue_sweep(issue_sweep, candidate=candidate, steps=steps)
    except iss.IssueSweepError as exc:
        raise HarvestPreparationError(f"issue_sweep is invalid: {exc}") from exc
    _require(
        sweep[RECORD_DIGEST_FIELD] == block["issue_sweep_ref"],
        f"issue_sweep_ref {block['issue_sweep_ref']!r} does not match the supplied sweep reading "
        f"{sweep[RECORD_DIGEST_FIELD]!r}",
    )
    for field in ("artifact_identity", "platform_class", "profile_variant", "candidate_decision_id"):
        _require(
            sweep[field] == block[field],
            f"{field} does not match the supplied issue sweep: harvest_completion "
            f"{block[field]!r}, sweep {sweep[field]!r}",
        )
    _require(
        sweep["candidate_decision_ref"] == block["candidate_decision_ref"],
        f"candidate_decision_ref does not match the supplied issue sweep: harvest_completion "
        f"{block['candidate_decision_ref']!r}, sweep {sweep['candidate_decision_ref']!r}",
    )
    _require(
        sweep["runtime_target"] == block["runtime_target"],
        "runtime_target does not match the supplied issue sweep",
    )
    uncited = sorted(set(sweep["harvest_step_refs"]) - set(block["harvest_step_refs"]))
    _require(
        not uncited,
        f"the issue sweep is backed by step reading(s) this completion does not cite: "
        f"{', '.join(uncited)}",
    )

    if sweep["verdict"] == iss.SWEEP_COMPLETE:
        return sweep
    _require(
        block["verdict"] == COMPLETION_BLOCKED,
        f"a {iss.SWEEP_BLOCKED} issue sweep may only be referenced by a {COMPLETION_BLOCKED} "
        f"harvest completion, got {block['verdict']!r}",
    )
    expected = BLOCKER_BY_SWEEP_BLOCKER[sweep["terminal_blocker"]]
    _require(
        block["terminal_blocker"] == expected,
        f"a sweep blocked by {sweep['terminal_blocker']!r} requires terminal_blocker "
        f"{expected!r}, got {block['terminal_blocker']!r}",
    )
    return sweep


# ----------------------------------------------------------------- certification
def _prove_completion(block: dict, steps, candidate, evidence_records, manifests, issue_sweep) -> None:
    # Step-derived checks first: they answer "was this search plan capable of completing",
    # which is prior to anything the evidence or the sweep can say.
    supplied_steps = _resolve_steps(block, steps)
    _require(
        any(not hs.is_discovery_lead(step) for step in _referenced_steps(block, supplied_steps)),
        f"{COMPLETION_COMPLETE} cannot rest on stage-{hs.STAGE_DISCOVERY_LEAD} discovery leads "
        "alone; every referenced step is one",
    )
    _check_interaction_emission(block, supplied_steps)

    decision = _cross_check_candidate(block, candidate)
    evidence = _index_evidence(evidence_records)
    covered = _index_manifests(block, manifests)
    _check_evidence_reach(block, evidence, covered)
    _check_conflict_applicability(block, evidence)
    _cross_check_issue_sweep(block, issue_sweep, candidate, steps)
    _check_all_result_shapes(block, evidence)

    if decision["decision"] != cprep.ADMITTED:
        return
    artifact = block["artifact_identity"]
    _check_exact_subject(
        block["source_class_results"]["known_issues"],
        "source_class_results.known_issues",
        evidence,
        artifact,
    )
    _check_exact_subject(
        block["runtime_model_interaction_result"],
        "runtime_model_interaction_result",
        evidence,
        artifact,
    )


def _check_blocked_dependencies(block: dict, steps, candidate, evidence_records, manifests, issue_sweep) -> None:
    """A blocked reading need not be complete, but whatever it does claim must be true: a
    dangling ref or a fabricated summary is a defect at any verdict."""
    supplied_steps = None
    if steps is not None:
        supplied_steps = _resolve_steps(block, steps)
    elif block["harvest_step_refs"]:
        _require(False, "harvest_step_refs are named but no steps were supplied")

    if candidate is not None:
        _cross_check_candidate(block, candidate)

    referenced = referenced_evidence_ids(block)
    if evidence_records is not None or manifests is not None:
        _require(
            evidence_records is not None and manifests is not None,
            "evidence_records and manifests must be supplied together; one alone cannot "
            "resolve a referenced record",
        )
        evidence = _index_evidence(evidence_records)
        covered = _index_manifests(block, manifests, strict=False)
        _check_evidence_reach(block, evidence, covered)
        _check_conflict_applicability(block, evidence)
        _check_all_result_shapes(block, evidence)
    elif referenced:
        _require(
            False,
            f"{len(referenced)} evidence record(s) are referenced but no evidence_records or "
            "manifests were supplied",
        )

    if supplied_steps is not None:
        _check_interaction_emission(block, supplied_steps)

    # Keyed on the ref, not on what the caller holds: a blocked reading that names no sweep
    # is not answerable for one that happens to be in the same dependency set.
    if block["issue_sweep_ref"] is not None:
        _require(
            issue_sweep is not None,
            "issue_sweep_ref is named but no issue_sweep was supplied",
        )
        _cross_check_issue_sweep(block, issue_sweep, candidate, steps)


def validate_harvest_completion(
    value: object,
    *,
    steps=None,
    candidate=None,
    evidence_records=None,
    manifests=None,
    issue_sweep=None,
) -> dict:
    """A COMPLETE verdict is a claim about records this one does not contain, so it may only
    be certified against all five dependency classes. BLOCKED keeps partial results, but
    every reference it does carry must still resolve against what is supplied."""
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
        "issue_sweep": issue_sweep,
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
        _prove_completion(block, steps, candidate, evidence_records, manifests, issue_sweep)
        return block

    _check_blocked_dependencies(
        block, steps, candidate, evidence_records, manifests, issue_sweep
    )
    return block


def seal_harvest_completion(
    draft: object,
    *,
    steps=None,
    candidate=None,
    evidence_records=None,
    manifests=None,
    issue_sweep=None,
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
        issue_sweep=issue_sweep,
    )
