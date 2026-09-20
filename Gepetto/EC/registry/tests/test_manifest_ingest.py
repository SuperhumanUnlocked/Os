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
    load_addendum,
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
        context_max_technical=32768,
        context_ui_max=32768,
        kv_cache_dtype_allowed='["auto"]',
        # A _ui_value column the ingest must never touch. This used to be
        # max_context_ui_value; migration 012 dropped it, and the surviving
        # member of that suffix family carries the same guard.
        worker_context_ui_value=4096,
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
        # `port` used to be asserted here. It is no longer an ingest column
        # at all (M7), so its NULLing would prove nothing about UNRECORDED.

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
        """The distinction the design exists for, restated under D7.

        YAML `null` is evidenced absence and writes the `none` token.
        `UNRECORDED` is silence and writes NOTHING -- which is now visible as
        the column keeping whatever it already held, rather than as a NULL the
        ingest asserted. The two still cannot be confused; what changed is
        which of them the ingest is entitled to have an opinion about.
        """
        ingest_launch_manifest(
            tooling, _write(tmp_path, [_profile(reasoning_parser=None)])
        )
        assert tooling.get_instance("vllm-x").reasoning_parser == "none"

        ingest_launch_manifest(
            tooling, _write(tmp_path, [_profile(reasoning_parser="UNRECORDED")])
        )
        # Untouched, not cleared: the manifest said nothing, so the ingest
        # said nothing.
        assert tooling.get_instance("vllm-x").reasoning_parser == "none"

    def test_an_unrecorded_column_is_reported_as_skipped(self, tooling, tmp_path):
        """Not written is not the same as not heard: the report names every
        column the manifest was silent about, so a gap stays a stated fact."""
        report = ingest_launch_manifest(
            tooling, _write(tmp_path, [_profile()])
        )
        skipped = report.results[0].unrecorded_skipped
        assert "chat_template" in skipped
        assert "served_model_name" in skipped
        # ...and never a column it did evidence.
        assert "dtype" not in skipped

    def test_an_operator_value_survives_an_unrecorded_column(self, tmp_path):
        """The regression D7 exists to stop. Before this, a re-ingest erased
        every operator value in a column the freeze happens to be silent
        about -- which is exactly how WO-3-B1b's dev re-ingest wiped two rows'
        ports. M7 fixed that one column; this fixes the rule."""
        db = tmp_path / "operator.db"
        apply_registry_migrations(db)
        with RegistryStore(db) as store:
            store.add_instance(_row(
                chat_template="operator-chosen.jinja",
                served_model_name="operator-name",
            ))
            ingest_launch_manifest(
                RegistryTooling(store), _write(tmp_path, [_profile()])
            )
            row = store.get_instance("vllm-x")
        assert row.chat_template == "operator-chosen.jinja"
        assert row.served_model_name == "operator-name"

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

    def test_other_launch_scalars_go_to_the_runtime_namespace_verbatim(
        self, tooling, tmp_path
    ):
        ingest_launch_manifest(tooling, _write(tmp_path, [_profile()]))
        flags = json.loads(tooling.get_instance("vllm-x").cli_flags)
        assert flags == {"runtime": {"enable_auto_tool_choice": True}}
        # UNRECORDED never becomes a flag.
        assert "tensor_parallel_size" not in flags["runtime"]

    def test_a_negative_mount_assertion_is_not_a_mount(self, tooling, tmp_path):
        """Base manifest L57-58 uses the mounts mapping for the negative
        assertion `external_tiktoken_cache: false`. Admitting it would make
        container.mounts polymorphic (str | bool) to say something the map
        already says by not containing the entry."""
        report = ingest_launch_manifest(tooling, _write(tmp_path, [
            _profile(mounts={"external_tiktoken_cache": False}),
        ]))
        flags = json.loads(tooling.get_instance("vllm-x").cli_flags)
        assert "container" not in flags
        assert "launch.mounts.external_tiktoken_cache" in (
            report.written[0].not_persisted
        )

    def test_an_evidenced_port_is_never_written(self, tooling, tmp_path):
        """BL-050 AP-3 WO-3-B1b M7. The row starts on the operator's 8001 and
        the manifest evidences 8101; the operator's value must survive.

        This is the exact regression that made M7 a scope amendment: the
        WO-3-B1b dev re-ingest silently moved a PL-ruled 8001 to the
        manifest's 8101, so a ruling applied to the row did not survive the
        next ingest.
        """
        ingest_launch_manifest(
            tooling, _write(tmp_path, [_profile(endpoint_port=8101)])
        )
        row = tooling.get_instance("vllm-x")
        assert row.port == 8001
        assert row.endpoint == "http://127.0.0.1:8001"
        assert row.health_url == "http://127.0.0.1:8001/v1/models"

    def test_an_evidenced_port_is_reported_as_projection_evidence(
        self, tooling, tmp_path
    ):
        """Not written is not the same as not heard. The manifest still gets
        to say what the freeze observed; it just is not authority over what
        the row serves on now."""
        report = ingest_launch_manifest(
            tooling, _write(tmp_path, [_profile(endpoint_port=8101)])
        )
        written = report.written[0]
        assert written.projection_evidence.get("endpoint_port") == 8101
        assert "endpoint_port" not in written.cli_flag_keys
        assert not any("endpoint_port" in item for item in written.unmapped)

    def test_an_unrecorded_port_does_not_null_the_operator_value(
        self, tooling, tmp_path
    ):
        """The other half, and the more dangerous one: UNRECORDED used to
        mean "NULL the column", which would have erased the port and both
        URLs on every profile the freeze never recorded one for."""
        ingest_launch_manifest(tooling, _write(tmp_path, [_profile()]))
        row = tooling.get_instance("vllm-x")
        assert row.port == 8001
        assert row.endpoint == "http://127.0.0.1:8001"
        assert row.health_url == "http://127.0.0.1:8001/v1/models"

    def test_a_reingest_over_operator_ports_writes_nothing_at_all(
        self, tooling, tmp_path
    ):
        """The property M7 is really after: an ingest run against rows whose
        ports the operator has set issues no write for them. Asserted through
        the report's own accounting, so it cannot pass by the columns
        happening to match."""
        manifest = _write(tmp_path, [_profile(endpoint_port=8101)])
        ingest_launch_manifest(tooling, manifest)
        before = tooling.get_instance("vllm-x")
        report = ingest_launch_manifest(tooling, manifest)
        after = tooling.get_instance("vllm-x")

        assert report.unchanged and not report.written
        for column in ("port", "endpoint", "health_url"):
            assert getattr(after, column) == getattr(before, column)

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

    def test_cli_flags_is_not_written_when_nothing_is_evidenced(
        self, tooling, tmp_path
    ):
        """Ruling F4 (BL-050 AP-X): NO WRITE, not `{}`.

        An empty result means no evidenced `launch.*` key contributed -- the
        absence of evidence. Writing `{}` for it makes the ingest delete an
        operator's curated flags on a profile it has nothing to say about,
        which is the same class of error as writing NULL over an unevidenced
        column. Every launch key below is either UNRECORDED, column-mapped, or
        on the not-persisted list, so nothing reaches cli_flags.
        """
        curated = '{"runtime": {"--enforce-eager": true}}'
        tooling.update_instance("vllm-x", cli_flags=curated)

        empty = _profile(
            command="vllm serve",              # not persisted
            max_model_len=131072,              # -> context_max_technical
            gpu_memory_utilization="UNRECORDED",
            kv_cache_dtype="UNRECORDED",
            dtype="UNRECORDED",
            tool_parser="UNRECORDED",
            reasoning_parser="UNRECORDED",
            chat_template="UNRECORDED",
            served_model_name="UNRECORDED",
            endpoint_port="UNRECORDED",
            enable_auto_tool_choice="UNRECORDED",
            tensor_parallel_size="UNRECORDED",
        )
        ingest_launch_manifest(tooling, _write(tmp_path, [empty]))

        assert tooling.get_instance("vllm-x").cli_flags == curated

    def test_cli_flags_is_still_written_when_something_is_evidenced(
        self, tooling, tmp_path
    ):
        """The other side of F4, so the rule cannot pass by never writing.

        One evidenced runtime flag is enough, and it REPLACES the curated
        value -- the ingest is authority for cli_flags whenever it has
        evidence, and only silent when it has none.
        """
        tooling.update_instance(
            "vllm-x", cli_flags='{"runtime": {"--enforce-eager": true}}'
        )
        ingest_launch_manifest(tooling, _write(tmp_path, [_profile()]))

        after = json.loads(tooling.get_instance("vllm-x").cli_flags)
        assert "--enforce-eager" not in after.get("runtime", {})
        assert after["runtime"]["enable_auto_tool_choice"] is True

    def test_a_ui_value_column_is_never_written(self, tooling, tmp_path):
        """The ingest is authority for launch facts it evidences and for
        nothing else. `worker_context_ui_value` is worker-governance truth
        with its own writer; a manifest run must leave the operator's value
        exactly where it found it.

        Until migration 012 this was asserted on max_context_ui_value, one of
        the five retired RuntimeLaunch columns. Those are gone, so the claim
        moved to the one `_ui_value` column that survived — the ingest names
        none of them, and that is the property under test.
        """
        ingest_launch_manifest(tooling, _write(tmp_path, [_profile()]))
        assert tooling.get_instance("vllm-x").worker_context_ui_value == 4096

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
        assert "served_model_name" in worklist
        # ...and never a column the ingest just populated.
        assert "dtype" not in worklist
        # M4: chat_template left the revision field set, and the worklist is
        # derived from it -- so a NULL chat_template is no longer an AP-5 task.
        # It is still written when the manifest evidences it; it is simply not
        # a thing a generated Spec can be missing.
        assert "chat_template" not in worklist
        # `port` is generator-relevant, so a NULL one is still worklisted --
        # but the fixture row carries the operator's 8001 and the ingest no
        # longer clears it (M7), so it is not outstanding here.
        assert "port" not in worklist

    def test_a_null_port_is_still_worklisted(self, tmp_path):
        """M7 stopped the ingest *writing* port. It did not stop it *asking*:
        a row with no port cannot be generated, and the worklist is where the
        operator learns that."""
        db = tmp_path / "noport.db"
        apply_registry_migrations(db)
        with RegistryStore(db) as store:
            store.add_instance(_row(port=None, endpoint=None, health_url=None))
            report = ingest_launch_manifest(
                RegistryTooling(store), _write(tmp_path, [_profile()])
            )
        assert "port" in report.written[0].resolution_required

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

    def test_model_native_max_position_embeddings_is_not_persisted(
        self, tooling, tmp_path
    ):
        """BL-050 AP-3 WO-3-B1b (D3, ruling F4). It is a property of the
        MODEL — the checkpoint's own positional-embedding ceiling — not a
        launch argument: no runtime takes it on a command line, and both
        emitters already refuse to project it. WO-2-B4 filed it under
        `cli_flags.runtime`, where it read as a serve flag nobody emits and
        had to be excluded again downstream, surfacing through the TensorRT
        generator's `notes` channel on every run.

        Reported, never silently dropped: "not stored" stays a stated fact.
        """
        report = ingest_launch_manifest(
            tooling,
            _write(tmp_path, [_profile(model_native_max_position_embeddings=40960)]),
        )
        written = report.written[0]
        assert "launch.model_native_max_position_embeddings" in written.not_persisted
        assert "model_native_max_position_embeddings" not in written.cli_flags_after
        assert (
            "model_native_max_position_embeddings" not in written.cli_flag_keys
        )
        # Never quietly promoted to unmapped-escalate either.
        assert not any(
            "model_native_max_position_embeddings" in item
            for item in written.unmapped
        )

    def test_the_operational_ceiling_beside_it_is_still_persisted(
        self, tooling, tmp_path
    ):
        """The manifest states both facts side by side. Dropping the model
        property must not take the operational ceiling with it — that one is
        a launch fact and lands in `context_max_technical`."""
        ingest_launch_manifest(
            tooling,
            _write(tmp_path, [_profile(
                model_native_max_position_embeddings=40960,
                max_model_len=40960,
            )]),
        )
        assert tooling.get_instance("vllm-x").context_max_technical == 40960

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

    def test_the_three_report_classes_say_three_different_things(self, tmp_path):
        """`written` / `unrecorded_skipped` / `not_persisted` are not degrees
        of the same thing:

            written             the manifest stated it and the Registry holds it
            unrecorded_skipped  the manifest was silent; nothing was written
            not_persisted       the manifest stated it and the Registry
                                deliberately does not store it

        Collapsing the middle one into either neighbour is what let an
        evidence gap read as a schema decision.
        """
        db = tmp_path / "stale.db"
        apply_registry_migrations(db)
        with RegistryStore(db) as store:
            store.add_instance(_row(chat_template="legacy-template.jinja"))
            report = ingest_launch_manifest(
                RegistryTooling(store), _write(tmp_path, [_profile()])
            )
            row = store.get_instance("vllm-x")
        result = report.written[0]

        assert result.written["model_revision"] == "abc123"
        assert "chat_template" in result.unrecorded_skipped
        assert "launch.command" in result.not_persisted
        # Nothing is in two classes at once.
        assert not set(result.written) & set(result.unrecorded_skipped)
        # `nulled` is now empty by construction: the ingest no longer clears a
        # column on silence, so there is nothing for it to report.
        assert result.nulled == ()
        # The stale value is still there, and the worklist is what says so.
        assert row.chat_template == "legacy-template.jinja"
        assert "served_model_name" in result.resolution_required


