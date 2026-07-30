# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Resolved Launch v1 Contract Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.ResolvedLaunchV1Tests"
# FilePath: "tests/e3/test_resolved_launch_v1_contract.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-26"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Contract tests for Resolved Launch Descriptor v1: envelope closure, renderer/device/
#   runtime binding, argv and environment discipline, mounts, endpoint, API projection,
#   the Profile Record cross-check and the startup/resolved hash boundary.
# Version: "0.1.0"
# DocID: "951c5b210be71333f649fc468406ee08d9ccb2585ba96c461265d3ce392db011"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.ResolvedLaunchV1", "E3.LlmacContracts.ProfileV1", "E3.LlmacContracts.ResolvedLaunchV1TestSupport", "E3.LlmacContracts.ProfileV1TestSupport", "E3.Llmac.Identity"]
# DependsOn: ["pip:pytest"]
# ---

import copy

import pytest

from Gepetto.E3.llmac.contracts import artifact_binding_v1 as ab
from Gepetto.E3.llmac.contracts import parser_config_v1 as pc
from Gepetto.E3.llmac.contracts import profile_v1 as pf
from Gepetto.E3.llmac.contracts import resolved_launch_v1 as rl
from Gepetto.E3.llmac.contracts.resolved_launch_v1 import ResolvedLaunchError
from Gepetto.E3.llmac.identity import SERVED_MODEL_NAME_RULE, canonical_bytes, sha256_id

from .profile_v1_test_support import (
    GMU,
    NEMOTRON_PLUGIN,
    PLUGIN_DIGEST,
    PLUGIN_SOURCE,
    PLUGIN_TARGET,
    activation,
    artifact_binding,
    autodeploy_input,
    expectations,
    parser_axis,
    parser_config,
    plugin_config,
    profile,
    readiness,
    technical_config,
)
from .resolved_launch_v1_test_support import (
    ARTIFACT_DIGEST,
    ENDPOINT,
    HOST_MODEL_PATH,
    SERVED_NAME,
    TRT_DUAL,
    environment,
    generated_ref,
    mount,
    renderer,
    resolved_binding,
    resolved_launch,
    trt_profile,
)


class TestEnvelope:
    def test_a_valid_descriptor_validates(self):
        descriptor = resolved_launch()
        assert rl.validate_resolved_launch(descriptor) is descriptor

    def test_the_field_set_is_exact_and_ordered_as_specified(self):
        assert rl.RESOLVED_LAUNCH_FIELDS == (
            "resolved_launch_schema_version",
            "profile_record_id",
            "startup_profile_hash",
            "renderer",
            "device_binding",
            "runtime_identity",
            "entrypoint_argv",
            "command_argv",
            "environment",
            "mounts",
            "resource_limits",
            "endpoint",
            "derived_api_identity",
            "resolved_artifact_bindings",
            "generated_artifact_refs",
            "resolved_launch_hash",
        )

    @pytest.mark.parametrize("field", rl.RESOLVED_LAUNCH_FIELDS)
    def test_every_field_is_required(self, field):
        descriptor = resolved_launch()
        del descriptor[field]
        with pytest.raises(ResolvedLaunchError, match="missing required field"):
            rl.validate_resolved_launch(descriptor)

    @pytest.mark.parametrize("field", ["launch_command", "shell", "secret_values", "notes"])
    def test_an_unknown_field_is_refused(self, field):
        descriptor = resolved_launch(**{field: "anything"})
        with pytest.raises(ResolvedLaunchError, match="unknown field"):
            rl.validate_resolved_launch(descriptor)

    @pytest.mark.parametrize("version", [0, 2, "1", 1.0, True, None])
    def test_only_schema_version_one_is_supported(self, version):
        descriptor = resolved_launch(resolved_launch_schema_version=version)
        with pytest.raises(ResolvedLaunchError, match="resolved_launch_schema_version"):
            rl.validate_resolved_launch(descriptor)

    def test_the_hash_rule_is_named(self):
        assert rl.RESOLVED_LAUNCH_RULE == "llmac-resolved-launch@v1"

    def test_a_descriptor_must_be_a_mapping(self):
        with pytest.raises(ResolvedLaunchError, match="must be a mapping"):
            rl.validate_resolved_launch(["not", "a", "mapping"])


class TestBoundIdentities:
    @pytest.mark.parametrize("field", rl.BARE_ID_FIELDS)
    @pytest.mark.parametrize("value", ["sha256:" + "a" * 64, "A" * 64, "abc", 7, None])
    def test_profile_and_startup_ids_are_bare_sha256(self, field, value):
        descriptor = resolved_launch(**{field: value})
        with pytest.raises(ResolvedLaunchError, match="must be a bare sha256 id"):
            rl.validate_resolved_launch(descriptor)

    def test_the_hash_reproduces_from_the_content(self):
        descriptor = resolved_launch()
        assert descriptor["resolved_launch_hash"] == rl.compute_resolved_launch_hash(descriptor)

    def test_the_hash_excludes_itself(self):
        assert "resolved_launch_hash" not in rl.resolved_launch_content(resolved_launch())

    @pytest.mark.parametrize(
        "field,value",
        [
            ("endpoint", "http://192.168.50.151:8001/v1"),
            ("resource_limits", {"memory_bytes": 1}),
            ("command_argv", ["--model", HOST_MODEL_PATH]),
        ],
    )
    def test_a_post_seal_edit_breaks_the_hash(self, field, value):
        descriptor = resolved_launch()
        descriptor[field] = value
        with pytest.raises(ResolvedLaunchError, match="does not reproduce from the descriptor content"):
            rl.validate_resolved_launch(descriptor)

    def test_a_tampered_hash_is_refused(self):
        descriptor = resolved_launch()
        descriptor["resolved_launch_hash"] = "0" * 64
        with pytest.raises(ResolvedLaunchError, match="does not reproduce from the descriptor content"):
            rl.validate_resolved_launch(descriptor)

    def test_a_malformed_hash_is_refused(self):
        descriptor = resolved_launch()
        descriptor["resolved_launch_hash"] = "sha256:" + "0" * 64
        with pytest.raises(ResolvedLaunchError, match="resolved_launch_hash must be a bare sha256 id"):
            rl.validate_resolved_launch(descriptor)


class TestRenderer:
    @pytest.mark.parametrize("field", rl.RENDERER_FIELDS)
    def test_every_renderer_field_is_required(self, field):
        block = renderer()
        del block[field]
        with pytest.raises(ResolvedLaunchError, match="renderer missing required field"):
            rl.validate_resolved_launch(resolved_launch(renderer=block))

    def test_an_unknown_renderer_field_is_refused(self):
        with pytest.raises(ResolvedLaunchError, match="renderer has unknown field"):
            rl.validate_resolved_launch(resolved_launch(renderer=renderer(source_path="/opt/r")))

    @pytest.mark.parametrize("digest", ["a" * 64, "sha256:zz", "sha256:" + "A" * 64, "", None])
    def test_the_renderer_code_digest_is_prefixed_sha256(self, digest):
        with pytest.raises(ResolvedLaunchError, match="renderer_code_digest"):
            rl.validate_resolved_launch(resolved_launch(renderer=renderer(renderer_code_digest=digest)))

    @pytest.mark.parametrize("value", ["two words", "", None, 7])
    def test_renderer_id_and_version_are_tokens(self, value):
        with pytest.raises(ResolvedLaunchError, match="renderer.renderer_id must be a strict token"):
            rl.validate_resolved_launch(resolved_launch(renderer=renderer(renderer_id=value)))

    def test_a_renderer_code_change_moves_the_resolved_hash_only(self):
        record = profile()
        first = resolved_launch(record=record)
        second = resolved_launch(
            record=record, renderer=renderer(renderer_code_digest="sha256:" + "9" * 64)
        )
        assert rl.validate_resolved_launch(second)
        assert first["startup_profile_hash"] == second["startup_profile_hash"]
        assert first["resolved_launch_hash"] != second["resolved_launch_hash"]


