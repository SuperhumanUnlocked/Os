# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Resolved Launch v1 Container Surface Contract Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.ResolvedLaunchV1ContainerTests"
# FilePath: "tests/e3/test_resolved_launch_v1_container_contract.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-29"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Contract tests for the optional container surface: closed vocabularies, container name
#   grammar, ulimits, publish map and its network_mode invariant, secrets source path, the
#   narrowed mount mode, and the omit-absent hash stability in both directions.
# Version: "0.1.0"
# DocID: "d70e2686a56d504cd0aee3071650ed71a504b9555c0445eba59cbcb0f4569f7d"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.ResolvedLaunchV1", "E3.LlmacContracts.ProfileV1TestSupport", "E3.LlmacContracts.ResolvedLaunchV1TestSupport", "E3.Llmac.Identity"]
# DependsOn: ["pip:pytest"]
# ---

"""The surface is device-bound, so every field is optional and none is ever defaulted. What
these tests mostly prove is refusal: an unknown mode, an unpaired limit, a published port
under host networking. The hash-stability pair is the load-bearing half — it is fixed now,
while zero real records exist.
"""

import json
import pathlib

import pytest

from Gepetto.E3.llmac.contracts import resolved_launch_v1 as rl
from Gepetto.E3.llmac.contracts.resolved_launch_v1 import ResolvedLaunchError
from Gepetto.E3.llmac.identity import canonical_bytes, sha256_id

from .profile_v1_test_support import profile
from .resolved_launch_v1_test_support import mount, resolved_launch

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
SCENARIO_RESOLVED_LAUNCH = (
    REPO_ROOT
    / "Gepetto"
    / "E3"
    / "llmac"
    / "scenarios"
    / "vllm-nemotron.scenario"
    / "resolved_launch.json"
)

# The Spark surface as the sixteen device scripts state it, which is what every field below
# is shaped for. `--network host` is why no publish map appears here.
SPARK_SURFACE = {
    "container_name": "vllm_nemotron_nano30b",
    "network_mode": "host",
    "ipc_mode": "host",
    "gpu_request": "all",
    "ulimits": {"memlock": {"soft": -1, "hard": -1}, "stack": {"soft": 67108864, "hard": 67108864}},
    "secrets_source_path": "~/.config/gepetto/secrets.env",
}
# The ProArt surface: default bridge networking with published ports, the one real evidence
# that both network modes and the publish map are needed at all.
BRIDGE_SURFACE = {
    "network_mode": "bridge",
    "publish_map": [{"host_port": 8001, "container_port": 8000}],
}

# Every container name the sixteen scripts set, so the grammar is proven against reality
# rather than against an invented sample.
REAL_CONTAINER_NAMES = (
    "trt_gptoss120b",
    "trt_llama4scout",
    "trt_llama70b",
    "trt_phi4",
    "trt_qwen30b",
    "trt_qwen32b",
    "vllm_gptoss120b",
    "vllm_gptoss20b",
    "vllm_llama70b",
    "vllm_llama8b",
    "vllm_nemotron_nano30b",
    "vllm_phi4",
    "vllm_qwen14b",
    "vllm_qwen32b",
    "vllm_qwen8b",
    "vllm_qwen8b_fp8",
)


def one(field):
    """The single-field descriptor for `field`, so a refusal cannot be another field's."""
    return {field: SPARK_SURFACE[field]} if field in SPARK_SURFACE else dict(BRIDGE_SURFACE)


