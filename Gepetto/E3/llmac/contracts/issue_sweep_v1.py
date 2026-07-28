# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Issue Sweep v1"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "E3.LlmacContracts.IssueSweepV1"
# FilePath: "Gepetto/E3/llmac/contracts/issue_sweep_v1.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-27"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The mandatory issue/PR sweep as a machine-checkable record: canonical runtime tracker,
#   open-and-closed state scope, the five closed query classes, and per-class proof that
#   every declared term was literally searched by a referenced Stage-2 issue step.
# Version: "0.1.0"
# DocID: "9a728d8fdda1b94ef0e449339f4b777d990cd2c74fc021e4048a2866603deee9"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.CampaignPreparationV1", "E3.LlmacContracts.HarvestStepV1", "E3.LlmacContracts.ManifestV2", "E3.LlmacContracts.SubjectPrimitives", "E3.LlmacContracts.Vocabulary", "E3.Llmac.Identity"]
# DependsOn: []
# ---

"""A sweep claims five specific searches ran against one tracker over open and closed
issues. Each searched class must name Stage-2 steps whose captured queries literally contain
its terms, so the claim is checked against telemetry rather than taken on the record's word.
No search runs here; the module reads what a harvester already did.
"""

from __future__ import annotations

import re
from datetime import datetime
from types import MappingProxyType

from Gepetto.E3.llmac.contracts import campaign_preparation_v1 as cprep
from Gepetto.E3.llmac.contracts import harvest_step_v1 as hs
from Gepetto.E3.llmac.contracts import manifest_v2 as mf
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


class IssueSweepError(ValueError):
    pass


ISSUE_SWEEP_SCHEMA_VERSION = 1

RECORD_DIGEST_FIELD = cprep.RECORD_DIGEST_FIELD
RECORD_DIGEST_RULE = cprep.RECORD_DIGEST_RULE
ISSUE_SWEEP_ID_FIELD = "issue_sweep_id"
ISSUE_SWEEP_ID_RULE = "llmac-issue-sweep-id@v1"

ISSUE_SWEEP_FIELDS = (
    "issue_sweep_schema_version",
    ISSUE_SWEEP_ID_FIELD,
    RECORD_DIGEST_FIELD,
    "supersedes",
    "artifact_identity",
    "runtime_target",
    "platform_class",
    "profile_variant",
    "candidate_decision_id",
    "candidate_decision_ref",
    "runtime_tracker_ref",
    "artifact_tracker_refs",
    "state_scope",
    "searched_fields",
    "query_class_results",
    "harvest_step_refs",
    "searched_at",
    "verdict",
    "terminal_blocker",
)

# Reading refs and per-class results are content, not identity: a re-run of the same sweep
# scope is a new reading of one sweep, not a different sweep.
ISSUE_SWEEP_IDENTITY_FIELDS = (
    "artifact_identity",
    "runtime_target",
    "platform_class",
    "profile_variant",
    "candidate_decision_id",
    "issue_sweep_schema_version",
)

RUNTIME_TRACKERS = MappingProxyType({
    "vllm": "github:vllm-project/vllm",
    "trtllm": "github:NVIDIA/TensorRT-LLM",
    "sglang": "github:sgl-project/sglang",
})

STATE_SCOPE_OPEN_AND_CLOSED = "OPEN_AND_CLOSED"
SEARCHED_FIELDS = ("body", "title")

