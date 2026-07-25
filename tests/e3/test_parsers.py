import json
from pathlib import Path

import pytest

from Gepetto.E3.llmac.parsers import sglang_init, trtllm_init, vllm_init
from Gepetto.E3.llmac.ports.runtime_evidence import (
    LEGITIMATELY_ABSENT,
    EVIDENCE_KIND_ARGS_ECHO,
    EvidenceExpectation,
    ExtractionFailure,
    ExtractionResult,
)

FIXTURES = Path(__file__).parent / "fixtures" / "prp_init_logs"

MARLIN = "vllm-26.06-marlin.log"
B12X = "vllm-26.06-b12x.log"
NIGHTLY = "vllm-cu130-nightly-nemotron.log"
DENSE = "vllm-gemma4-cu130-gemma.log"
GEMMA_NGC = "vllm-26.06-gemma-ngc.log"
SGLANG = "sglang-26.06.log"
TRT_FAILED = "trtllm-rc21.log"
TRT_SERVED = "trtllm-rc21-served.log"

PARSERS = {"vllm": vllm_init.parse, "sglang": sglang_init.parse, "trtllm": trtllm_init.parse}
OWNER = {
    MARLIN: "vllm",
    B12X: "vllm",
    NIGHTLY: "vllm",
    DENSE: "vllm",
    GEMMA_NGC: "vllm",
    SGLANG: "sglang",
    TRT_FAILED: "trtllm",
    TRT_SERVED: "trtllm",
}


