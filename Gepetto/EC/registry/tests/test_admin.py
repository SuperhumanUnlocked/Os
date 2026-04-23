# ---
# Header_Standard: "V1.4"
# Title: "S0 Admin CLI Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry"
# FilePath: "Gepetto/EC/registry/tests/test_admin.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Unit tests for admin CLI: list, show, add, export, import, generate-specs."
# DocID: "d4e5f6a7b8c9012345678901234def04"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry"]
# DependsOn: ["pip:pytest@8.0.0", "pip:pyyaml@6.0"]
# ---
"""
Unit tests for S0 Admin CLI.

Categories:
  1. Export / Import (~15)
  2. List / Show (~8)
  3. Add-model / Add-instance (~12)
  4. Generate-specs CLI (~8)
  5. Auto-export mechanism (~6)
  6. Edge cases (~5)

Tests use main(argv=[...]) for CLI testing — no subprocess needed.
"""
import json
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml

from Gepetto.EC.registry.admin import (
    _auto_export,
    _export_db,
    _format_list,
    _format_show,
    _import_db,
    main,
)
from Gepetto.EC.registry.models import Model, RuntimeInstance
from Gepetto.EC.registry.store import RegistryStore
from Gepetto.EC.registry.tests._helpers import apply_registry_migrations


# =====================================================================
# Fixtures
# =====================================================================

@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "test_admin.db"


@pytest.fixture
def store(db_path):
    apply_registry_migrations(db_path)
    s = RegistryStore(db_path)
    yield s
    s.close()


def _now():
    return datetime.now(timezone.utc).isoformat()


def _seed_model(store, model_id="nvidia/Qwen3-32B-FP4"):
    model = Model(
        model_id=model_id,
        display_name="Qwen3-32B-FP4",
        registered_at=_now(),
        model_family="Qwen3",
        parameter_count="32B",
        quantization="FP4",
    )
    store.add_model(model)
    return model


def _agent_spec_json():
    return json.dumps({
        "schema_version": "1.1",
        "aliases": ["vllm-qwen32b-fp4"],
        "defaults": {"kv_cache_budget": 0.85, "max_context": 32768},
        "overridables": ["kv_cache_budget", "max_context"],
        "constraints": {},
        "exec_template": {"argv": ["{kv_cache_budget}"]},
        "expansion": {},
        "metadata": {"role": "Worker Heavy"},
    })


def _seed_instance(store, profile_id="vllm_qwen32b", model_id="nvidia/Qwen3-32B-FP4", runtime="vllm", with_spec=True):
    inst = RuntimeInstance(
        runtime_profile_id=profile_id,
        model_id=model_id,
        runtime=runtime,
        device="spark",
        last_updated=_now(),
        registered_at=_now(),
        container_image="nvcr.io/nvidia/vllm:26.02-py3",
        container_name="vllm_qwen32b",
        runtime_version="26.02",
        endpoint="http://127.0.0.1:8001",
        health_url="http://127.0.0.1:8001/v1/models",
        port=8001,
        start_script="vllm_qwen32b_start.sh",
        max_seq_len=32768,
        agent_spec=_agent_spec_json() if with_spec else None,
    )
    store.add_instance(inst)
    return inst


def _seed_full(store):
    """Seed with 1 model + 2 instances (1 with spec, 1 without)."""
    _seed_model(store)
    _seed_instance(store, profile_id="vllm_qwen32b", with_spec=True)
    _seed_instance(store, profile_id="ollama-qwen", runtime="ollama", with_spec=False)


# =====================================================================
# 1. Export / Import
# =====================================================================

