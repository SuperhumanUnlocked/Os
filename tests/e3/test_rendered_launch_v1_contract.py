# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Rendered Launch v1 Contract Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.RenderedLaunchV1Tests"
# FilePath: "tests/e3/test_rendered_launch_v1_contract.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-29"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Contract tests for Rendered Launch v1: payload closure, the COMMAND_READY-only status,
#   argv/entrypoint split, structural secret isolation, the payload digest, the input
#   identity proof and the drift classification order over injected re-render callables.
# Version: "0.1.0"
# DocID: "df698353080b79cc745cb62d3d6206307745e4b1fcf48b6c56a763fea39f8ee8"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.RenderedLaunchV1", "E3.LlmacContracts.ResolvedLaunchV1", "E3.LlmacContracts.ProfileV1TestSupport", "E3.LlmacContracts.ResolvedLaunchV1TestSupport"]
# DependsOn: ["pip:pytest"]
# ---

"""The renderer is EC's and lands in AP-4, so every re-render here is an injected callable.
Nothing in this file renders a command or claims that a rendered one is correct.
"""

import copy

import pytest

from Gepetto.E3.llmac.contracts import rendered_launch_v1 as rd
from Gepetto.E3.llmac.contracts import resolved_launch_v1 as rl
from Gepetto.E3.llmac.contracts.rendered_launch_v1 import RenderedLaunchError
from Gepetto.E3.llmac.identity import canonical_bytes, sha256_id

from .profile_v1_test_support import profile
from .resolved_launch_v1_test_support import resolved_launch

RENDERER_ID = "gepetto-w6-renderer"
RENDERER_VERSION = "0.1.0"
SECRET_REF = "secret:hf-token"
ARGV = ["vllm", "serve", "nvidia/Gemma-4-31B-IT-NVFP4", "--gpu-memory-utilization", "0.8"]


def inputs():
    record = profile()
    return record, resolved_launch(record=record)


def payload(*, record=None, descriptor=None, **overrides):
    """Sealed last, so the digest covers the payload the overrides actually produced."""
    if record is None or descriptor is None:
        record, descriptor = inputs()
    block = {
        "rendered_launch_schema_version": rd.RENDERED_LAUNCH_SCHEMA_VERSION,
        "startup_profile_hash": record["startup_profile_hash"],
        "profile_record_id": record["profile_record_id"],
        "resolved_launch_hash": descriptor[rl.RESOLVED_LAUNCH_HASH_FIELD],
        "renderer_id": RENDERER_ID,
        "renderer_version": RENDERER_VERSION,
        "runtime_family": "vllm",
        "render_status": rd.STATUS_COMMAND_READY,
        "argv": list(ARGV),
        "entrypoint_len": 2,
        "environment": {"HF_HUB_OFFLINE": "1"},
        "secret_bindings": [
            {"ref": SECRET_REF, "destination": rd.DESTINATION_ENVIRONMENT, "name": "HF_TOKEN"}
        ],
    }
    block.update(overrides)
    block[rd.RENDERED_DIGEST_FIELD] = rd.compute_rendered_digest(block)
    return block


def unsealed(**overrides):
    """A payload whose stated digest no longer covers its content."""
    block = payload()
    block.update(overrides)
    return block


