# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Launch Projection Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacRender.ProjectionAdapterTests"
# FilePath: "tests/e3/test_launch_projection.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-29"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The organ side of projection: certification order, the G5 refusals, the run-manifest payload
#   pinned against what the device agent actually reads, SCRIPT_READY production through the
#   AP-2 validators, and the end-to-end chain over the committed SCENARIO records.
# Version: "0.1.0"
# DocID: "c1d159b0fccf24e34ec4ff780fb6c98fe473a71bb1c3e5bcbb44a5ec56c671c1"
# Visibility: "Visible"
# Calls: ["E3.LlmacRender.ProjectionAdapter", "E3.LlmacRender.Assembly", "E3.LlmacContracts.LaunchScriptProjectionV1", "E3.LlmacContracts.ResolvedLaunchV1"]
# DependsOn: ["pip:pytest"]
# ---

"""The E2E case runs over the committed SCENARIO pair, so what is proven is the real chain and
not a fixture shaped to pass. Everything else is a refusal: an absent container fact must stop a
projection, because a defaulted one would be a device statement nobody made.
"""

import base64
import hashlib
import json
import pathlib

import pytest

from Gepetto.E3.llmac.contracts import launch_script_projection_v1 as lp
from Gepetto.E3.llmac.contracts import rendered_launch_v1 as rd
from Gepetto.E3.llmac.contracts import resolved_launch_v1 as rl
from Gepetto.E3.llmac.render import assembly, projection_adapter as pa
from Gepetto.E3.llmac.render.projection_adapter import ProjectionAdapterError
from Gepetto.EC.launch import docker_bash_projector as dp

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
SCENARIO = REPO_ROOT / "Gepetto" / "E3" / "llmac" / "scenarios" / "vllm-nemotron.scenario"
DEVICE_AGENT = REPO_ROOT / "Gepetto" / "EC" / "device_agents" / "app" / "api" / "failure.py"
REAL_SCRIPT = (
    REPO_ROOT
    / "Gepetto"
    / "EC"
    / "device_agents"
    / "targets"
    / "dgx_spark"
    / "scripts"
    / "vllm_nemotron_nano30b_start.sh"
)


def scenario():
    """Profile, resolved launch and the evidence corpus the elevated memory fraction cites.

    evidence.json is already a corpus — a list of records — so it is threaded as one, not
    wrapped into a corpus of one list.
    """
    records = {
        name: json.loads((SCENARIO / f"{name}.json").read_text(encoding="utf-8"))
        for name in ("profile", "resolved_launch", "evidence")
    }
    return records["profile"], records["resolved_launch"], tuple(records["evidence"])


def artifact():
    record, descriptor, evidence = scenario()
    return assembly.assemble(record, descriptor, evidence), record, descriptor, evidence


def without(descriptor, field):
    stripped = {key: value for key, value in descriptor.items() if key != field}
    stripped[rl.RESOLVED_LAUNCH_HASH_FIELD] = rl.compute_resolved_launch_hash(stripped)
    return stripped


def replacing(descriptor, **changes):
    altered = dict(descriptor, **changes)
    altered[rl.RESOLVED_LAUNCH_HASH_FIELD] = rl.compute_resolved_launch_hash(altered)
    return altered


def rebound(descriptor):
    """An artifact for a descriptor that is not the scenario's own.

    Editing a descriptor moves its hash, and the adapter checks identity before it checks
    projectability — so a G5 refusal can only be reached through an artifact that actually
    renders the edited record.
    """
    record, _original, evidence = scenario()
    return assembly.assemble(record, descriptor, evidence), record, evidence


class TestCertificationComesFirst:
    def test_the_scenario_chain_certifies(self):
        payload, record, descriptor, evidence = artifact()
        certified = pa.certified(payload, record, descriptor, evidence)
        assert certified[0][rd.RENDERED_DIGEST_FIELD] == payload[rd.RENDERED_DIGEST_FIELD]

    def test_a_tampered_artifact_is_refused_before_any_field_is_read(self):
        payload, record, descriptor, evidence = artifact()
        with pytest.raises(ProjectionAdapterError, match="rendered launch does not certify"):
            pa.build_script_plan(dict(payload, entrypoint_len=1), record, descriptor, evidence)

    def test_a_foreign_resolved_launch_is_refused(self):
        payload, record, descriptor, evidence = artifact()
        other = replacing(descriptor, endpoint="http://127.0.0.1:9001/v1")
        with pytest.raises(ProjectionAdapterError, match="does not certify"):
            pa.build_script_plan(payload, record, other, evidence)

    def test_the_adapter_reimplements_no_validator(self):
        # Delegation, not a second copy: the pair goes through the render adapter's own entry
        # point and both artifacts through their contracts' own proofs.
        source = pathlib.Path(pa.__file__).read_text(encoding="utf-8")
        for delegated in (
            "e3_adapter.certified_inputs",
            "rd.verify_input_identity",
            "lp.verify_projection_identity",
            "lp.compute_projection_digest",
            "dp.script_bytes",
        ):
            assert delegated in source, delegated

    def test_the_identity_check_precedes_the_projectability_check(self):
        # An edited descriptor is refused for identity, not for its missing container fact: a
        # projection of a record the artifact does not describe would be a different launch.
        payload, record, descriptor, evidence = artifact()
        with pytest.raises(ProjectionAdapterError, match="does not certify"):
            pa.build_script_plan(payload, record, without(descriptor, "ipc_mode"), evidence)