QUERY_CLASS_EXACT_ARTIFACT = "EXACT_ARTIFACT"
QUERY_CLASS_MODEL_FAMILY_ARCHITECTURE = "MODEL_FAMILY_ARCHITECTURE"
QUERY_CLASS_QUANTIZATION_BUILD = "QUANTIZATION_BUILD"
QUERY_CLASS_PLATFORM_SILICON = "PLATFORM_SILICON"
QUERY_CLASS_RUNTIME_VERSION_IMAGE = "RUNTIME_VERSION_IMAGE"
QUERY_CLASSES = (
    QUERY_CLASS_EXACT_ARTIFACT,
    QUERY_CLASS_MODEL_FAMILY_ARCHITECTURE,
    QUERY_CLASS_QUANTIZATION_BUILD,
    QUERY_CLASS_PLATFORM_SILICON,
    QUERY_CLASS_RUNTIME_VERSION_IMAGE,
)
# Only the runtime build may be unsearchable: a tracker that cannot be queried by image tag
# is a property of the tracker, while the other four are properties of the subject.
MANDATORY_QUERY_CLASSES = tuple(
    name for name in QUERY_CLASSES if name != QUERY_CLASS_RUNTIME_VERSION_IMAGE
)

STATUS_SEARCHED = "SEARCHED"
STATUS_NOT_SEARCHABLE = "NOT_SEARCHABLE"
QUERY_CLASS_STATUSES = (STATUS_NOT_SEARCHABLE, STATUS_SEARCHED)
QUERY_CLASS_RESULT_FIELDS = ("status", "terms", "step_refs", "reason")

REQUIRED_STEP_SEARCH_STAGE = hs.STAGE_ISSUE_TRACKER
REQUIRED_STEP_SURFACE = "OFFICIAL_ISSUE_OR_PR"
REQUIRED_STEP_SOURCE_CLASS = "known_issues"

SWEEP_COMPLETE = "COMPLETE"
SWEEP_BLOCKED = "BLOCKED"
SWEEP_VERDICTS = (SWEEP_BLOCKED, SWEEP_COMPLETE)
# A sweep is blocked by an unreachable tracker or by missing exact identity, never by a
# profile, catalog or device concern it has no view of.
SWEEP_TERMINAL_BLOCKERS = ("BLOCKED_ENVIRONMENT", "BLOCKED_EVIDENCE")

SWEEP_DEPENDENCY_KINDS = ("candidate", "steps")

_TOKEN_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._+-]*\Z")
_TRACKER_RE = re.compile(r"\Agithub:[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*\Z")
_RFC3339_RE = re.compile(r"\A\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z\Z")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise IssueSweepError(message)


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


def _require_tracker(value: object, label: str) -> str:
    _require(
        isinstance(value, str) and bool(_TRACKER_RE.fullmatch(value)),
        f"{label} must be a github:<owner>/<repo> tracker reference, got {value!r}",
    )
    return value  # type: ignore[return-value]


def _require_bare_id(value: object, label: str) -> str:
    try:
        return validate_id(value)
    except IdValidationError as exc:
        raise IssueSweepError(f"{label} must be a bare sha256 id: {exc}") from exc


def _require_choice(value: object, allowed: tuple, label: str) -> object:
    _require(value in allowed, f"{label} must be one of {allowed}, got {value!r}")
    return value


def _require_canonical(value: object, label: str) -> object:
    try:
        canonical_bytes(value)
    except CanonicalizationError as exc:
        raise IssueSweepError(f"{label} is not canonicalizable: {exc}") from exc
    return value


def _require_utc_timestamp(value: object, label: str) -> str:
    _require(
        isinstance(value, str) and bool(_RFC3339_RE.fullmatch(value)),
        f"{label} must be UTC RFC3339 at second precision ending in Z, got {value!r}",
    )
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")  # type: ignore[arg-type]
    except ValueError as exc:
        raise IssueSweepError(f"{label} is not a real UTC instant: {value!r} ({exc})") from exc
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
        raise IssueSweepError(f"{label} is not a valid artifact identity: {value!r} ({exc})") from exc
    _require(
        value == canonical,
        f"{label} must already be canonical: got {value!r}, canonical is {canonical!r}",
    )
    return canonical


def _validate_runtime_target(value: object, label: str = "runtime_target") -> dict:
    try:
        return mf.validate_runtime_target(value, label)
    except mf.ManifestContractError as exc:
        raise IssueSweepError(str(exc)) from exc


