# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Campaign Cell v1"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "E3.LlmacContracts.CampaignCellV1"
# FilePath: "Gepetto/E3/llmac/contracts/campaign_cell_v1.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-27"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Campaign Cell Preparation: cell identity over the exact Runtime Target, exact Column
#   baseline/deviation binding with closed subject-selector matching, and a CELL_READY gate
#   that re-proves the Harvest Completion against the same dependency records.
# Version: "0.1.0"
# DocID: "4a230c0c45dadc2e413c6068880e2d4445d26cf6bf2a809277e4e9ead27e581e"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.CampaignPreparationV1", "E3.LlmacContracts.HarvestPreparationV1", "E3.LlmacContracts.ManifestV2", "E3.LlmacContracts.ProfileV1", "E3.Llmac.Identity", "E3.Llmac.Subjects"]
# DependsOn: []
# ---

"""A cell binds one artifact to one image the Column actually froze. Both halves are
checked against supplied records: the business id says which object, the reading ref says
which version of it, and CELL_READY re-proves the Completion rather than trusting its stamp.
"""

from __future__ import annotations

import re

from Gepetto.E3.llmac.contracts import campaign_preparation_v1 as cprep
from Gepetto.E3.llmac.contracts import harvest_preparation_v1 as hp
from Gepetto.E3.llmac.contracts import manifest_v2 as mf
from Gepetto.E3.llmac.contracts import profile_v1 as pf
from Gepetto.E3.llmac.identity import (
    CanonicalizationError,
    IdValidationError,
    canonical_bytes,
    sha256_id,
    validate_id,
)
from Gepetto.E3.llmac.subjects import SubjectValidationError, canonical_artifact_identity


class CampaignCellError(ValueError):
    pass


CELL_SCHEMA_VERSION = 1

RECORD_DIGEST_FIELD = cprep.RECORD_DIGEST_FIELD
RECORD_DIGEST_RULE = cprep.RECORD_DIGEST_RULE
CELL_ID_FIELD = "cell_id"
CELL_ID_RULE = "llmac-cell-id@v1"

CELL_FIELDS = (
    "cell_schema_version",
    CELL_ID_FIELD,
    RECORD_DIGEST_FIELD,
    "supersedes",
    "column_id",
    "column_ref",
    "candidate_decision_id",
    "candidate_decision_ref",
    "artifact_identity",
    "runtime_target",
    "profile_variant",
    "effective_evidence_view_ref",
    "harvest_completion_ref",
    "conflict_refs",
    "known_confounders",
    "hypothesis_refs",
    "profile_input",
    "retry_option_set",
    "device_descriptor_ref",
    "storage_observation_ref",
    "verdict",
    "blockers",
)

# Reading refs stay out: which exact Column and Candidate reading a cell was prepared
# against is content, not identity. The cell identity persists across H1/H2/H3.
CELL_IDENTITY_FIELDS = (
    "column_id",
    "artifact_identity",
    "runtime_target",
    "profile_variant",
    "cell_schema_version",
)

# Named for a pointed error; the exact field set would reject them anyway. Each belongs to
# a record the cell joins by cell_id, never to the cell specification itself.
FORBIDDEN_CELL_FIELDS = (
    "active_hypothesis_id",
    "attempt_events",
    "attempts",
    "budget_remaining",
    "catalog_binding_ref",
    "evaluator_binding_ref",
    "handoff",
    "handoff_id",
    "hypothesis_authorization_ref",
    "prepared_run",
    "profile_record_id",
    "resolved_launch_ref",
    "startup_profile_hash",
    "state",
    "status",
    "task_binding_ref",
    "updated_at",
    "visit",
)
FORBIDDEN_CELL_PREFIXES = ("future_",)

CELL_READY = "CELL_READY"
CELL_BLOCKERS = hp.CELL_BLOCKERS
CELL_VERDICTS = (CELL_READY,) + CELL_BLOCKERS

CELL_DEPENDENCY_KINDS = (
    "candidate",
    "column",
    "completion",
    "evidence_records",
    "manifests",
    "steps",
)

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

CELL_NULLABLE_REFS = ("device_descriptor_ref", "storage_observation_ref")
CELL_READY_REQUIRED_REFS = ("device_descriptor_ref", "storage_observation_ref")