class TestThePayloadIsClosed:
    def test_a_valid_payload_validates(self):
        block = payload()
        assert rd.validate_rendered_launch(block) is block

    def test_the_field_set_is_the_concept_surface(self):
        assert rd.RENDERED_LAUNCH_FIELDS == (
            "rendered_launch_schema_version",
            "startup_profile_hash",
            "profile_record_id",
            "resolved_launch_hash",
            "renderer_id",
            "renderer_version",
            "runtime_family",
            "render_status",
            "argv",
            "entrypoint_len",
            "environment",
            "secret_bindings",
            "rendered_digest",
        )

    @pytest.mark.parametrize("field", rd.RENDERED_LAUNCH_FIELDS)
    def test_a_missing_field_is_refused(self, field):
        block = payload()
        del block[field]
        with pytest.raises(RenderedLaunchError, match="missing required field"):
            rd.validate_rendered_launch(block)

    @pytest.mark.parametrize("field", ["generated_at", "invocation", "notes", "render_plan"])
    def test_an_envelope_member_is_refused(self, field):
        # The envelope belongs to whatever prints the record; it is never digested.
        with pytest.raises(RenderedLaunchError, match="unknown field"):
            rd.validate_rendered_launch(payload(**{field: "2026-07-29T00:00:00Z"}))

    def test_a_non_mapping_is_refused(self):
        with pytest.raises(RenderedLaunchError, match="must be a mapping"):
            rd.validate_rendered_launch(["not", "a", "payload"])

    @pytest.mark.parametrize("version", [0, 2, "1", 1.0, True, None])
    def test_an_unsupported_schema_version_is_refused(self, version):
        with pytest.raises(RenderedLaunchError, match="unsupported rendered_launch_schema_version"):
            rd.validate_rendered_launch(payload(rendered_launch_schema_version=version))

    def test_an_uncanonicalizable_payload_is_refused(self):
        with pytest.raises(RenderedLaunchError, match="not canonicalizable"):
            rd.validate_rendered_launch(unsealed(environment={"HF_HUB_OFFLINE": {1, 2}}))


class TestTheIdentityRefsAreBareIds:
    @pytest.mark.parametrize("field", rd.BARE_ID_FIELDS)
    @pytest.mark.parametrize("bad", ["", "sha256:" + "a" * 64, "a" * 63, "A" * 64, 7, None])
    def test_a_ref_that_is_not_a_bare_sha256_is_refused(self, field, bad):
        with pytest.raises(RenderedLaunchError, match="must be a bare sha256 id"):
            rd.validate_rendered_launch(payload(**{field: bad}))

    def test_the_three_refs_are_the_declared_set(self):
        assert rd.BARE_ID_FIELDS == (
            "startup_profile_hash",
            "profile_record_id",
            "resolved_launch_hash",
        )


class TestTheRendererIsPinned:
    @pytest.mark.parametrize("field", rd.RENDERER_FIELDS)
    @pytest.mark.parametrize("bad", ["", "  ", "has space", "-leading", 7, None])
    def test_a_renderer_field_that_is_not_a_token_is_refused(self, field, bad):
        with pytest.raises(RenderedLaunchError, match="must be a strict token"):
            rd.validate_rendered_launch(payload(**{field: bad}))

    @pytest.mark.parametrize("family", ["docker", "", "VLLM", None, 7])
    def test_an_unknown_runtime_family_is_refused(self, family):
        with pytest.raises(RenderedLaunchError, match="runtime_family must be one of"):
            rd.validate_rendered_launch(payload(runtime_family=family))


class TestOnlyCommandReadyIsClaimable:
    def test_command_ready_is_the_only_legal_status(self):
        assert rd.RENDER_STATUSES == (rd.STATUS_COMMAND_READY,)

    def test_executable_is_refused_and_names_the_slice_that_owns_it(self):
        with pytest.raises(RenderedLaunchError, match="W6-B") as exc:
            rd.validate_rendered_launch(payload(render_status=rd.STATUS_EXECUTABLE))
        assert rd.STATUS_EXECUTABLE in str(exc.value)

    @pytest.mark.parametrize("status", ["READY", "", None, 7, "command_ready"])
    def test_any_other_status_is_refused(self, status):
        with pytest.raises(RenderedLaunchError, match="render_status must be one of"):
            rd.validate_rendered_launch(payload(render_status=status))