class TestDeviceBinding:
    @pytest.mark.parametrize("field", rl.DEVICE_BINDING_FIELDS)
    def test_every_device_field_is_required(self, field):
        binding = resolved_launch()["device_binding"]
        del binding[field]
        with pytest.raises(ResolvedLaunchError, match="device_binding missing required field"):
            rl.validate_resolved_launch(resolved_launch(device_binding=binding))

    @pytest.mark.parametrize("device_id", ["192.168.50.151", "spark 509a", "", None])
    def test_a_device_id_must_be_a_stable_identity(self, device_id):
        binding = {"device_id": device_id, "device_descriptor_ref": "descriptor:x"}
        with pytest.raises(ResolvedLaunchError, match="device_binding.device_id is invalid"):
            rl.validate_resolved_launch(resolved_launch(device_binding=binding))

    @pytest.mark.parametrize("ref", ["a descriptor", "ref=1", "", 7])
    def test_a_device_descriptor_ref_must_be_a_reference(self, ref):
        binding = {"device_id": "spark-509a", "device_descriptor_ref": ref}
        with pytest.raises(ResolvedLaunchError, match="device_descriptor_ref"):
            rl.validate_resolved_launch(resolved_launch(device_binding=binding))

    @pytest.mark.parametrize("field", rl.DEVICE_BINDING_FIELDS)
    def test_a_device_change_moves_the_resolved_hash_only(self, field):
        record = profile()
        binding = resolved_launch(record=record)["device_binding"]
        binding[field] = "spark-otherdevice" if field == "device_id" else "descriptor:other/1"
        first = resolved_launch(record=record)
        second = resolved_launch(record=record, device_binding=binding)
        assert rl.validate_resolved_launch(second)
        assert first["startup_profile_hash"] == second["startup_profile_hash"]
        assert first["resolved_launch_hash"] != second["resolved_launch_hash"]


class TestRuntimeIdentity:
    @pytest.mark.parametrize("field", rl.RUNTIME_IDENTITY_FIELDS)
    def test_every_runtime_field_is_required(self, field):
        block = resolved_launch()["runtime_identity"]
        del block[field]
        with pytest.raises(ResolvedLaunchError, match="runtime_identity missing required field"):
            rl.validate_resolved_launch(resolved_launch(runtime_identity=block))

    @pytest.mark.parametrize("tag", ["nvcr.io/nvidia/vllm 26.06", "tag=1", "", None])
    def test_the_image_tag_is_a_reference(self, tag):
        block = resolved_launch()["runtime_identity"]
        block["image_tag"] = tag
        with pytest.raises(ResolvedLaunchError, match="image_tag"):
            rl.validate_resolved_launch(resolved_launch(runtime_identity=block))

    @pytest.mark.parametrize("digest", ["b" * 64, "sha256:nope", "", None])
    def test_the_image_digest_is_prefixed_sha256(self, digest):
        block = resolved_launch()["runtime_identity"]
        block["image_digest"] = digest
        with pytest.raises(ResolvedLaunchError, match="image_digest"):
            rl.validate_resolved_launch(resolved_launch(runtime_identity=block))

    def test_an_image_tag_change_alone_moves_only_the_resolved_hash(self):
        record = profile()
        first = resolved_launch(record=record)
        block = copy.deepcopy(first["runtime_identity"])
        block["image_tag"] = "nvcr.io/nvidia/vllm:26.07-py3"
        second = resolved_launch(record=record, runtime_identity=block)
        assert rl.validate_resolved_launch(second, record)
        assert first["startup_profile_hash"] == second["startup_profile_hash"]
        assert first["resolved_launch_hash"] != second["resolved_launch_hash"]


class TestTrtDualIdentity:
    def test_a_non_trt_descriptor_carries_a_null_dual_identity(self):
        descriptor = resolved_launch()
        assert descriptor["runtime_identity"]["trt_dual_identity"] is None
        assert rl.validate_resolved_launch(descriptor, profile())

    def test_a_trt_descriptor_carries_the_exact_dual_identity(self):
        record = trt_profile()
        descriptor = resolved_launch(record=record)
        assert descriptor["runtime_identity"]["trt_dual_identity"] == TRT_DUAL
        assert rl.validate_resolved_launch(descriptor, record)

    @pytest.mark.parametrize("field", rl.TRT_DUAL_IDENTITY_FIELDS)
    def test_every_dual_identity_field_is_required(self, field):
        record = trt_profile()
        block = resolved_launch(record=record)["runtime_identity"]
        del block["trt_dual_identity"][field]
        with pytest.raises(ResolvedLaunchError, match="trt_dual_identity missing required field"):
            rl.validate_resolved_launch(resolved_launch(record=record, runtime_identity=block))

    def test_an_unknown_dual_identity_field_is_refused(self):
        record = trt_profile()
        block = resolved_launch(record=record)["runtime_identity"]
        block["trt_dual_identity"]["build_flags"] = "-O2"
        with pytest.raises(ResolvedLaunchError, match="trt_dual_identity has unknown field"):
            rl.validate_resolved_launch(resolved_launch(record=record, runtime_identity=block))

    def test_a_non_trt_profile_may_not_carry_a_dual_identity(self):
        record = profile()
        block = resolved_launch(record=record)["runtime_identity"]
        block["trt_dual_identity"] = dict(TRT_DUAL)
        descriptor = resolved_launch(record=record, runtime_identity=block)
        with pytest.raises(ResolvedLaunchError, match="must be present exactly for a trtllm profile"):
            rl.validate_resolved_launch(descriptor, record)

    def test_a_trt_profile_may_not_carry_a_null_dual_identity(self):
        record = trt_profile()
        block = resolved_launch(record=record)["runtime_identity"]
        block["trt_dual_identity"] = None
        descriptor = resolved_launch(record=record, runtime_identity=block)
        with pytest.raises(ResolvedLaunchError, match="must be present exactly for a trtllm profile"):
            rl.validate_resolved_launch(descriptor, record)


class TestArgv:
    @pytest.mark.parametrize("field", rl.ARGV_FIELDS)
    @pytest.mark.parametrize(
        "value",
        [
            "python3 -m vllm.entrypoints.openai.api_server --model /mnt/models",
            "vllm serve",
            {"argv": ["python3"]},
            None,
        ],
    )
    def test_a_shell_command_field_is_refused(self, field, value):
        descriptor = resolved_launch(**{field: value})
        with pytest.raises(ResolvedLaunchError, match="never a shell command string"):
            rl.validate_resolved_launch(descriptor)

    @pytest.mark.parametrize("field", rl.ARGV_FIELDS)
    @pytest.mark.parametrize("entry", ["", "   ", 7, None, ["nested"]])
    def test_every_argument_is_a_non_empty_string(self, field, entry):
        descriptor = resolved_launch(**{field: ["python3", entry]})
        with pytest.raises(ResolvedLaunchError, match=f"{field}\\[1\\] must be a non-empty string"):
            rl.validate_resolved_launch(descriptor)

    @pytest.mark.parametrize("field", rl.ARGV_FIELDS)
    def test_argument_order_is_part_of_the_hash(self, field):
        record = profile()
        first = resolved_launch(record=record)
        second = resolved_launch(record=record, **{field: list(reversed(first[field]))})
        assert rl.validate_resolved_launch(second)
        assert first["resolved_launch_hash"] != second["resolved_launch_hash"]

    def test_an_empty_argv_is_legal(self):
        assert rl.validate_resolved_launch(resolved_launch(command_argv=[]))


