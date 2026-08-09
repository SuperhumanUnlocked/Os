# ---
# Header_Standard: "V1.4"
# Title: "Startup Integrity Classification"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.Persistence"
# FilePath: "Gepetto/persistence/startup_integrity.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Policy-aware startup integrity classification: maps a DB's observed state to a resilience failure_class (severity-graded) or an operator-setup state. Read-only."
# DocID: "a1b2c3d4e5f67890123456789abc000f"
# Visibility: "Visible"
# Calls: ["Gepetto.Persistence", "Gepetto.MK"]
# DependsOn: ["Gepetto.Persistence"]
# ---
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
"""
from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from contextlib import closing
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from Gepetto.persistence._db import connect_read
from Gepetto.persistence.bootstrap import BootstrapState
from Gepetto.persistence.bootstrap import check as bootstrap_check
from Gepetto.persistence.identity import IdentityState, verify_identity
from Gepetto.persistence.resilience_policy import FailureSeverityRule, ResiliencePolicy
from Gepetto.persistence.seed_validation import (
    ExportGateFault,
    SemanticCheck,
    SemanticValidationContext,
)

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


def classify(
    db_path: str | Path,
    *,
    expected_version: int,
    db_role: str,
    schema_owner: str,
    policy: ResiliencePolicy,
    db_name: str = "db",
    semantic_checks: Sequence[SemanticCheck] = (),
    semantic_context: SemanticValidationContext | None = None,
) -> StartupIntegrityResult:
    """Classify a DB's startup integrity against the resilience policy. Read-only.

    Order: missing/empty short-circuit -> integrity probe (corruption gate) ->
    raw bootstrap state -> L0 identity -> policy severity lookup. Reusable by both
    the CLI (today) and service-boot wiring (it takes primitives, not DbSpec).
    ``semantic_checks`` (optional) run only on an otherwise-OK DB and emit the
    Slice-2 owner-semantic class; a raising check fails closed to unavailable.
    """
    db_path = Path(db_path)

    def fault(fc: str, *, raw_state, recovery, detail, current) -> StartupIntegrityResult:
        return StartupIntegrityResult(
            category=IntegrityCategory.INTEGRITY_FAULT,
            failure_class=fc, rule=_rule(policy, fc), setup_state=None,
            raw_state=raw_state, recovery_command=recovery, detail=detail,
            current_version=current, expected_version=expected_version,
            db_name=db_name, db_path=db_path,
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
            expected_version=expected_version, db_name=db_name, db_path=db_path,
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
        semantic = _run_semantic(semantic_checks, semantic_context)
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
        db_name=db_name, db_path=db_path,
    )
