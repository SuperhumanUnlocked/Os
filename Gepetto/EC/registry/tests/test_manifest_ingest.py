# ---
# Header_Standard: "V1.4"
# Title: "Launch Manifest Ingest Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry.Tests"
# FilePath: "Gepetto/EC/registry/tests/test_manifest_ingest.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Tests for the BL-052 frozen launch manifest ingest: mapping, refusals, idempotency, worklist."
# DocID: "e7f8a9b0c1d2345678901234567ef015"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry"]
# DependsOn: ["pip:pytest", "pip:pyyaml"]
# ---
"""
Manifest ingest tests.

The property that matters most here is that the three manifest value
kinds stay apart: an evidenced value, the string ``UNRECORDED`` (unknown),
and YAML ``null`` (evidenced absence). Collapsing the last two is the
failure mode the whole design exists to prevent, so it gets its own
tests rather than being implied by a happy-path assertion.
"""
from __future__ import annotations

import json

import pytest
import yaml

from Gepetto.EC.registry.manifest_ingest import (
    ManifestIngestError,
    ingest_launch_manifest,
    load_manifest,
)
from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.EC.registry.store import RegistryStore
from Gepetto.EC.registry.test_support import apply_registry_migrations
from Gepetto.EC.registry.tooling import RegistryTooling

TS = "2026-09-06T00:00:00+00:00"


def _row(**kw) -> RuntimeInstance:
    base = dict(
        runtime_profile_id="vllm-x",
        model_id="nvidia/X",
        runtime="vllm",
        device="spark",
        last_updated=TS,
        registered_at=TS,
        client_id="internal_2",
        container_name="vllm_x",
        endpoint="http://127.0.0.1:8001",
        health_url="http://127.0.0.1:8001/v1/models",
        port=8001,
        max_seq_len=32768,
        context_max_technical=32768,
        context_ui_max=32768,
        kv_cache_dtype_allowed='["auto"]',
        # A legacy UI value the ingest must never touch.
        max_context_ui_value=4096,
    )
    base.update(kw)
    return RuntimeInstance(**base)


def _profile(**launch_overrides) -> dict:
    launch = dict(
        command="vllm serve",
        max_model_len=131072,
        gpu_memory_utilization=0.90,
        kv_cache_dtype="fp8",
        dtype="bfloat16",
        tool_parser="hermes",
        reasoning_parser="qwen3",
        chat_template="UNRECORDED",
        served_model_name="UNRECORDED",
        endpoint_port="UNRECORDED",
        enable_auto_tool_choice=True,
        tensor_parallel_size="UNRECORDED",
    )
    launch.update(launch_overrides)
    return {
        "profile_key": "vllm-x",
        "state": "FROZEN",
        "model": {
            "artifact": "nvidia/X",
            "revision": "abc123",
            "quantization": "MXFP4",
        },
        "runtime": {
            "family": "vllm",
            "release": "26.07",
            "image": "nvcr.io/nvidia/vllm:26.07-py3",
            "observed_version": "0.24.0+dev",
            "image_id": "sha256:deadbeef",
        },
        "launch": launch,
    }


@pytest.fixture
def tooling(tmp_path):
    db = tmp_path / "ingest.db"
    apply_registry_migrations(db)
    store = RegistryStore(db)
    store.add_instance(_row())
    yield RegistryTooling(store)
    store.close()


def _write(tmp_path, profiles) -> "object":
    path = tmp_path / "manifest.yaml"
    path.write_text(
        yaml.safe_dump({"schema_version": "0.1", "profiles": profiles}),
        encoding="utf-8",
    )
    return path


# =====================================================================
# Mapping
# =====================================================================