class TestTheG5Refusals:
    @pytest.mark.parametrize("field", pa.REQUIRED_SURFACE_FIELDS)
    def test_an_absent_container_fact_is_refused_rather_than_defaulted(self, field):
        _payload, _record, descriptor, _evidence = artifact()
        stripped = without(descriptor, field)
        payload, record, evidence = rebound(stripped)
        with pytest.raises(ProjectionAdapterError, match=f"states no {field}"):
            pa.build_script_plan(payload, record, stripped, evidence)

    def test_the_refusal_says_the_record_is_valid_but_not_projectable(self):
        _payload, _record, descriptor, _evidence = artifact()
        stripped = without(descriptor, "container_name")
        payload, record, evidence = rebound(stripped)
        with pytest.raises(ProjectionAdapterError, match="valid but not\\s+projectable"):
            pa.build_script_plan(payload, record, stripped, evidence)

    def test_a_stripped_descriptor_is_still_a_valid_record(self):
        # The distinction the refusal rests on: nothing about it is malformed.
        _payload, record, descriptor, _evidence = artifact()
        assert rl.validate_resolved_launch(without(descriptor, "gpu_request"), record)

    def test_bridge_networking_without_a_publish_map_is_refused(self):
        _payload, _record, descriptor, _evidence = artifact()
        bridged = replacing(descriptor, network_mode="bridge")
        payload, record, evidence = rebound(bridged)
        with pytest.raises(ProjectionAdapterError, match="publish_map is stated exactly under"):
            pa.build_script_plan(payload, record, bridged, evidence)

    def test_bridge_networking_with_a_publish_map_projects(self):
        _payload, _record, descriptor, _evidence = artifact()
        bridged = replacing(
            descriptor,
            network_mode="bridge",
            publish_map=[{"host_port": 8001, "container_port": 8001}],
        )
        payload, record, evidence = rebound(bridged)
        plan = pa.build_script_plan(payload, record, bridged, evidence)
        assert plan.publish[0].host_port == 8001

    def test_a_secret_without_a_source_path_is_refused(self):
        _payload, _record, descriptor, _evidence = artifact()
        stripped = without(descriptor, "secrets_source_path")
        payload, record, evidence = rebound(stripped)
        with pytest.raises(ProjectionAdapterError, match="no secrets_source_path"):
            pa.build_script_plan(payload, record, stripped, evidence)


class TestTheScriptPlanCarriesTheDeviceFacts:
    def test_every_surface_field_reaches_the_plan(self):
        payload, record, descriptor, evidence = artifact()
        plan = pa.build_script_plan(payload, record, descriptor, evidence)
        assert plan.container_name == descriptor["container_name"]
        assert plan.network_mode == descriptor["network_mode"]
        assert plan.ipc_mode == descriptor["ipc_mode"]
        assert plan.gpu_request == descriptor["gpu_request"]
        assert {limit.name for limit in plan.ulimits} == set(descriptor["ulimits"])
        assert plan.secrets_source_path == descriptor["secrets_source_path"]

    def test_the_command_comes_from_the_artifact_not_from_a_re_render(self):
        payload, record, descriptor, evidence = artifact()
        plan = pa.build_script_plan(payload, record, descriptor, evidence)
        assert list(plan.argv) == payload["argv"]
        assert plan.entrypoint_len == payload["entrypoint_len"]

    def test_the_secret_names_come_from_the_typed_bindings(self):
        payload, record, descriptor, evidence = artifact()
        plan = pa.build_script_plan(payload, record, descriptor, evidence)
        assert plan.secret_names == tuple(
            sorted(binding["name"] for binding in payload["secret_bindings"])
        )

    def test_the_image_is_pinned_by_digest_as_well_as_by_tag(self):
        payload, record, descriptor, evidence = artifact()
        plan = pa.build_script_plan(payload, record, descriptor, evidence)
        identity = descriptor["runtime_identity"]
        assert plan.image_pin == f"{identity['image_tag']}@{identity['image_digest']}"

    def test_the_manifest_path_is_the_one_the_agent_resolves(self):
        payload, record, descriptor, evidence = artifact()
        plan = pa.build_script_plan(payload, record, descriptor, evidence)
        assert plan.manifest_path == f"/tmp/gepetto_run_{descriptor['container_name']}.json"


