"""The Assessment store: durable record of qualification runs and adoption rulings.

**The path is always the caller's.** Every entry here takes the DB path as a
required argument and has no default. The canonical location is a constant of
`assessment_db_cli` alone, so a test or library caller cannot reach the
operator's database by omission.

**Reuse of the persistence library.** The generic library supplies migrations,
the bootstrap state, the WAL connection helpers and `VACUUM INTO` snapshots.
The DB is a `DEFAULT_DB_REGISTRY` member with `boot_gate=False`: persistence
only observes it (`NOT_BOOT_GATED`), the boot never waits on it, and the
assessment CLI migrates a lane store on first use. A productive store is
migrated only by a release (`persistence release-migrate`): here it is judged
from a byte copy and refused while migrations are pending.

**Opening fails closed.** Every write first requires that:
- the integrity check passes;
- the foreign-key check passes;
- the schema is exactly the version this code ships.
Otherwise it raises `AssessmentStoreError`.

**Atomic writes.** A run is written in one short transaction: subject,
snapshot, run and observations together. Re-recording the same run with the
same content is a no-op and keeps the first `recorded_at`. The same
`run_identity` with any other content is refused, because a recorded run is
immutable.

**Identity domains (schema 3).** A run recorded from schema 3 on
is stamped under `QUALIFICATION_DOMAIN` (v2), which also binds the run's
intent, its role suitability class and each observation's judge and
attribution. A row recorded under v1 (`QUALIFICATION_DOMAIN_V1`) keeps its
stored identity: the store reads identities, it never recomputes or restamps
one. Re-recording a v1 row from the same content is still `ALREADY_RECORDED`.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping

from Gepetto.persistence import applied_schema_version, connect_read, connect_write
from Gepetto.persistence.bootstrap import BootstrapState, check
from Gepetto.persistence.runner import MigrationError, MigrationRunner
from Gepetto.persistence.snapshot import SnapshotError, snapshot_database
from Gepetto.persistence.state_root import (
    STORE_MISSING,
    MarkedStateError,
    MarkedStoreMissing,
    admit_state_path,
    productive_marker,
)

from .contracts import AssessmentSubject, ContractError, canonical_json
from .provenance_snapshot import CALIBRATION_OVERRIDE, InstrumentSnapshot, run_markers  # noqa: F401 (re-export)
# The productive source-origin check, for the CLI and the handoff.
from .provenance_snapshot import (  # noqa: F401 (re-export)
    SourceOriginError,
    SourceRefusal,
    bound_child_argv,
    require_release_source,
    unbound_child,
)
from .records import AdoptionRuling

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
#: The identity domain of every run recorded from schema 3 on.
QUALIFICATION_DOMAIN = "assessment-db-qualification-v2"
#: The domain of rows recorded under schemas 1 and 2. Only ever compared
#: against, to recognize a re-record of such a row; never stamped again.
QUALIFICATION_DOMAIN_V1 = "assessment-db-qualification-v1"
_DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
_RUN_IDENTITY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")


class AssessmentIntent(StrEnum):
    """Why a Subject is assessed. Not `ec_handoff.HandoffAction`: the intent is
    the run's own claim, the handoff action is what EC's Registry decides."""

    NEW = "NEW"
    UPDATE = "UPDATE"
    #: An already productive model under a new method revision or runtime:
    #: PRETEST + the canary pack, recorded as a PACK_REQUALIFICATION benchmark.
    REQUALIFY = "REQUALIFY"


class RoleSuitabilityClass(StrEnum):
    CHAT = "CHAT"
    APPROVAL_GATED_WORKER = "APPROVAL_GATED_WORKER"
    AUTONOMOUS_WORKER = "AUTONOMOUS_WORKER"
    #: Role rule v3: eligibility only, never a grant; runs recorded from v2.1 on.
    AUTONOMOUS_WORKER_ELIGIBLE = "AUTONOMOUS_WORKER_ELIGIBLE"


# Closed value sets of Method-v2 (method_v2_runner.py), defined once: the SQL
# schema stores them as text and this module is its only writer.
WORKLOAD_SUITABILITY = frozenset({"PASS", "FAIL", "INCOMPLETE"})
# INCOMPLETE: the QUALIFICATION stage gave no verdict either way. Never qualifying.
ROLE_QUALIFICATION = frozenset({"QUALIFIED", "NOT_QUALIFIED", "INCOMPLETE"})
ASSESSMENT_INTENTS = frozenset(item.value for item in AssessmentIntent)
ROLE_SUITABILITY_CLASSES = frozenset(item.value for item in RoleSuitabilityClass)
TERMINATION_REASONS = frozenset({
    "COMPLETE", "BLOCKED/INCOMPLETE", "SUBJECT_EXHAUSTED", "STAGE_EXHAUSTED",
    "WORKLOAD_SUITABILITY_FAIL", "GATE_INCOMPLETE",
    # A PRETEST that did not pass stops every runner mode; a
    # CALIBRATION run that reached its end says so instead of COMPLETE.
    "PRETEST_FAIL", "PRETEST_INCOMPLETE", "CALIBRATION_COMPLETE",
    # The policy gate fails under its own name.
    "GOVERNANCE_GATE_FAIL",
    # A NORMAL selection whose stage or Subject budget ran out.
    "INCOMPLETE_BUDGET",
})
# CAPABILITY: an observation stage without stop authority.
ROLES = frozenset({"DIAGNOSTIC", "PRETEST", "GATE", "CAPABILITY", "REGRESSION_SENTINEL", "QUALIFICATION", "ANCHOR"})
OUTCOMES = frozenset({"PASS", "FAIL", "TIMEOUT", "UNAVAILABLE", "OBSERVATION", "COMPLETE"})
DISPOSITIONS = OUTCOMES | {"SIGNAL", "NOT_QUALIFIED"}
OBSERVATION_TERMINATIONS = frozenset({
    "INCOMPLETE_PROBE", "ENGINE_TIMEOUT", "DEADLINE_EXHAUSTED", "EXECUTION_ERROR",
})
# The one terminal outcome that qualifies a run for adoption. Every Method-v2
# stage is `required`, so only COMPLETE ran them all; the single QUALIFICATION
# task decides QUALIFIED, and COMPLETE implies the required-context gate PASS.
QUALIFYING_OUTCOME = MappingProxyType({
    "workload_suitability": "PASS", "role_qualification": "QUALIFIED", "termination_reason": "COMPLETE",
})


# --- Integration notes ----------------------------------------------------------------
#
# A typed note on a qualification record about the deployment it would be
# adopted into, not about the run. It is derived from the stored role
# suitability class and the constants below, never stored, never part of the
# qualification identity, and it changes no verdict. A recorded run is
# immutable, so a stored note could not be removed when its cause is gone.

class IntegrationNoteKind(StrEnum):
    #: Production does not yet implement a contract the harness measures against.
    DEPLOYMENT_CONTRACT_MISMATCH = "DEPLOYMENT_CONTRACT_MISMATCH"


@dataclass(frozen=True, slots=True)
class IntegrationNote:
    kind: IntegrationNoteKind
    contract: str
    findings: tuple[str, ...]
    owner: str

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind.value, "contract": self.contract, "findings": list(self.findings),
                "owner": self.owner}


def render_integration_note(note: Mapping[str, Any]) -> str:
    """One line of a note in its `to_dict` shape: the ledger header and the handoff warning."""
    return f"{note['kind']} contract={note['contract']} findings={','.join(note['findings'])} owner={note['owner']}"


#: The one release switch (FACT_SHEET §8a "Integration notes"): set True only when
#: BL-169 (EC Workspace Path Contract) is RELEASED, which removes the note below.
BL169_WORKSPACE_PATH_CONTRACT_RELEASED = False
#: The role classes that run with the File Service tool set. CHAT has none.
FILE_SERVICE_ROLE_CLASSES = frozenset({RoleSuitabilityClass.APPROVAL_GATED_WORKER,
                                       RoleSuitabilityClass.AUTONOMOUS_WORKER,
                                       RoleSuitabilityClass.AUTONOMOUS_WORKER_ELIGIBLE})
#: F158-49/-50: the harness addresses `/workspace` and redacts host paths; production does neither yet.
WORKSPACE_PATH_MISMATCH = IntegrationNote(
    IntegrationNoteKind.DEPLOYMENT_CONTRACT_MISMATCH, "workspace-path", ("F158-49", "F158-50"), "BL-169")


def integration_notes(role_suitability_class: str | None) -> tuple[IntegrationNote, ...]:
    """The notes a record of this role class carries now. A run without a class carries none."""
    if role_suitability_class in FILE_SERVICE_ROLE_CLASSES and not BL169_WORKSPACE_PATH_CONTRACT_RELEASED:
        return (WORKSPACE_PATH_MISMATCH,)
    return ()


class AssessmentStoreError(RuntimeError):
    """The store refused: no path, not openable, or a conflicting write."""


class HandoffConflict(AssessmentStoreError):
    """A handoff row with the same key (ruling, profile, revision,
    action) already exists with another `handed_off_at`. Never silent, never a second row."""


class StoreState(StrEnum):
    OK = "ok"
    DB_MISSING = "db_missing"
    DB_EMPTY = "db_empty"
    NEEDS_ADOPTION = "needs_adoption"
    NEEDS_MIGRATION = "needs_migration"
    CODE_TOO_OLD = "code_too_old"
    CORRUPT = "corrupt"


class RecordOutcome(StrEnum):
    RECORDED = "recorded"
    ALREADY_RECORDED = "already_recorded"


@dataclass(frozen=True, slots=True)
class StoreStatus:
    db_path: Path
    state: StoreState
    current_version: int | None
    expected_version: int
    detail: str

    @property
    def ok(self) -> bool:
        return self.state is StoreState.OK


def _identity(domain: str, payload: Any) -> str:
    return "sha256:" + hashlib.sha256(domain.encode("ascii") + b"\0" + canonical_json(payload)).hexdigest()


def _text(value: Any, *, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ContractError(f"{field} must be a non-empty string")
    return value


def _member(value: Any, allowed: frozenset[str], *, field: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise ContractError(f"{field} must be one of {sorted(allowed)}, not {value!r}")
    return str(value)


def _optional_member(value: Any, allowed: frozenset[str], *, field: str) -> str | None:
    return None if value is None else _member(value, allowed, field=field)


def _digest(value: Any, *, field: str) -> str:
    if not isinstance(value, str) or _DIGEST.fullmatch(value) is None:
        raise ContractError(f"{field} must be a canonical sha256 digest")
    return value


def _json_or_none(value: Any, *, field: str) -> Mapping[str, Any] | None:
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise ContractError(f"{field} must be a JSON object or null")
    return MappingProxyType(json.loads(canonical_json(value)))


def _iso_utc(value: Any, *, field: str) -> str:
    """Kept verbatim; naive or offset times are refused, never normalized."""
    text = _text(value, field=field)
    try:
        moment = datetime.fromisoformat(text)
    except ValueError as error:
        raise ContractError(f"{field} must be an ISO-8601 timestamp") from error
    if moment.tzinfo is None or moment.utcoffset() != timedelta(0):
        raise ContractError(f"{field} must be an ISO-8601 UTC timestamp")
    return text


def _plain(value: Mapping[str, Any] | None) -> str | None:
    return None if value is None else canonical_json(value).decode("utf-8")


@dataclass(frozen=True, slots=True)
class Observation:
    """One instrument row of a run, in run order.

    Metrics, evidence refs and the result identity are stored but are not part
    of the qualification identity. They record how long a run took, where its
    files lie, and which result file (itself bound to the run id and its clock)
    the row was published from, not what was qualified.

    `judge` (who judged the row, when a Judge did) and `attribution` (whose
    failure it was) are JSON objects bound by the domain-v2 identity. Their
    shapes belong to the runner that produces them; the store holds them
    canonically and checks only that each is an object or absent.
    """

    instrument: str
    task_id: str
    task_identity: str
    role: str
    outcome: str
    disposition: str
    termination: str | None = None
    result_identity: str | None = None
    failure: Mapping[str, Any] | None = None
    metrics: Mapping[str, Any] | None = None
    evidence_refs: tuple[str, ...] = ()
    judge: Mapping[str, Any] | None = None
    attribution: Mapping[str, Any] | None = None

    def __post_init__(self) -> None:
        _text(self.instrument, field="observation.instrument")
        _text(self.task_id, field="observation.task_id")
        _digest(self.task_identity, field="observation.task_identity")
        _member(self.role, ROLES, field="observation.role")
        _member(self.outcome, OUTCOMES, field="observation.outcome")
        _member(self.disposition, DISPOSITIONS, field="observation.disposition")
        if self.termination is not None:
            _member(self.termination, OBSERVATION_TERMINATIONS, field="observation.termination")
        if self.result_identity is not None:
            _digest(self.result_identity, field="observation.result_identity")
        object.__setattr__(self, "failure", _json_or_none(self.failure, field="observation.failure"))
        object.__setattr__(self, "metrics", _json_or_none(self.metrics, field="observation.metrics"))
        object.__setattr__(self, "judge", _json_or_none(self.judge, field="observation.judge"))
        object.__setattr__(self, "attribution", _json_or_none(self.attribution, field="observation.attribution"))
        if not isinstance(self.evidence_refs, tuple) or any(
            not isinstance(ref, str) or not ref.strip() for ref in self.evidence_refs
        ):
            raise ContractError("observation.evidence_refs must be a tuple of non-empty strings")

    @property
    def legacy_representable(self) -> bool:
        """Whether the row holds nothing a domain-v1 identity could not bind."""
        return self.judge is None and self.attribution is None

    def identity_payload(self, domain: str = QUALIFICATION_DOMAIN) -> dict[str, Any]:
        payload = {
            "instrument": self.instrument, "task_id": self.task_id,
            "task_identity": self.task_identity, "role": self.role,
            "outcome": self.outcome, "disposition": self.disposition,
            "termination": self.termination,
            "failure": None if self.failure is None else dict(self.failure),
        }
        if domain == QUALIFICATION_DOMAIN_V1:
            return payload
        if domain != QUALIFICATION_DOMAIN:
            raise ContractError(f"unknown qualification identity domain {domain!r}")
        return payload | {
            "judge": None if self.judge is None else dict(self.judge),
            "attribution": None if self.attribution is None else dict(self.attribution),
        }


@dataclass(frozen=True, slots=True)
class QualificationRun:
    """A completed run, with its qualification identity derived, never supplied.

    The identity covers:
    - the subject identity;
    - the method plan identity;
    - the snapshot id;
    - the ordered observations;
    - the terminal outcome;
    - (domain v2) the assessment intent and the role suitability class.

    It excludes `recorded_at`, `origin_evidence_locator` and `method_revision`,
    a label of the plan that `method_plan_identity` already binds. A repeated
    run therefore gets a new `run_identity` but may share its qualification
    identity.
    """

    run_identity: str
    subject: AssessmentSubject
    method_plan_identity: str
    snapshot: InstrumentSnapshot
    observations: tuple[Observation, ...]
    workload_suitability: str
    role_qualification: str
    termination_reason: str
    termination_stage: str | None
    recorded_at: str
    origin_evidence_locator: str
    assessment_intent: str | None = None
    role_suitability_class: str | None = None
    method_revision: str | None = None
    qualification_identity: str = field(init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.run_identity, str) or _RUN_IDENTITY.fullmatch(self.run_identity) is None:
            raise ContractError("run_identity must be 1-128 characters of [A-Za-z0-9._:-]")
        if not isinstance(self.subject, AssessmentSubject):
            raise ContractError("run.subject must be an AssessmentSubject")
        _digest(self.method_plan_identity, field="run.method_plan_identity")
        if not isinstance(self.snapshot, InstrumentSnapshot):
            raise ContractError("run.snapshot must be an InstrumentSnapshot")
        if not isinstance(self.observations, tuple) or any(
            not isinstance(item, Observation) for item in self.observations
        ):
            raise ContractError("run.observations must be a tuple of Observation")
        _member(self.workload_suitability, WORKLOAD_SUITABILITY, field="run.workload_suitability")
        _member(self.role_qualification, ROLE_QUALIFICATION, field="run.role_qualification")
        _member(self.termination_reason, TERMINATION_REASONS, field="run.termination_reason")
        if self.termination_stage is not None:
            _text(self.termination_stage, field="run.termination_stage")
        _iso_utc(self.recorded_at, field="run.recorded_at")
        _text(self.origin_evidence_locator, field="run.origin_evidence_locator")
        object.__setattr__(self, "assessment_intent", _optional_member(
            self.assessment_intent, ASSESSMENT_INTENTS, field="run.assessment_intent"))
        object.__setattr__(self, "role_suitability_class", _optional_member(
            self.role_suitability_class, ROLE_SUITABILITY_CLASSES, field="run.role_suitability_class"))
        if self.method_revision is not None:
            label = _text(self.method_revision, field="run.method_revision")
            if label != label.strip() or "\n" in label or "\r" in label:
                raise ContractError("run.method_revision must be one line without surrounding whitespace")
        object.__setattr__(self, "qualification_identity", self.identity_under(QUALIFICATION_DOMAIN))

    @property
    def legacy_representable(self) -> bool:
        """Whether a domain-v1 identity binds every constitutive fact of this run."""
        return (self.assessment_intent is None and self.role_suitability_class is None
                and all(item.legacy_representable for item in self.observations))

    @property
    def integration_notes(self) -> tuple[IntegrationNote, ...]:
        """Derived, never stored and outside the identity."""
        return integration_notes(self.role_suitability_class)

    def identity_under(self, domain: str) -> str:
        """The qualification identity of this content under one identity domain.

        `qualification_identity` is always the current domain's. The v1 value
        exists only so `record_run` can recognize a re-record of a stored v1
        row; it is never written.
        """
        payload = {
            "subject_identity": self.subject.subject_identity,
            "method_plan_identity": self.method_plan_identity,
            "snapshot_id": self.snapshot.snapshot_id,
            "observations": [item.identity_payload(domain) for item in self.observations],
            "terminal_outcome": {
                "workload_suitability": self.workload_suitability,
                "role_qualification": self.role_qualification,
                "termination_reason": self.termination_reason,
                "termination_stage": self.termination_stage,
            },
        }
        if domain == QUALIFICATION_DOMAIN:
            payload |= {"assessment_intent": self.assessment_intent,
                        "role_suitability_class": self.role_suitability_class}
        return _identity(domain, payload)

    def _run_row(self) -> tuple:
        return (
            self.run_identity, self.qualification_identity, self.subject.subject_identity,
            self.method_plan_identity, self.snapshot.snapshot_id, self.workload_suitability,
            self.role_qualification, self.termination_reason, self.termination_stage,
            self.recorded_at, self.origin_evidence_locator,
            self.assessment_intent, self.role_suitability_class, self.method_revision,
        )

    def _observation_rows(self) -> list[tuple]:
        return [
            (self.run_identity, ordinal, item.instrument, item.task_id, item.task_identity,
             item.role, item.outcome, item.disposition, item.termination,
             item.result_identity, _plain(item.failure), _plain(item.metrics),
             canonical_json(list(item.evidence_refs)).decode("utf-8"),
             _plain(item.judge), _plain(item.attribution))
            for ordinal, item in enumerate(self.observations)
        ]


_RUN_COLUMNS = (
    "run_identity, qualification_identity, subject_identity, method_plan_identity, "
    "snapshot_id, workload_suitability, role_qualification, termination_reason, "
    "termination_stage, recorded_at, origin_evidence_locator, "
    "assessment_intent, role_suitability_class, method_revision"
)
_OBSERVATION_COLUMNS = (
    "run_identity, ordinal, instrument, task_id, task_identity, role, outcome, "
    "disposition, termination, result_identity, failure_json, metrics_json, "
    "evidence_refs_json, judge_json, attribution_json"
)
# `recorded_at` is when the store first recorded the run, not run content, so
# a retry with a later clock is still the same run (see `record_run`).
_RECORDED_AT = _RUN_COLUMNS.split(", ").index("recorded_at")
_QUALIFICATION_IDENTITY = _RUN_COLUMNS.split(", ").index("qualification_identity")
_OBSERVATION_JSON_COLUMNS = ("failure_json", "metrics_json", "evidence_refs_json", "judge_json",
                             "attribution_json")


def _require_path(db_path: Any) -> Path:
    if isinstance(db_path, Path):
        return db_path
    if isinstance(db_path, str) and db_path.strip():
        return Path(db_path)
    raise AssessmentStoreError("the assessment store requires an explicit database path")


def expected_version() -> int:
    migrations = MigrationRunner(Path("unused.db"), MIGRATIONS_DIR).discover_migrations()
    if not migrations:
        raise AssessmentStoreError(f"no migrations in {MIGRATIONS_DIR}")
    return migrations[-1].version


def status(db_path: str | Path) -> StoreStatus:
    """Classify the DB without writing it. Corruption is checked before version.

    WAL caveat: opening a WAL DB folds an un-checkpointed `-wal` into the main
    file when the last connection closes. The logical content is unchanged.
    """
    path = _require_path(db_path)
    expected = expected_version()
    if not path.exists() or path.stat().st_size == 0:
        state = StoreState.DB_MISSING if not path.exists() else StoreState.DB_EMPTY
        return StoreStatus(path, state, None, expected, "run `migrate` to create it")
    try:
        with closing(connect_read(path)) as conn:
            integrity = conn.execute("PRAGMA integrity_check").fetchall()
            foreign = conn.execute("PRAGMA foreign_key_check").fetchall()
    except sqlite3.DatabaseError as error:
        return StoreStatus(path, StoreState.CORRUPT, None, expected, f"{type(error).__name__}: {error}")
    if integrity != [("ok",)]:
        detail = "; ".join(str(row[0]) for row in integrity[:5])
        return StoreStatus(path, StoreState.CORRUPT, None, expected, f"integrity_check: {detail}")
    if foreign:
        return StoreStatus(path, StoreState.CORRUPT, None, expected,
                           f"foreign_key_check: {len(foreign)} violation(s)")
    result = check(path, expected_version=expected, db_name="assessment")
    return StoreStatus(path, StoreState(result.state.value), result.current_version, expected,
                       "" if result.state is BootstrapState.OK else result.reason)


#: Every productive-authority refusal a store open or an output path raises
#: (``NOT_PRODUCTION_ROOT``, ``STORE_MISSING``); each carries ``.code``,
#: ``.path`` and ``.detail``.
PRODUCTIVE_REFUSALS = (MarkedStateError,)

#: A missing productive assessment store: nothing creates it (not first use, not a
#: migration) and Assessment has no recovery arm, so the operator restores a named
#: snapshot. The same instruction persistence gives every arm-less role
#: (``recovery.plan_recovery``).
MISSING_STORE_HINT = (
    "this role has no recovery arm; restore a named snapshot: "
    "python -m Gepetto.persistence restore --db assessment --snapshot <path>"
)


def admit_paths(paths) -> None:
    """Raise ``MarkedStateRefused`` for the first path this code may not write.

    Nothing is opened or created; unmarked paths pass unchanged.
    """
    for path in paths:
        if path is not None:
            admit_state_path(path)


def refusal_line(command: str, refusal: MarkedStateError) -> str:
    """``<command> | REFUSED | <code> | <path> <hint>`` for a productive refusal."""
    hint = MISSING_STORE_HINT if refusal.code == STORE_MISSING else refusal.detail
    return f"{command} | REFUSED | {refusal.code} | {refusal.path} {hint}"


def migrate(db_path: str | Path) -> list[int]:
    """Create or advance the schema. An existing DB is snapshotted first.

    A productive store is never migrated here: the runner reads its pending work
    from a byte copy and refuses (``RELEASE_MIGRATION_REQUIRED``) or returns no
    work, without opening it -- so no status read may open it first.
    """
    path = _require_path(db_path)
    if productive_marker(path) is not None:
        return MigrationRunner(path, MIGRATIONS_DIR).migrate_up()
    current = status(path)
    if current.state in (StoreState.CORRUPT, StoreState.CODE_TOO_OLD, StoreState.NEEDS_ADOPTION):
        raise AssessmentStoreError(f"refusing to migrate {path}: {current.state.value} {current.detail}")

    def _snapshot_before() -> None:
        snapshot_database(path, path.parent / "snapshots", tag="pre_migration",
                          schema_version=current.current_version)

    try:
        return MigrationRunner(path, MIGRATIONS_DIR, pre_migration_hook=_snapshot_before).migrate_up()
    except (MigrationError, SnapshotError) as error:
        raise AssessmentStoreError(f"migration of {path} failed: {error}") from error


def snapshot(db_path: str | Path, *, dest_dir: str | Path | None = None) -> Path:
    """A verified `VACUUM INTO` copy of an OK store, beside it unless directed."""
    path = _require_path(db_path)
    current = _require_ok(path)
    destination = path.parent / "snapshots" if dest_dir is None else Path(dest_dir)
    try:
        produced = snapshot_database(path, destination, tag="manual",
                                     schema_version=current.current_version)
    except SnapshotError as error:
        raise AssessmentStoreError(str(error)) from error
    if produced is None:
        raise AssessmentStoreError(f"nothing to snapshot at {path}")
    return produced


def _require_ok(path: Path) -> StoreStatus:
    current = status(path)
    if current.state is StoreState.DB_MISSING:
        marker = admit_state_path(path)
        if marker is not None:
            # "run `migrate`" would be wrong advice here: nothing creates a
            # productive store; the operator restores a named snapshot.
            raise MarkedStoreMissing(path, marker, MISSING_STORE_HINT)
    if not current.ok:
        raise AssessmentStoreError(
            f"assessment store {path} is not usable: {current.state.value}"
            + (f" ({current.detail})" if current.detail else "")
        )
    return current


def _open_write(db_path: str | Path) -> sqlite3.Connection:
    path = _require_path(db_path)
    _require_ok(path)
    conn = connect_write(path)
    if applied_schema_version(conn) != expected_version():
        conn.close()
        raise AssessmentStoreError(f"assessment store {path} changed version while opening")
    return conn


def _insert_once(conn: sqlite3.Connection, table: str, key: str, identity: str, payload: str) -> None:
    column = "subject_json" if table == "subjects" else "payload_json"
    row = conn.execute(f"SELECT {column} FROM {table} WHERE {key} = ?", (identity,)).fetchone()
    if row is None:
        conn.execute(f"INSERT INTO {table} ({key}, {column}) VALUES (?, ?)", (identity, payload))
    elif row[0] != payload:
        raise AssessmentStoreError(f"{table} {identity} is stored with different content")


def record_run(db_path: str | Path, run: QualificationRun) -> RecordOutcome:
    """Write one completed run atomically; idempotent for identical content.

    Identical means every column and every observation except `recorded_at`.
    That column is when the store first took the run, so a retry keeps the
    original time and returns `ALREADY_RECORDED`. A row recorded under domain
    v1 is identical when its stored identity is this content's v1 identity
    and the content holds nothing v1 cannot bind; the stored value stays.
    """
    if not isinstance(run, QualificationRun):
        raise ContractError("record_run requires a QualificationRun")
    run_row, observation_rows = run._run_row(), run._observation_rows()
    with closing(_open_write(db_path)) as conn:
        try:
            conn.execute("BEGIN IMMEDIATE")
            stored = conn.execute(
                f"SELECT {_RUN_COLUMNS} FROM qualification_runs WHERE run_identity = ?",
                (run.run_identity,),
            ).fetchone()
            if stored is not None:
                stored_observations = conn.execute(
                    f"SELECT {_OBSERVATION_COLUMNS} FROM observations "
                    "WHERE run_identity = ? ORDER BY ordinal", (run.run_identity,),
                ).fetchall()
                conn.execute("ROLLBACK")
                identities = {run.qualification_identity}
                if run.legacy_representable:
                    identities.add(run.identity_under(QUALIFICATION_DOMAIN_V1))
                same_run = stored[_QUALIFICATION_IDENTITY] in identities and all(
                    a == b for index, (a, b) in enumerate(zip(stored, run_row, strict=True))
                    if index not in (_RECORDED_AT, _QUALIFICATION_IDENTITY)
                )
                if same_run and stored_observations == observation_rows:
                    return RecordOutcome.ALREADY_RECORDED
                raise AssessmentStoreError(
                    f"run {run.run_identity} is already recorded with different content; "
                    "a recorded run is immutable"
                )
            _insert_once(conn, "subjects", "subject_identity", run.subject.subject_identity,
                         canonical_json(run.subject.to_dict()).decode("utf-8"))
            _insert_once(conn, "instrument_snapshots", "snapshot_id", run.snapshot.snapshot_id,
                         run.snapshot.payload_json())
            conn.execute(f"INSERT INTO qualification_runs ({_RUN_COLUMNS}) "
                         f"VALUES ({', '.join('?' * len(run_row))})", run_row)
            conn.executemany(f"INSERT INTO observations ({_OBSERVATION_COLUMNS}) "
                             f"VALUES ({', '.join('?' * len(_OBSERVATION_COLUMNS.split(', ')))})",
                             observation_rows)
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
    return RecordOutcome.RECORDED


def record_adoption_ruling(
    db_path: str | Path,
    ruling: AdoptionRuling,
    *,
    run_identity: str,
    qualification_identity: str,
) -> RecordOutcome:
    """Bind an existing `AdoptionRuling` to the run it rules on.

    SQLite refuses a run, qualification identity or subject that does not match
    one recorded run (composite foreign key). Identical re-recording is a no-op.
    A `ruling_identity` already bound elsewhere is refused. A recorded run whose
    terminal outcome is not `QUALIFYING_OUTCOME` is refused here, at the one
    write point of a ruling: no caller can bind a ruling to a
    CALIBRATION, INCOMPLETE or otherwise non-qualifying run.
    """
    if not isinstance(ruling, AdoptionRuling):
        raise ContractError("record_adoption_ruling requires an AdoptionRuling")
    row = (ruling.ruling_identity, ruling.subject_identity, ruling.ruled_on, ruling.ruled_by,
           ruling.rationale, run_identity, _digest(qualification_identity, field="qualification_identity"))
    with closing(_open_write(db_path)) as conn:
        try:
            conn.execute("BEGIN IMMEDIATE")
            stored = conn.execute(
                "SELECT ruling_identity, subject_identity, ruled_on, ruled_by, rationale, "
                "run_identity, qualification_identity FROM adoption_rulings "
                "WHERE ruling_identity = ?", (ruling.ruling_identity,),
            ).fetchone()
            if stored is not None:
                conn.execute("ROLLBACK")
                if stored == row:
                    return RecordOutcome.ALREADY_RECORDED
                raise AssessmentStoreError(
                    f"ruling {ruling.ruling_identity} is already bound to another run"
                )
            if _has_table(conn, "benchmark_rulings") and conn.execute(
                    "SELECT 1 FROM benchmark_rulings WHERE ruling_identity = ?", (ruling.ruling_identity,)).fetchone():
                raise AssessmentStoreError(f"ruling {ruling.ruling_identity} is already bound to a benchmark")
            terminal = conn.execute(
                "SELECT workload_suitability, role_qualification, termination_reason "
                "FROM qualification_runs WHERE run_identity = ?", (run_identity,),
            ).fetchone()
            if terminal is not None:
                outcome = dict(zip(("workload_suitability", "role_qualification", "termination_reason"),
                                   terminal, strict=True))
                if outcome != QUALIFYING_OUTCOME:
                    conn.execute("ROLLBACK")
                    raise AssessmentStoreError(f"run {run_identity} does not qualify for adoption: {outcome}")
            try:
                conn.execute(
                    "INSERT INTO adoption_rulings (ruling_identity, subject_identity, ruled_on, "
                    "ruled_by, rationale, run_identity, qualification_identity) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)", row,
                )
            except sqlite3.IntegrityError as error:
                raise AssessmentStoreError(
                    f"ruling does not match a recorded run (run, qualification and subject): {error}"
                ) from error
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
    return RecordOutcome.RECORDED


def rule_on_run(
    db_path: str | Path,
    run_identity: str,
    *,
    ruled_by: str,
    rationale: str,
    ruled_on: str,
    method_plan_identity: str,
) -> tuple[AdoptionRuling, RecordOutcome]:
    """Create and bind an `AdoptionRuling` for one current, qualifying recorded run.

    Refused, before anything is written, when the run is absent, was taken
    under another method plan than `method_plan_identity` (the caller's current
    one), or did not end in `QUALIFYING_OUTCOME`. The Subject comes from the
    run, so the ruling cannot name another. Binding is `record_adoption_ruling`.
    """
    run = read_run(db_path, run_identity)
    if run is None:
        raise AssessmentStoreError(f"no recorded run {run_identity!r} to rule on")
    if run["method_plan_identity"] != _digest(method_plan_identity, field="method_plan_identity"):
        raise AssessmentStoreError(
            f"run {run_identity} was taken under method plan {run['method_plan_identity']}, "
            f"not the current {method_plan_identity}"
        )
    outcome = {key: run[key] for key in QUALIFYING_OUTCOME}
    if outcome != QUALIFYING_OUTCOME:
        raise AssessmentStoreError(f"run {run_identity} does not qualify for adoption: {outcome}")
    ruling = AdoptionRuling.create(subject_identity=run["subject_identity"], ruled_on=ruled_on,
                                   ruled_by=ruled_by, rationale=rationale)
    return ruling, record_adoption_ruling(db_path, ruling, run_identity=run_identity,
                                          qualification_identity=run["qualification_identity"])


def benchmark_ruling_refusal(benchmark: Mapping[str, Any] | None, *, method_revision: str) -> str | None:
    """Why a benchmark (a `list_benchmarks` row) cannot carry a ruling, or None:
    it must be CURRENT, QUALIFIED and of the current method revision."""
    if benchmark is None:
        return "no such benchmark"
    if benchmark["state"] != "CURRENT":
        return f"benchmark is {benchmark['state']}, not CURRENT"
    if benchmark["role_qualification"] != "QUALIFIED":
        return f"benchmark is {benchmark['role_qualification']}, not QUALIFIED"
    if benchmark["method_revision"] != method_revision:
        return f"benchmark is of method revision {benchmark['method_revision']}, not the current {method_revision}"
    return None


def record_benchmark_ruling(db_path: str | Path, ruling: AdoptionRuling, *, benchmark_identity: str,
                            method_revision: str) -> RecordOutcome:
    """Bind a ruling to one benchmark (migration 007).

    The benchmark must name the ruling's Subject and pass `benchmark_ruling_refusal`. Identical
    re-recording is ALREADY_RECORDED; one ruling identity is never bound to a run and a benchmark,
    nor to two benchmarks.
    """
    benchmark_identity = _digest(benchmark_identity, field="benchmark_identity")
    row = (ruling.ruling_identity, ruling.subject_identity, ruling.ruled_on, ruling.ruled_by,
           ruling.rationale, benchmark_identity)
    benchmark = next((item for item in list_benchmarks(db_path)
                      if item["benchmark_identity"] == benchmark_identity), None)
    refusal = benchmark_ruling_refusal(benchmark, method_revision=method_revision)
    if refusal is not None:
        raise AssessmentStoreError(f"benchmark {benchmark_identity} cannot carry a ruling: {refusal}")
    if benchmark["subject_identity"] != ruling.subject_identity:
        raise AssessmentStoreError(f"benchmark {benchmark_identity} is of Subject {benchmark['subject_identity']}, "
                                   f"not the ruling's {ruling.subject_identity}")
    with closing(_open_write(db_path)) as conn:
        try:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("SELECT 1 FROM adoption_rulings WHERE ruling_identity = ?",
                            (ruling.ruling_identity,)).fetchone():
                raise AssessmentStoreError(f"ruling {ruling.ruling_identity} is already bound to a run")
            stored = conn.execute(
                "SELECT ruling_identity, subject_identity, ruled_on, ruled_by, rationale, benchmark_identity "
                "FROM benchmark_rulings WHERE ruling_identity = ?", (ruling.ruling_identity,)).fetchone()
            if stored is not None:
                conn.execute("ROLLBACK")
                if tuple(stored) == row:
                    return RecordOutcome.ALREADY_RECORDED
                raise AssessmentStoreError(f"ruling {ruling.ruling_identity} is already bound to another benchmark")
            conn.execute("INSERT INTO benchmark_rulings (ruling_identity, subject_identity, ruled_on, ruled_by, "
                         "rationale, benchmark_identity) VALUES (?, ?, ?, ?, ?, ?)", row)
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
    return RecordOutcome.RECORDED


def rule_on_benchmark(db_path: str | Path, benchmark_identity: str, *, ruled_by: str, rationale: str,
                      ruled_on: str, method_revision: str) -> tuple[AdoptionRuling, RecordOutcome]:
    """Create and bind an `AdoptionRuling` for one CURRENT, QUALIFIED benchmark of the current
    method revision (`method_revision`, the caller's). The Subject comes from the benchmark."""
    benchmark = next((item for item in list_benchmarks(db_path)
                      if item["benchmark_identity"] == benchmark_identity), None)
    refusal = benchmark_ruling_refusal(benchmark, method_revision=method_revision)
    if refusal is not None:
        raise AssessmentStoreError(f"benchmark {benchmark_identity} cannot carry a ruling: {refusal}")
    ruling = AdoptionRuling.create(subject_identity=benchmark["subject_identity"], ruled_on=ruled_on,
                                   ruled_by=ruled_by, rationale=rationale)
    return ruling, record_benchmark_ruling(db_path, ruling, benchmark_identity=benchmark_identity,
                                           method_revision=method_revision)


HANDOFF_ACTIONS = frozenset({"CREATE", "UPDATE"})
_HANDOFF_COLUMNS = "ruling_identity, runtime_profile_id, profile_revision, action, handed_off_at"


def read_ruling(db_path: str | Path, ruling_identity: str) -> dict[str, Any] | None:
    """One recorded ruling with what it is bound to, as plain values, or `None`.

    A run-bound ruling carries `run_identity` and `qualification_identity`; a benchmark-bound one
    `benchmark_identity`, with the run fields None. Both carry all three keys.
    """
    path = _require_ok(_require_path(db_path)).db_path
    with closing(connect_read(path)) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT ruling_identity, subject_identity, ruled_on, ruled_by, rationale, run_identity, "
            "qualification_identity, NULL AS benchmark_identity FROM adoption_rulings WHERE ruling_identity = ?",
            (ruling_identity,),
        ).fetchone()
        if row is None and _has_table(conn, "benchmark_rulings"):
            row = conn.execute(
                "SELECT ruling_identity, subject_identity, ruled_on, ruled_by, rationale, NULL AS run_identity, "
                "NULL AS qualification_identity, benchmark_identity FROM benchmark_rulings "
                "WHERE ruling_identity = ?", (ruling_identity,),
            ).fetchone()
    return None if row is None else dict(row)


