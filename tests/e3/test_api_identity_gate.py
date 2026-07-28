"""AP-12c — §6.A pre-run identity validity and §6.B response API contract, kept apart.

A is an invalidity gate: the wrong subject was addressed, so nothing was measured.
B is a quality measurement: the right subject answered, imperfectly. Every test here
exists to keep one from becoming the other.
"""

import json

import pytest

from Gepetto.E3.llmac import driver as driver_module
from Gepetto.E3.llmac.adapters.local_device_state import LocalDeviceState
from Gepetto.E3.llmac.adapters.manual_prp_lifecycle import ManualPrpLifecycle
from Gepetto.E3.llmac.adapters.manual_runtime_evidence import ManualRuntimeEvidence
from Gepetto.E3.llmac.driver import LlmacDriver
from Gepetto.E3.llmac.evidence import ensure_layout, read_manifest
from Gepetto.E3.llmac.validity import (
    IDENTITY_CONTROL_DISABLED,
    IDENTITY_CONTROL_MODEL,
    ValidityContractError,
    evaluate_identity_validity,
    evaluate_response_contract,
)

from .identity_fakes import IdentityAwareClient, StubResult, served_name
from .fc_probe_test_support import MARLIN, FakeProbeResult, device_state_file, fc_snapshot

EXPECTED = "gate-qwen3-32b-nvfp4-vllm-2d2e214539bd"


def observation(**overrides):
    base = {
        "expected_model_id": EXPECTED,
        "derived_model_id": EXPECTED,
        "request_model_ids": [EXPECTED],
        "advertised_model_ids": [EXPECTED],
        "expected_model_resolves": True,
        "negative_control_rejected": True,
    }
    base.update(overrides)
    return base


class TestIdentityValidityIsSection6A:
    def test_a_correctly_addressed_run_is_valid(self):
        verdict = evaluate_identity_validity(observation())
        assert verdict["run_validity"] == "VALID"
        assert verdict["invalid_reasons"] == []
        assert verdict["negative_identity_control"] == "PASS"

    def test_a_name_that_does_not_recompute_is_a_profile_mismatch(self):
        verdict = evaluate_identity_validity(observation(derived_model_id="gate-other-000000000000"))
        assert verdict["invalid_reasons"] == ["PROFILE_MISMATCH"]

    def test_a_request_addressed_to_another_name_is_a_profile_mismatch(self):
        verdict = evaluate_identity_validity(observation(request_model_ids=[EXPECTED, "subject"]))
        assert verdict["invalid_reasons"] == ["PROFILE_MISMATCH"]

    def test_an_empty_expected_name_is_a_contract_error_not_a_verdict(self):
        with pytest.raises(ValidityContractError, match="expected_model_id"):
            evaluate_identity_validity(observation(expected_model_id=""))


class TestMembershipNotExclusivity:
    """§6.A.3 — extra advertised ids are recorded, never invalidating; len==1 is fragile."""

    def test_extra_advertised_ids_do_not_invalidate(self):
        verdict = evaluate_identity_validity(
            observation(advertised_model_ids=[EXPECTED, "base-alias", "lora-adapter-7"])
        )
        assert verdict["run_validity"] == "VALID"
        assert verdict["expected_model_id_present"] is True
        assert verdict["unexpected_model_ids"] == ["base-alias", "lora-adapter-7"]

    def test_an_absent_expected_id_is_a_profile_mismatch(self):
        verdict = evaluate_identity_validity(observation(advertised_model_ids=["something-else"]))
        assert verdict["run_validity"] == "INVALID"
        assert verdict["expected_model_id_present"] is False

    def test_a_present_id_that_does_not_resolve_is_a_profile_mismatch(self):
        # Advertised is a claim; resolving is the proof. §6.A.3 demands both.
        verdict = evaluate_identity_validity(observation(expected_model_resolves=False))
        assert verdict["invalid_reasons"] == ["PROFILE_MISMATCH"]

    def test_an_unqueried_listing_is_a_recorded_gap_not_a_silent_pass(self):
        verdict = evaluate_identity_validity(observation(advertised_model_ids=None))
        assert verdict["run_validity"] == "VALID"
        assert verdict["expected_model_id_present"] is None
        assert "identity_membership:not_performed" in verdict["observability_gaps"]