SUBJECT_SCOPES = ("ALL", "EXACT", "FAMILY")

_TOKEN_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._+-]*\Z")
_REFERENCE_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._:/-]*\Z")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise CampaignCellError(message)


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
        raise CampaignCellError(f"{label} must be a bare sha256 id: {exc}") from exc


def _require_choice(value: object, allowed: tuple, label: str) -> object:
    _require(value in allowed, f"{label} must be one of {allowed}, got {value!r}")
    return value


def _require_canonical(value: object, label: str) -> object:
    try:
        canonical_bytes(value)
    except CanonicalizationError as exc:
        raise CampaignCellError(f"{label} is not canonicalizable: {exc}") from exc
    return value


def _require_sorted_unique_ids(value: object, label: str, *, allow_empty: bool = True) -> list:
    _require(isinstance(value, list), f"{label} must be a list, got {type(value).__name__}")
    if not allow_empty:
        _require(bool(value), f"{label} must not be empty")
    for index, entry in enumerate(value):  # type: ignore[arg-type]
        _require_bare_id(entry, f"{label}[{index}]")
    _require(len(set(value)) == len(value), f"{label} must not repeat an id: {value!r}")  # type: ignore[arg-type]
    _require(list(value) == sorted(value), f"{label} must be sorted: {value!r}")  # type: ignore[arg-type]
    return value  # type: ignore[return-value]


def _require_sorted_unique_canonical(value: object, label: str) -> list:
    """Order carries no meaning here, so canonical form is what sorts and deduplicates."""
    keys = [canonical_bytes(entry).decode("utf-8") for entry in value]  # type: ignore[arg-type]
    _require(len(set(keys)) == len(keys), f"{label} must not repeat an entry: {value!r}")
    _require(keys == sorted(keys), f"{label} must be sorted by canonical form: {value!r}")
    return value  # type: ignore[return-value]


def _canonical_artifact(value: object, label: str) -> str:
    try:
        canonical = canonical_artifact_identity(value)
    except SubjectValidationError as exc:
        raise CampaignCellError(f"{label} is not a valid artifact identity: {value!r} ({exc})") from exc
    _require(
        value == canonical,
        f"{label} must already be canonical: got {value!r}, canonical is {canonical!r}",
    )
    return canonical


def _validate_runtime_target(value: object, label: str) -> dict:
    try:
        return mf.validate_runtime_target(value, label)
    except mf.ManifestContractError as exc:
        raise CampaignCellError(str(exc)) from exc


def _require_supersedes(value: object, label: str = "supersedes") -> object:
    return None if value is None else _require_bare_id(value, label)


record_content = cprep.record_content
compute_record_digest = cprep.compute_record_digest


def cell_identity_content(cell: dict) -> dict:
    """Rule llmac-cell-id@v1: the identity persists across H1/H2/H3."""
    block = _require_mapping(cell, "campaign_cell")
    missing = [name for name in CELL_IDENTITY_FIELDS if name not in block]
    _require(not missing, f"campaign_cell missing identity input(s): {', '.join(missing)}")
    return {name: block[name] for name in CELL_IDENTITY_FIELDS}


def compute_cell_id(cell: dict) -> str:
    return sha256_id(cell_identity_content(cell))


# ----------------------------------------------------------------- selectors and binding
def subject_matches_selector(selector: dict, artifact_identity: str, model_family: str) -> bool:
    """Closed matching. The same three-way rule the Manifest v2 cell matcher applies; the two
    must stay in step, because a subject that reaches a cell must also reach its manifest."""
    scope = selector["scope"]
    if scope == "ALL":
        return True
    if scope == "EXACT":
        return selector.get("artifact_identity") == artifact_identity
    return selector.get("model_family") == model_family


def _any_selector_matches(selectors, artifact_identity: str, model_family: str) -> bool:
    return any(
        subject_matches_selector(selector, artifact_identity, model_family)
        for selector in selectors
    )


def matches_baseline(column: dict, target: dict) -> bool:
    """Both axes: a shared digest under a different version is a different Runtime Target."""
    return (
        target["runtime_version"] == column["baseline_runtime_version"]
        and target["image_digest"] == column["baseline_image_digest"]
    )