class TestEverySurfaceFieldIsOptional:
    def test_the_base_descriptor_states_none_of_them(self):
        descriptor = resolved_launch()
        assert not set(rl.CONTAINER_SURFACE_FIELDS) & set(descriptor)
        assert rl.validate_resolved_launch(descriptor) is descriptor

    @pytest.mark.parametrize("field", rl.CONTAINER_SURFACE_FIELDS)
    def test_each_field_stands_alone(self, field):
        assert rl.validate_resolved_launch(resolved_launch(**one(field)))

    def test_the_whole_spark_surface_is_valid_together(self):
        assert rl.validate_resolved_launch(resolved_launch(**SPARK_SURFACE))

    def test_the_whole_bridge_surface_is_valid_together(self):
        assert rl.validate_resolved_launch(resolved_launch(**BRIDGE_SURFACE))

    @pytest.mark.parametrize("field", rl.CONTAINER_SURFACE_FIELDS)
    def test_an_absent_field_is_not_filled_in(self, field):
        assert field not in rl.validate_resolved_launch(resolved_launch())

    def test_a_neighbouring_unknown_field_is_still_refused(self):
        with pytest.raises(ResolvedLaunchError, match="unknown field"):
            rl.validate_resolved_launch(resolved_launch(container_runtime="podman"))

    def test_a_required_field_is_still_demanded(self):
        descriptor = resolved_launch(**SPARK_SURFACE)
        del descriptor["mounts"]
        with pytest.raises(ResolvedLaunchError, match="missing required field"):
            rl.validate_resolved_launch(descriptor)

    def test_the_helper_returns_only_the_present_subset(self):
        assert rl.validate_container_surface({}) == {}
        assert rl.validate_container_surface(dict(SPARK_SURFACE)) == SPARK_SURFACE

    def test_the_helper_ignores_fields_that_are_not_its_own(self):
        assert rl.validate_container_surface({"endpoint": "http://x", "ipc_mode": "host"}) == {
            "ipc_mode": "host"
        }


class TestContainerName:
    @pytest.mark.parametrize("name", REAL_CONTAINER_NAMES)
    def test_every_real_device_name_is_accepted(self, name):
        assert rl.validate_resolved_launch(resolved_launch(container_name=name))

    @pytest.mark.parametrize(
        "name",
        [
            "Vllm_qwen32b",
            "vllm-qwen32b",
            "_vllm",
            "8vllm",
            "vllm qwen32b",
            "vllm.qwen32b",
            "vllm/qwen32b",
            "vllm$(id)",
            "vllm\nqwen",
            "",
            "   ",
            None,
            8001,
            True,
        ],
    )
    def test_a_name_outside_the_grammar_is_refused(self, name):
        with pytest.raises(ResolvedLaunchError, match="container_name must be a lowercase"):
            rl.validate_resolved_launch(resolved_launch(container_name=name))

    def test_a_repeated_name_is_not_this_contract_s_refusal(self):
        # No authority in reach can say what else holds the name; the destructive-collision
        # semantics are documented in the W6-B concept, not solved here.
        first = resolved_launch(container_name="vllm_qwen32b")
        second = resolved_launch(container_name="vllm_qwen32b", endpoint="http://127.0.0.1:9001/v1")
        assert rl.validate_resolved_launch(first)
        assert rl.validate_resolved_launch(second)


class TestClosedVocabularies:
    @pytest.mark.parametrize("mode", rl.NETWORK_MODES)
    def test_every_network_mode_member_is_accepted(self, mode):
        extra = {"publish_map": [{"host_port": 8001, "container_port": 8000}]}
        fields = {"network_mode": mode}
        fields.update(extra if mode == rl.NETWORK_MODE_BRIDGE else {})
        assert rl.validate_resolved_launch(resolved_launch(**fields))

    @pytest.mark.parametrize("mode", ["none", "container", "HOST", "bridge0", "", None, 0])
    def test_an_unknown_network_mode_is_refused(self, mode):
        with pytest.raises(ResolvedLaunchError, match="network_mode must be one of"):
            rl.validate_resolved_launch(resolved_launch(network_mode=mode))

    @pytest.mark.parametrize("mode", ["private", "shareable", "none", "HOST", "", None])
    def test_an_unknown_ipc_mode_is_refused(self, mode):
        with pytest.raises(ResolvedLaunchError, match="ipc_mode must be one of"):
            rl.validate_resolved_launch(resolved_launch(ipc_mode=mode))

    @pytest.mark.parametrize("request_", ["none", "0", "device=0", "ALL", 1, "", None])
    def test_an_unknown_gpu_request_is_refused(self, request_):
        with pytest.raises(ResolvedLaunchError, match="gpu_request must be one of"):
            rl.validate_resolved_launch(resolved_launch(gpu_request=request_))

    def test_the_vocabularies_are_the_evidenced_sets(self):
        assert rl.NETWORK_MODES == ("bridge", "host")
        assert rl.IPC_MODES == ("host",)
        assert rl.GPU_REQUESTS == ("all",)
        assert rl.ULIMIT_NAMES == ("memlock", "stack")
        assert rl.MOUNT_MODES == ("ro", "rw")


