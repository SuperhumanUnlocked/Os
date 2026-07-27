# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Hypothesis Attempt v1"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "E3.LlmacContracts.HypothesisAttemptV1"
# FilePath: "Gepetto/E3/llmac/contracts/hypothesis_attempt_v1.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-27"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   One immutable terminal-run Attempt Event, certified against the exact Hypothesis, its
#   Authorization — which must already have been issued when the run occurred — the AP-3
#   Profile Record that ran and the Cell they all sit in. History and budget are elsewhere.
# Version: "0.2.0"
# DocID: "55d2e4fbcf66b1b8678774bc2da21da477322575f0765507a2f937463ef1cde3"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.CampaignPreparationV1", "E3.LlmacContracts.HypothesisV1", "E3.LlmacContracts.ProfileV1", "E3.Llmac.Identity", "E3.Llmac.Validity"]
# DependsOn: []
# ---

"""A terminal run happened, and this is what it meant for the campaign. Why the run was
terminal — the transcript, the validity evaluation, the assessment — stays S2 and run-ledger
truth; carrying it here would make an append-only campaign fact depend on a mutable one.

One run emits one event, so the record has no `supersedes`: a correction is a different run.
What a *set* of these events proves — ordering, which ordinal is still open, how much budget
is left — is a claim about history that no single event can make.
"""

from __future__ import annotations

import re
from datetime import datetime

from Gepetto.E3.llmac.contracts import campaign_preparation_v1 as cprep
from Gepetto.E3.llmac.contracts import hypothesis_v1 as hy
from Gepetto.E3.llmac.contracts import profile_v1 as pf
from Gepetto.E3.llmac.identity import CanonicalizationError, IdValidationError, canonical_bytes, sha256_id, validate_id, validate_run_event_id
from Gepetto.E3.llmac.validity import FAILURE_CLASSES


class HypothesisAttemptError(ValueError):
    pass


ATTEMPT_EVENT_SCHEMA_VERSION = 1

RECORD_DIGEST_FIELD = cprep.RECORD_DIGEST_FIELD
RECORD_DIGEST_RULE = cprep.RECORD_DIGEST_RULE
ATTEMPT_EVENT_ID_FIELD = "attempt_event_id"
ATTEMPT_EVENT_ID_RULE = "llmac-hypothesis-attempt-event-id@v1"

ATTEMPT_EVENT_FIELDS = (
    "attempt_event_schema_version",
    ATTEMPT_EVENT_ID_FIELD,
    RECORD_DIGEST_FIELD,
    "cell_id",
    "run_event_id",
    "hypothesis_id",
    "hypothesis_ref",
    "hypothesis_authorization_ref",
    "profile_record_id",
    "startup_profile_hash",
    "ordinal",
    "disposition",
    "failure_class",
    "occurred_at",
)

# One terminal run in one cell. Everything else the event carries is a reading of records
# that already exist, so it is content the digest commits to, not identity.
ATTEMPT_EVENT_IDENTITY_FIELDS = (
    "cell_id",
    "run_event_id",
    "attempt_event_schema_version",
)

CAUSAL_ATTEMPT = "CAUSAL_ATTEMPT"
BLOCKED_INFRASTRUCTURE = "BLOCKED_INFRASTRUCTURE"
BLOCKED_ENVIRONMENT = "BLOCKED_ENVIRONMENT"
# A block terminates the run, not the hypothesis: the same authorized hypothesis is prepared
# again after correction, so only a causal attempt says anything about the configuration.
BLOCK_DISPOSITIONS = (BLOCKED_INFRASTRUCTURE, BLOCKED_ENVIRONMENT)
DISPOSITIONS = (CAUSAL_ATTEMPT,) + BLOCK_DISPOSITIONS

# Named for a pointed error; the exact field set would reject them anyway. Run validity and
# assessment belong to the run ledger; budget and retry state are derived, never stored.
FORBIDDEN_ATTEMPT_FIELDS = (
    "assessment_outcome",
    "assessment_score",
    "budget_consumed",
    "budget_remaining",
    "created_at",
    "invalid_reasons",
    "retry_of",
    "retry_option",
    "run_validity",
    "state",
    "status",
    "supersedes",
    "updated_at",
    "verdict",
)

# The same nine classes AP-4c1 certifies a hypothesis against, plus the authorization that
# permitted the run: an event is only meaningful if every one of them still validates.
ATTEMPT_DEPENDENCY_KINDS = tuple(
    sorted(hy.HYPOTHESIS_DEPENDENCY_KINDS + ("authorization", "hypothesis"))
)

_RFC3339_RE = re.compile(r"\A\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z\Z")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise HypothesisAttemptError(message)


def _require_mapping(value: object, label: str) -> dict:
    _require(isinstance(value, dict), f"{label} must be a mapping, got {type(value).__name__}")
    return value  # type: ignore[return-value]


