# ---
# Header_Standard: "V1.4"
# Title: "E3 Assessment Qualification Store"
# DocType: "Code"
# CodeType: "Store"
# System: "Gepetto"
# Component: "Gepetto.E3.AssessmentQualificationStore"
# FilePath: "Gepetto/E3/assessment/qualification_store.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Sole truth for model qualification: append-only store, purge invariant, scratch GC, ledger view."
# DocID: "bl134-assessment-qualification-store-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.AssessmentMeasurementRecords", "Gepetto.E3.AssessmentTaskInventory"]
# DependsOn: []
# ---

"""Append-only qualification store, purge invariant, scratch GC and ledger view.

This module is the SOLE truth about which model is qualified at which tier.
`MODEL_LEDGER.md` is a rendered view of this file and is git-ignored; the store
is the thing that is backed up, reviewed and trusted. Nothing here writes to the
registry, and nothing here knows about SSH or Docker.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .contracts import ContractError, canonical_json
from .inventory import V1_DIMENSIONS, OutputMode
from .records import (
    CANDIDATE_READINESS_CRITERIA,
    DimensionOutcome,
    QualificationRecord,
    TestDepth,
    TestDepthDecision,
    Tier,
    Verdict,
    is_dispersion_metric,
)
from .rollup import UPSTREAM_METRICS_KEY

QUALIFICATION_SCHEMA_VERSION = 1
_PACKAGE_ROOT = Path(__file__).resolve().parent
DEFAULT_QUALIFICATION_PATH = (
    _PACKAGE_ROOT / "baseline" / "qualification_store_v1.jsonl"
)
DEFAULT_LEDGER_PATH = _PACKAGE_ROOT / "baseline" / "MODEL_LEDGER.md"

_DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")

# WO-6-B1, PL ruling. The GC resolves paths EXCLUSIVELY through the record's
# `scratch_dir_name`, never through `run_id`. The wrapper's run id is
# `run:<hex>` and `run:abc` is not a directory name on Windows -- it names an
# alternate data stream on a file called `run` -- so a collector that built a
# path out of the run id could never be right. The run id stays what the caller
# NAMES a run by; the directory name is a separate recorded fact, and this
# pattern is the same one `records.py` enforces when the record is written.
_SCRATCH_DIR_NAME = re.compile(r"^[0-9a-f]{8,64}$")

# The lifecycle of the RUN behind a qualification. TERMINAL means nothing more
# will be written about that run, which is the precondition the GC checks before
# it deletes anything.
RUN_STATE_IN_PROGRESS = "in_progress"
RUN_STATE_COMPLETED = "completed"
RUN_STATE_ABORTED = "aborted"
RUN_STATE_RETIRED = "retired"
RUN_STATE_OPERATOR_ENTERED = "operator_entered"
RUN_STATES = (
    RUN_STATE_IN_PROGRESS,
    RUN_STATE_COMPLETED,
    RUN_STATE_ABORTED,
    RUN_STATE_RETIRED,
    RUN_STATE_OPERATOR_ENTERED,
)
TERMINAL_RUN_STATES = frozenset(
    {
        RUN_STATE_COMPLETED,
        RUN_STATE_ABORTED,
        RUN_STATE_RETIRED,
        RUN_STATE_OPERATOR_ENTERED,
    }
)

PURGE_RETAINED = "retained"
PURGE_PURGED = "purged"
PURGE_NOT_APPLICABLE = "not_applicable"
PURGE_STATUSES = (PURGE_RETAINED, PURGE_PURGED, PURGE_NOT_APPLICABLE)

_ENVELOPE_FIELDS = (
    "qualification_schema_version",
    "store_record_identity",
    "subject_identity",
    "record_revision",
    "run_state",
    "experience_report",
    "recorded_at",
    "qualification",
)

# Ledger columns are bound to the declared V1 dimension set rather than to a
# second hardcoded list, so a dimension added there cannot silently vanish from
# the ledger. Sorted, because `V1_DIMENSIONS` is a frozenset and the ledger has
# to render identically on every machine.
LEDGER_DIMENSIONS = tuple(sorted(V1_DIMENSIONS))

# These three metric names are read out of whichever `DimensionOutcome.metrics`
# carries them. No upstream contract fixes them today, so a record that does not
# carry them renders as an em dash rather than as a zero -- an absent
# measurement must never look like a measured zero.
THROUGHPUT_METRIC = "tokens_per_second"
TTCR_METRIC = "ttcr_seconds"
CAP_RATE_METRIC = "completion_cap_rate"

_TIER_ORDER = {tier.value: index for index, tier in enumerate(Tier)}


class QualificationStoreError(ValueError):
    """A qualification record or store violates the closed V1 boundary."""


def _plain(value: Any) -> Any:
    """Cross frozen Assessment values through the existing canonical boundary."""
    return json.loads(canonical_json(value))


def _identity(payload: Mapping[str, Any]) -> str:
    framed = b"assessment-qualification-store-record-v1\0" + canonical_json(payload)
    return f"sha256:{hashlib.sha256(framed).hexdigest()}"


def _text(value: Any, *, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise QualificationStoreError(f"{field} must be a non-empty string")
    return value


def _digest(value: Any, *, field: str) -> str:
    if not isinstance(value, str) or _DIGEST.fullmatch(value) is None:
        raise QualificationStoreError(f"{field} must be a canonical sha256 digest")
    return value


def _iso_utc(value: Any, *, field: str) -> str:
    """Validated, but NEVER authority for ordering. See `active_records`."""
    text = _text(value, field=field)
    try:
        moment = datetime.fromisoformat(text)
    except ValueError as error:
        raise QualificationStoreError(
            f"{field} must be an ISO-8601 timestamp"
        ) from error
    if moment.tzinfo is None or moment.utcoffset() != timedelta(0):
        raise QualificationStoreError(f"{field} must be an ISO-8601 UTC timestamp")
    return text


def _qualification_of(record: Mapping[str, Any]) -> QualificationRecord:
    try:
        return QualificationRecord.from_dict(record["qualification"])
    except ContractError as error:
        raise QualificationStoreError(
            f"stored qualification is not a valid record: {error}"
        ) from error


def _purge_precondition_met(
    *, run_state: str, has_ruling: bool, experience_report: str | None
) -> bool:
    """The one condition that both lets `purge_status` move and lets the GC run.

    One function, two callers, deliberately: WO-6-B left the GC gated on
    "terminal" alone, and the PL ruling closed that -- a finished but unjudged
    run must not lose its evidence, and "terminal implies ruled" breaks the day
    a sixth terminal state is added. Sharing the predicate is what keeps the two
    gates from drifting apart when that happens.
    """
    if run_state == RUN_STATE_IN_PROGRESS:
        return False
    if run_state in (RUN_STATE_ABORTED, RUN_STATE_RETIRED):
        return True
    return has_ruling and bool(str(experience_report or "").strip())


def _validate_purge(
    qualification: QualificationRecord,
    *,
    run_state: str,
    experience_report: str | None,
) -> None:
    """THE PURGE INVARIANT.

    `purged` is a claim that the run's working data is gone. It may only be made
    once the thing that data was FOR exists: an adoption ruling and the written
    experience report. The one other way to earn it is a terminal abort or
    retirement -- there the run produced no adoption to write up, and holding its
    scratch forever protects nothing.

    Never while the run is still in progress: data that is still being produced
    cannot already be disposed of.
    """
    status = qualification.purge_status
    if status not in PURGE_STATUSES:
        raise QualificationStoreError(
            f"purge_status must be one of {list(PURGE_STATUSES)}, not {status!r}"
        )
    if status != PURGE_PURGED:
        return
    if _purge_precondition_met(
        run_state=run_state,
        has_ruling=qualification.adoption_ruling is not None,
        experience_report=experience_report,
    ):
        return
    if run_state == RUN_STATE_IN_PROGRESS:
        raise QualificationStoreError(
            "a run that is still in progress cannot be recorded as purged"
        )
    if qualification.adoption_ruling is None:
        raise QualificationStoreError(
            "purge requires an adoption ruling in the record, or a terminal "
            "abort/retirement state"
        )
    if experience_report is None or not str(experience_report).strip():
        raise QualificationStoreError(
            "purge requires the experience report reference in the record"
        )


def _validate_record(record: Any) -> dict[str, Any]:
    """Validate one complete store envelope and return it as plain JSON."""
    if not isinstance(record, Mapping):
        raise QualificationStoreError("qualification record must be a JSON object")
    expected = set(_ENVELOPE_FIELDS)
    if set(record) != expected:
        missing = sorted(expected - set(record))
        unknown = sorted(set(record) - expected)
        raise QualificationStoreError(
            f"qualification record fields do not match V1; "
            f"missing={missing}, unknown={unknown}"
        )
    plain = _plain(record)
    if plain["qualification_schema_version"] != QUALIFICATION_SCHEMA_VERSION:
        raise QualificationStoreError("unsupported qualification schema version")
    _digest(plain["store_record_identity"], field="store_record_identity")
    _digest(plain["subject_identity"], field="subject_identity")
    revision = plain["record_revision"]
    if type(revision) is not int or revision < 1:
        raise QualificationStoreError("record_revision must be a positive integer")
    if plain["run_state"] not in RUN_STATES:
        raise QualificationStoreError(
            f"run_state must be one of {list(RUN_STATES)}, "
            f"not {plain['run_state']!r}"
        )
    report = plain["experience_report"]
    if report is not None:
        _text(report, field="experience_report")
    _iso_utc(plain["recorded_at"], field="recorded_at")
    qualification = _qualification_of(plain)
    if qualification.subject_identity != plain["subject_identity"]:
        raise QualificationStoreError(
            "envelope subject_identity does not match the stored qualification"
        )
    _validate_purge(
        qualification, run_state=plain["run_state"], experience_report=report
    )
    if plain["store_record_identity"] != _identity(_payload(plain)):
        raise QualificationStoreError(
            "store_record_identity does not match the complete record"
        )
    return plain


def _payload(record: Mapping[str, Any]) -> dict[str, Any]:
    return {
        name: record[name]
        for name in _ENVELOPE_FIELDS
        if name != "store_record_identity"
    }


def create_qualification_record(
    *,
    qualification: QualificationRecord,
    record_revision: int,
    run_state: str,
    recorded_at: str,
    experience_report: str | None = None,
) -> dict[str, Any]:
    """Build one store envelope around a finished `QualificationRecord`.

    The envelope carries what the store owns and the record deliberately does
    not: the monotone revision, the run's lifecycle state, and the reference to
    the written experience report. `QualificationRecord` stays a pure value and
    keeps its own identity; this adds the storage facts around it.
    """
    if not isinstance(qualification, QualificationRecord):
        raise QualificationStoreError(
            "qualification must be a QualificationRecord"
        )
    record = {
        "qualification": qualification.to_dict(),
        "qualification_schema_version": QUALIFICATION_SCHEMA_VERSION,
        "record_revision": record_revision,
        "recorded_at": recorded_at,
        "run_state": run_state,
        "experience_report": experience_report,
        "store_record_identity": "",
        "subject_identity": qualification.subject_identity,
    }
    record["store_record_identity"] = _identity(_payload(_plain(record)))
    return _validate_record(record)


def _validate_revisions(records: Sequence[Mapping[str, Any]]) -> None:
    """Every subject's revisions run 1, 2, 3 ... in file order. No gap, no step back.

    A gap means a record was lost; a step back means one was replayed or
    hand-edited. Both are refused rather than reconciled -- the store's whole
    value is that its order is the order things happened in.
    """
    seen: dict[str, int] = {}
    for position, record in enumerate(records, 1):
        subject = record["subject_identity"]
        revision = record["record_revision"]
        expected = seen.get(subject, 0) + 1
        if revision != expected:
            raise QualificationStoreError(
                f"record {position} for subject {subject} has record_revision "
                f"{revision}, expected {expected} "
                f"({'gap' if revision > expected else 'regression'})"
            )
        seen[subject] = revision


def read_records(
    path: str | Path = DEFAULT_QUALIFICATION_PATH,
) -> tuple[dict[str, Any], ...]:
    """Read and validate the complete store in persisted order.

    EVERY line is parsed and validated. A line this function cannot read makes
    it raise; it never skips a line and never stops early at the first bad one.
    A store that silently swallows its newest record is worse than one that
    refuses to open: the first is a wrong answer nobody notices, the second is a
    loud failure somebody fixes.
    """
    path = Path(path)
    if not path.exists():
        return ()
    if not path.is_file():
        raise QualificationStoreError(f"qualification store is not a file: {path}")
    records: list[dict[str, Any]] = []
    identities: set[str] = set()
    text = path.read_text(encoding="utf-8")
    # A store that does not end in a newline lost its last line to a partial
    # write. `splitlines` would hand back that truncated fragment as if it were
    # whole, so the file's own framing is checked before anything is parsed.
    if text and not text.endswith("\n"):
        raise QualificationStoreError(
            "qualification store does not end in a newline; "
            "its last record is truncated"
        )
    for line_number, line in enumerate(text.splitlines(), 1):
        if not line:
            raise QualificationStoreError(f"blank JSONL record at line {line_number}")
        try:
            raw = json.loads(line)
        except json.JSONDecodeError as error:
            raise QualificationStoreError(
                f"invalid JSONL record at line {line_number}: {error}"
            ) from error
        record = _validate_record(raw)
        if canonical_json(record).decode("utf-8") != line:
            raise QualificationStoreError(
                f"non-canonical JSONL record at line {line_number}"
            )
        identity = record["store_record_identity"]
        if identity in identities:
            raise QualificationStoreError(
                f"duplicate store record identity at line {line_number}"
            )
        identities.add(identity)
        records.append(record)
    _validate_revisions(records)
    return tuple(records)


def _write_records(path: Path, records: Sequence[Mapping[str, Any]]) -> None:
    """Render the WHOLE store into a sibling temp file and atomically replace.

    LOGICALLY append-only, PHYSICALLY a full rewrite. There is no in-place
    append anywhere in this module, and that is deliberate: an interrupted
    `open(..., "a")` leaves half a JSON line behind, and half a line is exactly
    the state `read_records` has to refuse -- so the store would be unopenable
    after a power cut instead of merely missing its newest record.

    The full render is chosen for a store of order 10^1..10^2 records, which is
    what one qualification per subject per change gives us. It is NOT a design
    that scales: at 10^4 records this rewrites megabytes per append and should
    be replaced by a segmented store, not tuned.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = b"".join(canonical_json(record) + b"\n" for record in records)
    temporary_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", dir=path.parent, prefix=f".{path.name}.", delete=False
        ) as temporary:
            temporary_name = temporary.name
            temporary.write(payload)
            temporary.flush()
            os.fsync(temporary.fileno())
        os.replace(temporary_name, path)
        temporary_name = None
    finally:
        if temporary_name is not None and os.path.exists(temporary_name):
            os.unlink(temporary_name)