class TestUlimits:
    @pytest.mark.parametrize("name", rl.ULIMIT_NAMES)
    def test_each_allowed_name_stands_alone(self, name):
        limits = {name: SPARK_SURFACE["ulimits"][name]}
        assert rl.validate_resolved_launch(resolved_launch(ulimits=limits))

    def test_an_empty_mapping_is_valid(self):
        assert rl.validate_resolved_launch(resolved_launch(ulimits={}))

    @pytest.mark.parametrize("name", ["nofile", "memlock ", "MEMLOCK", "core"])
    def test_an_unknown_limit_name_is_refused(self, name):
        with pytest.raises(ResolvedLaunchError, match="ulimits has unknown name"):
            rl.validate_resolved_launch(resolved_launch(ulimits={name: {"soft": 1, "hard": 1}}))

    @pytest.mark.parametrize("field", rl.ULIMIT_FIELDS)
    def test_both_halves_are_required(self, field):
        entry = {"soft": -1, "hard": -1}
        del entry[field]
        with pytest.raises(ResolvedLaunchError, match=r"ulimits\[memlock\] missing required field"):
            rl.validate_resolved_launch(resolved_launch(ulimits={"memlock": entry}))

    def test_an_extra_half_is_refused(self):
        with pytest.raises(ResolvedLaunchError, match=r"ulimits\[memlock\] has unknown field"):
            rl.validate_resolved_launch(
                resolved_launch(ulimits={"memlock": {"soft": -1, "hard": -1, "unit": "bytes"}})
            )

    @pytest.mark.parametrize("limit", [0, -2, "67108864", 67108864.0, True, None, [-1]])
    def test_a_limit_that_is_not_a_positive_int_or_unlimited_is_refused(self, limit):
        with pytest.raises(ResolvedLaunchError, match=r"ulimits\[stack\].soft must be"):
            rl.validate_resolved_launch(
                resolved_launch(ulimits={"stack": {"soft": limit, "hard": 67108864}})
            )

    @pytest.mark.parametrize("limit", [rl.ULIMIT_UNLIMITED, 1, 67108864])
    def test_unlimited_and_positive_are_both_accepted(self, limit):
        assert rl.validate_resolved_launch(
            resolved_launch(ulimits={"stack": {"soft": limit, "hard": limit}})
        )

    def test_a_non_mapping_is_refused(self):
        with pytest.raises(ResolvedLaunchError, match="ulimits must be a mapping"):
            rl.validate_resolved_launch(resolved_launch(ulimits=[("memlock", -1)]))

    def test_a_non_mapping_entry_is_refused(self):
        with pytest.raises(ResolvedLaunchError, match=r"ulimits\[memlock\] must be a mapping"):
            rl.validate_resolved_launch(resolved_launch(ulimits={"memlock": -1}))