class TestEnvironment:
    @pytest.mark.parametrize("field", rl.ENVIRONMENT_FIELDS)
    def test_every_namespace_is_required(self, field):
        block = environment()
        del block[field]
        with pytest.raises(ResolvedLaunchError, match="environment missing required field"):
            rl.validate_resolved_launch(resolved_launch(environment=block))

    def test_an_unknown_namespace_is_refused(self):
        block = environment(secret_values={"HF_TOKEN": "hunter2"})
        with pytest.raises(ResolvedLaunchError, match="environment has unknown field"):
            rl.validate_resolved_launch(resolved_launch(environment=block))

    @pytest.mark.parametrize(
        "left,right",
        [
            ("literal_values", "resolved_binding_values"),
            ("literal_values", "secret_refs"),
            ("resolved_binding_values", "secret_refs"),
        ],
    )
    def test_the_namespaces_are_pairwise_disjoint(self, left, right):
        block = environment()
        block[left]["SHARED"] = "value" if left != "secret_refs" else "secret:shared"
        block[right]["SHARED"] = "value" if right != "secret_refs" else "secret:shared"
        with pytest.raises(ResolvedLaunchError, match="share name"):
            rl.validate_resolved_launch(resolved_launch(environment=block))

    @pytest.mark.parametrize("ref", ["a secret value", "hunter2!", "tok=en", "", 7])
    def test_a_secret_ref_must_be_a_reference_not_a_value(self, ref):
        block = environment(secret_refs={"HF_TOKEN": ref})
        with pytest.raises(ResolvedLaunchError, match="secret_refs"):
            rl.validate_resolved_launch(resolved_launch(environment=block))

    @pytest.mark.parametrize("field", rl.ENVIRONMENT_VALUE_MAPS)
    def test_a_resolved_value_must_be_a_string(self, field):
        block = environment(**{field: {"HF_HOME": 7}})
        with pytest.raises(ResolvedLaunchError, match="must be a string"):
            rl.validate_resolved_launch(resolved_launch(environment=block))

    @pytest.mark.parametrize("name", ["9BAD", "HF HOME", "HF-HOME", "HF_HOME=1"])
    def test_an_environment_name_must_be_a_valid_env_name(self, name):
        block = environment(literal_values={name: "1"})
        with pytest.raises(ResolvedLaunchError, match="name is invalid"):
            rl.validate_resolved_launch(resolved_launch(environment=block))


class TestMounts:
    @pytest.mark.parametrize("field", rl.MOUNT_FIELDS)
    def test_every_mount_field_is_required(self, field):
        entry = mount()
        del entry[field]
        with pytest.raises(ResolvedLaunchError, match=r"mounts\[0\] missing required field"):
            rl.validate_resolved_launch(resolved_launch(mounts=[entry]))

    @pytest.mark.parametrize(
        "source",
        ["models/gemma", "./models", "/mnt/../etc", "/mnt//gemma", "/mnt/my models", "", None],
    )
    def test_a_mount_source_must_be_an_absolute_host_path(self, source):
        with pytest.raises(ResolvedLaunchError, match=r"mounts\[0\].source_path"):
            rl.validate_resolved_launch(resolved_launch(mounts=[mount(source_path=source)]))

    @pytest.mark.parametrize("source", ["/mnt/models/gemma", "D:\\Lab\\models", "D:/Lab/models"])
    def test_both_host_path_grammars_are_absolute(self, source):
        assert rl.validate_resolved_launch(resolved_launch(mounts=[mount(source_path=source)]))

    @pytest.mark.parametrize("target", ["root/.cache", "C:\\cache", "/root/../etc", ""])
    def test_a_mount_target_must_be_an_absolute_posix_container_path(self, target):
        with pytest.raises(ResolvedLaunchError, match=r"mounts\[0\].target"):
            rl.validate_resolved_launch(resolved_launch(mounts=[mount(target=target)]))

    def test_mounts_must_be_sorted(self):
        entries = [mount(target="/root/b"), mount(target="/root/a")]
        with pytest.raises(ResolvedLaunchError, match="mounts must be sorted"):
            rl.validate_resolved_launch(resolved_launch(mounts=entries))

    def test_mounts_must_be_unique(self):
        with pytest.raises(ResolvedLaunchError, match="must not repeat a mount"):
            rl.validate_resolved_launch(resolved_launch(mounts=[mount(), mount()]))

    def test_a_resolved_host_path_change_moves_only_the_resolved_hash(self):
        record = profile()
        first = resolved_launch(record=record)
        second = resolved_launch(
            record=record, mounts=[mount(source_path="/mnt/models-b/gemma-4-31b-it-nvfp4")]
        )
        assert rl.validate_resolved_launch(first, record)
        assert rl.validate_resolved_launch(second, record)
        assert first["startup_profile_hash"] == second["startup_profile_hash"]
        assert first["resolved_launch_hash"] != second["resolved_launch_hash"]


class TestEndpointAndApiIdentity:
    @pytest.mark.parametrize(
        "endpoint",
        ["192.168.50.151:8000", "ftp://spark/v1", "http://", "/v1", "http://spark:8000/v1?x=1", ""],
    )
    def test_the_endpoint_must_be_an_absolute_http_url(self, endpoint):
        with pytest.raises(ResolvedLaunchError, match="endpoint"):
            rl.validate_resolved_launch(resolved_launch(endpoint=endpoint))

    @pytest.mark.parametrize(
        "endpoint",
        [
            "http://192.168.50.151:8000/v1",
            "https://spark-509a:8443/v1",
            "http://127.0.0.1:8000",
            "http://spark-509a/v1",
            "http://host:0",
            "http://host:65535",
        ],
    )
    def test_an_absolute_http_endpoint_validates(self, endpoint):
        assert rl.validate_resolved_launch(resolved_launch(endpoint=endpoint))

    @pytest.mark.parametrize(
        "endpoint",
        [
            "http://host:",
            "http://host:-1",
            "http://host:abc",
            "http://host:65536",
            "http://host:80:90",
            "http://host::80",
        ],
    )
    def test_a_malformed_port_is_refused(self, endpoint):
        with pytest.raises(ResolvedLaunchError, match="endpoint port must be a decimal"):
            rl.validate_resolved_launch(resolved_launch(endpoint=endpoint))

    def test_an_endpoint_change_moves_only_the_resolved_hash(self):
        record = profile()
        first = resolved_launch(record=record)
        second = resolved_launch(record=record, endpoint="http://192.168.50.151:8001/v1")
        assert rl.validate_resolved_launch(second, record)
        assert first["startup_profile_hash"] == second["startup_profile_hash"]
        assert first["resolved_launch_hash"] != second["resolved_launch_hash"]

    @pytest.mark.parametrize("rule", ["gate-served-model-name@v2", "", None])
    def test_the_api_rule_must_be_canonical(self, rule):
        block = {"rule": rule, "served_model_name": SERVED_NAME}
        with pytest.raises(ResolvedLaunchError, match="derived_api_identity.rule must be"):
            rl.validate_resolved_launch(resolved_launch(derived_api_identity=block))

    @pytest.mark.parametrize(
        "name",
        ["gemma-4-31b", "gate-Gemma-0123456789ab", "gate-gemma-zzzzzzzzzzzz", "", 7],
    )
    def test_the_served_name_must_be_structurally_valid(self, name):
        block = {"rule": SERVED_MODEL_NAME_RULE, "served_model_name": name}
        with pytest.raises(ResolvedLaunchError, match="served_model_name"):
            rl.validate_resolved_launch(resolved_launch(derived_api_identity=block))

    def test_a_served_name_change_moves_only_the_resolved_hash(self):
        record = profile()
        first = resolved_launch(record=record)
        block = {
            "rule": SERVED_MODEL_NAME_RULE,
            "served_model_name": "gate-gemma-4-31b-it-nvfp4-vllm-ba9876543210",
        }
        second = resolved_launch(record=record, derived_api_identity=block)
        assert rl.validate_resolved_launch(second, record)
        assert first["startup_profile_hash"] == second["startup_profile_hash"]
        assert first["resolved_launch_hash"] != second["resolved_launch_hash"]


