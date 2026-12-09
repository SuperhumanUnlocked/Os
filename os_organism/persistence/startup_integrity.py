"""
Startup integrity classification.

The policy-aware overlay above ``bootstrap.check``. ``bootstrap.check`` stays a
raw, generic 6-state schema check; this layer combines it with corruption
detection and L0 identity, then maps the result onto the MK resilience policy's
severity gradient. It does NOT act — it classifies and reports, read-only.

Two axes, deliberately separate so setup states never pollute the integrity
failure_class vocabulary:

  - integrity_fault -> one of the policy failure classes (ok / missing_empty /
    file_header_corruption / schema_drift / cross_db_fk_inconsistency / data_drift
    / semantic_validation_unavailable / non_authoritative_db). Each carries the
    policy rule (boot/degraded/fail_closed). The owner-semantic classes are
    emitted here only when the optional semantic checks are supplied; otherwise
    this stays a structural classification.
  - operator_setup  -> needs_adoption: the DB is structurally readable but not yet
    in the framework. A deployment/onboarding state, not damage.

UNSTAMPED identity is benign (the expected pre-first-stamp state per L0): integrity
is ``ok`` with a non-blocking ``setup_state="unstamped"`` note. Only DIVERGENT
identity is a fault (non_authoritative_db). needs_adoption blocks; unstamped does not.

Scope note (v1): ``PRAGMA integrity_check`` scans the whole file. registry.db and
governance.db are KB-sized, so a synchronous full scan at status/boot is fine.
A future MB/GB store (e.g. CORDIS) would need an async or cached integrity check.

Where the diagnosis reads (every open below is ``connect_read``, whose last close
folds a WAL store's ``-wal`` into the file and deletes its sidecars):

  A. no sidecar beside the store: the live file, as always (nothing to fold);
  B. sidecars, and the store or a sidecar provably held by a process: the live
     file (a running system; its own connections fold anyway);
  C. sidecars, and every file provably not held: a byte copy of the store with
     its ``-wal`` / ``-journal`` in a scratch directory outside any productive
     marker. The live files stay byte-identical; the result names the live path.
  If it cannot be established whether the store is held, or the copy is not
  complete and stable, there is no verdict on a guess: ``OPERATOR_SETUP`` /
  ``setup_state="not_diagnosed"``, which boots nothing and recovers nothing.
  "Held" is a Windows exclusive-open probe. Elsewhere it cannot be established
  without an SQLite open (itself a fold), so the diagnosis stays live there.
"""
from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
from collections.abc import Sequence
from contextlib import closing
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Protocol, runtime_checkable

from os_organism.persistence._db import connect_read
from os_organism.persistence.bootstrap import BootstrapState
from os_organism.persistence.bootstrap import check as bootstrap_check
from os_organism.persistence.identity import IdentityState, verify_identity
from os_organism.persistence.resilience_policy import (
    FailureSeverityRule,
    ResiliencePolicy,
)
from os_organism.persistence.seed_validation import (
    ExportGateFault,
    SemanticCheck,
    SemanticValidationContext,
)
from os_organism.persistence.state_root import productive_marker

# Slice-2 emission map: export-gate subcode -> startup failure_class.
_SUBCODE_TO_STARTUP_CLASS: dict[ExportGateFault, str] = {
    ExportGateFault.CROSS_DB_ORPHAN_REFERENCE: "cross_db_fk_inconsistency",
    ExportGateFault.REQUIRED_ROW_MISSING: "data_drift",
    ExportGateFault.REQUIRED_FIELD_MISMATCH: "data_drift",
    ExportGateFault.ROSTER_MEMBER_UNEXPECTED: "data_drift",
    ExportGateFault.ROSTER_MEMBER_MISSING: "data_drift",
    ExportGateFault.FIELD_DRIFT: "data_drift",
    ExportGateFault.SEMANTIC_VALIDATION_UNAVAILABLE: "semantic_validation_unavailable",
}
# Severity order for picking one class when a run spans several ("could not
# check" first: an unavailable run can't be trusted to have seen the drift).
_STARTUP_CLASS_PRECEDENCE = (
    "semantic_validation_unavailable", "cross_db_fk_inconsistency", "data_drift",
)