class TestPublishMap:
    def test_a_bridge_mapping_is_accepted(self):
        assert rl.validate_resolved_launch(resolved_launch(**BRIDGE_SURFACE))

    def test_an_empty_list_under_bridge_is_accepted(self):
        assert rl.validate_resolved_launch(
            resolved_launch(network_mode="bridge", publish_map=[])
        )

    @pytest.mark.parametrize("field", rl.PUBLISH_FIELDS)
    def test_every_port_is_required(self, field):
        entry = {"host_port": 8001, "container_port": 8000}
        del entry[field]
        with pytest.raises(ResolvedLaunchError, match=r"publish_map\[0\] missing required field"):
            rl.validate_resolved_launch(
                resolved_launch(network_mode="bridge", publish_map=[entry])
            )

    def test_a_protocol_member_is_refused(self):
        # D-B11: no real published port states a protocol, so v1 does not carry one.
        with pytest.raises(ResolvedLaunchError, match=r"publish_map\[0\] has unknown field"):
            rl.validate_resolved_launch(
                resolved_launch(
                    network_mode="bridge",
                    publish_map=[{"host_port": 8001, "container_port": 8000, "protocol": "tcp"}],
                )
            )

    @pytest.mark.parametrize("field", rl.PUBLISH_FIELDS)
    @pytest.mark.parametrize("port", [0, -1, 65536, "8001", 8001.0, True, None])
    def test_a_port_outside_the_range_is_refused(self, field, port):
        entry = {"host_port": 8001, "container_port": 8000}
        entry[field] = port
        with pytest.raises(ResolvedLaunchError, match=rf"publish_map\[0\].{field} must be an int"):
            rl.validate_resolved_launch(
                resolved_launch(network_mode="bridge", publish_map=[entry])
            )

    @pytest.mark.parametrize("port", [rl.BIND_PORT_MIN, 8001, rl.PORT_MAX])
    def test_a_port_inside_the_range_is_accepted(self, port):
        assert rl.validate_resolved_launch(
            resolved_launch(
                network_mode="bridge", publish_map=[{"host_port": port, "container_port": 8000}]
            )
        )

    def test_the_list_must_be_sorted(self):
        entries = [
            {"host_port": 8002, "container_port": 8000},
            {"host_port": 8001, "container_port": 8000},
        ]
        with pytest.raises(ResolvedLaunchError, match="publish_map must be sorted"):
            rl.validate_resolved_launch(
                resolved_launch(network_mode="bridge", publish_map=entries)
            )

    def test_a_repeated_mapping_is_refused(self):
        entry = {"host_port": 8001, "container_port": 8000}
        with pytest.raises(ResolvedLaunchError, match="must not repeat a mapping"):
            rl.validate_resolved_launch(
                resolved_launch(network_mode="bridge", publish_map=[dict(entry), dict(entry)])
            )

    def test_two_container_ports_on_one_host_port_are_refused(self):
        entries = [
            {"host_port": 8001, "container_port": 8000},
            {"host_port": 8001, "container_port": 8001},
        ]
        with pytest.raises(ResolvedLaunchError, match="two container ports on one host_port"):
            rl.validate_resolved_launch(
                resolved_launch(network_mode="bridge", publish_map=entries)
            )

    def test_one_container_port_on_two_host_ports_is_accepted(self):
        entries = [
            {"host_port": 8001, "container_port": 8000},
            {"host_port": 8002, "container_port": 8000},
        ]
        assert rl.validate_resolved_launch(
            resolved_launch(network_mode="bridge", publish_map=entries)
        )

    def test_a_non_list_is_refused(self):
        with pytest.raises(ResolvedLaunchError, match="publish_map must be a list"):
            rl.validate_resolved_launch(
                resolved_launch(network_mode="bridge", publish_map={"8001": 8000})
            )


class TestPublishMapIsLegalOnlyUnderBridge:
    """The one cross-field invariant: under host networking the container already holds the
    port, so a published mapping would be a second and contradicting truth about it."""

    def test_a_mapping_under_host_networking_is_refused(self):
        with pytest.raises(ResolvedLaunchError, match="stated only under network_mode 'bridge'"):
            rl.validate_resolved_launch(
                resolved_launch(
                    network_mode="host", publish_map=[{"host_port": 8001, "container_port": 8000}]
                )
            )

    def test_a_mapping_without_a_stated_network_mode_is_refused(self):
        with pytest.raises(ResolvedLaunchError, match="stated only under network_mode 'bridge'"):
            rl.validate_resolved_launch(
                resolved_launch(publish_map=[{"host_port": 8001, "container_port": 8000}])
            )

    def test_bridge_without_a_mapping_is_legal(self):
        # A bridged container that publishes nothing is reachable from nowhere, which is odd
        # but not a contract breach — only the reverse direction is.
        assert rl.validate_resolved_launch(resolved_launch(network_mode="bridge"))

    def test_host_without_a_mapping_is_legal(self):
        assert rl.validate_resolved_launch(resolved_launch(network_mode="host"))


