# ---
# Header_Standard: "V1.4"
# Title: "EC Launch Script Plan Contract"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Launch.Tests.ScriptPlanContract"
# FilePath: "Gepetto/EC/launch/tests/test_script_plan_contract.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-29"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "The second public capability interface: required fields, closed vocabularies, refusals, and the organ-leak guard over every member field name."
# DocID: "ec-launch-script-plan-contract-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: ["pip:pytest"]
# ---

"""A supplier and a projector agree here, so what a refusal costs is a whole launch. The
vocabularies are duplicated from the organ's contract on purpose — this interface must be able
to refuse a value on its own, without the organ that happened to send it.
"""

import dataclasses

import pytest

from Gepetto.EC.launch import plan as pl
from Gepetto.EC.launch import script_plan as sp
from Gepetto.EC.launch.script_plan import ScriptPlanError

IMAGE = "nvcr.io/nvidia/vllm:26.03.post1-py3@sha256:" + "3" * 64
PAYLOAD = b'{"profile_id":"vllm_qwen32b"}'


def script_plan(**overrides):
    fields = {
        "container_name": "vllm_qwen32b",
        "image_pin": IMAGE,
        "argv": ("vllm", "serve", "nvidia/Qwen3-32B-NVFP4"),
        "entrypoint_len": 2,
        "manifest_path": "/tmp/gepetto_run_vllm_qwen32b.json",
        "manifest_payload": PAYLOAD,
        "ulimits": (sp.Ulimit("memlock", -1, -1), sp.Ulimit("stack", 67108864, 67108864)),
        "mounts": (sp.Mount("/mnt/models", "/root/.cache/huggingface", "rw"),),
        "environment": (pl.EnvironmentEntry("HF_HUB_OFFLINE", "1"),),
        "secret_names": ("HF_TOKEN",),
        "secrets_source_path": "~/.config/gepetto/secrets.env",
    }
    fields.update(overrides)
    return sp.ScriptPlan(**fields)


class TestTheRequiredSurface:
    def test_a_full_plan_builds(self):
        assert script_plan().container_name == "vllm_qwen32b"

    def test_the_minimum_plan_builds(self):
        # Every container axis has a default that matches the sixteen real scripts; only the
        # facts no default could invent are required.
        plan = sp.ScriptPlan(
            container_name="vllm_qwen8b",
            image_pin=IMAGE,
            argv=("vllm", "serve", "x"),
            entrypoint_len=2,
            manifest_path="/tmp/gepetto_run_vllm_qwen8b.json",
            manifest_payload=PAYLOAD,
        )
        assert (plan.network_mode, plan.ipc_mode, plan.gpu_request) == ("host", "host", "all")

    @pytest.mark.parametrize(
        "field",
        ["container_name", "image_pin", "argv", "entrypoint_len", "manifest_path", "manifest_payload"],
    )
    def test_a_required_field_has_no_default(self, field):
        declared = {f.name: f for f in dataclasses.fields(sp.ScriptPlan)}
        assert declared[field].default is dataclasses.MISSING, field

    def test_the_plan_is_frozen(self):
        with pytest.raises(dataclasses.FrozenInstanceError):
            script_plan().container_name = "other"


class TestTheContainerNameIsAnIdentifier:
    @pytest.mark.parametrize(
        "name",
        ["Vllm", "vllm-qwen32b", "8vllm", "_vllm", "vllm qwen", "vllm.q", "vllm$(id)", "", None, 7],
    )
    def test_a_name_outside_the_grammar_is_refused(self, name):
        with pytest.raises(ScriptPlanError, match="container_name must be a lowercase identifier"):
            script_plan(container_name=name)

    @pytest.mark.parametrize("name", ["vllm_qwen32b", "trt_gptoss120b", "vllm_qwen8b_fp8"])
    def test_a_real_device_name_is_accepted(self, name):
        assert script_plan(container_name=name)


class TestTheImageReferenceIsOpaque:
    @pytest.mark.parametrize(
        "reference",
        [
            "nvcr.io/nvidia/vllm:26.03.post1-py3",
            "nvcr.io/nvidia/vllm@sha256:" + "3" * 64,
            IMAGE,
        ],
    )
    def test_both_pinning_forms_are_accepted(self, reference):
        # Whether the supplier pins by tag or by digest is its statement, not this interface's.
        assert script_plan(image_pin=reference)

    @pytest.mark.parametrize("reference", ["nvcr.io/x y", "$(cat x)", "img;rm", "", None, 7])
    def test_a_reference_that_is_not_a_bare_token_is_refused(self, reference):
        with pytest.raises(ScriptPlanError, match="image_pin must be a bare image reference"):
            script_plan(image_pin=reference)


