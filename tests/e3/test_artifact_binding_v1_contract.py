# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Artifact Binding v1 Contract Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.ArtifactBindingV1Tests"
# FilePath: "tests/e3/test_artifact_binding_v1_contract.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-28"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Contract tests for immutable artifact bindings and structured renderer inputs: field
#   discipline, the three uniqueness axes, container-target grammar, and the content scan
#   that keeps paths, endpoints, digests, commands and YAML out of a renderer input.
# Version: "0.1.0"
# DocID: "7744bfca825153399b339cf4d20ab4995213405328c29c8de89de2b1358088ec"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.ArtifactBindingV1", "E3.LlmacContracts.ProfileV1TestSupport"]
# DependsOn: ["pip:pytest"]
# ---

import pytest

from Gepetto.E3.llmac.contracts import artifact_binding_v1 as ab
from Gepetto.E3.llmac.contracts import resolved_launch_v1 as rl
from Gepetto.E3.llmac.contracts.artifact_binding_v1 import ArtifactBindingError

from .profile_v1_test_support import PLUGIN_DIGEST, artifact_binding, autodeploy_input

OTHER_DIGEST = "sha256:" + "9" * 64


class TestBindingShape:
    def test_a_valid_binding_validates(self):
        assert ab.validate_artifact_bindings([artifact_binding()])

    def test_an_empty_list_validates(self):
        assert ab.validate_artifact_bindings([]) == []

    def test_the_field_set_is_exact(self):
        assert ab.ARTIFACT_BINDING_FIELDS == (
            "artifact_role",
            "artifact_ref",
            "content_sha256",
            "container_target",
            "mode",
        )

    @pytest.mark.parametrize("field", ab.ARTIFACT_BINDING_FIELDS)
    def test_every_field_is_required(self, field):
        entry = artifact_binding()
        del entry[field]
        with pytest.raises(ArtifactBindingError, match="missing required field"):
            ab.validate_artifact_bindings([entry])

    def test_an_unknown_field_is_refused(self):
        entry = dict(artifact_binding(), source_path="/opt/x")
        with pytest.raises(ArtifactBindingError, match="has unknown field"):
            ab.validate_artifact_bindings([entry])

    @pytest.mark.parametrize("value", ["two words", "read/write", "", 7, None])
    def test_the_binding_role_is_a_strict_token(self, value):
        with pytest.raises(ArtifactBindingError, match="must be a strict token"):
            ab.validate_artifact_bindings([artifact_binding(artifact_role=value)])

    @pytest.mark.parametrize("mode", ab.MOUNT_MODES)
    def test_both_mount_modes_are_accepted(self, mode):
        assert ab.validate_artifact_bindings([artifact_binding(mode=mode)])

    @pytest.mark.parametrize("value", ["two words", "read/write", "RW", "z", "ro,Z", "", 7, None])
    def test_the_mode_is_narrowed_to_the_closed_pair(self, value):
        # D-B12: the mode was a free token; a projector cannot emit an option it has no
        # vocabulary for, and a mount and its binding are compared field for field.
        with pytest.raises(ArtifactBindingError, match="mode must be one of"):
            ab.validate_artifact_bindings([artifact_binding(mode=value)])

    def test_the_mode_refusal_names_the_narrowing(self):
        with pytest.raises(ArtifactBindingError, match="deliberately narrowed"):
            ab.validate_artifact_bindings([artifact_binding(mode="z")])

    def test_the_mode_vocabulary_is_the_same_one_the_resolved_launch_narrowed_its_mounts_to(self):
        # Declared in two modules until the Resolved Launch can alias this one; a mount and the
        # binding it resolves are compared field for field, so a drift here would let a
        # descriptor state a mode its own Profile could not.
        assert ab.MOUNT_MODES == rl.MOUNT_MODES

    @pytest.mark.parametrize(
        "ref", ["mount:a b", "$(cat x)", "ref=value", "--plugin", "", 7, "a;b"]
    )
    def test_the_reference_is_opaque_and_non_executable(self, ref):
        with pytest.raises(ArtifactBindingError, match="must be a strict non-executable reference"):
            ab.validate_artifact_bindings([artifact_binding(artifact_ref=ref)])

    @pytest.mark.parametrize("digest", ["7" * 64, "sha256:short", "sha512:" + "7" * 64, "", None])
    def test_the_digest_must_be_a_valid_sha256(self, digest):
        with pytest.raises(ArtifactBindingError):
            ab.validate_artifact_bindings([artifact_binding(content_sha256=digest)])

    @pytest.mark.parametrize(
        "target",
        ["relative/path", "C:/app/x.py", "C:\\app\\x.py", "/app/../etc", "/app/./x", "/app//x", "", None],
    )
    def test_the_container_target_must_be_absolute_and_canonical(self, target):
        with pytest.raises(ArtifactBindingError, match="container_target"):
            ab.validate_artifact_bindings([artifact_binding(container_target=target)])

    def test_the_list_must_be_a_list(self):
        with pytest.raises(ArtifactBindingError, match="must be a list"):
            ab.validate_artifact_bindings({"artifact_ref": "mount:x"})

    def test_the_list_must_be_sorted(self):
        first = artifact_binding(artifact_role="A_ROLE", artifact_ref="mount:a", container_target="/app/a")
        second = artifact_binding(artifact_role="B_ROLE", artifact_ref="mount:b", container_target="/app/b")
        with pytest.raises(ArtifactBindingError, match="must be sorted"):
            ab.validate_artifact_bindings([second, first])