def append_record(
    record: Mapping[str, Any],
    path: str | Path = DEFAULT_QUALIFICATION_PATH,
) -> dict[str, Any]:
    """Append one validated record to the store, atomically.

    No historical line is ever edited. A tier change -- STACK to LEGACY, say --
    is a NEW record with the next revision, so the store keeps the reason the
    previous tier was granted alongside the reason it was withdrawn.
    """
    candidate = _validate_record(record)
    path = Path(path)
    records = read_records(path)
    identity = candidate["store_record_identity"]
    if any(existing["store_record_identity"] == identity for existing in records):
        raise QualificationStoreError(
            f"store already holds record identity {identity}"
        )
    _validate_revisions((*records, candidate))
    _write_records(path, (*records, candidate))
    return candidate


def next_revision(
    subject_identity: str, path: str | Path = DEFAULT_QUALIFICATION_PATH
) -> int:
    """The revision the next record for this subject has to carry."""
    _digest(subject_identity, field="subject_identity")
    revisions = [
        record["record_revision"]
        for record in read_records(path)
        if record["subject_identity"] == subject_identity
    ]
    return max(revisions, default=0) + 1


def active_records(
    path: str | Path = DEFAULT_QUALIFICATION_PATH,
) -> dict[str, dict[str, Any]]:
    """Active truth: the LAST record per subject, authoritative by FILE ORDER.

    Timestamps are never authority. `recorded_at` is validated so it cannot be
    nonsense, and it is displayed -- but a clock that was wrong, a machine in
    another timezone, or two records written inside the same second must not be
    able to reorder the store. The order the records were appended in IS the
    order of events, and that order is the file.
    """
    return active_from(read_records(path))


