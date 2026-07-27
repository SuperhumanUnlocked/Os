# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Hypothesis v1"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "E3.LlmacContracts.HypothesisV1"
# FilePath: "Gepetto/E3/llmac/contracts/hypothesis_v1.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-27"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The immutable Hypothesis Specification and its separate Authorization. H1 must be the
#   exact reading the Cell declares and run its prepared profile; a retry must stay inside
#   that Cell. Attempt history, retry lineage and budget are not decided here.
# Version: "0.2.0"
# DocID: "bd7c8fd032d13e8cf674bfeb8da6b80940982e7d2dc2c9a881618fed8425739e"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.CampaignCellContentV1", "E3.LlmacContracts.CampaignCellV1", "E3.LlmacContracts.CampaignPreparationV1", "E3.LlmacContracts.ProfileV1", "E3.Llmac.Identity", "E3.Llmac.Validity"]
# DependsOn: []
# ---

"""A hypothesis states what will be changed and what would falsify it. It carries no
lifecycle: authorization is a separate record, and whether this hypothesis is *allowed* —
prior causal attempts, ordinal order, remaining budget — is a claim about history that this
contract does not make. What it does prove is that the hypothesis is internally true against
one exact Cell and one exact Profile Record.
"""

from __future__ import annotations

import re
from datetime import datetime

from Gepetto.E3.llmac.contracts import campaign_cell_content_v1 as content
from Gepetto.E3.llmac.contracts import campaign_cell_v1 as cc
from Gepetto.E3.llmac.contracts import campaign_preparation_v1 as cprep
from Gepetto.E3.llmac.contracts import profile_v1 as pf
from Gepetto.E3.llmac.identity import CanonicalizationError, IdValidationError, canonical_bytes, sha256_id, validate_id
from Gepetto.E3.llmac.validity import FAILURE_CLASSES


class HypothesisError(ValueError):
    pass


HYPOTHESIS_SCHEMA_VERSION = 1
AUTHORIZATION_SCHEMA_VERSION = 1

RECORD_DIGEST_FIELD = cprep.RECORD_DIGEST_FIELD
RECORD_DIGEST_RULE = cprep.RECORD_DIGEST_RULE
HYPOTHESIS_ID_FIELD = "hypothesis_id"
AUTHORIZATION_ID_FIELD = "hypothesis_authorization_id"
HYPOTHESIS_ID_RULE = "llmac-hypothesis-id@v1"
AUTHORIZATION_ID_RULE = "llmac-hypothesis-authorization-id@v1"

# ----------------------------------------------------------------- Hypothesis
HYPOTHESIS_FIELDS = (
    "hypothesis_schema_version",
    HYPOTHESIS_ID_FIELD,
    RECORD_DIGEST_FIELD,
    "supersedes",
    "cell_id",
    "ordinal",
    "observed_problem_ref",
    "failure_class",
    "falsifiable_hypothesis",
    "load_bearing_change",
    "expected_counter_observation",
    "startup_profile_hash",
    "evidence_record_ids",
)

# The startup hash is in the identity, so a different configuration is a different
# hypothesis even at the same ordinal. Prose and evidence are content.
HYPOTHESIS_IDENTITY_FIELDS = (
    "cell_id",
    "ordinal",
    "startup_profile_hash",
    "hypothesis_schema_version",
)

# Named for a pointed error; the exact field set would reject them anyway. Each is lifecycle
# a separate append-only record owns.
FORBIDDEN_HYPOTHESIS_FIELDS = (
    "attempt_events",
    "attempts",
    "authority_ref",
    "authorization",
    "authorized_at",
    "budget_remaining",
    "created_at",
    "generated_artifact_refs",
    "hypothesis_authorization_ref",
    "state",
    "status",
    "updated_at",
)