# =====================================================================
# Evidence overlay (BL-050 AP-2 WO-2-B2b)
# =====================================================================

def _addendum(tmp_path, profiles, name="addendum.yaml", common_frame=None):
    path = tmp_path / name
    document = {"schema_version": "0.1", "profiles": profiles}
    if common_frame is not None:
        document["target_common_frame"] = common_frame
    path.write_text(yaml.safe_dump(document), encoding="utf-8")
    return path


def _frame(client_id="c1", **mounts):
    """A target_common_frame whose mounts carry the mandatory provenance."""
    return {
        "client_id": client_id,
        "mounts": {
            name: {"value": spec, "source": "INSPECT+PRP"}
            for name, spec in mounts.items()
        },
    }


def _overlay(**launch) -> dict:
    return {"profile_key": "vllm-x", "launch": launch}


class TestOverlayMerge:
    """The overlay is additive evidence recovered after the base manifest was
    frozen. It fills UNRECORDED facts and may never override the base."""

    def test_overlay_fills_an_unrecorded_fact(self, tooling, tmp_path):
        ingest_launch_manifest(
            tooling, _write(tmp_path, [_profile()]),
            addendum_path=_addendum(tmp_path, [_overlay(
                served_model_name={"value": "openai/gpt-oss-120b",
                                   "source": "INSPECT"},
            )]),
        )
        assert tooling.get_instance("vllm-x").served_model_name == (
            "openai/gpt-oss-120b"
        )

    def test_base_wins_when_it_is_evidenced_and_agrees(self, tooling, tmp_path):
        report = ingest_launch_manifest(
            tooling, _write(tmp_path, [_profile()]),
            addendum_path=_addendum(tmp_path, [_overlay(
                dtype={"value": "bfloat16", "source": "E3"},
            )]),
        )
        assert tooling.get_instance("vllm-x").dtype == "bfloat16"
        assert report.written[0].sources["dtype"] == "BASE"

    def test_disagreement_refuses_the_profile(self, tooling, tmp_path):
        """An overlay that contradicts the frozen manifest is a governance
        problem, not a merge problem: neither side may silently win."""
        report = ingest_launch_manifest(
            tooling, _write(tmp_path, [_profile()]),
            addendum_path=_addendum(tmp_path, [_overlay(
                dtype={"value": "float16", "source": "E3"},
            )]),
        )
        assert not report.ok
        assert "OVERLAY_CONFLICT" in report.refused[0].reason
        assert tooling.get_instance("vllm-x").dtype is None

    def test_overlay_for_a_non_frozen_profile_is_refused(self, tooling, tmp_path):
        report = ingest_launch_manifest(
            tooling, _write(tmp_path, [_profile()]),
            addendum_path=_addendum(tmp_path, [
                {"profile_key": "not-in-base",
                 "launch": {"dtype": {"value": "x", "source": "E3"}}},
            ]),
        )
        assert not report.ok
        assert any(r.profile_key == "not-in-base" for r in report.refused)

    def test_sources_are_reported_per_key(self, tooling, tmp_path):
        report = ingest_launch_manifest(
            tooling, _write(tmp_path, [_profile()]),
            addendum_path=_addendum(tmp_path, [_overlay(
                served_model_name={"value": "srv", "source": "INSPECT"},
                trust_remote_code={"value": True, "source": "E3"},
            )]),
        )
        sources = report.written[0].sources
        assert sources["served_model_name"] == "OVERLAY:INSPECT"
        assert sources["trust_remote_code"] == "OVERLAY:E3"

    def test_entry_without_a_source_is_refused(self, tooling, tmp_path):
        """An overlay value with no provenance is indistinguishable from a
        guess, which is the one thing this file must not contain."""
        with pytest.raises(ManifestIngestError, match="source"):
            ingest_launch_manifest(
                tooling, _write(tmp_path, [_profile()]),
                addendum_path=_addendum(tmp_path, [_overlay(
                    dtype={"value": "float16"},
                )]),
            )

    def test_no_addendum_behaves_exactly_as_before(self, tooling, tmp_path):
        report = ingest_launch_manifest(tooling, _write(tmp_path, [_profile()]))
        assert report.ok
        assert report.written[0].sources == {}

    def test_projection_evidence_is_reported_never_written(self, tooling, tmp_path):
        """Flag FORMS describe how a fact reaches a command line. They are
        WO-2-B3's input, not Registry columns."""
        report = ingest_launch_manifest(
            tooling, _write(tmp_path, [_profile()]),
            addendum_path=_addendum(tmp_path, [_overlay(
                revision_flag_form={"value": "--hf_revision", "source": "INSPECT"},
                parser_flag_forms={"value": {"tool_parser": "--tool_parser"},
                                   "source": "INSPECT"},
            )]),
        )
        result = report.written[0]
        assert result.projection_evidence["revision_flag_form"] == "--hf_revision"
        flags = json.loads(tooling.get_instance("vllm-x").cli_flags)
        assert "revision_flag_form" not in flags.get("runtime", {})


