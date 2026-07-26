"""Harvest record schema v1 + validator. Pure: no I/O, no record authoring.

This module is the mold. It says what a harvest record must look like and refuses
anything else; the harvest waves fill it. Canonicalization and hashing are imported
from identity.py — a second canonicalizer would mean two digests for one record.
"""

from __future__ import annotations

from dataclasses import dataclass

from Gepetto.E3.llmac.identity import sha256_id
from Gepetto.E3.llmac.ports.runtime_evidence import RUNTIME_FAMILIES

RECORD_SCHEMA_VERSION = 1
RECORD_SCHEMA_VERSIONS = (RECORD_SCHEMA_VERSION,)

# The four mandatory classes. Deliberately NOT subjects.PROVENANCE_SOURCES: that tuple
# answers "where did this launch parameter's value come from", a different axis, and only
# `vendor_playbook` is common to both.
SOURCE_CLASSES = ("model_card", "vendor_playbook", "container_docs", "known_issues")

# No `authority` field: source_class already implies the speaker for model_card,
# container_docs and vendor_playbook. Only known_issues stays ambiguous, which does not
# justify freezing an enum now. Deliberate omission, not an oversight — AP-3 re-adds it if
# wave 1 produces two same-source_class records that need different authority.

STATUS_FOUND = "FOUND"
STATUS_ABSENT_VERIFIED = "ABSENT_VERIFIED"
STATUS_NOT_APPLICABLE = "NOT_APPLICABLE"
STATUSES = (STATUS_FOUND, STATUS_ABSENT_VERIFIED, STATUS_NOT_APPLICABLE)

# Named `provenance_kind`, not `parameter_provenance`: subjects.py already owns that name
# for a {parameters, deliberately_unset} BLOCK over the same domain. Two modules
# disambiguate in code; a serialized record has no module. Never re-unify these.
PROVENANCE_DERIVED = "DERIVED_CONSTRAINT"
PROVENANCE_KINDS = (
    "GUIDANCE_FACT",
    PROVENANCE_DERIVED,
    "EMPIRICAL_OBSERVATION",
    "OPERATOR_OVERRIDE",
    "CONTRACT_DEFAULT",
)

# Framework I8's hierarchy verbatim, strongest first: official docs/releases >
# reproducible issues/PRs > independent evals > reproducible community reports > forums as
# leads only. Ordinal only — the position IS the rank, there is no numeric score.
EVIDENCE_TIERS = (
    "OFFICIAL_DOC",
    "REPRODUCIBLE_ISSUE",
    "INDEPENDENT_EVAL",
    "COMMUNITY_REPORT",
    "FORUM_LEAD",
)

# How strongly THIS claim applies to the bound candidate/runtime/platform — not how good
# the source is, which is `evidence_tier`. The two vary independently: an official model
# card stating TP=4 for a single-GPU platform is OFFICIAL_DOC + LOW, and one reproducible
# observation can be decisive for one image at REPRODUCIBLE_ISSUE + HIGH. This REFINES I8
# rather than diverging from it: I8 calls its hierarchy "confidence" and thereby merges two
# questions; the schema keeps them apart and answers each once.
CONFIDENCES = ("HIGH", "MEDIUM", "LOW")

# A record bound to one runtime column, or reusable across all of them. The families are
# imported, never re-listed: a second vocabulary would drift away from the one runtimes use.
RUNTIME_ALL = "ALL"
RUNTIMES = RUNTIME_FAMILIES + (RUNTIME_ALL,)

# The machine CLASS, spelled as the device-agent `target_type` so the repo carries one
# spelling per machine. Not a device instance, not a governance slot.
PLATFORMS = ("dgx_spark", "proart_p16")

APPLICABILITY_FIELDS = ("model", "runtime", "platform")

LOCATOR_TYPE_FIELD = "locator_type"

# Discriminated union. An immutable locator pins the source to bytes that cannot later
# change underneath the record; the optional key addresses a part of those bytes without
# weakening that. `retrieved_at` is top-level only — source_digest is what pins the
# retrieved bytes, so a per-locator copy would be a second truth.
LOCATOR_VARIANTS = {
    "hf_repo": {"required": ("repo_id", "revision"), "optional": ("path_in_repo",)},
    "container_image": {"required": ("image_digest",), "optional": ("path_in_image",)},
    "url": {"required": ("url",), "optional": ("fragment",)},
}

RECORD_ID_FIELD = "record_id"

