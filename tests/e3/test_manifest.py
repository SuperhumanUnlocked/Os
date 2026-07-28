import pytest

from Gepetto.E3.llmac import manifest as run_manifest
from Gepetto.E3.llmac.contracts import manifest_v2 as mf
from Gepetto.E3.llmac.identity import run_event_id
from Gepetto.E3.llmac.manifest import (
    LEGAL_TRANSITIONS,
    RUN_STATES,
    TERMINAL_STATES,
    RunManifestError,
    create_manifest,
    transition,
    validate_layer,
    validate_probe_results,
    validate_runtime_hints,
    validate_transition,
)

SPEC_ID = "b" * 64
SUBJECT_ID = "c" * 64


def h2_fields(**overrides):
    base = {
        "expanded_subject_id": SUBJECT_ID,
        "device_state_at_start": {"gpu_temp_c": 41},
        "request_params": {"regime": "canonical", "temperature": 0.0, "ctx_limit": 32768},
        "task_reference": {"task_id": "t1@v1", "partition": "Boot", "origin": "PRIVATE_OPERATIONAL"},
        "layer": None,
        "seed": 7,
        "timestamps": {
            "queued_at": "2026-07-20T09:00:00Z",
            "started_at": "2026-07-20T09:00:01Z",
            "first_token_at": "2026-07-20T09:00:02Z",
            "ended_at": "2026-07-20T09:00:09Z",
        },
        "confirmed_backend_parser": {"backend": "flashinfer", "parser": "qwen3_coder"},
        "run_validity": "VALID",
        "invalid_reasons": [],
        "assessment_outcome": "PASS",
        "measured_metrics": {"ttft_ms": 120},
        "judged_results": {},
        "evidence_refs": ["evidence:run-1"],
        "harness_commit": "d036a277",
        "assessment_code_version": "e3-llmac@0.2",
        "qualification_id": None,
    }
    base.update(overrides)
    return base


def make(**kwargs):
    params = {
        "run_kind": "PRP",
        "qualification_layer": None,
        "run_spec_id": SPEC_ID,
        "run_event_id": run_event_id(),
        "attempt": 1,
        "fields": h2_fields(),
    }
    params.update(kwargs)
    return create_manifest(**params)


class TestCreation:
    def test_manifest_starts_planned_with_h2_fields(self):
        manifest = make()
        assert manifest["run_state"] == "PLANNED"
        assert manifest["expanded_subject_id"] == SUBJECT_ID
        assert manifest["run_kind"] == "PRP"

    def test_missing_h2_field_is_rejected(self):
        fields = h2_fields()
        del fields["measured_metrics"]
        with pytest.raises(RunManifestError, match="missing H2 minimum field: measured_metrics"):
            make(fields=fields)

    def test_missing_timestamp_is_rejected(self):
        fields = h2_fields()
        del fields["timestamps"]["first_token_at"]
        with pytest.raises(RunManifestError, match="timestamps missing field"):
            make(fields=fields)

    def test_bad_run_spec_id_is_rejected_before_use(self):
        from Gepetto.E3.llmac.identity import IdValidationError

        with pytest.raises(IdValidationError):
            make(run_spec_id="../etc/passwd")

    def test_attempt_must_be_positive(self):
        with pytest.raises(RunManifestError, match="attempt must be an int >= 1"):
            make(attempt=0)


class TestRunKindAndLayer:
    def test_prp_forces_null_layer(self):
        with pytest.raises(RunManifestError, match="PRP runs carry no qualification_layer"):
            validate_layer("PRP", "L0")

    def test_prp_with_null_layer_is_accepted(self):
        assert validate_layer("PRP", None) is None

    @pytest.mark.parametrize("layer", ["L0", "L1", "L2", "L3", "L4", "L5"])
    def test_qualification_accepts_each_layer(self, layer):
        assert validate_layer("QUALIFICATION", layer) is None

    def test_qualification_without_layer_is_rejected(self):
        with pytest.raises(RunManifestError, match="require a layer"):
            validate_layer("QUALIFICATION", None)

    def test_unknown_run_kind_is_rejected(self):
        with pytest.raises(RunManifestError, match="run_kind invalid"):
            validate_layer("SMOKE", None)

    def test_prp_manifest_rejects_a_qualification_id(self):
        with pytest.raises(RunManifestError, match="PRP runs carry no qualification_id"):
            make(fields=h2_fields(qualification_id="q-1"))