# A role the production vocabulary deliberately does not carry, so a substitution case cannot
# accidentally be a legal pairing. The real two-role behaviour is covered further down against
# the real vocabulary; this stays for the cases that need a third, unknown role.
SYNTHETIC_ROLE = "SYNTHETIC_TEST_ROLE"


@pytest.fixture
def two_roles(monkeypatch):
    monkeypatch.setattr(
        ab, "GENERATED_ARTIFACT_ROLES", ab.GENERATED_ARTIFACT_ROLES + (SYNTHETIC_ROLE,)
    )
    return SYNTHETIC_ROLE


def synthetic_input(role=SYNTHETIC_ROLE, **overrides):
    return dict(autodeploy_input(**overrides), artifact_role=role)


class TestGeneratedArtifactRefs:
    @pytest.mark.parametrize("field", rl.ARTIFACT_REF_FIELDS)
    def test_every_artifact_field_is_required(self, field):
        entry = generated_ref()
        del entry[field]
        with pytest.raises(ResolvedLaunchError, match=r"generated_artifact_refs\[0\] missing required field"):
            rl.validate_resolved_launch(resolved_launch(generated_artifact_refs=[entry]))

    def test_the_field_set_carries_the_role(self):
        assert rl.ARTIFACT_REF_FIELDS == ("artifact_role", "artifact_ref", "sha256")

    def test_an_artifact_ref_may_not_embed_bytes(self):
        entry = dict(generated_ref(), content='{"model": "gemma"}')
        with pytest.raises(ResolvedLaunchError, match=r"generated_artifact_refs\[0\] has unknown field"):
            rl.validate_resolved_launch(resolved_launch(generated_artifact_refs=[entry]))

    @pytest.mark.parametrize("digest", ["c" * 64, "sha256:short", "", None])
    def test_an_artifact_digest_is_prefixed_sha256(self, digest):
        entry = generated_ref(sha256=digest)
        with pytest.raises(ResolvedLaunchError, match=r"generated_artifact_refs\[0\].sha256"):
            rl.validate_resolved_launch(resolved_launch(generated_artifact_refs=[entry]))

    @pytest.mark.parametrize("role", ["AUTODEPLOY", "trt_autodeploy_config", "", None, 7])
    def test_an_unknown_output_role_is_refused(self, role):
        entry = generated_ref(artifact_role=role)
        with pytest.raises(ResolvedLaunchError, match="artifact_role must be one of"):
            rl.validate_resolved_launch(resolved_launch(generated_artifact_refs=[entry]))

    def test_artifact_refs_must_be_sorted(self, two_roles):
        # SYNTHETIC_TEST_ROLE sorts before TRT_AUTODEPLOY_CONFIG, so this order is wrong.
        entries = [
            generated_ref(artifact_ref="render/a.yaml"),
            generated_ref(artifact_role=SYNTHETIC_ROLE, artifact_ref="render/b.yaml"),
        ]
        with pytest.raises(ResolvedLaunchError, match=r"sorted by \(artifact_role, artifact_ref\)"):
            rl.validate_resolved_launch(resolved_launch(generated_artifact_refs=entries))

    def test_artifact_refs_must_be_unique(self):
        entry = generated_ref()
        with pytest.raises(ResolvedLaunchError, match="must not repeat an artifact_role"):
            rl.validate_resolved_launch(resolved_launch(generated_artifact_refs=[entry, dict(entry)]))

    def test_an_artifact_digest_change_moves_the_resolved_hash(self):
        record = profile(config=technical_config(generated_artifact_inputs=[autodeploy_input()]))
        first = resolved_launch(record=record, generated_artifact_refs=[generated_ref()])
        second = resolved_launch(
            record=record, generated_artifact_refs=[generated_ref(sha256="sha256:" + "8" * 64)]
        )
        assert rl.validate_resolved_launch(first, record)
        assert rl.validate_resolved_launch(second, record)
        assert first["resolved_launch_hash"] != second["resolved_launch_hash"]