class TestTheArgvAndItsSplit:
    @pytest.mark.parametrize("argv", [(), ["vllm"], "vllm serve", None])
    def test_an_argv_that_is_not_a_non_empty_tuple_is_refused(self, argv):
        with pytest.raises(ScriptPlanError, match="argv must be a non-empty tuple"):
            script_plan(argv=argv, entrypoint_len=1)

    @pytest.mark.parametrize("argument", ["", "   ", None, 7])
    def test_an_empty_argument_is_refused(self, argument):
        with pytest.raises(ScriptPlanError, match=r"argv\[1\]"):
            script_plan(argv=("vllm", argument), entrypoint_len=1)

    @pytest.mark.parametrize("length", [0, -1, 4, "2", 2.0, True, None])
    def test_a_split_that_does_not_split_the_argv_is_refused(self, length):
        with pytest.raises(ScriptPlanError, match="does not split"):
            script_plan(argv=("vllm", "serve", "x"), entrypoint_len=length)


class TestTheContainerVocabulariesAreClosed:
    @pytest.mark.parametrize("mode", ["none", "container", "HOST", "", None])
    def test_an_unknown_network_mode_is_refused(self, mode):
        with pytest.raises(ScriptPlanError, match="network_mode must be one of"):
            script_plan(network_mode=mode)

    @pytest.mark.parametrize("mode", ["private", "shareable", "HOST", "", None])
    def test_an_unknown_ipc_mode_is_refused(self, mode):
        with pytest.raises(ScriptPlanError, match="ipc_mode must be one of"):
            script_plan(ipc_mode=mode)

    @pytest.mark.parametrize("request_", ["none", "device=0", "ALL", "", None])
    def test_an_unknown_gpu_request_is_refused(self, request_):
        with pytest.raises(ScriptPlanError, match="gpu_request must be one of"):
            script_plan(gpu_request=request_)

    def test_the_vocabularies_match_the_evidenced_sets(self):
        assert sp.NETWORK_MODES == ("bridge", "host")
        assert sp.IPC_MODES == ("host",)
        assert sp.GPU_REQUESTS == ("all",)
        assert sp.ULIMIT_NAMES == ("memlock", "stack")
        assert sp.MOUNT_MODES == ("ro", "rw")


class TestUlimitsPublishAndMounts:
    @pytest.mark.parametrize("name", ["nofile", "MEMLOCK", "core", ""])
    def test_an_unknown_ulimit_name_is_refused(self, name):
        with pytest.raises(ScriptPlanError, match="ulimit name must be one of"):
            sp.Ulimit(name, -1, -1)

    @pytest.mark.parametrize("value", [0, -2, "1", 1.0, True, None])
    def test_a_limit_that_is_not_positive_or_unlimited_is_refused(self, value):
        with pytest.raises(ScriptPlanError, match="must be a positive int or -1"):
            sp.Ulimit("stack", value, 1)

    def test_a_repeated_ulimit_name_is_refused(self):
        with pytest.raises(ScriptPlanError, match="ulimits repeats name"):
            script_plan(ulimits=(sp.Ulimit("stack", 1, 1), sp.Ulimit("stack", 2, 2)))

    @pytest.mark.parametrize("port", [0, -1, 65536, "8001", 8001.0, True, None])
    def test_a_port_outside_the_range_is_refused(self, port):
        with pytest.raises(ScriptPlanError, match="must be an int in 1..65535"):
            sp.PublishEntry(port, 8000)

    def test_a_publish_entry_under_host_networking_is_refused(self):
        with pytest.raises(ScriptPlanError, match="publish is stated only under network_mode"):
            script_plan(publish=(sp.PublishEntry(8001, 8000),))

    def test_a_publish_entry_under_bridge_networking_is_accepted(self):
        assert script_plan(network_mode="bridge", publish=(sp.PublishEntry(8001, 8000),))

    @pytest.mark.parametrize("mode", ["RW", "z", "rw,Z", "", None])
    def test_an_unknown_mount_mode_is_refused(self, mode):
        with pytest.raises(ScriptPlanError, match="mount mode must be one of"):
            sp.Mount("/mnt/models", "/root/.cache", mode)

    @pytest.mark.parametrize(
        "path",
        ["models", "./models", "/mnt/../etc", "/mnt//x", "/mnt/my models", "C:/models", "", None],
    )
    def test_a_mount_path_that_is_not_absolute_posix_is_refused(self, path):
        with pytest.raises(ScriptPlanError, match="mount source"):
            sp.Mount(path, "/root/.cache", "rw")

    def test_two_mounts_onto_one_target_are_refused(self):
        mounts = (sp.Mount("/mnt/a", "/root/x", "rw"), sp.Mount("/mnt/b", "/root/x", "ro"))
        with pytest.raises(ScriptPlanError, match="mounts repeats target"):
            script_plan(mounts=mounts)