def _run_semantic(
    checks: Sequence[SemanticCheck], ctx: SemanticValidationContext | None
) -> tuple[str, str] | None:
    """Run the semantic family, mapping subcodes to a startup class. A check that
    raises is a fail-closed ``semantic_validation_unavailable``. Returns
    (failure_class, per-class summary) or None when clean."""
    by_class: dict[str, int] = {}
    for check in checks:
        try:
            for fault in check.check(ctx):
                cls = _SUBCODE_TO_STARTUP_CLASS[fault.code]
                by_class[cls] = by_class.get(cls, 0) + 1
        except Exception:
            u = "semantic_validation_unavailable"
            by_class[u] = by_class.get(u, 0) + 1
    if not by_class:
        return None
    summary = ", ".join(f"{c}={n}" for c, n in sorted(by_class.items()))
    for cls in _STARTUP_CLASS_PRECEDENCE:
        if cls in by_class:
            return cls, summary
    return None


class IntegrityCategory(StrEnum):
    """Top-level disposition of a startup integrity classification."""
    OK = "ok"
    INTEGRITY_FAULT = "integrity_fault"
    OPERATOR_SETUP = "operator_setup"


@dataclass(frozen=True)
class StartupIntegrityResult:
    """Classification of one DB at startup. Read-only; never acts.

    ``failure_class`` is a policy class (incl. ``"ok"``) on the integrity axis and
    is None for operator_setup. ``rule`` is the matching policy severity rule.
    ``setup_state`` carries needs_adoption / unstamped on the operator axis.
    ``raw_state`` is the underlying bootstrap state value (for rendering + the
    recovery command). ``detail`` preserves forensics — notably the exact SQLite
    error text on corruption, so an operator can tell binary damage from an OS
    lock / permission problem.
    """
    category: IntegrityCategory
    failure_class: str | None
    rule: FailureSeverityRule | None
    setup_state: str | None
    raw_state: str | None
    recovery_command: str | None
    detail: str
    current_version: int | None
    expected_version: int
    db_name: str
    db_path: Path


def _rule(policy: ResiliencePolicy, failure_class: str) -> FailureSeverityRule:
    """Total lookup into the severity gradient. A miss is a hard error, never a
    silent ok-default — a gap in the gradient is a real bug."""
    rule = policy.severity_gradient.get(failure_class)
    if rule is None:
        raise RuntimeError(
            f"resilience policy has no severity rule for failure_class "
            f"{failure_class!r}; refusing to default to ok"
        )
    return rule


def _probe_integrity(db_path: Path) -> str | None:
    """Run PRAGMA integrity_check read-only. Return None if ``ok``, else a detail
    string. A DatabaseError (binary corruption, but also a read-only filesystem or
    an OS lock) is treated as corruption fail-closed; the exact text is returned so
    the operator can disambiguate after the fact."""
    try:
        with closing(connect_read(db_path)) as conn:
            rows = conn.execute("PRAGMA integrity_check").fetchall()
    except sqlite3.DatabaseError as e:
        return f"{type(e).__name__}: {e}"
    if rows == [("ok",)]:
        return None
    return "; ".join(str(r[0]) for r in rows[:5])


#: Sidecars that decide case A vs B/C. A copy takes ``-wal`` and ``-journal``
#: (the content); ``-shm`` is only the WAL index, rebuilt on open.
_SIDECARS = ("-wal", "-shm", "-journal")
_COPIED_SIDECARS = ("-wal", "-journal")
NOT_DIAGNOSED = "not_diagnosed"


@runtime_checkable
class SemanticBinder(Protocol):
    """A semantic context bound late, to the file the diagnosis actually reads
    (the live store, or its copy in case C)."""

    def bind(self, db_path: Path) -> SemanticValidationContext: ...


def _sidecars(db_path: Path) -> list[Path]:
    return [db_path.with_name(db_path.name + s) for s in _SIDECARS
            if db_path.with_name(db_path.name + s).exists()]


def _held(path: Path) -> bool | None:
    """Whether a process has ``path`` open: an exclusive ``CreateFileW`` (share
    mode 0) fails with a sharing violation while any handle is open. It opens
    no SQLite connection. ``None`` when it cannot be established: any other
    error, or a platform without this probe (an SQLite lock probe would itself
    fold the WAL)."""
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel32.CreateFileW
    create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                       wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    create.restype = wintypes.HANDLE
    generic_read, open_existing, sharing_violation = 0x80000000, 3, 32
    handle = create(str(path), generic_read, 0, None, open_existing, 0, None)
    if handle in (None, wintypes.HANDLE(-1).value):
        return True if ctypes.get_last_error() == sharing_violation else None
    kernel32.CloseHandle(handle)
    return False


def _copy_raw(source: Path, target: Path) -> None:
    """One file, byte for byte; no SQLite open."""
    shutil.copy2(source, target)