class TestNegativeIdentityControl:
    """§6.A.4 — the control tests the real API property, not a config assumption."""

    def test_a_rejected_bogus_name_passes_the_control(self):
        verdict = evaluate_identity_validity(observation(negative_control_rejected=True))
        assert verdict["negative_identity_control"] == "PASS"
        assert verdict["identity_control_detail"] == ""

    def test_an_accepted_bogus_name_invalidates_with_a_detail_field(self):
        verdict = evaluate_identity_validity(observation(negative_control_rejected=False))
        assert verdict["run_validity"] == "INVALID"
        assert verdict["invalid_reasons"] == ["PROFILE_MISMATCH"]
        assert verdict["identity_control_detail"] == IDENTITY_CONTROL_DISABLED
        assert verdict["negative_identity_control"] == "FAIL"

    def test_the_disabled_guard_never_becomes_a_new_invalid_reason(self):
        from Gepetto.E3.llmac.validity import INVALID_REASONS

        verdict = evaluate_identity_validity(observation(negative_control_rejected=False))
        assert IDENTITY_CONTROL_DISABLED not in INVALID_REASONS
        assert verdict["invalid_reasons"] == ["PROFILE_MISMATCH"]

    def test_an_unperformed_control_is_a_recorded_gap(self):
        verdict = evaluate_identity_validity(observation(negative_control_rejected=None))
        assert verdict["negative_identity_control"] == "NOT_PERFORMED"
        assert "identity_control:not_performed" in verdict["observability_gaps"]


class TestResponseContractIsSection6B:
    """§6.B — never touches run_validity. The right subject answered; the envelope lied."""

    def test_a_matching_response_model_honours_the_contract(self):
        assert evaluate_response_contract(EXPECTED, [EXPECTED, EXPECTED])["honoured"] is True

    def test_a_mismatched_response_model_is_a_fail_not_an_invalidity(self):
        contract = evaluate_response_contract(EXPECTED, [EXPECTED, "nvidia/Qwen3-32B-NVFP4"])
        assert contract["honoured"] is False
        assert contract["assessment_outcome"] == "FAIL"
        assert contract["failure_class"] == "API_PROTOCOL"
        assert "run_validity" not in contract
        assert contract["mismatched_response_models"] == ["nvidia/Qwen3-32B-NVFP4"]

    def test_an_absent_response_model_is_not_a_mismatch(self):
        # A runtime that omits the field says nothing; silence is not a wrong answer.
        assert evaluate_response_contract(EXPECTED, [None, None])["honoured"] is True


def run_gate(tmp_path, client, snapshot=None):
    root = ensure_layout(tmp_path / "evidence")
    lifecycle = ManualPrpLifecycle(root, ManualRuntimeEvidence("vllm", "op", LocalDeviceState()))
    driver = LlmacDriver(root=root, lifecycle=lifecycle, client=client, clock=lambda: "2026-07-20T09:00:00Z")
    prepared = driver.prepare(snapshot or fc_snapshot())
    driver.attach(prepared.run_event_id, str(MARLIN), device_state_file(tmp_path))
    outcome = driver.execute(prepared.run_event_id)
    return outcome, read_manifest(outcome.bundle_path)


def fc_pair(response_model=None):
    body = json.dumps({"model": response_model}) if response_model else ""
    call = {"id": "c1", "function": {"name": "get_weather", "arguments": '{"city": "Berlin"}'}}
    positive = FakeProbeResult(content="", tool_calls=(call,), finish_reason="tool_calls")
    negative = FakeProbeResult(content="The capital of France is Paris.", finish_reason="stop")
    positive.body = body
    negative.body = body
    return [positive, negative]


def client_for(**kwargs):
    return IdentityAwareClient(fc_pair(kwargs.pop("response_model", None)), served_name(fc_snapshot()), **kwargs)


class TestTheDriverAddressesTheSubjectByName:
    def test_no_literal_subject_alias_survives_in_the_driver(self):
        source = driver_module.__file__
        with open(source, encoding="utf-8") as handle:
            assert '"subject"' not in handle.read()

    def test_every_functional_request_carries_the_served_model_name(self, tmp_path):
        client = client_for()
        run_gate(tmp_path, client)
        expected = served_name(fc_snapshot())
        assert [payload["model"] for payload in client.functional_payloads] == [expected, expected]

    def test_the_identity_phase_runs_before_any_functional_request(self, tmp_path):
        client = client_for()
        run_gate(tmp_path, client)
        models = [payload["model"] for payload in client.probe_payloads]
        expected = served_name(fc_snapshot())
        # resolve, then the bogus control, and only then the two scored requests.
        assert models == [expected, IDENTITY_CONTROL_MODEL, expected, expected]
        assert client.models_urls == ["http://127.0.0.1:8001/v1/models"]

    def test_the_models_url_is_derived_from_the_probe_url_when_the_snapshot_is_silent(self, tmp_path):
        client = client_for()
        _, manifest = run_gate(tmp_path, client)
        assert manifest["advertised_models_source"] == "derived"

    def test_a_snapshot_supplied_models_url_wins(self, tmp_path):
        snapshot = fc_snapshot(models_url="http://127.0.0.1:8001/models")
        client = IdentityAwareClient(fc_pair(), served_name(snapshot))
        _, manifest = run_gate(tmp_path, client, snapshot)
        assert client.models_urls == ["http://127.0.0.1:8001/models"]
        assert manifest["advertised_models_source"] == "snapshot"


