"""Schema and version conformity on synthetic stores built from the real migration chains.

Every store is built under ``tmp_path`` by the owner's ``MigrationRunner`` and
stamped by ``identity.stamp_identity``, exactly as the expected side is; the
scratch rebuilds go to a per-test temporary directory (``tempfile.tempdir``).
Each check runs under ``checked``: ``sqlite3.connect`` is admitted only for the
acquisition module's ``mode=ro`` open and for a scratch database, no ``open``
of a database file is admitted, the store's bytes are compared before and
after, and nothing else in the state tree may change except SQLite's own
``-shm`` and an empty ``-wal``.
"""

from __future__ import annotations

import builtins
import dataclasses
import hashlib
import io
import json
import os
import shutil
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path

import pytest

from os_organism.Epoptis.database_reporting import acquisition as acq
from os_organism.Epoptis.database_reporting import conformity as conf
from os_organism.Epoptis.database_reporting import inventory as inv
from os_organism.Epoptis.database_reporting import reference as ref
from os_organism.persistence import db_registry
from os_organism.persistence.identity import stamp_identity
from os_organism.persistence.runner import MigrationRunner

from .test_inventory import (  # noqa: F401 (fixture)
    _SIDECARS,
    _bytes_of,
    _junction,
    _rest,
    _roles,
    lane,
    observed,
)


def _build(path: Path, role: str, version: int | None = None) -> Path:
    """``role``'s store at ``path`` from its real chain, stamped -- what a provisioned store is."""
    for suffix in ("", *_SIDECARS):
        Path(str(path) + suffix).unlink(missing_ok=True)
    spec = db_registry.DEFAULT_DB_REGISTRY[role]
    MigrationRunner(path, spec.migrations_dir).migrate_up(target=version)
    stamp_identity(path, db_role=spec.db_role, schema_owner=spec.schema_owner)
    return path


def _declared(role: str) -> int:
    return db_registry.expected_version(db_registry.DEFAULT_DB_REGISTRY[role])


@pytest.fixture
def scratch(tmp_path, monkeypatch):
    """The scratch rebuilds' temporary directory, per test and checkable."""
    directory = tmp_path / "scratch"
    directory.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(directory))
    return directory


@pytest.fixture
def stores(lane, scratch):  # noqa: F811 (the imported fixture)
    """The lane with every declared store built from its real chain."""
    lane.stores = {role: _build(lane.state / role / db_registry.db_file_name(role), role) for role in _roles()}
    return lane


def checked(instance, role: str, **kwargs) -> conf.StoreConformity:
    """``check_schema`` on a fresh inventory, under the guards (module docstring)."""
    inventory = observed(instance, "lane_1")
    real_connect, real_open = sqlite3.connect, io.open
    target = instance.stores[role]

    def seam_or_scratch(database, *args, **kw):
        caller = sys._getframe(1).f_globals.get("__name__")
        name = os.fspath(database)
        if caller == acq.__name__ and kw.get("uri") and name.endswith("?mode=ro"):
            return real_connect(database, *args, **kw)
        if conf._SCRATCH_PREFIX in name:
            return real_connect(database, *args, **kw)
        raise AssertionError(f"sqlite3.connect({name!r}) from {caller}")

    def guarded_open(file, *args, **kw):
        if isinstance(file, (str, os.PathLike)) and os.fspath(file).lower().endswith(
                inv.DATABASE_SUFFIXES + _SIDECARS):
            raise AssertionError(f"open({file!r})")
        return real_open(file, *args, **kw)

    rest, content = _rest(instance.state), _bytes_of(target)
    with pytest.MonkeyPatch.context() as guard:
        guard.setattr(sqlite3, "connect", seam_or_scratch)
        guard.setattr(builtins, "open", guarded_open)
        guard.setattr(io, "open", guarded_open)
        result = conf.check_store(inventory, role, **kwargs)
    assert _bytes_of(target) == content
    assert _rest(instance.state) == rest
    return result


def _write(path: Path, *statements: str) -> None:
    with closing(sqlite3.connect(path, isolation_level=None)) as connection:
        for statement in statements:
            connection.execute(statement)


