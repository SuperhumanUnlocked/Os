"""
Unit tests for S0 Registry CLI (cli.py).

Tests exercise cli.main() directly with argv lists — no subprocess needed.

Categories:
  1. List / Show
  2. Add-instance
  3. Update-instance
  4. Delete-instance (auto pre-backup)
  5. Export / Import (auto pre-backup on import)
  6. Edge cases
  7. Live-store guard and open refusals
  8. generate (release command exit code)
"""
from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pytest

from os_organism.EC.registry.cli import (
    _format_list,
    _format_show,
    main,
)
from os_organism.EC.registry.models import RuntimeInstance
from os_organism.EC.registry.store import RegistryStore
from os_organism.EC.registry.test_support import apply_registry_migrations
from os_organism.MK.governance.testing import scratch_governance_beside
from os_organism.persistence import state_root

# =====================================================================
# Fixtures + helpers
# =====================================================================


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


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "test_cli.db"


@pytest.fixture
def store(db_path):
    apply_registry_migrations(db_path)
    s = RegistryStore(db_path)
    yield s
    s.close()


def _now():
    return datetime.now(timezone.utc).isoformat()


def _make_instance(
    runtime_profile_id="vllm-qwen32b-fp4",
    model_id="nvidia/Qwen3-32B-FP4",
    runtime="vllm",
    device="spark",
    endpoint="http://127.0.0.1:8001",
    model_display_name="Qwen3-32B-FP4",
    client_id="internal_2",
    **kw,
) -> RuntimeInstance:
    ts = _now()
    return RuntimeInstance(
        runtime_profile_id=runtime_profile_id,
        model_id=model_id,
        runtime=runtime,
        device=device,
        last_updated=ts,
        registered_at=ts,
        endpoint=endpoint,
        model_display_name=model_display_name,
        client_id=client_id,
        **kw,
    )


def _seed_two_instances(store):
    """Seed one heavy + one ollama instance for list/show tests."""
    store.add_instance(_make_instance(
        runtime_profile_id="vllm-qwen32b-fp4",
        model_id="nvidia/Qwen3-32B-FP4",
        runtime="vllm",
        port=8001,
        worker_capable=True,
        worker_status="recommended",
    ))
    store.add_instance(_make_instance(
        runtime_profile_id="ollama-qwen2.5",
        model_id="qwen2.5:32b",
        runtime="ollama",
        endpoint=None,
        model_display_name="Qwen 2.5 32B",
    ))


# =====================================================================
# 1. List / Show
# =====================================================================