class TestTheArgvAndItsEntrypointSplit:
    @pytest.mark.parametrize("argv", ["vllm serve", ("vllm",), None, 7, {"a": 1}])
    def test_a_shell_string_is_refused(self, argv):
        with pytest.raises(RenderedLaunchError, match="ordered array of arguments"):
            rd.validate_rendered_launch(payload(argv=argv))

    @pytest.mark.parametrize("bad", ["", "   ", 7, None])
    def test_an_empty_argument_is_refused(self, bad):
        with pytest.raises(RenderedLaunchError, match=r"argv\[1\]"):
            rd.validate_rendered_launch(payload(argv=["vllm", bad]))

    @pytest.mark.parametrize("length", [0, -1, len(ARGV) + 1, 99])
    def test_an_entrypoint_length_outside_the_argv_is_refused(self, length):
        with pytest.raises(RenderedLaunchError, match="entrypoint_len"):
            rd.validate_rendered_launch(payload(entrypoint_len=length))

    @pytest.mark.parametrize("bad", ["2", 2.0, True, None])
    def test_a_non_integer_entrypoint_length_is_refused(self, bad):
        with pytest.raises(RenderedLaunchError, match="entrypoint_len must be an int"):
            rd.validate_rendered_launch(payload(entrypoint_len=bad))

    @pytest.mark.parametrize("length", range(1, len(ARGV) + 1))
    def test_every_split_inside_the_argv_is_accepted(self, length):
        assert rd.validate_rendered_launch(payload(entrypoint_len=length))

    def test_an_argv_of_one_may_be_all_entrypoint(self):
        assert rd.validate_rendered_launch(payload(argv=["vllm"], entrypoint_len=1))

    def test_an_empty_argv_leaves_no_legal_split(self):
        with pytest.raises(RenderedLaunchError, match="entrypoint_len"):
            rd.validate_rendered_launch(payload(argv=[], entrypoint_len=1))


class TestTheEnvironmentCarriesValuesNotSecrets:
    @pytest.mark.parametrize("name", ["hf token", "1HF", "HF-TOKEN", "HF=TOKEN", ""])
    def test_a_malformed_variable_name_is_refused(self, name):
        with pytest.raises(RenderedLaunchError, match="environment name is invalid"):
            rd.validate_rendered_launch(payload(environment={name: "1"}))

    @pytest.mark.parametrize("value", [1, None, True, ["1"], {"a": 1}])
    def test_a_non_string_value_is_refused(self, value):
        with pytest.raises(RenderedLaunchError, match="must be a string"):
            rd.validate_rendered_launch(payload(environment={"HF_HUB_OFFLINE": value}))

    def test_a_non_mapping_environment_is_refused(self):
        with pytest.raises(RenderedLaunchError, match="environment must be a mapping"):
            rd.validate_rendered_launch(payload(environment=["HF_HUB_OFFLINE=1"]))

    def test_an_empty_environment_is_legal(self):
        assert rd.validate_rendered_launch(payload(environment={}, secret_bindings=[]))