class TestExportImport:

    def test_export_structure(self, store):
        _seed_full(store)
        data = _export_db(store)
        assert data["schema_version"] == 1
        assert "exported_at" in data
        assert data["counts"]["models"] == 1
        assert data["counts"]["instances"] == 2
        assert len(data["models"]) == 1
        assert len(data["instances"]) == 2

    def test_export_model_fields(self, store):
        _seed_model(store)
        data = _export_db(store)
        m = data["models"][0]
        assert m["model_id"] == "nvidia/Qwen3-32B-FP4"
        assert m["display_name"] == "Qwen3-32B-FP4"
        assert m["model_family"] == "Qwen3"

    def test_export_instance_fields(self, store):
        _seed_model(store)
        _seed_instance(store)
        data = _export_db(store)
        i = data["instances"][0]
        assert i["runtime_profile_id"] == "vllm_qwen32b"
        assert i["runtime"] == "vllm"
        assert i["port"] == 8001

    def test_export_includes_agent_spec(self, store):
        _seed_model(store)
        _seed_instance(store, with_spec=True)
        data = _export_db(store)
        assert data["instances"][0]["agent_spec"] is not None

    def test_import_roundtrip(self, store, tmp_path):
        """Export → Import into fresh DB → counts match."""
        _seed_full(store)
        data = _export_db(store)

        # Import into fresh store
        new_db = tmp_path / "imported.db"
        apply_registry_migrations(new_db)
        new_store = RegistryStore(new_db)
        try:
            counts = _import_db(new_store, data)
            assert counts["models"] == 1
            assert counts["instances"] == 2
            assert new_store.count_models() == 1
            assert new_store.count_instances() == 2
        finally:
            new_store.close()

    def test_import_clears_existing(self, store, tmp_path):
        """Import with clear_first=True replaces existing data."""
        _seed_full(store)
        data = _export_db(store)

        # Add extra model
        store.add_model(Model(
            model_id="extra/model",
            display_name="Extra",
            registered_at=_now(),
        ))
        assert store.count_models() == 2

        _import_db(store, data, clear_first=True)
        assert store.count_models() == 1

    def test_import_preserves_agent_spec(self, store, tmp_path):
        _seed_model(store)
        _seed_instance(store, with_spec=True)
        data = _export_db(store)

        new_db = tmp_path / "imported.db"
        apply_registry_migrations(new_db)
        new_store = RegistryStore(new_db)
        try:
            _import_db(new_store, data)
            inst = new_store.get_instance("vllm_qwen32b")
            assert inst is not None
            assert inst.agent_spec is not None
            spec = json.loads(inst.agent_spec)
            assert spec["schema_version"] == "1.1"
        finally:
            new_store.close()

    def test_export_cli(self, store, tmp_path):
        _seed_full(store)
        out = tmp_path / "export.json"
        rc = main(["--db", str(store.db_path), "export", "--output", str(out)])
        assert rc == 0
        assert out.exists()
        data = json.loads(out.read_text(encoding="utf-8"))
        assert data["counts"]["models"] == 1

    def test_import_cli(self, store, tmp_path):
        _seed_full(store)
        out = tmp_path / "export.json"
        main(["--db", str(store.db_path), "export", "--output", str(out)])

        # Import into fresh DB
        new_db = tmp_path / "cli_import.db"
        apply_registry_migrations(new_db)
        rc = main(["--db", str(new_db), "import", "--source", str(out)])
        assert rc == 0
        s = RegistryStore(new_db)
        try:
            assert s.count_models() == 1
            assert s.count_instances() == 2
        finally:
            s.close()

    def test_import_missing_source(self, store, tmp_path):
        rc = main(["--db", str(store.db_path), "import", "--source", str(tmp_path / "nope.json")])
        assert rc == 1

    def test_export_empty_db(self, store, tmp_path):
        out = tmp_path / "empty.json"
        rc = main(["--db", str(store.db_path), "export", "--output", str(out)])
        assert rc == 0
        data = json.loads(out.read_text(encoding="utf-8"))
        assert data["counts"]["models"] == 0
        assert data["counts"]["instances"] == 0


# =====================================================================
# 2. List / Show
# =====================================================================

class TestListShow:

    def test_list_output(self, store):
        _seed_full(store)
        output = _format_list(store)
        assert "Models: 1" in output
        assert "Instances: 2" in output
        assert "vllm_qwen32b" in output
        assert "ollama-qwen" in output

    def test_list_shows_spec_tag(self, store):
        _seed_full(store)
        output = _format_list(store)
        # vllm has spec, ollama does not
        lines = output.split("\n")
        vllm_line = next(l for l in lines if "vllm_qwen32b" in l)
        ollama_line = next(l for l in lines if "ollama-qwen" in l)
        assert "spec" in vllm_line
        assert "no-spec" in ollama_line

    def test_show_instance(self, store):
        _seed_model(store)
        _seed_instance(store)
        output = _format_show(store, "vllm_qwen32b")
        assert "Instance: vllm_qwen32b" in output
        assert "nvidia/Qwen3-32B-FP4" in output
        assert "vllm" in output
        assert "Agent Spec:" in output

    def test_show_no_spec(self, store):
        _seed_model(store)
        _seed_instance(store, profile_id="ollama-test", with_spec=False)
        output = _format_show(store, "ollama-test")
        assert "not Agent-managed" in output

    def test_show_not_found(self, store):
        output = _format_show(store, "nonexistent")
        assert "not found" in output

    def test_list_cli(self, store, capsys):
        _seed_full(store)
        rc = main(["--db", str(store.db_path), "list"])
        assert rc == 0
        captured = capsys.readouterr()
        assert "Models: 1" in captured.out

    def test_show_cli(self, store, capsys):
        _seed_model(store)
        _seed_instance(store)
        rc = main(["--db", str(store.db_path), "show", "vllm_qwen32b"])
        assert rc == 0
        captured = capsys.readouterr()
        assert "vllm_qwen32b" in captured.out

    def test_list_empty(self, store):
        output = _format_list(store)
        assert "Models: 0" in output