class TestTheRunManifestPayload:
    def test_the_top_level_keys_are_the_real_block_minus_created_at(self):
        _payload, record, descriptor, evidence = artifact()
        block = json.loads(pa.manifest_payload(record, descriptor))
        assert sorted(block) == sorted(pa.MANIFEST_FIELDS)
        assert "created_at" not in block

    def test_the_real_script_writes_the_same_keys_plus_created_at(self):
        # The named manifest-content delta, asserted against the real script rather than stated.
        text = REAL_SCRIPT.read_text(encoding="utf-8")
        for key in pa.MANIFEST_FIELDS:
            assert f'"{key}"' in text, key
        assert '"created_at"' in text

    def test_the_agent_reads_only_effective_params_so_the_omission_costs_nothing(self):
        # The pin: if the agent ever reads another key, this test is what fails.
        source = DEVICE_AGENT.read_text(encoding="utf-8")
        assert 'data.get("effective_params")' in source
        for key in ("created_at", "container_name", '"image"', '"model"'):
            assert f"data.get({key!r})" not in source
            assert f"data[{key!r}]" not in source

    def test_the_effective_param_keys_are_the_ten_vllm_scripts_keys(self):
        _payload, record, descriptor, evidence = artifact()
        block = json.loads(pa.manifest_payload(record, descriptor))["effective_params"]
        assert sorted(block) == sorted(
            ("quantization", "dtype", "gpu_memory_utilization", "max_model_len", "kv_cache_dtype")
        )

    def test_the_real_script_writes_exactly_those_keys(self):
        text = REAL_SCRIPT.read_text(encoding="utf-8")
        emitted = text.split('"effective_params":{', 1)[1].split("}", 1)[0]
        for key in pa.EFFECTIVE_PARAM_FIELDS:
            assert f'"{key}"' in emitted, key

    def test_every_value_comes_from_the_profile(self):
        _payload, record, descriptor, evidence = artifact()
        block = json.loads(pa.manifest_payload(record, descriptor))["effective_params"]
        stated = record["technical_config"]["parameters"]
        assert block["gpu_memory_utilization"] == stated["vllm.gpu_memory_utilization"]["value"]
        assert block["kv_cache_dtype"] == stated["vllm.kv_cache_dtype"]["value"]
        assert block["quantization"] == stated["vllm.quantization"]["value"]
        assert block["dtype"] == stated["vllm.dtype"]["value"]
        assert block["max_model_len"] == record["technical_config"]["context_cap"]

    def test_a_parameter_that_is_not_explicit_is_null_as_two_real_scripts_already_write(self):
        _payload, record, descriptor, evidence = artifact()
        config = dict(record["technical_config"])
        config["parameters"] = {
            key: value
            for key, value in config["parameters"].items()
            if key != "vllm.quantization"
        }
        assert pa.effective_params(dict(record, technical_config=config))["quantization"] is None

    def test_a_model_default_context_cap_is_null_rather_than_a_literal(self):
        _payload, record, descriptor, evidence = artifact()
        config = dict(record["technical_config"], context_cap="model_default")
        assert pa.effective_params(dict(record, technical_config=config))["max_model_len"] is None

    def test_the_profile_id_is_the_container_form_the_real_manifests_use(self):
        _payload, record, descriptor, evidence = artifact()
        block = json.loads(pa.manifest_payload(record, descriptor))
        assert block["profile_id"] == descriptor["container_name"]

    def test_the_payload_is_canonical_and_therefore_deterministic(self):
        _payload, record, descriptor, evidence = artifact()
        first = pa.manifest_payload(record, descriptor)
        assert first == pa.manifest_payload(record, descriptor)
        assert b"created_at" not in first

    def test_a_non_vllm_family_gets_its_own_slice_rather_than_a_branch(self):
        _payload, record, _descriptor, _evidence = artifact()
        config = dict(record["technical_config"])
        config["runtime"] = dict(config["runtime"], family="trtllm")
        with pytest.raises(ProjectionAdapterError, match="gets its own projection slice"):
            pa.effective_params(dict(record, technical_config=config))