class TestTheSecretBindingsAreTypedAndUnresolved:
    def test_environment_is_the_only_destination(self):
        assert rd.SECRET_DESTINATIONS == (rd.DESTINATION_ENVIRONMENT,)

    def test_an_argv_destination_is_refused_by_name(self):
        binding = {"ref": SECRET_REF, "destination": rd.DESTINATION_ARGV, "name": "HF_TOKEN"}
        with pytest.raises(RenderedLaunchError, match="W6-B") as exc:
            rd.validate_rendered_launch(payload(secret_bindings=[binding]))
        assert rd.DESTINATION_ARGV in str(exc.value)

    @pytest.mark.parametrize("destination", ["FILE", "", None, "environment"])
    def test_any_other_destination_is_refused(self, destination):
        binding = {"ref": SECRET_REF, "destination": destination, "name": "HF_TOKEN"}
        with pytest.raises(RenderedLaunchError, match="destination must be one of"):
            rd.validate_rendered_launch(payload(secret_bindings=[binding]))

    @pytest.mark.parametrize("field", rd.SECRET_BINDING_FIELDS)
    def test_a_missing_binding_field_is_refused(self, field):
        binding = {"ref": SECRET_REF, "destination": rd.DESTINATION_ENVIRONMENT, "name": "HF_TOKEN"}
        del binding[field]
        with pytest.raises(RenderedLaunchError, match="missing required field"):
            rd.validate_rendered_launch(payload(secret_bindings=[binding]))

    def test_an_unknown_binding_field_is_refused(self):
        binding = {
            "ref": SECRET_REF,
            "destination": rd.DESTINATION_ENVIRONMENT,
            "name": "HF_TOKEN",
            "value": "hunter2",
        }
        with pytest.raises(RenderedLaunchError, match="unknown field"):
            rd.validate_rendered_launch(payload(secret_bindings=[binding]))

    def test_two_bindings_may_not_claim_one_variable(self):
        bindings = [
            {"ref": "secret:a", "destination": rd.DESTINATION_ENVIRONMENT, "name": "HF_TOKEN"},
            {"ref": "secret:b", "destination": rd.DESTINATION_ENVIRONMENT, "name": "HF_TOKEN"},
        ]
        with pytest.raises(RenderedLaunchError, match="more than one secret to name"):
            rd.validate_rendered_launch(payload(secret_bindings=bindings))

    def test_one_reference_may_not_appear_twice(self):
        bindings = [
            {"ref": SECRET_REF, "destination": rd.DESTINATION_ENVIRONMENT, "name": "HF_TOKEN"},
            {"ref": SECRET_REF, "destination": rd.DESTINATION_ENVIRONMENT, "name": "HF_TOKEN_2"},
        ]
        with pytest.raises(RenderedLaunchError, match="repeats reference"):
            rd.validate_rendered_launch(payload(secret_bindings=bindings))

    @pytest.mark.parametrize("name", ["hf token", "1HF", "HF-TOKEN", ""])
    def test_a_binding_name_that_is_not_a_variable_is_refused(self, name):
        binding = {"ref": SECRET_REF, "destination": rd.DESTINATION_ENVIRONMENT, "name": name}
        with pytest.raises(RenderedLaunchError, match="name is invalid"):
            rd.validate_rendered_launch(payload(secret_bindings=[binding]))

    @pytest.mark.parametrize("ref", ["", "   ", 7, None])
    def test_an_empty_reference_is_refused(self, ref):
        binding = {"ref": ref, "destination": rd.DESTINATION_ENVIRONMENT, "name": "HF_TOKEN"}
        with pytest.raises(RenderedLaunchError, match=r"\.ref"):
            rd.validate_rendered_launch(payload(secret_bindings=[binding]))

    def test_a_non_list_is_refused(self):
        with pytest.raises(RenderedLaunchError, match="secret_bindings must be a list"):
            rd.validate_rendered_launch(payload(secret_bindings={"ref": SECRET_REF}))


class TestTheStructuralSecretGuard:
    def test_a_reference_may_not_appear_in_argv(self):
        with pytest.raises(RenderedLaunchError, match=r"argv\[5\] carries secret reference"):
            rd.validate_rendered_launch(payload(argv=ARGV + [SECRET_REF]))

    def test_a_reference_may_not_appear_in_an_environment_value(self):
        with pytest.raises(RenderedLaunchError, match="environment\\[HF_TOKEN\\] carries secret"):
            rd.validate_rendered_launch(
                payload(environment={"HF_HUB_OFFLINE": "1", "HF_TOKEN": SECRET_REF})
            )

    def test_a_bound_variable_may_not_also_be_an_ordinary_environment_entry(self):
        with pytest.raises(RenderedLaunchError, match="both set variable"):
            rd.validate_rendered_launch(
                payload(environment={"HF_HUB_OFFLINE": "1", "HF_TOKEN": "resolved"})
            )

    def test_an_unrelated_value_that_merely_looks_like_a_reference_is_untouched(self):
        # The guard is set membership over declared refs, not a pattern: there is no
        # secret-ref grammar in profile_v1 or subject_primitives to match against.
        assert rd.validate_rendered_launch(payload(argv=ARGV + ["secret:not-declared"]))

    def test_a_payload_with_no_bindings_needs_no_guard(self):
        assert rd.validate_rendered_launch(payload(secret_bindings=[], environment={}))


