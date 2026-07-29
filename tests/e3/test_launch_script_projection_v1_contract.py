# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Launch Script Projection v1 Contract Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.LaunchScriptProjectionV1Tests"
# FilePath: "tests/e3/test_launch_script_projection_v1_contract.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-29"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Contract tests for the projection manifest: the closed payload, the single legal status
#   and dialect, the refused verified claim, the one-way identity name guard, the payload
#   digest, and the two upstream refs recomputed from the supplied records.
# Version: "0.1.0"
# DocID: "8fd99bfd40192539c47cbc2c149ba34306e7169a9237c5bd780d26bb89bfb4e5"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.LaunchScriptProjectionV1", "E3.LlmacContracts.RenderedLaunchV1", "E3.LlmacContracts.ResolvedLaunchV1", "E3.LlmacContracts.ProfileV1TestSupport", "E3.LlmacContracts.ResolvedLaunchV1TestSupport", "E3.Llmac.Identity"]
# DependsOn: ["pip:pytest"]
# ---

"""The manifest claims completeness, never execution, so most of what follows is refusal: a
verified status, a dialect nobody projects, a ref that does not reproduce. The rendered-launch
payload is rebuilt here rather than imported, because a collected test module may not import
another one.
"""

import copy

import pytest

from Gepetto.E3.llmac.contracts import launch_script_projection_v1 as lp
from Gepetto.E3.llmac.contracts import rendered_launch_v1 as rd
from Gepetto.E3.llmac.contracts import resolved_launch_v1 as rl
from Gepetto.E3.llmac.contracts.launch_script_projection_v1 import LaunchScriptProjectionError
from Gepetto.E3.llmac.identity import canonical_bytes, sha256_id

from .profile_v1_test_support import profile
from .resolved_launch_v1_test_support import resolved_launch, trt_profile

PROJECTOR_ID = "docker-bash-projector"
PROJECTOR_VERSION = "0.1.0"
DEVICE_ID = "spark-509a"
SCRIPT_DIGEST = "sha256:" + "a" * 64
RENDERER_ID = "gepetto-ec-launch"
RENDERER_VERSION = "0.1.0"
ARGV = ["vllm", "serve", "nvidia/Gemma-4-31B-IT-NVFP4", "--gpu-memory-utilization", "0.8"]


def inputs():
    record = profile()
    return record, resolved_launch(record=record)


def rendered(*, record=None, descriptor=None, **overrides):
    """The upstream artifact, sealed last so its digest covers what the overrides produced."""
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
        "secret_bindings": [],
    }
    block.update(overrides)
    block[rd.RENDERED_DIGEST_FIELD] = rd.compute_rendered_digest(block)
    return block


def manifest(*, artifact=None, descriptor=None, **overrides):
    """Sealed last, so the projection digest covers the payload the overrides produced."""
    if artifact is None or descriptor is None:
        record, descriptor = inputs()
        artifact = rendered(record=record, descriptor=descriptor)
    block = {
        "launch_script_projection_schema_version": lp.LAUNCH_SCRIPT_PROJECTION_SCHEMA_VERSION,
        "rendered_launch_digest": artifact[rd.RENDERED_DIGEST_FIELD],
        "resolved_launch_hash": descriptor[rl.RESOLVED_LAUNCH_HASH_FIELD],
        "device_id": DEVICE_ID,
        "projector_id": PROJECTOR_ID,
        "projector_version": PROJECTOR_VERSION,
        "shell_dialect": lp.DIALECT_BASH,
        "script_content_digest": SCRIPT_DIGEST,
        "projection_status": lp.STATUS_SCRIPT_READY,
    }
    block.update(overrides)
    block[lp.PROJECTION_DIGEST_FIELD] = lp.compute_projection_digest(block)
    return block


def chain(**overrides):
    """A manifest and the exact records it claims, for the identity proof."""
    record, descriptor = inputs()
    artifact = rendered(record=record, descriptor=descriptor)
    return (
        manifest(artifact=artifact, descriptor=descriptor, **overrides),
        artifact,
        record,
        descriptor,
    )