class TestSecretsSourcePath:
    @pytest.mark.parametrize(
        "path",
        [
            "~/.config/gepetto/secrets.env",
            "/etc/gepetto/secrets.env",
            "/opt/gepetto/config/secrets.env",
        ],
    )
    def test_an_absolute_or_home_prefixed_posix_path_is_accepted(self, path):
        assert rl.validate_resolved_launch(resolved_launch(secrets_source_path=path))

    @pytest.mark.parametrize(
        "path",
        [
            ".config/gepetto/secrets.env",
            "~",
            "~.config/secrets.env",
            "~~/secrets.env",
            "./secrets.env",
            "/etc/../root/secrets.env",
            "/etc//secrets.env",
            "/etc/gepetto/my secrets.env",
            "~/.config/gepetto/secrets.env\n",
            "",
            "   ",
            None,
            8001,
        ],
    )
    def test_a_path_outside_the_grammar_is_refused(self, path):
        with pytest.raises(ResolvedLaunchError, match="secrets_source_path"):
            rl.validate_resolved_launch(resolved_launch(secrets_source_path=path))

    @pytest.mark.parametrize("path", ["C:\\gepetto\\secrets.env", "~\\.config\\secrets.env"])
    def test_a_windows_path_is_refused_because_the_file_lives_on_the_device(self, path):
        with pytest.raises(ResolvedLaunchError, match="must use POSIX separators"):
            rl.validate_resolved_launch(resolved_launch(secrets_source_path=path))

    def test_the_home_prefix_is_never_expanded(self):
        path = "~/.config/gepetto/secrets.env"
        assert rl.validate_resolved_launch(resolved_launch(secrets_source_path=path))[
            "secrets_source_path"
        ] == path

    @pytest.mark.parametrize("char", ["\t", "\x00", "\x1b", "\r"])
    def test_a_control_character_is_refused(self, char):
        with pytest.raises(ResolvedLaunchError, match="secrets_source_path"):
            rl.validate_resolved_launch(
                resolved_launch(secrets_source_path=f"/etc/gepetto/secrets{char}.env")
            )


class TestTheMountModeIsNarrowed:
    """D-B11/E2: the free-token form is deliberately tightened. Zero real records exist, so
    nothing is invalidated retroactively."""

    @pytest.mark.parametrize("mode", rl.MOUNT_MODES)
    def test_both_members_are_accepted(self, mode):
        assert rl.validate_resolved_launch(resolved_launch(mounts=[mount(mode=mode)]))

    @pytest.mark.parametrize("mode", ["RW", "rw,z", "z", "ro,Z", "readonly", "", None, 1])
    def test_any_other_token_is_refused(self, mode):
        with pytest.raises(ResolvedLaunchError, match=r"mounts\[0\].mode must be one of"):
            rl.validate_resolved_launch(resolved_launch(mounts=[mount(mode=mode)]))

    def test_the_refusal_names_the_narrowing(self):
        with pytest.raises(ResolvedLaunchError, match="deliberately narrowed"):
            rl.validate_resolved_launch(resolved_launch(mounts=[mount(mode="z")]))