def _require_exact_fields(block: dict, fields: tuple, label: str) -> None:
    unknown = sorted(set(block) - set(fields))
    _require(not unknown, f"{label} has unknown field(s): {', '.join(unknown)}")
    missing = [name for name in fields if name not in block]
    _require(not missing, f"{label} missing required field(s): {', '.join(missing)}")


def _require_bare_id(value: object, label: str) -> str:
    try:
        return validate_id(value)
    except IdValidationError as exc:
        raise HypothesisAttemptError(f"{label} must be a bare sha256 id: {exc}") from exc


def _require_run_event_id(value: object) -> str:
    try:
        return validate_run_event_id(value)
    except IdValidationError as exc:
        raise HypothesisAttemptError(f"run_event_id is invalid: {exc}") from exc


def _require_canonical(value: object, label: str) -> object:
    try:
        canonical_bytes(value)
    except CanonicalizationError as exc:
        raise HypothesisAttemptError(f"{label} is not canonicalizable: {exc}") from exc
    return value


def _utc_instant(value: object, label: str) -> datetime:
    """Returns the instant, not the string: chronology is compared as instants, and one
    parser for both sides is what keeps that comparison honest."""
    _require(
        isinstance(value, str) and bool(_RFC3339_RE.fullmatch(value)),
        f"{label} must be UTC RFC3339 at second precision ending in Z, got {value!r}",
    )
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")  # type: ignore[arg-type]
    except ValueError as exc:
        raise HypothesisAttemptError(f"{label} is not a real UTC instant: {value!r} ({exc})") from exc


record_content = cprep.record_content
compute_record_digest = cprep.compute_record_digest


def attempt_identity_content(event: dict) -> dict:
    """Rule llmac-hypothesis-attempt-event-id@v1: one terminal run in one cell."""
    block = _require_mapping(event, "attempt_event")
    missing = [name for name in ATTEMPT_EVENT_IDENTITY_FIELDS if name not in block]
    _require(not missing, f"attempt_event missing identity input(s): {', '.join(missing)}")
    return {name: block[name] for name in ATTEMPT_EVENT_IDENTITY_FIELDS}


def compute_attempt_event_id(event: dict) -> str:
    return sha256_id(attempt_identity_content(event))


# ----------------------------------------------------------------- body
def _validate_attempt_body(block: dict) -> dict:
    forbidden = sorted(set(block) & set(FORBIDDEN_ATTEMPT_FIELDS))
    _require(
        not forbidden,
        f"attempt_event must not carry run-ledger, budget or lifecycle field(s): "
        f"{', '.join(forbidden)}",
    )
    _require_exact_fields(block, ATTEMPT_EVENT_FIELDS, "attempt_event")
    _require_canonical(block, "attempt_event")
    _require(
        type(block["attempt_event_schema_version"]) is int
        and block["attempt_event_schema_version"] == ATTEMPT_EVENT_SCHEMA_VERSION,
        f"attempt_event_schema_version must be {ATTEMPT_EVENT_SCHEMA_VERSION}, got "
        f"{block['attempt_event_schema_version']!r}",
    )
    _require_run_event_id(block["run_event_id"])
    for field in (
        "cell_id",
        "hypothesis_id",
        "hypothesis_ref",
        "hypothesis_authorization_ref",
        "profile_record_id",
        "startup_profile_hash",
    ):
        _require_bare_id(block[field], field)
    _require(
        block["ordinal"] in hy.ORDINALS and type(block["ordinal"]) is int,
        f"ordinal must be one of {hy.ORDINALS}, got {block['ordinal']!r}",
    )
    _require(
        block["disposition"] in DISPOSITIONS,
        f"disposition must be one of {DISPOSITIONS}, got {block['disposition']!r}",
    )
    if block["disposition"] == CAUSAL_ATTEMPT:
        _require(
            block["failure_class"] is None or block["failure_class"] in FAILURE_CLASSES,
            f"a {CAUSAL_ATTEMPT} failure_class must be None or one of {FAILURE_CLASSES}, got "
            f"{block['failure_class']!r}",
        )
    else:
        _require(
            block["failure_class"] is None,
            f"{block['disposition']} terminates the run before the configuration was tested, "
            f"so it carries no failure_class, got {block['failure_class']!r}",
        )
    _utc_instant(block["occurred_at"], "occurred_at")
    return block


# ----------------------------------------------------------------- dependencies
def _certify_hypothesis(supplied: dict) -> dict:
    block = {name: supplied[name] for name in hy.HYPOTHESIS_DEPENDENCY_KINDS}
    try:
        return hy.validate_hypothesis(supplied["hypothesis"], **block)
    except hy.HypothesisError as exc:
        raise HypothesisAttemptError(f"hypothesis is invalid: {exc}") from exc


