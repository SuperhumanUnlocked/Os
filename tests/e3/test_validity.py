import pytest

from Gepetto.E3.llmac.validity import (
    INVALID_REASONS,
    LEGITIMATELY_ABSENT,
    ValidityContractError,
    counts_toward_statistics,
    evaluate_assessment_outcome,
    evaluate_run_validity,
    parser_registration_exempt,
)


def evidence(**overrides):
    base = {
        "run_kind": "PRP",
        "runtime": "vllm-26.06",
        "expected_backend": "flashinfer",
        "observed_backend": "flashinfer",
        "expected_parser": "qwen3_coder",
        "observed_parser": "qwen3_coder",
    }
    base.update(overrides)
    return base


class TestAxisOneValidity:
    def test_complete_matching_telemetry_is_valid(self):
        verdict = evaluate_run_validity(evidence())
        assert verdict["run_validity"] == "VALID"
        assert verdict["invalid_reasons"] == []
        assert verdict["observability_gaps"] == []

    def test_missing_backend_is_telemetry_incomplete(self):
        verdict = evaluate_run_validity(evidence(observed_backend=None))
        assert verdict["run_validity"] == "INVALID"
        assert "TELEMETRY_INCOMPLETE" in verdict["invalid_reasons"]

    def test_substituted_backend_is_backend_substitution(self):
        verdict = evaluate_run_validity(evidence(observed_backend="triton"))
        assert verdict["run_validity"] == "INVALID"
        assert "BACKEND_SUBSTITUTION" in verdict["invalid_reasons"]

    def test_substituted_parser_is_backend_substitution(self):
        verdict = evaluate_run_validity(evidence(observed_parser="hermes"))
        assert "BACKEND_SUBSTITUTION" in verdict["invalid_reasons"]

    def test_missing_parser_on_non_exempt_runtime_is_telemetry_incomplete(self):
        verdict = evaluate_run_validity(evidence(observed_parser=None))
        assert verdict["run_validity"] == "INVALID"
        assert "TELEMETRY_INCOMPLETE" in verdict["invalid_reasons"]

    def test_aborted_short_circuits(self):
        verdict = evaluate_run_validity(evidence(aborted=True, observed_backend=None))
        assert verdict["run_validity"] == "ABORTED"
        assert verdict["invalid_reasons"] == []

    @pytest.mark.parametrize(
        "flag,code",
        [
            ("manifest_mismatch", "MANIFEST_MISMATCH"),
            ("profile_hash_mismatch", "PROFILE_MISMATCH"),
            ("foreign_load", "FOREIGN_LOAD"),
            ("device_precondition_violated", "DEVICE_PRECONDITION"),
            ("harness_defect", "HARNESS_DEFECT"),
            ("fixture_invalid", "FIXTURE_INVALID"),
            ("uncontrolled_restart", "UNCONTROLLED_RESTART"),
        ],
    )
    def test_each_evidence_flag_maps_to_its_reason_code(self, flag, code):
        verdict = evaluate_run_validity(evidence(**{flag: True}))
        assert verdict["run_validity"] == "INVALID"
        assert code in verdict["invalid_reasons"]
        assert code in INVALID_REASONS

    def test_multiple_reasons_are_deduped_and_sorted(self):
        verdict = evaluate_run_validity(
            evidence(observed_backend=None, observed_parser=None, harness_defect=True)
        )
        assert verdict["invalid_reasons"] == ["HARNESS_DEFECT", "TELEMETRY_INCOMPLETE"]

    def test_non_mapping_evidence_is_a_contract_error(self):
        with pytest.raises(ValidityContractError, match="must be a mapping"):
            evaluate_run_validity(["not", "a", "mapping"])