class TestThePayloadIsClosed:
    def test_a_valid_manifest_validates(self):
        block = manifest()
        assert lp.validate_launch_script_projection(block) is block

    def test_the_field_set_is_the_concept_surface(self):
        assert lp.LAUNCH_SCRIPT_PROJECTION_FIELDS == (
            "launch_script_projection_schema_version",
            "rendered_launch_digest",
            "resolved_launch_hash",
            "device_id",
            "projector_id",
            "projector_version",
            "shell_dialect",
            "script_content_digest",
            "projection_status",
            "projection_digest",
        )

    @pytest.mark.parametrize("field", lp.LAUNCH_SCRIPT_PROJECTION_FIELDS)
    def test_every_field_is_required(self, field):
        block = manifest()
        del block[field]
        with pytest.raises(LaunchScriptProjectionError, match="missing required field"):
            lp.validate_launch_script_projection(block)

    @pytest.mark.parametrize(
        "field", ["generated_at", "invocation", "notes", "script_path", "artifact_binding_ref"]
    )
    def test_an_envelope_field_is_refused(self, field):
        # The envelope belongs to whatever prints the payload, never to the digested bytes.
        with pytest.raises(LaunchScriptProjectionError, match="has unknown field"):
            lp.validate_launch_script_projection(manifest(**{field: "x"}))

    def test_a_non_mapping_is_refused(self):
        with pytest.raises(LaunchScriptProjectionError, match="must be a mapping"):
            lp.validate_launch_script_projection([("device_id", DEVICE_ID)])

    @pytest.mark.parametrize("version", [0, 2, "1", 1.0, True, None])
    def test_an_unsupported_schema_version_is_refused(self, version):
        with pytest.raises(LaunchScriptProjectionError, match="unsupported"):
            lp.validate_launch_script_projection(
                manifest(launch_script_projection_schema_version=version)
            )

    def test_a_non_canonicalizable_payload_is_refused(self):
        # Mutated after sealing: a payload carrying NaN cannot be digested in the first place,
        # so the refusal has to come from the canonical check rather than from the digest.
        block = manifest()
        block["device_id"] = float("nan")
        with pytest.raises(LaunchScriptProjectionError, match="not canonicalizable"):
            lp.validate_launch_script_projection(block)


class TestTheUpstreamRefsAreBareIds:
    @pytest.mark.parametrize("field", lp.BARE_ID_FIELDS)
    @pytest.mark.parametrize("value", ["sha256:" + "b" * 64, "b" * 63, "B" * 64, "", None, 7])
    def test_a_ref_that_is_not_a_bare_id_is_refused(self, field, value):
        with pytest.raises(LaunchScriptProjectionError, match=f"{field} must be a bare sha256 id"):
            lp.validate_launch_script_projection(manifest(**{field: value}))

    def test_the_ref_pair_is_the_declared_one(self):
        assert lp.BARE_ID_FIELDS == ("rendered_launch_digest", "resolved_launch_hash")

    def test_the_script_digest_is_prefixed_because_it_covers_bytes(self):
        # A record digest is bare; a digest over emitted bytes follows the estate's content
        # convention, so the two can never be confused for one another.
        assert lp.validate_launch_script_projection(manifest())["script_content_digest"].startswith(
            "sha256:"
        )

    @pytest.mark.parametrize("digest", ["a" * 64, "sha256:short", "sha512:" + "a" * 64, "", None])
    def test_an_unprefixed_or_malformed_script_digest_is_refused(self, digest):
        with pytest.raises(LaunchScriptProjectionError, match="script_content_digest"):
            lp.validate_launch_script_projection(manifest(script_content_digest=digest))