class TestCliFlagsNamespaces:

    def test_container_mounts_land_in_the_container_namespace(
        self, tooling, tmp_path
    ):
        ingest_launch_manifest(
            tooling, _write(tmp_path, [_profile()]),
            addendum_path=_addendum(tmp_path, [_overlay(
                mounts={"value": {"hf_cache": "/host/cache:/root/.cache"},
                        "source": "INSPECT"},
            )]),
        )
        flags = json.loads(tooling.get_instance("vllm-x").cli_flags)
        assert flags["container"]["mounts"] == {
            "hf_cache": "/host/cache:/root/.cache"
        }
        assert "mounts" not in flags["runtime"]

    def test_environment_carries_values_into_container_env(
        self, tooling, tmp_path
    ):
        """WO-5-B0 M1. A non-secret env value IS the launch fact: the old
        names-only rule emitted `--env TIKTOKEN_RS_CACHE_DIR` with nothing
        behind it, because no device sets that variable."""
        ingest_launch_manifest(
            tooling, _write(tmp_path, [_profile()]),
            addendum_path=_addendum(tmp_path, [_overlay(
                environment={"value": {"MY_CACHE_DIR": "/x", "OTHER_VAR": "y"},
                             "source": "INSPECT"},
            )]),
        )
        flags = json.loads(tooling.get_instance("vllm-x").cli_flags)
        assert flags["container"]["env"] == {
            "MY_CACHE_DIR": "/x", "OTHER_VAR": "y",
        }
        assert "env_names" not in flags["container"]

    def test_a_secret_named_variable_refuses_the_profile(
        self, tooling, tmp_path
    ):
        """Fail-closed. Under the names-only rule dropping it was safe: no
        value existed to leak. This shape holds values, so a secret name means
        the evidence file itself contains a credential."""
        report = ingest_launch_manifest(
            tooling, _write(tmp_path, [_profile()]),
            addendum_path=_addendum(tmp_path, [_overlay(
                environment={"value": {"HF_TOKEN": "x", "PLAIN_VAR": "y"},
                             "source": "INSPECT"},
            )]),
        )
        assert not report.ok
        assert "SECRET_IN_ENVIRONMENT" in report.refused[0].reason
        # Nothing was written at all -- not even the innocent half. A partial
        # ingest here would leave a row the manifest never described.
        assert "PLAIN_VAR" not in (tooling.get_instance("vllm-x").cli_flags or "")

    def test_a_non_string_environment_value_refuses(self, tooling, tmp_path):
        """The value is rendered verbatim into a shell command line; there is
        no safe coercion from 1 or True to guess at."""
        report = ingest_launch_manifest(
            tooling, _write(tmp_path, [_profile()]),
            addendum_path=_addendum(tmp_path, [_overlay(
                environment={"value": {"OFFLINE": 1}, "source": "INSPECT"},
            )]),
        )
        assert not report.ok
        assert "must be strings" in report.refused[0].reason

    def test_an_empty_environment_writes_no_env_key(self, tooling, tmp_path):
        """`environment: {}` is evidenced absence -- the freeze saw only the
        secret name it does not record. It must not create an empty mapping."""
        ingest_launch_manifest(
            tooling, _write(tmp_path, [_profile()]),
            addendum_path=_addendum(tmp_path, [_overlay(
                environment={"value": {}, "source": "INSPECT"},
            )]),
        )
        flags = json.loads(tooling.get_instance("vllm-x").cli_flags)
        assert "env" not in flags.get("container", {})

    def test_empty_namespaces_are_omitted(self, tooling, tmp_path):
        profile = _profile()
        del profile["launch"]["enable_auto_tool_choice"]
        ingest_launch_manifest(tooling, _write(tmp_path, [profile]))
        assert tooling.get_instance("vllm-x").cli_flags == "{}"

    def test_old_flat_keys_are_replaced_on_reingest(self, tooling, tmp_path):
        """A row carrying WO-2-B2's flat shape must come out namespaced, not
        merged with its own history."""
        tooling.update_instance("vllm-x", cli_flags="{}")
        ingest_launch_manifest(tooling, _write(tmp_path, [_profile()]))
        flags = json.loads(tooling.get_instance("vllm-x").cli_flags)
        assert set(flags) <= {"runtime", "container"}


