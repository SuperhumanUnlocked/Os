import json
from pathlib import Path

import pytest

from Gepetto.E3.gate.parsers import sglang_init, trtllm_init, vllm_init
from Gepetto.E3.gate.ports.runtime_evidence import (
    LEGITIMATELY_ABSENT,
    EVIDENCE_KIND_ARGS_ECHO,
    ExtractionFailure,
    ExtractionResult,
)

FIXTURES = Path(__file__).parent / "fixtures" / "prp_init_logs"

MARLIN = "vllm-26.06-marlin.log"
B12X = "vllm-26.06-b12x.log"
SGLANG = "sglang-26.06.log"
TRT_FAILED = "trtllm-rc21.log"
TRT_SERVED = "trtllm-rc21-served.log"

PARSERS = {"vllm": vllm_init.parse, "sglang": sglang_init.parse, "trtllm": trtllm_init.parse}
OWNER = {MARLIN: "vllm", B12X: "vllm", SGLANG: "sglang", TRT_FAILED: "trtllm", TRT_SERVED: "trtllm"}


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

    def test_quantization_is_absent_in_this_fixture(self):
        # The b12x capture carries no quant-detect record; absent is reported, never guessed.
        assert self.result().quantization is None

    def test_linear_backend_is_absent_in_this_fixture(self):
        assert self.result().active_linear_backend is None

    def test_fp4_compat_warning_absent(self):
        assert self.result().fp4_compat_warning is False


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

    def test_model_source_is_a_local_snapshot(self):
        r = self.result()
        assert "models--nvidia--Qwen3-32B-FP4" in r.model_reference
        assert r.model_revision == "16426c6eb87be9e27c14cc9fb318f9c7a5f8588c"

    def test_tool_parser_is_legitimately_absent(self):
        assert self.result().tool_parser == LEGITIMATELY_ABSENT

    def test_reasoning_parser_is_also_legitimately_absent(self):
        # Neither trtllm fixture carries any reasoning_parser record.
        assert self.result().reasoning_parser == LEGITIMATELY_ABSENT

    def test_parser_evidence_kind_states_the_absence(self):
        assert self.result().parser_evidence_kind == LEGITIMATELY_ABSENT

    def test_quantization_detected(self):
        assert self.result().quantization == "nvfp4"


class TestTrtllmFailedRun:
    def result(self):
        return trtllm_init.parse(load(TRT_FAILED))

    def test_dual_identity_cannot_be_satisfied(self):
        r = self.result()
        assert isinstance(r, ExtractionFailure)
        assert r.failure_class == "TELEMETRY_INCOMPLETE"

    def test_missing_fields_name_the_container_release(self):
        assert "container_release" in self.result().missing_fields

    def test_version_alone_is_not_enough(self):
        assert "1.3.0rc21" in load(TRT_FAILED)
        assert isinstance(self.result(), ExtractionFailure)


class TestBackendEvidenceKind:
    def test_vllm_using_line_is_a_registration_record(self):
        for fixture in (MARLIN, B12X):
            result = vllm_init.parse(load(fixture))
            assert result.backend_evidence_kind == "registration_confirmed"
            assert result.backend_evidence_provisional is False

    def test_sglang_default_announcement_is_a_registration_record(self):
        assert sglang_init.parse(load(SGLANG)).backend_evidence_kind == "registration_confirmed"

    def test_trtllm_backend_is_legitimately_absent_and_provisional(self):
        result = trtllm_init.parse(load(TRT_SERVED))
        assert result.backend_evidence_kind == LEGITIMATELY_ABSENT
        assert result.backend_evidence_provisional is True

    def test_parser_and_backend_axes_are_independent(self):
        result = vllm_init.parse(load(MARLIN))
        assert result.parser_evidence_kind == EVIDENCE_KIND_ARGS_ECHO
        assert result.backend_evidence_kind == "registration_confirmed"

    def test_both_axes_share_one_vocabulary(self):
        from Gepetto.E3.gate.ports.runtime_evidence import EVIDENCE_KINDS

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

    @pytest.mark.parametrize("fixture", [MARLIN, B12X, SGLANG, TRT_FAILED, TRT_SERVED])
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
        head = "\n".join(load(fixture).splitlines()[:4])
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

    @pytest.mark.parametrize("fixture", [MARLIN, B12X, SGLANG, TRT_SERVED])
    def test_parsing_is_deterministic(self, fixture):
        parse = PARSERS[OWNER[fixture]]
        assert parse(load(fixture)) == parse(load(fixture))


class TestFixturesAreFrozen:
    """Guards the byte-exactness the WO fence depends on."""

    EXPECTED = {
        MARLIN: "f3515bc5a6f853869fb5a0b93643f994c37a0eb9d9589c29fd31e83e45264f25",
        B12X: "efc151eb3e0926d1ac46957dadedacbba3eeb79cc2be54c6aafb63937407e49e",
        SGLANG: "17626d270f2162516c18528b080a9342e8cdce5bc6e206f25b7ebeb40b75a5a2",
        TRT_FAILED: "420fa301d1ae7cc0a667f6c1423fa240fb79d245f3769280499a10556a83cc63",
        TRT_SERVED: "cca1ca0e09f6b7ec0f52404b8091007cd5ce88dce969e9f1a5f9d0d33f53459a",
    }

    @pytest.mark.parametrize("name,digest", sorted(EXPECTED.items()))
    def test_fixture_bytes_are_unchanged(self, name, digest):
        import hashlib

        assert hashlib.sha256((FIXTURES / name).read_bytes()).hexdigest() == digest