class TestStateMachine:
    def test_happy_path_walks_to_completed(self):
        manifest = make()
        for target in ("AWAITING_MANUAL_LAUNCH", "AWAITING_EVIDENCE", "READY", "RUNNING", "COMPLETED"):
            manifest = transition(manifest, target)
        assert manifest["run_state"] == "COMPLETED"

    def test_transition_does_not_mutate_the_input(self):
        manifest = make()
        transition(manifest, "AWAITING_MANUAL_LAUNCH")
        assert manifest["run_state"] == "PLANNED"

    @pytest.mark.parametrize(
        "current,target",
        [
            ("PLANNED", "RUNNING"),
            ("PLANNED", "COMPLETED"),
            ("PLANNED", "INVALID"),
            ("AWAITING_EVIDENCE", "COMPLETED"),
            ("READY", "AWAITING_EVIDENCE"),
            ("RUNNING", "READY"),
            ("COMPLETED", "RUNNING"),
            ("ABORTED", "RUNNING"),
            ("INVALID", "COMPLETED"),
        ],
    )
    def test_illegal_transitions_are_rejected(self, current, target):
        with pytest.raises(RunManifestError, match="illegal transition"):
            validate_transition(current, target)

    @pytest.mark.parametrize(
        "state",
        ["AWAITING_MANUAL_LAUNCH", "AWAITING_EVIDENCE", "READY", "RUNNING", "COMPLETED"],
    )
    def test_invalid_is_reachable_from_every_evidence_or_execution_state(self, state):
        assert validate_transition(state, "INVALID") is None

    def test_planned_cannot_go_invalid_because_nothing_was_observed_yet(self):
        with pytest.raises(RunManifestError, match="illegal transition"):
            validate_transition("PLANNED", "INVALID")

    @pytest.mark.parametrize("state", TERMINAL_STATES[1:])
    def test_terminal_states_have_no_exits(self, state):
        assert LEGAL_TRANSITIONS[state] == ()

    def test_every_state_has_a_transition_entry(self):
        assert set(LEGAL_TRANSITIONS) == set(RUN_STATES)

    def test_unknown_state_is_rejected(self):
        with pytest.raises(RunManifestError, match="unknown target state"):
            validate_transition("PLANNED", "PAUSED")


class TestOptionalBlocks:
    def test_runtime_hint_classes_are_enforced(self):
        assert validate_runtime_hints([{"hint_class": "a", "future_break": False, "note": "ok"}])
        with pytest.raises(RunManifestError, match="hint_class invalid"):
            validate_runtime_hints([{"hint_class": "z", "future_break": False, "note": "x"}])

    def test_future_break_must_be_boolean(self):
        with pytest.raises(RunManifestError, match="future_break must be a bool"):
            validate_runtime_hints([{"hint_class": "a", "future_break": "yes", "note": "x"}])

    def test_probe_results_require_carried_by_and_finish_reason(self):
        assert validate_probe_results(
            [{"probe_id": "p1", "carried_by": "content", "finish_reason": "stop"}]
        )
        with pytest.raises(RunManifestError, match="missing required field"):
            validate_probe_results([{"probe_id": "p1", "carried_by": "content"}])

    def test_carried_by_is_a_closed_observation_vocabulary(self):
        with pytest.raises(RunManifestError, match="carried_by must be one of"):
            validate_probe_results(
                [{"probe_id": "p1", "carried_by": "request-1", "finish_reason": "stop"}]
            )

    def test_effective_config_diff_requires_requested_and_effective(self):
        with pytest.raises(RunManifestError, match="effective_config_diff missing field"):
            make(fields={**h2_fields(), "effective_config_diff": {"requested": {}}})

    def test_defaults_are_present_when_optional_blocks_are_omitted(self):
        manifest = make()
        assert manifest["runtime_hints"] == []
        assert manifest["observability_gaps"] == []
        assert manifest["probe_results"] == []
        assert manifest["effective_config_diff"]["divergences"] == []


class TestTheTwoManifestErrorsAreDistinct:
    """One names a run record, the other an Evidence Manifest; a shared name hid that."""

    def test_the_names_differ(self):
        assert run_manifest.RunManifestError.__name__ == "RunManifestError"
        assert mf.ManifestContractError.__name__ == "ManifestContractError"

    def test_the_types_differ(self):
        assert run_manifest.RunManifestError is not mf.ManifestContractError
        assert not issubclass(run_manifest.RunManifestError, mf.ManifestContractError)
        assert not issubclass(mf.ManifestContractError, run_manifest.RunManifestError)

    def test_the_old_run_manifest_name_is_gone(self):
        assert not hasattr(run_manifest, "ManifestContractError")

    def test_each_still_raises_from_its_own_module(self):
        with pytest.raises(run_manifest.RunManifestError):
            run_manifest.validate_transition("PLANNED", "COMPLETED")
        with pytest.raises(mf.ManifestContractError):
            mf.validate_scope({})
