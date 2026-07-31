# ---
# Header_Standard: "V1.4"
# Title: "Launch Admission V1"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "Gepetto.E3.LLMAC.Contracts"
# FilePath: "Gepetto/E3/llmac/contracts/launch_admission_v1.py"
# Layer: "Domain"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-31"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The companion admission record: binds one window handoff reading to the complete input
#   set it was judged against, separates the commanding operator from the computing producer,
#   and states both admissibility results with a closed refusal vocabulary.
# Version: "0.1.0"
# DocID: "e3-llmac-launch-admission-v1-001"
# Visibility: "Visible"
# Calls: ["E3.Llmac.Identity"]
# DependsOn: []
# ---

"""An admission is a POINT-IN-TIME FINDING, never a standing permission. It says what was
true of one handoff reading at one instant, against one named input set -- which is why it is
keyed on the reading rather than on the cell, and why re-authorising means a new reading and a
new admission rather than an edit to this one.

The two authorities are separate fields and must stay separate. `requested_by_authority_ref`
is the operator who commanded the computation; `computed_by` is the deterministic producer
that performed it. Collapsing them would let a result inherit an authority nobody gave it: the
operator authorized the computation, not its outcome.

The two admissibility results are also separate, because they diverge routinely. Artifacts may
be generated from an interim-authority descriptor while a live start is refused for exactly
that reason. `live_start_admissible=true` is NECESSARY and NOT SUFFICIENT -- the start gate
re-checks current authority at start time, and this record never claims otherwise.
"""

from __future__ import annotations

import hashlib

from Gepetto.E3.llmac.contracts import campaign_preparation_v1 as cprep
from Gepetto.E3.llmac.contracts import evidence_v2 as ev
from Gepetto.E3.llmac.identity import CanonicalizationError, canonical_bytes

ADMISSION_SCHEMA_VERSION = 1

RECORD_DIGEST_FIELD = cprep.RECORD_DIGEST_FIELD
RECORD_DIGEST_RULE = "llmac-launch-admission-digest@v1"

HANDOFF_REF_FIELD = "window_handoff_record_digest"

VISIT_A = "VISIT_A"
VISIT_B = "VISIT_B"
VISITS = (VISIT_A, VISIT_B)

ADMISSION_FIELDS = (
    "admission_schema_version",
    HANDOFF_REF_FIELD,
    RECORD_DIGEST_FIELD,
    "cell_id",
    "visit",
    "catalog_resolution_event_ref",
    "descriptor_event_ref",
    "observation_event_ref",
    "requested_by_authority_ref",
    "computed_by",
    "artifact_generation_admissible",
    "live_start_admissible",
    "refusal_reasons",
    "computed_at",
)

# The reading it judged and the schema that judged it. Everything else is the finding, which
# the digest commits to but which does not make this a different admission.
ADMISSION_IDENTITY_FIELDS = (HANDOFF_REF_FIELD, "admission_schema_version")

# Named for a pointed error; the exact field set would reject them anyway. Each is either a
# standing permission this record must never grant, or lifecycle another record owns.
FORBIDDEN_ADMISSION_FIELDS = (
    "admitted",
    "authorized",
    "expires_at",
    "granted",
    "revoked",
    "revocation_ref",
    "start_permitted",
    "started_at",
    "state",
    "status",
    "updated_at",
    "valid_until",
)

# The closed refusal vocabulary. A refusal that cannot name itself from this set is a defect,
# not a finding.
DESCRIPTOR_AUTHORITY_INTERIM = "DESCRIPTOR_AUTHORITY_INTERIM"
CATALOG_BINDING_UNRESOLVED = "CATALOG_BINDING_UNRESOLVED"
CATALOG_AUTHORITY_INADMISSIBLE = "CATALOG_AUTHORITY_INADMISSIBLE"
DESCRIPTOR_GATE_FAILED = "DESCRIPTOR_GATE_FAILED"
OBSERVATION_ABSENT = "OBSERVATION_ABSENT"
HANDOFF_NOT_HEAD = "HANDOFF_NOT_HEAD"