def _certify_authorization(supplied: dict) -> dict:
    block = {name: supplied[name] for name in hy.HYPOTHESIS_DEPENDENCY_KINDS}
    try:
        return hy.validate_hypothesis_authorization(
            supplied["authorization"], hypothesis=supplied["hypothesis"], **block
        )
    except hy.HypothesisError as exc:
        raise HypothesisAttemptError(f"hypothesis_authorization is invalid: {exc}") from exc


def _certify_profile(supplied: dict) -> dict:
    try:
        return pf.validate_profile(supplied["profile"], records=supplied["evidence_records"])
    except pf.ProfileContractError as exc:
        raise HypothesisAttemptError(f"profile is invalid: {exc}") from exc


def _certify_attempt(block: dict, supplied: dict) -> None:
    """The event is a reading of four records, so all four are re-certified through their own
    owners and then matched field by field. The Cell arrives through the Hypothesis validator,
    which is the only contract that knows what certifies a hypothesis."""
    absent = [name for name in ATTEMPT_DEPENDENCY_KINDS if supplied.get(name) is None]
    _require(
        not absent,
        f"an attempt event cannot be certified without the dependency class(es): "
        f"{', '.join(absent)}",
    )
    hypothesis = _certify_hypothesis(supplied)
    authorization = _certify_authorization(supplied)
    profile = _certify_profile(supplied)

    for field in ("cell_id", "hypothesis_id", "ordinal", "startup_profile_hash"):
        _require(
            block[field] == hypothesis[field],
            f"{field} does not match the supplied hypothesis: event {block[field]!r}, "
            f"hypothesis {hypothesis[field]!r}",
        )
    _require(
        block["hypothesis_ref"] == hypothesis[RECORD_DIGEST_FIELD],
        f"hypothesis_ref {block['hypothesis_ref']!r} does not match the supplied hypothesis "
        f"reading {hypothesis[RECORD_DIGEST_FIELD]!r}",
    )
    _require(
        block["hypothesis_authorization_ref"] == authorization[RECORD_DIGEST_FIELD],
        f"hypothesis_authorization_ref {block['hypothesis_authorization_ref']!r} does not match "
        f"the supplied authorization reading {authorization[RECORD_DIGEST_FIELD]!r}",
    )
    # A live run requires prior authorization, so the reading the event names must already
    # have existed when the run terminated. Same second is prior enough at this precision.
    _require(
        _utc_instant(authorization["authorized_at"], "authorization.authorized_at")
        <= _utc_instant(block["occurred_at"], "occurred_at"),
        f"the authorization this event names was issued at {authorization['authorized_at']}, "
        f"after the run occurred at {block['occurred_at']}",
    )
    for field in (pf.PROFILE_RECORD_ID_FIELD, pf.STARTUP_HASH_FIELD):
        _require(
            block[field] == profile[field],
            f"{field} does not match the supplied Profile Record: event {block[field]!r}, "
            f"profile {profile[field]!r}",
        )


def validate_hypothesis_attempt(
    value: object,
    *,
    hypothesis=None,
    authorization=None,
    profile=None,
    cell=None,
    column=None,
    candidate=None,
    completion=None,
    steps=None,
    evidence_records=None,
    manifests=None,
    issue_sweep=None,
) -> dict:
    """Structural validation, then certification against every record the event names.

    Identity reproduction is all this proves about identity: whether some other event already
    claims this run, this ordinal or this configuration is a question about a collection.
    """
    block = _require_mapping(value, "attempt_event")
    _validate_attempt_body(block)

    stated_id = block[ATTEMPT_EVENT_ID_FIELD]
    _require_bare_id(stated_id, ATTEMPT_EVENT_ID_FIELD)
    computed = compute_attempt_event_id(block)
    _require(
        stated_id == computed,
        f"{ATTEMPT_EVENT_ID_FIELD} does not reproduce from its identity inputs: "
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
    _certify_attempt(
        block,
        {
            "authorization": authorization,
            "candidate": candidate,
            "cell": cell,
            "column": column,
            "completion": completion,
            "evidence_records": evidence_records,
            "hypothesis": hypothesis,
            "issue_sweep": issue_sweep,
            "manifests": manifests,
            "profile": profile,
            "steps": steps,
        },
    )
    return block


def seal_hypothesis_attempt(draft: object, **dependencies) -> dict:
    """Return a new record carrying both stamps. The draft is never mutated."""
    block = _require_mapping(draft, "attempt_event")
    sealed = dict(block)
    sealed[ATTEMPT_EVENT_ID_FIELD] = None
    sealed[RECORD_DIGEST_FIELD] = None
    _validate_attempt_body(sealed)
    sealed[ATTEMPT_EVENT_ID_FIELD] = compute_attempt_event_id(sealed)
    sealed[RECORD_DIGEST_FIELD] = compute_record_digest(sealed)
    return validate_hypothesis_attempt(sealed, **dependencies)