# =====================================================================
# 3. Add-model / Add-instance
# =====================================================================

class TestAddCommands:

    def test_add_model_cli(self, store, capsys):
        rc = main([
            "--db", str(store.db_path),
            "add-model", "test/new-model",
            "--display-name", "New Model",
            "--family", "Test",
            "--params", "7B",
        ])
        assert rc == 0
        assert store.count_models() == 1
        m = store.get_model("test/new-model")
        assert m.display_name == "New Model"
        assert m.model_family == "Test"

    def test_add_model_defaults(self, store):
        """display_name defaults to model_id."""
        rc = main(["--db", str(store.db_path), "add-model", "test/bare"])
        assert rc == 0
        m = store.get_model("test/bare")
        assert m.display_name == "test/bare"

    def test_add_model_duplicate(self, store):
        main(["--db", str(store.db_path), "add-model", "test/dup"])
        rc = main(["--db", str(store.db_path), "add-model", "test/dup"])
        assert rc == 1  # IntegrityError

    def test_add_instance_cli(self, store, capsys):
        _seed_model(store)
        rc = main([
            "--db", str(store.db_path),
            "add-instance", "vllm_test", "nvidia/Qwen3-32B-FP4", "vllm",
            "--endpoint", "http://127.0.0.1:8001",
            "--port", "8001",
            "--start-script", "test_start.sh",
        ])
        assert rc == 0
        assert store.count_instances() == 1
        inst = store.get_instance("vllm_test")
        assert inst.endpoint == "http://127.0.0.1:8001"
        assert inst.start_script == "test_start.sh"

    def test_add_instance_with_spec_file(self, store, tmp_path):
        _seed_model(store)
        spec = {"schema_version": "1.1", "defaults": {"k": 1}}
        spec_file = tmp_path / "spec.json"
        spec_file.write_text(json.dumps(spec), encoding="utf-8")
        rc = main([
            "--db", str(store.db_path),
            "add-instance", "vllm_spec", "nvidia/Qwen3-32B-FP4", "vllm",
            "--spec-file", str(spec_file),
        ])
        assert rc == 0
        inst = store.get_instance("vllm_spec")
        assert inst.agent_spec is not None
        assert json.loads(inst.agent_spec)["schema_version"] == "1.1"

    def test_add_instance_bad_model(self, store):
        """FK violation: model doesn't exist."""
        rc = main([
            "--db", str(store.db_path),
            "add-instance", "vllm_orphan", "nonexistent/model", "vllm",
        ])
        assert rc == 1

    def test_add_instance_bad_spec_file(self, store, tmp_path):
        _seed_model(store)
        rc = main([
            "--db", str(store.db_path),
            "add-instance", "vllm_bad", "nvidia/Qwen3-32B-FP4", "vllm",
            "--spec-file", str(tmp_path / "nope.json"),
        ])
        assert rc == 1

    def test_add_instance_default_device(self, store):
        _seed_model(store)
        rc = main([
            "--db", str(store.db_path),
            "add-instance", "vllm_default", "nvidia/Qwen3-32B-FP4", "vllm",
        ])
        assert rc == 0
        inst = store.get_instance("vllm_default")
        assert inst.device == "spark"

    def test_add_instance_custom_device(self, store):
        _seed_model(store)
        rc = main([
            "--db", str(store.db_path),
            "add-instance", "vllm_p16", "nvidia/Qwen3-32B-FP4", "vllm",
            "--device", "p16",
        ])
        assert rc == 0
        inst = store.get_instance("vllm_p16")
        assert inst.device == "p16"

    def test_add_instance_all_optional_fields(self, store):
        _seed_model(store)
        rc = main([
            "--db", str(store.db_path),
            "add-instance", "vllm_full", "nvidia/Qwen3-32B-FP4", "vllm",
            "--device", "spark",
            "--image", "nvcr.io/nvidia/vllm:26.02-py3",
            "--container-name", "vllm_qwen32b",
            "--runtime-version", "26.02",
            "--endpoint", "http://127.0.0.1:8001",
            "--health-url", "http://127.0.0.1:8001/v1/models",
            "--port", "8001",
            "--start-script", "start.sh",
            "--stop-script", "stop.sh",
            "--max-seq-len", "32768",
        ])
        assert rc == 0
        inst = store.get_instance("vllm_full")
        assert inst.container_image == "nvcr.io/nvidia/vllm:26.02-py3"
        assert inst.max_seq_len == 32768

    def test_add_instance_duplicate(self, store):
        _seed_model(store)
        main([
            "--db", str(store.db_path),
            "add-instance", "dup_inst", "nvidia/Qwen3-32B-FP4", "vllm",
        ])
        rc = main([
            "--db", str(store.db_path),
            "add-instance", "dup_inst", "nvidia/Qwen3-32B-FP4", "vllm",
        ])
        assert rc == 1