def _add_rows(path: Path) -> list[str]:
    """One row in every operational table that takes one with typed placeholder values."""
    changed = []
    with closing(sqlite3.connect(path, isolation_level=None)) as connection:
        tables = [name for (name,) in connection.execute(
            "SELECT name FROM sqlite_schema WHERE type = 'table' AND name NOT LIKE 'sqlite%' "
            "AND substr(name, 1, 1) != '_'")]
        for table in tables:
            needed = [(name, (kind or "").upper()) for name, kind, notnull, default in connection.execute(
                'SELECT name, type, "notnull", dflt_value FROM pragma_table_xinfo(?)', (table,))
                if notnull and default is None]
            values = [1 if "INT" in kind else 1.0 if "REAL" in kind else "x" for _, kind in needed]
            columns = ", ".join(f'"{name}"' for name, _ in needed)
            statement = (f'INSERT INTO "{table}" ({columns}) VALUES ({", ".join("?" * len(needed))})'
                         if needed else f'INSERT INTO "{table}" DEFAULT VALUES')
            try:
                connection.execute(statement, values)
            except sqlite3.Error:
                continue
            changed.append(table)
    return changed


class TestConformity:
    @pytest.mark.parametrize("role", _roles())
    def test_a_store_built_from_its_chain_conforms(self, stores, scratch, role):
        result = checked(stores, role)

        assert (result.conformity, result.unknown, result.differences, result.truncated) == (
            conf.Conformity.CONFORMING, None, (), 0)
        assert result.version is conf.VersionRelation.EQUAL
        assert result.observed_version == result.declared_version == result.compared_to_version == _declared(role)
        assert result.identity == "ok"
        assert 0 < result.fetched_rows <= acq.MAX_RESULT_ROWS and 0 < result.fetched_bytes <= acq.MAX_RESULT_BYTES
        assert list(scratch.iterdir()) == []          # nothing of the rebuild is left

    @pytest.mark.parametrize("role, drift, expected", [
        ("access", "ALTER TABLE sessions ADD COLUMN drift TEXT",
         conf.Difference("table", "sessions", conf.Change.CHANGED, ("columns", "sql", "column:drift"))),
        ("access", "<drop-index>", None),
        ("registry", "<default>", None),
        ("access", "CREATE TRIGGER drift AFTER INSERT ON sessions BEGIN SELECT 1; END",
         conf.Difference("trigger", "drift", conf.Change.EXTRA)),
    ], ids=["extra-column", "missing-index", "changed-default", "extra-trigger"])
    def test_same_version_drift_is_detected(self, stores, role, drift, expected):
        path = stores.stores[role]
        if drift == "<drop-index>":
            with closing(sqlite3.connect(path, isolation_level=None)) as connection:
                (index,) = connection.execute(
                    "SELECT name FROM sqlite_schema WHERE type = 'index' AND sql IS NOT NULL").fetchone()
                connection.execute(f'DROP INDEX "{index}"')
            expected = conf.Difference("index", index, conf.Change.MISSING)
        elif drift == "<default>":
            with closing(sqlite3.connect(path, isolation_level=None)) as connection:
                (table,) = connection.execute(
                    "SELECT name FROM sqlite_schema WHERE type = 'table' AND sql LIKE '%warmup_prompt%'").fetchone()
                connection.execute("PRAGMA writable_schema=ON")
                connection.execute("UPDATE sqlite_schema SET sql = replace(sql, 'DEFAULT ''Hi''', 'DEFAULT ''Ho''') "
                                   "WHERE name = ?", (table,))
            expected = conf.Difference("table", table, conf.Change.CHANGED, ("columns", "sql", "column:warmup_prompt"))
        else:
            _write(path, drift)

        result = checked(stores, role)

        assert result.conformity is conf.Conformity.NONCONFORMING
        assert result.version is conf.VersionRelation.EQUAL
        assert result.differences == (expected,)

    @pytest.mark.parametrize("relation", [conf.VersionRelation.BEHIND, conf.VersionRelation.AHEAD])
    def test_a_version_behind_or_ahead_is_nonconforming(self, stores, relation):
        role, declared = "registry", _declared("registry")
        path = stores.stores[role]
        if relation is conf.VersionRelation.BEHIND:
            _build(path, role, version=declared - 1)
        else:
            _write(path, f"INSERT INTO _schema_version VALUES ({declared + 1}, '2026-11-29T00:00:00Z', 'future')")

        result = checked(stores, role)

        assert (result.conformity, result.version) == (conf.Conformity.NONCONFORMING, relation)
        assert result.declared_version == declared
        if relation is conf.VersionRelation.BEHIND:
            # Clean at its own version: compared with the chain there, nothing else differs.
            assert (result.observed_version, result.compared_to_version, result.differences) == (
                declared - 1, declared - 1, ())
        else:
            assert (result.observed_version, result.compared_to_version) == (declared + 1, declared)
            assert result.differences == (conf.Difference(
                "versions", "_schema_version", conf.Change.CHANGED, (f"extra:{declared + 1}",)),)

    def test_operational_rows_are_neither_read_nor_a_difference(self, stores, monkeypatch):
        changed = _add_rows(stores.stores["access"])
        assert changed, "no operational table took a row"

        assert checked(stores, "access").conformity is conf.Conformity.CONFORMING

        # The schema reader is held to the schema tables: one that strays into rows is refused.
        real = conf._read_schema
        monkeypatch.setattr(conf, "_read_schema",
                            lambda c: (c.execute(f'SELECT * FROM "{changed[0]}"').fetchall(), real(c))[1])
        strayed = checked(stores, "access")
        assert (strayed.conformity, strayed.unknown) == (conf.Conformity.UNKNOWN, conf.UnknownReason.ACQUISITION_FAILED)
        assert strayed.detail.startswith(acq.FailureCode.STATEMENT_REFUSED.value)

    @pytest.mark.parametrize("fault, reason", [
        ("no-chain", conf.UnknownReason.DECLARATION_INVALID),
        ("chain-does-not-build", conf.UnknownReason.EXPECTED_UNBUILDABLE),
        ("changed-after-the-inventory", conf.UnknownReason.DECLARATION_CHANGED),
    ])
    def test_an_invalid_declaration_is_unknown(self, stores, tmp_path, monkeypatch, fault, reason):
        chain = tmp_path / "chain"
        if fault == "chain-does-not-build":
            chain.mkdir()
            (chain / "001_broken.sql").write_text("CREATE TABLE (;\n", encoding="utf-8")
        resolve, build = db_registry._SPEC_SOURCES["access"]

        def redeclare():
            monkeypatch.setitem(db_registry._SPEC_SOURCES, "access",
                                (resolve, lambda path: dataclasses.replace(build(path), migrations_dir=chain)))
            monkeypatch.setattr(db_registry, "_SPEC_CACHE", {})

        if fault != "changed-after-the-inventory":
            redeclare()
        inventory = observed(stores, "lane_1")
        if fault == "changed-after-the-inventory":
            redeclare()

        result = conf.check_store(inventory, "access")

        assert (result.conformity, result.unknown) == (conf.Conformity.UNKNOWN, reason)
        assert result.differences == () and result.observed_version is None

    @pytest.mark.parametrize("bounds", [acq.Bounds(max_result_rows=10), acq.Bounds(max_result_bytes=1024)],
                             ids=["rows", "bytes"])
    def test_a_bound_stops_the_extraction_and_the_answer_is_unknown(self, stores, bounds):
        result = checked(stores, "assessment", bounds=bounds)

        assert (result.conformity, result.unknown) == (conf.Conformity.UNKNOWN, conf.UnknownReason.ACQUISITION_FAILED)
        assert result.detail.startswith(acq.FailureCode.RESULT_TOO_LARGE.value)

    def test_a_subject_that_is_not_present_is_unknown(self, stores):
        stores.stores["governance"].unlink()
        inventory = observed(stores, "lane_1")
        result = conf.check_store(inventory, "governance")
        assert (result.conformity, result.unknown) == (conf.Conformity.UNKNOWN, conf.UnknownReason.NOT_ACQUIRABLE)
        assert conf.check_store(dataclasses.replace(inventory), "access").unknown is conf.UnknownReason.NOT_ACQUIRABLE