ORDINAL_FIRST = 1
ORDINALS = (1, 2, 3)
# H1 opens a cell from its prepared profile, so it has no problem to point at and moves
# nothing; H2/H3 exist because something was observed.
RETRY_ORDINALS = tuple(ordinal for ordinal in ORDINALS if ordinal != ORDINAL_FIRST)

HYPOTHESIS_DEPENDENCY_KINDS = (
    "candidate",
    "cell",
    "column",
    "completion",
    "evidence_records",
    "issue_sweep",
    "manifests",
    "profile",
    "steps",
)
CELL_DEPENDENCY_KINDS = cc.CELL_DEPENDENCY_KINDS

# ----------------------------------------------------------------- Authorization
AUTHORIZATION_FIELDS = (
    "authorization_schema_version",
    AUTHORIZATION_ID_FIELD,
    RECORD_DIGEST_FIELD,
    "supersedes",
    HYPOTHESIS_ID_FIELD,
    "hypothesis_ref",
    "cell_id",
    "startup_profile_hash",
    "authority_ref",
    "authorized_at",
)

# One authorization identity per hypothesis; a re-reading moves the digest, not the id.
AUTHORIZATION_IDENTITY_FIELDS = (HYPOTHESIS_ID_FIELD, "authorization_schema_version")

# An authorization records that an operator authorized; whether it still holds, what was
# attempted under it and what that consumed are separate append-only truths.
FORBIDDEN_AUTHORIZATION_FIELDS = (
    "attempt_events",
    "attempts",
    "budget_remaining",
    "decision",
    "revocation_ref",
    "revoked",
    "revoked_at",
    "state",
    "status",
    "updated_at",
    "verdict",
)

_RFC3339_RE = re.compile(r"\A\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z\Z")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise HypothesisError(message)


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


def _require_bare_id(value: object, label: str) -> str:
    try:
        return validate_id(value)
    except IdValidationError as exc:
        raise HypothesisError(f"{label} must be a bare sha256 id: {exc}") from exc


def _require_canonical(value: object, label: str) -> object:
    try:
        canonical_bytes(value)
    except CanonicalizationError as exc:
        raise HypothesisError(f"{label} is not canonicalizable: {exc}") from exc
    return value


def _require_utc_timestamp(value: object, label: str) -> str:
    _require(
        isinstance(value, str) and bool(_RFC3339_RE.fullmatch(value)),
        f"{label} must be UTC RFC3339 at second precision ending in Z, got {value!r}",
    )
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")  # type: ignore[arg-type]
    except ValueError as exc:
        raise HypothesisError(f"{label} is not a real UTC instant: {value!r} ({exc})") from exc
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


def _require_int(value: object, label: str, expected: int) -> int:
    _require(type(value) is int and value == expected, f"{label} must be {expected}, got {value!r}")
    return value  # type: ignore[return-value]


record_content = cprep.record_content
compute_record_digest = cprep.compute_record_digest


def _identity_content(record: dict, fields: tuple, label: str) -> dict:
    block = _require_mapping(record, label)
    missing = [name for name in fields if name not in block]
    _require(not missing, f"{label} missing identity input(s): {', '.join(missing)}")
    return {name: block[name] for name in fields}


def hypothesis_identity_content(hypothesis: dict) -> dict:
    """Rule llmac-hypothesis-id@v1: one cell, one ordinal, one configuration."""
    return _identity_content(hypothesis, HYPOTHESIS_IDENTITY_FIELDS, "hypothesis")


def compute_hypothesis_id(hypothesis: dict) -> str:
    return sha256_id(hypothesis_identity_content(hypothesis))


def authorization_identity_content(authorization: dict) -> dict:
    """Rule llmac-hypothesis-authorization-id@v1: the hypothesis it authorizes."""
    return _identity_content(
        authorization, AUTHORIZATION_IDENTITY_FIELDS, "hypothesis_authorization"
    )


def compute_authorization_id(authorization: dict) -> str:
    return sha256_id(authorization_identity_content(authorization))