def _fingerprint(files: Sequence[Path]) -> tuple[tuple[str, int, int], ...] | None:
    try:
        return tuple((p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in files)
    except OSError:
        return None


def _copy_at_rest(db_path: Path, scratch: Path) -> tuple[Path | None, str]:
    """Copy a store at rest with its content sidecars into ``scratch``. Stable
    means: the set of files, each size and mtime are the same before and after
    the copy, every copy has its source's size, and nothing holds the store
    afterwards. Returns (copy, "") or (None, why not)."""
    if productive_marker(scratch / db_path.name) is not None:
        return None, f"the scratch directory {scratch} lies under a productive marker"
    members = [db_path, *_sidecars(db_path)]
    before = _fingerprint(members)
    copy = scratch / db_path.name
    try:
        for source in [db_path, *(m for m in members[1:] if m.name.endswith(_COPIED_SIDECARS))]:
            target = scratch / source.name
            _copy_raw(source, target)
            if target.stat().st_size != source.stat().st_size:
                return None, f"the copy of {source.name} is incomplete"
    except OSError as error:
        return None, f"the store could not be copied ({type(error).__name__}: {error})"
    after = [db_path, *_sidecars(db_path)]
    if before is None or _fingerprint(after) != before:
        return None, "the store changed while it was copied"
    if any(_held(p) is not False for p in after):
        return None, "the store was opened while it was copied"
    return copy, ""


def classify(
    db_path: str | Path,
    *,
    expected_version: int,
    db_role: str,
    schema_owner: str,
    policy: ResiliencePolicy,
    db_name: str = "db",
    semantic_checks: Sequence[SemanticCheck] = (),
    semantic_context: SemanticValidationContext | SemanticBinder | None = None,
) -> StartupIntegrityResult:
    """Classify a DB's startup integrity against the resilience policy. Read-only.

    Order: missing/empty short-circuit -> integrity probe (corruption gate) ->
    raw bootstrap state -> L0 identity -> policy severity lookup. Reusable by both
    the CLI (today) and service-boot wiring (it takes primitives, not DbSpec).
    ``semantic_checks`` (optional) run only on an otherwise-OK DB and emit the
    Slice-2 owner-semantic class; a raising check fails closed to unavailable.
    A ``SemanticBinder`` context is bound to the file actually read.

    Where it reads -- the live store (cases A, B) or a byte copy of a store at
    rest (case C), or no verdict -- is the module docstring's rule.
    """
    db_path = Path(db_path)
    sidecars = _sidecars(db_path) if db_path.exists() else []
    held = [_held(p) for p in [db_path, *sidecars]] if sidecars else []
    if not sidecars or True in held or os.name != "nt":
        return _classify_at(  # A, B, or no probe on this platform: live, as always
            db_path, db_path, expected_version=expected_version, db_role=db_role,
            schema_owner=schema_owner, policy=policy, db_name=db_name,
            semantic_checks=semantic_checks, semantic_context=semantic_context)

    def not_diagnosed(why: str) -> StartupIntegrityResult:
        return StartupIntegrityResult(
            category=IntegrityCategory.OPERATOR_SETUP, failure_class=None, rule=None,
            setup_state=NOT_DIAGNOSED, raw_state=None, recovery_command=None,
            detail=f"the diagnosis could not be made: {why}; nothing is booted or "
                   "recovered on a guess",
            current_version=None, expected_version=expected_version,
            db_name=db_name, db_path=db_path,
        )

    if None in held:
        return not_diagnosed("whether a process holds the store cannot be established")
    with tempfile.TemporaryDirectory(prefix="os-organism-diagnose-") as tmp:
        copy, why = _copy_at_rest(db_path, Path(tmp).resolve())
        if copy is None:
            return not_diagnosed(why)
        result = _classify_at(
            copy, db_path, expected_version=expected_version, db_role=db_role,
            schema_owner=schema_owner, policy=policy, db_name=db_name,
            semantic_checks=semantic_checks, semantic_context=semantic_context)

    def live(text: str | None) -> str | None:
        return None if text is None else text.replace(str(copy), str(db_path))

    return StartupIntegrityResult(
        category=result.category, failure_class=result.failure_class, rule=result.rule,
        setup_state=result.setup_state, raw_state=result.raw_state,
        recovery_command=live(result.recovery_command), detail=live(result.detail),
        current_version=result.current_version, expected_version=expected_version,
        db_name=db_name, db_path=db_path,
    )


def _classify_at(
    db_path: Path,
    reported: Path,
    *,
    expected_version: int,
    db_role: str,
    schema_owner: str,
    policy: ResiliencePolicy,
    db_name: str,
    semantic_checks: Sequence[SemanticCheck],
    semantic_context: SemanticValidationContext | SemanticBinder | None,
) -> StartupIntegrityResult:
    """The diagnosis itself, reading ``db_path`` and naming ``reported``."""

    def fault(fc: str, *, raw_state, recovery, detail, current) -> StartupIntegrityResult:
        return StartupIntegrityResult(
            category=IntegrityCategory.INTEGRITY_FAULT,
            failure_class=fc, rule=_rule(policy, fc), setup_state=None,
            raw_state=raw_state, recovery_command=recovery, detail=detail,
            current_version=current, expected_version=expected_version,
            db_name=db_name, db_path=reported,
        )

    # 1. Missing or zero-byte file: missing_empty. bootstrap.check returns
    #    DB_MISSING without connecting; for a 0-byte file it connects and a
    #    read-only open may choke. We already know the file is missing/empty
    #    here, so any DB error in this branch means "empty/new" -> missing_empty,
    #    never corruption.
    if not db_path.exists() or db_path.stat().st_size == 0:
        try:
            boot = bootstrap_check(
                db_path, expected_version=expected_version, db_name=db_name
            )
            raw_state, recovery = boot.state.value, boot.recovery_command
            detail, current = boot.reason, boot.current_version
        except sqlite3.DatabaseError:
            raw_state, recovery, detail, current = (
                "db_empty", None, "Database file is empty.", None
            )
        return fault(
            "missing_empty", raw_state=raw_state, recovery=recovery,
            detail=detail, current=current,
        )

    # 2. Existing non-empty file: integrity gate first (corruption forensics).
    corruption = _probe_integrity(db_path)
    if corruption is not None:
        return fault(
            "file_header_corruption", raw_state=None, recovery=None,
            detail=corruption, current=None,
        )

    # 3. Integrity ok: raw bootstrap state. (Belt-and-suspenders: if a DB error
    #    slips past the probe, still classify as corruption rather than crash.)
    try:
        boot = bootstrap_check(db_path, expected_version=expected_version, db_name=db_name)
    except sqlite3.DatabaseError as e:
        return fault(
            "file_header_corruption", raw_state=None, recovery=None,
            detail=f"{type(e).__name__}: {e}", current=None,
        )

    state = boot.state
    if state in (BootstrapState.DB_MISSING, BootstrapState.DB_EMPTY):
        return fault(
            "missing_empty", raw_state=state.value,
            recovery=boot.recovery_command, detail=boot.reason,
            current=boot.current_version,
        )
    if state is BootstrapState.NEEDS_ADOPTION:
        return StartupIntegrityResult(
            category=IntegrityCategory.OPERATOR_SETUP,
            failure_class=None, rule=None, setup_state="needs_adoption",
            raw_state=state.value, recovery_command=boot.recovery_command,
            detail=boot.reason, current_version=boot.current_version,
            expected_version=expected_version, db_name=db_name, db_path=reported,
        )
    if state in (BootstrapState.NEEDS_MIGRATION, BootstrapState.CODE_TOO_OLD):
        return fault(
            "schema_drift", raw_state=state.value,
            recovery=boot.recovery_command, detail=boot.reason,
            current=boot.current_version,
        )

    # 4. Schema OK: L0 identity decides ok vs wrong-DB vs not-yet-stamped.
    identity = verify_identity(
        db_path, expected_role=db_role, expected_owner=schema_owner
    )
    if identity.state is IdentityState.DIVERGENT:
        return fault(
            "non_authoritative_db", raw_state=state.value, recovery=None,
            detail=identity.reason, current=boot.current_version,
        )

    # 5. Structurally OK: run the owner-semantic family (once, governance leg).
    if semantic_checks:
        context = (semantic_context.bind(db_path) if isinstance(semantic_context, SemanticBinder)
                   else semantic_context)
        semantic = _run_semantic(semantic_checks, context)
        if semantic is not None:
            fc, summary = semantic
            return fault(
                fc, raw_state=state.value,
                recovery="boot proceeds degraded; reconcile governance, "
                         "then re-export the baseline",
                detail=f"startup semantic finding: {summary}",
                current=boot.current_version,
            )

    setup = "unstamped" if identity.state is IdentityState.UNSTAMPED else None
    return StartupIntegrityResult(
        category=IntegrityCategory.OK,
        failure_class="ok", rule=_rule(policy, "ok"), setup_state=setup,
        raw_state=state.value, recovery_command=None, detail=boot.reason,
        current_version=boot.current_version, expected_version=expected_version,
        db_name=db_name, db_path=reported,
    )