# ==========================================================================
# Reference conformity: registry and governance against the own bound artifact
# ==========================================================================

REPO = Path(db_registry.__file__).resolve().parents[2]
#: The owner files the reference reads, copied into the synthetic lane: its own bound tree.
_OWNER_FILES = {
    "governance": ("MK/governance", ("migrations", "seeds/governance_baseline.json",
                                     "classification_manifest.yaml", "authz_manifest.json")),
    "registry": ("EC/registry", ("migrations", "seeds/registry_baseline.json", "classification_manifest.yaml")),
}


def _artifact(instance, role: str) -> Path:
    package, _ = _OWNER_FILES[role]
    return instance.code / "os_organism" / package / "seeds" / f"{role}_baseline.json"


def _baseline(role: str) -> dict:
    return json.loads((REPO / "os_organism" / _OWNER_FILES[role][0] / "seeds" / f"{role}_baseline.json")
                      .read_text(encoding="utf-8"))


def _insert(connection, table: str, row: dict) -> None:
    """``row`` plus a typed placeholder for every other NOT NULL column without a default."""
    values = dict(row)
    for name, kind, notnull, default in connection.execute(
            'SELECT name, type, "notnull", dflt_value FROM pragma_table_xinfo(?)', (table,)):
        if notnull and default is None and name not in values:
            kind = (kind or "").upper()
            values[name] = 1 if "INT" in kind else 1.0 if "REAL" in kind else "x"
    columns = ", ".join(f'"{c}"' for c in values)
    connection.execute(f'INSERT INTO "{table}" ({columns}) VALUES ({", ".join("?" * len(values))})',
                       list(values.values()))


