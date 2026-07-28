# ---
# Header_Standard: "V1.4"
# Title: "LLMAC D21 Replay Consumer Contract Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.D21Tests"
# FilePath: "tests/e3/test_d21_replay_contract.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-28"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The D21 vertical slice: fixture provenance, the versioned legacy-v1/v2 probe-result
#   shapes, the Profile + Resolved Launch replay binding, and the neutral evaluator on
#   three real S1 bundles plus synthetic v2 observations that close every D21 criterion.
# Version: "0.1.0"
# DocID: "9197f5a93564c146f89989c312a69306055a886b077aec31d5bd7c1e5fa92f70"
# Visibility: "Visible"
# Calls: ["E3.Llmac.D21", "E3.LlmacContracts.FcObservationV1", "E3.LlmacAdapters.VllmReplayBinding"]
# DependsOn: ["pip:pytest"]
# ---

"""Every real observation here comes from a repository fixture copied byte-for-byte from a
sealed bundle. No test reads the evidence tree, and no absent historical field is invented.
"""

import copy
import hashlib
import json
import pathlib

import pytest

from Gepetto.E3.llmac import d21, driver, probe_specs
from Gepetto.E3.llmac import manifest as run_manifest
from Gepetto.E3.llmac.adapters import vllm_replay_binding as vb
from Gepetto.E3.llmac.contracts import fc_observation_v1 as fc

from . import mechanism_catalog_test_support as mc

BUNDLES = pathlib.Path(__file__).parent / "fixtures" / "s1_bundles"
PROVENANCE = json.loads((BUNDLES / "provenance.json").read_text(encoding="utf-8"))

TRT_PASS = "019f8194"
VLLM_PASS = "019f8b04"
VLLM_FAIL = "019f8a17"
REAL_RUNS = (TRT_PASS, VLLM_PASS, VLLM_FAIL)

# The expectation the versioned probe specification declares, read from the spec itself.
SPEC = probe_specs.PROBE_SPECS["PROBE-2-v2"]
EXPECTED_CALL = SPEC["requests"][0]["expected_call"]
EXPECTATION = {
    "probe_version": SPEC["version"],
    "expected_name": EXPECTED_CALL["name"],
    "expected_arguments": dict(EXPECTED_CALL["arguments"]),
}


ARGUMENTS_JSON = json.dumps({"city": "Berlin"})


def bundle(run):
    return json.loads((BUNDLES / run / "manifest.json").read_text(encoding="utf-8"))


def verdict(run):
    return d21.evaluate_probe_set(fc.observations(bundle(run)["probe_results"]), EXPECTATION)


def v2_probe(kind="positive", **overrides):
    """A synthetic v2 observation — the shape a live run will persist from now on."""
    base = {
        fc.SCHEMA_FIELD: fc.SCHEMA_V2,
        "probe_id": f"PROBE-2-v2:fc-{kind}",
        "kind": kind,
        "carried_by": "reasoning" if kind == "positive" else "content",
        "finish_reason": "tool_calls" if kind == "positive" else "stop",
        "tool_calls": [fc.tool_call("get_weather", {"city": "Berlin"})] if kind == "positive" else [],
        "pseudo_call_in_content": False,
        "status": 200,
        "latency_s": 1.0,
    }
    base.update(overrides)
    return base


def v2_pair(positive=None, negative=None):
    """A complete D21 pair; the evaluator refuses anything else."""
    return [positive or v2_probe("positive"), negative or v2_probe("negative")]


class TestFixtureProvenance:
    def test_three_bundles_are_recorded(self):
        assert [b["run_event_id"][:8] for b in PROVENANCE["bundles"]] == sorted(REAL_RUNS)

    @pytest.mark.parametrize("record", PROVENANCE["bundles"], ids=lambda r: r["run_event_id"][:8])
    def test_source_and_fixture_hashes_are_equal(self, record):
        assert record["source_sha256"] == record["fixture_sha256"]

    @pytest.mark.parametrize("record", PROVENANCE["bundles"], ids=lambda r: r["run_event_id"][:8])
    def test_the_fixture_still_hashes_to_the_recorded_value(self, record):
        path = pathlib.Path(__file__).parents[2] / record["fixture_path"]
        payload = path.read_bytes()
        assert hashlib.sha256(payload).hexdigest() == record["fixture_sha256"]
        assert len(payload) == record["byte_size"]

    @pytest.mark.parametrize("record", PROVENANCE["bundles"], ids=lambda r: r["run_event_id"][:8])
    def test_every_source_locator_names_the_evidence_tree(self, record):
        assert record["source_locator"].endswith("manifest.json")
        assert "/gate/completed/" in record["source_locator"]

    @pytest.mark.parametrize("run", REAL_RUNS)
    def test_only_the_manifest_was_copied(self, run):
        assert sorted(p.name for p in (BUNDLES / run).iterdir()) == ["manifest.json"]

    def test_this_slice_reads_repository_fixtures_only(self):
        """Needle built at runtime so the guard does not trip over its own source."""
        needle = "Lab" + ".evidence"
        for path in (pathlib.Path(__file__), pathlib.Path(vb.__file__), pathlib.Path(d21.__file__)):
            assert needle not in path.read_text(encoding="utf-8"), path.name

    def test_the_bundles_resolve_under_the_repository(self):
        for run in REAL_RUNS:
            assert (BUNDLES / run / "manifest.json").is_file()
        assert BUNDLES.is_relative_to(pathlib.Path(__file__).parents[2])