# =====================================================================
# Target common frame + historical mounts (BL-050 AP-5 WO-5-B0 M1)
# =====================================================================

def _mounts(tooling, key="vllm-x") -> dict:
    return json.loads(
        tooling.get_instance(key).cli_flags or "{}"
    ).get("container", {}).get("mounts", {})


class TestTargetCommonFrame:
    """Target anatomy, applied per client. The three rows that reached AP-5
    with no HF-cache mount are exactly the three whose freeze recorded no
    mounts at all, so the frame has to reach a profile the overlay says
    nothing about -- that is the case that matters, not the merge."""

    HF = "/home/gepetto/trtllm/hf-cache:/root/.cache/huggingface"

    def test_frame_reaches_a_profile_with_no_mount_evidence(
        self, tooling, tmp_path
    ):
        ingest_launch_manifest(
            tooling, _write(tmp_path, [_profile()]),
            addendum_path=_addendum(
                tmp_path, [_overlay()],
                common_frame=_frame("internal_2", hf_cache=self.HF),
            ),
        )
        assert _mounts(tooling) == {"hf_cache": self.HF}

    def test_frame_reaches_a_profile_with_no_overlay_entry_at_all(
        self, tooling, tmp_path
    ):
        """The strongest form: nothing in the addendum names this profile."""
        ingest_launch_manifest(
            tooling, _write(tmp_path, [_profile()]),
            addendum_path=_addendum(
                tmp_path, [{"profile_key": "vllm-x", "launch": {}}],
                common_frame=_frame("internal_2", hf_cache=self.HF),
            ),
        )
        assert _mounts(tooling) == {"hf_cache": self.HF}

    def test_another_clients_frame_is_not_applied(self, tooling, tmp_path):
        """Scope is the whole point of carrying a client_id."""
        ingest_launch_manifest(
            tooling, _write(tmp_path, [_profile()]),
            addendum_path=_addendum(
                tmp_path, [_overlay()],
                common_frame=_frame("some_other_client", hf_cache=self.HF),
            ),
        )
        assert _mounts(tooling) == {}

    def test_profile_mounts_union_with_the_frame(self, tooling, tmp_path):
        ingest_launch_manifest(
            tooling, _write(tmp_path, [_profile()]),
            addendum_path=_addendum(
                tmp_path,
                [_overlay(mounts={"value": {"tiktoken": "/host/tk:/tk"},
                                  "source": "INSPECT"})],
                common_frame=_frame("internal_2", hf_cache=self.HF),
            ),
        )
        assert _mounts(tooling) == {
            "hf_cache": self.HF, "tiktoken": "/host/tk:/tk",
        }

    def test_the_same_mount_stated_twice_is_not_a_conflict(
        self, tooling, tmp_path
    ):
        """The expected case: a profile that ran on this target necessarily
        shows the target's own bind in its freeze evidence."""
        ingest_launch_manifest(
            tooling, _write(tmp_path, [_profile()]),
            addendum_path=_addendum(
                tmp_path,
                [_overlay(mounts={"value": {"hf_cache": self.HF},
                                  "source": "INSPECT"})],
                common_frame=_frame("internal_2", hf_cache=self.HF),
            ),
        )
        assert _mounts(tooling) == {"hf_cache": self.HF}

    def test_the_same_key_with_a_different_value_refuses(
        self, tooling, tmp_path
    ):
        """Two answers about one target. Neither side may quietly win, which
        is why the merge order is not load-bearing."""
        report = ingest_launch_manifest(
            tooling, _write(tmp_path, [_profile()]),
            addendum_path=_addendum(
                tmp_path,
                [_overlay(mounts={
                    "value": {"hf_cache": "/elsewhere:/root/.cache"},
                    "source": "INSPECT"})],
                common_frame=_frame("internal_2", hf_cache=self.HF),
            ),
        )
        assert not report.ok
        assert "MOUNT_CONFLICT" in report.refused[0].reason
        assert _mounts(tooling) == {}

    def test_a_frame_without_a_client_id_refuses_the_run(self, tooling, tmp_path):
        """An unscoped frame would silently reach every client."""
        frame = _frame("internal_2", hf_cache=self.HF)
        del frame["client_id"]
        with pytest.raises(ManifestIngestError, match="client_id"):
            ingest_launch_manifest(
                tooling, _write(tmp_path, [_profile()]),
                addendum_path=_addendum(
                    tmp_path, [_overlay()], common_frame=frame,
                ),
            )

    def test_a_frame_mount_without_provenance_refuses(self, tooling, tmp_path):
        """Target-level facts are as provenanced as per-profile ones."""
        with pytest.raises(ManifestIngestError, match="source"):
            ingest_launch_manifest(
                tooling, _write(tmp_path, [_profile()]),
                addendum_path=_addendum(
                    tmp_path, [_overlay()],
                    common_frame={"client_id": "internal_2",
                                  "mounts": {"hf_cache": {"value": self.HF}}},
                ),
            )

    def test_no_frame_leaves_behaviour_unchanged(self, tooling, tmp_path):
        ingest_launch_manifest(
            tooling, _write(tmp_path, [_profile()]),
            addendum_path=_addendum(tmp_path, [_overlay(
                mounts={"value": {"hf_cache": self.HF}, "source": "INSPECT"},
            )]),
        )
        assert _mounts(tooling) == {"hf_cache": self.HF}