def applicable_deviations(column: dict, target: dict, artifact_identity: str, model_family: str) -> list:
    """Frozen deviations this exact target may run under, for this exact subject."""
    return [
        deviation
        for deviation in column["image_deviations"]
        if deviation["runtime_version"] == target["runtime_version"]
        and deviation["image_digest"] == target["image_digest"]
        and _any_selector_matches(deviation["subject_selectors"], artifact_identity, model_family)
    ]


def _bind_target_to_column(block: dict, column: dict) -> None:
    target = block["runtime_target"]
    artifact = block["artifact_identity"]
    family = target["subject_ref"]["model_family"]
    _require(
        column["runtime_family"] == target["runtime_family"],
        f"runtime_target.runtime_family {target['runtime_family']!r} does not match the column "
        f"{column['runtime_family']!r}",
    )
    baseline = matches_baseline(column, target)
    deviations = applicable_deviations(column, target, artifact, family)

    if column["pass_kind"] == cprep.PASS_SUPPLEMENTAL:
        _require(
            _any_selector_matches(column["pass_scope"]["subject_selectors"], artifact, family),
            f"artifact {artifact!r} is outside the supplemental pass_scope of column "
            f"{column[cprep.COLUMN_ID_FIELD]}",
        )
        _require(
            bool(deviations),
            f"a {cprep.PASS_SUPPLEMENTAL} pass prepares only cells on a frozen deviation it "
            f"introduced; runtime_target {target['runtime_version']!r} / {target['image_digest']!r} "
            + ("matches the column baseline" if baseline else "matches no applicable deviation"),
        )
        return

    _require(
        baseline or bool(deviations),
        f"runtime_target {target['runtime_version']!r} / {target['image_digest']!r} is neither the "
        f"column baseline ({column['baseline_runtime_version']!r} / "
        f"{column['baseline_image_digest']!r}) nor an applicable frozen deviation for {artifact!r}",
    )


# ----------------------------------------------------------------- cell body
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


def validate_retry_option_set(value: object, label: str = "retry_option_set") -> list:
    """Pre-harvested options only; selecting one is a later hypothesis, not a field here."""
    _require(isinstance(value, list), f"{label} must be a list, got {type(value).__name__}")
    for index, entry in enumerate(value):  # type: ignore[arg-type]
        item = f"{label}[{index}]"
        block = _require_mapping(entry, item)
        _reject_forbidden(block, FORBIDDEN_RETRY_OPTION_FIELDS, item, "hypothesis or attempt field(s)")
        _require_exact_fields(block, RETRY_OPTION_FIELDS, item)
        _require_mapping(block["load_bearing_change"], f"{item}.load_bearing_change")
        _require_canonical(block["load_bearing_change"], f"{item}.load_bearing_change")
        _require(
            bool(block["load_bearing_change"]),
            f"{item}.load_bearing_change must name at least one change",
        )
        _require_sorted_unique_ids(
            block["evidence_record_ids"], f"{item}.evidence_record_ids", allow_empty=False
        )
        _require_text(block["rationale"], f"{item}.rationale")
    return _require_sorted_unique_canonical(value, label)


def validate_profile_input(value: object, label: str = "profile_input") -> object:
    """AP-3-expressible means exactly that: the AP-3 validator is the test, not a copy of it."""
    if value is None:
        return None
    try:
        return pf.validate_technical_config(value)
    except pf.ProfileContractError as exc:
        raise CampaignCellError(f"{label} is not AP-3-expressible: {exc}") from exc