class TestResolvedArtifactBindings:
    def _pair(self, **descriptor_overrides):
        record = profile(
            config=plugin_config(),
            validation_expectations=expectations(reasoning_parser=activation("super_v3")),
        )
        fields = {"record": record, "resolved_artifact_bindings": [resolved_binding()]}
        fields.update(descriptor_overrides)
        return resolved_launch(**fields), record

    def test_a_matching_projection_validates(self):
        descriptor, record = self._pair()
        assert rl.validate_resolved_launch(descriptor, record) is descriptor

    @pytest.mark.parametrize("mode", rl.MOUNT_MODES)
    def test_both_mount_modes_are_accepted(self, mode):
        # The Profile side must agree, since the pair is compared field for field.
        config = plugin_config()
        config["artifact_bindings"] = [dict(config["artifact_bindings"][0], mode=mode)]
        agreeing = profile(
            config=config,
            validation_expectations=expectations(reasoning_parser=activation("super_v3")),
        )
        descriptor = resolved_launch(
            record=agreeing, resolved_artifact_bindings=[resolved_binding(mode=mode)]
        )
        assert rl.validate_resolved_launch(descriptor, agreeing)

    @pytest.mark.parametrize("mode", ["RW", "z", "ro,Z", "readonly", "", None, 1])
    def test_a_mode_outside_the_vocabulary_is_refused_without_a_profile(self, mode):
        # The standalone case: before this, only a supplied Profile could catch it, so a
        # descriptor validated alone could state a mode no projector has a vocabulary for.
        descriptor = resolved_launch(resolved_artifact_bindings=[resolved_binding(mode=mode)])
        with pytest.raises(
            ResolvedLaunchError, match=r"resolved_artifact_bindings\[0\].mode must be one of"
        ):
            rl.validate_resolved_launch(descriptor)

    def test_the_mode_refusal_names_the_narrowing(self):
        descriptor = resolved_launch(resolved_artifact_bindings=[resolved_binding(mode="z")])
        with pytest.raises(ResolvedLaunchError, match="deliberately narrowed"):
            rl.validate_resolved_launch(descriptor)

    def test_the_vocabulary_is_the_binding_contract_s_and_not_a_copy(self):
        # Ownership direction, pinned: the binding contract owns the pair, this module aliases
        # it. `is` rather than `==` so a re-declared equal tuple still fails.
        assert rl.MOUNT_MODES is ab.MOUNT_MODES

    def test_the_field_set_is_exact(self):
        assert rl.RESOLVED_BINDING_FIELDS == (
            "artifact_ref",
            "source_path",
            "content_sha256",
            "container_target",
            "mode",
        )
        assert rl.IMMUTABLE_BINDING_FIELDS == ("content_sha256", "container_target", "mode")

    def test_the_role_stays_on_the_profile_side(self):
        assert "artifact_role" not in rl.RESOLVED_BINDING_FIELDS

    @pytest.mark.parametrize("field", rl.RESOLVED_BINDING_FIELDS)
    def test_every_field_is_required(self, field):
        entry = resolved_binding()
        del entry[field]
        with pytest.raises(ResolvedLaunchError, match="missing required field"):
            rl.validate_resolved_launch(resolved_launch(resolved_artifact_bindings=[entry]))

    def test_an_unknown_field_is_refused(self):
        entry = dict(resolved_binding(), artifact_role="REASONING_PARSER_PLUGIN")
        with pytest.raises(ResolvedLaunchError, match="has unknown field"):
            rl.validate_resolved_launch(resolved_launch(resolved_artifact_bindings=[entry]))

    @pytest.mark.parametrize(
        "path", ["relative/x.py", "/app/../x.py", "/app/x .py", "", None, "x.py"]
    )
    def test_the_source_path_must_be_an_absolute_host_path(self, path):
        entry = resolved_binding(source_path=path)
        with pytest.raises(ResolvedLaunchError, match="source_path"):
            rl.validate_resolved_launch(resolved_launch(resolved_artifact_bindings=[entry]))

    def test_a_windows_source_path_is_a_legal_host_path(self):
        entry = resolved_binding(source_path="D:/artifacts/super_v3.py")
        assert rl.validate_resolved_launch(resolved_launch(resolved_artifact_bindings=[entry]))

    def test_a_repeated_reference_refuses(self):
        entry = resolved_binding()
        with pytest.raises(ResolvedLaunchError, match="must not repeat an artifact_ref"):
            rl.validate_resolved_launch(
                resolved_launch(resolved_artifact_bindings=[entry, dict(entry)])
            )

    def test_two_artifacts_may_not_resolve_onto_one_container_target(self):
        entries = [
            resolved_binding(artifact_ref="mount:a"),
            resolved_binding(artifact_ref="mount:b", source_path="/opt/gepetto/artifacts/other.py"),
        ]
        with pytest.raises(ResolvedLaunchError, match="two artifacts onto one container_target"):
            rl.validate_resolved_launch(resolved_launch(resolved_artifact_bindings=entries))

    def test_the_list_must_be_sorted(self):
        first = resolved_binding(artifact_ref="mount:a", container_target="/app/a")
        second = resolved_binding(artifact_ref="mount:b", container_target="/app/b")
        with pytest.raises(ResolvedLaunchError, match="must be sorted"):
            rl.validate_resolved_launch(resolved_launch(resolved_artifact_bindings=[second, first]))

    def test_a_missing_projection_refuses(self):
        descriptor, record = self._pair(resolved_artifact_bindings=[])
        with pytest.raises(ResolvedLaunchError, match="does not resolve Profile binding"):
            rl.validate_resolved_launch(descriptor, record)

    def test_an_extra_projection_refuses(self):
        extra = resolved_binding(artifact_ref="mount:unbound", container_target="/app/unbound.py")
        descriptor, record = self._pair(
            resolved_artifact_bindings=sorted(
                [resolved_binding(), extra], key=lambda e: (e["artifact_ref"], e["container_target"])
            )
        )
        with pytest.raises(ResolvedLaunchError, match="the Profile does not bind"):
            rl.validate_resolved_launch(descriptor, record)

    def test_a_substituted_reference_refuses(self):
        descriptor, record = self._pair(
            resolved_artifact_bindings=[resolved_binding(artifact_ref="mount:other")]
        )
        with pytest.raises(ResolvedLaunchError, match="does not resolve Profile binding"):
            rl.validate_resolved_launch(descriptor, record)

    @pytest.mark.parametrize(
        "change",
        [
            {"content_sha256": "sha256:" + "e" * 64},
            {"container_target": "/app/elsewhere.py"},
            {"mode": "rw"},
        ],
        ids=lambda v: ",".join(sorted(v)),
    )
    def test_an_immutable_field_may_not_be_changed_in_the_projection(self, change):
        descriptor, record = self._pair(resolved_artifact_bindings=[resolved_binding(**change)])
        with pytest.raises(ResolvedLaunchError, match="does not match the Profile binding"):
            rl.validate_resolved_launch(descriptor, record)

    def test_a_source_path_change_moves_only_the_resolved_hash(self):
        first, record = self._pair()
        second, _ = self._pair(
            resolved_artifact_bindings=[resolved_binding(source_path="/srv/artifacts/super_v3.py")]
        )
        assert rl.validate_resolved_launch(first, record)
        assert rl.validate_resolved_launch(second, record)
        assert first["resolved_launch_hash"] != second["resolved_launch_hash"]
        assert first["startup_profile_hash"] == second["startup_profile_hash"]
        assert first["profile_record_id"] == second["profile_record_id"]

    def test_the_same_file_may_not_also_be_an_ordinary_mount(self):
        descriptor, record = self._pair(
            mounts=sorted(
                [mount(), mount(source_path=PLUGIN_SOURCE, target="/app/copy.py", mode="ro")],
                key=lambda m: (m["target"], m["source_path"], m["mode"]),
            )
        )
        with pytest.raises(ResolvedLaunchError, match="is also an ordinary mount source"):
            rl.validate_resolved_launch(descriptor, record)

    def test_the_same_container_target_may_not_also_be_an_ordinary_mount(self):
        descriptor, record = self._pair(
            mounts=sorted(
                [mount(), mount(source_path="/srv/other.py", target=PLUGIN_TARGET, mode="ro")],
                key=lambda m: (m["target"], m["source_path"], m["mode"]),
            )
        )
        with pytest.raises(ResolvedLaunchError, match="is also an ordinary mount target"):
            rl.validate_resolved_launch(descriptor, record)

    def test_a_profile_binding_reaches_the_descriptor_unchanged(self):
        descriptor, record = self._pair()
        declared = record["technical_config"]["artifact_bindings"][0]
        stated = descriptor["resolved_artifact_bindings"][0]
        for field in rl.IMMUTABLE_BINDING_FIELDS + ("artifact_ref",):
            assert stated[field] == declared[field], field