def _has_table(conn: sqlite3.Connection, name: str) -> bool:
    """A table of a later schema may be absent in a store a migration test pins below it."""
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)).fetchone() is not None


def _handoff_table(conn: sqlite3.Connection, ruling_identity: str) -> str:
    """A benchmark ruling's handoffs live in `benchmark_handoffs`; every other in `ec_handoffs`."""
    if _has_table(conn, "benchmark_rulings") and conn.execute(
            "SELECT 1 FROM benchmark_rulings WHERE ruling_identity = ?", (ruling_identity,)).fetchone():
        return "benchmark_handoffs"
    return "ec_handoffs"


_HANDOFF_KEY = "ruling_identity = ? AND runtime_profile_id = ? AND profile_revision = ? AND action = ?"


def _handoff_row(ruling_identity, runtime_profile_id, profile_revision, action, handed_off_at) -> tuple:
    row = (_digest(ruling_identity, field="ruling_identity"),
           _text(runtime_profile_id, field="runtime_profile_id"),
           profile_revision, _member(action, HANDOFF_ACTIONS, field="action"),
           _iso_utc(handed_off_at, field="handed_off_at"))
    if not isinstance(profile_revision, str) or re.fullmatch(r"[0-9a-f]{64}", profile_revision) is None:
        raise ContractError("profile_revision must be EC's 64-hex profile revision")
    return row


