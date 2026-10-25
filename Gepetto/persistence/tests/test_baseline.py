"""
Tests for ``Gepetto.persistence.baseline`` + ``load_manifest`` + the
``export-baseline`` CLI.

Covers:
  - load_manifest parses a YAML manifest; missing key -> ManifestParseError
  - export_baseline emits only seedable-public columns of durable-curated
    tables (local + runtime-never-seed stripped, transient tables skipped)
  - schema_version is captured
  - an unclassified column hard-aborts the export
  - the CLI writes the JSON and exits 0; a DB without a manifest exits 1
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
import yaml

from Gepetto.persistence import state_root
from Gepetto.persistence.baseline import export_baseline
from Gepetto.persistence.classification import (
    ClassificationError,
    ClassificationFault,
    ColumnClassification,
    DbClassificationManifest,
    ManifestParseError,
    TableClassification,
    load_manifest,
)
from Gepetto.persistence.cli import cmd_export_baseline
from Gepetto.persistence.db_registry import DbSpec
from Gepetto.persistence.identity import stamp_identity
from Gepetto.persistence.resilience_policy import load_resilience_policy

POLICY = load_resilience_policy().policy
PUBLIC = frozenset({"seedable-public"})


def _make_db(tmp_path: Path, *, role: str = "registry", owner: str = "EC",
             extra_col: bool = False) -> Path:
    """Stamped DB: durable widgets table + transient logs table.

    widgets: id/name (public), secret_local (local), live_state (runtime).
    logs: transient-runtime, skipped on export.
    """
    p = tmp_path / "r.db"
    with closing(sqlite3.connect(str(p))) as conn:
        conn.execute(
            "CREATE TABLE _schema_version "
            "(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL, "
            "description TEXT NOT NULL)"
        )
        conn.execute(
            "INSERT INTO _schema_version VALUES (3, 't', 'd')"
        )
        extra = ", drifted TEXT" if extra_col else ""
        conn.execute(
            f"CREATE TABLE widgets (id INTEGER PRIMARY KEY, name TEXT, "
            f"secret_local TEXT, live_state TEXT{extra})"
        )
        conn.execute(
            "INSERT INTO widgets (id, name, secret_local, live_state) "
            "VALUES (2, 'b', 'local-b', 'OFF')"
        )
        conn.execute(
            "INSERT INTO widgets (id, name, secret_local, live_state) "
            "VALUES (1, 'a', 'local-a', 'RUNNING')"
        )
        conn.execute("CREATE TABLE logs (id INTEGER PRIMARY KEY, msg TEXT)")
        conn.execute("INSERT INTO logs VALUES (1, 'x')")
        conn.commit()
    stamp_identity(p, db_role=role, schema_owner=owner)
    return p


def _manifest(role: str = "registry", owner: str = "EC"
              ) -> DbClassificationManifest:
    return DbClassificationManifest(
        db_role=role,
        schema_owner=owner,
        tables=(
            TableClassification(
                table="widgets",
                table_class="durable-curated",
                columns=(
                    ColumnClassification("id", "seedable-public"),
                    ColumnClassification("name", "seedable-public"),
                    ColumnClassification("secret_local", "seedable-local"),
                    ColumnClassification("live_state", "runtime-never-seed"),
                ),
            ),
            TableClassification(
                table="logs",
                table_class="transient-runtime",
                columns=(
                    ColumnClassification("id", "runtime-never-seed"),
                    ColumnClassification("msg", "runtime-never-seed"),
                ),
            ),
        ),
    )


class TestLoadManifest:
    def test_parses_yaml(self, tmp_path):
        raw = {
            "classification_manifest": {
                "db_role": "registry",
                "schema_owner": "EC",
                "tables": [
                    {
                        "table": "widgets",
                        "table_class": "durable-curated",
                        "columns": [
                            {"column": "id", "column_class": "seedable-public"},
                        ],
                    }
                ],
            }
        }
        p = tmp_path / "m.yaml"
        p.write_text(yaml.safe_dump(raw), encoding="utf-8")
        m = load_manifest(p)
        assert m.db_role == "registry"
        assert m.tables[0].table == "widgets"

    def test_missing_top_key(self, tmp_path):
        p = tmp_path / "m.yaml"
        p.write_text(yaml.safe_dump({"nope": {}}), encoding="utf-8")
        with pytest.raises(ManifestParseError):
            load_manifest(p)


class TestExport:
    def test_only_public_columns(self, tmp_path):
        db = _make_db(tmp_path)
        data = export_baseline(db, _manifest(), POLICY, classes=PUBLIC)
        assert set(data["tables"]) == {"widgets"}  # logs (transient) skipped
        assert data["tables"]["widgets"]["columns"] == ["id", "name"]

    def test_local_and_runtime_stripped(self, tmp_path):
        db = _make_db(tmp_path)
        data = export_baseline(db, _manifest(), POLICY, classes=PUBLIC)
        for row in data["tables"]["widgets"]["rows"]:
            assert "secret_local" not in row
            assert "live_state" not in row

    def test_rows_deterministic_order(self, tmp_path):
        db = _make_db(tmp_path)
        data = export_baseline(db, _manifest(), POLICY, classes=PUBLIC)
        rows = data["tables"]["widgets"]["rows"]
        # Inserted 2 then 1; ORDER BY id,name -> 1 then 2.
        assert rows == [{"id": 1, "name": "a"}, {"id": 2, "name": "b"}]
        # The export reads live state, so a row written after one export --
        # through any writer, not only the validated one -- is in the next.
        with sqlite3.connect(db) as conn:
            conn.execute(
                "INSERT INTO widgets (id, name, secret_local, live_state) "
                "VALUES (3, 'c', 'local-c', 'OFF')"
            )
        again = export_baseline(db, _manifest(), POLICY, classes=PUBLIC)
        assert again["tables"]["widgets"]["rows"][-1] == {"id": 3, "name": "c"}

    def test_schema_version_captured(self, tmp_path):
        db = _make_db(tmp_path)
        data = export_baseline(db, _manifest(), POLICY, classes=PUBLIC)
        assert data["schema_version"] == 3
        assert data["db_role"] == "registry"
        assert data["schema_owner"] == "EC"

    def test_unclassified_column_aborts(self, tmp_path):
        db = _make_db(tmp_path, extra_col=True)  # widgets gets a 'drifted' col
        with pytest.raises(ClassificationError) as exc:
            export_baseline(db, _manifest(), POLICY, classes=PUBLIC)
        assert exc.value.code is ClassificationFault.UNCLASSIFIED_COLUMN

    def test_identity_mismatch_aborts(self, tmp_path):
        db = _make_db(tmp_path, role="governance", owner="MK")
        with pytest.raises(ClassificationError) as exc:
            export_baseline(db, _manifest("registry", "EC"), POLICY, classes=PUBLIC)
        assert exc.value.code is ClassificationFault.IDENTITY_MISMATCH


def _write_manifest_yaml(
    path: Path, curated_class: str = "seedable-public"
) -> Path:
    raw = {
        "classification_manifest": {
            "db_role": "registry",
            "schema_owner": "EC",
            "tables": [
                {
                    "table": "widgets",
                    "table_class": "durable-curated",
                    "columns": [
                        {"column": "id", "column_class": curated_class},
                        {"column": "name", "column_class": curated_class},
                        {"column": "secret_local",
                         "column_class": "seedable-local"},
                        {"column": "live_state",
                         "column_class": "runtime-never-seed"},
                    ],
                },
                {
                    "table": "logs",
                    "table_class": "transient-runtime",
                    "columns": [
                        {"column": "id", "column_class": "runtime-never-seed"},
                        {"column": "msg", "column_class": "runtime-never-seed"},
                    ],
                },
            ],
        }
    }
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    return path


def _write_migrations(mig_dir: Path, versions: tuple[int, ...] = (1, 2, 3)) -> Path:
    """Create NNN_m.sql files so _expected_version matches the DB's version 3.

    discover_migrations parses filenames only; file content is irrelevant.
    """
    mig_dir.mkdir(parents=True, exist_ok=True)
    for v in versions:
        (mig_dir / f"{v:03d}_m.sql").write_text("-- noop\n", encoding="utf-8")
    return mig_dir


def _spec(
    tmp_path: Path, *, with_manifest: bool,
    curated_class: str = "seedable-public",
) -> DbSpec:
    return DbSpec(
        name="reg",
        db_path=_make_db(tmp_path),
        migrations_dir=_write_migrations(tmp_path / "migrations"),
        seeds_dir=None,
        db_role="registry",
        schema_owner="EC",
        manifest_path=(
            _write_manifest_yaml(tmp_path / "manifest.yaml", curated_class)
            if with_manifest else None
        ),
        baseline_path=(tmp_path / "out" / "baseline.json"
                       if with_manifest else None),
    )


# A valid manifest v1 for the F162-10/F162-25 cases (BL-162 AP-2).
_RELEASE_DOC = {
    "schema_version": 1, "tag": "v-test", "commit": "c0ffee" + "0" * 34,
    "source_digest": "sha256:" + "a" * 64, "tree_digest": "sha256:" + "b" * 64,
    "lock_digest": "sha256:" + "c" * 64,
    "python": "3.12", "uv_version": "0.9", "materializer_version": "1",
    "caddy": {"version": "2", "sha256": "d" * 64},
    "venv_digest": "sha256:" + "e" * 64,
    "rehearsal": False, "materialized_at": "2026-10-13T00:00:00Z",
}


class TestCli:
    def test_export_writes_file_and_exits_zero(self, tmp_path, capsys):
        spec = _spec(tmp_path, with_manifest=True)
        rc = cmd_export_baseline(
            argparse.Namespace(db="reg"), {"reg": spec}
        )
        assert rc == 0
        assert spec.baseline_path.exists()
        data = json.loads(spec.baseline_path.read_text(encoding="utf-8"))
        assert set(data["tables"]) == {"widgets"}

    def test_zero_selected_tables_refuses_and_writes_nothing(
        self, tmp_path, capsys
    ):
        # A DB whose curated columns carry no exported class selects no table at
        # all; the generic export must refuse rather than write an empty seed.
        spec = _spec(tmp_path, with_manifest=True,
                     curated_class="seedable-local")
        rc = cmd_export_baseline(
            argparse.Namespace(db="reg"), {"reg": spec}
        )
        assert rc == 1
        assert not spec.baseline_path.exists()
        err = capsys.readouterr().err
        assert "selects zero tables under classes ['seedable-public']" in err
        assert "use the DB-specific export tool" in err

    @pytest.mark.parametrize("state_inside", [True, False])
    @pytest.mark.parametrize("with_release", [True, False])
    def test_a_git_less_root_refuses_regardless_of_state_root(
        self, tmp_path, monkeypatch, capsys, state_inside, with_release
    ):
        """F162-25: not being production grants nothing. A root with no `.git`
        is no provable checkout, wherever its state root lies."""
        root = tmp_path / "plain-root"
        root.mkdir()
        if with_release:
            (root / "release.json").write_text(json.dumps(_RELEASE_DOC), encoding="utf-8")
        monkeypatch.setattr(state_root, "_code_root", lambda: root)
        monkeypatch.setitem(
            state_root._CACHE, None,
            root / "var" / "data" if state_inside else tmp_path / "state",
        )
        spec = _spec(tmp_path, with_manifest=True)
        rc = cmd_export_baseline(argparse.Namespace(db="reg"), {"reg": spec})
        assert rc == 1
        assert not spec.baseline_path.exists()
        err = capsys.readouterr().err
        assert "export-baseline refused: NOT_DEV_CHECKOUT" in err
        assert str(root.resolve()) in err

    @pytest.mark.parametrize("body", [json.dumps(_RELEASE_DOC), "{"])
    def test_a_manifest_beside_a_git_checkout_refuses(
        self, tmp_path, monkeypatch, capsys, body
    ):
        root = tmp_path / "checkout"
        (root / ".git").mkdir(parents=True)
        (root / "release.json").write_text(body, encoding="utf-8")
        monkeypatch.setattr(state_root, "_code_root", lambda: root)
        spec = _spec(tmp_path, with_manifest=True)
        rc = cmd_export_baseline(argparse.Namespace(db="reg"), {"reg": spec})
        assert rc == 1
        assert not spec.baseline_path.exists()
        err = capsys.readouterr().err
        assert "NOT_DEV_CHECKOUT" in err and "release.json" in err
        assert str(root.resolve()) in err

    def test_a_plain_dev_checkout_exports(self, tmp_path, monkeypatch):
        root = tmp_path / "checkout"
        (root / ".git").mkdir(parents=True)
        monkeypatch.setattr(state_root, "_code_root", lambda: root)
        spec = _spec(tmp_path, with_manifest=True)
        rc = cmd_export_baseline(argparse.Namespace(db="reg"), {"reg": spec})
        assert rc == 0
        assert spec.baseline_path.exists()

    def test_no_manifest_exits_one(self, tmp_path):
        spec = _spec(tmp_path, with_manifest=False)
        rc = cmd_export_baseline(
            argparse.Namespace(db="reg"), {"reg": spec}
        )
        assert rc == 1

    def test_min_row_shrink_blocks_and_keeps_seed(self, tmp_path):
        # First export writes a 2-row seed; then the source shrinks to 1 row
        # (< 0.8 x 2). A plain re-export must be blocked and the seed kept.
        spec = _spec(tmp_path, with_manifest=True)
        reg = {"reg": spec}
        assert cmd_export_baseline(argparse.Namespace(db="reg"), reg) == 0
        before = spec.baseline_path.read_text(encoding="utf-8")

        with closing(sqlite3.connect(str(spec.db_path))) as conn:
            conn.execute("DELETE FROM widgets WHERE id = 2")
            conn.commit()

        rc = cmd_export_baseline(argparse.Namespace(db="reg"), reg)
        assert rc == 1
        assert spec.baseline_path.read_text(encoding="utf-8") == before

    def test_force_min_row_shrink_overrides(self, tmp_path):
        spec = _spec(tmp_path, with_manifest=True)
        reg = {"reg": spec}
        assert cmd_export_baseline(argparse.Namespace(db="reg"), reg) == 0

        with closing(sqlite3.connect(str(spec.db_path))) as conn:
            conn.execute("DELETE FROM widgets WHERE id = 2")
            conn.commit()

        rc = cmd_export_baseline(
            argparse.Namespace(db="reg", force_min_row_shrink=True), reg
        )
        assert rc == 0
        data = json.loads(spec.baseline_path.read_text(encoding="utf-8"))
        assert len(data["tables"]["widgets"]["rows"]) == 1


# === BL-149 AP-3: a duplicate mapping key is refused, not resolved ===

def test_load_manifest_refuses_a_duplicate_key(tmp_path):
    """Owner semantics: raise. `load_manifest` has no fallback and wraps nothing.

    Written as raw text on purpose — `yaml.safe_dump` cannot emit a duplicate
    key, so no dict-based fixture can express this bug.
    """
    p = tmp_path / "classification_manifest.yaml"
    p.write_text(
        "classification_manifest:\n"
        "  db_role: owner\n"
        "  schema_owner: persistence\n"
        "  tables:\n"
        "    - table: secrets\n"
        "      table_class: RESTRICTED\n"
        "      table_class: PUBLIC\n"
        "      columns: []\n",
        encoding="utf-8",
    )

    # What the old behaviour did: silently downgrade the classification.
    assert yaml.safe_load(p.read_text(encoding="utf-8"))[
        "classification_manifest"]["tables"][0]["table_class"] == "PUBLIC"

    with pytest.raises(yaml.YAMLError, match="duplicate key 'table_class'"):
        load_manifest(p)


def test_load_manifest_still_reports_a_duplicate_table_entry(tmp_path):
    """The pre-existing list-level guard keeps its own error. Strictness is additive.

    These are different defects: two list entries naming one table (caught by
    `parse_manifest`) versus one mapping declaring a key twice (caught by the
    loader, which is what the entry-level guard could never see).
    """
    p = tmp_path / "classification_manifest.yaml"
    p.write_text(
        "classification_manifest:\n"
        "  db_role: owner\n"
        "  schema_owner: persistence\n"
        "  tables:\n"
        "    - table: t\n"
        "      table_class: PUBLIC\n"
        "      columns: []\n"
        "    - table: t\n"
        "      table_class: PUBLIC\n"
        "      columns: []\n",
        encoding="utf-8",
    )

    with pytest.raises(ManifestParseError, match="duplicate table entry"):
        load_manifest(p)