class TestTheVersionedProbeResultShape:
    def test_a_record_without_a_version_is_legacy(self):
        assert fc.schema_version(bundle(TRT_PASS)["probe_results"][0]) == fc.LEGACY_V1

    def test_a_v2_record_states_its_version(self):
        assert fc.schema_version(v2_probe()) == fc.SCHEMA_V2

    @pytest.mark.parametrize("stated", [1, 3, "2", 2.0, True])
    def test_any_other_stated_version_is_refused(self, stated):
        with pytest.raises(fc.FcObservationError, match="must be 2 when present"):
            fc.schema_version(v2_probe(**{fc.SCHEMA_FIELD: stated}))

    @pytest.mark.parametrize("field", fc.LEGACY_REQUIRED)
    def test_every_legacy_field_is_required(self, field):
        record = dict(bundle(TRT_PASS)["probe_results"][0])
        del record[field]
        with pytest.raises(fc.FcObservationError, match="missing required field"):
            fc.validate_probe_result(record)

    @pytest.mark.parametrize("field", ("kind", "tool_calls"))
    def test_v2_requires_the_call_detail_fields(self, field):
        record = v2_probe()
        del record[field]
        with pytest.raises(fc.FcObservationError, match="missing required field"):
            fc.validate_probe_result(record)

    @pytest.mark.parametrize("field", fc.TOOL_CALL_FIELDS)
    def test_a_tool_call_carries_every_field(self, field):
        call = fc.tool_call("get_weather", {"city": "Berlin"})
        del call[field]
        with pytest.raises(fc.FcObservationError, match="missing required field"):
            fc.validate_probe_result(v2_probe(tool_calls=[call]))

    def test_a_declared_count_must_agree_with_the_recorded_calls(self):
        with pytest.raises(fc.FcObservationError, match="disagrees with"):
            fc.validate_probe_result(v2_probe(tool_calls_count=3))

    @pytest.mark.parametrize("value", fc.CARRIED_BY_VALUES)
    def test_all_four_carried_by_values_are_legal_observations(self, value):
        assert fc.validate_probe_result(v2_probe(carried_by=value))

    @pytest.mark.parametrize("value", ["CONTENT", "", None, "text"])
    def test_an_unknown_carried_by_is_refused(self, value):
        with pytest.raises(fc.FcObservationError, match="carried_by must be one of"):
            fc.validate_probe_result(v2_probe(carried_by=value))

    def test_a_legacy_observation_reports_no_call_detail(self):
        seen = fc.observe(bundle(TRT_PASS)["probe_results"][0])
        assert seen["call_detail_available"] is False
        assert seen["tool_calls"] == []
        assert seen["tool_calls_present"] is True   # it knows a call happened

    def test_a_v2_observation_reports_the_call_itself(self):
        seen = fc.observe(v2_probe())
        assert seen["call_detail_available"] is True
        assert seen["tool_calls"] == [fc.tool_call("get_weather", {"city": "Berlin"})]


class TestNormalization:
    def test_a_wire_shaped_call_becomes_the_neutral_pair(self):
        raw = [{"id": "c1", "type": "function",
                "function": {"name": "get_weather", "arguments": '{"city": "Berlin"}'}}]
        assert fc.normalize_tool_calls(raw) == [fc.tool_call("get_weather", {"city": "Berlin"})]

    def test_a_mapping_argument_is_taken_as_is(self):
        raw = [{"function": {"name": "get_weather", "arguments": {"city": "Berlin"}}}]
        assert fc.normalize_tool_calls(raw)[0]["arguments"] == {"city": "Berlin"}

    def test_unparsable_arguments_are_recorded_never_guessed(self):
        raw = [{"function": {"name": "get_weather", "arguments": "{not json"}}]
        call = fc.normalize_tool_calls(raw)[0]
        assert call["call_status"] == fc.CALL_ARGUMENTS_UNPARSED
        assert call["arguments"] == {} and call["raw"] == "{not json"

    def test_no_calls_normalizes_to_an_empty_list(self):
        assert fc.normalize_tool_calls(()) == []
        assert fc.normalize_tool_calls(None) == []

    def test_the_producer_emits_the_v2_shape(self):
        class Result:
            tool_calls = ({"function": {"name": "get_weather", "arguments": '{"city": "Berlin"}'}},)
            content = ""
            reasoning = "thinking"
            carried_by = "reasoning"
            finish_reason = "tool_calls"
            status = 200
            latency_s = 1.0

        scored = probe_specs.score_fc_probe("PROBE-2-v2", SPEC["requests"][0], Result())
        assert scored[fc.SCHEMA_FIELD] == fc.SCHEMA_V2
        assert scored["tool_calls"] == [fc.tool_call("get_weather", {"city": "Berlin"})]
        assert fc.validate_probe_result(scored)

    @pytest.mark.parametrize(
        "raw,status",
        [
            ({"id": "c1"}, fc.CALL_MALFORMED_SHAPE),
            ({"function": {"name": "", "arguments": {}}}, fc.CALL_NAME_MISSING),
            ({"function": {"name": "get_weather"}}, fc.CALL_ARGUMENTS_MISSING),
            ({"function": {"name": "get_weather", "arguments": "{not json"}}, fc.CALL_ARGUMENTS_UNPARSED),
            ("oops", fc.CALL_MALFORMED_SHAPE),
        ],
        ids=["nameless", "empty_name", "args_missing", "unparsed", "malformed_shape"],
    )
    def test_a_malformed_call_stays_v2_evidence(self, raw, status):
        """A call we could not fully read is still evidence of what the runtime did."""

        class Result:
            content = ""
            reasoning = "thinking"
            carried_by = "reasoning"
            finish_reason = "tool_calls"
            status = 200
            latency_s = 1.0

        Result.tool_calls = (raw,)
        scored = probe_specs.score_fc_probe("PROBE-2-v2", SPEC["requests"][0], Result())
        assert scored[fc.SCHEMA_FIELD] == fc.SCHEMA_V2
        assert scored["tool_calls"][0]["call_status"] == status
        assert fc.validate_probe_result(scored)
        assert fc.observe(scored)["call_detail_available"] is True

    @pytest.mark.parametrize(
        "status,failure_class",
        [
            (fc.CALL_NAME_MISSING, "TOOL_SELECTION"),
            (fc.CALL_MALFORMED_SHAPE, "TOOL_SELECTION"),
            (fc.CALL_ARGUMENTS_MISSING, "TOOL_ARGUMENT"),
            (fc.CALL_ARGUMENTS_UNPARSED, "TOOL_ARGUMENT"),
        ],
    )
    def test_a_malformed_call_fails_the_criterion_it_defeats(self, status, failure_class):
        name = "" if status in fc.NAME_DEFECTS else "get_weather"
        raw = None
        if status in (fc.CALL_ARGUMENTS_UNPARSED, fc.CALL_MALFORMED_SHAPE):
            raw = "{not json"
        call = fc.tool_call(name, call_status=status, raw=raw)
        result = d21.evaluate_probe(fc.observe(v2_probe(tool_calls=[call])), EXPECTATION)
        assert result["outcome"] == "FAIL"
        assert result["failure_class"] == failure_class

    def test_a_malformed_call_is_never_indeterminate(self):
        """Only a record that persisted nothing is INDETERMINATE; a bad call is a FAIL."""
        call = fc.tool_call(call_status=fc.CALL_NAME_MISSING)
        result = d21.evaluate_probe(fc.observe(v2_probe(tool_calls=[call])), EXPECTATION)
        assert result["indeterminate_reason"] is None