def _handoff_verdict(stored, row: tuple) -> RecordOutcome:
    """The handoff-row rule for one key: absent → RECORDED (to be written), identical →
    ALREADY_RECORDED, another `handed_off_at` → `HandoffConflict`."""
    if stored is None:
        return RecordOutcome.RECORDED
    if tuple(stored) == row:
        return RecordOutcome.ALREADY_RECORDED
    raise HandoffConflict(
        f"{row[3]} handoff of ruling {row[0]} to {row[1]} at revision {row[2]} is recorded "
        f"at {stored[4]}, not {row[4]}")


def check_handoff(
    db_path: str | Path,
    *,
    ruling_identity: str,
    runtime_profile_id: str,
    profile_revision: str,
    action: str,
    handed_off_at: str,
) -> RecordOutcome:
    """What `record_handoff` would do with this row, without writing. Read-only.

    The handoff asks this before EC writes anything: a conflict refuses there,
    never after a Registry write the store then cannot record.
    """
    row = _handoff_row(ruling_identity, runtime_profile_id, profile_revision, action, handed_off_at)
    path = _require_ok(_require_path(db_path)).db_path
    with closing(connect_read(path)) as conn:
        table = _handoff_table(conn, row[0])
        stored = conn.execute(f"SELECT {_HANDOFF_COLUMNS} FROM {table} WHERE {_HANDOFF_KEY}",
                              row[:4]).fetchone()
    return _handoff_verdict(stored, row)