REQUIRED_FIELDS = (
    "record_schema_version",
    RECORD_ID_FIELD,
    "applicability",
    "source_class",
    "source_locator",
    "source_digest",
    "retrieved_at",
    "status",
    "target",
    "provenance_kind",
    "evidence_tier",
    "confidence",
    "supersedes",
)

# Present only when the status or provenance that demands them is present. Each is
# required-iff, so an unexpected one is as wrong as a missing one.
CONDITIONAL_FIELDS = ("excerpt", "search_scope", "reason", "derivation_rule", "rule_version")

ALL_FIELDS = REQUIRED_FIELDS + CONDITIONAL_FIELDS

# status -> the conditional fields that status alone makes mandatory
_STATUS_DEMANDS = {
    STATUS_FOUND: ("excerpt",),
    STATUS_ABSENT_VERIFIED: ("search_scope",),
    STATUS_NOT_APPLICABLE: ("reason",),
}

_LOCATOR_OWNER = {
    key: name
    for name, shape in LOCATOR_VARIANTS.items()
    for key in shape["required"] + shape["optional"]
}


class HarvestValidationError(ValueError):
    """Record violates the harvest schema v1 contract."""


@dataclass(frozen=True)
class RecordVerdict:
    """One line of the operator's report; `ok` is the exit-code input."""

    record_id: str
    status: str
    ok: bool
    reason: str = ""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise HarvestValidationError(message)


def _require_mapping(value: object, label: str) -> dict:
    _require(isinstance(value, dict), f"{label} must be a mapping, got {type(value).__name__}")
    return value  # type: ignore[return-value]


def _require_text(value: object, label: str) -> str:
    _require(
        isinstance(value, str) and bool(value.strip()),
        f"{label} must be a non-empty string, got {value!r}",
    )
    return value  # type: ignore[return-value]


def _require_choice(value: object, allowed: tuple[str, ...], label: str) -> str:
    """Exact membership: a case variant or a typo is a different token, never a synonym."""
    _require(value in allowed, f"{label} must be one of {allowed}, got {value!r}")
    return value  # type: ignore[return-value]


def tier_rank(tier: object) -> int:
    """Position in EVIDENCE_TIERS, lower is stronger. An ordinal for comparison, not a score."""
    _require_choice(tier, EVIDENCE_TIERS, "evidence_tier")
    return EVIDENCE_TIERS.index(tier)  # type: ignore[arg-type]


def content_of(record: dict) -> dict:
    """Everything the id commits to. record_id is excluded — it cannot contain itself."""
    return {key: value for key, value in record.items() if key != RECORD_ID_FIELD}


def compute_record_id(record: dict) -> str:
    """sha256 over the canonical record content. Key order is irrelevant by construction."""
    return sha256_id(content_of(record))


def _validate_applicability(value: object) -> dict:
    block = _require_mapping(value, "applicability")
    missing = [name for name in APPLICABILITY_FIELDS if name not in block]
    _require(not missing, f"applicability missing required field(s): {', '.join(missing)}")
    unknown = sorted(set(block) - set(APPLICABILITY_FIELDS))
    _require(not unknown, f"applicability has unknown field(s): {', '.join(unknown)}")
    # model stays open: new candidates keep arriving, and exactness already binds through
    # source_locator.hf_repo repo_id+revision. The other two axes are closed sets.
    _require_text(block["model"], "applicability.model")
    _require_choice(block["runtime"], RUNTIMES, "applicability.runtime")
    _require_choice(block["platform"], PLATFORMS, "applicability.platform")
    return block


def _validate_source_locator(value: object) -> str:
    """The discriminator selects the shape; the shape is then checked against it.

    Membership, not key-set equality — equality would reject the optional keys.
    """
    block = _require_mapping(value, "source_locator")
    _require(
        LOCATOR_TYPE_FIELD in block,
        f"source_locator missing required field: {LOCATOR_TYPE_FIELD}",
    )
    locator_type = _require_choice(
        block[LOCATOR_TYPE_FIELD], tuple(LOCATOR_VARIANTS), f"source_locator.{LOCATOR_TYPE_FIELD}"
    )
    shape = LOCATOR_VARIANTS[locator_type]

    missing = [name for name in shape["required"] if name not in block]
    _require(
        not missing,
        f"source_locator[{locator_type}] missing required field(s): {', '.join(missing)}",
    )

    permitted = {LOCATOR_TYPE_FIELD, *shape["required"], *shape["optional"]}
    for key in sorted(set(block) - permitted):
        owner = _LOCATOR_OWNER.get(key)
        if owner is not None:
            raise HarvestValidationError(
                f"source_locator[{locator_type}] carries {key!r}, which belongs to "
                f"locator_type {owner!r} — the discriminator and the shape disagree"
            )
        raise HarvestValidationError(
            f"source_locator[{locator_type}] has unknown field: {key!r}"
        )

    for name in shape["required"]:
        _require_text(block[name], f"source_locator.{name}")
    for name in shape["optional"]:
        if name in block:
            _require_text(block[name], f"source_locator.{name}")
    return locator_type