# ----------------------------------------------------------------- hypothesis body
def _validate_load_bearing_change(value: object, label: str, *, required: bool) -> dict:
    block = _require_mapping(value, label)
    _require_canonical(block, label)
    if not required:
        _require(not block, f"ordinal {ORDINAL_FIRST} forbids a load_bearing_change, got {block!r}")
        return block
    _require(
        len(block) == 1,
        f"{label} must name exactly one technical_config path, got {sorted(block)}",
    )
    _require_text(next(iter(block)), f"{label} key")
    return block


def _validate_hypothesis_body(block: dict) -> dict:
    _reject_forbidden(
        block, FORBIDDEN_HYPOTHESIS_FIELDS, "hypothesis", "authorization or lifecycle field(s)"
    )
    _require_exact_fields(block, HYPOTHESIS_FIELDS, "hypothesis")
    _require_canonical(block, "hypothesis")
    _require_int(
        block["hypothesis_schema_version"], "hypothesis_schema_version", HYPOTHESIS_SCHEMA_VERSION
    )
    if block["supersedes"] is not None:
        _require_bare_id(block["supersedes"], "supersedes")
    _require_bare_id(block["cell_id"], "cell_id")
    _require_bare_id(block["startup_profile_hash"], "startup_profile_hash")
    _require(
        block["ordinal"] in ORDINALS and type(block["ordinal"]) is int,
        f"ordinal must be one of {ORDINALS}, got {block['ordinal']!r}",
    )
    _require_text(block["falsifiable_hypothesis"], "falsifiable_hypothesis")
    _require_text(block["expected_counter_observation"], "expected_counter_observation")
    _require_sorted_unique_ids(
        block["evidence_record_ids"], "evidence_record_ids", allow_empty=False
    )

    first = block["ordinal"] == ORDINAL_FIRST
    if first:
        _require(
            block["observed_problem_ref"] is None,
            f"ordinal {ORDINAL_FIRST} opens the cell and forbids an observed_problem_ref, got "
            f"{block['observed_problem_ref']!r}",
        )
        _require(
            block["failure_class"] is None,
            f"ordinal {ORDINAL_FIRST} forbids a failure_class, got {block['failure_class']!r}",
        )
    else:
        _require_bare_id(block["observed_problem_ref"], "observed_problem_ref")
        _require(
            block["failure_class"] in FAILURE_CLASSES,
            f"failure_class must be one of {FAILURE_CLASSES}, got {block['failure_class']!r}",
        )
    _validate_load_bearing_change(
        block["load_bearing_change"], "load_bearing_change", required=not first
    )
    return block


# ----------------------------------------------------------------- dependencies
def _cell_dependencies(supplied: dict) -> dict:
    return {name: supplied[name] for name in CELL_DEPENDENCY_KINDS}


def _certify_cell(supplied: dict) -> dict:
    try:
        return cc.validate_campaign_cell(supplied["cell"], **_cell_dependencies(supplied))
    except cc.CampaignCellError as exc:
        raise HypothesisError(f"campaign_cell is invalid: {exc}") from exc


def _certify_profile(supplied: dict) -> dict:
    try:
        return pf.validate_profile(supplied["profile"], records=supplied["evidence_records"])
    except pf.ProfileContractError as exc:
        raise HypothesisError(f"profile is invalid: {exc}") from exc


def _certify_column(supplied: dict) -> dict:
    """The platform is read off a validated Column, never off whatever was handed in."""
    try:
        return cprep.validate_column_preparation(supplied["column"])
    except cprep.CampaignPreparationError as exc:
        raise HypothesisError(f"column_preparation is invalid: {exc}") from exc


def _bind_evidence(block: dict, cell: dict, supplied: dict, platform_class: str) -> None:
    try:
        evidence = content.index_evidence(supplied["evidence_records"])
        covered = content.manifested_record_ids(supplied["manifests"])
        content.bind_evidence(
            block["evidence_record_ids"],
            "evidence_record_ids",
            cell["runtime_target"],
            evidence,
            covered,
            platform_class,
        )
    except content.CampaignCellContentError as exc:
        raise HypothesisError(str(exc)) from exc