class TestHistoricalMounts:
    """Observed at freeze time, deliberately not carried forward. The live
    case is trt-qwen30b's `/tmp/bl052-qwen3-30b-a3b.yaml`, whose host file no
    longer exists -- docker would bind an empty directory over it."""

    GONE = "/tmp/gone.yaml:/tmp/x:ro"

    def _run(self, tooling, tmp_path, **extra):
        return ingest_launch_manifest(
            tooling, _write(tmp_path, [_profile()]),
            addendum_path=_addendum(tmp_path, [_overlay(
                historical_mounts={"value": {"llm_api_config": self.GONE},
                                   "source": "INSPECT"},
            )], **extra),
        )

    def test_historical_mounts_are_never_projected(self, tooling, tmp_path):
        self._run(tooling, tmp_path)
        assert _mounts(tooling) == {}
        assert "/tmp/gone.yaml" not in (
            tooling.get_instance("vllm-x").cli_flags or ""
        )

    def test_they_are_reported_by_name(self, tooling, tmp_path):
        """A silent drop would read as a gap someone later 'fixes' by
        re-adding a dead host path."""
        report = self._run(tooling, tmp_path)
        assert any(
            "HISTORICAL_NOT_PROJECTED" in item and "llm_api_config" in item
            for item in report.results[0].not_persisted
        )

    def test_they_do_not_land_in_unmapped(self, tooling, tmp_path):
        """Before M1 the key fell through to `unmapped`, which says 'no rule
        for this' -- the opposite of a stated decision."""
        report = self._run(tooling, tmp_path)
        assert not any(
            "historical" in item for item in report.results[0].unmapped
        )

    def test_a_historical_mount_does_not_conflict_with_a_live_one(
        self, tooling, tmp_path
    ):
        """It is not a mount at all, so it cannot disagree with the frame."""
        hf = TestTargetCommonFrame.HF
        report = ingest_launch_manifest(
            tooling, _write(tmp_path, [_profile()]),
            addendum_path=_addendum(
                tmp_path,
                [_overlay(historical_mounts={
                    "value": {"hf_cache": "/old:/root/.cache"},
                    "source": "INSPECT"})],
                common_frame=_frame("internal_2", hf_cache=hf),
            ),
        )
        assert report.ok
        assert _mounts(tooling) == {"hf_cache": hf}


