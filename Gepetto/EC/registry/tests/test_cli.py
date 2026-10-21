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
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from Gepetto.EC.registry.cli import (
    _format_list,
    _format_show,
    main,
)
from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.EC.registry.store import RegistryStore
from Gepetto.EC.registry.test_support import apply_registry_migrations
from Gepetto.MK.governance.testing import scratch_governance_beside
from Gepetto.persistence import state_root

# =====================================================================
# Fixtures + helpers
# =====================================================================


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

    def test_list_empty(self, store):
        out = _format_list(store)
        assert "Instances: 0" in out

    def test_list_counts(self, store):
        _seed_two_instances(store)
        out = _format_list(store)
        assert "Instances: 2" in out

    def test_list_groups_by_model(self, store):
        _seed_two_instances(store)
        out = _format_list(store)
        # Both model_ids must appear as headers in the grouped output
        assert "nvidia/Qwen3-32B-FP4" in out
        assert "qwen2.5:32b" in out

    def test_list_shows_runtime_and_device(self, store):
        _seed_two_instances(store)
        out = _format_list(store)
        assert "vllm" in out
        assert "ollama" in out
        assert "spark" in out

    def test_list_shows_client_id(self, store):
        _seed_two_instances(store)
        out = _format_list(store)
        assert "internal_2" in out

    def test_list_shows_worker_tag(self, store):
        _seed_two_instances(store)
        out = _format_list(store)
        # vllm-qwen32b is worker_capable=True -> "worker"; ollama-qwen2.5 -> "chat"
        assert "worker" in out
        assert "chat" in out

    def test_list_cli(self, store, capsys):
        _seed_two_instances(store)
        rc = main(["--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)), "list"])
        assert rc == 0
        captured = capsys.readouterr()
        assert "Instances: 2" in captured.out

    def test_show_known_profile(self, store):
        _seed_two_instances(store)
        out = _format_show(store, "vllm-qwen32b-fp4")
        assert "Instance: vllm-qwen32b-fp4" in out
        assert "Qwen3-32B-FP4" in out  # model_display_name
        assert "vllm" in out
        assert "internal_2" in out

    def test_show_unknown_profile(self, store):
        out = _format_show(store, "nonexistent")
        assert "not found" in out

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
        from Gepetto.EC.profiles.contracts import PROVISIONABLE_FIELDS

        marker = {
            "port": 8123,
            "kv_cache_budget_default": 0.77,
            "container_name": "gepetto-show-probe",
            "start_script": "gepetto-show-probe_start.sh",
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

    def test_show_cli(self, store, capsys):
        _seed_two_instances(store)
        rc = main(["--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)), "show", "vllm-qwen32b-fp4"])
        assert rc == 0
        captured = capsys.readouterr()
        assert "vllm-qwen32b-fp4" in captured.out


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

    def test_add_with_provider_and_network(self, store):
        rc = main([
            "--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)),
            "add-instance", "vllm-prov", "model/x", "vllm",
            "--client-id", "internal_2",
            "--endpoint", "http://127.0.0.1:8001",
            "--port", "8001",
        ])
        assert rc == 0
        inst = store.get_instance("vllm-prov")
        assert inst.client_id == "internal_2"
        assert inst.endpoint == "http://127.0.0.1:8001"
        assert inst.port == 8001

    def test_add_with_sedcard(self, store):
        rc = main([
            "--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)),
            "add-instance", "vllm-sed", "nvidia/Qwen3-32B-FP4", "vllm",
            "--client-id", "internal_2",
            "--display-name", "Qwen3-32B-FP4",
            "--family", "Qwen3",
            "--params", "32B",
            "--quantization", "modelopt_nvfp4",
        ])
        assert rc == 0
        inst = store.get_instance("vllm-sed")
        assert inst.model_display_name == "Qwen3-32B-FP4"
        assert inst.model_family == "Qwen3"
        assert inst.parameter_count == "32B"
        assert inst.quantization == "modelopt_nvfp4"

    def test_add_with_capabilities(self, store):
        rc = main([
            "--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)),
            "add-instance", "vllm-cap", "model/x", "vllm",
            "--client-id", "internal_2",
            "--worker-capable",
            "--tool-parser", "hermes",
            "--reasoning-parser", "qwen3",
        ])
        assert rc == 0
        inst = store.get_instance("vllm-cap")
        assert inst.worker_capable is True
        assert inst.tool_parser == "hermes"
        assert inst.reasoning_parser == "qwen3"

    def test_add_custom_device(self, store):
        rc = main([
            "--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)),
            "add-instance", "vllm-p16", "model/x", "vllm",
            "--client-id", "internal_2",
            "--device", "proart",
        ])
        assert rc == 0
        inst = store.get_instance("vllm-p16")
        assert inst.device == "proart"

    def test_add_provenance_default_admin_bootstrap(self, store):
        rc = main([
            "--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)),
            "add-instance", "vllm-prov2", "model/x", "vllm",
            "--client-id", "internal_2",
        ])
        assert rc == 0
        inst = store.get_instance("vllm-prov2")
        assert inst.created_via == "admin_bootstrap"

    def test_add_provenance_explicit(self, store):
        rc = main([
            "--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)),
            "add-instance", "vllm-fix", "model/x", "vllm",
            "--client-id", "internal_2",
            "--created-via", "admin_hotfix",
            "--created-by", "mirko",
        ])
        assert rc == 0
        inst = store.get_instance("vllm-fix")
        assert inst.created_via == "admin_hotfix"
        assert inst.created_by == "mirko"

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

    def test_update_endpoint(self, store):
        store.add_instance(_make_instance(runtime_profile_id="u1"))
        rc = main([
            "--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)),
            "update-instance", "u1",
            "--endpoint", "http://newhost:9001",
        ])
        assert rc == 0
        assert store.get_instance("u1").endpoint == "http://newhost:9001"

    def test_update_multiple_fields(self, store):
        store.add_instance(_make_instance(runtime_profile_id="u2"))
        rc = main([
            "--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)),
            "update-instance", "u2",
            "--port", "9001",
            "--kv-cache-budget-default", "0.90",
        ])
        assert rc == 0
        got = store.get_instance("u2")
        assert got.port == 9001
        assert got.kv_cache_budget_default == 0.90

    def test_update_writes_the_frozen_kv_cache_budget_default(self, store):
        """D7: the default is a FROZEN launch value written by the operator,
        never derived from a ui_max ceiling."""
        store.add_instance(_make_instance(
            runtime_profile_id="u2b", kv_cache_budget_ui_max=0.95,
        ))
        rc = main([
            "--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)),
            "update-instance", "u2b", "--kv-cache-budget-default", "0.80",
        ])
        assert rc == 0
        got = store.get_instance("u2b")
        assert got.kv_cache_budget_default == 0.80
        assert got.kv_cache_budget_ui_max == 0.95  # ceiling untouched

    def test_update_no_longer_offers_max_seq_len(self, store):
        """The column has no reader; update-instance must not offer a way to
        write it (add-instance still sets it at insert)."""
        store.add_instance(_make_instance(runtime_profile_id="u2c"))
        with pytest.raises(SystemExit) as ei:
            main([
                "--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)),
                "update-instance", "u2c", "--max-seq-len", "16384",
            ])
        assert ei.value.code == 2

    def test_update_worker_governance_fields(self, store):
        store.add_instance(_make_instance(
            runtime_profile_id="u3",
            context_max_technical=32768,
            context_ui_max=32768,
        ))
        rc = main([
            "--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)),
            "update-instance", "u3",
            "--worker-status", "recommended",
            "--default-max-tokens", "2048",
            "--default-temperature", "0.7",
            "--worker-context-limit", "16000",
        ])
        assert rc == 0
        got = store.get_instance("u3")
        assert got.worker_status == "recommended"
        assert got.default_max_tokens == 2048
        assert got.default_temperature == 0.7
        assert got.worker_context_limit == 16000

    def test_update_kv_cache(self, store):
        store.add_instance(_make_instance(runtime_profile_id="u4"))
        rc = main([
            "--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)),
            "update-instance", "u4",
            "--kv-cache-budget-max-technical", "0.95",
            "--kv-cache-budget-ui-max", "0.85",
            "--kv-cache-dtype", "fp8_e5m2",
        ])
        assert rc == 0
        got = store.get_instance("u4")
        assert got.kv_cache_budget_max_technical == 0.95
        assert got.kv_cache_budget_ui_max == 0.85
        assert got.kv_cache_dtype == "fp8_e5m2"

    def test_update_worker_capable_bool(self, store):
        store.add_instance(_make_instance(runtime_profile_id="u5"))
        rc = main([
            "--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)),
            "update-instance", "u5",
            "--worker-capable", "true",
        ])
        assert rc == 0
        assert store.get_instance("u5").worker_capable is True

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

    def test_delete_existing(self, store):
        store.add_instance(_make_instance(runtime_profile_id="d1"))
        rc = main(["--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)), "delete-instance", "d1"])
        assert rc == 0
        assert store.get_instance("d1") is None

    def test_delete_unknown_returns_error(self, store):
        rc = main(["--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)), "delete-instance", "nope"])
        assert rc == 1

    def test_delete_writes_pre_backup(self, store, tmp_path):
        """Auto-backup must fire before delete, beside the DB in use."""
        backup_dir = tmp_path / "backups"

        store.add_instance(_make_instance(runtime_profile_id="d2"))
        main(["--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)), "delete-instance", "d2"])

        backups = list(backup_dir.glob("*.json"))
        assert len(backups) >= 1
        assert any("pre_delete_d2" in b.name for b in backups)


# =====================================================================
# 5. Export / Import
# =====================================================================

class TestExportImport:

    def test_export_to_stdout(self, store, capsys):
        store.add_instance(_make_instance(runtime_profile_id="e1"))
        rc = main(["--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)), "export"])
        assert rc == 0
        captured = capsys.readouterr()
        data = json.loads(captured.out)
        assert data["count"] == 1
        assert data["instances"][0]["runtime_profile_id"] == "e1"

    def test_export_to_file(self, store, tmp_path):
        store.add_instance(_make_instance(runtime_profile_id="e2"))
        out_file = tmp_path / "export.json"
        rc = main([
            "--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)),
            "export", "--output", str(out_file),
        ])
        assert rc == 0
        assert out_file.exists()
        data = json.loads(out_file.read_text(encoding="utf-8"))
        assert data["count"] == 1

    def test_export_empty(self, store, tmp_path):
        out_file = tmp_path / "empty.json"
        rc = main([
            "--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)),
            "export", "--output", str(out_file),
        ])
        assert rc == 0
        data = json.loads(out_file.read_text(encoding="utf-8"))
        assert data["count"] == 0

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

    def test_main_returns_zero_on_list(self, store):
        rc = main(["--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)), "list"])
        assert rc == 0

    def test_no_subcommand_prints_help(self, store, capsys):
        with pytest.raises(SystemExit):
            main(["--db", str(store.db_path)])

    def test_unknown_subcommand_fails(self, store):
        with pytest.raises(SystemExit):
            main(["--db", str(store.db_path), "--governance-db", str(scratch_governance_beside(store.db_path)), "bogus-command"])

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

    def test_the_default_governance_store_is_scratch_not_live(self):
        from Gepetto.persistence.db_registry import DEFAULT_DB_REGISTRY

        for role in ("governance", "access"):
            path = DEFAULT_DB_REGISTRY[role].db_path
            assert path.parent.parent == state_root.resolve_state_root()
            assert not path.exists()

    def test_a_write_without_a_governance_db_fails_on_scratch(self, store, capsys):
        rc = main([
            "--db", str(store.db_path),
            "add-instance", "vllm-unguarded", "model/x", "vllm",
            "--client-id", "internal_2",
        ])
        err = capsys.readouterr().err
        assert rc != 0
        assert "MK governance DB not found" in err
        assert str(state_root.resolve_state_root()) in err
        assert store.count_instances() == 0

    def test_the_scratch_governance_store_lives_beside_the_registry(self, store):
        gov = scratch_governance_beside(store.db_path)
        assert gov == store.db_path.parent / "governance" / "governance.db"
        assert scratch_governance_beside(store.db_path) == gov    # built once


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
        from Gepetto.EC.registry import cli as cli_mod

        absent = tmp_path / "governance.db"

        def missing(_args):
            raise state_root.MarkedStoreMissing(absent, None, "absent")

        monkeypatch.setattr(cli_mod, "cmd_list", missing)
        assert main(["--db", str(tmp_path / "r.db"), "list"]) == 1
        assert capsys.readouterr().err == f"list | REFUSED | STORE_MISSING | {absent} absent\n"