class TestRc21ParserException:
    def test_rc21_is_exempt_only_under_prp(self):
        assert parser_registration_exempt("trtllm-rc21", "PRP") is True
        assert parser_registration_exempt("trtllm-rc21", "QUALIFICATION") is False
        assert parser_registration_exempt("vllm-26.06", "PRP") is False

    @pytest.mark.parametrize("run_kind", [None, "", "QUALIFICATION", "prp", "SMOKE"])
    def test_exemption_fails_closed_for_absent_or_non_prp_run_kind(self, run_kind):
        assert parser_registration_exempt("trtllm-rc21", run_kind) is False

    def test_absent_parser_on_rc21_is_not_invalid(self):
        verdict = evaluate_run_validity(
            evidence(runtime="trtllm-rc21", observed_parser=None, expected_parser="qwen3_coder")
        )
        assert verdict["run_validity"] == "VALID"
        assert "TELEMETRY_INCOMPLETE" not in verdict["invalid_reasons"]

    def test_absent_parser_on_rc21_is_recorded_as_an_observability_gap(self):
        verdict = evaluate_run_validity(evidence(runtime="trtllm-rc21", observed_parser=None))
        assert any(LEGITIMATELY_ABSENT in gap for gap in verdict["observability_gaps"])

    def test_rc21_exemption_does_not_excuse_a_substituted_parser(self):
        verdict = evaluate_run_validity(
            evidence(runtime="trtllm-rc21", observed_parser="hermes")
        )
        assert verdict["run_validity"] == "INVALID"
        assert "BACKEND_SUBSTITUTION" in verdict["invalid_reasons"]

    def test_rc21_exemption_does_not_extend_to_the_backend_axis(self):
        # Every supported runtime emits a backend selection record, so there is no
        # backend carve-out — not even for rc21.
        verdict = evaluate_run_validity(
            evidence(runtime="trtllm-rc21", observed_parser=None, observed_backend=None)
        )
        assert verdict["run_validity"] == "INVALID"
        assert "TELEMETRY_INCOMPLETE" in verdict["invalid_reasons"]

    def test_a_non_exempt_runtime_missing_its_backend_is_still_invalid(self):
        verdict = evaluate_run_validity(evidence(runtime="vllm-26.06", observed_backend=None))
        assert verdict["run_validity"] == "INVALID"
        assert "TELEMETRY_INCOMPLETE" in verdict["invalid_reasons"]


class TestRc21ExemptionIsPrpScoped:
    """ML C5/C2 are unconditional; only the PRP domain gets the §3.4 concession."""

    def test_qualification_run_on_rc21_is_telemetry_incomplete(self):
        verdict = evaluate_run_validity(
            evidence(run_kind="QUALIFICATION", runtime="trtllm-rc21", observed_parser=None)
        )
        assert verdict["run_validity"] == "INVALID"
        assert "TELEMETRY_INCOMPLETE" in verdict["invalid_reasons"]
        assert verdict["observability_gaps"] == []

    def test_prp_run_on_rc21_stays_valid_with_a_recorded_gap(self):
        verdict = evaluate_run_validity(
            evidence(run_kind="PRP", runtime="trtllm-rc21", observed_parser=None)
        )
        assert verdict["run_validity"] == "VALID"
        assert verdict["invalid_reasons"] == []
        assert any(LEGITIMATELY_ABSENT in gap for gap in verdict["observability_gaps"])

    def test_missing_run_kind_fails_closed_to_the_strict_rule(self):
        record = evidence(runtime="trtllm-rc21", observed_parser=None)
        del record["run_kind"]
        verdict = evaluate_run_validity(record)
        assert verdict["run_validity"] == "INVALID"
        assert "TELEMETRY_INCOMPLETE" in verdict["invalid_reasons"]

    def test_run_kind_does_not_affect_a_fully_telemetered_run(self):
        for run_kind in ("PRP", "QUALIFICATION"):
            verdict = evaluate_run_validity(evidence(run_kind=run_kind, runtime="trtllm-rc21"))
            assert verdict["run_validity"] == "VALID"


class TestParserExpectationIsRelative:
    """Nothing requested means nothing to confirm — a runtime cannot register a
    parser the operator never flagged."""

    @pytest.mark.parametrize("expected", ["none", "NONE", None, ""])
    def test_no_parser_requested_and_none_observed_is_valid(self, expected):
        verdict = evaluate_run_validity(
            evidence(expected_parser=expected, observed_parser=None)
        )
        assert verdict["run_validity"] == "VALID"
        assert verdict["invalid_reasons"] == []

    def test_no_parser_requested_and_none_observed_records_no_gap(self):
        verdict = evaluate_run_validity(evidence(expected_parser="none", observed_parser=None))
        assert verdict["observability_gaps"] == []

    def test_a_requested_parser_that_never_registered_is_still_incomplete(self):
        verdict = evaluate_run_validity(
            evidence(expected_parser="qwen3_coder", observed_parser=None)
        )
        assert verdict["run_validity"] == "INVALID"
        assert "TELEMETRY_INCOMPLETE" in verdict["invalid_reasons"]

    def test_a_parser_appearing_unrequested_is_a_substitution(self):
        verdict = evaluate_run_validity(
            evidence(expected_parser="none", observed_parser="hermes")
        )
        assert verdict["run_validity"] == "INVALID"
        assert "BACKEND_SUBSTITUTION" in verdict["invalid_reasons"]

    def test_the_concession_holds_under_qualification_too(self):
        # C5 asks for confirmation of what was configured; nothing was configured.
        verdict = evaluate_run_validity(
            evidence(
                run_kind="QUALIFICATION",
                expected_parser="none",
                observed_parser=None,
                backend_evidence_kind="registration_confirmed",
            )
        )
        assert verdict["run_validity"] == "VALID"