class TestMapping:

    def test_evidenced_values_reach_their_columns(self, tooling, tmp_path):
        ingest_launch_manifest(tooling, _write(tmp_path, [_profile()]))
        row = tooling.get_instance("vllm-x")
        assert row.model_revision == "abc123"
        assert row.quantization == "mxfp4"
        assert row.runtime_version == "26.07"
        assert row.container_image == "nvcr.io/nvidia/vllm:26.07-py3"
        assert row.context_max_technical == 131072
        assert row.kv_cache_budget_max_technical == 0.90
        assert row.kv_cache_dtype == "fp8"
        assert row.dtype == "bfloat16"
        assert row.tool_parser == "hermes"
        assert row.reasoning_parser == "qwen3"

    def test_unrecorded_becomes_null(self, tooling, tmp_path):
        """UNRECORDED means BL-052 evidenced nothing. NULLing a column that
        holds a stale legacy value is the point: a wrong value is worse than
        an absent one."""
        ingest_launch_manifest(tooling, _write(tmp_path, [_profile()]))
        row = tooling.get_instance("vllm-x")
        assert row.chat_template is None
        assert row.served_model_name is None
        assert row.port is None

    def test_yaml_null_is_evidenced_absence_not_unknown(self, tooling, tmp_path):
        """The distinction the design exists for: `reasoning_parser: null`
        says 'this profile uses no reasoning parser', which is a fact, and it
        must not be stored as the same thing as UNRECORDED."""
        ingest_launch_manifest(
            tooling, _write(tmp_path, [_profile(reasoning_parser=None)])
        )
        assert tooling.get_instance("vllm-x").reasoning_parser == "none"

    def test_unrecorded_parser_is_null_not_the_absence_token(self, tooling, tmp_path):
        ingest_launch_manifest(
            tooling, _write(tmp_path, [_profile(reasoning_parser="UNRECORDED")])
        )
        assert tooling.get_instance("vllm-x").reasoning_parser is None

    def test_null_and_unrecorded_do_not_produce_the_same_row(self, tooling, tmp_path):
        ingest_launch_manifest(
            tooling, _write(tmp_path, [_profile(reasoning_parser=None)])
        )
        absent = tooling.get_instance("vllm-x").reasoning_parser
        ingest_launch_manifest(
            tooling, _write(tmp_path, [_profile(reasoning_parser="UNRECORDED")])
        )
        unknown = tooling.get_instance("vllm-x").reasoning_parser
        assert absent != unknown

    def test_tensorrt_ceiling_key_is_accepted(self, tooling, tmp_path):
        """vLLM says max_model_len, TensorRT-LLM says max_seq_len; one fact."""
        profile = _profile()
        del profile["launch"]["max_model_len"]
        profile["launch"]["max_seq_len"] = 40960
        ingest_launch_manifest(tooling, _write(tmp_path, [profile]))
        assert tooling.get_instance("vllm-x").context_max_technical == 40960

    def test_trt_budget_key_is_accepted(self, tooling, tmp_path):
        profile = _profile()
        del profile["launch"]["gpu_memory_utilization"]
        profile["launch"]["free_gpu_memory_fraction"] = 0.80
        ingest_launch_manifest(tooling, _write(tmp_path, [profile]))
        assert tooling.get_instance("vllm-x").kv_cache_budget_max_technical == 0.80

    def test_unlisted_kv_cache_dtype_is_appended_to_allowed(self, tooling, tmp_path):
        ingest_launch_manifest(tooling, _write(tmp_path, [_profile()]))
        allowed = json.loads(tooling.get_instance("vllm-x").kv_cache_dtype_allowed)
        assert "fp8" in allowed and "auto" in allowed

    def test_other_launch_scalars_go_to_cli_flags_verbatim(self, tooling, tmp_path):
        ingest_launch_manifest(tooling, _write(tmp_path, [_profile()]))
        flags = json.loads(tooling.get_instance("vllm-x").cli_flags)
        assert flags == {"enable_auto_tool_choice": True}
        # UNRECORDED never becomes a flag.
        assert "tensor_parallel_size" not in flags

    def test_nested_launch_mapping_is_flattened_with_manifest_key_names(
        self, tooling, tmp_path
    ):
        ingest_launch_manifest(tooling, _write(tmp_path, [
            _profile(mounts={"external_tiktoken_cache": False}),
        ]))
        flags = json.loads(tooling.get_instance("vllm-x").cli_flags)
        assert flags["mounts.external_tiktoken_cache"] is False

    def test_port_carries_the_urls_with_it(self, tooling, tmp_path):
        ingest_launch_manifest(
            tooling, _write(tmp_path, [_profile(endpoint_port=8101)])
        )
        row = tooling.get_instance("vllm-x")
        assert row.port == 8101
        # Host is machine topology the manifest does not own; only the port moves.
        assert row.endpoint == "http://127.0.0.1:8101"
        assert row.health_url == "http://127.0.0.1:8101/v1/models"

    def test_null_port_nulls_the_urls(self, tooling, tmp_path):
        ingest_launch_manifest(tooling, _write(tmp_path, [_profile()]))
        row = tooling.get_instance("vllm-x")
        assert row.port is None
        assert row.endpoint is None
        assert row.health_url is None

    def test_lifecycle_scripts_are_derived(self, tooling, tmp_path):
        ingest_launch_manifest(tooling, _write(tmp_path, [_profile()]))
        row = tooling.get_instance("vllm-x")
        assert row.start_script == "vllm_x_start.sh"
        assert row.stop_script == "vllm_stop.sh"

    def test_tensorrt_stop_script_is_the_trt_one(self, tmp_path):
        db = tmp_path / "trt.db"
        apply_registry_migrations(db)
        store = RegistryStore(db)
        store.add_instance(_row(
            runtime_profile_id="trt-x", runtime="tensorrt", container_name="trt_x",
        ))
        tool = RegistryTooling(store)
        profile = _profile()
        profile["profile_key"] = "trt-x"
        profile["runtime"]["family"] = "tensorrt_llm"
        ingest_launch_manifest(tool, _write(tmp_path, [profile]))
        row = tool.get_instance("trt-x")
        assert row.start_script == "trt_x_start.sh"
        assert row.stop_script == "trt_stop.sh"
        store.close()