class TestGeneratedArtifactCoverage:
    """Exact by role. Equal list lengths are no longer sufficient and no longer checked."""

    def _pair(self, inputs, refs):
        record = profile(config=technical_config(generated_artifact_inputs=inputs))
        return resolved_launch(record=record, generated_artifact_refs=refs), record

    def test_one_matching_role_validates(self):
        descriptor, record = self._pair([autodeploy_input()], [generated_ref()])
        assert rl.validate_resolved_launch(descriptor, record) is descriptor

    def test_no_input_and_no_output_validate(self):
        descriptor, record = self._pair([], [])
        assert rl.validate_resolved_launch(descriptor, record)

    def test_an_input_with_no_same_role_output_refuses(self):
        descriptor, record = self._pair([autodeploy_input()], [])
        with pytest.raises(ResolvedLaunchError, match="renders no artifact for declared"):
            rl.validate_resolved_launch(descriptor, record)

    def test_an_output_with_no_same_role_input_refuses(self):
        descriptor, record = self._pair([], [generated_ref()])
        with pytest.raises(ResolvedLaunchError, match="has no stated origin"):
            rl.validate_resolved_launch(descriptor, record)

    def test_equal_lengths_with_substituted_roles_refuse(self, two_roles):
        """The case count matching could never see: one in, one out, different artifacts."""
        descriptor, record = self._pair(
            [autodeploy_input()], [generated_ref(artifact_role=two_roles)]
        )
        assert len(record["technical_config"]["generated_artifact_inputs"]) == len(
            descriptor["generated_artifact_refs"]
        )
        with pytest.raises(ResolvedLaunchError, match="renders no artifact for declared"):
            rl.validate_resolved_launch(descriptor, record)

    def test_a_substitution_also_reports_the_unbacked_output(self, two_roles):
        descriptor, record = self._pair([], [generated_ref(artifact_role=two_roles)])
        with pytest.raises(ResolvedLaunchError, match=f"{SYNTHETIC_ROLE}.*has no stated origin"):
            rl.validate_resolved_launch(descriptor, record)

    def test_duplicate_output_roles_refuse_even_with_distinct_refs(self):
        entries = [generated_ref(artifact_ref="render/a.yaml"), generated_ref(artifact_ref="render/b.yaml")]
        with pytest.raises(ResolvedLaunchError, match="must not repeat an artifact_role"):
            rl.validate_resolved_launch(resolved_launch(generated_artifact_refs=entries))

    def test_duplicate_refs_refuse_even_with_distinct_roles(self, two_roles):
        entries = sorted(
            [generated_ref(), generated_ref(artifact_role=two_roles)],
            key=lambda e: (e["artifact_role"], e["artifact_ref"]),
        )
        with pytest.raises(ResolvedLaunchError, match="must not repeat an artifact_ref"):
            rl.validate_resolved_launch(resolved_launch(generated_artifact_refs=entries))

    def test_two_roles_each_with_their_own_output_validate(self, two_roles):
        inputs = sorted(
            [autodeploy_input(), synthetic_input()], key=lambda e: e["artifact_role"]
        )
        refs = sorted(
            [generated_ref(), generated_ref(artifact_role=two_roles, artifact_ref="render/other.yaml")],
            key=lambda e: (e["artifact_role"], e["artifact_ref"]),
        )
        descriptor, record = self._pair(inputs, refs)
        assert rl.validate_resolved_launch(descriptor, record)

    def test_the_output_order_is_deterministic(self, two_roles):
        # Ordered by role first, so a ref that sorts earlier does not rescue a later role.
        refs = [
            generated_ref(artifact_ref="render/a.yaml"),
            generated_ref(artifact_role=two_roles, artifact_ref="render/z.yaml"),
        ]
        assert refs[0]["artifact_role"] > refs[1]["artifact_role"]
        assert refs[0]["artifact_ref"] < refs[1]["artifact_ref"]
        with pytest.raises(ResolvedLaunchError, match=r"sorted by \(artifact_role, artifact_ref\)"):
            rl.validate_resolved_launch(resolved_launch(generated_artifact_refs=refs))

    def test_no_role_is_inferred_from_the_reference(self):
        """A ref whose name says autodeploy proves nothing; the role field is the only link."""
        descriptor, record = self._pair(
            [], [generated_ref(artifact_ref="render/trt_autodeploy_config.yaml")]
        )
        with pytest.raises(ResolvedLaunchError, match="has no stated origin"):
            rl.validate_resolved_launch(descriptor, record)

    @pytest.mark.parametrize("change", [{"artifact_ref": "render/moved.yaml"}, {"sha256": "sha256:" + "d" * 64}])
    def test_a_ref_or_digest_change_moves_only_the_resolved_hash(self, change):
        inputs = [autodeploy_input()]
        first, record = self._pair(inputs, [generated_ref()])
        second = resolved_launch(record=record, generated_artifact_refs=[generated_ref(**change)])
        assert rl.validate_resolved_launch(first, record)
        assert rl.validate_resolved_launch(second, record)
        assert first["resolved_launch_hash"] != second["resolved_launch_hash"]
        assert first["startup_profile_hash"] == second["startup_profile_hash"]
        assert first["profile_record_id"] == second["profile_record_id"]

    def test_the_input_role_is_part_of_the_startup_hash(self, two_roles):
        declared = technical_config(generated_artifact_inputs=[autodeploy_input()])
        substituted = technical_config(generated_artifact_inputs=[synthetic_input()])
        assert pf.startup_profile_hash(declared) != pf.startup_profile_hash(substituted)

    def test_the_generated_bytes_stay_outside_the_descriptor(self):
        descriptor, record = self._pair([autodeploy_input()], [generated_ref()])
        assert rl.validate_resolved_launch(descriptor, record)
        assert set(descriptor["generated_artifact_refs"][0]) == {"artifact_role", "artifact_ref", "sha256"}


class TestTheRealRoleVocabularyIsCarriedEndToEnd:
    """W6-B AP-2 added a second real role, so the sites that were only ever exercised through a
    monkeypatched vocabulary are now proven against production data."""

    LAUNCH_REF = "render/bl-052-w6b/vllm_nemotron_nano30b_start.sh"
    LAUNCH_INPUT = {
        "artifact_role": ab.ROLE_LAUNCH_SCRIPT,
        "renderer_input": {"shell_dialect": "BASH"},
    }

    def _refs(self):
        # Sorted by (artifact_role, artifact_ref): LAUNCH_SCRIPT before TRT_AUTODEPLOY_CONFIG.
        return [
            generated_ref(artifact_role=ab.ROLE_LAUNCH_SCRIPT, artifact_ref=self.LAUNCH_REF),
            generated_ref(),
        ]

    def _inputs(self):
        return [dict(self.LAUNCH_INPUT), autodeploy_input()]

    def _record(self, inputs=None):
        return profile(
            config=technical_config(
                generated_artifact_inputs=self._inputs() if inputs is None else inputs
            )
        )

    def test_both_real_roles_declare_and_render_together(self):
        record = self._record()
        descriptor = resolved_launch(record=record, generated_artifact_refs=self._refs())
        assert rl.validate_resolved_launch(descriptor, record) is descriptor

    def test_the_real_pair_must_be_sorted_by_role(self):
        record = self._record()
        descriptor = resolved_launch(
            record=record, generated_artifact_refs=list(reversed(self._refs()))
        )
        with pytest.raises(ResolvedLaunchError, match=r"sorted by \(artifact_role, artifact_ref\)"):
            rl.validate_resolved_launch(descriptor, record)

    def test_the_real_pair_may_not_repeat_a_role(self):
        record = self._record()
        entry = generated_ref(artifact_role=ab.ROLE_LAUNCH_SCRIPT, artifact_ref=self.LAUNCH_REF)
        with pytest.raises(ResolvedLaunchError, match="must not repeat an artifact_role"):
            rl.validate_resolved_launch(
                resolved_launch(record=record, generated_artifact_refs=[entry, dict(entry)])
            )

    def test_a_launch_script_output_without_its_input_has_no_stated_origin(self):
        record = self._record([autodeploy_input()])
        descriptor = resolved_launch(record=record, generated_artifact_refs=self._refs())
        with pytest.raises(
            ResolvedLaunchError, match=f"{ab.ROLE_LAUNCH_SCRIPT}.*has no stated origin"
        ):
            rl.validate_resolved_launch(descriptor, record)

    def test_a_declared_launch_script_input_must_be_rendered(self):
        record = self._record()
        descriptor = resolved_launch(record=record, generated_artifact_refs=[generated_ref()])
        with pytest.raises(ResolvedLaunchError, match="renders no artifact for declared"):
            rl.validate_resolved_launch(descriptor, record)

    def test_the_role_may_not_be_bound_and_generated_at_once(self):
        # profile_v1's collision site: one role cannot both name pre-assembled bytes and name
        # bytes a renderer will produce.
        config = plugin_config(
            artifact_bindings=[artifact_binding(artifact_role=ab.ROLE_LAUNCH_SCRIPT)],
            generated_artifact_inputs=[dict(self.LAUNCH_INPUT)],
        )
        with pytest.raises(pf.ProfileContractError, match="share role"):
            pf.validate_technical_config(config)

    def test_the_new_role_is_part_of_the_startup_hash(self):
        assert pf.startup_profile_hash(
            technical_config(generated_artifact_inputs=[dict(self.LAUNCH_INPUT)])
        ) != pf.startup_profile_hash(
            technical_config(generated_artifact_inputs=[autodeploy_input()])
        )


