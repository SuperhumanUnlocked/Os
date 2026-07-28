# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Probe Specification Behaviour"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.ProbeSpecsTests"
# FilePath: "tests/e3/test_probe_specs.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-28"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The versioned probe specifications, the canonical expectation they declare, the two
#   scorer row shapes, and the proof that D21 stays the only normative FC authority.
# Version: "0.1.0"
# DocID: "4cb37e333f905bdf0a0ec1fba9294accd3a945cff7519b091bd4866fa6a6d45d"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""What the probe asks and how one answer is written down. Every expected value here was
transcribed from the implementation as it stood before the specification moved out of the
driver, so a silent change to a payload, an expectation or a row shape fails loudly.
"""

import inspect
import json
import pathlib

import pytest

from Gepetto.E3.llmac import probe_specs
from Gepetto.E3.llmac.adapters import vllm_replay_binding as vb

LLMAC_DIR = pathlib.Path(__file__).resolve().parents[2] / "Gepetto" / "E3" / "llmac"
BUNDLES = pathlib.Path(__file__).parent / "fixtures" / "s1_bundles"


class TestTheProbeSpecificationIsUnchanged:
    """Values transcribed from the pre-move implementation, not read back out of it."""

    def test_the_two_versions_and_their_scorers(self):
        assert sorted(probe_specs.PROBE_SPECS) == ["PROBE-2-v2", "PROBE-3-v1"]
        assert probe_specs.PROBE_SPECS["PROBE-2-v2"]["scorer"] == "fc"
        assert probe_specs.PROBE_SPECS["PROBE-3-v1"]["scorer"] == "prefill"

    def test_each_version_names_itself(self):
        for version, spec in probe_specs.PROBE_SPECS.items():
            assert spec["version"] == version

    def test_the_fc_request_pair(self):
        requests = probe_specs.PROBE_SPECS["PROBE-2-v2"]["requests"]
        assert [(r["name"], r["kind"]) for r in requests] == [
            ("fc-positive", "positive"),
            ("fc-negative", "negative"),
        ]
        assert requests[0]["expected_call"] == {"name": "get_weather", "arguments": {"city": "Berlin"}}
        assert "expected_call" not in requests[1]

    def test_the_fc_payloads(self):
        positive, negative = probe_specs.PROBE_SPECS["PROBE-2-v2"]["requests"]
        tool = {
            "type": "function",
            "function": {
                "name": "get_weather",
                "description": "Get the current weather for a city.",
                "parameters": {
                    "type": "object",
                    "properties": {"city": {"type": "string", "description": "City name"}},
                    "required": ["city"],
                },
            },
        }
        assert positive["payload"] == {
            "messages": [{"role": "user", "content": "What is the weather in Berlin right now?"}],
            "tools": [tool],
            "tool_choice": "auto",
            "max_tokens": 512,
            "temperature": 0.0,
            "stream": False,
        }
        assert negative["payload"]["messages"] == [
            {"role": "user", "content": "What is the capital of France?"}
        ]
        assert negative["payload"]["max_tokens"] == 512

    def test_the_prefill_request_pair_and_its_budget(self):
        boot, prefill = probe_specs.PROBE_SPECS["PROBE-3-v1"]["requests"]
        assert (boot["name"], boot["kind"]) == ("boot", "boot")
        assert (prefill["name"], prefill["kind"]) == ("prefill", "prefill")
        assert boot["payload"] == {
            "messages": [{"role": "user", "content": "Reply with the single word: ready"}],
            "max_tokens": 16,
            "temperature": 0.0,
            "stream": False,
        }
        assert prefill["payload"]["max_tokens"] == 64
        assert probe_specs.PREFILL_MIN_PROMPT_TOKENS == 8000

    def test_the_prefill_input_is_the_same_repeated_sentence(self):
        sentence = (
            "The assessment gate records what a runtime actually did, so every measured claim "
            "carries the evidence that confirms it rather than merely benefiting from it. "
        )
        content = probe_specs.PROBE_SPECS["PROBE-3-v1"]["requests"][1]["payload"]["messages"][0]["content"]
        assert content == sentence * 600 + "\n\nReply with the single word: acknowledged."

    def test_the_boot_probe_version_tag(self):
        assert probe_specs.PROBE_PAYLOAD_VERSION == "s1-boot-probe@v1"


class TestTheCanonicalExpectationStillLocks:
    """The expectation is the specification's, and the committed evidence names that version."""

    EXPECTATION = {
        "probe_version": "PROBE-2-v2",
        "expected_name": "get_weather",
        "expected_arguments": {"city": "Berlin"},
    }

    def test_fc_expectation_is_unchanged(self):
        assert probe_specs.fc_expectation("PROBE-2-v2") == self.EXPECTATION

    @pytest.mark.parametrize("run", ["019f8194", "019f8a17", "019f8b04"])
    def test_the_committed_bundles_name_that_probe_version(self, run):
        manifest = json.loads((BUNDLES / run / "manifest.json").read_text(encoding="utf-8"))
        assert manifest["request_params"]["probe_version"] == self.EXPECTATION["probe_version"]

    def test_assess_replay_takes_no_expectation_argument(self):
        assert "expectation" not in inspect.signature(vb.assess_replay).parameters

    def test_the_expectation_comes_from_the_binding_probe_version(self, monkeypatch):
        """Behavioural, not textual: the lookup receives the binding's version and nothing else."""
        seen = []
        original = probe_specs.fc_expectation
        monkeypatch.setattr(vb, "fc_expectation", lambda v: seen.append(v) or original(v))

        from . import mechanism_catalog_test_support as mc

        entry = mc.build("vllm_plugin")
        manifest = json.loads((BUNDLES / "019f8b04" / "manifest.json").read_text(encoding="utf-8"))
        claim = {
            "binding_kind": vb.BINDING_REPLAY,
            "run_event_id": manifest["run_event_id"],
            "probe_version": "PROBE-2-v2",
            "rationale": "canonical expectation lock",
        }
        result = vb.assess_replay(
            entry["profile"], entry["resolved_launch"], manifest, claim, entry["evidence_records"]
        )
        assert seen == [claim["probe_version"]]
        assert result["expectation"] == self.EXPECTATION