# =====================================================================
# 4. Generate-specs CLI
# =====================================================================

class TestGenerateSpecsCli:

    def test_generate_cli(self, store, tmp_path, capsys):
        _seed_model(store)
        _seed_instance(store, with_spec=True)
        out_dir = tmp_path / "specs"
        rc = main([
            "--db", str(store.db_path),
            "generate-specs", "--output", str(out_dir),
        ])
        assert rc == 0
        assert (out_dir / "vllm_qwen32b.yaml").exists()
        captured = capsys.readouterr()
        assert "Generated: 1 specs" in captured.out

    def test_verify_cli_match(self, store, tmp_path, capsys):
        _seed_model(store)
        _seed_instance(store, with_spec=True)
        out_dir = tmp_path / "specs"
        # Generate first
        main(["--db", str(store.db_path), "generate-specs", "--output", str(out_dir)])
        # Verify against generated
        rc = main([
            "--db", str(store.db_path),
            "generate-specs", "--output", str(out_dir), "--verify",
        ])
        assert rc == 0
        captured = capsys.readouterr()
        assert "1 match" in captured.out

    def test_verify_cli_mismatch(self, store, tmp_path, capsys):
        _seed_model(store)
        _seed_instance(store, with_spec=True)
        out_dir = tmp_path / "specs"
        main(["--db", str(store.db_path), "generate-specs", "--output", str(out_dir)])
        # Tamper
        f = out_dir / "vllm_qwen32b.yaml"
        data = yaml.safe_load(f.read_text(encoding="utf-8"))
        data["defaults"]["kv_cache_budget"] = 0.01
        f.write_text(yaml.dump(data), encoding="utf-8")
        rc = main([
            "--db", str(store.db_path),
            "generate-specs", "--output", str(out_dir), "--verify",
        ])
        assert rc == 1

    def test_generate_no_specs(self, store, tmp_path, capsys):
        """DB with no spec instances → 0 specs generated."""
        _seed_model(store)
        _seed_instance(store, with_spec=False)
        out_dir = tmp_path / "specs"
        rc = main([
            "--db", str(store.db_path),
            "generate-specs", "--output", str(out_dir),
        ])
        assert rc == 0
        captured = capsys.readouterr()
        assert "Generated: 0 specs" in captured.out

    def test_generated_yaml_parseable(self, store, tmp_path):
        _seed_model(store)
        _seed_instance(store, with_spec=True)
        out_dir = tmp_path / "specs"
        main(["--db", str(store.db_path), "generate-specs", "--output", str(out_dir)])
        for f in out_dir.glob("*.yaml"):
            data = yaml.safe_load(f.read_text(encoding="utf-8"))
            assert "profile" in data


# =====================================================================
# 5. Auto-export mechanism
# =====================================================================