def record_handoff(
    db_path: str | Path,
    *,
    ruling_identity: str,
    runtime_profile_id: str,
    profile_revision: str,
    action: str,
    handed_off_at: str,
) -> RecordOutcome:
    """Record that a ruling caused one EC Registry write. Identical re-recording is a no-op.

    The ruling must be recorded (foreign key). Only a write is recorded: an
    UNCHANGED handoff has nothing to trace. The key is (ruling, profile,
    revision, action), so a restore by UPDATE to a revision a CREATE produced is
    its own row. The same key with another `handed_off_at` is
    `HandoffConflict`: nothing is written.
    """
    row = _handoff_row(ruling_identity, runtime_profile_id, profile_revision, action, handed_off_at)
    with closing(_open_write(db_path)) as conn:
        try:
            conn.execute("BEGIN IMMEDIATE")
            table = _handoff_table(conn, row[0])
            stored = conn.execute(f"SELECT {_HANDOFF_COLUMNS} FROM {table} WHERE {_HANDOFF_KEY}",
                                  row[:4]).fetchone()
            if stored is not None:
                conn.execute("ROLLBACK")
                return _handoff_verdict(stored, row)
            try:
                conn.execute(f"INSERT INTO {table} ({_HANDOFF_COLUMNS}) VALUES (?, ?, ?, ?, ?)", row)
            except sqlite3.IntegrityError as error:
                raise AssessmentStoreError(f"handoff does not match a recorded ruling: {error}") from error
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
    return RecordOutcome.RECORDED