class TestTheManifestCarriesTheObservability:
    def test_the_four_fields_are_recorded_on_a_clean_run(self, tmp_path):
        client = IdentityAwareClient(
            fc_pair(), served_name(fc_snapshot()), advertised=[served_name(fc_snapshot()), "base-alias"]
        )
        _, manifest = run_gate(tmp_path, client)
        assert manifest["advertised_model_ids"] == [served_name(fc_snapshot()), "base-alias"]
        assert manifest["expected_model_id_present"] is True
        assert manifest["unexpected_model_ids"] == ["base-alias"]
        assert manifest["negative_identity_control"] == "PASS"

    def test_they_are_recorded_on_an_invalid_run_too(self, tmp_path):
        # The evidence of HOW the identity failed must survive the invalidation.
        client = client_for(rejects_unknown=False)
        outcome, manifest = run_gate(tmp_path, client)
        assert outcome.state == "INVALID"
        assert manifest["negative_identity_control"] == "FAIL"
        assert manifest["identity_control_detail"] == IDENTITY_CONTROL_DISABLED


class TestAFailsClosedAndBDoesNot:
    def test_a_disabled_name_guard_invalidates_and_the_probe_is_never_evaluated(self, tmp_path):
        client = client_for(rejects_unknown=False)
        outcome, manifest = run_gate(tmp_path, client)
        assert outcome.state == "INVALID"
        assert outcome.invalid_reasons == ("PROFILE_MISMATCH",)
        assert outcome.detail == IDENTITY_CONTROL_DISABLED
        assert manifest["probe_results"] == []
        assert "fc_verdict" not in manifest.get("measured_metrics", {})
        assert client.functional_payloads == []

    def test_an_unadvertised_subject_invalidates_before_the_probe(self, tmp_path):
        client = client_for(advertised=["something-else"])
        outcome, manifest = run_gate(tmp_path, client)
        assert outcome.state == "INVALID"
        assert outcome.invalid_reasons == ("PROFILE_MISMATCH",)
        assert client.functional_payloads == []

    def test_a_wrong_response_model_stays_valid_and_is_scored_a_failure(self, tmp_path):
        client = client_for(response_model="nvidia/Qwen3-32B-NVFP4")
        outcome, manifest = run_gate(tmp_path, client)
        assert outcome.state == "COMPLETED"
        assert outcome.run_validity == "VALID"
        assert manifest["assessment_outcome"] == "FAIL"
        assert manifest["failure_class"] == "API_PROTOCOL"
        # One entry per offending response, not a deduped set: this is per-request evidence.
        assert manifest["mismatched_response_models"] == ["nvidia/Qwen3-32B-NVFP4"] * 2

    def test_the_functional_payload_is_retained_on_a_response_contract_failure(self, tmp_path):
        client = client_for(response_model="nvidia/Qwen3-32B-NVFP4")
        _, manifest = run_gate(tmp_path, client)
        assert len(manifest["probe_results"]) == 2
        # §6.B wins: an identity-contract failure is never overwritten by a D21 PASS.
        assert manifest["assessment_outcome"] == "FAIL"
        assert manifest["judged_results"]["d21"] is not None

    def test_an_honoured_response_model_leaves_the_outcome_unscored(self, tmp_path):
        # PRP verdicts stay recorded-not-gated; §6.B only ever writes a FAIL.
        client = client_for(response_model=served_name(fc_snapshot()))
        _, manifest = run_gate(tmp_path, client)
        # §6.B writes only a FAIL; a clean identity phase leaves D21 to record the outcome.
        assert manifest["assessment_outcome"] == "PASS"
        assert manifest["failure_class"] is None

    def test_an_unreachable_listing_records_a_gap_but_still_runs(self, tmp_path):
        client = client_for(listing_reachable=False)
        outcome, manifest = run_gate(tmp_path, client)
        assert outcome.state == "COMPLETED"
        assert manifest["advertised_model_ids"] == []
        assert manifest["expected_model_id_present"] is None
        assert len(manifest["probe_results"]) == 2


class TestRejectionSemantics:
    """Only a 4xx says the runtime refused the NAME; a 5xx or a hang says nothing."""

    @pytest.mark.parametrize("status,resolved", [(200, True), (404, False), (400, False), (500, True), (None, False)])
    def test_only_a_client_error_reads_as_a_refused_name(self, status, resolved):
        assert driver_module._resolved(StubResult(status=status)) is resolved