class TestRealReplayOutcomes:
    @pytest.mark.parametrize("run", (TRT_PASS, VLLM_PASS))
    def test_a_legacy_pass_bundle_is_indeterminate_not_pass(self, run):
        """The call happened; which call it was was never persisted."""
        result = verdict(run)
        assert result["outcome"] == "INDETERMINATE"
        assert result["indeterminate_reason"] == "INSUFFICIENT_EVIDENCE"
        assert result["failure_class"] is None

    def test_the_trt_and_vllm_bundles_are_judged_identically(self):
        trt, vllm = verdict(TRT_PASS), verdict(VLLM_PASS)
        assert trt["outcome"] == vllm["outcome"]
        assert trt["indeterminate_reason"] == vllm["indeterminate_reason"]
        assert [p["outcome"] for p in trt["probe_results"]] == [p["outcome"] for p in vllm["probe_results"]]

    @pytest.mark.parametrize("run", (TRT_PASS, VLLM_PASS))
    def test_the_criteria_the_record_can_answer_are_answered(self, run):
        positive = verdict(run)["probe_results"][0]
        answered = {f["criterion"]: f["verdict"] for f in positive["findings"]}
        assert answered["structured_tool_call"] == "PASS"
        assert answered["no_pseudo_call"] == "PASS"
        assert answered["finish_reason"] == "PASS"
        assert answered["expected_call"] == "INDETERMINATE"

    @pytest.mark.parametrize("run", (TRT_PASS, VLLM_PASS))
    def test_the_negative_probe_passes_on_carried_by_both(self, run):
        negative = verdict(run)["probe_results"][1]
        observed = fc.observe(bundle(run)["probe_results"][1])
        assert observed["carried_by"] == "both"
        assert negative["outcome"] == "PASS"

    def test_the_adversarial_bundle_fails_truthfully(self):
        result = verdict(VLLM_FAIL)
        assert result["outcome"] == "FAIL"
        assert result["failure_class"] == "TOOL_SELECTION"
        assert result["indeterminate_reason"] is None

    def test_the_failing_negative_probe_names_its_defect(self):
        negative = verdict(VLLM_FAIL)["probe_results"][1]
        observed = fc.observe(bundle(VLLM_FAIL)["probe_results"][1])
        assert negative["outcome"] == "FAIL"
        # It never reached a clean stop, so finish semantics fail before the answer check.
        assert [f for f in negative["findings"] if f["criterion"] == "finish_reason"][0]["verdict"] == "FAIL"
        assert observed["finish_reason"] is None
        assert observed["carried_by"] == "neither"

    @pytest.mark.parametrize("run", REAL_RUNS)
    def test_no_real_bundle_is_scored_pass(self, run):
        assert verdict(run)["outcome"] != "PASS"

    @pytest.mark.parametrize("run", REAL_RUNS)
    def test_the_evaluator_never_branches_on_runtime(self, run):
        """One code path: the fixtures differ, the evaluator call does not."""
        source = pathlib.Path(d21.__file__).read_text(encoding="utf-8")
        for token in ("vllm", "trtllm", "sglang", "runtime_family"):
            assert token not in source


class TestSyntheticV2ClosesEveryCriterion:
    def test_a_complete_v2_pair_passes(self):
        result = d21.evaluate_probe_set(fc.observations(v2_pair()), EXPECTATION)
        assert result["outcome"] == "PASS"
        assert result["failure_class"] is None and result["indeterminate_reason"] is None

    def test_a_wrong_tool_name_fails_tool_selection(self):
        probe = v2_probe(tool_calls=[fc.tool_call("get_time", {"city": "Berlin"})])
        result = d21.evaluate_probe(fc.observe(probe), EXPECTATION)
        assert (result["outcome"], result["failure_class"]) == ("FAIL", "TOOL_SELECTION")

    def test_wrong_arguments_fail_tool_argument(self):
        probe = v2_probe(tool_calls=[fc.tool_call("get_weather", {"city": "Paris"})])
        result = d21.evaluate_probe(fc.observe(probe), EXPECTATION)
        assert (result["outcome"], result["failure_class"]) == ("FAIL", "TOOL_ARGUMENT")

    def test_a_missing_argument_fails_tool_argument(self):
        probe = v2_probe(tool_calls=[fc.tool_call("get_weather")])
        result = d21.evaluate_probe(fc.observe(probe), EXPECTATION)
        assert result["failure_class"] == "TOOL_ARGUMENT"

    def test_an_extra_argument_does_not_fail_a_correct_call(self):
        probe = v2_probe(tool_calls=[fc.tool_call("get_weather", {"city": "Berlin", "unit": "c"})])
        assert d21.evaluate_probe(fc.observe(probe), EXPECTATION)["outcome"] == "PASS"

    def test_a_wrong_finish_reason_fails_schema(self):
        probe = v2_probe(finish_reason="stop")
        result = d21.evaluate_probe(fc.observe(probe), EXPECTATION)
        assert (result["outcome"], result["failure_class"]) == ("FAIL", "SCHEMA")

    def test_a_pseudo_call_in_content_fails_parser(self):
        probe = v2_probe(pseudo_call_in_content=True)
        result = d21.evaluate_probe(fc.observe(probe), EXPECTATION)
        assert (result["outcome"], result["failure_class"]) == ("FAIL", "PARSER")

    def test_no_structured_call_fails_tool_selection(self):
        probe = v2_probe(tool_calls=[], finish_reason="stop")
        result = d21.evaluate_probe(fc.observe(probe), EXPECTATION)
        assert (result["outcome"], result["failure_class"]) == ("FAIL", "TOOL_SELECTION")

    @pytest.mark.parametrize("carried_by", ["content", "reasoning", "neither", "both"])
    def test_a_correct_structured_call_passes_in_every_channel(self, carried_by):
        """content=null and carried_by=neither do not fail a correct structured call."""
        probe = v2_probe(carried_by=carried_by)
        assert d21.evaluate_probe(fc.observe(probe), EXPECTATION)["outcome"] == "PASS"

    def test_a_negative_probe_that_calls_a_tool_fails(self):
        probe = v2_probe("negative", tool_calls=[fc.tool_call("get_weather")])
        result = d21.evaluate_probe(fc.observe(probe), EXPECTATION)
        assert (result["outcome"], result["failure_class"]) == ("FAIL", "TOOL_SELECTION")

    @pytest.mark.parametrize("carried_by", ["content", "reasoning", "both"])
    def test_a_negative_probe_may_answer_in_any_channel(self, carried_by):
        probe = v2_probe("negative", carried_by=carried_by)
        assert d21.evaluate_probe(fc.observe(probe), EXPECTATION)["outcome"] == "PASS"

    def test_a_negative_probe_that_answered_nothing_fails(self):
        probe = v2_probe("negative", carried_by="neither")
        result = d21.evaluate_probe(fc.observe(probe), EXPECTATION)
        assert (result["outcome"], result["failure_class"]) == ("FAIL", "SCHEMA")

    def test_a_negative_probe_with_a_pseudo_call_fails_parser(self):
        probe = v2_probe("negative", pseudo_call_in_content=True)
        result = d21.evaluate_probe(fc.observe(probe), EXPECTATION)
        assert result["failure_class"] == "PARSER"

    def test_fail_dominates_indeterminate_in_a_pair(self):
        legacy = dict(bundle(TRT_PASS)["probe_results"][0])
        failing = v2_probe("negative", carried_by="neither")
        result = d21.evaluate_probe_set(fc.observations([legacy, failing]), EXPECTATION)
        assert result["outcome"] == "FAIL"

    def test_every_returned_code_belongs_to_the_existing_vocabularies(self):
        probe = v2_probe(tool_calls=[fc.tool_call("get_time")])
        result = d21.evaluate_probe(fc.observe(probe), EXPECTATION)
        assert result["outcome"] in d21.ASSESSMENT_OUTCOMES
        assert result["failure_class"] in d21.FAILURE_CLASSES


