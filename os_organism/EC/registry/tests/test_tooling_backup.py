"""Where the registry auto-backup writes, and what it removes.

Two findings, one mechanism. `_BACKUP_DIR` used to be a module-level constant
derived from `store._DEFAULT_DB_PATH`, so it resolved against the *code*
location: a caller handing `RegistryStore` its own `db_path` still had its
snapshots written next to the default database, in a directory it never named
and does not restore from. And nothing removed old snapshots, so the directory
only grew — 365 files in 17 days from test residue alone.

The assertions here are deliberately about the directory listing rather than
the returned path: the path is what the code says it did, the listing is what
it did.
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest

from os_organism.EC.registry import tooling as tooling_mod
from os_organism.EC.registry.models import RuntimeInstance
from os_organism.EC.registry.store import RegistryStore
from os_organism.EC.registry.test_support import apply_registry_migrations
from os_organism.EC.registry.tooling import (
    BACKUP_KEEP_LAST,
    DuplicateProfileIdError,
    ImportBackupError,
    RegistryTooling,
    _auto_export,
    _rotate_backups,
)


@pytest.fixture(scope="module")
def registry_template(tmp_path_factory):
    """The head schema, migrated once for this module and copied per test."""
    template = tmp_path_factory.mktemp("registry-template") / "registry.db"
    apply_registry_migrations(template)
    pristine = template.read_bytes()
    yield template
    assert template.read_bytes() == pristine, "a test wrote to the shared registry template"


@pytest.fixture(autouse=True)
def _migrate_from_template(registry_template, monkeypatch):
    """Every `apply_registry_migrations` in this module copies the template.

    A path that already holds a database still goes through the real runner,
    which keeps the helper's idempotent contract for a second call.
    """
    migrate = apply_registry_migrations

    def copy_or_migrate(db_path):
        db_path = Path(db_path)
        if db_path.exists():
            migrate(db_path)
            return
        sidecars = sorted(p.name for p in registry_template.parent.iterdir() if p != registry_template)
        assert not sidecars, f"registry template has sidecars: {sidecars}"
        db_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(registry_template, db_path)

    monkeypatch.setattr(f"{__name__}.apply_registry_migrations", copy_or_migrate)


def _inst(i: int) -> RuntimeInstance:
    return RuntimeInstance(
        runtime_profile_id=f"vllm-test-{i}",
        model_id=f"model-{i}",
        runtime="vllm",
        device="spark",
        last_updated="2020-01-01T00:00:00+00:00",
        registered_at="2020-01-01T00:00:00+00:00",
        client_id="internal",
        model_display_name=f"Display {i}",
        worker_status="supported",
    )


def _store(db: Path) -> RegistryStore:
    apply_registry_migrations(db)
    return RegistryStore(db)


def _snapshot(directory: Path, stamp: str, operation: str = "pre_delete_x") -> Path:
    """A file shaped exactly like a real snapshot, cheap to make in bulk."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"registry_{stamp}_{operation}.json"
    path.write_text("{}", encoding="utf-8")
    return path


def _names(directory: Path) -> list[str]:
    return sorted(p.name for p in directory.glob("registry_*.json"))


# =====================================================================
# F138-03 — the directory follows the store in use
# =====================================================================

class TestBackupDirectoryFollowsTheStore:

    def test_backup_lands_beside_the_db_the_store_was_given(self, tmp_path):
        """A non-default db_path backs itself up, not the default database, and
        each store's history stays with its own database."""
        db = tmp_path / "elsewhere" / "registry.db"
        with _store(db) as store:
            store.add_instance(_inst(0))
            written = _auto_export(store, "pre_delete_vllm-test-0")
        other = tmp_path / "other" / "registry.db"
        with _store(other) as store:
            store.add_instance(_inst(0))
            _auto_export(store, "pre_import")

        assert written is not None
        assert written.parent == db.parent / "backups"
        assert written.exists()
        assert _names(db.parent / "backups") == [written.name]
        assert len(_names(other.parent / "backups")) == 1

    def test_nothing_is_written_under_the_package_data_directory(self, tmp_path):
        """The old constant resolved code-relative; the derived path cannot."""
        live = Path(tooling_mod.__file__).parent / "data" / "backups"
        before = sorted(p.name for p in live.glob("*.json")) if live.is_dir() else []

        db = tmp_path / "registry.db"
        with _store(db) as store:
            store.add_instance(_inst(0))
            RegistryTooling(store).delete_instance("vllm-test-0")

        after = sorted(p.name for p in live.glob("*.json")) if live.is_dir() else []
        assert after == before
        assert _names(tmp_path / "backups")


# =====================================================================
# F138-04 — the directory is bounded
# =====================================================================