@pytest.fixture
def referenced(stores):
    """``stores`` whose lane carries the owners' reference files and whose stores hold the baseline rows."""
    for role, (package, names) in _OWNER_FILES.items():
        for name in names:
            source, target = REPO / "os_organism" / package / name, stores.code / "os_organism" / package / name
            target.parent.mkdir(parents=True, exist_ok=True)
            (shutil.copytree if source.is_dir() else shutil.copyfile)(source, target)
        baseline = _baseline(role)
        with closing(sqlite3.connect(stores.stores[role], isolation_level=None)) as connection:
            for table, content in baseline["tables"].items():
                for row in content["rows"]:
                    _insert(connection, table, row)
    return stores


def _sql(instance, role: str, *statements: str, parameters=()) -> None:
    with closing(sqlite3.connect(instance.stores[role], isolation_level=None)) as connection:
        for statement in statements:
            connection.execute(statement, parameters)


def _first(role: str, required: bool = False) -> str:
    """A key of the baseline: the required governance client, or any other one."""
    rows = _baseline(role)["tables"]["clients" if role == "governance" else "runtime_instances"]["rows"]
    keys = [r["client_id" if role == "governance" else "runtime_profile_id"] for r in rows]
    authz = json.loads((REPO / "os_organism" / "MK" / "governance" / "authz_manifest.json").read_text(encoding="utf-8"))
    needed = {c for c, r in authz["roles"].items() if r["required"]}
    return next(k for k in keys if (k in needed) is required) if role == "governance" else keys[0]