# =====================================================================
# Columns that must never be written
# =====================================================================

class TestUntouchedColumns:

    def test_retired_max_seq_len_is_never_written(self, tooling, tmp_path):
        """R4 retired the column as a reader; the ingest must not resurrect
        it as a writer either."""
        before = tooling.get_instance("vllm-x").max_seq_len
        ingest_launch_manifest(tooling, _write(tmp_path, [_profile()]))
        assert tooling.get_instance("vllm-x").max_seq_len == before

    def test_legacy_ui_columns_are_never_written(self, tooling, tmp_path):
        ingest_launch_manifest(tooling, _write(tmp_path, [_profile()]))
        assert tooling.get_instance("vllm-x").max_context_ui_value == 4096

    def test_kv_cache_budget_default_stays_null(self, tooling, tmp_path):
        """A tested ceiling is not a default ruling (manifest L16/L63); the
        operator default is AP-5's call, not the ingest's."""
        ingest_launch_manifest(tooling, _write(tmp_path, [_profile()]))
        assert tooling.get_instance("vllm-x").kv_cache_budget_default is None


# =====================================================================
# Invariants
# =====================================================================

class TestInvariants:

    def test_ui_max_never_exceeds_max_technical(self, tooling, tmp_path):
        ingest_launch_manifest(tooling, _write(tmp_path, [_profile()]))
        row = tooling.get_instance("vllm-x")
        assert row.context_ui_max <= row.context_max_technical
        assert row.kv_cache_budget_ui_max <= row.kv_cache_budget_max_technical

    def test_qualified_operational_value_becomes_the_ui_ceiling(
        self, tooling, tmp_path
    ):
        ingest_launch_manifest(tooling, _write(tmp_path, [
            _profile(qualified_operational_context_prompt_tokens=64130),
        ]))
        row = tooling.get_instance("vllm-x")
        assert row.context_ui_max == 64130
        assert row.context_max_technical == 131072

    def test_ui_ceiling_falls_back_to_the_technical_one(self, tooling, tmp_path):
        ingest_launch_manifest(tooling, _write(tmp_path, [_profile()]))
        row = tooling.get_instance("vllm-x")
        assert row.context_ui_max == row.context_max_technical == 131072


# =====================================================================
# Refusals
# =====================================================================

class TestRefusals:

    def test_artifact_mismatch_refuses_the_profile(self, tooling, tmp_path):
        """Rewriting either identity to make them agree would fabricate the
        match (manifest rule L15)."""
        profile = _profile()
        profile["model"]["artifact"] = "nvidia/SomethingElse"
        report = ingest_launch_manifest(tooling, _write(tmp_path, [profile]))
        assert not report.ok
        assert "model_id" in report.refused[0].reason
        assert tooling.get_instance("vllm-x").model_revision is None

    def test_runtime_family_mismatch_refuses_the_profile(self, tooling, tmp_path):
        profile = _profile()
        profile["runtime"]["family"] = "tensorrt_llm"
        report = ingest_launch_manifest(tooling, _write(tmp_path, [profile]))
        assert not report.ok
        assert "runtime" in report.refused[0].reason

    def test_frozen_key_without_a_row_is_refused_not_created(self, tooling, tmp_path):
        profile = _profile()
        profile["profile_key"] = "vllm-does-not-exist"
        report = ingest_launch_manifest(tooling, _write(tmp_path, [profile]))
        assert not report.ok
        assert "never creates rows" in report.refused[0].reason
        assert tooling.get_instance("vllm-does-not-exist") is None

    def test_uncanonical_quantization_refuses_rather_than_guessing(
        self, tooling, tmp_path
    ):
        profile = _profile()
        profile["model"]["quantization"] = "FP4"
        report = ingest_launch_manifest(tooling, _write(tmp_path, [profile]))
        assert not report.ok

    def test_non_frozen_profile_is_skipped_not_written(self, tooling, tmp_path):
        profile = _profile()
        profile["state"] = "QUALIFICATION_CANDIDATE"
        report = ingest_launch_manifest(tooling, _write(tmp_path, [profile]))
        assert report.ok
        assert len(report.skipped) == 1
        assert tooling.get_instance("vllm-x").model_revision is None

    def test_a_refused_profile_does_not_block_the_others(self, tooling, tmp_path):
        bad = _profile()
        bad["profile_key"] = "vllm-does-not-exist"
        report = ingest_launch_manifest(tooling, _write(tmp_path, [bad, _profile()]))
        assert len(report.refused) == 1
        assert len(report.written) == 1
        assert tooling.get_instance("vllm-x").model_revision == "abc123"

    def test_malformed_manifest_is_refused(self, tmp_path):
        path = tmp_path / "bad.yaml"
        path.write_text("just a string", encoding="utf-8")
        with pytest.raises(ManifestIngestError):
            load_manifest(path)

    def test_manifest_without_profiles_is_refused(self, tmp_path):
        path = tmp_path / "empty.yaml"
        path.write_text(yaml.safe_dump({"schema_version": "0.1"}), encoding="utf-8")
        with pytest.raises(ManifestIngestError):
            load_manifest(path)