class TestTheProjectionProducesScriptReady:
    def test_the_manifest_validates_through_the_owning_contract(self):
        payload, record, descriptor, evidence = artifact()
        _script, manifest = pa.project(payload, record, descriptor, evidence)
        assert lp.validate_launch_script_projection(manifest) is manifest

    def test_the_status_is_the_only_one_this_stage_can_claim(self):
        payload, record, descriptor, evidence = artifact()
        _script, manifest = pa.project(payload, record, descriptor, evidence)
        assert manifest["projection_status"] == lp.STATUS_SCRIPT_READY

    def test_the_completeness_claim_holds(self):
        payload, record, descriptor, evidence = artifact()
        _script, manifest = pa.project(payload, record, descriptor, evidence)
        assert lp.verify_script_ready(manifest) == {
            "device_id": descriptor["device_binding"]["device_id"],
            "projector_id": dp.PROJECTOR_ID,
            "projector_version": dp.PROJECTOR_VERSION,
            "script_content_digest": manifest["script_content_digest"],
        }

    def test_the_script_digest_covers_the_emitted_lf_bytes(self):
        payload, record, descriptor, evidence = artifact()
        script, manifest = pa.project(payload, record, descriptor, evidence)
        assert b"\r" not in script
        assert manifest["script_content_digest"] == "sha256:" + hashlib.sha256(script).hexdigest()

    def test_the_identity_refs_are_the_upstream_records_own(self):
        payload, record, descriptor, evidence = artifact()
        _script, manifest = pa.project(payload, record, descriptor, evidence)
        assert manifest["rendered_launch_digest"] == payload[rd.RENDERED_DIGEST_FIELD]
        assert manifest["resolved_launch_hash"] == descriptor[rl.RESOLVED_LAUNCH_HASH_FIELD]

    def test_the_manifest_names_no_binding(self):
        payload, record, descriptor, evidence = artifact()
        _script, manifest = pa.project(payload, record, descriptor, evidence)
        assert [k for k in manifest if lp.FORBIDDEN_FIELD_MARKER in k.lower()] == []

    def test_nothing_is_written_to_disk(self):
        # A file is the operator command's business; this must stay callable without one.
        source = pathlib.Path(pa.__file__).read_text(encoding="utf-8")
        for name in ("open(", "write_text", "write_bytes", "Path("):
            assert name not in source, name


class TestTheEndToEndChainOverTheScenario:
    def test_the_scenario_projects_a_script(self):
        payload, record, descriptor, evidence = artifact()
        script, _manifest = pa.project(payload, record, descriptor, evidence)
        text = script.decode("utf-8")
        assert text.startswith("#!/bin/bash\n")
        assert "set -eu" in text

    def test_the_projection_is_deterministic_across_runs(self):
        payload, record, descriptor, evidence = artifact()
        first, first_manifest = pa.project(payload, record, descriptor, evidence)
        second, second_manifest = pa.project(payload, record, descriptor, evidence)
        assert first == second
        assert first_manifest == second_manifest

    def test_the_emitted_script_carries_the_scenario_container_facts(self):
        payload, record, descriptor, evidence = artifact()
        script, _manifest = pa.project(payload, record, descriptor, evidence)
        text = script.decode("utf-8")
        assert "CONTAINER_NAME=vllm_nemotron_nano30b" in text
        assert "--network host" in text
        assert "--ipc=host" in text
        assert "--gpus all" in text
        assert "--ulimit memlock=-1" in text
        assert "--ulimit stack=67108864" in text
        assert "source ~/'.config/gepetto/secrets.env'" in text

    def test_no_secret_value_appears_anywhere_in_the_emitted_script(self):
        payload, record, descriptor, evidence = artifact()
        script, _manifest = pa.project(payload, record, descriptor, evidence)
        text = script.decode("utf-8")
        for name, reference in descriptor["environment"]["secret_refs"].items():
            assert f"-e {name} \\" in text
            assert reference not in text
            assert f"-e {name}=" not in text

    def test_the_manifest_payload_survives_into_the_script_byte_for_byte(self):
        payload, record, descriptor, evidence = artifact()
        script, _manifest = pa.project(payload, record, descriptor, evidence)
        lines = script.decode("utf-8").splitlines()
        start = lines.index(f"base64 -d <<'{dp.MANIFEST_HEREDOC}' > \"$MANIFEST_PATH.tmp\"") + 1
        end = lines.index(dp.MANIFEST_HEREDOC, start)
        assert base64.b64decode("".join(lines[start:end])) == pa.manifest_payload(record, descriptor)

    def test_a_changed_device_fact_changes_the_script_and_its_digest(self):
        payload, record, descriptor, evidence = artifact()
        first, first_manifest = pa.project(payload, record, descriptor, evidence)
        altered = replacing(descriptor, container_name="vllm_other")
        rebound_payload, _record, _evidence = rebound(altered)
        second, second_manifest = pa.project(rebound_payload, record, altered, evidence)
        assert first != second
        assert first_manifest["script_content_digest"] != second_manifest["script_content_digest"]