class TestReference:
    @pytest.mark.parametrize("role, status", [
        ("governance", ref.ReferenceStatus.CONFORMS), ("registry", ref.ReferenceStatus.NOT_DECLARED),
        ("access", ref.ReferenceStatus.NOT_DECLARED), ("assessment", ref.ReferenceStatus.NOT_DECLARED),
    ])
    def test_a_store_holding_its_reference_conforms(self, referenced, role, status):
        result = checked(referenced, role)

        assert result.conformity is conf.Conformity.CONFORMING          # the schema part is unchanged
        part = result.reference
        assert (part.status, part.unknown, part.missing_keys, part.extra_keys, part.changed) == (
            status, None, (), (), ())
        if role in _OWNER_FILES:
            artifact = _artifact(referenced, role)
            assert part.artifact == artifact.relative_to(referenced.code).as_posix()
            assert part.artifact_sha256 == "sha256:" + hashlib.sha256(artifact.read_bytes()).hexdigest()
        else:
            assert (part.table, part.artifact) == (None, None)
        if role == "governance":
            assert part.declarations == (ref.C2_DECLARATION,)
            assert part.binding_keys == (_first("governance", required=True),)
            assert part.binding_fields == ("governance_authorized", "registry_authorized", "worker_authorized")
        else:
            assert (part.declarations, part.binding_keys) == ((), ())

    def test_missing_extra_and_changed_keys_are_reported_by_key_and_field(self, referenced):
        rows = _baseline("registry")["tables"]["runtime_instances"]["rows"]
        gone, edited = rows[0]["runtime_profile_id"], rows[1]["runtime_profile_id"]
        _sql(referenced, "registry", "DELETE FROM runtime_instances WHERE runtime_profile_id = ?", parameters=(gone,))
        _sql(referenced, "registry", "UPDATE runtime_instances SET model_id = 'other', notes = 'n' "
             "WHERE runtime_profile_id = ?", parameters=(edited,))
        with closing(sqlite3.connect(referenced.stores["registry"], isolation_level=None)) as connection:
            _insert(connection, "runtime_instances", dict(rows[2], runtime_profile_id="extra-profile"))

        part = checked(referenced, "registry").reference

        assert part.status is ref.ReferenceStatus.NOT_DECLARED
        assert (part.missing_keys, part.extra_keys) == ((gone,), ("extra-profile",))
        assert part.changed == (ref.ChangedKey(edited, ("model_id", "notes"), binding=False),)
        assert part.binding_differences == ()

    @pytest.mark.parametrize("role, statements", [
        ("registry", ("UPDATE runtime_instances SET runtime_status = 'down', port = 9, last_updated = 'now', "
                      "endpoint = 'elsewhere'",
                      "INSERT INTO runtime_desired_state (runtime_id, desired, updated_at) VALUES ('r', 'stopped', 'now')")),
        ("governance", ("UPDATE clients SET grants = '{}', max_lines = 7, updated_at = 'now', workspace_root = 'D:/x'",
                        "INSERT INTO client_bindings (client_id, binding_kind, binding_value, status) "
                        "SELECT client_id, 'ip_allowlist', '10.0.0.1', 'active' FROM clients LIMIT 1")),
    ])
    def test_an_excluded_column_or_another_table_is_no_difference(self, referenced, role, statements):
        _sql(referenced, role, *statements)

        part = checked(referenced, role).reference

        assert (part.missing_keys, part.extra_keys, part.changed, part.binding_differences) == ((), (), (), ())
        assert part.status in (ref.ReferenceStatus.CONFORMS, ref.ReferenceStatus.NOT_DECLARED)

    @pytest.mark.parametrize("change, status, differences, changed", [
        ("informational-client", ref.ReferenceStatus.CONFORMS, (), "display_name"),
        ("binding-field", ref.ReferenceStatus.DRIFT, ("<required>.worker_authorized",), "worker_authorized"),
        ("binding-key-missing", ref.ReferenceStatus.DRIFT, ("<required>: missing",), None),
        ("informational-field-of-binding-key", ref.ReferenceStatus.CONFORMS, (), "description"),
    ])
    def test_only_the_declared_subset_is_binding(self, referenced, change, status, differences, changed):
        required, other = _first("governance", required=True), _first("governance")
        statement, key = {
            "informational-client": ("UPDATE clients SET display_name = 'renamed' WHERE client_id = ?", other),
            "binding-field": ("UPDATE clients SET worker_authorized = 1 - worker_authorized WHERE client_id = ?",
                              required),
            "binding-key-missing": ("DELETE FROM clients WHERE client_id = ?", required),
            "informational-field-of-binding-key": ("UPDATE clients SET description = 'd' WHERE client_id = ?",
                                                   required),
        }[change]
        _sql(referenced, "governance", statement, parameters=(key,))

        part = checked(referenced, "governance").reference

        assert part.status is status
        assert part.binding_differences == tuple(d.replace("<required>", required) for d in differences)
        if changed is None:
            assert (part.missing_keys, part.changed) == ((required,), ())
        else:
            assert part.changed == (ref.ChangedKey(key, (changed,), binding=status is ref.ReferenceStatus.DRIFT),)

    @pytest.mark.parametrize("role, fault, reason", [
        ("registry", "artifact-missing", ref.ReferenceUnknown.ARTIFACT_INVALID),
        ("registry", "artifact-outside-own-tree", ref.ReferenceUnknown.ARTIFACT_NOT_OWN),
        ("governance", "artifact-not-json", ref.ReferenceUnknown.ARTIFACT_INVALID),
        ("governance", "authz-manifest-invalid", ref.ReferenceUnknown.AUTHZ_MANIFEST_INVALID),
        ("governance", "baseline-disagrees-with-authz", ref.ReferenceUnknown.EVIDENCE_DISAGREES),
    ])
    def test_missing_or_invalid_reference_evidence_is_unknown(self, referenced, role, fault, reason):
        artifact = _artifact(referenced, role)
        if fault == "artifact-missing":
            artifact.unlink()
        elif fault == "artifact-outside-own-tree":         # the seeds directory reached through a junction
            shutil.rmtree(artifact.parent)
            _junction(artifact.parent, REPO / "os_organism" / _OWNER_FILES[role][0] / "seeds")
        elif fault == "artifact-not-json":
            artifact.write_text("{not json", encoding="utf-8")
        elif fault == "authz-manifest-invalid":
            (artifact.parents[1] / "authz_manifest.json").write_text('{"version": 1}', encoding="utf-8")
        else:
            data = json.loads(artifact.read_text(encoding="utf-8"))
            required = _first("governance", required=True)
            for row in data["tables"]["clients"]["rows"]:
                if row["client_id"] == required:
                    row["worker_authorized"] = 1 - row["worker_authorized"]
            artifact.write_text(json.dumps(data), encoding="utf-8")

        result = checked(referenced, role)

        assert (result.reference.status, result.reference.unknown) == (ref.ReferenceStatus.UNKNOWN, reason)
        assert result.reference.changed == () and result.reference.binding_differences == ()
        assert result.conformity is conf.Conformity.CONFORMING          # the schema part stands on its own

    def test_a_store_lacking_a_projected_column_is_unknown(self, referenced):
        _sql(referenced, "registry", "ALTER TABLE runtime_instances DROP COLUMN notes")

        result = checked(referenced, "registry")

        assert (result.reference.status, result.reference.unknown) == (
            ref.ReferenceStatus.UNKNOWN, ref.ReferenceUnknown.STORE_LACKS_PROJECTION)
        assert result.reference.changed == ()
        assert result.conformity is conf.Conformity.NONCONFORMING

    def test_a_store_beyond_the_bounds_is_unknown_never_partial(self, referenced):
        template = _baseline("registry")["tables"]["runtime_instances"]["rows"][0]
        with closing(sqlite3.connect(referenced.stores["registry"], isolation_level=None)) as connection:
            connection.execute("BEGIN")
            for n in range(acq.MAX_RESULT_ROWS):
                _insert(connection, "runtime_instances", dict(template, runtime_profile_id=f"bulk-{n:04d}"))
            connection.execute("COMMIT")

        result = checked(referenced, "registry")

        assert (result.conformity, result.extraction_truncated) == (conf.Conformity.UNKNOWN, True)
        assert (result.reference.status, result.reference.unknown) == (
            ref.ReferenceStatus.UNKNOWN, ref.ReferenceUnknown.NOT_OBSERVED)
        assert result.reference.extra_keys == () and result.differences == ()

    @pytest.mark.parametrize("statement", [
        'SELECT "runtime_status" FROM runtime_instances',      # an excluded column of the projected table
        "SELECT * FROM runtime_instances",
        "SELECT * FROM runtime_desired_state",                  # another table
    ], ids=["excluded-column", "star", "other-table"])
    def test_the_reader_cannot_select_beyond_the_projection(self, referenced, monkeypatch, statement):
        real = ref.read
        monkeypatch.setattr(ref, "read", lambda c, p, o: (c.execute(statement).fetchall(), real(c, p, o))[1])

        result = checked(referenced, "registry")

        assert (result.conformity, result.unknown) == (conf.Conformity.UNKNOWN, conf.UnknownReason.ACQUISITION_FAILED)
        assert result.detail.startswith(acq.FailureCode.STATEMENT_REFUSED.value)
        assert result.reference.status is ref.ReferenceStatus.UNKNOWN