class TestThePayloadDigest:
    def test_the_digest_reproduces_from_the_payload(self):
        block = payload()
        assert block[rd.RENDERED_DIGEST_FIELD] == rd.compute_rendered_digest(block)

    def test_a_stale_digest_is_refused(self):
        with pytest.raises(RenderedLaunchError, match="does not reproduce from the payload"):
            rd.validate_rendered_launch(unsealed(argv=ARGV + ["--extra"]))

    @pytest.mark.parametrize("bad", ["", "a" * 63, "sha256:" + "a" * 64, 7, None])
    def test_a_digest_that_is_not_a_bare_id_is_refused(self, bad):
        block = payload()
        block[rd.RENDERED_DIGEST_FIELD] = bad
        with pytest.raises(RenderedLaunchError, match="must be a bare sha256 id"):
            rd.validate_rendered_launch(block)

    def test_the_digest_covers_everything_but_itself(self):
        block = payload()
        content = rd.rendered_launch_content(block)
        assert rd.RENDERED_DIGEST_FIELD not in content
        assert set(content) == set(rd.RENDERED_LAUNCH_FIELDS) - {rd.RENDERED_DIGEST_FIELD}
        assert sha256_id(content) == block[rd.RENDERED_DIGEST_FIELD]

    def test_the_content_projection_is_a_new_mapping(self):
        block = payload()
        content = rd.rendered_launch_content(block)
        content["argv"] = ["tampered"]
        assert block["argv"] == ARGV

    @pytest.mark.parametrize(
        "field,value",
        [
            ("renderer_version", "0.2.0"),
            ("entrypoint_len", 1),
            ("environment", {"HF_HUB_OFFLINE": "0"}),
            ("runtime_family", "sglang"),
        ],
    )
    def test_any_payload_change_moves_the_digest(self, field, value):
        assert payload()[rd.RENDERED_DIGEST_FIELD] != payload(**{field: value})[
            rd.RENDERED_DIGEST_FIELD
        ]

    def test_the_same_payload_digests_identically(self):
        record, descriptor = inputs()
        first = payload(record=record, descriptor=descriptor)
        second = payload(record=record, descriptor=descriptor)
        assert first[rd.RENDERED_DIGEST_FIELD] == second[rd.RENDERED_DIGEST_FIELD]
        assert canonical_bytes(rd.rendered_launch_content(first)) == canonical_bytes(
            rd.rendered_launch_content(second)
        )


class TestProofOneInputIdentity:
    def test_a_matching_artifact_certifies(self):
        record, descriptor = inputs()
        block = payload(record=record, descriptor=descriptor)
        assert rd.verify_input_identity(block, profile=record, resolved_launch=descriptor) is block

    @pytest.mark.parametrize("field", rd.BARE_ID_FIELDS)
    def test_each_mismatching_ref_is_refused_on_its_own(self, field):
        record, descriptor = inputs()
        block = payload(record=record, descriptor=descriptor, **{field: "b" * 64})
        with pytest.raises(RenderedLaunchError, match=f"{field} does not match the supplied"):
            rd.verify_input_identity(block, profile=record, resolved_launch=descriptor)

    def test_a_descriptor_that_does_not_certify_against_its_profile_is_refused(self):
        record, descriptor = inputs()
        block = payload(record=record, descriptor=descriptor)
        other = profile(profile_scope={
            "artifact_identity": "hf:nvidia/Other-Model@" + "c" * 40,
            "quantization_build": "NVFP4",
            "platform_class": "dgx_spark",
            "profile_variant": "stock",
        })
        with pytest.raises(RenderedLaunchError, match="do not certify"):
            rd.verify_input_identity(block, profile=other, resolved_launch=descriptor)

    def test_the_refs_come_from_the_w5_rule_not_the_s1_snapshot_rule(self):
        from Gepetto.E3.llmac.contracts import profile_v1 as pf

        record, descriptor = inputs()
        actual = rd.input_identity(record, descriptor)
        assert actual["startup_profile_hash"] == pf.startup_profile_hash(record["technical_config"])
        assert actual["profile_record_id"] == pf.compute_profile_record_id(record)

    def test_verification_does_not_touch_its_inputs(self):
        record, descriptor = inputs()
        block = payload(record=record, descriptor=descriptor)
        before = copy.deepcopy((record, descriptor, block))
        rd.verify_input_identity(block, profile=record, resolved_launch=descriptor)
        assert (record, descriptor, block) == before