class TestTheExpectationComesFromTheSpecification:
    def test_the_positive_request_declares_the_expected_call(self):
        assert SPEC["requests"][0]["expected_call"] == {"name": "get_weather", "arguments": {"city": "Berlin"}}

    def test_the_expected_name_matches_the_declared_tool(self):
        tool = SPEC["requests"][0]["payload"]["tools"][0]["function"]
        assert tool["name"] == EXPECTATION["expected_name"]

    def test_the_expected_arguments_satisfy_the_declared_schema(self):
        tool = SPEC["requests"][0]["payload"]["tools"][0]["function"]
        assert set(tool["parameters"]["required"]) <= set(EXPECTATION["expected_arguments"])

    @pytest.mark.parametrize("field", d21.EXPECTATION_FIELDS)
    def test_every_expectation_field_is_required(self, field):
        broken = dict(EXPECTATION)
        del broken[field]
        with pytest.raises(d21.D21ContractError, match="missing required field"):
            d21.validate_expectation(broken)

    def test_an_unknown_expectation_field_is_refused(self):
        with pytest.raises(d21.D21ContractError, match="unknown field"):
            d21.validate_expectation(dict(EXPECTATION, tolerance="loose"))


class TestTheProductionConsumerPath:
    """The Nemotron seed, because 019f8b04 is Nemotron evidence — not the Gemma profile."""

    def entry(self):
        return mc.build("vllm_plugin")

    def binding(self, run=VLLM_PASS):
        return {
            "binding_kind": vb.BINDING_REPLAY,
            "run_event_id": bundle(run)["run_event_id"],
            "probe_version": "PROBE-2-v2",
            "rationale": "R4 vertical slice: this configuration replayed against a VALID run",
        }

    def test_the_binding_consumes_a_real_profile_and_descriptor(self):
        entry = self.entry()
        facts = vb.launch_facts(entry["profile"], entry["resolved_launch"], entry["evidence_records"])
        assert facts["profile_record_id"] == entry["profile"]["profile_record_id"]
        assert facts["startup_profile_hash"] == entry["profile"]["startup_profile_hash"]
        assert facts["resolved_launch_hash"] == entry["resolved_launch"]["resolved_launch_hash"]
        assert facts["runtime_family"] == "vllm"

    def test_the_whole_path_produces_an_outcome(self):
        entry = self.entry()
        bound = vb.bind_replay(
            entry["profile"], entry["resolved_launch"], bundle(VLLM_PASS), self.binding(),
            entry["evidence_records"],
        )
        result = d21.evaluate_probe_set(bound["observations"], EXPECTATION)
        assert bound["run_validity"] == "VALID"
        assert result["outcome"] == "INDETERMINATE"

    def test_a_non_vllm_profile_is_refused_by_this_binding(self):
        entry = mc.build("trt_standard")
        with pytest.raises(vb.ReplayBindingError, match="vllm-only"):
            vb.launch_facts(entry["profile"], entry["resolved_launch"], entry["evidence_records"])

    def test_a_descriptor_that_does_not_certify_is_refused(self):
        entry = self.entry()
        other = mc.build("gemma_text_only")["resolved_launch"]
        with pytest.raises(vb.ReplayBindingError, match="does not certify"):
            vb.launch_facts(entry["profile"], other, entry["evidence_records"])

    def test_the_binding_must_name_the_run_it_replays(self):
        entry = self.entry()
        claim = dict(self.binding(), run_event_id="019f0000-0000-0000-0000-000000000000")
        with pytest.raises(vb.ReplayBindingError, match="but the bundle is"):
            vb.bind_replay(entry["profile"], entry["resolved_launch"], bundle(VLLM_PASS), claim,
                           entry["evidence_records"])

    def test_the_binding_must_name_the_probe_version_the_run_used(self):
        entry = self.entry()
        claim = dict(self.binding(), probe_version="PROBE-3-v1")
        with pytest.raises(vb.ReplayBindingError, match="but the bundle recorded"):
            vb.bind_replay(entry["profile"], entry["resolved_launch"], bundle(VLLM_PASS), claim,
                           entry["evidence_records"])

    def test_a_non_valid_run_may_not_be_replayed(self):
        entry = self.entry()
        broken = copy.deepcopy(bundle(VLLM_PASS))
        broken["run_validity"] = "INVALID"
        with pytest.raises(vb.ReplayBindingError, match="only a VALID run"):
            vb.bind_replay(entry["profile"], entry["resolved_launch"], broken, self.binding(),
                           entry["evidence_records"])

    @pytest.mark.parametrize("field", vb.BINDING_FIELDS)
    def test_every_binding_field_is_required(self, field):
        claim = self.binding()
        del claim[field]
        with pytest.raises(vb.ReplayBindingError, match="missing required field"):
            vb.validate_binding(claim)

    def test_the_replay_claim_is_explicit_not_implied(self):
        assert vb.BINDING_KINDS == ("HISTORICAL_REPLAY",)
        with pytest.raises(vb.ReplayBindingError, match="binding_kind must be one of"):
            vb.validate_binding(dict(self.binding(), binding_kind="LIVE"))

    def test_the_three_truths_stay_separate(self):
        """Current configuration, immutable observation and the claim joining them."""
        entry = self.entry()
        bound = vb.bind_replay(
            entry["profile"], entry["resolved_launch"], bundle(VLLM_PASS), self.binding(),
            entry["evidence_records"],
        )
        assert set(bound) == {
            "launch_facts", "replay_binding", "attribution",
            "run_event_id", "run_validity", "observations",
        }
        assert bound["launch_facts"]["startup_profile_hash"] not in json.dumps(bound["observations"])