class TestTheThreeUniquenessAxes:
    @pytest.mark.parametrize("field", ab.BINDING_UNIQUE_FIELDS)
    def test_a_repeated_axis_is_ambiguous_and_refuses(self, field):
        distinct = {
            "artifact_role": ["A_ROLE", "B_ROLE"],
            "artifact_ref": ["mount:a", "mount:b"],
            "container_target": ["/app/a", "/app/b"],
        }
        entries = []
        for index in range(2):
            values = {name: distinct[name][index] for name in ab.BINDING_UNIQUE_FIELDS}
            values[field] = distinct[field][0]  # the axis under test is shared
            entries.append(artifact_binding(**values))
        entries.sort(key=lambda e: (e["artifact_role"], e["artifact_ref"], e["container_target"]))
        with pytest.raises(ArtifactBindingError, match=f"more than one binding for {field}"):
            ab.validate_artifact_bindings(entries)

    def test_two_fully_distinct_bindings_validate(self):
        entries = [
            artifact_binding(artifact_role="A_ROLE", artifact_ref="mount:a", container_target="/app/a"),
            artifact_binding(artifact_role="B_ROLE", artifact_ref="mount:b", container_target="/app/b"),
        ]
        assert ab.validate_artifact_bindings(entries)

    def test_the_same_bytes_may_back_two_distinct_bindings(self):
        """Digest is not an identity axis: one file may legitimately land in two places."""
        entries = [
            artifact_binding(artifact_role="A_ROLE", artifact_ref="mount:a", container_target="/app/a"),
            artifact_binding(artifact_role="B_ROLE", artifact_ref="mount:b", container_target="/app/b"),
        ]
        assert entries[0]["content_sha256"] == entries[1]["content_sha256"] == PLUGIN_DIGEST
        assert ab.validate_artifact_bindings(entries)