def read_handoffs(db_path: str | Path, ruling_identity: str) -> list[dict[str, Any]]:
    """Every recorded handoff of one ruling, oldest first. Read-only."""
    path = _require_ok(_require_path(db_path)).db_path
    with closing(connect_read(path)) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(f"SELECT {_HANDOFF_COLUMNS} FROM {_handoff_table(conn, ruling_identity)} "
                            "WHERE ruling_identity = ? "
                            "ORDER BY handed_off_at, profile_revision, action", (ruling_identity,)).fetchall()
    return [dict(row) for row in rows]


def read_run_subject(db_path: str | Path, run_identity: str) -> AssessmentSubject | None:
    """The recorded Subject of one run, identity re-verified, or `None`. Read-only."""
    path = _require_ok(_require_path(db_path)).db_path
    with closing(connect_read(path)) as conn:
        row = conn.execute(
            "SELECT s.subject_json FROM qualification_runs r "
            "JOIN subjects s ON s.subject_identity = r.subject_identity WHERE r.run_identity = ?",
            (run_identity,),
        ).fetchone()
    return None if row is None else AssessmentSubject.from_dict(json.loads(row[0]))


def run_identities_for_subject(db_path: str | Path, subject_identity: str) -> list[str]:
    """Every recorded run of one Subject, oldest first. Read-only (the ledger's input)."""
    path = _require_ok(_require_path(db_path)).db_path
    with closing(connect_read(path)) as conn:
        rows = conn.execute("SELECT run_identity FROM qualification_runs WHERE subject_identity = ? "
                            "ORDER BY recorded_at, run_identity", (subject_identity,)).fetchall()
    return [row[0] for row in rows]