class TestParserEvidenceKindPrp:
    """PRP accepts registration, an args echo (noted), or a legitimate absence."""

    def test_registration_confirmed_is_clean(self):
        verdict = evaluate_run_validity(
            evidence(parser_evidence_kind="registration_confirmed")
        )
        assert verdict["run_validity"] == "VALID"
        assert verdict["observability_gaps"] == []

    def test_args_echo_is_valid_but_recorded_as_a_gap(self):
        verdict = evaluate_run_validity(evidence(parser_evidence_kind="requested_args_echo"))
        assert verdict["run_validity"] == "VALID"
        assert any("requested_args_echo" in gap for gap in verdict["observability_gaps"])

    def test_legitimately_absent_on_rc21_is_valid(self):
        verdict = evaluate_run_validity(
            evidence(
                runtime="trtllm-rc21",
                observed_parser="LEGITIMATELY_ABSENT",
                parser_evidence_kind="LEGITIMATELY_ABSENT",
            )
        )
        assert verdict["run_validity"] == "VALID"
        assert any(LEGITIMATELY_ABSENT in gap for gap in verdict["observability_gaps"])

    def test_legitimately_absent_is_not_compared_to_the_expected_parser(self):
        verdict = evaluate_run_validity(
            evidence(
                runtime="trtllm-rc21",
                expected_parser="qwen3_coder",
                observed_parser="LEGITIMATELY_ABSENT",
                parser_evidence_kind="LEGITIMATELY_ABSENT",
            )
        )
        assert "BACKEND_SUBSTITUTION" not in verdict["invalid_reasons"]

    def test_legitimately_absent_on_a_non_exempt_runtime_is_incomplete(self):
        verdict = evaluate_run_validity(
            evidence(
                runtime="vllm-26.06",
                observed_parser="LEGITIMATELY_ABSENT",
                parser_evidence_kind="LEGITIMATELY_ABSENT",
            )
        )
        assert verdict["run_validity"] == "INVALID"
        assert "TELEMETRY_INCOMPLETE" in verdict["invalid_reasons"]


class TestParserEvidenceKindQualification:
    """ML C5 unconditional: only a registration record satisfies qualification."""

    def test_registration_confirmed_is_accepted(self):
        verdict = evaluate_run_validity(
            evidence(run_kind="QUALIFICATION", parser_evidence_kind="registration_confirmed")
        )
        assert verdict["run_validity"] == "VALID"

    def test_args_echo_is_telemetry_incomplete(self):
        verdict = evaluate_run_validity(
            evidence(run_kind="QUALIFICATION", parser_evidence_kind="requested_args_echo")
        )
        assert verdict["run_validity"] == "INVALID"
        assert "TELEMETRY_INCOMPLETE" in verdict["invalid_reasons"]

    def test_legitimately_absent_is_telemetry_incomplete_even_on_rc21(self):
        verdict = evaluate_run_validity(
            evidence(
                run_kind="QUALIFICATION",
                runtime="trtllm-rc21",
                observed_parser="LEGITIMATELY_ABSENT",
                parser_evidence_kind="LEGITIMATELY_ABSENT",
            )
        )
        assert verdict["run_validity"] == "INVALID"
        assert "TELEMETRY_INCOMPLETE" in verdict["invalid_reasons"]

    def test_substitution_and_weak_evidence_both_surface(self):
        verdict = evaluate_run_validity(
            evidence(
                run_kind="QUALIFICATION",
                observed_parser="hermes",
                parser_evidence_kind="requested_args_echo",
            )
        )
        assert verdict["invalid_reasons"] == ["BACKEND_SUBSTITUTION", "TELEMETRY_INCOMPLETE"]