def _validate_conditionals(record: dict) -> None:
    """Every conditional field is required-iff, so presence and absence are both checked."""
    status = record["status"]
    provenance = record["provenance_kind"]

    demanded = set(_STATUS_DEMANDS[status])
    if provenance == PROVENANCE_DERIVED:
        demanded |= {"derivation_rule", "rule_version"}

    for name in CONDITIONAL_FIELDS:
        present = name in record
        if name in demanded:
            _require(
                present,
                f"status={status} / provenance_kind={provenance} requires {name!r}",
            )
            _require_text(record[name], name)
        else:
            _require(
                not present,
                f"{name!r} is not permitted for status={status} / "
                f"provenance_kind={provenance}",
            )


def validate_record(record: object) -> dict:
    """Structural validation of one record. Raises on the first breach."""
    value = _require_mapping(record, "record")

    version = value.get("record_schema_version")
    _require(
        type(version) is int and version in RECORD_SCHEMA_VERSIONS,
        f"unsupported record_schema_version: {version!r}",
    )

    missing = [name for name in REQUIRED_FIELDS if name not in value]
    _require(not missing, f"record missing required field(s): {', '.join(missing)}")

    # A typo must not silently become a new field.
    unknown = sorted(set(value) - set(ALL_FIELDS))
    _require(not unknown, f"record has unknown field(s): {', '.join(unknown)}")

    _require_choice(value["status"], STATUSES, "status")
    _require_choice(value["source_class"], SOURCE_CLASSES, "source_class")
    _require_choice(value["provenance_kind"], PROVENANCE_KINDS, "provenance_kind")
    _require_choice(value["evidence_tier"], EVIDENCE_TIERS, "evidence_tier")
    _require_choice(value["confidence"], CONFIDENCES, "confidence")

    _validate_applicability(value["applicability"])
    _validate_source_locator(value["source_locator"])
    for name in ("source_digest", "retrieved_at", "target"):
        _require_text(value[name], name)

    _validate_conditionals(value)

    supersedes = value["supersedes"]
    if supersedes is not None:
        _require_text(supersedes, "supersedes")

    stated = value[RECORD_ID_FIELD]
    _require_text(stated, RECORD_ID_FIELD)
    computed = compute_record_id(value)
    _require(
        stated == computed,
        f"record_id does not reproduce from the record content: "
        f"stated {stated!r}, computed {computed!r}",
    )
    return value


def verdict_for(record: object) -> RecordVerdict:
    """Non-raising form for the operator report: one verdict per record, always."""
    stated = record.get(RECORD_ID_FIELD) if isinstance(record, dict) else None
    status = record.get("status") if isinstance(record, dict) else None
    identifier = stated if isinstance(stated, str) and stated else "-"
    rendered = status if isinstance(status, str) and status else "-"
    try:
        validate_record(record)
    except HarvestValidationError as exc:
        return RecordVerdict(identifier, rendered, False, str(exc))
    return RecordVerdict(identifier, rendered, True)


def validate_corpus(records) -> list[RecordVerdict]:
    """Structural verdicts plus the two rules that only exist across records.

    A record is never edited in place, so `supersedes` must resolve inside the corpus
    being validated — a dangling pointer means the superseded record was deleted.
    """
    materialized = list(records)
    verdicts = [verdict_for(record) for record in materialized]

    known = {
        verdict.record_id
        for verdict in verdicts
        if verdict.ok and verdict.record_id != "-"
    }
    seen: dict[str, int] = {}
    for index, verdict in enumerate(verdicts):
        if not verdict.ok:
            continue
        record = materialized[index]
        first = seen.setdefault(verdict.record_id, index)
        if first != index:
            verdicts[index] = RecordVerdict(
                verdict.record_id,
                verdict.status,
                False,
                f"duplicate record_id, already defined at position {first}",
            )
            continue
        target = record.get("supersedes")
        if target is not None and target not in known:
            verdicts[index] = RecordVerdict(
                verdict.record_id,
                verdict.status,
                False,
                f"supersedes points at {target!r}, which is not a record_id in this corpus",
            )
    return verdicts