class TestOnlyScriptReadyIsClaimable:
    def test_script_ready_is_the_whole_v1_vocabulary(self):
        assert lp.PROJECTION_STATUSES == (lp.STATUS_SCRIPT_READY,)

    def test_the_verified_claim_is_refused_by_name(self):
        with pytest.raises(LaunchScriptProjectionError, match="EXECUTABLE_VERIFIED is refused"):
            lp.validate_launch_script_projection(
                manifest(projection_status=lp.STATUS_EXECUTABLE_VERIFIED)
            )

    def test_the_refusal_names_the_stages_that_could_prove_it(self):
        with pytest.raises(LaunchScriptProjectionError, match="W11.*W8"):
            lp.validate_launch_script_projection(
                manifest(projection_status=lp.STATUS_EXECUTABLE_VERIFIED)
            )

    @pytest.mark.parametrize(
        "status", ["COMMAND_READY", "SCRIPT READY", "script_ready", "READY", "", None]
    )
    def test_any_other_status_is_refused(self, status):
        with pytest.raises(LaunchScriptProjectionError, match="projection_status must be one of"):
            lp.validate_launch_script_projection(manifest(projection_status=status))

    def test_the_ladder_names_the_status_below_it_but_does_not_accept_it(self):
        # COMMAND_READY is the rendered artifact's claim; a manifest restating it would be
        # claiming less than it can prove about bytes it actually has.
        assert rd.STATUS_COMMAND_READY not in lp.PROJECTION_STATUSES


class TestOnlyBashIsProjected:
    def test_bash_is_the_whole_v1_vocabulary(self):
        assert lp.SHELL_DIALECTS == (lp.DIALECT_BASH,)

    @pytest.mark.parametrize("dialect", ["SH", "POSIX", "bash", "PowerShell", "", None, 7])
    def test_any_other_dialect_is_refused(self, dialect):
        with pytest.raises(LaunchScriptProjectionError, match="shell_dialect must be one of"):
            lp.validate_launch_script_projection(manifest(shell_dialect=dialect))


class TestTheDeviceAndProjectorAreNamed:
    @pytest.mark.parametrize("device", ["192.168.50.151", "", "spark 509a", None, 7])
    def test_a_device_that_is_not_a_stable_identity_is_refused(self, device):
        with pytest.raises(LaunchScriptProjectionError, match="device_id is invalid"):
            lp.validate_launch_script_projection(manifest(device_id=device))

    @pytest.mark.parametrize("field", lp.PROJECTOR_FIELDS)
    @pytest.mark.parametrize("value", ["two words", "", None, 7, "-leading"])
    def test_a_projector_identity_that_is_not_a_token_is_refused(self, field, value):
        with pytest.raises(LaunchScriptProjectionError, match=f"{field} must be a strict token"):
            lp.validate_launch_script_projection(manifest(**{field: value}))

    def test_a_re_projection_under_a_new_version_is_a_different_manifest(self):
        record, descriptor = inputs()
        artifact = rendered(record=record, descriptor=descriptor)
        first = manifest(artifact=artifact, descriptor=descriptor)
        second = manifest(artifact=artifact, descriptor=descriptor, projector_version="0.2.0")
        assert first[lp.PROJECTION_DIGEST_FIELD] != second[lp.PROJECTION_DIGEST_FIELD]
        assert first["rendered_launch_digest"] == second["rendered_launch_digest"]


class TestIdentityFlowsOneWay:
    """D-B7''. The manifest identifies its inputs and its bytes; the binding references the
    manifest. A field naming the binding would make each side wait for the other's digest."""

    def test_no_payload_field_names_a_binding(self):
        offenders = [
            field
            for field in lp.LAUNCH_SCRIPT_PROJECTION_FIELDS
            if lp.FORBIDDEN_FIELD_MARKER in field.lower()
        ]
        assert offenders == []

    def test_no_field_of_a_valid_manifest_names_a_binding(self):
        block = lp.validate_launch_script_projection(manifest())
        assert [field for field in block if lp.FORBIDDEN_FIELD_MARKER in field.lower()] == []

    def test_a_binding_reference_cannot_be_added(self):
        with pytest.raises(LaunchScriptProjectionError, match="has unknown field"):
            lp.validate_launch_script_projection(manifest(artifact_binding_ref="artifact:script"))

    def test_the_manifest_digests_without_any_binding_existing(self):
        # The whole point of the direction: nothing outside the payload is needed to seal it.
        block = manifest()
        assert lp.compute_projection_digest(block) == block[lp.PROJECTION_DIGEST_FIELD]