class TestRotation:

    def test_export_number_21_removes_exactly_the_oldest(self, tmp_path):
        """The window is the newest BACKUP_KEEP_LAST, counting the new file."""
        db = tmp_path / "registry.db"
        directory = tmp_path / "backups"
        oldest = _snapshot(directory, "20260101_000000")
        for i in range(1, BACKUP_KEEP_LAST):
            _snapshot(directory, f"202601{i + 1:02d}_000000")
        assert len(_names(directory)) == BACKUP_KEEP_LAST

        with _store(db) as store:
            written = _auto_export(store, "pre_import")

        names = _names(directory)
        assert len(names) == BACKUP_KEEP_LAST
        assert oldest.name not in names
        assert written.name in names

    def test_under_the_limit_nothing_is_removed(self, tmp_path):
        db = tmp_path / "registry.db"
        directory = tmp_path / "backups"
        for i in range(BACKUP_KEEP_LAST - 1):
            _snapshot(directory, f"202601{i + 1:02d}_000000")

        with _store(db) as store:
            _auto_export(store, "pre_import")

        assert len(_names(directory)) == BACKUP_KEEP_LAST

    def test_the_snapshot_just_written_is_never_removed(self, tmp_path):
        """Even asked to keep one, rotation cannot eat the caller's backup."""
        db = tmp_path / "registry.db"
        directory = tmp_path / "backups"
        for i in range(5):
            _snapshot(directory, f"202601{i + 1:02d}_000000")

        with _store(db) as store:
            written = _auto_export(store, "pre_import", keep_last=1)

        assert _names(directory) == [written.name]
        assert written.exists()

    def test_a_stale_stamp_does_not_outrank_a_new_one(self, tmp_path):
        """Order is the timestamp in the name, not directory or mtime order."""
        directory = tmp_path / "backups"
        old = _snapshot(directory, "20200101_000000")
        new = _snapshot(directory, "20260901_000000")
        os.utime(old, (2, 2))
        os.utime(new, (1, 1))  # newest stamp, oldest mtime

        removed = _rotate_backups(directory, keep=1)

        assert removed == [old]
        assert _names(directory) == [new.name]

    def test_ties_within_one_second_fall_back_to_mtime(self, tmp_path):
        """Two operations in the same second share a stamp; mtime separates."""
        directory = tmp_path / "backups"
        first = _snapshot(directory, "20260101_000000", "pre_delete_a")
        second = _snapshot(directory, "20260101_000000", "pre_delete_b")
        os.utime(first, (1, 1))
        os.utime(second, (2, 2))

        removed = _rotate_backups(directory, keep=1)

        assert removed == [first]
        assert _names(directory) == [second.name]

    def test_foreign_files_are_left_alone(self, tmp_path):
        """Only files shaped like a snapshot are rotation candidates."""
        directory = tmp_path / "backups"
        for i in range(BACKUP_KEEP_LAST + 5):
            _snapshot(directory, f"202601{i + 1:02d}_000000")
        stranger = directory / "operator-notes.txt"
        stranger.write_text("keep me", encoding="utf-8")
        nested = directory / "manual"
        nested.mkdir()

        _rotate_backups(directory)

        assert stranger.exists()
        assert nested.is_dir()
        assert len(_names(directory)) == BACKUP_KEEP_LAST

    def test_a_keep_below_one_disables_rotation(self, tmp_path):
        directory = tmp_path / "backups"
        _snapshot(directory, "20260101_000000")

        assert _rotate_backups(directory, keep=0) == []
        assert len(_names(directory)) == 1


# =====================================================================
# Rotation is housekeeping — it cannot break the destructive-op guard
# =====================================================================

class TestRotationNeverBlocksTheGuard:

    def test_rotation_failure_still_returns_the_written_path(
        self, tmp_path, monkeypatch, caplog
    ):
        """`cli.cmd_import_baseline` refuses to clear on a None return."""
        db = tmp_path / "registry.db"

        def boom(*_args, **_kwargs):
            raise PermissionError("backups directory is read-only")

        monkeypatch.setattr(tooling_mod, "_rotate_backups", boom)

        with caplog.at_level("WARNING"), _store(db) as store:
            store.add_instance(_inst(0))
            written = _auto_export(store, "pre_restore_baseline")

        assert written is not None
        assert written.exists()
        assert json.loads(written.read_text(encoding="utf-8"))["count"] == 1
        assert any("rotation failed" in r.getMessage() for r in caplog.records)

    def test_rotation_failure_does_not_block_the_destructive_operation(
        self, tmp_path, monkeypatch
    ):
        """The delete goes through; only the housekeeping was lost."""
        db = tmp_path / "registry.db"

        def boom(*_args, **_kwargs):
            raise OSError("rotation exploded")

        monkeypatch.setattr(tooling_mod, "_rotate_backups", boom)

        with _store(db) as store:
            store.add_instance(_inst(0))
            assert RegistryTooling(store).delete_instance("vllm-test-0").committed is True
            assert store.get_instance("vllm-test-0") is None

    def test_a_failed_write_still_returns_none(self, tmp_path, monkeypatch):
        """The guard's fail-closed signal survives the rotation addition."""
        db = tmp_path / "registry.db"

        def boom(*_args, **_kwargs):
            raise OSError("disk full")

        with _store(db) as store:
            monkeypatch.setattr(Path, "write_text", boom)
            assert _auto_export(store, "pre_restore_baseline") is None