def _check_profile_axes(block: dict, cell: dict, profile: dict) -> None:
    scope = profile["profile_scope"]
    _require(
        scope["artifact_identity"] == cell["artifact_identity"],
        f"profile.profile_scope.artifact_identity {scope['artifact_identity']!r} does not match "
        f"the cell {cell['artifact_identity']!r}",
    )
    _require(
        scope["profile_variant"] == cell["profile_variant"],
        f"profile.profile_scope.profile_variant {scope['profile_variant']!r} does not match the "
        f"cell {cell['profile_variant']!r}",
    )
    runtime = profile["technical_config"]["runtime"]
    target = cell["runtime_target"]
    _require(
        runtime["family"] == target["runtime_family"],
        f"profile.technical_config.runtime.family {runtime['family']!r} does not match "
        f"runtime_target {target['runtime_family']!r}",
    )
    _require(
        runtime["image_digest"] == target["image_digest"],
        f"profile.technical_config.runtime.image_digest {runtime['image_digest']!r} does not "
        f"match runtime_target {target['image_digest']!r}",
    )
    _require(
        profile[pf.STARTUP_HASH_FIELD] == block["startup_profile_hash"],
        f"startup_profile_hash {block['startup_profile_hash']!r} does not match the supplied "
        f"Profile Record {profile[pf.STARTUP_HASH_FIELD]!r}",
    )


def _prepared_profile(cell: dict, ordinal: int) -> dict:
    _require(
        cell["profile_input"] is not None,
        f"ordinal {ordinal} requires the cell to carry a profile_input; there is no prepared "
        "configuration to run or to retry from",
    )
    try:
        return content.ephemeral_profile(cell["profile_input"])
    except content.CampaignCellContentError as exc:
        raise HypothesisError(str(exc)) from exc


def _check_declared_hypothesis(block: dict, cell: dict) -> None:
    """H1 is the hypothesis the cell declares, so the cell must name this exact reading: a
    business id, or an earlier reading of the same hypothesis, is a different record.

    H2/H3 are authored after the cell was sealed and join it by cell_id; whether one of them
    is admissible against the attempt history is AP-4c2's question, not a reference here.
    """
    reading = block[RECORD_DIGEST_FIELD]
    _require(
        reading in cell["hypothesis_refs"],
        f"ordinal {ORDINAL_FIRST} must be a hypothesis the cell declares: reading {reading!r} "
        f"does not occur in hypothesis_refs {cell['hypothesis_refs']!r}",
    )


def _check_first_ordinal_profile(cell: dict, profile: dict) -> None:
    """H1 runs the cell as prepared, so its Profile Record must be the prepared one."""
    prepared = _prepared_profile(cell, ORDINAL_FIRST)
    for field in (pf.PROFILE_RECORD_ID_FIELD, pf.STARTUP_HASH_FIELD):
        _require(
            profile[field] == prepared[field],
            f"ordinal {ORDINAL_FIRST} must run the cell's prepared profile_input: {field} is "
            f"{profile[field]!r}, the prepared input derives {prepared[field]!r}",
        )