record_content = cprep.record_content
compute_record_digest = cprep.compute_record_digest


def issue_sweep_identity_content(sweep: dict) -> dict:
    """Rule llmac-issue-sweep-id@v1: the exact scope the sweep was run for."""
    block = _require_mapping(sweep, "issue_sweep")
    missing = [name for name in ISSUE_SWEEP_IDENTITY_FIELDS if name not in block]
    _require(not missing, f"issue_sweep missing identity input(s): {', '.join(missing)}")
    return {name: block[name] for name in ISSUE_SWEEP_IDENTITY_FIELDS}


def compute_issue_sweep_id(sweep: dict) -> str:
    return sha256_id(issue_sweep_identity_content(sweep))


def canonical_runtime_tracker(runtime_family: object) -> str:
    tracker = RUNTIME_TRACKERS.get(runtime_family)  # type: ignore[arg-type]
    _require(
        tracker is not None,
        f"no canonical issue tracker for runtime family {runtime_family!r}; known families "
        f"are {tuple(RUNTIME_TRACKERS)}",
    )
    return tracker  # type: ignore[return-value]


def validate_query_class_result(value: object, label: str) -> dict:
    """A searched class points at the steps that ran it; an unsearchable one explains itself."""
    block = _require_mapping(value, label)
    _require_exact_fields(block, QUERY_CLASS_RESULT_FIELDS, label)
    status = _require_choice(block["status"], QUERY_CLASS_STATUSES, f"{label}.status")
    _require_sorted_unique_strings(block["terms"], f"{label}.terms", allow_empty=False)
    _require_sorted_unique_ids(block["step_refs"], f"{label}.step_refs")
    if status == STATUS_SEARCHED:
        _require(bool(block["step_refs"]), f"{label} is {STATUS_SEARCHED} and requires step_refs")
        _require(
            block["reason"] is None,
            f"{label} is {STATUS_SEARCHED} and forbids a reason, got {block['reason']!r}",
        )
    else:
        _require(
            not block["step_refs"],
            f"{label} is {STATUS_NOT_SEARCHABLE} and forbids step_refs, got {block['step_refs']!r}",
        )
        _require_text(block["reason"], f"{label}.reason")
    return block


def validate_query_class_results(value: object, label: str = "query_class_results") -> dict:
    """Exactly the five closed classes; a missing class is an unrun search."""
    block = _require_mapping(value, label)
    _require_exact_fields(block, tuple(sorted(QUERY_CLASSES)), label)
    for query_class in sorted(QUERY_CLASSES):
        validate_query_class_result(block[query_class], f"{label}.{query_class}")
    for query_class in MANDATORY_QUERY_CLASSES:
        _require(
            block[query_class]["status"] == STATUS_SEARCHED,
            f"{label}.{query_class} must be {STATUS_SEARCHED}; only "
            f"{QUERY_CLASS_RUNTIME_VERSION_IMAGE} may be {STATUS_NOT_SEARCHABLE}",
        )
    return block


def referenced_step_digests(sweep: dict) -> list:
    found: set = set()
    for query_class in sorted(QUERY_CLASSES):
        found |= set(sweep["query_class_results"][query_class]["step_refs"])
    return sorted(found)