class TestSecretsAreNamesAndASource:
    @pytest.mark.parametrize("name", ["hf token", "1TOKEN", "", None, 7])
    def test_a_name_that_is_not_a_variable_name_is_refused(self, name):
        with pytest.raises(ScriptPlanError, match="is not a variable name"):
            script_plan(secret_names=(name,))

    def test_a_repeated_secret_name_is_refused(self):
        with pytest.raises(ScriptPlanError, match="secret_names repeats"):
            script_plan(secret_names=("HF_TOKEN", "HF_TOKEN"))

    def test_a_secret_and_an_ordinary_variable_may_not_share_a_name(self):
        with pytest.raises(ScriptPlanError, match="both set"):
            script_plan(
                environment=(pl.EnvironmentEntry("HF_TOKEN", "leaked"),), secret_names=("HF_TOKEN",)
            )

    def test_a_secret_without_a_source_is_refused(self):
        # The guard the projector emits would be unsatisfiable: nothing would have exported it.
        with pytest.raises(ScriptPlanError, match="no secrets_source_path"):
            script_plan(secrets_source_path=None)

    def test_no_secret_and_no_source_is_legal(self):
        assert script_plan(secret_names=(), secrets_source_path=None)

    @pytest.mark.parametrize(
        "path", [".config/x", "~", "~x/y", "/etc/../x", "/etc/my secrets", "C:\\x", "", None]
    )
    def test_a_source_path_outside_the_grammar_is_refused(self, path):
        with pytest.raises(ScriptPlanError, match="secrets_source_path"):
            script_plan(secrets_source_path=path)

    @pytest.mark.parametrize("path", ["~/.config/gepetto/secrets.env", "/etc/gepetto/secrets.env"])
    def test_both_source_path_forms_are_accepted(self, path):
        assert script_plan(secrets_source_path=path)


class TestTheManifestIsOpaqueBytes:
    @pytest.mark.parametrize("payload", ['{"a":1}', b"", {}, None, 7])
    def test_a_payload_that_is_not_non_empty_bytes_is_refused(self, payload):
        with pytest.raises(ScriptPlanError, match="manifest_payload must be non-empty bytes"):
            script_plan(manifest_payload=payload)

    def test_any_bytes_are_accepted_because_the_schema_is_not_this_interface_s(self):
        for payload in (b"\x00\xff", b"not json at all", b"{}"):
            assert script_plan(manifest_payload=payload)

    @pytest.mark.parametrize("path", ["gepetto.json", "/tmp/../etc/x", "C:/tmp/x", "", None])
    def test_a_manifest_path_that_is_not_absolute_posix_is_refused(self, path):
        with pytest.raises(ScriptPlanError, match="manifest_path"):
            script_plan(manifest_path=path)


class TestTheInterfaceNamesNoOrgan:
    def test_no_member_field_name_carries_an_organ_marker(self):
        offenders = [
            name
            for name in sp.field_names()
            for marker in pl.FORBIDDEN_FIELD_MARKERS
            if marker in name
        ]
        assert offenders == []

    def test_the_image_field_is_named_for_the_pin_not_for_the_digest(self):
        # `image_digest` would trip the marker guard, which is the point of the name.
        assert "image_pin" in sp.SCRIPT_PLAN_AXES
        assert "image_digest" not in sp.SCRIPT_PLAN_AXES

    def test_the_axes_are_derived_from_the_dataclass(self):
        assert sp.SCRIPT_PLAN_AXES == tuple(f.name for f in dataclasses.fields(sp.ScriptPlan))

    def test_every_member_type_is_covered_by_the_guard(self):
        assert sp.ScriptPlan in sp.SCRIPT_PLAN_MEMBER_TYPES
        for kind in (sp.Mount, sp.PublishEntry, sp.Ulimit):
            assert kind in sp.SCRIPT_PLAN_MEMBER_TYPES