def _check_retry_profile(block: dict, cell: dict, profile: dict, platform_class: str) -> None:
    """A retry Profile Record is already post-change, so the claim is read against it rather
    than applied to it: the named path must exist there and already carry the replacement.
    Containment is then checked against the cell's prepared Profile — same platform, no
    movement on any identity axis.

    Whether the *whole* delta from the effective predecessor is exactly this one path, whether
    the option was eligible, and whether history permits the ordinal, is AP-4c2's question.
    """
    change = block["load_bearing_change"]
    path = next(iter(change))
    found, current = content.resolve_config_path(profile["technical_config"], path)
    _require(
        found,
        f"load_bearing_change names {path!r}, which is not a path in the supplied Profile "
        "Record technical_config",
    )
    _require(
        current == change[path],
        f"load_bearing_change sets {path!r} to {change[path]!r}, but the Profile Record this "
        f"hypothesis names carries {current!r}",
    )

    prepared = _prepared_profile(cell, block["ordinal"])
    for label, record in (("supplied", profile), ("prepared", prepared)):
        stated = record["profile_scope"]["platform_class"]
        _require(
            stated == platform_class,
            f"the {label} Profile Record profile_scope.platform_class {stated!r} does not match "
            f"the platform the column binds {platform_class!r}",
        )
    for frozen in content.RETRY_FROZEN_PATHS:
        before = content.resolve_config_path(prepared["technical_config"], frozen)
        after = content.resolve_config_path(profile["technical_config"], frozen)
        _require(
            before == after,
            f"the supplied Profile Record moves {frozen} from {before[1]!r} to {after[1]!r}; "
            "that is a different cell, not a retry of this one",
        )


def _certify_hypothesis(block: dict, supplied: dict) -> dict:
    absent = [name for name in HYPOTHESIS_DEPENDENCY_KINDS if supplied.get(name) is None]
    _require(
        not absent,
        f"a hypothesis cannot be certified without the dependency class(es): {', '.join(absent)}",
    )
    cell = _certify_cell(supplied)
    _require(
        cell[cc.CELL_ID_FIELD] == block["cell_id"],
        f"cell_id {block['cell_id']!r} does not match the supplied cell "
        f"{cell[cc.CELL_ID_FIELD]!r}",
    )
    platform_class = _certify_column(supplied)["platform_class"]
    profile = _certify_profile(supplied)
    _check_profile_axes(block, cell, profile)
    if block["ordinal"] == ORDINAL_FIRST:
        _check_first_ordinal_profile(cell, profile)
        _check_declared_hypothesis(block, cell)
    else:
        _check_retry_profile(block, cell, profile, platform_class)
    _bind_evidence(block, cell, supplied, platform_class)
    return cell