class TestCliFlagsValidator:
    """The shape is enforced on the write path, not merely produced by the
    ingest: cli_flags is a free-form JSON column and the next writer must
    not be able to reintroduce a flat key."""

    def test_flat_key_is_rejected_by_the_write_path(self, tooling):
        with pytest.raises(Exception, match="CLI_FLAGS_SHAPE_ERROR"):
            tooling.update_instance(
                "vllm-x", cli_flags=json.dumps({"max_batch_size": 1})
            )

    def test_secret_env_name_is_rejected_by_the_write_path(self, tooling):
        with pytest.raises(Exception, match="credential"):
            tooling.update_instance(
                "vllm-x",
                cli_flags=json.dumps(
                    {"container": {"env_names": ["AWS_SECRET_ACCESS"]}}
                ),
            )

    def test_the_namespaced_shape_is_accepted(self, tooling):
        payload = json.dumps(
            {"container": {"mounts": {"a": "b:c"}}, "runtime": {"x": 1}}
        )
        assert tooling.update_instance("vllm-x", cli_flags=payload)

    def test_empty_object_is_accepted(self, tooling):
        assert tooling.update_instance("vllm-x", cli_flags="{}")

    # --- container.env (BL-050 AP-5 WO-5-B0 M2) ---------------------------

    def test_container_env_is_accepted(self, tooling):
        payload = json.dumps(
            {"container": {"env": {"TIKTOKEN_RS_CACHE_DIR": "/tiktoken-cache"}}}
        )
        assert tooling.update_instance("vllm-x", cli_flags=payload)

    def test_container_env_values_must_be_strings(self, tooling):
        with pytest.raises(Exception, match="NAME -> value"):
            tooling.update_instance(
                "vllm-x",
                cli_flags=json.dumps({"container": {"env": {"OFFLINE": 1}}}),
            )

    def test_container_env_must_be_a_mapping(self, tooling):
        with pytest.raises(Exception, match="NAME -> value"):
            tooling.update_instance(
                "vllm-x",
                cli_flags=json.dumps({"container": {"env": ["NAME=value"]}}),
            )

    def test_a_secret_name_in_container_env_is_rejected(self, tooling):
        """Stricter than env_names, and deliberately: this shape holds the
        VALUE, so a secret name here is a credential in the Registry."""
        with pytest.raises(Exception, match="credential"):
            tooling.update_instance(
                "vllm-x",
                cli_flags=json.dumps({"container": {"env": {"HF_TOKEN": "hf_x"}}}),
            )

    def test_env_and_env_names_may_not_overlap(self, tooling):
        """Both projections at once emit `--env NAME` and `--env NAME=value`
        for one variable; which docker keeps is an ordering accident."""
        with pytest.raises(Exception, match="never both"):
            tooling.update_instance(
                "vllm-x",
                cli_flags=json.dumps({"container": {
                    "env": {"CACHE_DIR": "/x"},
                    "env_names": ["CACHE_DIR"],
                }}),
            )

    def test_env_and_env_names_may_coexist_on_different_names(self, tooling):
        payload = json.dumps({"container": {
            "env": {"CACHE_DIR": "/x"},
            "env_names": ["OTHER_VAR"],
        }})
        assert tooling.update_instance("vllm-x", cli_flags=payload)

    def test_an_unknown_container_key_is_still_rejected(self, tooling):
        """Adding `env` widened the allow-list; it did not open it."""
        with pytest.raises(Exception, match="unknown container key"):
            tooling.update_instance(
                "vllm-x",
                cli_flags=json.dumps({"container": {"envs": {"A": "b"}}}),
            )