class TestProofThreeIsANamedSeamNotAStub:
    def test_semantic_consistency_is_declared_and_unwired(self):
        assert rd.PROOF_SEMANTIC_CONSISTENCY in rd.PROOFS
        assert rd.PROOF_SEMANTIC_CONSISTENCY not in rd.PROOFS_WIRED

    def test_the_two_wired_proofs_are_the_ones_this_module_answers(self):
        assert rd.PROOFS_WIRED == (rd.PROOF_INPUT_IDENTITY, rd.PROOF_DETERMINISM)

    def test_no_callable_pretends_to_check_it(self):
        offenders = [n for n in dir(rd) if "semantic" in n.lower() and callable(getattr(rd, n))]
        assert offenders == []

    def test_the_module_reaches_no_renderer(self):
        # EC/launch and the E3 adapter are AP-4; a contract that imported them would invert
        # the ownership the concept fixes.
        source = (rd.__file__ or "")
        assert source.endswith("rendered_launch_v1.py")
        with open(source, encoding="utf-8") as handle:
            text = handle.read()
        for forbidden in ("Gepetto.EC", "llmac.render", "strategy_vllm", "RenderPlan"):
            assert forbidden not in text, forbidden


class TestDriftClassification:
    @staticmethod
    def _classify(block, record, descriptor, **overrides):
        arguments = {
            "profile": record,
            "resolved_launch": descriptor,
            "renderer_id": RENDERER_ID,
            "renderer_version": RENDERER_VERSION,
        }
        arguments.update(overrides)
        return rd.classify_drift(block, **arguments)

    def test_the_declared_order_is_the_concept_order(self):
        assert rd.DRIFT_ORDER == (
            "PAYLOAD_TAMPERED",
            "INPUT_CHANGED",
            "RENDERER_CHANGED",
            "NONDETERMINISTIC_RENDER",
            "RENDERER_DRIFT",
        )
        assert rd.DRIFT_CLASSES[0] == rd.DRIFT_NONE

    def test_an_untouched_artifact_shows_no_drift(self):
        record, descriptor = inputs()
        block = payload(record=record, descriptor=descriptor)
        assert self._classify(block, record, descriptor) == rd.DRIFT_NONE

    def test_a_tampered_payload_classifies_first(self):
        record, descriptor = inputs()
        block = payload(record=record, descriptor=descriptor)
        block["argv"] = ARGV + ["--injected"]
        assert self._classify(block, record, descriptor) == rd.DRIFT_PAYLOAD_TAMPERED

    def test_tampering_wins_over_every_later_question(self):
        record, descriptor = inputs()
        block = payload(record=record, descriptor=descriptor)
        block["argv"] = ARGV + ["--injected"]
        block["startup_profile_hash"] = "b" * 64
        assert (
            self._classify(block, record, descriptor, renderer_id="other")
            == rd.DRIFT_PAYLOAD_TAMPERED
        )

    def test_a_changed_input_ref_classifies_as_input_changed(self):
        record, descriptor = inputs()
        block = payload(record=record, descriptor=descriptor, resolved_launch_hash="b" * 64)
        assert self._classify(block, record, descriptor) == rd.DRIFT_INPUT_CHANGED

    def test_inputs_that_no_longer_certify_classify_as_input_changed(self):
        record, descriptor = inputs()
        block = payload(record=record, descriptor=descriptor)
        broken = copy.deepcopy(descriptor)
        broken["endpoint"] = "http://elsewhere:9000/v1"
        assert self._classify(block, record, broken) == rd.DRIFT_INPUT_CHANGED

    def test_input_change_wins_over_a_changed_renderer(self):
        record, descriptor = inputs()
        block = payload(record=record, descriptor=descriptor, profile_record_id="b" * 64)
        assert (
            self._classify(block, record, descriptor, renderer_id="other")
            == rd.DRIFT_INPUT_CHANGED
        )

    @pytest.mark.parametrize(
        "overrides", [{"renderer_id": "other-renderer"}, {"renderer_version": "9.9.9"}]
    )
    def test_a_changed_renderer_classifies_before_any_re_render(self, overrides):
        record, descriptor = inputs()
        block = payload(record=record, descriptor=descriptor)
        assert (
            self._classify(block, record, descriptor, rerender=lambda: block, **overrides)
            == rd.DRIFT_RENDERER_CHANGED
        )

    def test_a_stable_re_render_shows_no_drift(self):
        record, descriptor = inputs()
        block = payload(record=record, descriptor=descriptor)
        assert self._classify(block, record, descriptor, rerender=lambda: dict(block)) == (
            rd.DRIFT_NONE
        )

    def test_a_stable_but_different_re_render_is_renderer_drift(self):
        record, descriptor = inputs()
        block = payload(record=record, descriptor=descriptor)
        moved = payload(record=record, descriptor=descriptor, argv=ARGV + ["--moved"])
        assert self._classify(block, record, descriptor, rerender=lambda: dict(moved)) == (
            rd.DRIFT_RENDERER_DRIFT
        )

    def test_a_re_render_that_disagrees_with_itself_is_nondeterministic(self):
        record, descriptor = inputs()
        block = payload(record=record, descriptor=descriptor)
        counter = [0]

        def rerender():
            counter[0] += 1
            return payload(record=record, descriptor=descriptor, argv=ARGV + [str(counter[0])])

        assert self._classify(block, record, descriptor, rerender=rerender) == (
            rd.DRIFT_NONDETERMINISTIC_RENDER
        )

    def test_nondeterminism_outranks_drift(self):
        """A renderer that disagrees with itself has not drifted towards anything."""
        record, descriptor = inputs()
        block = payload(record=record, descriptor=descriptor)
        counter = [0]

        def rerender():
            counter[0] += 1
            return payload(record=record, descriptor=descriptor, argv=ARGV + [str(counter[0])])

        verdict = self._classify(block, record, descriptor, rerender=rerender)
        assert verdict == rd.DRIFT_NONDETERMINISTIC_RENDER != rd.DRIFT_RENDERER_DRIFT

    def test_the_last_class_is_unreachable_without_a_re_render_callable(self):
        record, descriptor = inputs()
        block = payload(record=record, descriptor=descriptor)
        assert self._classify(block, record, descriptor, rerender=None) == rd.DRIFT_NONE

    def test_every_declared_class_is_reachable(self):
        record, descriptor = inputs()
        block = payload(record=record, descriptor=descriptor)
        tampered = payload(record=record, descriptor=descriptor)
        tampered["argv"] = ARGV + ["--injected"]
        moved = payload(record=record, descriptor=descriptor, argv=ARGV + ["--moved"])
        counter = [0]

        def nondeterministic():
            counter[0] += 1
            return payload(record=record, descriptor=descriptor, argv=ARGV + [str(counter[0])])

        seen = {
            self._classify(block, record, descriptor),
            self._classify(tampered, record, descriptor),
            self._classify(
                payload(record=record, descriptor=descriptor, startup_profile_hash="b" * 64),
                record,
                descriptor,
            ),
            self._classify(block, record, descriptor, renderer_id="other"),
            self._classify(block, record, descriptor, rerender=lambda: dict(moved)),
            self._classify(block, record, descriptor, rerender=nondeterministic),
        }
        assert seen == set(rd.DRIFT_CLASSES)

    def test_a_structurally_invalid_artifact_raises_rather_than_classifying(self):
        record, descriptor = inputs()
        with pytest.raises(RenderedLaunchError, match="render_status"):
            self._classify(payload(render_status=rd.STATUS_EXECUTABLE), record, descriptor)

    def test_an_unknown_field_raises_rather_than_classifying(self):
        record, descriptor = inputs()
        with pytest.raises(RenderedLaunchError, match="unknown field"):
            self._classify(payload(notes="hello"), record, descriptor)


class TestValidationIsPureAndRepeatable:
    def test_validation_does_not_touch_the_payload(self):
        block = payload()
        before = copy.deepcopy(block)
        rd.validate_rendered_launch(block)
        assert block == before

    def test_validation_is_repeatable(self):
        block = payload()
        assert rd.validate_rendered_launch(block) is block
        assert rd.validate_rendered_launch(block) is block

    def test_the_error_type_is_its_own(self):
        assert issubclass(RenderedLaunchError, ValueError)
        assert not issubclass(RenderedLaunchError, rl.ResolvedLaunchError)
        assert not issubclass(rl.ResolvedLaunchError, RenderedLaunchError)