class TestProfileCrossCheck:
    def test_a_matching_profile_passes(self):
        record = profile()
        assert rl.validate_resolved_launch(resolved_launch(record=record), record)

    @pytest.mark.parametrize("field", rl.BARE_ID_FIELDS)
    def test_a_descriptor_bound_to_another_profile_is_refused(self, field):
        record = profile()
        descriptor = resolved_launch(record=record, **{field: "d" * 64})
        with pytest.raises(ResolvedLaunchError, match=f"{field} does not match the supplied Profile Record"):
            rl.validate_resolved_launch(descriptor, record)

    def test_a_foreign_profile_is_refused(self):
        record = profile()
        other = profile(config=technical_config(parameters={GMU: {"mode": "EXPLICIT", "value": 0.7}}))
        descriptor = resolved_launch(record=record)
        with pytest.raises(ResolvedLaunchError, match="does not match the supplied Profile Record"):
            rl.validate_resolved_launch(descriptor, other)

    def test_a_foreign_image_digest_is_refused(self):
        record = profile()
        block = resolved_launch(record=record)["runtime_identity"]
        block["image_digest"] = "sha256:" + "7" * 64
        descriptor = resolved_launch(record=record, runtime_identity=block)
        with pytest.raises(ResolvedLaunchError, match="image_digest does not match the Profile Record"):
            rl.validate_resolved_launch(descriptor, record)

    def test_the_cross_check_is_optional(self):
        assert rl.validate_resolved_launch(resolved_launch())

    def test_the_profile_must_be_a_mapping(self):
        with pytest.raises(ResolvedLaunchError, match="profile must be a mapping"):
            rl.validate_resolved_launch(resolved_launch(), ["not", "a", "mapping"])


class TestSuppliedProfileIntegrity:
    """A supplied profile states its ids; the cross-check reproduces them before trusting."""

    def _forged(self, **mutations):
        record = profile()
        descriptor = resolved_launch(record=record)
        forged = copy.deepcopy(record)
        for path, value in mutations.items():
            forged[path] = value
        return descriptor, forged

    @pytest.mark.parametrize("field", pf.PROFILE_FIELDS)
    def test_every_profile_field_is_required(self, field):
        descriptor, forged = self._forged()
        del forged[field]
        with pytest.raises(ResolvedLaunchError, match="profile missing required field"):
            rl.validate_resolved_launch(descriptor, forged)

    def test_an_unknown_profile_field_is_refused(self):
        descriptor, forged = self._forged(notes="why")
        with pytest.raises(ResolvedLaunchError, match="profile has unknown field"):
            rl.validate_resolved_launch(descriptor, forged)

    @pytest.mark.parametrize("version", [0, 2, "1", 1.0, True, None])
    def test_only_profile_schema_version_one_is_accepted(self, version):
        descriptor, forged = self._forged(profile_schema_version=version)
        with pytest.raises(ResolvedLaunchError, match="profile has unsupported profile_schema_version"):
            rl.validate_resolved_launch(descriptor, forged)

    def test_a_malformed_technical_config_is_refused(self):
        descriptor, forged = self._forged()
        forged["technical_config"]["backend"] = "two words"
        with pytest.raises(ResolvedLaunchError, match="profile technical_config.backend must be a strict token"):
            rl.validate_resolved_launch(descriptor, forged)

    def test_a_retired_singular_parser_in_the_technical_config_is_refused(self):
        descriptor, forged = self._forged()
        forged["technical_config"]["parser"] = "qwen3_coder"
        with pytest.raises(ResolvedLaunchError, match="is retired and has no alias"):
            rl.validate_resolved_launch(descriptor, forged)

    def test_a_deployment_local_field_in_the_technical_config_is_refused(self):
        descriptor, forged = self._forged()
        forged["technical_config"]["endpoint"] = ENDPOINT
        with pytest.raises(ResolvedLaunchError, match="profile technical_config must not carry"):
            rl.validate_resolved_launch(descriptor, forged)

    def test_a_stale_startup_hash_is_refused(self):
        descriptor, forged = self._forged()
        forged["technical_config"]["parameters"][GMU]["value"] = 0.7
        with pytest.raises(ResolvedLaunchError, match="profile startup_profile_hash does not reproduce"):
            rl.validate_resolved_launch(descriptor, forged)

    def test_a_stale_profile_id_is_refused(self):
        descriptor, forged = self._forged(readiness_policy={"timeout_s": 900})
        with pytest.raises(ResolvedLaunchError, match="profile profile_record_id does not reproduce"):
            rl.validate_resolved_launch(descriptor, forged)

    def test_a_non_canonicalizable_profile_is_refused(self):
        descriptor, forged = self._forged(readiness_policy={"bad": {1, 2}})
        with pytest.raises(ResolvedLaunchError, match="profile is not canonicalizable"):
            rl.validate_resolved_launch(descriptor, forged)

    def test_forged_content_under_copied_ids_cannot_pass_the_image_check(self):
        descriptor, forged = self._forged()
        forged["technical_config"]["runtime"]["image_digest"] = "sha256:" + "7" * 64
        with pytest.raises(ResolvedLaunchError, match="profile startup_profile_hash does not reproduce"):
            rl.validate_resolved_launch(descriptor, forged)

    def test_a_reproducing_profile_still_passes(self):
        record = profile()
        assert rl.validate_resolved_launch(resolved_launch(record=record), record)


class TestHashBoundary:
    def test_a_technical_parameter_change_moves_both_hashes(self):
        first_record = profile()
        second_record = profile(
            config=technical_config(parameters={GMU: {"mode": "EXPLICIT", "value": 0.7}})
        )
        first = resolved_launch(record=first_record)
        second = resolved_launch(record=second_record)
        assert pf.validate_profile(first_record) and pf.validate_profile(second_record)
        assert rl.validate_resolved_launch(first, first_record)
        assert rl.validate_resolved_launch(second, second_record)
        assert first["startup_profile_hash"] != second["startup_profile_hash"]
        assert first["resolved_launch_hash"] != second["resolved_launch_hash"]

    def test_the_startup_hash_is_the_profile_hash_unchanged(self):
        record = profile()
        descriptor = resolved_launch(record=record)
        assert descriptor["startup_profile_hash"] == pf.startup_profile_hash(record["technical_config"])

    @pytest.mark.parametrize(
        "axis,change",
        [
            ("reasoning", {"reasoning": parser_axis(pc.MODE_BUILTIN, parser_id="super_v3")}),
            (
                "tool_call",
                {"tool_call": parser_axis(pc.MODE_BUILTIN, parser_id="qwen3_coder", tool_choice="ENABLED")},
            ),
        ],
    )
    def test_a_parser_axis_change_moves_both_hashes_and_the_descriptor(self, axis, change):
        """The whole point of the split: each axis is its own deployment identity."""
        first_record = profile()
        second_config = technical_config(parser_config=parser_config(**change))
        second_record = profile(
            config=second_config,
            validation_expectations=expectations(**{
                f"{axis}_parser": activation(
                    pf.requested_activation_value(f"{axis}_parser", second_config)
                )
            }),
        )
        first = resolved_launch(record=first_record)
        second = resolved_launch(record=second_record)
        assert pf.validate_profile(first_record) and pf.validate_profile(second_record)
        assert rl.validate_resolved_launch(first, first_record)
        assert rl.validate_resolved_launch(second, second_record)
        assert first["startup_profile_hash"] != second["startup_profile_hash"]
        assert first["resolved_launch_hash"] != second["resolved_launch_hash"]

    def test_a_readiness_change_moves_the_record_id_but_not_the_launch(self):
        """Readiness is record-level, so the descriptor a renderer produces is unmoved."""
        config = technical_config()
        first_record = profile(config=copy.deepcopy(config))
        second_record = profile(config=copy.deepcopy(config), readiness_policy=readiness(path="/health_generate"))
        assert pf.validate_profile(first_record) and pf.validate_profile(second_record)
        assert first_record["profile_record_id"] != second_record["profile_record_id"]
        assert first_record["startup_profile_hash"] == second_record["startup_profile_hash"]