class TestOverlayIdempotency:

    def test_second_run_with_overlay_writes_nothing(self, tooling, tmp_path):
        manifest = _write(tmp_path, [_profile()])
        addendum = _addendum(tmp_path, [_overlay(
            served_model_name={"value": "srv", "source": "INSPECT"},
            mounts={"value": {"hf_cache": "/a:/b"}, "source": "INSPECT"},
        )])
        first = ingest_launch_manifest(
            tooling, manifest, addendum_path=addendum)
        second = ingest_launch_manifest(
            tooling, manifest, addendum_path=addendum)
        assert len(first.written) == 1
        assert len(second.written) == 0
        assert len(second.unchanged) == 1

    def test_an_overlay_port_is_projection_evidence_not_a_write(
        self, tooling, tmp_path
    ):
        """M7 covers base *and* overlay. The overlay is where the 8102/8103
        values that overwrote the operator's ports actually came from, so
        leaving this path writing would have fixed nothing."""
        report = ingest_launch_manifest(
            tooling, _write(tmp_path, [_profile()]),
            addendum_path=_addendum(tmp_path, [_overlay(
                endpoint_port={"value": 8103, "source": "INSPECT"},
            )]),
        )
        row = tooling.get_instance("vllm-x")
        assert row.port == 8001
        assert row.endpoint == "http://127.0.0.1:8001"
        assert row.health_url == "http://127.0.0.1:8001/v1/models"
        assert report.written[0].projection_evidence["endpoint_port"] == 8103