class TestThePayloadDigest:
    def test_the_digest_covers_the_payload_minus_itself(self):
        block = manifest()
        content = lp.launch_script_projection_content(block)
        assert lp.PROJECTION_DIGEST_FIELD not in content
        assert block[lp.PROJECTION_DIGEST_FIELD] == sha256_id(content)

    @pytest.mark.parametrize(
        "field",
        [f for f in lp.LAUNCH_SCRIPT_PROJECTION_FIELDS if f != lp.PROJECTION_DIGEST_FIELD],
    )
    def test_every_content_field_is_inside_the_digest(self, field):
        block = manifest()
        assert f'"{field}"'.encode() in canonical_bytes(
            lp.launch_script_projection_content(block)
        )

    def test_a_tampered_payload_is_refused(self):
        block = manifest()
        block["device_id"] = "spark-other"
        with pytest.raises(LaunchScriptProjectionError, match="does not reproduce"):
            lp.validate_launch_script_projection(block)

    @pytest.mark.parametrize("stated", ["a" * 64, "sha256:" + "a" * 64, "", None])
    def test_a_digest_that_is_not_the_computed_one_is_refused(self, stated):
        block = dict(manifest())
        block[lp.PROJECTION_DIGEST_FIELD] = stated
        with pytest.raises(LaunchScriptProjectionError):
            lp.validate_launch_script_projection(block)

    def test_the_same_payload_digests_identically_every_time(self):
        record, descriptor = inputs()
        artifact = rendered(record=record, descriptor=descriptor)
        first = manifest(artifact=artifact, descriptor=descriptor)
        second = manifest(artifact=artifact, descriptor=descriptor)
        assert first[lp.PROJECTION_DIGEST_FIELD] == second[lp.PROJECTION_DIGEST_FIELD]

    def test_a_changed_script_digest_moves_the_projection_digest(self):
        record, descriptor = inputs()
        artifact = rendered(record=record, descriptor=descriptor)
        first = manifest(artifact=artifact, descriptor=descriptor)
        second = manifest(
            artifact=artifact, descriptor=descriptor, script_content_digest="sha256:" + "c" * 64
        )
        assert first[lp.PROJECTION_DIGEST_FIELD] != second[lp.PROJECTION_DIGEST_FIELD]


class TestTheCompletenessClaim:
    def test_the_completeness_set_is_the_script_ready_basis(self):
        assert lp.COMPLETENESS_FIELDS == (
            "device_id",
            "projector_id",
            "projector_version",
            "script_content_digest",
        )

    def test_the_claim_returns_what_it_rests_on(self):
        assert lp.verify_script_ready(manifest()) == {
            "device_id": DEVICE_ID,
            "projector_id": PROJECTOR_ID,
            "projector_version": PROJECTOR_VERSION,
            "script_content_digest": SCRIPT_DIGEST,
        }

    def test_the_claim_is_checkable_before_the_payload_is_sealed(self):
        # An assembler refuses an incomplete claim without first digesting it.
        unsealed = lp.launch_script_projection_content(manifest())
        assert lp.verify_script_ready(unsealed)

    @pytest.mark.parametrize("field", lp.COMPLETENESS_FIELDS)
    def test_a_missing_precondition_makes_the_claim_false_not_smaller(self, field):
        unsealed = lp.launch_script_projection_content(manifest())
        del unsealed[field]
        with pytest.raises(LaunchScriptProjectionError, match=f"states no {field}"):
            lp.verify_script_ready(unsealed)

    def test_the_claim_refuses_the_verified_status_pre_seal_too(self):
        unsealed = lp.launch_script_projection_content(
            manifest(projection_status=lp.STATUS_EXECUTABLE_VERIFIED)
        )
        with pytest.raises(LaunchScriptProjectionError, match="EXECUTABLE_VERIFIED is refused"):
            lp.verify_script_ready(unsealed)

    def test_the_structural_validation_cannot_disagree_with_the_claim(self):
        # Both run over the same payload, and the validator calls the claim rather than
        # restating it, so a future status cannot pass one and fail the other.
        block = manifest()
        assert lp.validate_launch_script_projection(block) is block
        assert lp.verify_script_ready(block)

    def test_the_g5_surface_is_not_reached_from_here(self):
        # The container facts are the projection adapter's completeness check; this contract
        # sees the Resolved Launch only through its hash ref.
        assert not set(lp.LAUNCH_SCRIPT_PROJECTION_FIELDS) & set(rl.CONTAINER_SURFACE_FIELDS)