def load(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


class TestVllmMarlin:
    def result(self):
        return vllm_init.parse(load(MARLIN))

    def test_extracts_a_result(self):
        assert isinstance(self.result(), ExtractionResult)

    def test_version_and_container(self):
        r = self.result()
        assert r.runtime_version == "0.22.1+7b9cb5b7"
        assert r.container_release == "26.06"

    def test_model_path_and_revision(self):
        r = self.result()
        assert r.model_reference.endswith("8fb2682f136cf94d932a498f18cb1e428832a912")
        assert r.model_revision == "8fb2682f136cf94d932a498f18cb1e428832a912"

    def test_quantization(self):
        assert self.result().quantization == "NVFP4"

    def test_active_moe_backend_is_the_selected_one(self):
        assert self.result().active_moe_backend == "MARLIN"

    def test_linear_and_attention_backends(self):
        r = self.result()
        assert r.active_linear_backend == "FlashInferCutlassNvFp4LinearKernel"
        assert r.active_attention_backend == "FLASHINFER"

    def test_parsers_are_extracted_and_marked_as_args_echo(self):
        r = self.result()
        assert r.tool_parser == "qwen3_coder"
        assert r.reasoning_parser == "qwen3"
        assert r.parser_evidence_kind == EVIDENCE_KIND_ARGS_ECHO

    def test_fp4_compat_warning_present(self):
        assert self.result().fp4_compat_warning is True

    def test_every_extracted_value_carries_a_line_reference(self):
        r = self.result()
        assert r.line_refs
        assert all(ref.line_number > 0 and ref.text for ref in r.line_refs)


class TestVllmB12x:
    def result(self):
        return vllm_init.parse(load(B12X))

    def test_extracts_a_result(self):
        assert isinstance(self.result(), ExtractionResult)

    def test_active_backend_is_absent_from_its_own_candidate_list(self):
        r = self.result()
        assert r.active_moe_backend == "FLASHINFER_B12X"
        assert "FLASHINFER_B12X" not in r.backend_candidate_list
        assert r.candidate_list_trustworthy is False

    def test_candidate_list_is_still_captured(self):
        assert "MARLIN" in self.result().backend_candidate_list

    def test_fp4_compat_warning_absent(self):
        # The genuine A/B difference: the Marlin kernel warns, B12X does not.
        assert self.result().fp4_compat_warning is False


class TestVllmArmSymmetry:
    """The re-cut pack shares one section spec, so the arms differ only where the runtime did.

    The original pack's missing b12x quant/linear records were a curation artifact,
    not a runtime fact — the premise of AP-5 findings 3 and 4 is retracted.
    """

    A = "vllm-26.06-marlin.log"
    B = "vllm-26.06-b12x.log"

    def arms(self):
        return vllm_init.parse(load(self.A)), vllm_init.parse(load(self.B))

    @pytest.mark.parametrize(
        "field",
        [
            "runtime_version",
            "container_release",
            "model_reference",
            "model_revision",
            "quantization",
            "active_linear_backend",
            "active_attention_backend",
            "tool_parser",
            "reasoning_parser",
            "parser_evidence_kind",
            "backend_evidence_kind",
            "backend_candidate_list",
        ],
    )
    def test_optional_and_shared_fields_are_symmetric(self, field):
        a, b = self.arms()
        assert getattr(a, field) == getattr(b, field), field

    def test_quantization_is_present_in_both_arms(self):
        a, b = self.arms()
        assert a.quantization == b.quantization == "NVFP4"

    def test_linear_backend_is_present_in_both_arms(self):
        a, b = self.arms()
        assert a.active_linear_backend == b.active_linear_backend == "FlashInferCutlassNvFp4LinearKernel"

    def test_the_arms_differ_only_where_the_runtime_differed(self):
        a, b = self.arms()
        assert a.active_moe_backend == "MARLIN"
        assert b.active_moe_backend == "FLASHINFER_B12X"
        assert a.fp4_compat_warning is True
        assert b.fp4_compat_warning is False


class TestVllmNightlyVersionForms:
    """Docker-Hub nightlies print no `vLLM Version` banner — the engine-init record is the only
    place the version appears, and it is prefixed by the process/timestamp decoration."""

    NEMOTRON = EvidenceExpectation(expected_backend="marlin", expected_parser="qwen3_coder")

    def result(self):
        return vllm_init.parse(load(NIGHTLY), self.NEMOTRON)

    def test_the_rc_dev_version_is_extracted_from_the_engine_init_record(self):
        assert self.result().runtime_version == "0.19.2rc1.dev134+gfe9c3d6c5"

    def test_no_ngc_banner_means_no_container_release(self):
        r = self.result()
        assert r.container_release is None
        assert "vLLM Version" not in load(NIGHTLY)

    def test_the_run_extracts_rather_than_failing_telemetry_incomplete(self):
        r = self.result()
        assert isinstance(r, ExtractionResult)
        assert (r.active_moe_backend, r.tool_parser) == ("MARLIN", "qwen3_coder")

    def test_plugin_reasoning_parser_is_echoed(self):
        assert self.result().reasoning_parser == "super_v3"

    def test_model_revision_matches_the_snapshot_the_run_was_authored_against(self):
        assert self.result().model_revision == "0d6fa3ecad422a12f475b6896dd68e6bb79460b5"

    def test_every_modelopt_detection_is_collected_in_log_order(self):
        # Replaces test_quantization_reports_the_first_modelopt_detection_verbatim, which
        # pinned "FP8" for an NVFP4 subject. Operator ruling Route B (W5 AP-1): first-match-
        # wins reported one half of a mixed-precision checkpoint as if it were the whole.
        assert self.result().quantization_detections == ("FP8", "NVFP4")

    def test_two_formats_leave_the_scalar_unresolved_rather_than_picking_one(self):
        # No priority rule: the log states two formats and never reconciles them, so the
        # scalar is None. Route B forbids inventing a winner.
        assert self.result().quantization is None

    def test_a_log_prefixed_banner_still_extracts(self):
        prefixed = load(MARLIN).replace(
            "vLLM Version 0.22.1+7b9cb5b7",
            "(APIServer pid=1) INFO 07-20 13:28:31 [utils.py:344] vLLM Version 0.22.1+7b9cb5b7",
        )
        assert vllm_init.parse(prefixed).runtime_version == "0.22.1+7b9cb5b7"

    def test_the_ngc_banner_still_wins_where_both_forms_are_present(self):
        assert vllm_init.parse(load(MARLIN)).runtime_version == "0.22.1+7b9cb5b7"


class TestDenseModelOnDockerHub:
    """A dense model emits no MoE line and a Docker-Hub image no `vLLM Version` banner, so
    the two original markers are both absent from a perfectly ordinary vLLM start."""

    GEMMA = EvidenceExpectation(expected_backend="vllm", expected_parser="none")

    def result(self):
        return vllm_init.parse(load(DENSE), self.GEMMA)

    def test_neither_original_marker_is_present(self):
        text = load(DENSE)
        assert "vLLM Version" not in text
        assert "NvFp4 MoE backend" not in text

    def test_it_is_not_read_as_a_foreign_runtime(self):
        result = self.result()
        assert isinstance(result, ExtractionResult)
        assert result.runtime_family == "vllm"

    def test_the_version_comes_from_the_engine_init_record(self):
        assert self.result().runtime_version == "0.19.1.dev6+g6d4a8e6d2"

    def test_model_revision_matches_the_snapshot_the_run_was_authored_against(self):
        assert self.result().model_revision == "b5f38c021d5e9ac761943255d7fc07c65adace8e"

    def test_the_absent_moe_line_is_a_dense_model_fact_not_a_gap(self):
        result = self.result()
        assert result.active_moe_backend is None
        assert result.backend_candidate_list == ()

    def test_an_unrequested_parser_is_not_demanded(self):
        assert self.result().tool_parser is None

    def test_the_strict_reading_still_demands_the_moe_line(self):
        # No expectation means the caller cannot say what was asked for, so the run fails
        # on missing evidence — TELEMETRY_INCOMPLETE, which is not WRONG_RUNTIME.
        result = vllm_init.parse(load(DENSE))
        assert isinstance(result, ExtractionFailure)
        assert result.failure_class == "TELEMETRY_INCOMPLETE"


class TestGemmaSameModelTwoImages:
    """The A/B pair that isolates the image: same model, same revision, two image origins.

    Every difference between these two arms is the image's doing — the model and the cut
    spec are held constant — so the pair is what the Docker-Hub hardening is measured on.
    """

    GEMMA = EvidenceExpectation(expected_backend="vllm", expected_parser="none")
    REVISION = "b5f38c021d5e9ac761943255d7fc07c65adace8e"

    def arms(self):
        return (
            vllm_init.parse(load(GEMMA_NGC), self.GEMMA),
            vllm_init.parse(load(DENSE), self.GEMMA),
        )

    def test_both_arms_extract(self):
        ngc, hub = self.arms()
        assert isinstance(ngc, ExtractionResult)
        assert isinstance(hub, ExtractionResult)

    def test_both_arms_loaded_the_same_artifact(self):
        ngc, hub = self.arms()
        assert ngc.model_reference == hub.model_reference
        assert ngc.model_revision == hub.model_revision == self.REVISION

    def test_quantization_agrees_across_the_pair(self):
        # The defect Route B fixes: the NGC line carries `(quant_algo=NVFP4)` and the
        # Docker-Hub line does not, yet both announce the same NVFP4 checkpoint.
        ngc, hub = self.arms()
        assert ngc.quantization == hub.quantization == "NVFP4"

    def test_each_arm_records_exactly_one_detection(self):
        ngc, hub = self.arms()
        assert ngc.quantization_detections == hub.quantization_detections == ("NVFP4",)

    def test_only_the_ngc_arm_carries_a_container_release(self):
        ngc, hub = self.arms()
        assert ngc.container_release == "26.06"
        assert hub.container_release is None

    def test_the_suffix_is_the_only_difference_in_the_quant_record(self):
        ngc_line = next(l for l in load(GEMMA_NGC).splitlines() if "Detected ModelOpt" in l)
        hub_line = next(l for l in load(DENSE).splitlines() if "Detected ModelOpt" in l)
        assert "(quant_algo=NVFP4)" in ngc_line
        assert "quant_algo" not in hub_line

    def test_the_versions_differ_because_the_images_differ(self):
        ngc, hub = self.arms()
        assert ngc.runtime_version == "0.22.1+7b9cb5b7"
        assert hub.runtime_version == "0.19.1.dev6+g6d4a8e6d2"


class TestContainerReleaseAnchorIsDeliberate:
    """Break 5 ruling: no code change. `_CONTAINER_RE` keeps its `^` anchor and `.match`."""

    def test_the_banner_is_undecorated_and_at_column_one(self):
        # The entrypoint emits it before any Python logger starts, so it can never carry
        # the `(APIServer pid=...)` prefix every in-process record has.
        banners = [l for l in load(GEMMA_NGC).splitlines() if "NVIDIA Release" in l]
        assert banners == ["NVIDIA Release 26.06 (build 348723378)"]
        assert not banners[0].startswith((" ", "("))

    def test_the_anchor_is_still_in_force(self):
        assert vllm_init._CONTAINER_RE.pattern.startswith("^")

    def test_a_decorated_banner_is_deliberately_not_matched(self):
        decorated = load(GEMMA_NGC).replace(
            "NVIDIA Release 26.06", "(APIServer pid=1) INFO [x] NVIDIA Release 26.06"
        )
        result = vllm_init.parse(decorated, TestGemmaSameModelTwoImages.GEMMA)
        assert result.container_release is None


class TestQuantizationDetectionsAcrossThePack:
    """Regression pins: single-detection logs are unchanged by the multi-detection change."""

    @pytest.mark.parametrize("fixture", [MARLIN, B12X, GEMMA_NGC, DENSE])
    def test_a_single_detection_still_resolves_to_the_scalar(self, fixture):
        result = vllm_init.parse(
            load(fixture), EvidenceExpectation(expected_backend="vllm", expected_parser="none")
        )
        assert result.quantization_detections == ("NVFP4",)
        assert result.quantization == "NVFP4"

    def test_the_scalar_is_never_mandatory(self):
        # An absent quant record is not a telemetry gap — validity rules on it, not the parser.
        text = "\n".join(
            l for l in load(MARLIN).splitlines() if "Detected ModelOpt" not in l
        )
        result = vllm_init.parse(text)
        assert isinstance(result, ExtractionResult)
        assert result.quantization is None
        assert result.quantization_detections == ()
        assert "quantization" not in vllm_init.MANDATORY_FIELDS

    def test_a_repeated_identical_detection_is_deduplicated(self):
        lines = load(MARLIN).splitlines()
        quant = next(l for l in lines if "Detected ModelOpt" in l)
        result = vllm_init.parse("\n".join(lines + [quant]))
        assert result.quantization_detections == ("NVFP4",)
        assert result.quantization == "NVFP4"


class TestTheRuntimeGuardIsNotARubberStamp:
    """Widening the marker set must not turn WRONG_RUNTIME into a dead branch."""

    @pytest.mark.parametrize(
        "text",
        [
            "some entirely unrelated program starting up\nlistening on port 8001\n",
            "Initializing a V2 LLM engine (v9.9.9) with config: model='x'",
            "the words engine and vLLM appear but no marker does",
            json.dumps({"model": "x", "engine": "started"}),
        ],
    )
    def test_text_without_any_marker_is_wrong_runtime(self, text):
        result = vllm_init.parse(text)
        assert isinstance(result, ExtractionFailure)
        assert result.failure_class == "WRONG_RUNTIME"

    @pytest.mark.parametrize("fixture", [SGLANG, TRT_FAILED, TRT_SERVED])
    def test_another_runtimes_log_is_still_wrong_runtime(self, fixture):
        result = vllm_init.parse(load(fixture))
        assert isinstance(result, ExtractionFailure)
        assert result.failure_class == "WRONG_RUNTIME"

    def test_the_marker_set_is_exactly_the_three_documented_forms(self):
        assert vllm_init.RUNTIME_MARKERS == (
            "vLLM Version",
            "NvFp4 MoE backend",
            "Initializing a V1 LLM engine",
        )


class TestSglang:
    def result(self):
        return sglang_init.parse(load(SGLANG))

    def test_extracts_a_result(self):
        assert isinstance(self.result(), ExtractionResult)

    def test_version(self):
        assert self.result().runtime_version == "0.5.12.post1+3489ce04"

    def test_active_quantization_comes_from_the_confirmed_load_record(self):
        assert self.result().quantization == "modelopt_fp4"

    def test_parsers_from_server_args(self):
        r = self.result()
        assert r.tool_parser == "qwen3_coder"
        assert r.reasoning_parser == "qwen3"

    def test_model_path_and_revision(self):
        r = self.result()
        assert r.model_revision == "8fb2682f136cf94d932a498f18cb1e428832a912"

    def test_backends(self):
        r = self.result()
        assert r.active_attention_backend == "flashinfer"
        assert r.active_linear_backend == "hybrid linear attention"

    def test_no_container_release_in_this_fixture(self):
        assert self.result().container_release is None

    def test_huge_server_args_line_is_truncated_in_the_line_ref(self):
        refs = [ref for ref in self.result().line_refs if "ServerArgs" in ref.text]
        assert refs and len(refs[0].text) <= 210


class TestTrtllmServed:
    def result(self):
        return trtllm_init.parse(load(TRT_SERVED))

    def test_extracts_a_result(self):
        assert isinstance(self.result(), ExtractionResult)

    def test_dual_identity_both_present(self):
        r = self.result()
        assert r.container_release == "26.04"
        assert r.runtime_version == "1.3.0rc21"

    def test_model_reference_comes_from_the_effective_config(self):
        assert self.result().model_reference == "nvidia/Qwen3-32B-FP4"

    def test_tool_parser_is_legitimately_absent(self):
        assert self.result().tool_parser == LEGITIMATELY_ABSENT

    def test_reasoning_parser_comes_from_the_effective_config(self):
        # Retracts the AP-5 finding: the re-cut config dump does carry it.
        assert self.result().reasoning_parser == "qwen3"

    def test_parser_evidence_kind_states_the_tool_parser_absence(self):
        assert self.result().parser_evidence_kind == LEGITIMATELY_ABSENT

    def test_execution_backend_is_extracted(self):
        assert self.result().active_execution_backend == "PyTorch"

    def test_attention_backend_comes_from_the_effective_config(self):
        assert self.result().active_attention_backend == "TRTLLM"

    def test_model_revision_comes_from_the_effective_config(self):
        assert self.result().model_revision == "16426c6eb87be9e27c14cc9fb318f9c7a5f8588c"


class TestTrtllmFailedRun:
    """The failed 80B run never resolved a model, so extraction still fails — but on
    model_reference alone. The re-cut banner does carry the container release, which
    retracts the AP-5 finding that dual identity was unsatisfiable here."""

    def result(self):
        return trtllm_init.parse(load(TRT_FAILED))

    def test_extraction_still_fails(self):
        r = self.result()
        assert isinstance(r, ExtractionFailure)
        assert r.failure_class == "TELEMETRY_INCOMPLETE"

    def test_it_fails_only_on_the_unresolved_model(self):
        assert self.result().missing_fields == ("model_reference",)

    def test_dual_identity_is_now_present_in_the_banner(self):
        text = load(TRT_FAILED)
        assert "NVIDIA Release 26.04" in text
        assert "1.3.0rc21" in text

    def test_execution_backend_is_recorded_even_on_the_failed_run(self):
        assert "Using LLM with PyTorch backend" in load(TRT_FAILED)


class TestBackendEvidenceKind:
    def test_vllm_using_line_is_a_registration_record(self):
        for fixture in (MARLIN, B12X):
            assert vllm_init.parse(load(fixture)).backend_evidence_kind == "registration_confirmed"

    def test_sglang_default_announcement_is_a_registration_record(self):
        assert sglang_init.parse(load(SGLANG)).backend_evidence_kind == "registration_confirmed"

    def test_trtllm_execution_backend_is_a_registration_record(self):
        result = trtllm_init.parse(load(TRT_SERVED))
        assert result.backend_evidence_kind == "registration_confirmed"

    def test_every_runtime_now_confirms_its_backend(self):
        for fixture, parse in [(MARLIN, vllm_init.parse), (B12X, vllm_init.parse), (SGLANG, sglang_init.parse), (TRT_SERVED, trtllm_init.parse)]:
            assert parse(load(fixture)).backend_evidence_kind == "registration_confirmed"

    def test_parser_and_backend_axes_are_independent(self):
        result = vllm_init.parse(load(MARLIN))
        assert result.parser_evidence_kind == EVIDENCE_KIND_ARGS_ECHO
        assert result.backend_evidence_kind == "registration_confirmed"

    def test_both_axes_share_one_vocabulary(self):
        from Gepetto.E3.llmac.ports.runtime_evidence import EVIDENCE_KINDS

        for fixture, parse in [(MARLIN, vllm_init.parse), (SGLANG, sglang_init.parse), (TRT_SERVED, trtllm_init.parse)]:
            result = parse(load(fixture))
            assert result.parser_evidence_kind in EVIDENCE_KINDS
            assert result.backend_evidence_kind in EVIDENCE_KINDS


class TestNegatives:
    @pytest.mark.parametrize("family,parse", list(PARSERS.items()))
    def test_empty_text_is_a_typed_failure(self, family, parse):
        result = parse("")
        assert isinstance(result, ExtractionFailure)
        assert result.failure_class == "MALFORMED"

    @pytest.mark.parametrize("family,parse", list(PARSERS.items()))
    def test_non_string_is_a_typed_failure(self, family, parse):
        assert isinstance(parse(None), ExtractionFailure)

    @pytest.mark.parametrize(
        "fixture", [MARLIN, B12X, NIGHTLY, DENSE, GEMMA_NGC, SGLANG, TRT_FAILED, TRT_SERVED]
    )
    @pytest.mark.parametrize("family", list(PARSERS))
    def test_cross_feeding_every_pair_never_raises_and_never_guesses(self, fixture, family):
        result = PARSERS[family](load(fixture))
        if family == OWNER[fixture]:
            return
        assert isinstance(result, ExtractionFailure), f"{family} accepted {fixture}"
        assert result.failure_class in ("WRONG_RUNTIME", "TELEMETRY_INCOMPLETE")

    @pytest.mark.parametrize(
        "fixture,parse,marker",
        [(MARLIN, vllm_init.parse, "vLLM Version"), (SGLANG, sglang_init.parse, "SGLang Version")],
    )
    def test_truncation_that_keeps_the_marker_is_telemetry_incomplete(self, fixture, parse, marker):
        lines = load(fixture).splitlines()
        cut = next(i for i, line in enumerate(lines) if marker in line) + 1
        result = parse("\n".join(lines[:cut]))
        assert isinstance(result, ExtractionFailure)
        assert result.failure_class == "TELEMETRY_INCOMPLETE"

    @pytest.mark.parametrize("fixture,parse", [(MARLIN, vllm_init.parse), (SGLANG, sglang_init.parse)])
    def test_truncation_before_any_marker_is_wrong_runtime(self, fixture, parse):
        # Cut above the `# subject:` header line, which names the runtime.
        head = "\n".join(load(fixture).splitlines()[:2])
        result = parse(head)
        assert isinstance(result, ExtractionFailure)
        assert result.failure_class == "WRONG_RUNTIME"

    def test_vllm_missing_moe_line_is_telemetry_incomplete(self):
        text = "\n".join(
            line for line in load(MARLIN).splitlines() if "NvFp4 MoE backend" not in line
        )
        result = vllm_init.parse(text)
        assert isinstance(result, ExtractionFailure)
        assert "active_moe_backend" in result.missing_fields

    def test_vllm_substituted_backend_text_is_reported_verbatim(self):
        text = load(MARLIN).replace("Using 'MARLIN' NvFp4", "Using 'EMULATION' NvFp4")
        result = vllm_init.parse(text)
        assert isinstance(result, ExtractionResult)
        assert result.active_moe_backend == "EMULATION"

    def test_trtllm_missing_container_release_is_telemetry_incomplete(self):
        text = "\n".join(
            line for line in load(TRT_SERVED).splitlines() if "NVIDIA Release" not in line
        )
        result = trtllm_init.parse(text)
        assert isinstance(result, ExtractionFailure)
        assert "container_release" in result.missing_fields

    def test_sglang_missing_load_record_is_telemetry_incomplete(self):
        text = "\n".join(line for line in load(SGLANG).splitlines() if "Load weight end" not in line)
        result = sglang_init.parse(text)
        assert isinstance(result, ExtractionFailure)
        assert "quantization" in result.missing_fields


class TestPurity:
    @pytest.mark.parametrize("family,parse", list(PARSERS.items()))
    def test_parsers_never_raise_on_arbitrary_text(self, family, parse):
        for junk in ["", "   ", "\x00\x01", "a" * 10000, json.dumps({"a": 1})]:
            assert isinstance(parse(junk), (ExtractionResult, ExtractionFailure))

    @pytest.mark.parametrize("fixture", [MARLIN, B12X, NIGHTLY, DENSE, GEMMA_NGC, SGLANG, TRT_SERVED])
    def test_parsing_is_deterministic(self, fixture):
        parse = PARSERS[OWNER[fixture]]
        assert parse(load(fixture)) == parse(load(fixture))


class TestRequirementsAreExpectationRelative:
    """Requirements shrink with the expectation; extraction never does."""

    FAMILY_ONLY = EvidenceExpectation(expected_backend="vllm", expected_parser="none")

    def test_a_relaxed_expectation_does_not_stop_the_kernel_being_extracted(self):
        r = vllm_init.parse(load(MARLIN), self.FAMILY_ONLY)
        assert r.active_moe_backend == "MARLIN"
        assert r.tool_parser == "qwen3_coder"

    def test_a_relaxed_expectation_changes_nothing_on_a_complete_log(self):
        assert vllm_init.parse(load(B12X), self.FAMILY_ONLY) == vllm_init.parse(load(B12X))

    @pytest.mark.parametrize("fixture", [MARLIN, SGLANG])
    def test_a_mismatched_expectation_is_validitys_ruling_not_the_parsers(self, fixture):
        # Each fixture carries its own kernel/parser; the expectation naming a different
        # one is a substitution, which validity.py rules on — extraction still succeeds.
        parse = PARSERS[OWNER[fixture]]
        r = parse(load(fixture), EvidenceExpectation(expected_backend="marlin", expected_parser="hermes"))
        assert isinstance(r, ExtractionResult)

    def test_sglang_without_a_requested_parser_no_longer_demands_one(self):
        stripped = load(SGLANG).replace("tool_call_parser='qwen3_coder'", "tool_call_parser=None")
        assert isinstance(sglang_init.parse(stripped), ExtractionFailure)
        result = sglang_init.parse(stripped, EvidenceExpectation(expected_parser="none"))
        assert isinstance(result, ExtractionResult)
        assert result.tool_parser is None


class TestFixturesAreFrozen:
    """Guards the byte-exactness the WO fence depends on."""

    EXPECTED = {
        MARLIN: "8c9717deb14aeed7a1350a5a7e37ccec462f1d97f7b908af0dea124fa83b25c2",
        B12X: "483c60abbfb05f602a92f949ebd16928ffb99aa38d4bdde4ba31abcd672257cc",
        NIGHTLY: "cbe98a63c20961d430343690bcbbe4dcd3376206febd3af7ea12203444a03695",
        DENSE: "9d5bede6057b090676f5626162b0b61588788d52f8b4ac47eceeca23e1b2327d",
        GEMMA_NGC: "3ab9d57965435a6545265ae4eeed3df6b9da5ee43206d6b88aa9eb5becba196b",
        SGLANG: "cdf5831b5bcdb58404dd165d3bd1f51c5a5ea405a172090006d590d9f40a897c",
        TRT_FAILED: "0bc0fb233f49f41e56cd79bcd30bc10aed6da9f88c72c6679b376bf3971b330f",
        TRT_SERVED: "5806ca83d55152b26a0557d93c0c6cc957d930d93042b6ee525b63f36932ed05",
    }

    @pytest.mark.parametrize("name,digest", sorted(EXPECTED.items()))
    def test_fixture_bytes_are_unchanged(self, name, digest):
        import hashlib

        assert hashlib.sha256((FIXTURES / name).read_bytes()).hexdigest() == digest