# =====================================================================
# Idempotency + report
# =====================================================================

class TestIdempotency:

    def test_second_run_writes_nothing(self, tooling, tmp_path):
        path = _write(tmp_path, [_profile()])
        first = ingest_launch_manifest(tooling, path)
        second = ingest_launch_manifest(tooling, path)
        assert len(first.written) == 1
        assert len(second.written) == 0
        assert len(second.unchanged) == 1

    def test_revision_is_stable_across_a_second_run(self, tooling, tmp_path):
        path = _write(tmp_path, [_profile()])
        first = ingest_launch_manifest(tooling, path)
        second = ingest_launch_manifest(tooling, path)
        assert second.unchanged[0].revision_before == first.written[0].revision_after
        assert second.unchanged[0].revision_after == first.written[0].revision_after

    def test_ingest_moves_the_revision(self, tooling, tmp_path):
        report = ingest_launch_manifest(tooling, _write(tmp_path, [_profile()]))
        result = report.written[0]
        assert result.revision_before != result.revision_after


class TestReport:

    def test_profile_keys_filter_restricts_the_run(self, tooling, tmp_path):
        report = ingest_launch_manifest(
            tooling, _write(tmp_path, [_profile()]), profile_keys=["something-else"],
        )
        assert report.results == []

    def test_resolution_worklist_names_the_still_null_columns(self, tooling, tmp_path):
        report = ingest_launch_manifest(tooling, _write(tmp_path, [_profile()]))
        worklist = report.written[0].resolution_required
        assert "port" in worklist
        assert "served_model_name" in worklist
        assert "chat_template" in worklist
        # ...and never a column the ingest just populated.
        assert "dtype" not in worklist

    def test_worklist_is_not_a_failure(self, tooling, tmp_path):
        report = ingest_launch_manifest(tooling, _write(tmp_path, [_profile()]))
        assert report.written[0].resolution_required
        assert report.ok

    def test_not_persisted_names_dropped_evidenced_keys(self, tooling, tmp_path):
        report = ingest_launch_manifest(tooling, _write(tmp_path, [_profile()]))
        not_persisted = report.written[0].not_persisted
        assert "launch.command" in not_persisted
        assert "runtime.observed_version" in not_persisted
        assert "runtime.image_id" in not_persisted

    def test_consumed_keys_are_not_reported_as_dropped(self, tooling, tmp_path):
        """profile_key selects the row and state gates it — both are acted on,
        so calling them 'not persisted' would misdescribe the run."""
        report = ingest_launch_manifest(tooling, _write(tmp_path, [_profile()]))
        assert "profile_key" not in report.written[0].not_persisted
        assert "state" not in report.written[0].not_persisted

    def test_unknown_key_is_reported_unmapped_never_guessed(self, tooling, tmp_path):
        """A model.* key with no column and no cli_flags rule must surface for
        a human ruling rather than being inferred into some column."""
        profile = _profile()
        profile["model"]["architecture"] = "Qwen3MoeForCausalLM"
        report = ingest_launch_manifest(tooling, _write(tmp_path, [profile]))
        assert "model.architecture" in report.unmapped_keys
        assert report.ok  # reported, not fatal

    def test_written_and_nulled_are_reported_separately(self, tooling, tmp_path):
        report = ingest_launch_manifest(tooling, _write(tmp_path, [_profile()]))
        result = report.written[0]
        assert result.written["model_revision"] == "abc123"
        # `nulled` is what this run actively cleared, so it names port (which
        # held 8001) but not chat_template, which was already NULL and so was
        # never part of the diff. The still-NULL columns are the worklist's job.
        assert "port" in result.nulled
        assert "chat_template" not in result.nulled
        assert "chat_template" in result.resolution_required