def _validate_issue_sweep_body(block: dict) -> dict:
    _require_exact_fields(block, ISSUE_SWEEP_FIELDS, "issue_sweep")
    _require_canonical(block, "issue_sweep")
    _require(
        type(block["issue_sweep_schema_version"]) is int
        and block["issue_sweep_schema_version"] == ISSUE_SWEEP_SCHEMA_VERSION,
        f"issue_sweep_schema_version must be {ISSUE_SWEEP_SCHEMA_VERSION}, got "
        f"{block['issue_sweep_schema_version']!r}",
    )
    if block["supersedes"] is not None:
        _require_bare_id(block["supersedes"], "supersedes")

    artifact = _canonical_artifact(block["artifact_identity"], "artifact_identity")
    target = _validate_runtime_target(block["runtime_target"])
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

    expected = canonical_runtime_tracker(target["runtime_family"])
    _require_tracker(block["runtime_tracker_ref"], "runtime_tracker_ref")
    _require(
        block["runtime_tracker_ref"] == expected,
        f"runtime_tracker_ref must be the canonical tracker for {target['runtime_family']!r}: "
        f"expected {expected!r}, got {block['runtime_tracker_ref']!r}",
    )
    _require(
        isinstance(block["artifact_tracker_refs"], list),
        f"artifact_tracker_refs must be a list, got {type(block['artifact_tracker_refs']).__name__}",
    )
    for index, entry in enumerate(block["artifact_tracker_refs"]):
        _require_tracker(entry, f"artifact_tracker_refs[{index}]")
    _require_sorted_unique_strings(
        block["artifact_tracker_refs"], "artifact_tracker_refs", allow_empty=True
    )

    _require(
        block["state_scope"] == STATE_SCOPE_OPEN_AND_CLOSED,
        f"state_scope must be {STATE_SCOPE_OPEN_AND_CLOSED}, got {block['state_scope']!r}",
    )
    _require(
        block["searched_fields"] == list(SEARCHED_FIELDS),
        f"searched_fields must be {list(SEARCHED_FIELDS)}, got {block['searched_fields']!r}",
    )
    validate_query_class_results(block["query_class_results"])
    _require_sorted_unique_ids(block["harvest_step_refs"], "harvest_step_refs")
    # Equality, not containment: a listed step no class used would be an unaccounted search.
    _require(
        block["harvest_step_refs"] == referenced_step_digests(block),
        f"harvest_step_refs must equal the union of the query-class step_refs: listed "
        f"{block['harvest_step_refs']!r}, used {referenced_step_digests(block)!r}",
    )
    _require_utc_timestamp(block["searched_at"], "searched_at")

    verdict = _require_choice(block["verdict"], SWEEP_VERDICTS, "verdict")
    if verdict == SWEEP_COMPLETE:
        _require(
            block["terminal_blocker"] is None,
            f"{SWEEP_COMPLETE} forbids a terminal_blocker, got {block['terminal_blocker']!r}",
        )
        _require(
            bool(block["harvest_step_refs"]),
            f"{SWEEP_COMPLETE} requires at least one harvest_step_ref",
        )
    else:
        _require_choice(block["terminal_blocker"], SWEEP_TERMINAL_BLOCKERS, "terminal_blocker")
    return block


def _cross_check_candidate(block: dict, candidate: object) -> dict:
    try:
        decision = cprep.validate_candidate_decision(candidate)
    except cprep.CampaignPreparationError as exc:
        raise IssueSweepError(f"candidate_decision is invalid: {exc}") from exc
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
            f"{field} does not match the supplied candidate decision: issue_sweep "
            f"{block[field]!r}, decision {decision[field]!r}",
        )
    return decision


def _prove_query_class(block: dict, query_class: str, supplied: dict) -> None:
    """Every declared term must appear literally in a captured query of a backing step.

    Exact and case-sensitive by contract: a sweep records what was typed, so anything looser
    would let a near-miss query stand in for the search that was actually claimed.
    """
    result = block["query_class_results"][query_class]
    if result["status"] != STATUS_SEARCHED:
        return
    queries = [
        query
        for digest in sorted(result["step_refs"])
        for query in supplied[digest]["queries_or_argv"]
    ]
    unsearched = sorted(
        term for term in result["terms"] if not any(term in query for query in queries)
    )
    _require(
        not unsearched,
        f"query_class_results.{query_class} declares term(s) no backing step searched: "
        f"{', '.join(unsearched)}",
    )