REFUSAL_REASONS = (
    CATALOG_AUTHORITY_INADMISSIBLE,
    CATALOG_BINDING_UNRESOLVED,
    DESCRIPTOR_AUTHORITY_INTERIM,
    DESCRIPTOR_GATE_FAILED,
    HANDOFF_NOT_HEAD,
    OBSERVATION_ABSENT,
)

# A refusal that bars artifact generation bars a live start too; the reverse does not hold.
# An interim descriptor is exactly the case that permits rendering and refuses starting.
ARTIFACT_BLOCKING_REASONS = (
    CATALOG_AUTHORITY_INADMISSIBLE,
    CATALOG_BINDING_UNRESOLVED,
    HANDOFF_NOT_HEAD,
)

_HEX64_LENGTH = 64


class LaunchAdmissionError(ValueError):
    """An admission record was refused."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise LaunchAdmissionError(message)


def _require_mapping(value: object, label: str) -> dict:
    _require(isinstance(value, dict), f"{label} must be a mapping, got {type(value).__name__}")
    return value  # type: ignore[return-value]


def _require_exact_fields(block: dict, fields: tuple, label: str) -> None:
    missing = sorted(set(fields) - set(block))
    unknown = sorted(set(block) - set(fields))
    _require(not missing, f"{label} is missing {', '.join(missing)}")
    _require(not unknown, f"{label} carries unknown field(s) {', '.join(unknown)}")


def _reject_forbidden(block: dict, forbidden: tuple, label: str, because: str) -> None:
    present = sorted(set(forbidden) & set(block))
    _require(not present, f"{label} must not carry {', '.join(present)}: {because}")


def _require_digest(value: object, label: str) -> str:
    _require(
        isinstance(value, str) and len(value) == _HEX64_LENGTH,
        f"{label} must be a {_HEX64_LENGTH}-char digest",
    )
    return value  # type: ignore[return-value]


def _require_optional_digest(value: object, label: str) -> str | None:
    if value is None:
        return None
    return _require_digest(value, label)


def _require_bool(value: object, label: str) -> bool:
    _require(isinstance(value, bool), f"{label} must be a bool, got {type(value).__name__}")
    return value  # type: ignore[return-value]


def canonical(value: object, label: str) -> bytes:
    try:
        return canonical_bytes(value)
    except CanonicalizationError as exc:
        raise LaunchAdmissionError(f"{label} is not canonicalizable: {exc}") from exc


def compute_record_digest(record: dict) -> str:
    """Over everything except the digest field itself, which is nulled first so a record and
    its re-derivation hash the same bytes."""
    body = dict(record)
    body[RECORD_DIGEST_FIELD] = None
    return hashlib.sha256(canonical(body, "admission")).hexdigest()


def validate_authority_ref(value: object, label: str) -> dict:
    """The operator's authority block, in the shape every campaign record already uses."""
    try:
        return ev.validate_authority(value)
    except ev.EvidenceContractError as exc:
        raise LaunchAdmissionError(f"{label} is invalid: {exc}") from exc


def validate_computed_by(value: object, label: str = "computed_by") -> dict:
    """The deterministic producer: who computed, and under which rule version. A producer
    without a rule version cannot be told apart from the next version of itself."""
    block = _require_mapping(value, label)
    _require_exact_fields(block, ("consumer", "rule_version"), label)
    for name in ("consumer", "rule_version"):
        _require(
            isinstance(block[name], str) and block[name].strip() != "",
            f"{label}.{name} must be a non-empty string",
        )
    return block