class TestOmittedSurfaceFieldsKeepTheHash:
    """The D-16 stability condition applied to this extension, in both directions."""

    def test_a_surface_free_descriptor_serializes_none_of_the_names(self):
        content = canonical_bytes(rl.resolved_launch_content(resolved_launch()))
        for field in rl.CONTAINER_SURFACE_FIELDS:
            assert f'"{field}"'.encode() not in content

    def test_a_surface_free_descriptor_hashes_exactly_the_pre_extension_field_set(self):
        descriptor = resolved_launch()
        pre_extension = {field: descriptor[field] for field in rl.RESOLVED_LAUNCH_FIELDS}
        del pre_extension[rl.RESOLVED_LAUNCH_HASH_FIELD]
        assert descriptor[rl.RESOLVED_LAUNCH_HASH_FIELD] == sha256_id(pre_extension)

    @pytest.mark.parametrize("field", rl.CONTAINER_SURFACE_FIELDS)
    def test_an_injected_null_would_have_moved_the_hash(self, field):
        descriptor = resolved_launch()
        nulled = dict(rl.resolved_launch_content(descriptor), **{field: None})
        assert sha256_id(nulled) != descriptor[rl.RESOLVED_LAUNCH_HASH_FIELD]

    @pytest.mark.parametrize("field", rl.CONTAINER_SURFACE_FIELDS)
    def test_adding_one_field_to_an_otherwise_equal_descriptor_moves_the_hash(self, field):
        record = profile()
        without = resolved_launch(record=record)
        with_field = resolved_launch(record=record, **one(field))
        assert (
            without[rl.RESOLVED_LAUNCH_HASH_FIELD] != with_field[rl.RESOLVED_LAUNCH_HASH_FIELD]
        )

    @pytest.mark.parametrize("field", rl.CONTAINER_SURFACE_FIELDS)
    def test_a_present_field_is_hashed(self, field):
        content = canonical_bytes(rl.resolved_launch_content(resolved_launch(**one(field))))
        assert f'"{field}"'.encode() in content

    def test_a_changed_container_name_moves_the_hash(self):
        record = profile()
        first = resolved_launch(record=record, container_name="vllm_qwen32b")
        second = resolved_launch(record=record, container_name="vllm_qwen8b")
        assert first[rl.RESOLVED_LAUNCH_HASH_FIELD] != second[rl.RESOLVED_LAUNCH_HASH_FIELD]

    def test_a_changed_ulimit_moves_the_hash(self):
        record = profile()
        first = resolved_launch(record=record, ulimits={"stack": {"soft": 67108864, "hard": 67108864}})
        second = resolved_launch(record=record, ulimits={"stack": {"soft": 67108864, "hard": -1}})
        assert first[rl.RESOLVED_LAUNCH_HASH_FIELD] != second[rl.RESOLVED_LAUNCH_HASH_FIELD]

    def test_ulimit_key_order_cannot_move_the_hash(self):
        record = profile()
        forward = {
            "memlock": {"soft": -1, "hard": -1},
            "stack": {"soft": 67108864, "hard": 67108864},
        }
        reversed_keys = {
            "stack": {"hard": 67108864, "soft": 67108864},
            "memlock": {"hard": -1, "soft": -1},
        }
        assert list(forward) != list(reversed_keys)
        first = resolved_launch(record=record, ulimits=forward)
        second = resolved_launch(record=record, ulimits=reversed_keys)
        assert first[rl.RESOLVED_LAUNCH_HASH_FIELD] == second[rl.RESOLVED_LAUNCH_HASH_FIELD]

    def test_publish_map_order_is_a_list_order_and_therefore_pinned_by_the_sort_rule(self):
        # A mapping's key order cannot reach the hash; a list's can, which is why the sort
        # rule exists rather than a canonicalization guarantee.
        entries = [
            {"host_port": 8001, "container_port": 8000},
            {"host_port": 8002, "container_port": 8000},
        ]
        content = canonical_bytes(
            rl.resolved_launch_content(
                rl.validate_resolved_launch(
                    resolved_launch(network_mode="bridge", publish_map=entries)
                )
            )
        )
        assert content.index(b'"host_port":8001') < content.index(b'"host_port":8002')


class TestTheScenarioCarriesTheRealSurface:
    """The committed SCENARIO record is the only place these fields hold real values."""

    @staticmethod
    def _descriptor():
        return json.loads(SCENARIO_RESOLVED_LAUNCH.read_text(encoding="utf-8"))

    def test_the_scenario_descriptor_validates(self):
        assert rl.validate_resolved_launch(self._descriptor())

    def test_the_scenario_states_the_spark_surface(self):
        descriptor = self._descriptor()
        for field, value in SPARK_SURFACE.items():
            assert descriptor[field] == value, field

    def test_the_scenario_publishes_no_port_because_it_is_host_networked(self):
        descriptor = self._descriptor()
        assert descriptor["network_mode"] == rl.NETWORK_MODE_HOST
        assert "publish_map" not in descriptor

    def test_the_scenario_hash_reproduces_from_its_own_content(self):
        descriptor = self._descriptor()
        assert descriptor[rl.RESOLVED_LAUNCH_HASH_FIELD] == rl.compute_resolved_launch_hash(
            descriptor
        )