def _validate_cell_body(block: dict) -> dict:
    prefixed = sorted(name for name in block if name.startswith(FORBIDDEN_CELL_PREFIXES))
    _require(not prefixed, f"campaign_cell must not carry future slot(s): {', '.join(prefixed)}")
    _reject_forbidden(block, FORBIDDEN_CELL_FIELDS, "campaign_cell", "downstream or lifecycle field(s)")
    _require_exact_fields(block, CELL_FIELDS, "campaign_cell")
    _require_canonical(block, "campaign_cell")
    _require(
        type(block["cell_schema_version"]) is int
        and block["cell_schema_version"] == CELL_SCHEMA_VERSION,
        f"cell_schema_version must be {CELL_SCHEMA_VERSION}, got {block['cell_schema_version']!r}",
    )
    _require_supersedes(block["supersedes"])
    for field in ("column_id", "column_ref", "candidate_decision_id", "candidate_decision_ref"):
        _require_bare_id(block[field], field)

    artifact = _canonical_artifact(block["artifact_identity"], "artifact_identity")
    target = _validate_runtime_target(block["runtime_target"], "runtime_target")
    _require(
        target["subject_ref"]["artifact_identity"] == artifact,
        f"runtime_target.subject_ref.artifact_identity {target['subject_ref']['artifact_identity']!r} "
        f"does not match artifact_identity {artifact!r}",
    )
    _require_token(block["profile_variant"], "profile_variant")
    _require(
        target["profile_variant"] == block["profile_variant"],
        f"runtime_target.profile_variant {target['profile_variant']!r} does not match "
        f"profile_variant {block['profile_variant']!r}",
    )

    _require_reference(block["effective_evidence_view_ref"], "effective_evidence_view_ref")
    _require_bare_id(block["harvest_completion_ref"], "harvest_completion_ref")
    _require_sorted_unique_ids(block["conflict_refs"], "conflict_refs")
    validate_known_confounders(block["known_confounders"])
    _require_sorted_unique_ids(block["hypothesis_refs"], "hypothesis_refs")
    validate_profile_input(block["profile_input"])
    validate_retry_option_set(block["retry_option_set"])
    for field in CELL_NULLABLE_REFS:
        if block[field] is not None:
            _require_reference(block[field], field)

    verdict = _require_choice(block["verdict"], CELL_VERDICTS, "verdict")
    _require(isinstance(block["blockers"], list), "blockers must be a list")
    for index, entry in enumerate(block["blockers"]):
        _require_choice(entry, CELL_BLOCKERS, f"blockers[{index}]")
    _require(
        len(set(block["blockers"])) == len(block["blockers"]),
        f"blockers must not repeat an entry: {block['blockers']!r}",
    )
    _require(
        block["blockers"] == sorted(block["blockers"]),
        f"blockers must be sorted: {block['blockers']!r}",
    )

    if verdict != CELL_READY:
        _require(bool(block["blockers"]), f"verdict {verdict} requires at least one blocker")
        return block

    _require(not block["blockers"], f"{CELL_READY} forbids blockers, got {block['blockers']!r}")
    _require(
        not block["conflict_refs"],
        f"{CELL_READY} forbids unresolved conflict_refs, got {block['conflict_refs']!r}",
    )
    _require(bool(block["hypothesis_refs"]), f"{CELL_READY} requires at least one hypothesis_ref")
    _require(block["profile_input"] is not None, f"{CELL_READY} requires a profile_input")
    unbound = [name for name in CELL_READY_REQUIRED_REFS if block[name] is None]
    _require(not unbound, f"{CELL_READY} requires bound reference(s): {', '.join(unbound)}")
    return block


# ----------------------------------------------------------------- cross-checks
def _cross_check_column(block: dict, column: object) -> dict:
    try:
        record = cprep.validate_column_preparation(column)
    except cprep.CampaignPreparationError as exc:
        raise CampaignCellError(f"column_preparation is invalid: {exc}") from exc
    _require(
        record[cprep.COLUMN_ID_FIELD] == block["column_id"],
        f"column_id {block['column_id']!r} does not match the supplied column "
        f"{record[cprep.COLUMN_ID_FIELD]!r}",
    )
    _require(
        record[RECORD_DIGEST_FIELD] == block["column_ref"],
        f"column_ref {block['column_ref']!r} does not match the supplied column reading "
        f"{record[RECORD_DIGEST_FIELD]!r}",
    )
    _bind_target_to_column(block, record)
    return record


def _cross_check_candidate(block: dict, candidate: object, ready: bool) -> dict:
    try:
        decision = cprep.validate_candidate_decision(candidate)
    except cprep.CampaignPreparationError as exc:
        raise CampaignCellError(f"candidate_decision is invalid: {exc}") from exc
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
    for field in ("artifact_identity", "profile_variant"):
        _require(
            decision[field] == block[field],
            f"{field} does not match the supplied candidate decision: cell {block[field]!r}, "
            f"decision {decision[field]!r}",
        )
    _require(
        decision[cprep.COLUMN_ID_FIELD] == block["column_id"],
        f"column_id {block['column_id']!r} does not match the candidate decision's column "
        f"{decision[cprep.COLUMN_ID_FIELD]!r}",
    )
    if ready:
        _require(
            decision["decision"] == cprep.ADMITTED,
            f"{CELL_READY} requires an {cprep.ADMITTED} candidate decision, got "
            f"{decision['decision']!r}",
        )
        _require(
            decision["authority_ref"]["kind"] in cprep.AUTHORIZING_AUTHORITY_KINDS,
            f"{CELL_READY} requires an operator-authorized admission; authority kind is "
            f"{decision['authority_ref']['kind']!r}",
        )
    return decision