def _cross_check_steps(block: dict, steps: object) -> dict:
    """Every backing step must be a Stage-2 issue search bound to this sweep's subject."""
    try:
        supplied = hs.validate_referenced_steps(block["harvest_step_refs"], steps)
    except hs.HarvestStepError as exc:
        raise IssueSweepError(f"harvest steps are invalid: {exc}") from exc

    artifact = block["artifact_identity"]
    family = block["runtime_target"]["subject_ref"]["model_family"]
    for digest in sorted(block["harvest_step_refs"]):
        step = supplied[digest]
        label = f"harvest step {digest}"
        _require(
            step["search_stage"] == REQUIRED_STEP_SEARCH_STAGE,
            f"{label} is search_stage {step['search_stage']!r}; a sweep is backed only by "
            f"stage-{REQUIRED_STEP_SEARCH_STAGE} steps",
        )
        _require(
            step["acquisition_surface"] == REQUIRED_STEP_SURFACE,
            f"{label} carries acquisition_surface {step['acquisition_surface']!r}, "
            f"not {REQUIRED_STEP_SURFACE!r}",
        )
        _require(
            step["source_class"] == REQUIRED_STEP_SOURCE_CLASS,
            f"{label} carries source_class {step['source_class']!r}, "
            f"not {REQUIRED_STEP_SOURCE_CLASS!r}",
        )
        _require(
            cprep.any_selector_matches(step["selector"], artifact, family),
            f"{label} searched a subject this sweep is not bound to: no selector matches "
            f"{artifact!r} / {family!r}",
        )
        _require(
            block["searched_at"] >= step["completed_at"],
            f"searched_at {block['searched_at']!r} precedes {label}, which completed at "
            f"{step['completed_at']!r}",
        )

    for query_class in sorted(QUERY_CLASSES):
        _prove_query_class(block, query_class, supplied)
    return supplied


def validate_issue_sweep(value: object, *, candidate=None, steps=None) -> dict:
    """A COMPLETE sweep is a claim about records it does not contain, so it may only be
    certified against both dependency classes. BLOCKED validates on what is supplied."""
    block = _require_mapping(value, "issue_sweep")
    _validate_issue_sweep_body(block)

    stated_id = block[ISSUE_SWEEP_ID_FIELD]
    _require_bare_id(stated_id, ISSUE_SWEEP_ID_FIELD)
    computed = compute_issue_sweep_id(block)
    _require(
        stated_id == computed,
        f"{ISSUE_SWEEP_ID_FIELD} does not reproduce from its identity inputs: "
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
    supplied = {"candidate": candidate, "steps": steps}
    if block["verdict"] == SWEEP_COMPLETE:
        absent = [name for name in SWEEP_DEPENDENCY_KINDS if supplied[name] is None]
        _require(
            not absent,
            f"{SWEEP_COMPLETE} cannot be certified without the dependency class(es): "
            f"{', '.join(absent)}",
        )
        _cross_check_candidate(block, candidate)
        _cross_check_steps(block, steps)
        return block

    if candidate is not None:
        _cross_check_candidate(block, candidate)
    if steps is not None:
        _cross_check_steps(block, steps)
    elif block["harvest_step_refs"]:
        _require(False, "harvest_step_refs are named but no steps were supplied")
    return block


def seal_issue_sweep(draft: object, *, candidate=None, steps=None) -> dict:
    """Return a new record carrying both stamps. The draft is never mutated."""
    block = _require_mapping(draft, "issue_sweep")
    sealed = dict(block)
    sealed[ISSUE_SWEEP_ID_FIELD] = None
    sealed[RECORD_DIGEST_FIELD] = None
    _validate_issue_sweep_body(sealed)
    sealed[ISSUE_SWEEP_ID_FIELD] = compute_issue_sweep_id(sealed)
    sealed[RECORD_DIGEST_FIELD] = compute_record_digest(sealed)
    return validate_issue_sweep(sealed, candidate=candidate, steps=steps)