class TestNonMutation:
    def test_validation_does_not_touch_the_descriptor(self):
        descriptor = resolved_launch()
        before = copy.deepcopy(descriptor)
        rl.validate_resolved_launch(descriptor)
        assert descriptor == before

    def test_the_cross_check_does_not_touch_the_profile(self):
        record = profile()
        descriptor = resolved_launch(record=record)
        before = copy.deepcopy(record)
        rl.validate_resolved_launch(descriptor, record)
        assert record == before

    def test_hashing_does_not_touch_the_descriptor(self):
        descriptor = resolved_launch()
        before = copy.deepcopy(descriptor)
        rl.compute_resolved_launch_hash(descriptor)
        assert descriptor == before

    def test_the_content_projection_is_a_new_mapping(self):
        descriptor = resolved_launch()
        content = rl.resolved_launch_content(descriptor)
        content["endpoint"] = "http://elsewhere:8000/v1"
        assert descriptor["endpoint"] == ENDPOINT

    def test_validation_is_repeatable(self):
        descriptor = resolved_launch()
        record = profile()
        assert rl.validate_resolved_launch(descriptor, record) is descriptor
        assert rl.validate_resolved_launch(descriptor, record) is descriptor


class TestTheBindOriginIsOptionalAndPaired:
    """D-16: the process-bind origin the endpoint cannot supply — bind 0.0.0.0 is served on
    endpoint 127.0.0.1, and a port-less endpoint is contract-legal."""

    def test_a_descriptor_without_the_pair_is_valid(self):
        descriptor = resolved_launch()
        assert not set(rl.BIND_FIELDS) & set(descriptor)
        assert rl.validate_resolved_launch(descriptor) is descriptor

    def test_a_descriptor_with_the_pair_is_valid(self):
        descriptor = resolved_launch(bind_host="0.0.0.0", bind_port=8001)
        assert rl.validate_resolved_launch(descriptor) is descriptor

    @pytest.mark.parametrize("field", rl.BIND_FIELDS)
    def test_one_half_alone_is_refused(self, field):
        half = {"bind_host": "0.0.0.0", "bind_port": 8001}[field]
        with pytest.raises(ResolvedLaunchError, match="stated together or not at all"):
            rl.validate_resolved_launch(resolved_launch(**{field: half}))

    @pytest.mark.parametrize("port", [0, -1, 65536, "8001", 8001.0, True, None])
    def test_a_port_outside_the_range_is_refused(self, port):
        with pytest.raises(ResolvedLaunchError, match="bind_port must be an int"):
            rl.validate_resolved_launch(resolved_launch(bind_host="0.0.0.0", bind_port=port))

    @pytest.mark.parametrize("port", [rl.BIND_PORT_MIN, 8001, rl.PORT_MAX])
    def test_a_port_inside_the_range_is_accepted(self, port):
        assert rl.validate_resolved_launch(resolved_launch(bind_host="0.0.0.0", bind_port=port))

    @pytest.mark.parametrize("host", ["", "   ", "0.0.0.0 ", "a host", "http://x", "0.0.0.0/8"])
    def test_a_host_that_is_not_a_bare_address_is_refused(self, host):
        with pytest.raises(ResolvedLaunchError, match="bind_host"):
            rl.validate_resolved_launch(resolved_launch(bind_host=host, bind_port=8001))

    @pytest.mark.parametrize("host", ["0.0.0.0", "127.0.0.1", "spark-509a", "localhost"])
    def test_a_bare_host_is_accepted(self, host):
        assert rl.validate_resolved_launch(resolved_launch(bind_host=host, bind_port=8001))

    def test_the_pair_is_never_derived_from_the_endpoint(self):
        # The one fact that made outcome C: the endpoint says 192.168.50.151:8000, the bind
        # says 0.0.0.0:8001, and both are correct at once.
        descriptor = resolved_launch(bind_host="0.0.0.0", bind_port=8001)
        assert descriptor["endpoint"] == ENDPOINT
        assert rl.validate_resolved_launch(descriptor)["bind_host"] == "0.0.0.0"

    def test_an_absent_pair_is_not_filled_in(self):
        validated = rl.validate_resolved_launch(resolved_launch())
        assert all(field not in validated for field in rl.BIND_FIELDS)

    def test_an_unknown_field_is_still_refused(self):
        with pytest.raises(ResolvedLaunchError, match="unknown field"):
            rl.validate_resolved_launch(resolved_launch(bind_interface="eth0"))

    def test_a_required_field_is_still_demanded(self):
        descriptor = resolved_launch()
        del descriptor["endpoint"]
        with pytest.raises(ResolvedLaunchError, match="missing required field"):
            rl.validate_resolved_launch(descriptor)

    def test_the_helper_returns_the_pair_or_nothing(self):
        assert rl.validate_bind({}) is None
        assert rl.validate_bind({"bind_host": "0.0.0.0", "bind_port": 8001}) == {
            "bind_host": "0.0.0.0",
            "bind_port": 8001,
        }


class TestOmittedOptionalFieldsKeepTheHash:
    """The D-16 hash-stability condition. Fixed now, while zero records exist."""

    def test_an_absent_pair_is_not_serialized(self):
        content = rl.resolved_launch_content(resolved_launch())
        assert b"bind_" not in canonical_bytes(content)

    def test_a_bind_free_descriptor_hashes_exactly_the_pre_extension_field_set(self):
        descriptor = resolved_launch()
        pre_extension = {field: descriptor[field] for field in rl.RESOLVED_LAUNCH_FIELDS}
        del pre_extension[rl.RESOLVED_LAUNCH_HASH_FIELD]
        assert descriptor[rl.RESOLVED_LAUNCH_HASH_FIELD] == sha256_id(pre_extension)

    def test_injected_nulls_would_have_moved_the_hash(self):
        # Why omission is the rule and not a convenience: a null pair is a different record.
        descriptor = resolved_launch()
        nulled = dict(rl.resolved_launch_content(descriptor), bind_host=None, bind_port=None)
        assert sha256_id(nulled) != descriptor[rl.RESOLVED_LAUNCH_HASH_FIELD]

    def test_a_present_pair_is_hashed(self):
        content = rl.resolved_launch_content(resolved_launch(bind_host="0.0.0.0", bind_port=8001))
        assert b'"bind_host":"0.0.0.0"' in canonical_bytes(content)
        assert b'"bind_port":8001' in canonical_bytes(content)

    def test_adding_the_pair_to_an_equal_descriptor_moves_the_hash(self):
        record = profile()
        without = resolved_launch(record=record)
        with_bind = resolved_launch(record=record, bind_host="0.0.0.0", bind_port=8001)
        assert (
            without[rl.RESOLVED_LAUNCH_HASH_FIELD] != with_bind[rl.RESOLVED_LAUNCH_HASH_FIELD]
        )

    def test_a_changed_bind_port_moves_the_hash(self):
        record = profile()
        first = resolved_launch(record=record, bind_host="0.0.0.0", bind_port=8001)
        second = resolved_launch(record=record, bind_host="0.0.0.0", bind_port=8002)
        assert first[rl.RESOLVED_LAUNCH_HASH_FIELD] != second[rl.RESOLVED_LAUNCH_HASH_FIELD]

    def test_the_optional_set_is_exactly_the_declared_optional_groups(self):
        # Deliberately an equality: a field may only become optional by joining a named group.
        assert rl.OPTIONAL_FIELDS == rl.BIND_FIELDS + rl.CONTAINER_SURFACE_FIELDS
        assert not set(rl.OPTIONAL_FIELDS) & set(rl.RESOLVED_LAUNCH_FIELDS)