class TestAutoExport:

    def test_auto_export_creates_backup(self, store, tmp_path):
        _seed_full(store)
        # Temporarily redirect backup dir
        import Gepetto.EC.registry.admin as admin_mod
        orig_dir = admin_mod._BACKUP_DIR
        admin_mod._BACKUP_DIR = tmp_path / "backups"
        try:
            path = _auto_export(store, "test_op")
            assert path is not None
            assert path.exists()
            data = json.loads(path.read_text(encoding="utf-8"))
            assert data["counts"]["models"] == 1
        finally:
            admin_mod._BACKUP_DIR = orig_dir

    def test_auto_export_filename_contains_operation(self, store, tmp_path):
        _seed_full(store)
        import Gepetto.EC.registry.admin as admin_mod
        orig_dir = admin_mod._BACKUP_DIR
        admin_mod._BACKUP_DIR = tmp_path / "backups"
        try:
            path = _auto_export(store, "add_model")
            assert "add_model" in path.name
        finally:
            admin_mod._BACKUP_DIR = orig_dir

    def test_auto_export_on_add_model(self, store, tmp_path, capsys):
        """add-model should trigger auto-export."""
        import Gepetto.EC.registry.admin as admin_mod
        orig_dir = admin_mod._BACKUP_DIR
        admin_mod._BACKUP_DIR = tmp_path / "backups"
        try:
            main(["--db", str(store.db_path), "add-model", "test/auto"])
            backups = list((tmp_path / "backups").glob("*.json"))
            assert len(backups) >= 1
        finally:
            admin_mod._BACKUP_DIR = orig_dir

    def test_auto_export_on_import(self, store, tmp_path):
        """import should trigger auto-export (both pre and post)."""
        _seed_full(store)
        export_file = tmp_path / "export.json"
        main(["--db", str(store.db_path), "export", "--output", str(export_file)])

        import Gepetto.EC.registry.admin as admin_mod
        orig_dir = admin_mod._BACKUP_DIR
        admin_mod._BACKUP_DIR = tmp_path / "backups"
        try:
            main(["--db", str(store.db_path), "import", "--source", str(export_file)])
            backups = list((tmp_path / "backups").glob("*.json"))
            # pre_import + import = 2 backups
            assert len(backups) >= 2
        finally:
            admin_mod._BACKUP_DIR = orig_dir

    def test_auto_export_survives_error(self, store, tmp_path):
        """Auto-export failure should not crash the CLI."""
        import Gepetto.EC.registry.admin as admin_mod
        orig_dir = admin_mod._BACKUP_DIR
        # Point to impossible path
        admin_mod._BACKUP_DIR = Path("/nonexistent/impossible/path")
        try:
            # Should still succeed despite backup failure
            rc = main(["--db", str(store.db_path), "add-model", "test/robust"])
            assert rc == 0
            assert store.count_models() == 1
        finally:
            admin_mod._BACKUP_DIR = orig_dir


# =====================================================================
# 6. Edge cases
# =====================================================================

class TestEdgeCases:

    def test_export_import_empty_db(self, store, tmp_path):
        data = _export_db(store)
        assert data["counts"]["models"] == 0
        new_db = tmp_path / "empty_import.db"
        apply_registry_migrations(new_db)
        new_store = RegistryStore(new_db)
        try:
            counts = _import_db(new_store, data)
            assert counts["models"] == 0
            assert counts["instances"] == 0
        finally:
            new_store.close()

    def test_import_with_null_optional_fields(self, store, tmp_path):
        """Import data where optional fields are null."""
        data = {
            "schema_version": 1,
            "models": [{
                "model_id": "test/null",
                "display_name": "Test Null",
                "model_family": None,
                "parameter_count": None,
                "quantization": None,
            }],
            "instances": [],
        }
        counts = _import_db(store, data)
        assert counts["models"] == 1
        m = store.get_model("test/null")
        assert m.model_family is None

    def test_show_with_agent_spec_details(self, store):
        _seed_model(store)
        _seed_instance(store, with_spec=True)
        output = _format_show(store, "vllm_qwen32b")
        assert "Schema:" in output
        assert "1.1" in output
        assert "Aliases:" in output

    def test_list_groups_instances_by_model(self, store):
        _seed_model(store, "nvidia/Qwen3-32B-FP4")
        _seed_instance(store, profile_id="vllm_qwen32b", model_id="nvidia/Qwen3-32B-FP4")
        _seed_instance(store, profile_id="trt_qwen32b", model_id="nvidia/Qwen3-32B-FP4")
        output = _format_list(store)
        assert "vllm_qwen32b" in output
        assert "trt_qwen32b" in output
        # Both under same model
        lines = output.split("\n")
        model_line_idx = next(i for i, l in enumerate(lines) if "nvidia/Qwen3-32B-FP4" in l)
        vllm_line_idx = next(i for i, l in enumerate(lines) if "vllm_qwen32b" in l)
        trt_line_idx = next(i for i, l in enumerate(lines) if "trt_qwen32b" in l)
        assert vllm_line_idx > model_line_idx
        assert trt_line_idx > model_line_idx

    def test_main_returns_exit_code(self, store):
        """Verify main returns 0 on success."""
        rc = main(["--db", str(store.db_path), "list"])
        assert rc == 0