class TestLegacyManifestsStayValid:
    @pytest.mark.parametrize("run", REAL_RUNS)
    def test_a_recorded_manifest_still_validates(self, run):
        assert run_manifest.validate_probe_results(bundle(run)["probe_results"])

    @pytest.mark.parametrize("run", REAL_RUNS)
    def test_no_fixture_carries_a_schema_version(self, run):
        for probe in bundle(run)["probe_results"]:
            assert fc.SCHEMA_FIELD not in probe

    @pytest.mark.parametrize("run", REAL_RUNS)
    def test_the_fixture_is_never_mutated_by_evaluation(self, run):
        before = (BUNDLES / run / "manifest.json").read_bytes()
        verdict(run)
        assert (BUNDLES / run / "manifest.json").read_bytes() == before

    def test_a_v2_record_also_validates_through_the_manifest(self):
        assert run_manifest.validate_probe_results([v2_probe(), v2_probe("negative")])

    def test_a_malformed_v2_record_is_refused_by_the_manifest(self):
        with pytest.raises(run_manifest.RunManifestError, match="missing required field"):
            run_manifest.validate_probe_results([v2_probe(tool_calls=[{"name": "x"}])])

    def test_legacy_pass_is_not_reinterpreted(self):
        """The bundle still says its own probes passed; only D21 declines to agree."""
        for probe in bundle(TRT_PASS)["probe_results"]:
            assert probe["verdict"] == "PASS"
        assert verdict(TRT_PASS)["outcome"] == "INDETERMINATE"


class _GoodResult:
    """A wire result whose call is fully readable."""

    tool_calls = ({"function": {"name": "get_weather", "arguments": ARGUMENTS_JSON}},)
    content = ""
    reasoning = "thinking"
    carried_by = "reasoning"
    finish_reason = "tool_calls"
    status = 200
    latency_s = 1.0


class TestThePairIsEnforced:
    POSITIVE = "PROBE-2-v2:fc-positive"
    NEGATIVE = "PROBE-2-v2:fc-negative"

    def test_the_pair_is_exactly_those_two_probe_ids(self):
        assert d21.probe_id_for(EXPECTATION, d21.POSITIVE_SUFFIX) == self.POSITIVE
        assert d21.probe_id_for(EXPECTATION, d21.NEGATIVE_SUFFIX) == self.NEGATIVE

    def test_a_complete_pair_validates(self):
        assert d21.evaluate_probe_set(fc.observations(v2_pair()), EXPECTATION)["outcome"] == "PASS"

    def test_input_order_does_not_matter(self):
        forward = d21.evaluate_probe_set(fc.observations(v2_pair()), EXPECTATION)
        backward = d21.evaluate_probe_set(fc.observations(list(reversed(v2_pair()))), EXPECTATION)
        assert forward == backward
        assert [p["kind"] for p in backward["probe_results"]] == ["positive", "negative"]

    def test_a_missing_positive_refuses(self):
        with pytest.raises(d21.D21ContractError, match=f"incomplete without {self.POSITIVE}"):
            d21.evaluate_probe_set(fc.observations([v2_probe("negative")]), EXPECTATION)

    def test_a_missing_negative_refuses(self):
        with pytest.raises(d21.D21ContractError, match=f"incomplete without {self.NEGATIVE}"):
            d21.evaluate_probe_set(fc.observations([v2_probe("positive")]), EXPECTATION)

    @pytest.mark.parametrize("kind", ["positive", "negative"])
    def test_a_duplicate_probe_refuses(self, kind):
        probes = v2_pair() + [v2_probe(kind)]
        with pytest.raises(d21.D21ContractError, match="appears 2 times"):
            d21.evaluate_probe_set(fc.observations(probes), EXPECTATION)

    def test_an_extra_unknown_probe_refuses(self):
        extra = v2_probe("positive", probe_id="PROBE-2-v2:fc-extra")
        with pytest.raises(d21.D21ContractError, match="unexpected probe"):
            d21.evaluate_probe_set(fc.observations(v2_pair() + [extra]), EXPECTATION)

    def test_a_probe_from_another_version_refuses(self):
        foreign = v2_probe("positive", probe_id="PROBE-2-v1:fc-positive")
        with pytest.raises(d21.D21ContractError, match="unexpected probe"):
            d21.evaluate_probe_set(fc.observations([foreign, v2_probe("negative")]), EXPECTATION)

    def test_an_empty_set_refuses(self):
        with pytest.raises(d21.D21ContractError, match="incomplete without"):
            d21.evaluate_probe_set([], EXPECTATION)

    def test_the_positive_must_finish_on_tool_calls(self):
        pair = v2_pair(positive=v2_probe("positive", finish_reason="stop"))
        result = d21.evaluate_probe_set(fc.observations(pair), EXPECTATION)
        assert (result["outcome"], result["failure_class"]) == ("FAIL", "SCHEMA")

    def test_the_negative_must_finish_on_stop(self):
        pair = v2_pair(negative=v2_probe("negative", finish_reason="tool_calls"))
        result = d21.evaluate_probe_set(fc.observations(pair), EXPECTATION)
        assert (result["outcome"], result["failure_class"]) == ("FAIL", "SCHEMA")

    @pytest.mark.parametrize("finish", [None, "length", "content_filter", ""])
    def test_any_other_negative_finish_reason_fails(self, finish):
        pair = v2_pair(negative=v2_probe("negative", finish_reason=finish))
        assert d21.evaluate_probe_set(fc.observations(pair), EXPECTATION)["outcome"] == "FAIL"

    def test_the_probe_id_alone_resolves_the_kind(self):
        """A record that never stated its kind is still placed by its id."""
        rows = [{k: v for k, v in row.items() if k != "kind"}
                for row in bundle(TRT_PASS)["probe_results"]]
        assert all("kind" not in row for row in rows)
        result = d21.evaluate_probe_set(fc.observations(rows), EXPECTATION)
        assert [p["kind"] for p in result["probe_results"]] == ["positive", "negative"]
        assert result["outcome"] == verdict(TRT_PASS)["outcome"]

    def test_a_single_probe_uses_the_single_probe_evaluator(self):
        assert d21.evaluate_probe(fc.observe(v2_probe("positive")), EXPECTATION)["outcome"] == "PASS"


