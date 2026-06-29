# ---
# Header_Standard: "V1.4"
# Title: "Validated Snapshot Producer"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.Persistence"
# FilePath: "Gepetto/persistence/snapshot_producer.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Classify-gated snapshot producer: the single shared entry point for the manual CLI (tag=manual) and the curation-event hooks (tag=auto). Best-effort, never raises."
# DocID: "b3c1d2e4f5a67890123456789abc0b31"
# Visibility: "Visible"
# Calls: ["Gepetto.Persistence"]
# DependsOn: ["Gepetto.Persistence"]
# ---
"""
Validated snapshot producer (BL-054 B3).

A thin composition above the snapshot primitive and the integrity classifier:
produce a verified, current-version snapshot of a DB *only when the DB is
healthy, at the expected version, and correctly identity-stamped*
(``classify`` == OK). Snapshotting a damaged, drifted, or wrong-identity DB
would mint a poisoned restore point, against the BL-054 frozen principle (never
snapshot an unexpected state).

This is the single classify-gated entry point shared by every snapshot trigger:
  - the manual ``snapshot --db`` CLI (A3)            -> tag="manual"
  - the automatic curation-event hooks (B3-3)        -> tag="auto"

It takes primitives (not a ``DbSpec``), mirroring ``classify`` and
``recover_database``, so non-CLI callers (the EC/MK write-facade hooks) can call
it without importing the CLI module — which is where ``DbSpec`` lives.

Best-effort by contract: it **never raises**. A non-OK gate, an empty source, or
a snapshot/verify failure all return ``None`` with a logged reason — a snapshot
failure must never fail the curation write that triggered it. The caller decides
how to surface ``None``: the CLI maps it to a non-zero exit; a curation-event
hook just lets the write proceed.
"""
from __future__ import annotations

import logging
from pathlib import Path

from Gepetto.persistence.resilience_policy import (
    ResiliencePolicy,
    load_resilience_policy,
)
from Gepetto.persistence.snapshot import (
    SnapshotError,
    newest_snapshot_age,
    snapshot_database,
)
from Gepetto.persistence.startup_integrity import IntegrityCategory, classify

logger = logging.getLogger(__name__)

# Leading-skip coalesce window for tag="auto" (BL-054 B3): inside this window a
# burst of curation writes yields one snapshot at the leading edge. One
# constant, deliberately not policy-configurable (avoid a timer-value biotope);
# manual / pre_migration snapshots never coalesce.
_AUTO_COALESCE_SECONDS = 120


def produce_validated_snapshot(
    *,
    db_path: Path,
    expected_version: int,
    db_role: str,
    schema_owner: str,
    db_name: str,
    tag: str,
    reason: str | None = None,
    keep: int | None = None,
    policy: ResiliencePolicy | None = None,
) -> Path | None:
    """Produce a classify-gated, current-version snapshot of ``db_path``.

    Returns the snapshot path on success, or ``None`` (with a logged reason)
    when the DB is not OK, the source is empty, or the snapshot could not be
    produced. **Never raises** — best-effort, so a snapshot failure cannot fail
    the operation that triggered it.

    Args:
        db_path:          Source DB to snapshot.
        expected_version: Schema version the DB must be at. The caller resolves
                          it from the migration set (mirrors ``classify`` /
                          ``recover_database``, which also take primitives so a
                          non-CLI caller need not import ``DbSpec``).
        db_role:          L0 identity role the DB must carry.
        schema_owner:     L0 identity owner the DB must carry.
        db_name:          Display name for classify messaging + logs.
        tag:              Snapshot class embedded in the name ("manual", "auto").
        reason:           Human trigger reason; logged (not yet in the filename).
                          B3-3 hooks pass the curation event that fired.
        keep:             Retention override; ``None`` uses the primitive default.
        policy:           Resilience policy; loaded if not injected.
    """
    pol = policy if policy is not None else load_resilience_policy().policy
    result = classify(
        db_path,
        expected_version=expected_version,
        db_role=db_role,
        schema_owner=schema_owner,
        policy=pol,
        db_name=db_name,
    )
    if result.category is not IntegrityCategory.OK:
        label = result.failure_class or result.setup_state or "not-ok"
        logger.warning(
            "%s: refusing snapshot of a non-OK DB [%s]%s — a snapshot must be a "
            "known-good current-version restore point.",
            db_name,
            label,
            f" (trigger: {reason})" if reason else "",
        )
        return None

    snapshot_dir = db_path.parent / "snapshots"
    extra = {} if keep is None else {"keep": keep}
    try:
        snap = snapshot_database(
            db_path,
            snapshot_dir,
            tag=tag,
            schema_version=expected_version,
            **extra,
        )
    except SnapshotError as e:
        logger.warning("%s: snapshot failed: %s", db_name, e)
        return None

    if snap is None:
        # Defensive: classify == OK already excludes a missing/empty source.
        logger.info("%s: nothing to snapshot (empty source).", db_name)
        return None

    logger.info(
        "%s: snapshot -> %s (v%d, tag=%s%s)",
        db_name,
        snap.name,
        expected_version,
        tag,
        f", trigger={reason}" if reason else "",
    )
    return snap


def produce_auto_snapshot(
    *,
    db_path: Path,
    expected_version: int,
    db_role: str,
    schema_owner: str,
    db_name: str,
    reason: str,
    keep: int | None = None,
    policy: ResiliencePolicy | None = None,
    coalesce_seconds: float = _AUTO_COALESCE_SECONDS,
) -> Path | None:
    """Curation-event auto-snapshot (``tag="auto"``) with stateless leading-skip
    coalesce.

    If the newest existing ``auto`` snapshot of this DB is younger than
    ``coalesce_seconds``, skip (logged) and return ``None`` — a burst of
    curation writes yields one snapshot at the window's leading edge, not one
    per write. Manual / pre_migration snapshots never coalesce (they call
    ``produce_validated_snapshot`` directly).

    Honest property: the snapshot reflects the state at the *first* event of a
    window, not the burst end. The live DB holds the truth; the precise
    post-session restore point is the manual ``snapshot`` command (A3). The
    auto producer is a rolling recent restore point, not a capture-every-change
    mechanism.

    Best-effort; never raises (delegates to ``produce_validated_snapshot``).
    """
    snapshot_dir = db_path.parent / "snapshots"
    age = newest_snapshot_age(snapshot_dir, db_path.stem, "auto")
    if age is not None and age < coalesce_seconds:
        logger.info(
            "%s: auto-snapshot coalesced (last %.0fs ago < %.0fs window), "
            "trigger=%s",
            db_name,
            age,
            coalesce_seconds,
            reason,
        )
        return None
    return produce_validated_snapshot(
        db_path=db_path,
        expected_version=expected_version,
        db_role=db_role,
        schema_owner=schema_owner,
        db_name=db_name,
        tag="auto",
        reason=reason,
        keep=keep,
        policy=policy,
    )