class TestGeneratedArtifactInputShape:
    def test_a_valid_input_validates(self):
        assert ab.validate_generated_artifact_inputs([autodeploy_input()])

    def test_an_empty_list_validates(self):
        assert ab.validate_generated_artifact_inputs([]) == []

    def test_the_field_set_is_exact(self):
        assert ab.GENERATED_INPUT_FIELDS == ("artifact_role", "renderer_input")

    def test_the_role_vocabulary_is_closed(self):
        # Sorted, because both the Profile inputs and the Resolved Launch refs are sorted by
        # role: a vocabulary in another order would make one of those lists look unsorted.
        assert ab.GENERATED_ARTIFACT_ROLES == ("LAUNCH_SCRIPT", "TRT_AUTODEPLOY_CONFIG")
        assert list(ab.GENERATED_ARTIFACT_ROLES) == sorted(ab.GENERATED_ARTIFACT_ROLES)

    @pytest.mark.parametrize("role", ab.GENERATED_ARTIFACT_ROLES)
    def test_every_declared_role_is_accepted_as_an_input(self, role):
        assert ab.validate_generated_artifact_inputs([dict(autodeploy_input(), artifact_role=role)])

    def test_the_launch_script_role_carries_structure_and_never_script_bytes(self):
        # The projected script's bytes live behind a digest; a renderer input that carried
        # shell text would put them inside the Profile, which the scan refuses on five counts.
        entry = dict(
            autodeploy_input(),
            artifact_role=ab.ROLE_LAUNCH_SCRIPT,
            renderer_input={"shell_dialect": "BASH"},
        )
        assert ab.validate_generated_artifact_inputs([entry])
        with pytest.raises(ArtifactBindingError):
            ab.validate_generated_artifact_inputs(
                [dict(entry, renderer_input={"script": "docker run --rm $IMAGE"})]
            )

    def test_two_roles_must_be_sorted_and_unrepeated(self):
        first, second = ab.GENERATED_ARTIFACT_ROLES
        forward = [
            dict(autodeploy_input(), artifact_role=first),
            dict(autodeploy_input(), artifact_role=second),
        ]
        assert ab.validate_generated_artifact_inputs(forward)
        with pytest.raises(ArtifactBindingError, match="must be sorted by artifact_role"):
            ab.validate_generated_artifact_inputs(list(reversed(forward)))
        with pytest.raises(ArtifactBindingError, match="more than one input for role"):
            ab.validate_generated_artifact_inputs([forward[0], dict(forward[0])])

    @pytest.mark.parametrize("role", ["AUTODEPLOY", "trt_autodeploy_config", "", None])
    def test_an_unknown_role_is_refused(self, role):
        entry = dict(autodeploy_input(), artifact_role=role)
        with pytest.raises(ArtifactBindingError, match="artifact_role must be one of"):
            ab.validate_generated_artifact_inputs([entry])

    @pytest.mark.parametrize("field", ab.GENERATED_INPUT_FIELDS)
    def test_every_field_is_required(self, field):
        entry = autodeploy_input()
        del entry[field]
        with pytest.raises(ArtifactBindingError, match="missing required field"):
            ab.validate_generated_artifact_inputs([entry])

    def test_an_unknown_field_is_refused(self):
        entry = dict(autodeploy_input(), sha256=OTHER_DIGEST)
        with pytest.raises(ArtifactBindingError, match="has unknown field"):
            ab.validate_generated_artifact_inputs([entry])

    def test_a_repeated_role_is_refused(self):
        with pytest.raises(ArtifactBindingError, match="more than one input for role"):
            ab.validate_generated_artifact_inputs([autodeploy_input(), autodeploy_input()])

    @pytest.mark.parametrize("value", [[], "config", 7, None])
    def test_the_renderer_input_must_be_a_mapping(self, value):
        entry = dict(autodeploy_input(), renderer_input=value)
        with pytest.raises(ArtifactBindingError, match="renderer_input must be a mapping"):
            ab.validate_generated_artifact_inputs([entry])

    def test_an_empty_renderer_input_is_refused(self):
        entry = dict(autodeploy_input(), renderer_input={})
        with pytest.raises(ArtifactBindingError, match="must state something"):
            ab.validate_generated_artifact_inputs([entry])


