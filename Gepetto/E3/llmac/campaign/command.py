# ---
# Header_Standard: "V1.4"
# Title: "Campaign Command Contract V1"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "Gepetto.E3.LLMAC.Campaign"
# FilePath: "Gepetto/E3/llmac/campaign/command.py"
# Layer: "Domain"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-31"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   CampaignCommandV1: the work-intent record, its full-identity digest, and the closed
#   per-type matrix naming each type's target, preconditions, produced event class, terminal
#   event and permitted refusals. Pure validation and hashing, no I/O and no SQL.
# Version: "0.1.0"
# DocID: "e3-llmac-campaign-command-001"
# Visibility: "Visible"
# Calls: ["E3.Llmac.Identity", "E3.Llmac.Ledger"]
# DependsOn: []
# ---

"""`command_digest` is the FULL identity of the intent, so re-submitting an id whose content
moved is a divergence rather than a second attempt at the same work. The digest covers every
field except the id and the digest itself: an id that named a different digest would let one
command mean two things, which is exactly what the accepted event exists to prevent.

The per-type matrix is closed in both directions. A type names what it may produce, and a
produced class outside that set is refused -- a command cannot quietly grow a side effect.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from Gepetto.E3.llmac.identity import CanonicalizationError, canonical_bytes
from Gepetto.E3.llmac.ledger import events as ev

COMMAND_SCHEMA_VERSION = 1

COMMAND_ID_FIELD = "command_id"
COMMAND_DIGEST_FIELD = "command_digest"
COMMAND_DIGEST_RULE = "llmac-campaign-command-digest@v1"

COMMAND_FIELDS = (
    "command_schema_version",
    COMMAND_ID_FIELD,
    COMMAND_DIGEST_FIELD,
    "command_type",
    "target_kind",
    "target_id",
    "preconditions",
    "authority_ref",
    "rationale",
)

# Everything the intent IS. The id names the intent; the digest proves what it was.
COMMAND_IDENTITY_FIELDS = (
    "command_schema_version",
    "command_type",
    "target_kind",
    "target_id",
    "preconditions",
    "authority_ref",
    "rationale",
)

# Lifecycle and outcome belong to the terminal event, never to the intent that preceded it.
FORBIDDEN_COMMAND_FIELDS = (
    "accepted_at",
    "outcome",
    "produced",
    "refusal_reason",
    "result",
    "state",
    "status",
    "terminated_at",
    "updated_at",
)

PRECONDITION_FIELDS = ("name", "as_read", "input_event_digest")

SEAL_COLUMN = "SEAL_COLUMN"
SEAL_CANDIDATE_DECISION = "SEAL_CANDIDATE_DECISION"
SEAL_CELL = "SEAL_CELL"
PROPOSE_HYPOTHESIS = "PROPOSE_HYPOTHESIS"
AUTHORIZE_HYPOTHESIS = "AUTHORIZE_HYPOTHESIS"
RECORD_ATTEMPT = "RECORD_ATTEMPT"
OPEN_WINDOW = "OPEN_WINDOW"

OUTCOME_COMPLETED = "COMPLETED"
OUTCOME_REFUSED = "REFUSED"
OUTCOME_QUARANTINED = "QUARANTINED"
OUTCOMES = (OUTCOME_COMPLETED, OUTCOME_REFUSED, OUTCOME_QUARANTINED)

# Closed refusal vocabulary. A refusal that cannot name itself from this set is a defect,
# not an outcome.
REFUSAL_PRECONDITION_UNMET = "PRECONDITION_UNMET"
REFUSAL_RECORD_REFUSED = "RECORD_REFUSED"
REFUSAL_LADDER_CLOSED = "LADDER_CLOSED"
REFUSAL_ORDINAL_UNAVAILABLE = "ORDINAL_UNAVAILABLE"
# A specification whose file no longer matches the fact that registered it. Distinct from
# RECORD_REFUSED: the record is well-formed, the bytes behind it moved.
REFUSAL_SPECIFICATION_DIGEST_MISMATCH = "SPECIFICATION_DIGEST_MISMATCH"
REFUSAL_NEXT_READING_REFUSED = "NEXT_READING_REFUSED"
REFUSAL_REASONS = (
    REFUSAL_LADDER_CLOSED,
    REFUSAL_NEXT_READING_REFUSED,
    REFUSAL_ORDINAL_UNAVAILABLE,
    REFUSAL_PRECONDITION_UNMET,
    REFUSAL_RECORD_REFUSED,
    REFUSAL_SPECIFICATION_DIGEST_MISMATCH,
)

COMMAND_ID_DIVERGENT = "COMMAND_ID_DIVERGENT"
COMMAND_STALE = "COMMAND_STALE"
COMMAND_TYPE_UNKNOWN = "COMMAND_TYPE_UNKNOWN"


class CampaignCommandError(ValueError):
    """A command was refused. `code` names which refusal, when there is one."""

    def __init__(self, message: str, code: str | None = None):
        super().__init__(message if code is None else f"{code}: {message}")
        self.code = code


@dataclass(frozen=True)
class CommandType:
    """What one type of work may touch, require and produce. Closed in both directions."""

    target_kind: str
    preconditions: tuple[str, ...]
    produces: tuple[str, ...]
    refusals: tuple[str, ...]


# The matrix. `produces` is exhaustive: a command that appended a class outside its row would
# be a side effect nothing declared.
COMMAND_MATRIX: dict[str, CommandType] = {
    SEAL_COLUMN: CommandType(
        target_kind="COLUMN",
        preconditions=("COLUMN_ABSENT",),
        produces=(ev.CLASS_CAMPAIGN_COLUMN_SEALED,),
        refusals=(REFUSAL_PRECONDITION_UNMET, REFUSAL_RECORD_REFUSED),
    ),
    SEAL_CANDIDATE_DECISION: CommandType(
        target_kind="CANDIDATE_DECISION",
        preconditions=("COLUMN_SEALED", "CANDIDATE_DECISION_ABSENT"),
        produces=(ev.CLASS_CANDIDATE_DECISION_SEALED,),
        refusals=(REFUSAL_PRECONDITION_UNMET, REFUSAL_RECORD_REFUSED),
    ),
    SEAL_CELL: CommandType(
        target_kind="CELL",
        preconditions=("COLUMN_SEALED", "CANDIDATE_DECISION_SEALED", "CELL_ABSENT"),
        produces=(ev.CLASS_CAMPAIGN_CELL_SEALED,),
        refusals=(REFUSAL_PRECONDITION_UNMET, REFUSAL_RECORD_REFUSED),
    ),
    PROPOSE_HYPOTHESIS: CommandType(
        target_kind="CELL",
        preconditions=("CELL_SEALED", "ORDINAL_OPEN"),
        produces=(ev.CLASS_HYPOTHESIS_SEALED,),
        refusals=(
            REFUSAL_PRECONDITION_UNMET,
            REFUSAL_RECORD_REFUSED,
            REFUSAL_LADDER_CLOSED,
            REFUSAL_ORDINAL_UNAVAILABLE,
        ),
    ),
    AUTHORIZE_HYPOTHESIS: CommandType(
        target_kind="HYPOTHESIS",
        preconditions=("HYPOTHESIS_SEALED", "ORDINAL_UNAUTHORIZED"),
        produces=(ev.CLASS_HYPOTHESIS_AUTHORIZATION_SEALED,),
        refusals=(REFUSAL_PRECONDITION_UNMET, REFUSAL_RECORD_REFUSED),
    ),
    RECORD_ATTEMPT: CommandType(
        target_kind="HYPOTHESIS",
        preconditions=("HYPOTHESIS_AUTHORIZED", "RUN_UNRECORDED"),
        produces=(ev.CLASS_HYPOTHESIS_ATTEMPT_SEALED,),
        refusals=(REFUSAL_PRECONDITION_UNMET, REFUSAL_RECORD_REFUSED),
    ),
    # The only type that produces two records, and the only one with an external effect
    # between accept and terminal. Its preconditions name the three W6 INPUTS by content
    # digest, so a window opened from a moved file is refused rather than published.
    OPEN_WINDOW: CommandType(
        target_kind="CELL",
        preconditions=(
            "CELL_READY",
            "NEXT_READING_AUTHORIZED",
            "CANDIDATE_DECISION_SEALED",
            "PROFILE_REGISTERED",
            "RESOLVED_LAUNCH_REGISTERED",
            "EVIDENCE_CORPUS_REGISTERED",
        ),
        produces=(ev.CLASS_WINDOW_HANDOFF_SEALED, ev.CLASS_LAUNCH_ADMISSION_SEALED),
        refusals=(
            REFUSAL_PRECONDITION_UNMET,
            REFUSAL_RECORD_REFUSED,
            REFUSAL_SPECIFICATION_DIGEST_MISMATCH,
            REFUSAL_NEXT_READING_REFUSED,
        ),
    ),
}

COMMAND_TYPES = tuple(COMMAND_MATRIX)


def _require(condition: bool, message: str, code: str | None = None) -> None:
    if not condition:
        raise CampaignCommandError(message, code)


def _require_mapping(value: object, label: str) -> dict:
    _require(isinstance(value, dict), f"{label} must be a mapping, got {type(value).__name__}")
    return value  # type: ignore[return-value]


def _require_exact_fields(block: dict, fields: tuple, label: str) -> None:
    missing = sorted(set(fields) - set(block))
    unknown = sorted(set(block) - set(fields))
    _require(not missing, f"{label} is missing {', '.join(missing)}")
    _require(not unknown, f"{label} carries unknown field(s) {', '.join(unknown)}")


def _require_text(value: object, label: str) -> str:
    _require(isinstance(value, str) and value.strip() != "", f"{label} must be a non-empty string")
    return value  # type: ignore[return-value]


def canonical(value: object, label: str) -> bytes:
    try:
        return canonical_bytes(value)
    except CanonicalizationError as exc:
        raise CampaignCommandError(f"{label} is not canonicalizable: {exc}") from exc


def command_identity(command: dict) -> dict:
    return {name: command[name] for name in COMMAND_IDENTITY_FIELDS}


def compute_command_digest(command: dict) -> str:
    """The full intent, minus the id that names it and the digest that proves it."""
    return hashlib.sha256(canonical(command_identity(command), "command")).hexdigest()


def validate_preconditions(value: object, expected: tuple[str, ...], label: str) -> list:
    """The named preconditions AS READ. Order is the matrix's, so two readings of one command
    cannot differ by ordering alone."""
    _require(isinstance(value, list), f"{label} must be a list")
    names = []
    for index, entry in enumerate(value):  # type: ignore[arg-type]
        block = _require_mapping(entry, f"{label}[{index}]")
        _require_exact_fields(block, PRECONDITION_FIELDS, f"{label}[{index}]")
        names.append(_require_text(block["name"], f"{label}[{index}].name"))
        digest = block["input_event_digest"]
        _require(
            digest is None or (isinstance(digest, str) and len(digest) == 64),
            f"{label}[{index}].input_event_digest must be a 64-char digest or null",
        )
    _require(
        tuple(names) == expected,
        f"{label} must name exactly {expected} in that order, got {tuple(names)}",
    )
    return list(value)  # type: ignore[arg-type]


def validate_command(value: object, label: str = "command") -> dict:
    """Every field, the type matrix, and the digest that must reproduce from the rest."""
    block = _require_mapping(value, label)
    _require_exact_fields(block, COMMAND_FIELDS, label)
    for name in FORBIDDEN_COMMAND_FIELDS:
        _require(
            name not in block,
            f"{label} must not carry {name!r}: outcome and lifecycle belong to the terminal event",
        )
    _require(
        block["command_schema_version"] == COMMAND_SCHEMA_VERSION,
        f"{label}.command_schema_version must be {COMMAND_SCHEMA_VERSION}",
    )
    command_type = _require_text(block["command_type"], f"{label}.command_type")
    _require(
        command_type in COMMAND_MATRIX,
        f"{label}.command_type must be one of {COMMAND_TYPES}, got {command_type!r}",
        COMMAND_TYPE_UNKNOWN,
    )
    spec = COMMAND_MATRIX[command_type]
    _require(
        block["target_kind"] == spec.target_kind,
        f"{label}.target_kind for {command_type} is {spec.target_kind!r}, "
        f"got {block['target_kind']!r}",
    )
    _require_text(block["target_id"], f"{label}.target_id")
    _require_text(block[COMMAND_ID_FIELD], f"{label}.{COMMAND_ID_FIELD}")
    validate_preconditions(block["preconditions"], spec.preconditions, f"{label}.preconditions")
    _require_mapping(block["authority_ref"], f"{label}.authority_ref")
    rationale = block["rationale"]
    _require(
        rationale is None or (isinstance(rationale, str) and rationale.strip() != ""),
        f"{label}.rationale must be a non-empty string or null",
    )

    computed = compute_command_digest(block)
    _require(
        block[COMMAND_DIGEST_FIELD] == computed,
        f"{label}.{COMMAND_DIGEST_FIELD} does not reproduce from the command "
        f"(computed {computed[:12]}); the command was edited after sealing",
    )
    return block


def seal_command(draft: object, label: str = "command draft") -> dict:
    """Stamp the digest, then certify the result the way a reader will."""
    block = dict(_require_mapping(draft, label))
    block[COMMAND_DIGEST_FIELD] = None
    block[COMMAND_DIGEST_FIELD] = compute_command_digest(block)
    return validate_command(block)


def diverging_fields(first: dict, second: dict) -> tuple[str, ...]:
    """Which identity fields two readings of one command id disagree on."""
    return tuple(
        name for name in COMMAND_IDENTITY_FIELDS
        if canonical(first.get(name), name) != canonical(second.get(name), name)
    )


def accepted_payload(command: dict, *, accepted_at: str | None = None) -> dict:
    """The persisted intent: the command verbatim plus when it was accepted."""
    return {
        "command_id": command[COMMAND_ID_FIELD],
        "command_digest": command[COMMAND_DIGEST_FIELD],
        "command_schema_version": command["command_schema_version"],
        "command_type": command["command_type"],
        "target_kind": command["target_kind"],
        "target_id": command["target_id"],
        "authority_ref": command["authority_ref"],
        "preconditions": command["preconditions"],
        "accepted_at": accepted_at,
    }


def terminated_payload(
    command: dict,
    *,
    accepted_event_ref: str,
    outcome: str,
    produced: tuple[str, ...] = (),
    refusal_reason: str | None = None,
    terminated_at: str | None = None,
) -> dict:
    """The replay anchor: the outcome and every digest the command produced."""
    _require(outcome in OUTCOMES, f"outcome must be one of {OUTCOMES}, got {outcome!r}")
    spec = COMMAND_MATRIX[command["command_type"]]
    if outcome == OUTCOME_COMPLETED:
        _require(
            refusal_reason is None,
            "a COMPLETED command carries no refusal_reason",
        )
    else:
        _require(
            refusal_reason in spec.refusals,
            f"{command['command_type']} may refuse with {spec.refusals}, "
            f"got {refusal_reason!r}",
        )
    return {
        "command_id": command[COMMAND_ID_FIELD],
        "accepted_event_ref": accepted_event_ref,
        "outcome": outcome,
        "refusal_reason": refusal_reason,
        "produced": list(produced),
        "terminated_at": terminated_at,
    }