def _cross_check_completion(block: dict, completion, ready, steps, candidate, evidence_records, manifests) -> dict:
    """A stamped COMPLETE proves nothing on its own, so the Completion is re-certified here
    against the same dependency records the cell was handed."""
    try:
        record = hp.validate_harvest_completion(
            completion,
            steps=steps,
            candidate=candidate,
            evidence_records=evidence_records,
            manifests=manifests,
        )
    except hp.HarvestPreparationError as exc:
        raise CampaignCellError(f"harvest_completion is invalid: {exc}") from exc
    _require(
        record[RECORD_DIGEST_FIELD] == block["harvest_completion_ref"],
        f"harvest_completion_ref {block['harvest_completion_ref']!r} does not match the supplied "
        f"completion reading {record[RECORD_DIGEST_FIELD]!r}",
    )
    for field in ("artifact_identity", "profile_variant", "candidate_decision_id"):
        _require(
            record[field] == block[field],
            f"{field} does not match the supplied harvest completion: cell {block[field]!r}, "
            f"completion {record[field]!r}",
        )
    _require(
        record["runtime_target"] == block["runtime_target"],
        "runtime_target does not match the supplied harvest completion",
    )
    if ready:
        _require(
            record["verdict"] == hp.COMPLETION_COMPLETE,
            f"{CELL_READY} requires a {hp.COMPLETION_COMPLETE} harvest completion, got "
            f"{record['verdict']!r}",
        )
    return record


def validate_campaign_cell(
    value: object,
    *,
    column=None,
    candidate=None,
    completion=None,
    steps=None,
    evidence_records=None,
    manifests=None,
) -> dict:
    """CELL_READY is a claim about six record classes this one does not contain, so it may
    only be certified when every one of them is handed in."""
    block = _require_mapping(value, "campaign_cell")
    _validate_cell_body(block)

    stated_id = block[CELL_ID_FIELD]
    _require_bare_id(stated_id, CELL_ID_FIELD)
    computed = compute_cell_id(block)
    _require(
        stated_id == computed,
        f"{CELL_ID_FIELD} does not reproduce from its identity inputs: "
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
        "column": column,
        "completion": completion,
        "evidence_records": evidence_records,
        "manifests": manifests,
        "steps": steps,
    }
    ready = block["verdict"] == CELL_READY
    if ready:
        absent = [name for name in CELL_DEPENDENCY_KINDS if supplied[name] is None]
        _require(
            not absent,
            f"{CELL_READY} cannot be certified without the dependency record(s): "
            f"{', '.join(absent)}",
        )
    if column is not None:
        _cross_check_column(block, column)
    if candidate is not None:
        _cross_check_candidate(block, candidate, ready)
    if completion is not None:
        _cross_check_completion(
            block, completion, ready, steps, candidate, evidence_records, manifests
        )
    return block


def seal_campaign_cell(
    draft: object,
    *,
    column=None,
    candidate=None,
    completion=None,
    steps=None,
    evidence_records=None,
    manifests=None,
) -> dict:
    """Return a new record carrying both stamps. The draft is never mutated."""
    block = _require_mapping(draft, "campaign_cell")
    sealed = dict(block)
    sealed[CELL_ID_FIELD] = None
    sealed[RECORD_DIGEST_FIELD] = None
    _validate_cell_body(sealed)
    sealed[CELL_ID_FIELD] = compute_cell_id(sealed)
    sealed[RECORD_DIGEST_FIELD] = compute_record_digest(sealed)
    return validate_campaign_cell(
        sealed,
        column=column,
        candidate=candidate,
        completion=completion,
        steps=steps,
        evidence_records=evidence_records,
        manifests=manifests,
    )