@pytest.mark.parametrize("operation", ["pre_import", "pre_delete_vllm-test-0"])
def test_every_destructive_operation_name_stays_rotatable(tmp_path, operation):
    """The name the code writes must match the name rotation recognises."""
    db = tmp_path / "registry.db"
    with _store(db) as store:
        written = _auto_export(store, operation)

    assert tooling_mod._BACKUP_NAME_RE.match(written.name)


# =====================================================================
# F168-18 — a backup never overwrites an earlier one
# =====================================================================

class _FrozenClock(datetime):
    """`datetime` whose now() is one fixed second: every backup collides."""

    @classmethod
    def now(cls, tz=None):
        return datetime(2026, 10, 17, 12, 0, 0, tzinfo=timezone.utc)


def _ids(path: Path) -> list[str]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return [row["runtime_profile_id"] for row in data["instances"]]


class TestBackupNeverOverwrites:

    def test_two_backups_in_one_second_keep_both_states(self, tmp_path, monkeypatch):
        """Same operation, same second, different Registry state: the
        first recovery point survives next to the second."""
        monkeypatch.setattr(tooling_mod, "datetime", _FrozenClock)
        db = tmp_path / "registry.db"
        with _store(db) as store:
            store.add_instance(_inst(0))
            first = _auto_export(store, "pre_import")
            store.add_instance(_inst(1))
            second = _auto_export(store, "pre_import")

        assert first is not None and second is not None
        assert first != second
        assert first.name == "registry_20261017_120000_pre_import.json"
        assert second.name == "registry_20261017_120000_pre_import.2.json"
        assert _names(tmp_path / "backups") == sorted([first.name, second.name])
        assert _ids(first) == ["vllm-test-0"]
        assert _ids(second) == ["vllm-test-0", "vllm-test-1"]
        assert all(tooling_mod._BACKUP_NAME_RE.match(p.name) for p in (first, second))

    def test_an_existing_file_under_the_name_is_left_untouched(
        self, tmp_path, monkeypatch
    ):
        """The name is taken by a file this call did not write (an earlier
        backup or a concurrent writer): it keeps its bytes."""
        monkeypatch.setattr(tooling_mod, "datetime", _FrozenClock)
        db = tmp_path / "registry.db"
        taken = _snapshot(tmp_path / "backups", "20261017_120000", "pre_import")
        taken.write_text('{"earlier": true}', encoding="utf-8")
        with _store(db) as store:
            store.add_instance(_inst(0))
            written = _auto_export(store, "pre_import")

        assert written is not None and written != taken
        assert taken.read_text(encoding="utf-8") == '{"earlier": true}'
        assert _ids(written) == ["vllm-test-0"]

    def test_a_failed_write_leaves_no_reserved_file(self, tmp_path, monkeypatch):
        """Fail-closed callers still get None, and no empty file poses as a
        recovery point."""
        db = tmp_path / "registry.db"

        def boom(*_args, **_kwargs):
            raise OSError("disk full")

        with _store(db) as store:
            monkeypatch.setattr(Path, "write_text", boom)
            assert _auto_export(store, "pre_import") is None
        assert _names(tmp_path / "backups") == []


# =====================================================================
# F168-18 — a bulk import applies completely or changes nothing
# =====================================================================

def _table(db: Path) -> list[tuple]:
    """Every runtime_instances row with its rowid, read on a fresh connection.

    A second connection sees only what was committed, so an uncommitted
    leftover on the writer's connection cannot make this look unchanged.
    """
    conn = sqlite3.connect(db)
    try:
        return conn.execute(
            "SELECT rowid, * FROM runtime_instances ORDER BY rowid"
        ).fetchall()
    finally:
        conn.close()


class _Hooks:
    """Both post-commit hooks of one RegistryTooling, recorded."""

    def __init__(self) -> None:
        self.snapshots: list[str] = []
        self.changes: list = []

    def tooling(self, store: RegistryStore) -> RegistryTooling:
        return RegistryTooling(
            store,
            snapshot_hook=self.snapshots.append,
            reconcile_hook=self.changes.append,
        )


