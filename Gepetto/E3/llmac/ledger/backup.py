# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Ledger Backup Contract"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "Gepetto.E3.LLMAC.Ledger"
# FilePath: "Gepetto/E3/llmac/ledger/backup.py"
# Layer: "Domain"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-30"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Snapshot export under one read transaction, a watermark manifest published by staging
#   and atomic rename, the unexported count that reads from it, and restore as a whole-file
#   atomic replace after a lineage gate and fail-closed verification.
# Version: "0.1.0"
# DocID: "e3-llmac-ledger-backup-001"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.LLMAC.Ledger", "Gepetto.Persistence"]
# DependsOn: []
# ---

"""An export that reads its watermark from one connection and its rows from another is not a
backup of anything -- it describes a database that never existed. So the whole read happens
inside a single explicit `BEGIN DEFERRED`, and the row projection is handed that same
connection rather than opening its own. An append issued while the export holds that read
transaction waits for it (SQLite, journal mode) and then lands beyond the watermark -- which is
what `unexported_count` exists to surface.

Publication is staged because a half-written export that the pointer already names is worse
than no export. Everything is written and verified in a staging directory, the directory is
renamed atomically, and the current-pointer marker is replaced last -- so a failure at any step
leaves the previous watermark exactly where it was.

Restore never touches a row. The ledger is append-only, so the only honest restore is the whole
file: prove the candidate belongs to this schema lineage, verify it, back up what is there, then
replace atomically. Internal consistency is not belonging -- a database from another schema can
be perfectly consistent with itself, which is why the lineage gate runs before the replay.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from Gepetto.E3.llmac.identity import canonical_bytes
from Gepetto.E3.llmac.ledger import connection as conn_mod
from Gepetto.E3.llmac.ledger import integrity
from Gepetto.E3.llmac.ledger import projector

BACKUP_SCHEMA_VERSION = 1

# The DbSpec whose migrations define what version this code expects.
LEDGER_DB_KEY = "llmac"

# The lineage a ledger belongs to, which the version number alone cannot name: after a
# baseline collapse, version 1 is a different schema than version 1 was before it, so a
# number-only gate would accept an incompatible historical ledger.
META_KEY_SCHEMA_EPOCH = "schema_epoch"

# Absent until a collapse names one. Absence is a value: today no ledger carries the key,
# both sides are absent, and the check passes -- so neither side of the collapse needs a
# special case, and a pre-collapse candidate is refused the moment this is set.
EXPECTED_SCHEMA_EPOCH: str | None = None

MANIFEST_NAME = "manifest.json"
BASELINE_NAME = "llmac_baseline.json"
POINTER_NAME = "CURRENT.json"
STAGING_PREFIX = ".staging-"

# A ledger backup carries every authoritative column, not the seedable subset:
# restore reconstructs the append-only chain, it does not reseed curated content.
EXPORT_CLASSES = frozenset({"backup-authoritative"})


# WAL sidecars. Their presence means part of the database is not in the file being copied.
SIDECAR_SUFFIXES = ("-wal", "-shm")


class BackupError(RuntimeError):
    """An export or restore was refused."""


def find_sidecars(db_path: Path) -> list[Path]:
    return [
        sidecar for sidecar in
        (db_path.with_name(db_path.name + suffix) for suffix in SIDECAR_SUFFIXES)
        if sidecar.exists()
    ]


@dataclass(frozen=True)
class Watermark:
    exported_through_seq: int
    event_count: int
    head_event_digest: str | None
    manifest_digest: str
    exported_at: str
    bundle: str

    @property
    def is_empty(self) -> bool:
        return self.event_count == 0


@dataclass(frozen=True)
class ExportResult:
    bundle_dir: Path
    manifest_path: Path
    baseline_path: Path
    pointer_path: Path
    watermark: Watermark


def _digest_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _canonical(value: object) -> bytes:
    return canonical_bytes(value)


def _read_watermark_fields(conn: sqlite3.Connection) -> tuple[int, int, str | None]:
    """Step 2: the watermark, read from the snapshot the caller already opened."""
    row = conn.execute(
        "SELECT ledger_seq, event_digest FROM events ORDER BY ledger_seq DESC LIMIT 1"
    ).fetchone()
    count = int(conn.execute("SELECT COUNT(*) FROM events").fetchone()[0])
    if row is None:
        return 0, count, None
    return int(row["ledger_seq"]), count, row["event_digest"]


def export_snapshot(
    db_path: str | Path,
    out_root: str | Path,
    *,
    manifest_path: str | Path,
    exported_at: str | None = None,
) -> ExportResult:
    """The six-step snapshot export.

    One read transaction covers the watermark and every exported row, so the manifest
    describes a database state that actually existed at one instant.
    """
    from Gepetto.persistence.baseline import export_baseline
    from Gepetto.persistence.classification import load_manifest
    from Gepetto.persistence.resilience_policy import load_resilience_policy

    db_path, out_root = Path(db_path), Path(out_root)
    if not db_path.is_file():
        raise BackupError(f"ledger database not found: {db_path}")
    for sidecar in find_sidecars(db_path):
        raise BackupError(
            f"WAL sidecar present: {sidecar}. This export covers one file, so committed "
            f"state living in the sidecar would be silently omitted."
        )

    classification = load_manifest(manifest_path)
    policy = load_resilience_policy().policy
    stamp = exported_at or datetime.now(timezone.utc).isoformat(timespec="seconds")

    # (1) One snapshot. `read_session` already opens with isolation_level=None, so the
    #     driver cannot start or end a transaction behind us; BEGIN DEFERRED is explicit
    #     and holds the read view for everything below.
    with conn_mod.read_session(db_path) as conn:
        conn.execute("BEGIN DEFERRED")
        try:
            through_seq, event_count, head_digest = _read_watermark_fields(conn)
            # (3) Same snapshot, same transaction.
            data = export_baseline(
                db_path, classification, policy, classes=EXPORT_CLASSES, conn=conn
            )
        finally:
            conn.execute("COMMIT")

    baseline_bytes = json.dumps(data, indent=2, sort_keys=True).encode("utf-8") + b"\n"

    # (4) The manifest binds the watermark to the bytes it covers.
    bundle_name = f"llmac-{stamp.replace(':', '').replace('-', '')}"
    manifest_body = {
        "backup_schema_version": BACKUP_SCHEMA_VERSION,
        "db_role": data["db_role"],
        "schema_owner": data["schema_owner"],
        "schema_version": data["schema_version"],
        "classes": data["classes"],
        "exported_at": stamp,
        "exported_through_seq": through_seq,
        "event_count": event_count,
        "head_event_digest": head_digest,
        "baseline_file": BASELINE_NAME,
        "baseline_digest": _digest_bytes(baseline_bytes),
        "bundle": bundle_name,
    }
    manifest_digest = _digest_bytes(_canonical(manifest_body))
    manifest = {**manifest_body, "manifest_digest": manifest_digest}

    # (5) Staging: written and verified before anything published can name it.
    out_root.mkdir(parents=True, exist_ok=True)
    bundle_dir = out_root / bundle_name
    if bundle_dir.exists():
        raise BackupError(f"{bundle_dir} already exists; an export bundle is written once")
    staging = out_root / f"{STAGING_PREFIX}{bundle_name}"
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    try:
        (staging / BASELINE_NAME).write_bytes(baseline_bytes)
        (staging / MANIFEST_NAME).write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        verify_bundle(staging)
        os.replace(staging, bundle_dir)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    # The DbSpec's declared baseline_path always names the current baseline, so
    # `--db llmac` resolves to a real file rather than to a promise.
    current_baseline = out_root / BASELINE_NAME
    baseline_staging = out_root / (BASELINE_NAME + ".tmp")
    baseline_staging.write_bytes(baseline_bytes)
    os.replace(baseline_staging, current_baseline)

    # (6) Only now, and only last, does the pointer name the new bundle.
    pointer = out_root / POINTER_NAME
    pointer_staging = out_root / (POINTER_NAME + ".tmp")
    pointer_staging.write_text(
        json.dumps(
            {"bundle": bundle_name, "manifest_digest": manifest_digest, "exported_at": stamp},
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    os.replace(pointer_staging, pointer)

    return ExportResult(
        bundle_dir=bundle_dir,
        manifest_path=bundle_dir / MANIFEST_NAME,
        baseline_path=out_root / BASELINE_NAME,
        pointer_path=pointer,
        watermark=Watermark(
            exported_through_seq=through_seq,
            event_count=event_count,
            head_event_digest=head_digest,
            manifest_digest=manifest_digest,
            exported_at=stamp,
            bundle=bundle_name,
        ),
    )


def verify_bundle(bundle_dir: str | Path) -> dict:
    """A bundle is verified when its manifest reproduces and covers the bytes present."""
    bundle_dir = Path(bundle_dir)
    manifest_file = bundle_dir / MANIFEST_NAME
    baseline_file = bundle_dir / BASELINE_NAME
    if not manifest_file.is_file():
        raise BackupError(f"{bundle_dir} carries no {MANIFEST_NAME}")
    if not baseline_file.is_file():
        raise BackupError(f"{bundle_dir} carries no {BASELINE_NAME}")
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    carried = manifest.get("manifest_digest")
    body = {k: v for k, v in manifest.items() if k != "manifest_digest"}
    if _digest_bytes(_canonical(body)) != carried:
        raise BackupError(f"{bundle_dir}: manifest_digest does not reproduce from the manifest")
    if _digest_bytes(baseline_file.read_bytes()) != manifest.get("baseline_digest"):
        raise BackupError(f"{bundle_dir}: {BASELINE_NAME} does not match its recorded digest")
    return manifest


def read_watermark(out_root: str | Path) -> Watermark | None:
    """The current watermark, or None when nothing has been published yet."""
    out_root = Path(out_root)
    pointer = out_root / POINTER_NAME
    if not pointer.is_file():
        return None
    marker = json.loads(pointer.read_text(encoding="utf-8"))
    bundle_dir = out_root / marker["bundle"]
    manifest = verify_bundle(bundle_dir)
    if manifest["manifest_digest"] != marker.get("manifest_digest"):
        raise BackupError(
            f"the pointer names manifest {marker.get('manifest_digest', '')[:12]}, "
            f"{bundle_dir.name} carries {manifest['manifest_digest'][:12]}"
        )
    return Watermark(
        exported_through_seq=manifest["exported_through_seq"],
        event_count=manifest["event_count"],
        head_event_digest=manifest["head_event_digest"],
        manifest_digest=manifest["manifest_digest"],
        exported_at=manifest["exported_at"],
        bundle=manifest["bundle"],
    )


def unexported_count(db_path: str | Path, out_root: str | Path) -> int:
    """Events beyond the watermark. Parallel appends surface here, never as a broken export."""
    watermark = read_watermark(out_root)
    through = 0 if watermark is None else watermark.exported_through_seq
    with conn_mod.read_session(Path(db_path)) as conn:
        row = conn.execute(
            "SELECT COUNT(*) FROM events WHERE ledger_seq > ?", (through,)
        ).fetchone()
    return int(row[0])


# ==========================================================================
# Lineage
# ==========================================================================


@dataclass(frozen=True)
class LineageCheck:
    """One claim about which schema a candidate belongs to, and what this code expects."""

    name: str
    expected: object
    found: object

    @property
    def matches(self) -> bool:
        return self.expected == self.found

    def refusal(self) -> str:
        return (
            f"candidate {self.name} is {_shown(self.found)}, this code expects "
            f"{_shown(self.expected)}; the live ledger was not touched"
        )


def _shown(value: object) -> str:
    return "absent" if value is None else repr(value)


def read_lineage(db_path: str | Path) -> tuple[LineageCheck, ...]:
    """What lineage a ledger claims, against what this code belongs to.

    The framework's own snapshot path gates on the migration version; a ledger restore that
    only proved internal consistency would accept a database from another schema entirely.
    """
    from Gepetto.persistence._db import applied_schema_version
    from Gepetto.persistence.db_registry import DEFAULT_DB_REGISTRY, expected_version

    spec = DEFAULT_DB_REGISTRY[LEDGER_DB_KEY]
    with conn_mod.read_session(Path(db_path)) as conn:
        epoch = conn_mod.read_meta(conn, META_KEY_SCHEMA_EPOCH)
        projection = conn_mod.read_meta(conn, projector.META_KEY_PROJECTION_VERSION)
        migration = applied_schema_version(conn)
    return (
        LineageCheck("schema epoch", EXPECTED_SCHEMA_EPOCH, epoch),
        LineageCheck("migration version", expected_version(spec), migration),
        LineageCheck(
            "projection schema version",
            projector.PROJECTION_SCHEMA_VERSION,
            None if projection is None else int(projection),
        ),
    )


# ==========================================================================
# Restore
# ==========================================================================


@dataclass(frozen=True)
class RestoreResult:
    ok: bool
    detail: str
    target: Path
    preserved: Path | None = None
    report: integrity.IntegrityReport | None = None


def restore_ledger(
    candidate_db: str | Path, target_db: str | Path, *, keep_backup: bool = True
) -> RestoreResult:
    """Replace a ledger file wholesale, after the candidate has proven itself.

    The guard chain runs entirely before the target is touched: a candidate that fails any
    check leaves the existing ledger exactly as it was. Never a row-level import -- an
    append-only store has no honest way to be restored one row at a time.
    """
    candidate_db, target_db = Path(candidate_db), Path(target_db)
    if not candidate_db.is_file():
        return RestoreResult(False, f"candidate not found: {candidate_db}", target_db)

    # Before any copy: a sidecar on either side means the whole-file replace would move an
    # incomplete database, or strand live WAL state pointing at the file it replaced.
    for role, side in (("candidate", candidate_db), ("target", target_db)):
        for sidecar in find_sidecars(side):
            return RestoreResult(
                False,
                f"WAL sidecar present beside the {role}: {sidecar}; this restore replaces "
                f"one file and cannot carry it. The live ledger was not touched.",
                target_db,
            )

    # Before the integrity replay, which rebuilds every projection into a scratch database:
    # three metadata reads answer in milliseconds what a full replay would only confuse.
    try:
        lineage = read_lineage(candidate_db)
    except (
        sqlite3.DatabaseError, OSError, conn_mod.LedgerConnectionError, ValueError
    ) as exc:
        return RestoreResult(False, f"candidate is unreadable: {exc}", target_db)
    for check in lineage:
        if not check.matches:
            return RestoreResult(False, check.refusal(), target_db)

    try:
        report = integrity.verify_ledger(candidate_db)
    except (sqlite3.DatabaseError, OSError) as exc:
        return RestoreResult(False, f"candidate is unreadable: {exc}", target_db)
    if not report.passed:
        failed = ", ".join(o.name for o in report.failed)
        return RestoreResult(
            False,
            f"candidate failed ledger integrity ({failed}); the live ledger was not touched",
            target_db,
            report=report,
        )

    preserved = None
    if target_db.is_file() and keep_backup:
        preserved = target_db.with_name(
            f"{target_db.name}.pre_restore-"
            f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
        )
        shutil.copy2(target_db, preserved)

    target_db.parent.mkdir(parents=True, exist_ok=True)
    staging = target_db.with_name(target_db.name + ".incoming")
    shutil.copy2(candidate_db, staging)
    os.replace(staging, target_db)

    return RestoreResult(
        True,
        f"{report.event_count} events restored by whole-file replace",
        target_db,
        preserved=preserved,
        report=report,
    )