def read_run_conditions(db_path: str | Path, run_identity: str) -> dict[str, Any] | None:
    """The `run_conditions` of one run's stored snapshot, or `None`.

    `None` when the run is absent or its snapshot binds no conditions (a run recorded
    before snapshots carried conditions). Read-only.
    """
    path = _require_ok(_require_path(db_path)).db_path
    with closing(connect_read(path)) as conn:
        row = conn.execute(
            "SELECT s.payload_json FROM qualification_runs r "
            "JOIN instrument_snapshots s ON s.snapshot_id = r.snapshot_id WHERE r.run_identity = ?",
            (run_identity,),
        ).fetchone()
    return None if row is None else json.loads(row[0]).get("run_conditions")


def read_run_markers(db_path: str | Path, run_identity: str) -> list[str] | None:
    """The typed markers of one recorded run (e.g. `CALIBRATION_OVERRIDE`), or `None` if absent.

    Derived from the run's snapshot conditions, never a column. Read-only.
    """
    if read_run(db_path, run_identity) is None:
        return None
    return run_markers(read_run_conditions(db_path, run_identity))


def read_integration_notes(db_path: str | Path, run_identity: str) -> tuple[IntegrationNote, ...] | None:
    """The integration notes of one recorded run, or `None` if it is absent. Read-only."""
    path = _require_ok(_require_path(db_path)).db_path
    with closing(connect_read(path)) as conn:
        row = conn.execute("SELECT role_suitability_class FROM qualification_runs WHERE run_identity = ?",
                           (run_identity,)).fetchone()
    return None if row is None else integration_notes(row[0])


