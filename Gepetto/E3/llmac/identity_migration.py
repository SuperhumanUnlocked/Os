"""Identity-migration cutover records + the additive status overlay (concept §8 supersession).

A cutover record is the immutable boundary between two subject-identity rules: it maps every old
subject_id to the new one, so a completed bundle still filed under a dead id resolves to the live
subject without the bundle ever being touched. The overlay only annotates a scanned run — it never
re-keys, regroups, or hides one. Store shape and hashing are shared with the reclassification
sibling (evidence.py); the semantics are not: this is rule replacement, not run reinterpretation.
"""

from __future__ import annotations

import json
from pathlib import Path

from Gepetto.E3.llmac.evidence import (
    IDENTITY_MIGRATION_DIR,
    TEMP_SUFFIX,
    _atomic_write_json,
    _sha256_file,
)
from Gepetto.E3.llmac.identity import IdValidationError, validate_id, validate_run_event_id

IDENTITY_MIGRATION_INDEX_NAME = "hash_index.json"
IDENTITY_MIGRATION_SCHEMA = "gate-identity-migration@v1"

MIGRATION_FIELDS = (
    "schema",
    "migration_id",
    "old_identity_rule",
    "new_identity_rule",
    "effective_from",
    "reason",
    "subjects",
)
EFFECTIVE_FROM_FIELDS = ("commit", "timestamp")
SUBJECT_FIELDS = (
    "old_subject_id",
    "new_subject_id",
    "old_campaign_id",
    "new_campaign_id",
    "old_served_model_name",
    "new_served_model_name",
    "snapshot_reference",
    "affected_run_event_ids",
)

IDENTITY_CURRENT = "CURRENT"
IDENTITY_SUPERSEDED = "SUPERSEDED"
IDENTITY_LEGACY_UNMAPPED = "LEGACY_UNMAPPED"
IDENTITY_TARGET_MISSING = "SUPERSESSION_TARGET_MISSING"


class IdentityMigrationError(ValueError):
    """A migration record is malformed, non-bijective, or contradicts another."""


class IdentitySupersessionCycle(IdentityMigrationError):
    """The supersession chain loops back on itself; no current identity is resolvable."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise IdentityMigrationError(message)


def _require_id(value: object, label: str, *, run_event: bool = False) -> None:
    """A bad id is a malformed record, not an id-layer surprise — re-raise in our own type."""
    try:
        validate_run_event_id(value) if run_event else validate_id(value)
    except IdValidationError as exc:
        raise IdentityMigrationError(f"{label}: {exc}") from exc


def validate_migration_record(record: object) -> dict:
    """Structure + bijection. A null new_subject_id is a legal 'retired, target unassigned'
    marker; every non-null side stays one-to-one so no two old ids collapse onto one new id."""
    _require(isinstance(record, dict), f"record must be a mapping, got {type(record).__name__}")
    missing = [name for name in MIGRATION_FIELDS if name not in record]
    _require(not missing, f"migration record missing required field(s): {', '.join(missing)}")
    _require(
        record["schema"] == IDENTITY_MIGRATION_SCHEMA,
        f"schema must be {IDENTITY_MIGRATION_SCHEMA!r}, got {record['schema']!r}",
    )
    _require_id(record["migration_id"], "migration_id")
    for name in ("old_identity_rule", "new_identity_rule"):
        _require(
            isinstance(record[name], str) and record[name].strip(),
            f"{name} must be a non-empty string",
        )
    _require(
        record["old_identity_rule"] != record["new_identity_rule"],
        "a migration must change the identity rule",
    )
    effective = record["effective_from"]
    _require(isinstance(effective, dict), "effective_from must be a mapping")
    for name in EFFECTIVE_FROM_FIELDS:
        _require(
            isinstance(effective.get(name), str) and effective[name].strip(),
            f"effective_from.{name} must be a non-empty string",
        )
    _require(str(record.get("reason") or "").strip(), "a migration requires a non-empty reason")

    subjects = record["subjects"]
    _require(isinstance(subjects, list) and subjects, "subjects must be a non-empty list")
    old_ids: set[str] = set()
    new_ids: set[str] = set()
    for entry in subjects:
        _require(isinstance(entry, dict), "each subject entry must be a mapping")
        emiss = [name for name in SUBJECT_FIELDS if name not in entry]
        _require(not emiss, f"subject entry missing required field(s): {', '.join(emiss)}")
        old = entry["old_subject_id"]
        new = entry["new_subject_id"]
        _require_id(old, "old_subject_id")
        _require(old not in old_ids, f"duplicate old_subject_id: {old}")
        old_ids.add(old)
        if new is not None:
            _require_id(new, "new_subject_id")
            _require(old != new, "a migration entry must move the subject_id")
            _require(new not in new_ids, f"non-bijective: new_subject_id repeats: {new}")
            new_ids.add(new)
        run_events = entry["affected_run_event_ids"]
        _require(isinstance(run_events, list), "affected_run_event_ids must be a list")
        for run_event in run_events:
            _require_id(run_event, "affected_run_event_id", run_event=True)
    overlap = old_ids & new_ids
    _require(
        not overlap,
        f"old and new id spaces overlap, so a run could be its own successor: {sorted(overlap)}",
    )
    return record


def identity_migration_path(root: Path, migration_id: str) -> Path:
    """Sibling of the reclassification store, never under a bundle tree — the immutability
    guard is path-based, so a record inside completed/ could not be written at all."""
    validate_id(migration_id)
    return Path(root) / IDENTITY_MIGRATION_DIR / f"{migration_id}.json"


def write_identity_migration(root: Path, record: dict) -> Path:
    """Immutable: a second write of the same migration_id must carry byte-identical content,
    so a cutover boundary can be re-asserted but never quietly rewritten."""
    validate_migration_record(record)
    target = identity_migration_path(root, record["migration_id"])
    if target.is_file():
        existing = json.loads(target.read_text(encoding="utf-8"))
        if existing != record:
            raise IdentityMigrationError(
                f"migration {record['migration_id']} already recorded with different content; "
                "a cutover record is immutable"
            )
    target.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write_json(target, record)
    write_identity_migration_index(root)
    return target


def write_identity_migration_index(root: Path) -> Path:
    """Same hashing convention as a bundle's hash index — one hashing path, not a new one."""
    directory = Path(root) / IDENTITY_MIGRATION_DIR
    directory.mkdir(parents=True, exist_ok=True)
    entries = {
        item.name: _sha256_file(item)
        for item in sorted(directory.iterdir())
        if item.is_file()
        and item.name != IDENTITY_MIGRATION_INDEX_NAME
        and not item.name.endswith(TEMP_SUFFIX)
    }
    target = directory / IDENTITY_MIGRATION_INDEX_NAME
    _atomic_write_json(target, {"algorithm": "sha256", "files": entries})
    return target


