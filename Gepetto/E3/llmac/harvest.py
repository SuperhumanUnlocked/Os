"""Harvest record schema v1 + validator (W5 AP-1). Pure: no I/O, no record authoring.

This module is the mold. It says what a harvest record must look like and refuses
anything else; AP-2b fills it. Canonicalization and hashing are imported from
identity.py — a second canonicalizer would mean two digests for one record.
"""

from __future__ import annotations

from dataclasses import dataclass

from Gepetto.E3.llmac.identity import sha256_id

RECORD_SCHEMA_VERSION = 1
RECORD_SCHEMA_VERSIONS = (RECORD_SCHEMA_VERSION,)

# The four mandatory classes. Deliberately NOT subjects.PROVENANCE_SOURCES: that tuple
# answers "where did this launch parameter's value come from", a different axis, and only
# `vendor_playbook` is common to both.
SOURCE_CLASSES = ("model_card", "vendor_playbook", "container_docs", "known_issues")

STATUS_FOUND = "FOUND"
STATUS_ABSENT_VERIFIED = "ABSENT_VERIFIED"
STATUS_NOT_APPLICABLE = "NOT_APPLICABLE"
STATUSES = (STATUS_FOUND, STATUS_ABSENT_VERIFIED, STATUS_NOT_APPLICABLE)

PROVENANCE_DERIVED = "DERIVED_CONSTRAINT"
PARAMETER_PROVENANCES = (
    "GUIDANCE_FACT",
    PROVENANCE_DERIVED,
    "EMPIRICAL_OBSERVATION",
    "OPERATOR_OVERRIDE",
    "CONTRACT_DEFAULT",
)

# A record bound to one runtime column, or reusable across all of them.
RUNTIME_ALL = "ALL"
APPLICABILITY_FIELDS = ("model", "runtime", "platform")

# An immutable locator pins the source to bytes that cannot later change underneath the
# record. Exactly one variant per record; a mixed key set is ambiguous, not permissive.
LOCATOR_VARIANTS = {
    "repo": ("repo_id", "revision"),
    "image": ("image_digest",),
    "url": ("url", "retrieved_at"),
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
    "parameter_provenance",
    "confidence",
    "authority",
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
    for name in APPLICABILITY_FIELDS:
        _require_text(block[name], f"applicability.{name}")
    return block


def _validate_source_locator(value: object) -> str:
    """Returns the variant name; exactly one variant's key set must be present."""
    block = _require_mapping(value, "source_locator")
    _require(bool(block), "source_locator must not be empty")
    keys = set(block)
    matched = [name for name, fields in LOCATOR_VARIANTS.items() if keys == set(fields)]
    shapes = "; ".join(
        "{}: {}".format(name, "+".join(fields)) for name, fields in LOCATOR_VARIANTS.items()
    )
    _require(
        len(matched) == 1,
        f"source_locator must match exactly one immutable variant ({shapes}), "
        f"got key(s): {', '.join(sorted(keys)) or '<none>'}",
    )
    for name in LOCATOR_VARIANTS[matched[0]]:
        _require_text(block[name], f"source_locator.{name}")
    return matched[0]


def _validate_conditionals(record: dict) -> None:
    """Every conditional field is required-iff, so presence and absence are both checked."""
    status = record["status"]
    provenance = record["parameter_provenance"]

    demanded = set(_STATUS_DEMANDS[status])
    if provenance == PROVENANCE_DERIVED:
        demanded |= {"derivation_rule", "rule_version"}

    for name in CONDITIONAL_FIELDS:
        present = name in record
        if name in demanded:
            _require(
                present,
                f"status={status} / parameter_provenance={provenance} requires {name!r}",
            )
            _require_text(record[name], name)
        else:
            _require(
                not present,
                f"{name!r} is not permitted for status={status} / "
                f"parameter_provenance={provenance}",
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

    _require(
        value["status"] in STATUSES,
        f"status must be one of {STATUSES}, got {value['status']!r}",
    )
    _require(
        value["source_class"] in SOURCE_CLASSES,
        f"source_class must be one of {SOURCE_CLASSES}, got {value['source_class']!r}",
    )
    _require(
        value["parameter_provenance"] in PARAMETER_PROVENANCES,
        f"parameter_provenance must be one of {PARAMETER_PROVENANCES}, "
        f"got {value['parameter_provenance']!r}",
    )

    _validate_applicability(value["applicability"])
    _validate_source_locator(value["source_locator"])
    for name in ("source_digest", "retrieved_at", "target", "confidence", "authority"):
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