# === BL-149 AP-3: duplicate keys in frozen launch truth ===

def test_load_manifest_refuses_a_duplicate_key(tmp_path):
    """Owner semantics unchanged: `yaml.YAMLError` still becomes `ManifestIngestError`.

    This path writes frozen launch truth onto canonical Registry rows, so a
    silently overridden value becomes canonical state under a `FROZEN` label.
    """
    p = tmp_path / "manifest.yaml"
    p.write_text(
        "profiles:\n"
        "  - profile_key: p1\n"
        "    state: FROZEN\n"
        "    state: DRAFT\n",
        encoding="utf-8",
    )

    with pytest.raises(ManifestIngestError, match="manifest unreadable") as excinfo:
        load_manifest(p)
    assert "duplicate key 'state'" in str(excinfo.value)


def test_load_addendum_refuses_a_duplicate_key(tmp_path):
    """Same translation for the evidence overlay.

    The overlay exists so that every recovered value carries provenance; a
    duplicate silently rewrites the value or the `source` that vouches for it.
    """
    p = tmp_path / "addendum.yaml"
    p.write_text(
        "profiles:\n"
        "  - profile_key: p1\n"
        "    source: measured\n"
        "    source: guessed\n",
        encoding="utf-8",
    )

    with pytest.raises(ManifestIngestError, match="addendum unreadable") as excinfo:
        load_addendum(p)
    assert "duplicate key 'source'" in str(excinfo.value)