def read_identity_migrations(root: Path) -> tuple[list[dict], list[str]]:
    """Every loadable record, plus a warning per file that would not load. Tolerant by design:
    a corrupt or absent record must never break status — the scan still lists every bundle."""
    directory = Path(root) / IDENTITY_MIGRATION_DIR
    records: list[dict] = []
    warnings: list[str] = []
    if not directory.is_dir():
        return records, warnings
    for item in sorted(directory.iterdir()):
        if (
            not item.is_file()
            or item.name == IDENTITY_MIGRATION_INDEX_NAME
            or item.name.endswith(TEMP_SUFFIX)
        ):
            continue
        try:
            record = json.loads(item.read_text(encoding="utf-8"))
            validate_migration_record(record)
        except (OSError, ValueError) as exc:
            warnings.append(f"identity-migration record {item.name} unreadable, ignored: {exc}")
            continue
        records.append(record)
    return records, warnings


class IdentityMigrationMap:
    """The resolved forward map across all cutover records. Read-only after construction."""

    def __init__(
        self,
        forward: dict[str, str],
        retired_without_target: dict[str, str | None],
        all_new: set[str],
        rule_by_old: dict[str, str],
        new_rule: str | None,
        warnings: list[str],
    ) -> None:
        self.forward = forward
        self.retired_without_target = retired_without_target
        self.all_new = all_new
        self.rule_by_old = rule_by_old
        self.new_rule = new_rule
        self.warnings = warnings

    @property
    def has_records(self) -> bool:
        return bool(self.forward or self.retired_without_target or self.all_new)


def build_identity_map(records: list[dict], warnings: tuple[str, ...] = ()) -> IdentityMigrationMap:
    forward: dict[str, str] = {}
    retired: dict[str, str | None] = {}
    rule_by_old: dict[str, str] = {}
    all_new: set[str] = set()
    new_rule: str | None = None
    collected = list(warnings)
    for record in records:
        new_rule = record["new_identity_rule"]
        for entry in record["subjects"]:
            old = entry["old_subject_id"]
            new = entry["new_subject_id"]
            rule_by_old[old] = record["old_identity_rule"]
            if new is None:
                retired[old] = None
                continue
            if old in forward and forward[old] != new:
                collected.append(
                    f"conflicting supersession for {old}: {forward[old]} vs {new}"
                )
            forward[old] = new
            all_new.add(new)
    return IdentityMigrationMap(forward, retired, all_new, rule_by_old, new_rule, collected)


def load_identity_map(root: Path) -> IdentityMigrationMap:
    records, warnings = read_identity_migrations(root)
    return build_identity_map(records, tuple(warnings))


def resolve_identity(imap: IdentityMigrationMap, subject_id: str) -> dict:
    """Where a scanned subject_id stands against the cutover record. Never guesses: an id no
    record mentions is LEGACY_UNMAPPED, not silently mapped."""
    if subject_id in imap.forward:
        immediate = imap.forward[subject_id]
        terminal = _follow_chain(imap.forward, subject_id)
        if terminal in imap.retired_without_target:
            return {
                "identity_rule": imap.rule_by_old.get(subject_id),
                "identity_status": IDENTITY_TARGET_MISSING,
                "superseded_by": immediate,
                "current_subject_id": None,
            }
        return {
            "identity_rule": imap.rule_by_old.get(subject_id),
            "identity_status": IDENTITY_SUPERSEDED,
            "superseded_by": immediate,
            "current_subject_id": terminal,
        }
    if subject_id in imap.retired_without_target:
        return {
            "identity_rule": imap.rule_by_old.get(subject_id),
            "identity_status": IDENTITY_TARGET_MISSING,
            "superseded_by": None,
            "current_subject_id": None,
        }
    if subject_id in imap.all_new:
        return {
            "identity_rule": imap.new_rule,
            "identity_status": IDENTITY_CURRENT,
            "superseded_by": None,
            "current_subject_id": subject_id,
        }
    return {
        "identity_rule": None,
        "identity_status": IDENTITY_LEGACY_UNMAPPED,
        "superseded_by": None,
        "current_subject_id": None,
    }


def _follow_chain(forward: dict[str, str], start: str) -> str:
    """Walk old→new to the terminal id, refusing a cycle rather than looping forever."""
    seen = [start]
    current = start
    while current in forward:
        nxt = forward[current]
        if nxt in seen:
            raise IdentitySupersessionCycle(
                f"supersession cycle: {' -> '.join(seen)} -> {nxt}"
            )
        seen.append(nxt)
        current = nxt
    return current