class _StubResult:
    """A fixed observation, so the scorer output below is a value and not a recording."""

    content = "It is 12 degrees in Berlin."
    carried_by = "content"
    finish_reason = "tool_calls"
    status = 200
    latency_s = 1.5
    tool_calls = ()
    body = '{"usage": {"prompt_tokens": 8123}}'
    error = ""
    ttft_s = 0.25


class TestTheScorerOutputsAreUnchanged:
    """Transcribed expectations. D21 owns the verdict, so the FC row carries none."""

    def test_the_fc_row(self):
        request = probe_specs.PROBE_SPECS["PROBE-2-v2"]["requests"][0]
        assert probe_specs.score_fc_probe("PROBE-2-v2", request, _StubResult()) == {
            "probe_result_schema_version": 2,
            "probe_id": "PROBE-2-v2:fc-positive",
            "kind": "positive",
            "carried_by": "content",
            "finish_reason": "tool_calls",
            "status": 200,
            "latency_s": 1.5,
            "tool_calls": [],
            "tool_calls_present": False,
            "tool_calls_count": 0,
            "pseudo_call_in_content": False,
        }

    def test_the_fc_row_carries_no_verdict(self):
        request = probe_specs.PROBE_SPECS["PROBE-2-v2"]["requests"][0]
        assert "verdict" not in probe_specs.score_fc_probe("PROBE-2-v2", request, _StubResult())

    def test_the_prefill_row(self):
        request = probe_specs.PROBE_SPECS["PROBE-3-v1"]["requests"][1]
        assert probe_specs.score_prefill_probe("PROBE-3-v1", request, _StubResult()) == {
            "probe_id": "PROBE-3-v1:prefill",
            "kind": "prefill",
            "carried_by": "content",
            "finish_reason": "tool_calls",
            "status": 200,
            "latency_s": 1.5,
            "ttft_s": 0.25,
            "prompt_tokens": 8123,
            "completion_non_empty": True,
            "verdict": "PASS",
        }

    def test_the_boot_row_gets_no_verdict(self):
        request = probe_specs.PROBE_SPECS["PROBE-3-v1"]["requests"][0]
        row = probe_specs.score_prefill_probe("PROBE-3-v1", request, _StubResult())
        assert "verdict" not in row and "prompt_tokens" not in row

    @pytest.mark.parametrize(
        "content,expected",
        [
            ("<tool_call>", True),
            ('{"name": "get_weather", "arguments": {}}', True),
            ("I will call get_weather for you.", False),
            ("", False),
        ],
    )
    def test_call_shape_recognition(self, content, expected):
        assert probe_specs.pseudo_call_in_content(content) is expected

    def test_the_dispatch_maps_each_scorer(self):
        assert probe_specs.SCORERS == {
            "fc": probe_specs.score_fc_probe,
            "prefill": probe_specs.score_prefill_probe,
        }


class TestD21RemainsTheOnlyNormativeFcAuthority:
    """The moved scorer normalizes; it must not acquire an assessment opinion."""

    def test_the_specification_module_computes_no_assessment(self):
        source = (LLMAC_DIR / "probe_specs.py").read_text(encoding="utf-8")
        for token in ("assessment_outcome", "failure_class", "judged_results", "evaluate_probe_set"):
            assert token not in source, token

    def test_the_driver_takes_its_assessment_only_from_d21(self):
        from Gepetto.E3.llmac import driver

        source = inspect.getsource(driver._d21_fields)
        assert "d21.evaluate_probe_set" in source
        assert '"assessment_outcome": result["outcome"]' in source

    def test_only_the_prefill_scorer_still_writes_a_verdict(self):
        source = (LLMAC_DIR / "probe_specs.py").read_text(encoding="utf-8")
        assert source.count('"verdict"') == 1