class TestBackendEvidenceKindPrp:
    def test_registration_confirmed_is_clean(self):
        verdict = evaluate_run_validity(
            evidence(
                backend_evidence_kind="registration_confirmed",
                parser_evidence_kind="registration_confirmed",
            )
        )
        assert verdict["run_validity"] == "VALID"
        assert verdict["observability_gaps"] == []

    def test_args_echo_is_valid_but_recorded_on_the_backend_axis(self):
        verdict = evaluate_run_validity(evidence(backend_evidence_kind="requested_args_echo"))
        assert verdict["run_validity"] == "VALID"
        assert any("backend_evidence:requested_args_echo" in g for g in verdict["observability_gaps"])

    @pytest.mark.parametrize("runtime", ["trtllm-rc21", "vllm-26.06"])
    def test_legitimately_absent_backend_is_incomplete_on_every_runtime(self, runtime):
        verdict = evaluate_run_validity(
            evidence(runtime=runtime, backend_evidence_kind="LEGITIMATELY_ABSENT")
        )
        assert verdict["run_validity"] == "INVALID"
        assert "TELEMETRY_INCOMPLETE" in verdict["invalid_reasons"]

    def test_absent_backend_is_never_read_as_a_substitution(self):
        verdict = evaluate_run_validity(
            evidence(
                expected_backend="trtllm",
                observed_backend="LEGITIMATELY_ABSENT",
                backend_evidence_kind="LEGITIMATELY_ABSENT",
            )
        )
        assert "BACKEND_SUBSTITUTION" not in verdict["invalid_reasons"]
        assert "TELEMETRY_INCOMPLETE" in verdict["invalid_reasons"]


class TestBackendEvidenceKindQualification:
    def test_registration_confirmed_on_both_axes_is_accepted(self):
        verdict = evaluate_run_validity(
            evidence(
                run_kind="QUALIFICATION",
                backend_evidence_kind="registration_confirmed",
                parser_evidence_kind="registration_confirmed",
            )
        )
        assert verdict["run_validity"] == "VALID"

    @pytest.mark.parametrize("weak", ["requested_args_echo", "LEGITIMATELY_ABSENT"])
    def test_weak_backend_evidence_fails_qualification(self, weak):
        verdict = evaluate_run_validity(
            evidence(
                run_kind="QUALIFICATION",
                backend_evidence_kind=weak,
                parser_evidence_kind="registration_confirmed",
            )
        )
        assert verdict["run_validity"] == "INVALID"
        assert "TELEMETRY_INCOMPLETE" in verdict["invalid_reasons"]

    def test_registration_on_backend_alone_does_not_rescue_a_weak_parser(self):
        verdict = evaluate_run_validity(
            evidence(
                run_kind="QUALIFICATION",
                backend_evidence_kind="registration_confirmed",
                parser_evidence_kind="requested_args_echo",
            )
        )
        assert verdict["run_validity"] == "INVALID"

    def test_both_axes_weak_still_reports_one_deduped_code(self):
        verdict = evaluate_run_validity(
            evidence(
                run_kind="QUALIFICATION",
                backend_evidence_kind="requested_args_echo",
                parser_evidence_kind="requested_args_echo",
            )
        )
        assert verdict["invalid_reasons"] == ["TELEMETRY_INCOMPLETE"]