def read_run(db_path: str | Path, run_identity: str) -> dict[str, Any] | None:
    """The stored run as plain JSON values, or `None`. Read-only.

    `integration_notes` is derived from the stored role suitability class, not a column;
    `run_markers` from the run's snapshot conditions, not a column either.
    """
    path = _require_ok(_require_path(db_path)).db_path
    with closing(connect_read(path)) as conn:
        conn.row_factory = sqlite3.Row
        run = conn.execute(f"SELECT {_RUN_COLUMNS} FROM qualification_runs WHERE run_identity = ?",
                           (run_identity,)).fetchone()
        if run is None:
            return None
        observations = conn.execute(f"SELECT {_OBSERVATION_COLUMNS} FROM observations "
                                    "WHERE run_identity = ? ORDER BY ordinal", (run_identity,)).fetchall()
        snapshot = conn.execute("SELECT payload_json FROM instrument_snapshots WHERE snapshot_id = ?",
                                (run["snapshot_id"],)).fetchone()
    result = dict(run)
    result["integration_notes"] = [note.to_dict() for note in integration_notes(result["role_suitability_class"])]
    result["run_markers"] = run_markers(None if snapshot is None else json.loads(snapshot[0]).get("run_conditions"))
    result["observations"] = [
        {key: item[key] for key in item.keys() if key not in ("run_identity",)}
        for item in observations
    ]
    for item in result["observations"]:
        for column in _OBSERVATION_JSON_COLUMNS:
            raw = item.pop(column)
            item[column.removesuffix("_json")] = None if raw is None else json.loads(raw)
    return result


# --- Schema 5: benchmarks and run dispositions -------------------------------------------------
#
# Evidence (rows) -> Benchmark (a compact snapshot per Subject and method revision, `benchmark.py`)
# -> Qualification (the rule decision). A benchmark is immutable; its state (CURRENT, CANDIDATE,
# SUPERSEDED, DELETED) is derived from its origin run's disposition and its successors, never stored.

class RunDisposition(StrEnum):
    ADOPT = "ADOPT"
    DELETE = "DELETE"
    DEFER = "DEFER"


#: No disposition row: the run is OPEN.
OPEN = "OPEN"
EVIDENCE_MODES = frozenset({"DIRECT_NORMAL", "DERIVED_COMPATIBLE_EVIDENCE", "PACK_REQUALIFICATION"})
_BENCHMARK_COLUMNS = (
    "benchmark_identity, subject_identity, method_revision, method_plan_identity, qualification_evidence_mode, "
    "evidence_as_of, gate_verdict, role_suitability_class, role_qualification, origin_kind, origin_run_identity, "
    "predecessor_identity, source_digest, payload_json, recorded_at"
)


def _benchmark_row(payload: Mapping[str, Any], recorded_at: str) -> tuple:
    identity = _digest(payload.get("benchmark_identity"), field="benchmark.benchmark_identity")
    body = {key: value for key, value in payload.items() if key != "benchmark_identity"}
    if identity != "sha256:" + hashlib.sha256(b"assessment-benchmark-v1\0" + canonical_json(body)).hexdigest():
        raise ContractError("benchmark_identity does not match the benchmark payload")
    gate = payload["gate"]
    pair = (gate["workload"], gate["governance"]["verdict"])
    verdict = "FAIL" if "FAIL" in pair else "PASS" if pair == ("PASS", "PASS") else "INCOMPLETE"
    origin = payload.get("origin") or {}
    return (identity, _digest(payload["subject_identity"], field="benchmark.subject_identity"),
            _text(payload["method_revision"], field="benchmark.method_revision"),
            _digest(payload["method_plan_identity"], field="benchmark.method_plan_identity"),
            _member(payload["qualification_evidence_mode"], EVIDENCE_MODES, field="benchmark.evidence_mode"),
            _text(payload["evidence_as_of"], field="benchmark.evidence_as_of"), verdict,
            _optional_member(payload.get("role_suitability_class"), ROLE_SUITABILITY_CLASSES,
                             field="benchmark.role_suitability_class"),
            _member(payload["role_qualification"], ROLE_QUALIFICATION, field="benchmark.role_qualification"),
            _member(origin.get("kind"), frozenset({"RUN", "DERIVATION"}), field="benchmark.origin.kind"),
            origin.get("run_identity"), payload.get("predecessor"),
            _digest(payload["source_digest"], field="benchmark.source_digest"),
            canonical_json(body | {"benchmark_identity": identity}).decode("utf-8"),
            _iso_utc(recorded_at, field="benchmark.recorded_at"))


def _head(conn: sqlite3.Connection, subject_identity: str, method_revision: str) -> str | None:
    """The newest benchmark of one (Subject, method revision) chain: the one no row of the same
    chain names as its predecessor; None when the chain is empty."""
    rows = conn.execute("SELECT benchmark_identity, predecessor_identity FROM benchmarks "
                        "WHERE subject_identity = ? AND method_revision = ?",
                        (subject_identity, method_revision)).fetchall()
    named = {predecessor for _, predecessor in rows}
    heads = [identity for identity, _ in rows if identity not in named]
    if len(heads) > 1:
        raise AssessmentStoreError(f"benchmark chain of Subject {subject_identity} / {method_revision} "
                                   f"has {len(heads)} heads")
    return heads[0] if heads else None


def _unlinked(conn: sqlite3.Connection | None, source: Any) -> dict[str, Any]:
    """A benchmark payload without its identity and its predecessor link (stored when `conn`)."""
    if conn is not None:
        source = json.loads(conn.execute("SELECT payload_json FROM benchmarks WHERE benchmark_identity = ?",
                                         (source,)).fetchone()[0])
    return {key: value for key, value in source.items() if key not in ("benchmark_identity", "predecessor")}


def benchmark_head(db_path: str | Path, subject_identity: str, method_revision: str) -> str | None:
    """The `predecessor` a new benchmark of this Subject and method revision must name,
    or None for the first one. Read-only."""
    path = _require_ok(_require_path(db_path)).db_path
    with closing(connect_read(path)) as conn:
        return _head(conn, subject_identity, method_revision)