class TestTheUpstreamIdentityIsRecomputed:
    def test_a_matching_chain_verifies(self):
        block, artifact, record, descriptor = chain()
        assert (
            lp.verify_projection_identity(
                block, rendered_launch=artifact, profile=record, resolved_launch=descriptor
            )
            is block
        )

    def test_a_rendered_digest_that_is_not_the_artifact_s_is_refused(self):
        block, artifact, record, descriptor = chain()
        other = rendered(record=record, descriptor=descriptor, entrypoint_len=1)
        assert other[rd.RENDERED_DIGEST_FIELD] != artifact[rd.RENDERED_DIGEST_FIELD]
        with pytest.raises(LaunchScriptProjectionError, match="rendered_launch_digest does not match"):
            lp.verify_projection_identity(
                block, rendered_launch=other, profile=record, resolved_launch=descriptor
            )

    def test_a_resolved_hash_that_is_not_the_artifact_s_is_refused(self):
        # Only the manifest's own resolved ref is wrong; the rendered digest still matches, so
        # the two refusals are proven separately rather than as one compound check.
        record, descriptor = inputs()
        artifact = rendered(record=record, descriptor=descriptor)
        block = manifest(
            artifact=artifact, descriptor=descriptor, resolved_launch_hash="d" * 64
        )
        with pytest.raises(LaunchScriptProjectionError, match="resolved_launch_hash does not match"):
            lp.verify_projection_identity(
                block, rendered_launch=artifact, profile=record, resolved_launch=descriptor
            )

    def test_a_rendered_launch_that_does_not_certify_is_refused_before_any_ref_is_compared(self):
        block, artifact, _record, _descriptor = chain()
        foreign = trt_profile()
        with pytest.raises(LaunchScriptProjectionError, match="does not certify"):
            lp.verify_projection_identity(
                block,
                rendered_launch=artifact,
                profile=foreign,
                resolved_launch=resolved_launch(record=foreign),
            )

    def test_a_tampered_rendered_payload_is_refused(self):
        block, artifact, record, descriptor = chain()
        tampered = dict(artifact, entrypoint_len=1)
        with pytest.raises(LaunchScriptProjectionError, match="does not certify"):
            lp.verify_projection_identity(
                block, rendered_launch=tampered, profile=record, resolved_launch=descriptor
            )

    def test_the_manifest_itself_is_validated_first(self):
        block, artifact, record, descriptor = chain(shell_dialect="SH")
        with pytest.raises(LaunchScriptProjectionError, match="shell_dialect must be one of"):
            lp.verify_projection_identity(
                block, rendered_launch=artifact, profile=record, resolved_launch=descriptor
            )

    def test_verification_does_not_mutate_anything_it_was_given(self):
        block, artifact, record, descriptor = chain()
        before = tuple(copy.deepcopy(x) for x in (block, artifact, record, descriptor))
        lp.verify_projection_identity(
            block, rendered_launch=artifact, profile=record, resolved_launch=descriptor
        )
        assert (block, artifact, record, descriptor) == before