class TestMultiSignalNonMasking:
    def test_backend_substitution_and_weak_backend_evidence_both_surface(self):
        verdict = evaluate_run_validity(
            evidence(
                run_kind="QUALIFICATION",
                observed_backend="triton",
                backend_evidence_kind="requested_args_echo",
                parser_evidence_kind="registration_confirmed",
            )
        )
        assert verdict["invalid_reasons"] == ["BACKEND_SUBSTITUTION", "TELEMETRY_INCOMPLETE"]

    def test_substitution_on_both_axes_plus_weak_evidence(self):
        verdict = evaluate_run_validity(
            evidence(
                run_kind="QUALIFICATION",
                observed_backend="triton",
                observed_parser="hermes",
                backend_evidence_kind="requested_args_echo",
                parser_evidence_kind="requested_args_echo",
            )
        )
        assert verdict["invalid_reasons"] == ["BACKEND_SUBSTITUTION", "TELEMETRY_INCOMPLETE"]

    def test_prp_gaps_from_both_axes_are_both_recorded(self):
        verdict = evaluate_run_validity(
            evidence(
                backend_evidence_kind="requested_args_echo",
                parser_evidence_kind="requested_args_echo",
            )
        )
        assert verdict["run_validity"] == "VALID"
        assert len(verdict["observability_gaps"]) == 2

    def test_a_hard_flag_is_not_masked_by_clean_evidence_kinds(self):
        verdict = evaluate_run_validity(
            evidence(
                backend_evidence_kind="registration_confirmed",
                parser_evidence_kind="registration_confirmed",
                harness_defect=True,
            )
        )
        assert verdict["invalid_reasons"] == ["HARNESS_DEFECT"]


class TestParserEvidenceKindOptional:
    def test_absent_kind_preserves_prior_behaviour(self):
        record = evidence()
        record.pop("parser_evidence_kind", None)
        verdict = evaluate_run_validity(record)
        assert verdict["run_validity"] == "VALID"
        assert verdict["observability_gaps"] == []


class TestAxisTwoOutcome:
    VALID = {"run_validity": "VALID", "invalid_reasons": [], "observability_gaps": []}

    def test_pass_is_accepted(self):
        result = evaluate_assessment_outcome(self.VALID, {"outcome": "PASS"})
        assert result["assessment_outcome"] == "PASS"
        assert result["failure_class"] is None

    def test_fail_requires_a_primary_failure_class(self):
        result = evaluate_assessment_outcome(self.VALID, {"outcome": "FAIL", "failure_class": "PARSER"})
        assert result["failure_class"] == "PARSER"

    def test_fail_without_failure_class_is_rejected(self):
        with pytest.raises(ValidityContractError, match="exactly one primary failure_class"):
            evaluate_assessment_outcome(self.VALID, {"outcome": "FAIL"})

    def test_fail_accepts_secondary_classes(self):
        result = evaluate_assessment_outcome(
            self.VALID,
            {"outcome": "FAIL", "failure_class": "PARSER", "secondary_failure_classes": ["SCHEMA"]},
        )
        assert result["secondary_failure_classes"] == ["SCHEMA"]

    def test_unknown_secondary_class_is_rejected(self):
        with pytest.raises(ValidityContractError, match="unknown secondary"):
            evaluate_assessment_outcome(
                self.VALID,
                {"outcome": "FAIL", "failure_class": "PARSER", "secondary_failure_classes": ["NOPE"]},
            )

    def test_indeterminate_requires_a_reason(self):
        with pytest.raises(ValidityContractError, match="requires an indeterminate_reason"):
            evaluate_assessment_outcome(self.VALID, {"outcome": "INDETERMINATE"})

    def test_indeterminate_is_never_a_failure(self):
        with pytest.raises(ValidityContractError, match="never a FAIL"):
            evaluate_assessment_outcome(
                self.VALID,
                {
                    "outcome": "INDETERMINATE",
                    "indeterminate_reason": "JUDGE_DISAGREEMENT",
                    "failure_class": "PARSER",
                },
            )

    def test_pass_must_not_carry_a_failure_class(self):
        with pytest.raises(ValidityContractError, match="PASS carries neither"):
            evaluate_assessment_outcome(self.VALID, {"outcome": "PASS", "failure_class": "PARSER"})

    def test_unknown_outcome_is_rejected(self):
        with pytest.raises(ValidityContractError, match="assessment_outcome invalid"):
            evaluate_assessment_outcome(self.VALID, {"outcome": "MAYBE"})

    @pytest.mark.parametrize("verdict", ["INVALID", "ABORTED"])
    def test_outcome_is_undefined_for_non_valid_runs(self, verdict):
        with pytest.raises(ValidityContractError, match="only defined for VALID runs"):
            evaluate_assessment_outcome({"run_validity": verdict}, {"outcome": "PASS"})


class TestStatisticsEligibility:
    @pytest.mark.parametrize(
        "verdict,expected",
        [("VALID", True), ("INVALID", False), ("ABORTED", False)],
    )
    def test_only_valid_runs_are_aggregated(self, verdict, expected):
        assert counts_toward_statistics({"run_validity": verdict}) is expected