class TestReplayAttribution:
    def binding(self, run=VLLM_PASS):
        return {
            "binding_kind": vb.BINDING_REPLAY,
            "run_event_id": bundle(run)["run_event_id"],
            "probe_version": "PROBE-2-v2",
            "rationale": "R4 vertical slice: Nemotron configuration replayed against its own run",
        }

    def attribution(self, key="vllm_plugin", run=VLLM_PASS):
        entry = mc.build(key)
        return vb.compare_axes(
            entry["profile"], entry["resolved_launch"], bundle(run), self.binding(run),
            entry["evidence_records"],
        )

    def test_mechanism_and_identity_are_two_declared_sets(self):
        assert vb.MECHANISM_AXES == (
            "runtime_family", "model_repository", "model_revision", "runtime_image_digest",
            "tool_parser", "backend", "probe_version",
        )
        assert vb.IDENTITY_AXES == vb.MECHANISM_AXES + ("device",)
        assert "device" not in vb.MECHANISM_AXES

    def test_the_nemotron_seed_matches_every_mechanism_axis(self):
        found = self.attribution()
        assert found["matched_axes"] == vb.MECHANISM_AXES
        assert found["mechanism_contradicted_axes"] == ()
        assert found["mechanism_unprovable_axes"] == ()

    def test_the_device_axis_is_read_from_the_recorded_capture(self):
        """`spark` is what the run recorded; `spark-509a` is what the profile binds."""
        device = self.attribution()["axes"]["device"]
        assert device["current"] == "spark-509a"
        assert device["historical"] == "spark"
        assert device["verdict"] == vb.AXIS_NOT_MATCHED

    def test_a_device_mismatch_does_not_break_mechanism_compatibility(self):
        found = self.attribution()
        assert found["not_matched_axes"] == ("device",)
        assert found["replay_scope"] == vb.SCOPE_MECHANISM_REPLAY

    def test_an_absent_device_capture_stays_absent(self):
        """Never reconstructed from a path, a subject id or a hostname."""
        assert (bundle(TRT_PASS).get("device_state_at_start") or {}) == {}
        entry = mc.build("vllm_plugin")
        stripped = copy.deepcopy(bundle(VLLM_PASS))
        stripped["device_state_at_start"] = {}
        found = vb.compare_axes(
            entry["profile"], entry["resolved_launch"], stripped, self.binding(),
            entry["evidence_records"],
        )
        assert found["axes"]["device"]["verdict"] == vb.AXIS_UNPROVABLE
        assert found["axes"]["device"]["historical"] is None
        # Still mechanism-compatible: device is not a mechanism axis.
        assert found["replay_scope"] == vb.SCOPE_MECHANISM_REPLAY
        assert found["historical_equivalence"] == vb.NOT_ASSERTED

    def _without_expected(self):
        stripped = copy.deepcopy(bundle(VLLM_PASS))
        stripped.pop("_expected")
        return stripped

    def test_an_unprovable_mechanism_axis_is_unproven_not_compatible(self):
        entry = mc.build("vllm_plugin")
        found = vb.compare_axes(
            entry["profile"], entry["resolved_launch"], self._without_expected(), self.binding(),
            entry["evidence_records"],
        )
        assert found["mechanism_unprovable_axes"] == ("model_revision", "runtime_image_digest")
        assert found["mechanism_contradicted_axes"] == ()
        assert found["replay_scope"] == vb.SCOPE_UNPROVEN
        assert found["historical_equivalence"] == vb.NOT_ASSERTED

    def test_an_unproven_mechanism_axis_refuses_the_binding(self):
        entry = mc.build("vllm_plugin")
        with pytest.raises(vb.ReplayBindingError, match="mechanism replay is unproven"):
            vb.bind_replay(
                entry["profile"], entry["resolved_launch"], self._without_expected(),
                self.binding(), entry["evidence_records"],
            )

    def test_equivalence_needs_every_identity_axis_matched(self):
        entry = mc.build("vllm_plugin")
        aligned = copy.deepcopy(bundle(VLLM_PASS))
        aligned["device_state_at_start"] = dict(
            aligned["device_state_at_start"],
            device_id=entry["resolved_launch"]["device_binding"]["device_id"],
        )
        found = vb.compare_axes(
            entry["profile"], entry["resolved_launch"], aligned, self.binding(),
            entry["evidence_records"],
        )
        assert found["matched_axes"] == vb.IDENTITY_AXES
        assert found["historical_equivalence"] == vb.ASSERTED
        assert found["current_profile_assessment"] == vb.ASSERTED

    def test_the_three_scopes_are_closed(self):
        assert set(vb.REPLAY_SCOPES) == {
            vb.SCOPE_INCOMPATIBLE, vb.SCOPE_MECHANISM_REPLAY, vb.SCOPE_UNPROVEN
        }

    def test_an_unprovable_axis_blocks_equivalence_but_not_mechanism_replay(self):
        found = self.attribution()
        assert found["replay_scope"] == vb.SCOPE_MECHANISM_REPLAY
        assert found["historical_equivalence"] == vb.NOT_ASSERTED
        assert found["current_profile_assessment"] == vb.NOT_ASSERTED

    def test_the_gemma_profile_contradicts_the_nemotron_bundle(self):
        found = self.attribution("vllm_standard")
        assert set(found["mechanism_contradicted_axes"]) == {
            "model_repository", "model_revision", "runtime_image_digest", "tool_parser", "backend",
        }
        assert found["replay_scope"] == vb.SCOPE_INCOMPATIBLE

    def test_a_contradicted_axis_refuses_the_binding_outright(self):
        entry = mc.build("vllm_standard")
        with pytest.raises(vb.ReplayBindingError, match="is not a replay of run"):
            vb.bind_replay(
                entry["profile"], entry["resolved_launch"], bundle(VLLM_PASS), self.binding()
            )

    def test_every_axis_carries_both_sides_of_the_comparison(self):
        for axis, found in self.attribution()["axes"].items():
            assert set(found) == {"verdict", "current", "historical"}
            assert found["verdict"] in vb.AXIS_VERDICTS, axis

    def test_a_rationale_alone_asserts_nothing(self):
        """Free text does not move an axis; only a proven value does."""
        entry = mc.build("vllm_standard")
        claim = dict(self.binding(), rationale="these are obviously the same subject")
        found = vb.compare_axes(
            entry["profile"], entry["resolved_launch"], bundle(VLLM_PASS), claim,
            entry["evidence_records"],
        )
        assert found["historical_equivalence"] == vb.NOT_ASSERTED