class TestListShow:

    @pytest.mark.tier_b
    def test_list_shows_client_id(self, store, capsys):
        assert "Instances: 0" in _format_list(store)
        _seed_two_instances(store)
        rc = main(["--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)), "list"])
        assert rc == 0
        out = capsys.readouterr().out
        assert "Instances: 2" in out
        # Grouped by model, one row per profile: runtime, device, client, worker/chat tag.
        for token in ("nvidia/Qwen3-32B-FP4", "qwen2.5:32b", "vllm", "ollama", "spark",
                      "internal_2", "worker", "chat"):
            assert token in out

    @pytest.mark.tier_b
    def test_show_known_profile(self, store, capsys):
        _seed_two_instances(store)
        out = _format_show(store, "vllm-qwen32b-fp4")
        assert "Instance: vllm-qwen32b-fp4" in out
        assert "Qwen3-32B-FP4" in out  # model_display_name
        assert "vllm" in out
        assert "internal_2" in out
        for section in ("Identity & Provider", "State", "Container", "Capabilities",
                        "KV-cache & Context", "Worker Governance", "Runtime extras",
                        "Sedcard", "Warmup", "Provenance"):
            assert f"-- {section} --" in out
        rc = main(["--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)), "show", "vllm-qwen32b-fp4"])
        assert rc == 0
        assert "vllm-qwen32b-fp4" in capsys.readouterr().out

    def test_show_unknown_profile(self, store):
        out = _format_show(store, "nonexistent")
        assert "not found" in out

    @pytest.mark.tier_b
    def test_show_renders_all_sections(self, store):
        """show output must include the 10 declared sections."""
        _seed_two_instances(store)
        out = _format_show(store, "vllm-qwen32b-fp4")
        assert "-- Identity & Provider --" in out
        assert "-- State --" in out
        assert "-- Container --" in out
        assert "-- Capabilities --" in out
        assert "-- KV-cache & Context --" in out
        assert "-- Worker Governance --" in out
        assert "-- Runtime extras --" in out
        assert "-- Sedcard --" in out
        assert "-- Warmup --" in out
        assert "-- Provenance --" in out

    @pytest.mark.tier_b
    def test_show_renders_every_provisionable_column(self, store):
        """A column a release can refuse over must be readable in `show`.

        The five `PROVISIONABLE_FIELDS` are the per-host decisions nobody can
        know before a host exists. When one is NULL the generator refuses the
        row and names the column, and the reconciler reports
        PROVISIONING_REQUIRED / PROFILE_COMPLETION_REQUIRED against it. An
        operator sent to fix a named column therefore has to be able to SEE it
        here -- `kv_cache_budget_default` was rendered nowhere, so the one
        command for inspecting a row could not answer the one question the
        refusal had just asked.

        Asserted by VALUE rather than by label: the labels are prose and may be
        reworded, while "the operator can read this column" is the property.
        Imported from the owning module so a sixth provisionable field fails
        here instead of being quietly unreadable.
        """
        from os_organism.EC.profiles.contracts import PROVISIONABLE_FIELDS

        marker = {
            "port": 8123,
            "kv_cache_budget_default": 0.77,
            "container_name": "os-organism-show-probe",
            "start_script": "os-organism-show-probe_start.sh",
            "stop_script": "vllm_stop.sh",
        }
        assert set(marker) == set(PROVISIONABLE_FIELDS), (
            "PROVISIONABLE_FIELDS moved; this test must move with it"
        )
        store.add_instance(_make_instance(
            runtime_profile_id="vllm-show-probe", **marker,
        ))
        out = _format_show(store, "vllm-show-probe")
        for field, value in sorted(marker.items()):
            assert str(value) in out, f"`show` does not render {field}"


# =====================================================================
# 2. Add-instance
# =====================================================================

class TestAddInstance:

    def test_add_minimal(self, store):
        rc = main([
            "--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)),
            "add-instance", "vllm-test", "model/x", "vllm",
            "--client-id", "internal_2",
        ])
        assert rc == 0
        assert store.count_instances() == 1
        inst = store.get_instance("vllm-test")
        assert inst.runtime == "vllm"
        assert inst.device == "spark"  # default

    @pytest.mark.parametrize("profile_id, extra, expected", [
        ("vllm-prov", ["--endpoint", "http://127.0.0.1:8001", "--port", "8001"],
         {"client_id": "internal_2", "endpoint": "http://127.0.0.1:8001", "port": 8001}),
        ("vllm-sed", ["--display-name", "Qwen3-32B-FP4", "--family", "Qwen3", "--params", "32B",
                      "--quantization", "modelopt_nvfp4"],
         {"model_display_name": "Qwen3-32B-FP4", "model_family": "Qwen3", "parameter_count": "32B",
           "quantization": "modelopt_nvfp4"}),
        ("vllm-cap", ["--worker-capable", "--tool-parser", "hermes", "--reasoning-parser", "qwen3"],
         {"worker_capable": True, "tool_parser": "hermes", "reasoning_parser": "qwen3"}),
        ("vllm-p16", ["--device", "proart"], {"device": "proart"}),
        ("vllm-prov2", [], {"created_via": "admin_bootstrap"}),
        ("vllm-fix", ["--created-via", "admin_hotfix", "--created-by", "mirko"],
         {"created_via": "admin_hotfix", "created_by": "mirko"}),
    ])
    def test_add_writes_what_the_flags_state(self, store, profile_id, extra, expected):
        rc = main([
            "--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)),
            "add-instance", profile_id, "model/x", "vllm",
            "--client-id", "internal_2", *extra,
        ])
        assert rc == 0
        inst = store.get_instance(profile_id)
        for field, value in expected.items():
            assert getattr(inst, field) == value, field

    def test_add_duplicate_returns_error(self, store):
        main([
            "--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)),
            "add-instance", "vllm-dup", "model/x", "vllm",
            "--client-id", "internal_2",
        ])
        rc = main([
            "--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)),
            "add-instance", "vllm-dup", "model/x", "vllm",
            "--client-id", "internal_2",
        ])
        assert rc == 1

    def test_add_with_invalid_tool_parser_returns_error(self, store):
        """tool_parser is enum-checked by Pydantic -> rc=1 (validation)."""
        rc = main([
            "--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)),
            "add-instance", "vllm-bad", "model/x", "vllm",
            "--client-id", "internal_2",
            "--tool-parser", "totally_invalid_parser",
        ])
        assert rc == 1

    def test_add_without_client_id_fails(self, store, capsys):
        """Negative test: --client-id is required (Migration 005, Phase 5).

        argparse rejects the call with SystemExit(2) before the subcommand
        runs, so the operator gets a usage error rather than an opaque
        SQLite IntegrityError.
        """
        with pytest.raises(SystemExit) as exc_info:
            main([
                "--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)),
                "add-instance", "vllm-noclient", "model/x", "vllm",
            ])
        assert exc_info.value.code == 2
        captured = capsys.readouterr()
        assert "--client-id" in captured.err


# =====================================================================
# 3. Update-instance
# =====================================================================

class TestUpdateInstance:

    @pytest.mark.parametrize("seed, args, expected", [
        ({}, ["--endpoint", "http://newhost:9001"], {"endpoint": "http://newhost:9001"}),
        ({}, ["--port", "9001", "--kv-cache-budget-default", "0.90"],
         {"port": 9001, "kv_cache_budget_default": 0.90}),
        # The default is a frozen launch value written by the operator, never
        # derived from the ui_max ceiling, which stays untouched.
        ({"kv_cache_budget_ui_max": 0.95}, ["--kv-cache-budget-default", "0.80"],
         {"kv_cache_budget_default": 0.80, "kv_cache_budget_ui_max": 0.95}),
        ({"context_max_technical": 32768, "context_ui_max": 32768},
         ["--worker-status", "recommended", "--default-max-tokens", "2048",
          "--default-temperature", "0.7", "--worker-context-limit", "16000"],
         {"worker_status": "recommended", "default_max_tokens": 2048, "default_temperature": 0.7,
           "worker_context_limit": 16000}),
        ({}, ["--kv-cache-budget-max-technical", "0.95", "--kv-cache-budget-ui-max", "0.85",
               "--kv-cache-dtype", "fp8_e5m2"],
         {"kv_cache_budget_max_technical": 0.95, "kv_cache_budget_ui_max": 0.85,
           "kv_cache_dtype": "fp8_e5m2"}),
        ({}, ["--worker-capable", "true"], {"worker_capable": True}),
    ])
    def test_update_writes_what_the_flags_state(self, store, seed, args, expected):
        store.add_instance(_make_instance(runtime_profile_id="u1", **seed))
        rc = main(["--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)), "update-instance", "u1", *args])
        assert rc == 0
        got = store.get_instance("u1")
        for field, value in expected.items():
            assert getattr(got, field) == value, field

    def test_update_no_fields_returns_error(self, store):
        store.add_instance(_make_instance(runtime_profile_id="u6"))
        rc = main([
            "--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)),
            "update-instance", "u6",
        ])
        assert rc == 1

    def test_update_unknown_profile_returns_error(self, store):
        rc = main([
            "--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)),
            "update-instance", "does-not-exist",
            "--port", "9001",
        ])
        assert rc == 1

    def test_update_violating_invariant_returns_error(self, store):
        """worker_context_limit > context_ui_max must fail Pydantic."""
        store.add_instance(_make_instance(
            runtime_profile_id="u7",
            context_max_technical=32768,
            context_ui_max=8000,
        ))
        rc = main([
            "--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)),
            "update-instance", "u7",
            "--worker-context-limit", "12000",  # > context_ui_max=8000
        ])
        assert rc == 1


# =====================================================================
# 4. Delete-instance (auto pre-backup)
# =====================================================================

class TestDeleteInstance:

    def test_delete_unknown_returns_error(self, store):
        rc = main(["--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)), "delete-instance", "nope"])
        assert rc == 1

    def test_delete_writes_pre_backup(self, store, tmp_path):
        """Auto-backup must fire before delete, beside the DB in use."""
        backup_dir = tmp_path / "backups"

        store.add_instance(_make_instance(runtime_profile_id="d2"))
        rc = main(["--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)), "delete-instance", "d2"])
        assert rc == 0
        assert store.get_instance("d2") is None

        backups = list(backup_dir.glob("*.json"))
        assert len(backups) >= 1
        assert any("pre_delete_d2" in b.name for b in backups)


# =====================================================================
# 5. Export / Import
# =====================================================================

class TestExportImport:

    @pytest.mark.parametrize("rows, to_file", [(1, False), (1, True), (0, True)])
    def test_export(self, store, tmp_path, capsys, rows, to_file):
        if rows:
            store.add_instance(_make_instance(runtime_profile_id="e1"))
        out_file = tmp_path / "export.json"
        rc = main(["--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)), "export", *(["--output", str(out_file)] if to_file else [])])
        assert rc == 0
        data = json.loads(out_file.read_text(encoding="utf-8") if to_file else capsys.readouterr().out)
        assert data["count"] == rows
        assert [i["runtime_profile_id"] for i in data["instances"]] == ["e1"][:rows]

    def test_import_roundtrip(self, store, tmp_path):
        """Export from one DB, import into a fresh DB, counts match."""
        store.add_instance(_make_instance(runtime_profile_id="r1"))
        store.add_instance(_make_instance(
            runtime_profile_id="r2",
            model_id="other/m",
            endpoint="http://127.0.0.1:8002",
        ))
        export_file = tmp_path / "roundtrip.json"
        main([
            "--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)),
            "export", "--output", str(export_file),
        ])

        new_db = tmp_path / "imported.db"
        apply_registry_migrations(new_db)
        rc = main([
            "--db", str(new_db), "--governance-db", str(scratch_governance_beside(new_db)),
            "import", "--source", str(export_file),
        ])
        assert rc == 0
        s = RegistryStore(new_db)
        try:
            assert s.count_instances() == 2
            assert s.get_instance("r1") is not None
            assert s.get_instance("r2") is not None
        finally:
            s.close()

    def test_import_clears_existing(self, store, tmp_path):
        """Import with default clear_first=True replaces existing rows."""
        store.add_instance(_make_instance(runtime_profile_id="old1"))
        store.add_instance(_make_instance(runtime_profile_id="old2"))
        assert store.count_instances() == 2

        other_db = tmp_path / "source.db"
        apply_registry_migrations(other_db)
        s2 = RegistryStore(other_db)
        try:
            s2.add_instance(_make_instance(runtime_profile_id="new1"))
        finally:
            s2.close()
        export_file = tmp_path / "new.json"
        main(["--db", str(other_db), "--governance-db", str(scratch_governance_beside(other_db)), "export", "--output", str(export_file)])

        rc = main([
            "--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)),
            "import", "--source", str(export_file),
        ])
        assert rc == 0
        assert store.count_instances() == 1
        assert store.get_instance("new1") is not None
        assert store.get_instance("old1") is None

    def test_import_writes_pre_backup(self, store, tmp_path):
        """Auto pre-backup must fire before destructive import."""
        backup_dir = tmp_path / "backups"

        store.add_instance(_make_instance(runtime_profile_id="b1"))
        export_file = tmp_path / "exp.json"
        main([
            "--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)),
            "export", "--output", str(export_file),
        ])

        main([
            "--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)),
            "import", "--source", str(export_file),
        ])

        backups = list(backup_dir.glob("*.json"))
        assert any("pre_import" in b.name for b in backups)

    def test_import_refuses_duplicate_ids_and_changes_nothing(
        self, store, tmp_path, capsys
    ):
        """F168-18: a snapshot naming one profile twice exits 1, names the
        id, and leaves the table and the backup directory as they were."""
        store.add_instance(_make_instance(runtime_profile_id="keep1"))
        store.add_instance(_make_instance(
            runtime_profile_id="dup1", endpoint="http://127.0.0.1:8002",
        ))
        export_file = tmp_path / "dup.json"
        main([
            "--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)),
            "export", "--output", str(export_file),
        ])
        data = json.loads(export_file.read_text(encoding="utf-8"))
        data["instances"].append(dict(data["instances"][0]))
        export_file.write_text(json.dumps(data), encoding="utf-8")
        before = [i.runtime_profile_id for i in store.list_instances()]
        capsys.readouterr()

        rc = main([
            "--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)),
            "import", "--source", str(export_file),
        ])
        assert rc == 1
        err = capsys.readouterr().err
        assert "duplicate runtime_profile_id" in err and "'dup1'" in err
        assert [i.runtime_profile_id for i in store.list_instances()] == before
        assert not list((tmp_path / "backups").glob("*pre_import*"))

    def test_import_missing_source_returns_error(self, store, tmp_path):
        rc = main([
            "--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)),
            "import", "--source", str(tmp_path / "nope.json"),
        ])
        assert rc == 1


# =====================================================================
# 6. Edge cases
# =====================================================================

class TestEdgeCases:

    def test_export_then_import_preserves_all_fields(self, store, tmp_path):
        """Round-trip preserves the new schema fields (sedcard, worker flags)."""
        rich_inst = _make_instance(
            runtime_profile_id="rich1",
            model_family="Qwen3",
            parameter_count="32B",
            quantization="modelopt_nvfp4",
            worker_capable=True,
            tool_parser="hermes",
            reasoning_parser="qwen3",
            worker_status="recommended",
            default_max_tokens=2048,
            default_temperature=0.7,
            context_max_technical=32768,
            context_ui_max=32768,
            kv_cache_budget_max_technical=0.95,
            kv_cache_budget_ui_max=0.85,
            kv_cache_dtype="fp8_e5m2",
            cli_flags='{"runtime": {"foo": "bar"}}',
            quirks='{"baz": 1}',
        )
        store.add_instance(rich_inst)

        export_file = tmp_path / "rich.json"
        main([
            "--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)),
            "export", "--output", str(export_file),
        ])

        new_db = tmp_path / "rich_target.db"
        apply_registry_migrations(new_db)
        main([
            "--db", str(new_db), "--governance-db", str(scratch_governance_beside(new_db)),
            "import", "--source", str(export_file),
        ])
        s = RegistryStore(new_db)
        try:
            got = s.get_instance("rich1")
            assert got.model_family == "Qwen3"
            assert got.worker_capable is True
            assert got.tool_parser == "hermes"
            assert got.reasoning_parser == "qwen3"
            assert got.kv_cache_dtype == "fp8_e5m2"
            assert got.cli_flags_dict == {"runtime": {"foo": "bar"}}
            assert got.quirks_dict == {"baz": 1}
        finally:
            s.close()


# =====================================================================
# 7. Live-store guard (BL-162 F162-23)
# =====================================================================

class TestLiveStoreGuard:
    """The package conftest seeds the ambient state root to empty scratch, so
    a write that forgets `--governance-db` fails on scratch -- it never reaches
    the operator's governance store."""

    def test_a_write_without_a_governance_db_fails_on_scratch(self, store, capsys):
        from os_organism.persistence.db_registry import DEFAULT_DB_REGISTRY

        root = state_root.resolve_state_root()
        for role in ("governance", "access"):
            path = DEFAULT_DB_REGISTRY[role].db_path
            assert path.parent.parent == root
            assert not path.exists()
        rc = main([
            "--db", str(store.db_path),
            "add-instance", "vllm-unguarded", "model/x", "vllm",
            "--client-id", "internal_2",
        ])
        err = capsys.readouterr().err
        assert rc != 0
        assert "MK governance DB not found" in err
        assert str(root) in err
        assert store.count_instances() == 0
        assert scratch_governance_beside(store.db_path) == store.db_path.parent / "governance" / "governance.db"


class TestOpenRefusals:
    """A refused store open is one typed stderr line and exit 1, never a
    traceback, and nothing is created or written."""

    def _tree(self, root):
        return sorted((p.relative_to(root).as_posix(), p.read_bytes() if p.is_file() else None)
                      for p in root.rglob("*"))

    def test_a_missing_registry_is_refused_typed(self, tmp_path, capsys):
        target = tmp_path / "absent" / "registry.db"
        assert main(["--db", str(target), "list"]) == 1
        err = capsys.readouterr().err
        assert err.startswith(f"list | REFUSED | REGISTRY_MISSING | {target} ")
        assert "Traceback" not in err
        assert not target.parent.exists()

    def test_a_marked_registry_is_refused_to_dev_code(self, tmp_path, capsys):
        state = tmp_path / "prod-state"
        db = state / "registry" / "registry.db"
        apply_registry_migrations(db)
        (state / state_root.PRODUCTIVE_MARKER_NAME).write_text(json.dumps(
            {"kind": "gepetto.productive-state-root", "schema_version": 1}), encoding="utf-8")
        before = self._tree(state)
        assert main(["--db", str(db), "show", "vllm-x"]) == 1
        err = capsys.readouterr().err
        assert err.startswith(f"show | REFUSED | NOT_PRODUCTION_ROOT | {db} ")
        assert "this code is not the active production release" in err
        assert "Traceback" not in err
        assert self._tree(state) == before

    def test_an_absent_admitted_store_maps_to_store_missing(self, tmp_path, monkeypatch, capsys):
        from os_organism.EC.registry import cli as cli_mod

        absent = tmp_path / "governance.db"

        def missing(_args):
            raise state_root.MarkedStoreMissing(absent, None, "absent")

        monkeypatch.setattr(cli_mod, "cmd_list", missing)
        assert main(["--db", str(tmp_path / "r.db"), "list"]) == 1
        assert capsys.readouterr().err == f"list | REFUSED | STORE_MISSING | {absent} absent\n"


# =====================================================================
# 8. generate (release command exit code)
# =====================================================================

class TestGenerate:
    """`generate` is how an operator builds a client release by hand. A
    refused profile, or a Spec the Device Agent rejects, must make it exit
    non-zero and say which: a zero exit is read as "the release is good"."""

    @pytest.mark.parametrize("case", ["profile_refused", "spec_rejected"])
    def test_a_refused_profile_or_a_rejected_spec_fails_the_command(self, store, tmp_path, monkeypatch,
                                                                     capsys, case):
        from os_organism.EC.registry import generator
        from os_organism.EC.registry.generator.core import SpecVerification
        from os_organism.EC.registry.tests.test_generator_vllm import _row

        store.add_instance(_row())
        if case == "profile_refused":
            # The operator's KV budget default is still NULL: the generator
            # refuses this profile by name while the other one generates.
            store.add_instance(_row(runtime_profile_id="vllm-second", container_name="vllm_second",
                                    kv_cache_budget_default=None))
        else:
            monkeypatch.setattr(generator, "verify_specs", lambda out_dir: [SpecVerification(
                filename="vllm-qwen32b-fp4.yaml", profile_id="vllm-qwen32b-fp4", valid=False,
                error="resolver rejected: probe")])
        rc = main(["--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)), "generate", "--client", "internal_2", "--out", str(tmp_path / "release")])
        captured = capsys.readouterr()
        assert rc != 0
        if case == "profile_refused":
            assert "REFUSED (1 profile(s)):" in captured.out
            assert "vllm-second" in captured.out
        else:
            assert "FAIL vllm-qwen32b-fp4.yaml: resolver rejected: probe" in captured.err