def active_from(
    records: Iterable[Mapping[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Last record per subject over an already-read sequence, in file order."""
    active: dict[str, dict[str, Any]] = {}
    for record in records:
        active[record["subject_identity"]] = dict(record)
    return active


def subject_history(
    subject_identity: str, path: str | Path = DEFAULT_QUALIFICATION_PATH
) -> tuple[dict[str, Any], ...]:
    """Every record ever written for one subject, in file order."""
    _digest(subject_identity, field="subject_identity")
    return tuple(
        record
        for record in read_records(path)
        if record["subject_identity"] == subject_identity
    )


# ---------------------------------------------------------------------------
# Scratch garbage collection
# ---------------------------------------------------------------------------


def _latest_by_run_id(
    records: Sequence[Mapping[str, Any]],
) -> dict[str, Mapping[str, Any]]:
    """Latest record per run id, in file order."""
    latest: dict[str, Mapping[str, Any]] = {}
    for record in records:
        latest[record["qualification"]["run_id"]] = record
    return latest


def _scratch_directory_name(record: Mapping[str, Any], *, run_id: str) -> str:
    """The recorded directory name, re-checked here before it becomes a path.

    `records.py` already refused a name that does not match its run id, so this
    is the second reading of the same fact. It stays because the value is about
    to be concatenated onto a filesystem root: a store written by an older
    schema, or edited by hand past the identity check, must not reach `mkdir`'s
    cousin with a name nobody validated on THIS side of the boundary.
    """
    name = record["qualification"]["scratch_dir_name"]
    if name is None:
        raise QualificationStoreError(
            f"refusing to collect {run_id!r}: its record names no scratch "
            "directory, so there is nothing this run owns to delete"
        )
    if not isinstance(name, str) or _SCRATCH_DIR_NAME.fullmatch(name) is None:
        raise QualificationStoreError(
            f"refusing to collect {run_id!r}: scratch_dir_name {name!r} is not "
            "8-64 lowercase hex characters"
        )
    if name != run_id.removeprefix("run:"):
        raise QualificationStoreError(
            f"refusing to collect {run_id!r}: scratch_dir_name {name!r} does "
            "not come from that run id"
        )
    return name


def _refuse_reparse(candidate: Path, *, fence: Path) -> Path:
    """Refuse any symlink, junction or other escape out of the fenced directory.

    Every symlink and reparse point inside the tree is refused, not just the
    ones that currently point outward. Deciding that a link is "safe" means
    reasoning about what it points at between the check and the unlink, and this
    is the one function in the system that destroys data: a false refusal costs
    disk space, a false accept costs whatever the link pointed at.
    """
    if candidate.is_symlink() or os.path.isjunction(candidate):
        raise QualificationStoreError(
            f"refusing to collect {candidate}: it is a symlink or reparse point"
        )
    resolved = candidate.resolve(strict=True)
    if resolved == fence or not resolved.is_relative_to(fence):
        raise QualificationStoreError(
            f"refusing to collect {candidate}: {resolved} is not a strict "
            f"descendant of {fence}"
        )
    return resolved


def _collect_targets(current: Path, *, fence: Path, targets: list[Path]) -> None:
    """Depth-first, children before parents, every entry re-checked on the way."""
    with os.scandir(current) as entries:
        children = sorted(entries, key=lambda entry: entry.name)
    for entry in children:
        candidate = Path(entry.path)
        _refuse_reparse(candidate, fence=fence)
        if entry.is_dir(follow_symlinks=False):
            _collect_targets(candidate, fence=fence, targets=targets)
        targets.append(candidate)


def collect_run_scratch(
    run_ids: Sequence[str],
    *,
    scratch_root: str | Path,
    path: str | Path = DEFAULT_QUALIFICATION_PATH,
) -> dict[str, tuple[str, ...]]:
    """Delete the working data under `<scratch_root>/<scratch_dir_name>`.

    THE DANGEROUS FUNCTION. It takes run ids, never a free path, and it never
    builds a path out of a run id either: the directory comes from the record's
    own `scratch_dir_name`, so a run id carrying a `:` cannot produce a path at
    all. Everything is validated for EVERY run id before ANY file is removed, so
    a refusal on the third id cannot leave the first two half collected.

    Refused, always by raising and never by warning and continuing:

    * a run id the store has never seen, or whose latest record is not terminal
    * a run whose SUBJECT's active record has not met the purge precondition --
      an adoption ruling plus the experience report reference, or a terminal
      abort/retirement. TERMINAL IS NOT ENOUGH: a finished but unjudged run must
      not lose the evidence it will be judged on, and leaning on "terminal
      implies ruled" breaks the day a sixth terminal state is added.
    * a record that names no scratch directory, or one whose recorded name is
      not 8-64 lowercase hex characters derived from its run id
    * a `scratch_root` that is not an existing absolute directory
    * a run directory that is not a direct child of the canonical scratch root
    * any symlink, junction or reparse point anywhere in the tree
    * any target that does not canonically resolve to a STRICT descendant of
      the canonical run directory

    `scratch_root` itself and the run directory itself are never deletable: the
    directory survives as an empty marker that the run existed and was
    collected.

    The purge precondition being met is not the same as the record SAYING
    `purged`. Append the purged record and collect in either order -- both are
    gated on the same predicate (`_purge_precondition_met`), so neither can run
    before the subject has actually been judged.
    """
    root = Path(scratch_root)
    if not root.is_absolute():
        raise QualificationStoreError(
            f"scratch_root must be an absolute path, not {root}"
        )
    try:
        fence_root = root.resolve(strict=True)
    except OSError as error:
        raise QualificationStoreError(
            f"scratch_root does not exist: {root}"
        ) from error
    if not fence_root.is_dir():
        raise QualificationStoreError(
            f"scratch_root is not a directory: {fence_root}"
        )

    if isinstance(run_ids, (str, bytes)) or not isinstance(run_ids, Sequence):
        raise QualificationStoreError("run_ids must be a sequence of run ids")
    requested = [_text(run_id, field="run_id") for run_id in run_ids]
    if not requested:
        raise QualificationStoreError("collect_run_scratch requires run ids")
    if len(set(requested)) != len(requested):
        raise QualificationStoreError("collect_run_scratch repeats a run id")

    records = read_records(path)
    latest = _latest_by_run_id(records)
    active = active_from(records)
    plan: list[tuple[str, Path, list[Path]]] = []
    claimed: dict[str, str] = {}
    for run_id in requested:
        record = latest.get(run_id)
        if record is None:
            raise QualificationStoreError(
                f"refusing to collect {run_id!r}: the store has no record of "
                "this run"
            )
        state = record["run_state"]
        if state not in TERMINAL_RUN_STATES:
            raise QualificationStoreError(
                f"refusing to collect {run_id!r}: its latest run state is "
                f"{state!r}, which is not terminal"
            )
        # THE FOURTH CONDITION (WO-6-B1, PL ruling). The subject's ACTIVE record
        # is the one that says whether this subject has been judged at all.
        subject = record["subject_identity"]
        judged = active[subject]
        if not _purge_precondition_met(
            run_state=judged["run_state"],
            has_ruling=judged["qualification"]["adoption_ruling"] is not None,
            experience_report=judged["experience_report"],
        ):
            raise QualificationStoreError(
                f"refusing to collect {run_id!r}: the active record of subject "
                f"{subject} has not met the purge precondition -- it carries no "
                "adoption ruling with an experience report, and is not a "
                "terminal abort or retirement"
            )
        name = _scratch_directory_name(record, run_id=run_id)
        if name in claimed:
            raise QualificationStoreError(
                f"refusing to collect {run_id!r}: it names the same scratch "
                f"directory {name!r} as {claimed[name]!r}"
            )
        claimed[name] = run_id

        run_directory = fence_root / name
        if run_directory.is_symlink() or os.path.isjunction(run_directory):
            raise QualificationStoreError(
                f"refusing to collect {run_directory}: it is a symlink or "
                "reparse point"
            )
        try:
            fence = run_directory.resolve(strict=True)
        except OSError as error:
            raise QualificationStoreError(
                f"refusing to collect {run_id!r}: {run_directory} does not exist"
            ) from error
        if fence == fence_root or fence.parent != fence_root:
            raise QualificationStoreError(
                f"refusing to collect {run_id!r}: {fence} is not a direct child "
                f"of {fence_root}"
            )
        if not fence.is_dir():
            raise QualificationStoreError(
                f"refusing to collect {run_id!r}: {fence} is not a directory"
            )
        targets: list[Path] = []
        _collect_targets(fence, fence=fence, targets=targets)
        plan.append((run_id, fence, targets))

    collected: dict[str, tuple[str, ...]] = {}
    for run_id, fence, targets in plan:
        removed: list[str] = []
        for target in targets:
            # Re-checked immediately before the unlink, not only during planning.
            _refuse_reparse(target, fence=fence)
            if target.is_dir():
                os.rmdir(target)
            else:
                os.unlink(target)
            removed.append(str(target))
        collected[run_id] = tuple(removed)
    return collected


# ---------------------------------------------------------------------------
# MODEL_LEDGER.md -- a rendered view, never truth
# ---------------------------------------------------------------------------


UPSTREAM_CELL = "upstream"


def _dimension_cell(
    qualification: Mapping[str, Any],
    dimension: str,
    output_mode: str | None = None,
) -> str:
    """The worst verdict across the outcomes selected, as one word.

    A dimension measured FREE and STRUCTURED has two verdicts, so this shows the
    worse of them: a pass that hides a structured failure would be the ledger
    lying in the direction that costs the most.

    `upstream` outranks `pass` for the same reason. It is NOT a verdict -- the
    cell was measured by a standardized task's own scorer and Gepetto judged
    nothing -- so a dimension where one output mode passed and the other was only
    observed must not print `pass`. That would claim a judgement over the half
    nobody judged. It is a different word from both `pass`/`fail` and from the
    metric column's `MISSING`, because it is a different kind of statement: not a
    verdict, and not an absent number.

    `output_mode` narrows the selection to one mode (BL-134 AP-10-P WO-15). The
    precedence chain below is UNCHANGED and is still the authority for what a
    set of verdicts collapses to; the row now asks it one mode at a time, so
    nothing is collapsed away in the first place. Called without a mode it
    answers exactly what it always answered.
    """
    verdicts = {
        outcome["verdict"]
        for outcome in qualification["dimension_outcomes"]
        if outcome["dimension"] == dimension
        and (output_mode is None or outcome["output_mode"] == output_mode)
    }
    if not verdicts:
        return "n/a"
    if Verdict.FAIL.value in verdicts:
        return "fail"
    if Verdict.UNRECORDED.value in verdicts:
        return "unrec"
    if Verdict.OBSERVED_UPSTREAM.value in verdicts:
        return UPSTREAM_CELL
    return "pass"


# The mode prefixes the ledger renders, in the order they appear in a cell.
LEDGER_OUTPUT_MODES = ((OutputMode.FREE.value, "F"), (OutputMode.STRUCTURED.value, "S"))

def _dereference(block: Mapping[str, Any], pointer: Any) -> str | None:
    """One task's headline number, dereferenced through its RECORDED pointer.

    WO-17. This replaces a name-preference list with an alphabetical fallback,
    and the replacement is the point rather than a refactor. That heuristic was
    written against a hand-built fixture shaped `upstream[task][metric] = 0.6`;
    the real block is `upstream[task][scorer]["values"][metric]["value"]`, so it
    found no number at all on the first real record and the cell printed the
    bare word. Repairing only the nesting would have left the worse half in
    place: `ifeval` reports `final_acc`, `inst_strict_acc`, `inst_loose_acc`,
    `prompt_strict_acc` and `prompt_loose_acc`, a preference list would have
    picked one of them on taste, and the alphabetical fallback could reach a
    `stderr`. Upstream declares its own headline; Gepetto records it and
    dereferences it here, and chooses nothing.

    `None` for anything that does not resolve cleanly -- no pointer, a scorer or
    metric the block does not contain, a non-numeric cell. An unresolvable
    pointer leaves the cell reading `upstream`, which is what it already means:
    measured by somebody else, and this view cannot show you the number.
    """
    if not isinstance(pointer, Mapping):
        return None
    scorer = pointer.get("scorer")
    metric = pointer.get("metric")
    if not isinstance(scorer, str) or not isinstance(metric, str):
        return None
    # MUST 2, and the last gate before anything is rendered. Even a pointer that
    # names a dispersion entry is refused: a standard error printed in the column
    # a reader compares builds on is a wrong number, not a differently-sourced one.
    if is_dispersion_metric(metric):
        return None
    body = block.get(scorer)
    if not isinstance(body, Mapping):
        return None
    values = body.get("values")
    if not isinstance(values, Mapping):
        return None
    cell = values.get(metric)
    value = cell.get("value") if isinstance(cell, Mapping) else cell
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return f"{value:g}"


def _upstream_primary(
    metrics: Mapping[str, Any], pointers: Mapping[str, Any]
) -> str | None:
    """The upstream numbers behind an `upstream` cell, or `None` if there are none.

    One value per contributing task, in sorted task order, joined by `/`. Two
    tasks in one cell really are two numbers, and picking one of them to print
    would be inventing a summary the rollup never computed.
    """
    upstream = metrics.get(UPSTREAM_METRICS_KEY)
    if not isinstance(upstream, Mapping):
        return None
    rendered = [
        value
        for task_id in sorted(upstream)
        if isinstance(upstream[task_id], Mapping)
        and (value := _dereference(upstream[task_id], pointers.get(task_id)))
    ]
    return "/".join(rendered) or None


def _mode_cell(qualification: Mapping[str, Any], dimension: str, mode: str) -> str:
    """One (dimension, output_mode) verdict, with its upstream numbers if any."""
    verdict = _dimension_cell(qualification, dimension, mode)
    if verdict != UPSTREAM_CELL:
        return verdict
    pointers = qualification.get("upstream_primary_metrics") or {}
    if not isinstance(pointers, Mapping):
        pointers = {}
    values = [
        _upstream_primary(outcome["metrics"], pointers)
        for outcome in qualification["dimension_outcomes"]
        if outcome["dimension"] == dimension and outcome["output_mode"] == mode
    ]
    measured = [value for value in values if value]
    return f"{UPSTREAM_CELL} {'/'.join(measured)}" if measured else UPSTREAM_CELL


def _dimension_modes_cell(qualification: Mapping[str, Any], dimension: str) -> str:
    """Both output modes of one dimension, side by side and separately readable.

    WO-15. Free and structured used to collapse into one word, which hid the
    exact split the pair exists to expose -- a STRUCTURED task can fail on shape
    while the FREE half of the same dimension passes, and `DimensionOutcome`
    keeps them apart precisely so that is visible. The ledger was putting them
    back together.

    A mode the record holds no cell for is simply absent from the string rather
    than printed as `n/a`: five dimensions times two modes would otherwise fill
    the table with the word for "nothing to say". A dimension with no cell at
    all still reads `n/a`, which is a fact about the record.
    """
    parts = [
        f"{prefix}:{_mode_cell(qualification, dimension, mode)}"
        for mode, prefix in LEDGER_OUTPUT_MODES
        if _dimension_cell(qualification, dimension, mode) != "n/a"
    ]
    return " ".join(parts) if parts else "n/a"


MISSING_METRIC = "MISSING"
ABSENT_METRIC = "—"


def _metric_cell(qualification: Mapping[str, Any], name: str) -> str:
    """A metric, or a statement about WHY it is not there.

    WO-6-B1, PL ruling. An em dash on a LEGACY row is intended absence: nobody
    ever measured that profile, which is the whole point of the tier. The same
    em dash on a STACK row would be a hole dressed up as a formatting choice, so
    those say `MISSING` instead. The ledger is a view, and a view's job is to
    show the hole, not to make it look tidy.
    """
    for outcome in qualification["dimension_outcomes"]:
        metrics = outcome["metrics"]
        if name in metrics:
            value = metrics[name]
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return str(value)
            return f"{value:g}"
    if qualification["tier"] == Tier.LEGACY.value:
        return ABSENT_METRIC
    return MISSING_METRIC


def _sequential_ttcr_cell(qualification: Mapping[str, Any]) -> str:
    """The TTCR column, which now renders the SEQUENTIAL measurement and only it.

    WO-17. This column used to be `_metric_cell(…, TTCR_METRIC)`, which scans the
    dimension metrics for a `ttcr_seconds` key -- and every one of those comes
    from the 8-stream quality run. On the real `ocicek` record it would have
    printed 154.137 s, a per-sample duration containing queueing behind up to
    seven other generations. Concept D1 says that is not latency, and a column
    headed TTCR carrying it is the ledger asserting something nobody measured.

    The dimension metric is untouched and still sits in the record: it is a real
    number about a real run, and rollup still emits it. It is simply never
    rendered HERE, because this column has a name and that number does not match
    it. `MISSING` / `—` follow the same rule as every other metric cell: an
    absent measurement on a non-legacy row is a hole worth seeing, and on a
    legacy row it is intended absence.
    """
    latency = qualification.get("sequential_ttcr")
    if isinstance(latency, Mapping):
        value = latency.get("seconds_per_answer")
        if not isinstance(value, bool) and isinstance(value, (int, float)):
            return f"{value:g}"
    if qualification["tier"] == Tier.LEGACY.value:
        return ABSENT_METRIC
    return MISSING_METRIC


def _escape(value: str) -> str:
    return value.replace("|", "\\|").replace("\n", " ").strip()


# One row of a Markdown table is one line, so the notes column is a pointer to
# the notes and never the notes themselves. Wide enough for a whole short
# observation, narrow enough that the column cannot push every other one off a
# screen. The record keeps the full text; this only decides how much of it a
# reader sees before opening the store.
LEDGER_NOTE_WIDTH = 72
EMPTY_NOTES = "—"


def _notes_cell(qualification: Mapping[str, Any]) -> str:
    """The record's notes, flattened to one line and truncated for display.

    Sorted by key so the same record renders the same bytes everywhere, and
    truncated with a visible ellipsis so a reader can always tell that what they
    are looking at is a fragment. Truncation is a RENDERING decision and touches
    nothing: the store holds every note whole.
    """
    notes = qualification.get("qualification_notes") or {}
    if not isinstance(notes, Mapping) or not notes:
        return EMPTY_NOTES
    joined = _escape("; ".join(f"{key}: {notes[key]}" for key in sorted(notes)))
    if len(joined) <= LEDGER_NOTE_WIDTH:
        return joined
    return joined[: LEDGER_NOTE_WIDTH - 1].rstrip() + "…"


def _ledger_row(record: Mapping[str, Any]) -> str:
    qualification = record["qualification"]
    ruling = qualification["adoption_ruling"]
    if ruling is not None:
        date = ruling["ruled_on"][:10]
        text = _escape(ruling["rationale"])
    else:
        date = record["recorded_at"][:10]
        text = "—"
    cells = [
        # The NAME first and the identity second. A human choosing between four
        # builds reads the name; anything tracing a row back to its evidence
        # reads the identity, which is still right there and is still the
        # identity. WO-15 added the label; it replaced nothing.
        _escape(qualification["model_artifact"]),
        f"`{qualification['subject_identity'][7:19]}`",
        qualification["tier"],
        # The RUNTIME the row was measured on. Two rows can carry the same model
        # artifact and differ only in the serving stack, and until now the ledger
        # showed them as two near-identical lines a reader had to open the store
        # to tell apart. The record already holds it as a required field, so this
        # column adds no data -- it stops a reader from having to leave the view
        # to answer the first question the view invites.
        _escape(qualification["container_image_ref"]),
        *(_dimension_modes_cell(qualification, name) for name in LEDGER_DIMENSIONS),
        _metric_cell(qualification, THROUGHPUT_METRIC),
        # NOT `_metric_cell(..., TTCR_METRIC)`. See `_sequential_ttcr_cell`.
        _sequential_ttcr_cell(qualification),
        _metric_cell(qualification, CAP_RATE_METRIC),
        date,
        _notes_cell(qualification),
        text,
    ]
    return "| " + " | ".join(cells) + " |"


def render_model_ledger(records: Iterable[Mapping[str, Any]]) -> str:
    """Render the active truth as one Markdown table, one line per subject.

    Reproducible: the same store renders the same bytes on every machine. The
    rows are ordered by tier and then by subject identity, never by a clock.
    """
    active = active_from(records)
    ordered = sorted(
        active.values(),
        key=lambda record: (
            _TIER_ORDER.get(record["qualification"]["tier"], len(_TIER_ORDER)),
            record["subject_identity"],
        ),
    )
    headers = [
        "model",
        "subject",
        "tier",
        # In lockstep with the matching cell in `_ledger_row`. Directly after
        # `tier`, so the four columns that say WHAT a row is sit together,
        # ahead of every column that says how it scored.
        "runtime",
        *LEDGER_DIMENSIONS,
        "tok/s",
        "TTCR",
        "cap rate",
        "date",
        "notes",
        "ruling",
    ]
    lines = [
        "# Model ledger",
        "",
        "**Rendered view, not truth.** This file is generated from",
        "`baseline/qualification_store_v1.jsonl`, is git-ignored, and is",
        "overwritten whole on every render. Never merge it and never hand-edit",
        "it: the store is the sole truth, and an edit here is lost without a",
        "trace at the next render.",
        "",
        "Render with:",
        "",
        "```",
        "python -m Gepetto.E3.assessment.qualification_store ledger",
        "```",
        "",
        "Rows are named by the model artifact, which is a LABEL; `subject` is",
        "the identity and is what evidence binds to.",
        "",
        "`runtime` is the record's `container_image_ref`: the serving stack the",
        "row was measured on. Two rows carrying one model artifact usually",
        "differ here and nowhere else a reader can see, which is why it sits",
        "beside `tier` rather than at the end.",
        "",
        "Dimension cells carry each output mode separately, `F:` for free and",
        "`S:` for structured, and a mode the record holds no cell for is left",
        "out. `pass` / `fail` are Gepetto verdicts; `upstream` means that cell",
        "was measured by a standardized task's own scorer and is",
        "judged by nobody here; the number beside it is that scorer's own",
        "primary metric, one per contributing task. `unrec` means nothing",
        "was measured at all, and `n/a` means the record holds no cell for",
        "that dimension. Metric",
        "cells: a value, `MISSING` where a non-legacy record carries none, and",
        "`—` where a legacy profile was never measured.",
        "",
        "`TTCR` is the SEQUENTIAL per-answer latency, taken at one stream.",
        "The `ttcr_seconds` in a dimension's metrics comes from the 8-stream",
        "quality run, contains queueing, and is never rendered here (D1).",
        "",
        "`notes` is free-text commentary a human wrote about the record, shown",
        "truncated to one line. It is NOT a measurement: it is outside",
        "`qualification_identity`, and it gates no verdict, tier or write",
        "sheet. The store holds every note whole.",
        "",
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for record in ordered:
        # A view never refuses to render. One record the store can hold but this
        # renderer cannot read is a defect worth SEEING, and raising here would
        # hide every other row behind it.
        try:
            lines.append(_ledger_row(record))
        except Exception as error:  # noqa: BLE001 - deliberately total
            subject = str(record.get("subject_identity", "?"))[7:19]
            lines.append(
                f"| `{subject}` | UNRENDERABLE |"
                + " |" * (len(headers) - 3)
                + f" {_escape(type(error).__name__ + ': ' + str(error))} |"
            )
    if not ordered:
        lines.append(
            "| _(the store holds no qualification yet)_ |"
            + " |" * (len(headers) - 1)
        )
    lines.append("")
    return "\n".join(lines)


def write_model_ledger(
    path: str | Path = DEFAULT_LEDGER_PATH,
    *,
    store_path: str | Path = DEFAULT_QUALIFICATION_PATH,
) -> str:
    """Overwrite the ledger whole. Never a merge, never an edit."""
    rendered = render_model_ledger(read_records(store_path))
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", dir=target.parent, prefix=f".{target.name}.", delete=False
        ) as temporary:
            temporary_name = temporary.name
            temporary.write(rendered.encode("utf-8"))
            temporary.flush()
            os.fsync(temporary.fileno())
        os.replace(temporary_name, target)
        temporary_name = None
    finally:
        if temporary_name is not None and os.path.exists(temporary_name):
            os.unlink(temporary_name)
    return rendered


# ---------------------------------------------------------------------------
# Operator entry for today's production profiles
# ---------------------------------------------------------------------------


def operator_legacy_record(
    *,
    subject_identity: str,
    model_artifact: str,
    container_image_ref: str,
    observed_image_id: str,
    model_revision: str,
    container_id: str,
    run_id: str,
    spec_fingerprints: Mapping[str, str],
    rationale: str,
    recorded_at: str,
    qualification_notes: Mapping[str, str] | None = None,
    quantization: str | None = None,
    tool_parser: Mapping[str, Any] | None = None,
    reasoning_parser: Mapping[str, Any] | None = None,
    dimensions: Sequence[str] = LEDGER_DIMENSIONS,
    output_mode: str = "free",
    record_revision: int = 1,
) -> dict[str, Any]:
    """Enter one of today's production profiles as LEGACY, with no measurements.

    This is how the comparison gets a reference point at all. The profiles that
    are serving right now were never measured under this Assessment, and
    pretending otherwise would put an unmeasured claim in the same column as a
    measured one. So every dimension and every readiness criterion goes in as
    UNRECORDED, which only LEGACY admits, and the operator's one-line rationale
    carries where the launch facts came from.
    """
    reason = _text(rationale, field="rationale")
    names = tuple(dimensions)
    if not names:
        raise QualificationStoreError("a legacy entry must name its dimensions")
    try:
        qualification = QualificationRecord.create(
            subject_identity=subject_identity,
            # The name a transcribed profile is known by. A legacy row is the
            # one a human is most likely to be comparing against, so it is the
            # one that can least afford to be twelve hex characters.
            model_artifact=model_artifact,
            qualification_notes=qualification_notes,
            dimension_outcomes=tuple(
                DimensionOutcome(
                    dimension=name,
                    output_mode=output_mode,
                    verdict=Verdict.UNRECORDED,
                    metrics={},
                    rationale=reason,
                )
                for name in names
            ),
            container_image_ref=container_image_ref,
            observed_image_id=observed_image_id,
            model_revision=model_revision,
            quantization=quantization,
            tool_parser=tool_parser,
            reasoning_parser=reasoning_parser,
            container_id=container_id,
            run_id=run_id,
            # No run, therefore no scratch directory. Recorded as an explicit
            # absence rather than a plausible-looking hex string: inventing one
            # would put fiction in the file that is supposed to be truth, and
            # the GC refuses a record that names no directory anyway.
            scratch_dir_name=None,
            purge_status=PURGE_NOT_APPLICABLE,
            candidate_readiness={
                name: Verdict.UNRECORDED for name in CANDIDATE_READINESS_CRITERIA
            },
            test_depth=TestDepthDecision(
                TestDepth.FULL,
                (),
                "operator-entered legacy profile: no predecessor was ever measured",
            ),
            spec_fingerprints=spec_fingerprints,
            tier=Tier.LEGACY,
        )
    except ContractError as error:
        raise QualificationStoreError(
            f"legacy operator entry is not a valid qualification: {error}"
        ) from error
    return create_qualification_record(
        qualification=qualification,
        record_revision=record_revision,
        run_state=RUN_STATE_OPERATOR_ENTERED,
        recorded_at=recorded_at,
    )


def append_operator_legacy_entry(
    descriptor: Mapping[str, Any],
    path: str | Path = DEFAULT_QUALIFICATION_PATH,
) -> dict[str, Any]:
    """Append one operator-described legacy profile, deriving its revision."""
    if not isinstance(descriptor, Mapping):
        raise QualificationStoreError("legacy descriptor must be a JSON object")
    values = dict(descriptor)
    subject_identity = _digest(
        values.get("subject_identity"), field="subject_identity"
    )
    values["record_revision"] = next_revision(subject_identity, path)
    return append_record(operator_legacy_record(**values), path)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m Gepetto.E3.assessment.qualification_store",
        description=(
            "Qualification store: render the model ledger, enter a legacy "
            "profile, or collect a terminal run's scratch."
        ),
    )
    parser.add_argument(
        "--store",
        default=str(DEFAULT_QUALIFICATION_PATH),
        help="qualification store path",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    ledger = commands.add_parser(
        "ledger", help="overwrite MODEL_LEDGER.md from the store"
    )
    ledger.add_argument("--output", default=str(DEFAULT_LEDGER_PATH))

    legacy = commands.add_parser(
        "legacy", help="append one operator-described LEGACY profile"
    )
    legacy.add_argument(
        "descriptor", help="JSON file describing the legacy profile"
    )

    collect = commands.add_parser(
        "collect",
        help=(
            "delete the scratch of store-known runs that are terminal AND whose "
            "subject has met the purge precondition"
        ),
    )
    collect.add_argument("--scratch-root", required=True)
    collect.add_argument("run_id", nargs="+")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = _parser().parse_args(argv)
    store = Path(arguments.store)
    if arguments.command == "ledger":
        write_model_ledger(arguments.output, store_path=store)
        print(f"rendered {arguments.output}")
        return 0
    if arguments.command == "legacy":
        descriptor = json.loads(
            Path(arguments.descriptor).read_text(encoding="utf-8")
        )
        record = append_operator_legacy_entry(descriptor, store)
        print(
            f"appended revision {record['record_revision']} for "
            f"{record['subject_identity']}"
        )
        return 0
    collected = collect_run_scratch(
        arguments.run_id, scratch_root=arguments.scratch_root, path=store
    )
    for run_id, removed in collected.items():
        print(f"{run_id}: collected {len(removed)} entries")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