class TestRendererInputAcceptsCanonicalStructure:
    @pytest.mark.parametrize(
        "renderer_input",
        [
            {"max_seq_len": 8192},
            {"free_gpu_memory_fraction": 0.8},
            {"enable_chunked_prefill": True},
            {"attn_backend": "triton"},
            {"moe_config": {"backend": "MARLIN"}},
            {"nvfp4_gemm_config": {"allowed_backends": ["marlin"]}},
            {"speculative_config": {"method": "mtp", "num_speculative_tokens": 2}},
            {"disabled": None},
        ],
        ids=lambda v: ",".join(sorted(v)),
    )
    def test_structured_configuration_values_are_accepted(self, renderer_input):
        entry = dict(autodeploy_input(), renderer_input=renderer_input)
        assert ab.validate_generated_artifact_inputs([entry])

    def test_nesting_is_walked_to_the_leaves(self):
        entry = dict(
            autodeploy_input(),
            renderer_input={"outer": {"inner": [{"deep": "/etc/passwd"}]}},
        )
        with pytest.raises(ArtifactBindingError, match="renderer_input.outer.inner\\[0\\].deep"):
            ab.validate_generated_artifact_inputs([entry])

    @pytest.mark.parametrize("key", ["has space", "has/slash", "", 7])
    def test_a_key_must_be_a_token(self, key):
        entry = dict(autodeploy_input(), renderer_input={key: 1})
        with pytest.raises(ArtifactBindingError):
            ab.validate_generated_artifact_inputs([entry])

    @pytest.mark.parametrize("value", [{"a"}, object()])
    def test_an_uncanonicalizable_leaf_is_refused(self, value):
        entry = dict(autodeploy_input(), renderer_input={"knob": value})
        with pytest.raises(ArtifactBindingError, match="must be structured data or a scalar"):
            ab.validate_generated_artifact_inputs([entry])


class TestRendererInputRefusesDecidedContent:
    def _refuses(self, value, pattern):
        entry = dict(autodeploy_input(), renderer_input={"knob": value})
        with pytest.raises(ArtifactBindingError, match=pattern):
            ab.validate_generated_artifact_inputs([entry])

    @pytest.mark.parametrize(
        "value", ["/root/models", "/app/config.yaml", "C:\\models", "\\\\server\\share", "/"]
    )
    def test_a_host_or_absolute_path_is_refused(self, value):
        self._refuses(value, "names an absolute path")

    @pytest.mark.parametrize(
        "value", ["http://127.0.0.1:8001", "https://spark-509a/v1", "127.0.0.1:8001", "file://x"]
    )
    def test_an_endpoint_is_refused(self, value):
        self._refuses(value, "names an endpoint")

    @pytest.mark.parametrize("value", ["sha256:" + "a" * 64, "b" * 64])
    def test_a_content_digest_is_refused(self, value):
        self._refuses(value, "carries a content digest")

    @pytest.mark.parametrize(
        "value",
        ["---\nmax_seq_len: 8192", "max_seq_len: 8192", "a: b\nc: d", "line\nline"],
    )
    def test_hand_authored_yaml_is_refused(self, value):
        self._refuses(value, "carries hand-authored document text")

    @pytest.mark.parametrize(
        "value", ["rm -rf tmp", "$(id)", "a; b", "a | b", "--enable-x", "`whoami`", "a && b"]
    )
    def test_a_command_or_flag_is_refused(self, value):
        self._refuses(value, "carries command or flag syntax")

    @pytest.mark.parametrize("value", ["two words", "trailing ", "a\tb"])
    def test_anything_that_is_not_a_config_token_is_refused(self, value):
        entry = dict(autodeploy_input(), renderer_input={"knob": value})
        with pytest.raises(ArtifactBindingError):
            ab.validate_generated_artifact_inputs([entry])

    def test_a_forbidden_value_is_refused_at_any_depth(self):
        entry = dict(autodeploy_input(), renderer_input={"a": {"b": ["ok", "http://x/y"]}})
        with pytest.raises(ArtifactBindingError, match="names an endpoint"):
            ab.validate_generated_artifact_inputs([entry])


class TestBindingsByRef:
    def test_it_indexes_by_reference(self):
        entries = [
            artifact_binding(artifact_role="A_ROLE", artifact_ref="mount:a", container_target="/app/a"),
            artifact_binding(artifact_role="B_ROLE", artifact_ref="mount:b", container_target="/app/b"),
        ]
        assert sorted(ab.bindings_by_ref(entries)) == ["mount:a", "mount:b"]

    def test_an_empty_list_indexes_to_nothing(self):
        assert ab.bindings_by_ref([]) == {}