def validate_hypothesis(
    value: object,
    *,
    cell=None,
    profile=None,
    column=None,
    candidate=None,
    completion=None,
    steps=None,
    evidence_records=None,
    manifests=None,
    issue_sweep=None,
) -> dict:
    """Structural validation, then certification against the exact Cell and Profile Record.

    A hypothesis is always certified: unlike a blocked preparation record it asserts a
    concrete configuration, and there is no reading of it that needs no dependencies.
    """
    block = _require_mapping(value, "hypothesis")
    _validate_hypothesis_body(block)

    stated_id = block[HYPOTHESIS_ID_FIELD]
    _require_bare_id(stated_id, HYPOTHESIS_ID_FIELD)
    computed = compute_hypothesis_id(block)
    _require(
        stated_id == computed,
        f"{HYPOTHESIS_ID_FIELD} does not reproduce from its identity inputs: "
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
    _certify_hypothesis(
        block,
        {
            "candidate": candidate,
            "cell": cell,
            "column": column,
            "completion": completion,
            "evidence_records": evidence_records,
            "issue_sweep": issue_sweep,
            "manifests": manifests,
            "profile": profile,
            "steps": steps,
        },
    )
    return block


def seal_hypothesis(draft: object, **dependencies) -> dict:
    """Return a new record carrying both stamps. The draft is never mutated."""
    block = _require_mapping(draft, "hypothesis")
    sealed = dict(block)
    sealed[HYPOTHESIS_ID_FIELD] = None
    sealed[RECORD_DIGEST_FIELD] = None
    _validate_hypothesis_body(sealed)
    sealed[HYPOTHESIS_ID_FIELD] = compute_hypothesis_id(sealed)
    sealed[RECORD_DIGEST_FIELD] = compute_record_digest(sealed)
    return validate_hypothesis(sealed, **dependencies)


# ----------------------------------------------------------------- authorization
def _validate_authorization_body(block: dict) -> dict:
    _reject_forbidden(
        block,
        FORBIDDEN_AUTHORIZATION_FIELDS,
        "hypothesis_authorization",
        "decision or lifecycle field(s)",
    )
    _require_exact_fields(block, AUTHORIZATION_FIELDS, "hypothesis_authorization")
    _require_canonical(block, "hypothesis_authorization")
    _require_int(
        block["authorization_schema_version"],
        "authorization_schema_version",
        AUTHORIZATION_SCHEMA_VERSION,
    )
    if block["supersedes"] is not None:
        _require_bare_id(block["supersedes"], "supersedes")
    for field in (HYPOTHESIS_ID_FIELD, "hypothesis_ref", "cell_id", "startup_profile_hash"):
        _require_bare_id(block[field], field)
    try:
        authority = cprep.validate_authority_ref(block["authority_ref"])
    except cprep.CampaignPreparationError as exc:
        raise HypothesisError(f"authority_ref is invalid: {exc}") from exc
    _require(
        authority["kind"] in cprep.AUTHORIZING_AUTHORITY_KINDS,
        f"a hypothesis authorization requires an authority kind in "
        f"{cprep.AUTHORIZING_AUTHORITY_KINDS}, got {authority['kind']!r}",
    )
    _require_utc_timestamp(block["authorized_at"], "authorized_at")
    return block


def _cross_check_hypothesis(block: dict, hypothesis: object, dependencies: dict) -> dict:
    record = validate_hypothesis(hypothesis, **dependencies)
    _require(
        record[HYPOTHESIS_ID_FIELD] == block[HYPOTHESIS_ID_FIELD],
        f"{HYPOTHESIS_ID_FIELD} {block[HYPOTHESIS_ID_FIELD]!r} does not match the supplied "
        f"hypothesis {record[HYPOTHESIS_ID_FIELD]!r}",
    )
    _require(
        record[RECORD_DIGEST_FIELD] == block["hypothesis_ref"],
        f"hypothesis_ref {block['hypothesis_ref']!r} does not match the supplied hypothesis "
        f"reading {record[RECORD_DIGEST_FIELD]!r}",
    )
    for field in ("cell_id", "startup_profile_hash"):
        _require(
            record[field] == block[field],
            f"{field} does not match the supplied hypothesis: authorization {block[field]!r}, "
            f"hypothesis {record[field]!r}",
        )
    return record


def validate_hypothesis_authorization(value: object, *, hypothesis=None, **dependencies) -> dict:
    """An authorization names one exact hypothesis reading, so that reading is re-certified."""
    block = _require_mapping(value, "hypothesis_authorization")
    _validate_authorization_body(block)

    stated_id = block[AUTHORIZATION_ID_FIELD]
    _require_bare_id(stated_id, AUTHORIZATION_ID_FIELD)
    computed = compute_authorization_id(block)
    _require(
        stated_id == computed,
        f"{AUTHORIZATION_ID_FIELD} does not reproduce from its identity inputs: "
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

    _require(
        hypothesis is not None,
        "a hypothesis authorization cannot be certified without the hypothesis it authorizes",
    )
    _cross_check_hypothesis(block, hypothesis, dependencies)
    return block


def seal_hypothesis_authorization(draft: object, *, hypothesis=None, **dependencies) -> dict:
    """Return a new record carrying both stamps. The draft is never mutated."""
    block = _require_mapping(draft, "hypothesis_authorization")
    sealed = dict(block)
    sealed[AUTHORIZATION_ID_FIELD] = None
    sealed[RECORD_DIGEST_FIELD] = None
    _validate_authorization_body(sealed)
    sealed[AUTHORIZATION_ID_FIELD] = compute_authorization_id(sealed)
    sealed[RECORD_DIGEST_FIELD] = compute_record_digest(sealed)
    return validate_hypothesis_authorization(sealed, hypothesis=hypothesis, **dependencies)