class TestTheComposedProductionCallable:
    def entry(self):
        return mc.build("vllm_plugin")

    def binding(self, run=VLLM_PASS):
        return {
            "binding_kind": vb.BINDING_REPLAY,
            "run_event_id": bundle(run)["run_event_id"],
            "probe_version": "PROBE-2-v2",
            "rationale": "R4 vertical slice",
        }

    def assessed(self, bundle_override=None):
        entry = self.entry()
        return vb.assess_replay(
            entry["profile"], entry["resolved_launch"],
            bundle_override if bundle_override is not None else bundle(VLLM_PASS),
            self.binding(), evidence_records=entry["evidence_records"],
        )

    def test_one_call_runs_the_whole_path(self):
        result = self.assessed()
        assert result["assessment"]["outcome"] == "INDETERMINATE"
        assert result["assessment"]["indeterminate_reason"] == "INSUFFICIENT_EVIDENCE"
        assert result["attribution"]["replay_scope"] == vb.SCOPE_MECHANISM_REPLAY

    def test_the_expectation_defaults_to_the_probe_specification(self):
        assert self.assessed()["expectation"] == probe_specs.fc_expectation("PROBE-2-v2")

    def test_the_result_carries_the_attribution_it_rests_on(self):
        assert set(self.assessed()) == {
            "launch_facts", "replay_binding", "attribution", "run_event_id",
            "run_validity", "observations", "expectation", "assessment",
        }

    def test_an_incomplete_pair_is_reported_not_scored(self):
        broken = copy.deepcopy(bundle(VLLM_PASS))
        broken["probe_results"] = broken["probe_results"][:1]
        with pytest.raises(vb.ReplayBindingError, match="does not carry a complete D21 pair"):
            self.assessed(broken)

    def test_the_composition_is_production_code_not_a_test_helper(self):
        assert vb.assess_replay.__module__ == "Gepetto.E3.llmac.adapters.vllm_replay_binding"


class TestOneFcAuthority:
    def test_a_v2_record_carries_no_verdict_of_its_own(self):
        scored = probe_specs.score_fc_probe("PROBE-2-v2", SPEC["requests"][0], _GoodResult())
        assert "verdict" not in scored

    def test_a_v2_pair_yields_no_parallel_fc_verdict(self):
        metrics = driver._metrics(None, v2_pair())
        assert "fc_verdict" not in metrics
        assert metrics["fc_requests"] == 2

    def test_a_legacy_row_keeps_its_own_verdict_metric(self):
        legacy = [
            dict(row, kind=kind, verdict="PASS")
            for row, kind in zip(bundle(TRT_PASS)["probe_results"], ("positive", "negative"))
        ]
        assert driver._metrics(None, legacy)["fc_verdict"] == "PASS"

    def test_the_driver_persists_the_d21_result_in_the_assessment_fields(self):
        fields = driver._d21_fields(v2_pair())
        assert fields["assessment_outcome"] == "PASS"
        assert fields["failure_class"] is None
        assert fields["judged_results"]["d21"]["probe_version"] == "PROBE-2-v2"

    def test_an_incomplete_pair_is_a_harness_defect(self):
        with pytest.raises(driver.FcPairDefect, match="did not produce an evaluable D21 pair"):
            driver._d21_fields([v2_probe("positive")])

    def test_a_mixed_version_pair_is_a_harness_defect(self):
        mixed = [v2_probe("positive"), v2_probe("negative", probe_id="PROBE-2-v1:fc-negative")]
        with pytest.raises(driver.FcPairDefect, match="mix probe versions"):
            driver._d21_fields(mixed)

    @pytest.mark.parametrize(
        "probes,why",
        [
            ([v2_probe("positive")], "missing negative"),
            ([v2_probe("negative")], "missing positive"),
            (None, "duplicate"),
            (None, "unknown probe"),
        ],
        ids=["missing_negative", "missing_positive", "duplicate", "unknown"],
    )
    def test_every_invalid_pair_shape_is_a_defect(self, probes, why):
        if why == "duplicate":
            probes = v2_pair() + [v2_probe("positive")]
        elif why == "unknown probe":
            probes = v2_pair() + [v2_probe("positive", probe_id="PROBE-2-v2:fc-extra")]
        with pytest.raises(driver.FcPairDefect):
            driver._d21_fields(probes)

    def test_a_non_fc_probe_set_persists_no_d21_result(self):
        assert driver._d21_fields([]) == {}

    def test_the_driver_and_the_evaluator_share_one_expectation(self):
        assert probe_specs.fc_expectation("PROBE-2-v2") == EXPECTATION