def record_benchmark(db_path: str | Path, payload: Mapping[str, Any], *, recorded_at: str) -> RecordOutcome:
    """Write one benchmark once; identical content is ALREADY_RECORDED. Every row is immutable.

    Succession (migration 006): a (Subject, method revision) that already has a
    benchmark takes another only as the successor of its chain's head (`predecessor` names the
    head; the predecessor turns SUPERSEDED once the successor is accepted). A benchmark has at
    most one successor. The first benchmark of a chain may name another Subject's baseline as its
    predecessor (a CONSISTENT UPDATE's candidate) or none.
    """
    row = _benchmark_row(payload, recorded_at)
    identity, subject, revision, predecessor = row[0], row[1], row[2], row[11]
    with closing(_open_write(db_path)) as conn:
        try:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("SELECT 1 FROM benchmarks WHERE benchmark_identity = ?", (identity,)).fetchone():
                conn.execute("ROLLBACK")
                return RecordOutcome.ALREADY_RECORDED
            if conn.execute("SELECT 1 FROM subjects WHERE subject_identity = ?", (subject,)).fetchone() is None:
                raise AssessmentStoreError(f"benchmark Subject {subject} is not stored")
            head = _head(conn, subject, revision)
            if head is not None and predecessor == head and canonical_json(_unlinked(conn, head)) == canonical_json(_unlinked(None, payload)):
                conn.execute("ROLLBACK")               # the head again (e.g. a repeated derive): nothing new
                return RecordOutcome.ALREADY_RECORDED
            if head is not None and predecessor != head:
                raise AssessmentStoreError(
                    f"BENCHMARK_SUCCESSION: Subject {subject} already has benchmark {head} for method revision "
                    f"{revision}; a new one names it as predecessor (got {predecessor}); a recorded benchmark "
                    "is immutable")
            if predecessor is not None:
                if conn.execute("SELECT 1 FROM benchmarks WHERE benchmark_identity = ?",
                                (predecessor,)).fetchone() is None:
                    raise AssessmentStoreError(f"predecessor benchmark {predecessor} is not stored")
                taken = conn.execute("SELECT benchmark_identity FROM benchmarks WHERE predecessor_identity = ?",
                                     (predecessor,)).fetchone()
                if taken is not None:
                    raise AssessmentStoreError(f"BENCHMARK_SUCCESSION: benchmark {predecessor} already has the "
                                               f"successor {taken[0]}; a benchmark has at most one")
            conn.execute(f"INSERT INTO benchmarks ({_BENCHMARK_COLUMNS}) VALUES ({', '.join('?' * len(row))})", row)
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
    return RecordOutcome.RECORDED


def read_benchmark(db_path: str | Path, benchmark_identity: str) -> dict[str, Any] | None:
    """The stored benchmark payload, or `None`. Read-only."""
    path = _require_ok(_require_path(db_path)).db_path
    with closing(connect_read(path)) as conn:
        row = conn.execute("SELECT payload_json FROM benchmarks WHERE benchmark_identity = ?",
                           (benchmark_identity,)).fetchone()
    return None if row is None else json.loads(row[0])


def list_benchmarks(db_path: str | Path) -> list[dict[str, Any]]:
    """Every benchmark's columns (no payload), oldest first, with its derived `state`. Read-only."""
    path = _require_ok(_require_path(db_path)).db_path
    columns = _BENCHMARK_COLUMNS.replace(", payload_json", "")
    with closing(connect_read(path)) as conn:
        conn.row_factory = sqlite3.Row
        rows = [dict(row) for row in conn.execute(f"SELECT {columns} FROM benchmarks ORDER BY recorded_at")]
    states = benchmark_states(rows, read_dispositions(db_path))
    return [row | {"state": state} for row, state in zip(rows, states, strict=True)]


def benchmark_states(rows: list[Mapping[str, Any]], dispositions: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """CURRENT, CANDIDATE, SUPERSEDED or DELETED per benchmark row, in order.

    A derived benchmark is accepted when recorded; a run's benchmark when its run is ADOPTed
    (DELETE: DELETED, else CANDIDATE). An accepted benchmark whose successor is accepted too
    is SUPERSEDED: the successor replaces the baseline, the predecessor is kept.
    """
    def disposition(row) -> str | None:
        return (dispositions.get(row["origin_run_identity"]) or {}).get("disposition")

    def accepted(row) -> bool:
        return row["origin_kind"] == "DERIVATION" or disposition(row) == RunDisposition.ADOPT

    states = []
    for row in rows:
        if row["origin_kind"] == "RUN" and disposition(row) == RunDisposition.DELETE:
            states.append("DELETED")
        elif not accepted(row):
            states.append("CANDIDATE")
        elif any(other["predecessor_identity"] == row["benchmark_identity"] and accepted(other) for other in rows):
            states.append("SUPERSEDED")
        else:
            states.append("CURRENT")
    return states


def set_disposition(db_path: str | Path, run_identity: str, disposition: str, *, decided_by: str,
                    rationale: str, decided_at: str) -> RecordOutcome:
    """Record the operator's disposition of one run. DEFER may become ADOPT or DELETE later;
    ADOPT and DELETE are final (the same value again is ALREADY_RECORDED)."""
    value = _member(disposition, frozenset(item.value for item in RunDisposition), field="disposition")
    by, why = _text(decided_by, field="decided_by"), _text(rationale, field="rationale")
    if "\n" in why:
        raise ContractError("rationale must be one line")
    with closing(_open_write(db_path)) as conn:
        try:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("SELECT 1 FROM qualification_runs WHERE run_identity = ?",
                            (run_identity,)).fetchone() is None:
                raise AssessmentStoreError(f"run {run_identity} is not recorded")
            stored = conn.execute("SELECT disposition FROM run_dispositions WHERE run_identity = ?",
                                  (run_identity,)).fetchone()
            if stored is not None and stored[0] == value:
                conn.execute("ROLLBACK")
                return RecordOutcome.ALREADY_RECORDED
            if stored is not None and stored[0] != RunDisposition.DEFER:
                raise AssessmentStoreError(f"run {run_identity} is {stored[0]}; ADOPT and DELETE are final")
            conn.execute("INSERT INTO run_dispositions (run_identity, disposition, decided_by, rationale, decided_at) "
                         "VALUES (?, ?, ?, ?, ?) ON CONFLICT (run_identity) DO UPDATE SET "
                         "disposition = excluded.disposition, decided_by = excluded.decided_by, "
                         "rationale = excluded.rationale, decided_at = excluded.decided_at",
                         (run_identity, value, by, why, _iso_utc(decided_at, field="decided_at")))
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
    return RecordOutcome.RECORDED


def read_dispositions(db_path: str | Path) -> dict[str, dict[str, Any]]:
    """Every recorded run disposition by run identity (a run without one is OPEN). Read-only."""
    path = _require_ok(_require_path(db_path)).db_path
    with closing(connect_read(path)) as conn:
        conn.row_factory = sqlite3.Row
        return {row["run_identity"]: dict(row) for row in conn.execute("SELECT * FROM run_dispositions")}


def mark_retired(db_path: str | Path, run_identity: str, *, retired_at: str) -> None:
    """Record that one run's detail evidence was deleted (`retire --apply`); the run stays."""
    with closing(_open_write(db_path)) as conn:
        changed = conn.execute("UPDATE run_dispositions SET retired_at = ? WHERE run_identity = ? "
                               "AND retired_at IS NULL",
                               (_iso_utc(retired_at, field="retired_at"), run_identity)).rowcount
        conn.commit()
    if changed != 1:
        raise AssessmentStoreError(f"run {run_identity} has no disposition or is already retired")


def list_runs(db_path: str | Path) -> list[dict[str, Any]]:
    """Every recorded run's columns (no observations), oldest first. Read-only."""
    path = _require_ok(_require_path(db_path)).db_path
    with closing(connect_read(path)) as conn:
        conn.row_factory = sqlite3.Row
        return [dict(row) for row in conn.execute(
            f"SELECT {_RUN_COLUMNS} FROM qualification_runs ORDER BY recorded_at, run_identity")]


def read_subject(db_path: str | Path, subject_identity: str) -> AssessmentSubject | None:
    """One stored Subject, identity re-verified, or `None`. Read-only."""
    path = _require_ok(_require_path(db_path)).db_path
    with closing(connect_read(path)) as conn:
        row = conn.execute("SELECT subject_json FROM subjects WHERE subject_identity = ?",
                           (subject_identity,)).fetchone()
    return None if row is None else AssessmentSubject.from_dict(json.loads(row[0]))