class TestImportIsAllOrNothing:

    def _seeded(self, tmp_path: Path, n: int = 2) -> Path:
        db = tmp_path / "registry.db"
        with _store(db) as store:
            for i in range(n):
                store.add_instance(_inst(i))
        return db

    @pytest.mark.parametrize("clear_first", [True, False])
    def test_duplicate_ids_are_refused_before_any_write(self, tmp_path, clear_first):
        """The batch names vllm-test-7 twice: refused by type, naming it,
        with no backup, no clear and no insert."""
        db = self._seeded(tmp_path)
        before = _table(db)
        hooks = _Hooks()
        with RegistryStore(db) as store:
            with pytest.raises(DuplicateProfileIdError) as caught:
                hooks.tooling(store).import_instances(
                    [_inst(7), _inst(8), _inst(7)], clear_first=clear_first
                )
        assert caught.value.duplicates == ("vllm-test-7",)
        assert "vllm-test-7" in str(caught.value)
        assert _table(db) == before
        assert not (tmp_path / "backups").exists()
        assert hooks.snapshots == [] and hooks.changes == []

    def test_a_failing_insert_rolls_back_the_clear(self, tmp_path, monkeypatch):
        """The third insert fails after the clear and two inserts ran: the
        table is the old one, row for row and rowid for rowid."""
        db = self._seeded(tmp_path, n=3)
        before = _table(db)
        real_add = RegistryStore.add_instance
        calls: list[str] = []

        def failing_add(self, inst, **kwargs):
            calls.append(inst.runtime_profile_id)
            if len(calls) == 3:
                raise sqlite3.OperationalError("disk I/O error (injected)")
            return real_add(self, inst, **kwargs)

        monkeypatch.setattr(RegistryStore, "add_instance", failing_add)
        hooks = _Hooks()
        with RegistryStore(db) as store:
            with pytest.raises(sqlite3.OperationalError, match="injected"):
                hooks.tooling(store).import_instances(
                    [_inst(10), _inst(11), _inst(12), _inst(13)], clear_first=True
                )
            # The writer's own connection holds nothing either.
            assert not store.connection.in_transaction
            assert store.count_instances() == 3
        assert calls == ["vllm-test-10", "vllm-test-11", "vllm-test-12"]
        assert _table(db) == before
        assert hooks.snapshots == [] and hooks.changes == []

    def test_a_primary_key_clash_rolls_back_the_earlier_rows(self, tmp_path):
        """No injection: a non-clearing import whose second row already
        exists fails on the real primary key; the first row goes too."""
        db = self._seeded(tmp_path)
        before = _table(db)
        hooks = _Hooks()
        with RegistryStore(db) as store:
            with pytest.raises(sqlite3.IntegrityError):
                hooks.tooling(store).import_instances(
                    [_inst(5), _inst(0)], clear_first=False
                )
        assert _table(db) == before
        assert hooks.snapshots == [] and hooks.changes == []

    def test_a_clearing_import_refuses_without_its_backup(self, tmp_path, monkeypatch):
        """The real `_auto_export` fails to write: nothing is cleared."""
        db = self._seeded(tmp_path)
        before = _table(db)

        def boom(*_args, **_kwargs):
            raise OSError("disk full")

        hooks = _Hooks()
        with RegistryStore(db) as store:
            tooling = hooks.tooling(store)
            monkeypatch.setattr(Path, "write_text", boom)
            with pytest.raises(ImportBackupError):
                tooling.import_instances([_inst(9)], clear_first=True)
        assert _table(db) == before
        assert hooks.snapshots == [] and hooks.changes == []

    def test_a_non_clearing_import_keeps_the_backup_best_effort(
        self, tmp_path, monkeypatch
    ):
        """It deletes nothing, so a lost snapshot does not block it."""
        db = self._seeded(tmp_path)

        def boom(*_args, **_kwargs):
            raise OSError("disk full")

        with RegistryStore(db) as store:
            tooling = RegistryTooling(store)
            monkeypatch.setattr(Path, "write_text", boom)
            result = tooling.import_instances([_inst(9)], clear_first=False)
        assert result.committed is True
        assert len(_table(db)) == 3

    def test_success_commits_once_and_fires_each_hook_once(self, tmp_path):
        db = self._seeded(tmp_path)
        hooks = _Hooks()
        with RegistryStore(db) as store:
            result = hooks.tooling(store).import_instances(
                [_inst(20), _inst(21)], clear_first=True
            )
            assert not store.connection.in_transaction
        assert result.committed is True
        assert result.cleared == 2
        assert result.profile_ids == ("vllm-test-20", "vllm-test-21")
        with RegistryStore(db) as store:
            assert [i.runtime_profile_id for i in store.list_instances()] == [
                "vllm-test-20", "vllm-test-21",
            ]
        assert hooks.snapshots == ["import_instances"]
        assert len(hooks.changes) == 1
        assert _names(tmp_path / "backups") and all(
            "pre_import" in name for name in _names(tmp_path / "backups")
        )