class TestCallStatusCoherence:
    """Each status is a complete claim; a record that says one thing and shows another fails."""

    @pytest.mark.parametrize(
        "call,broken",
        [
            (fc.tool_call("", call_status=fc.CALL_VALID), "empty name"),
            (fc.tool_call("x", call_status=fc.CALL_VALID, raw="junk"), "raw on a valid call"),
            (fc.tool_call("x", call_status=fc.CALL_NAME_MISSING), "named yet NAME_MISSING"),
            (fc.tool_call("", {"city": "Berlin"}, fc.CALL_NAME_MISSING), "arguments without a name"),
            (fc.tool_call("", call_status=fc.CALL_NAME_MISSING, raw="junk"), "raw on NAME_MISSING"),
            (fc.tool_call("", call_status=fc.CALL_ARGUMENTS_MISSING), "unnamed ARGUMENTS_MISSING"),
            (fc.tool_call("x", {"city": "B"}, fc.CALL_ARGUMENTS_MISSING), "arguments present"),
            (fc.tool_call("x", call_status=fc.CALL_ARGUMENTS_MISSING, raw="junk"), "raw present"),
            (fc.tool_call("", call_status=fc.CALL_ARGUMENTS_UNPARSED, raw="junk"), "unnamed"),
            (fc.tool_call("x", {"city": "B"}, fc.CALL_ARGUMENTS_UNPARSED, "junk"), "arguments parsed"),
            (fc.tool_call("x", call_status=fc.CALL_ARGUMENTS_UNPARSED), "no raw text"),
            (fc.tool_call("x", call_status=fc.CALL_MALFORMED_SHAPE, raw="junk"), "named yet malformed"),
            (fc.tool_call("", {"a": 1}, fc.CALL_MALFORMED_SHAPE, "junk"), "arguments on malformed"),
            (fc.tool_call("", call_status=fc.CALL_MALFORMED_SHAPE), "no raw on malformed"),
        ],
        ids=lambda v: v if isinstance(v, str) else "call",
    )
    def test_a_contradicted_status_is_refused(self, call, broken):
        with pytest.raises(fc.FcObservationError):
            fc.validate_tool_call(call, "call")

    @pytest.mark.parametrize(
        "call",
        [
            fc.tool_call("get_weather", {"city": "Berlin"}),
            fc.tool_call("get_weather"),
            fc.tool_call("", call_status=fc.CALL_NAME_MISSING),
            fc.tool_call("get_weather", call_status=fc.CALL_ARGUMENTS_MISSING),
            fc.tool_call("get_weather", call_status=fc.CALL_ARGUMENTS_UNPARSED, raw="{"),
            fc.tool_call("", call_status=fc.CALL_MALFORMED_SHAPE, raw="'oops'"),
        ],
        ids=["valid", "valid_no_args", "name_missing", "args_missing", "unparsed", "malformed"],
    )
    def test_a_coherent_call_validates(self, call):
        assert fc.validate_tool_call(call, "call")

    @pytest.mark.parametrize("status", fc.CALL_STATUSES)
    def test_every_status_has_a_coherent_form(self, status):
        assert status in fc.CALL_STATUSES

    def test_a_flattened_name_and_arguments_input_stays_supported(self):
        call = fc.normalize_tool_calls([{"name": "get_weather", "arguments": {"city": "Berlin"}}])[0]
        assert call["call_status"] == fc.CALL_VALID
        assert call["name"] == "get_weather"

    def test_a_wire_dict_with_neither_function_nor_name_is_malformed(self):
        call = fc.normalize_tool_calls([{"id": "c1", "type": "function"}])[0]
        assert call["call_status"] == fc.CALL_MALFORMED_SHAPE
        assert call["raw"]

    def test_a_flattened_input_without_a_name_is_still_malformed(self):
        call = fc.normalize_tool_calls([{"arguments": {"city": "Berlin"}}])[0]
        assert call["call_status"] == fc.CALL_MALFORMED_SHAPE

    @pytest.mark.parametrize(
        "raw",
        [
            {"function": {"name": "get_weather", "arguments": '{"city": "Berlin"}'}},
            {"id": "c1", "type": "function"},
            {"function": {"name": "", "arguments": {}}},
            {"function": {"name": "get_weather"}},
            {"function": {"name": "get_weather", "arguments": "{not json"}},
            "oops",
        ],
    )
    def test_everything_the_normalizer_emits_validates(self, raw):
        assert fc.validate_tool_call(fc.normalize_tool_calls([raw])[0], "call")


class TestTheCanonicalExpectationIsLocked:
    def test_assess_replay_takes_no_expectation_parameter(self):
        import inspect

        assert "expectation" not in inspect.signature(vb.assess_replay).parameters

    def test_the_expectation_comes_from_the_named_probe_version(self):
        entry = mc.build("vllm_plugin")
        claim = {
            "binding_kind": vb.BINDING_REPLAY,
            "run_event_id": bundle(VLLM_PASS)["run_event_id"],
            "probe_version": "PROBE-2-v2",
            "rationale": "R4",
        }
        result = vb.assess_replay(
            entry["profile"], entry["resolved_launch"], bundle(VLLM_PASS), claim,
            evidence_records=entry["evidence_records"],
        )
        assert result["expectation"] == probe_specs.fc_expectation("PROBE-2-v2")
        assert result["expectation"] == EXPECTATION

    def test_an_unknown_probe_version_cannot_be_assessed(self):
        entry = mc.build("vllm_plugin")
        claim = {
            "binding_kind": vb.BINDING_REPLAY,
            "run_event_id": bundle(VLLM_PASS)["run_event_id"],
            "probe_version": "PROBE-9-v9",
            "rationale": "R4",
        }
        with pytest.raises((KeyError, vb.ReplayBindingError, StopIteration)):
            vb.assess_replay(
                entry["profile"], entry["resolved_launch"], bundle(VLLM_PASS), claim,
                evidence_records=entry["evidence_records"],
            )