def validate_refusal_reasons(value: object, label: str = "refusal_reasons") -> list:
    """Sorted, unique, and from the closed set: two orderings of one finding are one finding."""
    _require(isinstance(value, list), f"{label} must be a list")
    unknown = sorted(set(value) - set(REFUSAL_REASONS))  # type: ignore[arg-type]
    _require(not unknown, f"{label} carries unknown reason(s) {', '.join(map(str, unknown))}")
    _require(
        list(value) == sorted(set(value)),  # type: ignore[arg-type]
        f"{label} must be sorted and unique, got {value!r}",
    )
    return list(value)  # type: ignore[arg-type]


def validate_admission(value: object, label: str = "launch admission") -> dict:
    """Every field, the two separations, and the digest that must reproduce from the rest."""
    block = _require_mapping(value, label)
    _require_exact_fields(block, ADMISSION_FIELDS, label)
    _reject_forbidden(
        block, FORBIDDEN_ADMISSION_FIELDS, label,
        "an admission is a point-in-time finding, never a standing permission",
    )
    _require(
        block["admission_schema_version"] == ADMISSION_SCHEMA_VERSION,
        f"{label}.admission_schema_version must be {ADMISSION_SCHEMA_VERSION}",
    )
    _require_digest(block[HANDOFF_REF_FIELD], f"{label}.{HANDOFF_REF_FIELD}")
    _require_digest(block["cell_id"], f"{label}.cell_id")
    _require(
        block["visit"] in VISITS,
        f"{label}.visit must be one of {VISITS}, got {block['visit']!r}",
    )
    for name in ("catalog_resolution_event_ref", "descriptor_event_ref",
                 "observation_event_ref"):
        _require_optional_digest(block[name], f"{label}.{name}")

    validate_authority_ref(block["requested_by_authority_ref"],
                           f"{label}.requested_by_authority_ref")
    validate_computed_by(block["computed_by"], f"{label}.computed_by")

    artifact_ok = _require_bool(
        block["artifact_generation_admissible"], f"{label}.artifact_generation_admissible"
    )
    live_ok = _require_bool(block["live_start_admissible"], f"{label}.live_start_admissible")
    reasons = validate_refusal_reasons(block["refusal_reasons"], f"{label}.refusal_reasons")

    # A finding that admits everything cannot also carry a reason it refused something.
    _require(
        not (artifact_ok and live_ok and reasons),
        f"{label} admits both artifact generation and a live start, so it states no refusal "
        f"reason; got {reasons}",
    )
    _require(
        (artifact_ok and live_ok) or reasons,
        f"{label} refuses something and must name why, from {REFUSAL_REASONS}",
    )
    blocking = sorted(set(reasons) & set(ARTIFACT_BLOCKING_REASONS))
    _require(
        artifact_ok or blocking,
        f"{label} refuses artifact generation, which only {ARTIFACT_BLOCKING_REASONS} do; "
        f"got {reasons}",
    )
    _require(
        not (artifact_ok and blocking),
        f"{label} admits artifact generation while naming {blocking}, which bars it",
    )
    _require(
        live_ok or reasons,
        f"{label} refuses a live start and must name why",
    )
    # Artifacts are the weaker permission: admitting a start while refusing the rendering it
    # would start from is not a finding any input set can produce.
    _require(
        artifact_ok or not live_ok,
        f"{label} admits a live start while refusing artifact generation",
    )

    computed = compute_record_digest(block)
    _require(
        block[RECORD_DIGEST_FIELD] == computed,
        f"{label}.{RECORD_DIGEST_FIELD} does not reproduce from the record "
        f"(computed {computed[:12]}); the record was edited after sealing",
    )
    return block


def seal_admission(draft: object, label: str = "launch admission draft") -> dict:
    """Stamp the digest, then certify the result the way a reader will."""
    block = dict(_require_mapping(draft, label))
    block[RECORD_DIGEST_FIELD] = None
    block[RECORD_DIGEST_FIELD] = compute_record_digest(block)
    return validate_admission(block)


def pairs_with(admission: dict, handoff_record_digest: str) -> bool:
    """An admission belongs to exactly one reading; a consumer checks that before trusting it."""
    return admission.get(HANDOFF_REF_FIELD) == handoff_record_digest
