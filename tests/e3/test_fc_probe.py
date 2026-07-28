import copy
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from Gepetto.E3.llmac.adapters.local_device_state import LocalDeviceState
from Gepetto.E3.llmac.adapters.manual_prp_lifecycle import ManualPrpLifecycle
from Gepetto.E3.llmac.adapters.manual_runtime_evidence import ManualRuntimeEvidence
from Gepetto.E3.llmac.client import LlmacClient, ReadinessResult
from Gepetto.E3.llmac.driver import LlmacDriver
from Gepetto.E3.llmac.probe_specs import (
    PROBE_SPECS,
    pseudo_call_in_content,
    score_fc_probe,
)
from Gepetto.E3.llmac.evidence import read_manifest
from Gepetto.E3.llmac.evidence import ensure_layout

from .fc_probe_test_support import (
    FIXTURES,
    MARLIN,
    FakeProbeResult,
    device_state_file,
    fc_snapshot,
)
from .identity_fakes import IdentityAwareClient, served_name
from .snapshot_builders import MARLIN_REVISION, build_snapshot, rederive

class ScriptedClient(IdentityAwareClient):
    """Identity phase answered from the fake; one scripted result per functional probe."""

    def __init__(self, results, served_model_name="", **kwargs):
        super().__init__(
            results,
            served_model_name=served_model_name or served_name(fc_snapshot()),
            **kwargs,
        )


def run_fc(tmp_path, results):
    root = ensure_layout(tmp_path / "evidence")
    provider = ManualRuntimeEvidence("vllm", "docker logs prp-b1", LocalDeviceState())
    lifecycle = ManualPrpLifecycle(root, provider)
    client = ScriptedClient(results)
    driver = LlmacDriver(root=root, lifecycle=lifecycle, client=client, clock=lambda: "2026-07-20T09:00:00Z")
    prepared = driver.prepare(fc_snapshot())
    driver.attach(prepared.run_event_id, str(MARLIN), device_state_file(tmp_path))
    outcome = driver.execute(prepared.run_event_id)
    return outcome, read_manifest(outcome.bundle_path), client


# The b4f v2 verbatim shapes (findings 26 + 28).
POSITIVE_FAIL = FakeProbeResult(
    content="\n\n",
    reasoning='I need to use the get_weather function ... prepare the function call with "Berlin" ...',
    tool_calls=(),
    finish_reason="stop",
)
POSITIVE_PASS = FakeProbeResult(
    content="",
    tool_calls=({"id": "c1", "function": {"name": "get_weather", "arguments": '{"city": "Berlin"}'}},),
    finish_reason="tool_calls",
)
NEGATIVE_PASS = FakeProbeResult(
    content="The capital of France is Paris.",
    reasoning="I don't need to use any tools here ... the weather function isn't relevant.",
    tool_calls=(),
    finish_reason="stop",
)
NEGATIVE_FAIL = FakeProbeResult(
    content="",
    tool_calls=({"id": "c2", "function": {"name": "get_weather", "arguments": "{}"}},),
    finish_reason="tool_calls",
)


class TestProbeProgress:
    def test_a_line_is_emitted_per_probe_request(self, tmp_path):
        root = ensure_layout(tmp_path / "evidence")
        provider = ManualRuntimeEvidence("vllm", "op", LocalDeviceState())
        lifecycle = ManualPrpLifecycle(root, provider)
        client = ScriptedClient([POSITIVE_PASS, NEGATIVE_PASS])
        seen = []
        driver = LlmacDriver(
            root=root, lifecycle=lifecycle, client=client,
            clock=lambda: "2026-07-20T09:00:00Z", progress=seen.append,
        )
        prepared = driver.prepare(fc_snapshot())
        driver.attach(prepared.run_event_id, str(MARLIN), device_state_file(tmp_path))
        driver.execute(prepared.run_event_id)
        probe_lines = [line for line in seen if line.startswith("probe ")]
        assert len(probe_lines) == 2
        assert "fc-positive" in probe_lines[0]
        assert "fc-negative" in probe_lines[1]


class TestCliVerdictDisplay:
    """A3 — execute-prp surfaces fc_verdict + per-probe summary before the RESULT line."""

    def test_execute_prints_fc_verdict_and_per_probe(self, tmp_path, monkeypatch):
        import io

        import Gepetto.E3.llmac.cli as cli

        root = ensure_layout(tmp_path / "evidence")
        provider = ManualRuntimeEvidence("vllm", "op", LocalDeviceState())
        lifecycle = ManualPrpLifecycle(root, provider)
        client = ScriptedClient([POSITIVE_PASS, NEGATIVE_PASS])
        driver = LlmacDriver(root=root, lifecycle=lifecycle, client=client, clock=lambda: "t")
        prepared = driver.prepare(fc_snapshot())
        driver.attach(prepared.run_event_id, str(MARLIN), device_state_file(tmp_path))

        monkeypatch.setattr(cli, "resolve_root", lambda *a, **k: root)
        out = io.StringIO()
        code = cli.main(
            ["execute-prp", prepared.run_event_id],
            driver_factory=lambda *a, **k: driver,
            stdout=out,
        )
        text = out.getvalue()
        assert code == 0
        assert "d21_outcome    PASS" in text
        assert "PROBE-2-v2:fc-positive" in text
        assert "carried_by=" in text
        # RESULT stays the stable last line.
        assert text.strip().splitlines()[-1].startswith("RESULT COMPLETED")


class TestProbe3Prefill:
    """PROBE-3-v1 — P-3 prefill probe. Same recorded-not-gated semantics as fc_verdict."""

    def prefill_snapshot(self):
        candidate = copy.deepcopy(build_snapshot())
        candidate["subject_descriptor"].update(
            {"expected_backend": "MARLIN", "expected_parser": "qwen3_coder", "model_revision": MARLIN_REVISION}
        )
        candidate["sampling_regime_defaults"] = {"temperature": 0.0, "probe_version": "PROBE-3-v1"}
        candidate["readiness_url"] = "http://127.0.0.1:8001/health"
        candidate["probe_url"] = "http://127.0.0.1:8001/v1/chat/completions"
        return rederive(candidate)

    def run(self, tmp_path, prefill_result):
        root = ensure_layout(tmp_path / "evidence")
        provider = ManualRuntimeEvidence("vllm", "op", LocalDeviceState())
        lifecycle = ManualPrpLifecycle(root, provider)
        boot = FakeProbeResult(content="ready", finish_reason="stop")
        client = ScriptedClient([boot, prefill_result])
        driver = LlmacDriver(root=root, lifecycle=lifecycle, client=client, clock=lambda: "t")
        prepared = driver.prepare(self.prefill_snapshot())
        driver.attach(prepared.run_event_id, str(MARLIN), device_state_file(tmp_path))
        outcome = driver.execute(prepared.run_event_id)
        return outcome, read_manifest(outcome.bundle_path)

    def test_spec_lookup_by_probe_version(self):
        spec = PROBE_SPECS["PROBE-3-v1"]
        assert spec["scorer"] == "prefill"
        assert [r["kind"] for r in spec["requests"]] == ["boot", "prefill"]

    def test_prefill_pass(self, tmp_path):
        result = FakeProbeResult(content="acknowledged", finish_reason="stop")
        result.body = json.dumps({"usage": {"prompt_tokens": 8192}})
        outcome, manifest = self.run(tmp_path, result)
        assert outcome.state == "COMPLETED"
        metrics = manifest["measured_metrics"]
        assert metrics["prefill_verdict"] == "PASS"
        assert metrics["prefill_prompt_tokens"] == 8192

    def test_prefill_fails_when_prompt_tokens_below_floor(self, tmp_path):
        result = FakeProbeResult(content="acknowledged", finish_reason="stop")
        result.body = json.dumps({"usage": {"prompt_tokens": 4000}})
        _, manifest = self.run(tmp_path, result)
        assert manifest["measured_metrics"]["prefill_verdict"] == "FAIL"

    def test_prefill_fails_on_timeout_empty(self, tmp_path):
        # Transport failure: status None, empty completion — the timeout/fail path.
        result = FakeProbeResult(content="", finish_reason=None, status=None)
        result.error = "TimeoutError: read timed out"
        result.body = ""
        _, manifest = self.run(tmp_path, result)
        prefill = [p for p in manifest["probe_results"] if p["kind"] == "prefill"][0]
        assert prefill["verdict"] == "FAIL"
        assert manifest["measured_metrics"]["prefill_verdict"] == "FAIL"

    def test_prefill_verdict_is_recorded_not_gated(self, tmp_path):
        result = FakeProbeResult(content="", finish_reason="stop")
        result.body = json.dumps({"usage": {"prompt_tokens": 100}})
        outcome, manifest = self.run(tmp_path, result)
        assert outcome.state == "COMPLETED"
        assert outcome.run_validity == "VALID"
        assert manifest["measured_metrics"]["prefill_verdict"] == "FAIL"

    def test_boot_row_carries_no_verdict(self, tmp_path):
        result = FakeProbeResult(content="acknowledged")
        result.body = json.dumps({"usage": {"prompt_tokens": 9000}})
        _, manifest = self.run(tmp_path, result)
        boot = [p for p in manifest["probe_results"] if p["kind"] == "boot"][0]
        assert "verdict" not in boot


class TestSpecRegistry:
    def test_probe_2_v2_is_the_registered_fc_pair(self):
        spec = PROBE_SPECS["PROBE-2-v2"]
        kinds = [r["kind"] for r in spec["requests"]]
        assert kinds == ["positive", "negative"]

    def test_both_requests_carry_the_get_weather_tool(self):
        for request in PROBE_SPECS["PROBE-2-v2"]["requests"]:
            names = [t["function"]["name"] for t in request["payload"]["tools"]]
            assert "get_weather" in names

    def test_v2_uses_the_untruncated_token_budget(self):
        for request in PROBE_SPECS["PROBE-2-v2"]["requests"]:
            assert request["payload"]["max_tokens"] == 512


class TestPseudoCallScopedToContent:
    def test_bare_function_name_in_reasoning_is_not_a_pseudo_call(self):
        # Finding 29: the b4f positive had the name in reasoning only — must NOT flag.
        assert pseudo_call_in_content("") is False
        assert pseudo_call_in_content("\n\n") is False

    def test_a_call_shaped_payload_in_content_is_a_pseudo_call(self):
        assert pseudo_call_in_content('{"name": "get_weather", "arguments": {"city": "Berlin"}}') is True

    def test_a_tool_call_tag_in_content_is_a_pseudo_call(self):
        assert pseudo_call_in_content("<tool_call>get_weather</tool_call>") is True

    def test_prose_merely_naming_the_tool_is_not_flagged(self):
        assert pseudo_call_in_content("I would call get_weather for Berlin.") is False


class TestScoreFcProbe:
    def test_positive_with_a_structured_call_passes(self):
        row = score_fc_probe("PROBE-2-v2", {"name": "fc-positive", "kind": "positive"}, POSITIVE_PASS)
        assert "verdict" not in row   # D21 is the sole authority for a v2 record
        assert row["tool_calls_present"] is True
        assert row["finish_reason"] == "tool_calls"

    def test_positive_without_a_call_fails_the_b4f_symptom(self):
        row = score_fc_probe("PROBE-2-v2", {"name": "fc-positive", "kind": "positive"}, POSITIVE_FAIL)
        assert row["tool_calls_present"] is False
        assert row["tool_calls_present"] is False
        assert row["carried_by"] == "reasoning"
        assert row["pseudo_call_in_content"] is False

    def test_negative_declining_with_content_passes(self):
        row = score_fc_probe("PROBE-2-v2", {"name": "fc-negative", "kind": "negative"}, NEGATIVE_PASS)
        assert row["tool_calls_present"] is False
        assert row["carried_by"] == "both"

    def test_negative_hallucinating_a_call_fails(self):
        row = score_fc_probe("PROBE-2-v2", {"name": "fc-negative", "kind": "negative"}, NEGATIVE_FAIL)
        assert row["tool_calls_present"] is True
        assert row["tool_calls_present"] is True


class TestExecuteRunsThePair:
    def test_both_requests_are_issued_in_order(self, tmp_path):
        _, manifest, client = run_fc(tmp_path, [POSITIVE_PASS, NEGATIVE_PASS])
        assert len(client.functional_payloads) == 2
        probes = manifest["probe_results"]
        assert [p["probe_id"] for p in probes] == ["PROBE-2-v2:fc-positive", "PROBE-2-v2:fc-negative"]

    def test_the_b4f_fc_fail_reproduces(self, tmp_path):
        # Positive emits no call (fail), negative declines correctly (pass) → pair FAIL.
        outcome, manifest, _ = run_fc(tmp_path, [POSITIVE_FAIL, NEGATIVE_PASS])
        assert outcome.state == "COMPLETED"
        assert manifest["assessment_outcome"] == "FAIL"
        assert manifest["failure_class"] == "TOOL_SELECTION"
        positive = manifest["probe_results"][0]
        assert positive["tool_calls_present"] is False
        assert positive["carried_by"] == "reasoning"

    def test_a_clean_fc_pair_passes(self, tmp_path):
        _, manifest, _ = run_fc(tmp_path, [POSITIVE_PASS, NEGATIVE_PASS])
        assert manifest["assessment_outcome"] == "PASS"
        assert manifest["failure_class"] is None
        assert all(p["outcome"] == "PASS" for p in manifest["judged_results"]["d21"]["probe_results"])

    def test_an_unevaluable_fc_pair_makes_the_run_invalid(self, tmp_path, monkeypatch):
        """A known FC plan that yields no D21 pair is our defect, not a model failure."""
        import Gepetto.E3.llmac.probe_specs as spec_module

        original = spec_module.score_fc_probe

        def duplicate_positive(version, request, result):
            row = original(version, request, result)
            row["probe_id"] = f"{version}:fc-positive"
            return row

        monkeypatch.setattr(spec_module, "score_fc_probe", duplicate_positive)
        # The dispatch dict is the one the driver actually reads; the attribute above only
        # covers a caller that resolves the scorer by name.
        monkeypatch.setitem(spec_module.SCORERS, "fc", duplicate_positive)
        outcome, manifest, _ = run_fc(tmp_path, [POSITIVE_PASS, NEGATIVE_PASS])
        assert outcome.state == "INVALID"
        assert outcome.run_validity == "INVALID"
        assert manifest["invalid_reasons"] == ["HARNESS_DEFECT"]
        # No assessment is claimed, and no hypothesis attempt is consumed by an INVALID run.
        assert manifest["assessment_outcome"] == ""
        assert "d21" not in (manifest.get("judged_results") or {})

    def test_a_completed_fc_run_always_carries_its_d21_result(self, tmp_path):
        _, manifest, _ = run_fc(tmp_path, [POSITIVE_PASS, NEGATIVE_PASS])
        assert manifest["assessment_outcome"] in ("PASS", "FAIL", "INDETERMINATE")
        assert manifest["judged_results"]["d21"]["probe_results"]

    def test_fc_verdict_is_recorded_not_gated(self, tmp_path):
        # An FC FAIL is an assessment result, never a validity gate: the run still completes.
        outcome, manifest, _ = run_fc(tmp_path, [POSITIVE_FAIL, NEGATIVE_FAIL])
        assert outcome.state == "COMPLETED"
        assert outcome.run_validity == "VALID"
        assert manifest["assessment_outcome"] == "FAIL"

    def test_each_probe_row_carries_the_full_observation_fields(self, tmp_path):
        _, manifest, _ = run_fc(tmp_path, [POSITIVE_PASS, NEGATIVE_PASS])
        for row in manifest["probe_results"]:
            assert set(row) >= {
                "probe_result_schema_version",
                "probe_id",
                "kind",
                "carried_by",
                "finish_reason",
                "tool_calls",
                "tool_calls_present",
                "tool_calls_count",
                "pseudo_call_in_content",
            }
            assert "verdict" not in row


# --- real loopback endpoint -------------------------------------------------


def _make_handler(positive_emits_call, served, validates_model_name=True):
    """A runtime that behaves like vLLM: it lists what it serves and refuses what it does not."""

    class Handler(BaseHTTPRequestHandler):
        def _json(self, status, payload):
            body = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/v1/models":
                return self._json(200, {"object": "list", "data": [{"id": served}, {"id": "base-alias"}]})
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok")

        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            payload = json.loads(self.rfile.read(length) or b"{}")
            if validates_model_name and payload.get("model") != served:
                return self._json(404, {"error": {"message": "The model does not exist.", "code": 404}})
            prompt = payload["messages"][0]["content"].lower()
            if "weather" in prompt:
                if positive_emits_call:
                    message = {
                        "content": "",
                        "tool_calls": [
                            {"id": "c1", "type": "function",
                             "function": {"name": "get_weather", "arguments": '{"city": "Berlin"}'}}
                        ],
                    }
                    finish = "tool_calls"
                else:
                    message = {"content": "\n\n", "reasoning_content": "I need to use get_weather for Berlin"}
                    finish = "stop"
            else:
                message = {"content": "The capital of France is Paris.",
                           "reasoning_content": "No tool needed."}
                finish = "stop"
            self._json(200, {"model": served, "choices": [{"message": message, "finish_reason": finish}]})

        def log_message(self, *args):
            pass

    return Handler


class TestRealLoopbackFcPair:
    def serve(self, positive_emits_call, validates_model_name=True):
        server = HTTPServer(
            ("127.0.0.1", 0),
            _make_handler(positive_emits_call, served_name(fc_snapshot()), validates_model_name),
        )
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        return server, port

    def run_against(self, tmp_path, positive_emits_call, validates_model_name=True):
        server, port = self.serve(positive_emits_call, validates_model_name)
        try:
            root = ensure_layout(tmp_path / "evidence")
            provider = ManualRuntimeEvidence("vllm", "docker logs prp-b1", LocalDeviceState())
            lifecycle = ManualPrpLifecycle(root, provider)
            driver = LlmacDriver(
                root=root, lifecycle=lifecycle, client=LlmacClient(), clock=lambda: "2026-07-20T09:00:00Z"
            )
            snapshot = fc_snapshot(
                readiness_url=f"http://127.0.0.1:{port}/health",
                probe_url=f"http://127.0.0.1:{port}/v1/chat/completions",
            )
            prepared = driver.prepare(snapshot)
            driver.attach(prepared.run_event_id, str(MARLIN), device_state_file(tmp_path))
            outcome = driver.execute(prepared.run_event_id)
            return outcome, read_manifest(outcome.bundle_path)
        finally:
            server.shutdown()
            server.server_close()

    def test_real_endpoint_fc_pass(self, tmp_path):
        outcome, manifest = self.run_against(tmp_path, positive_emits_call=True)
        assert outcome.state == "COMPLETED"
        assert manifest["assessment_outcome"] == "PASS"
        positive, negative = manifest["probe_results"]
        assert positive["tool_calls_present"] is True
        assert negative["tool_calls_present"] is False
        assert negative["carried_by"] == "both"

    def test_real_endpoint_reproduces_the_b4f_fc_fail(self, tmp_path):
        outcome, manifest = self.run_against(tmp_path, positive_emits_call=False)
        assert outcome.state == "COMPLETED"
        assert manifest["assessment_outcome"] == "FAIL"
        positive = manifest["probe_results"][0]
        assert positive["tool_calls_present"] is False
        assert positive["carried_by"] == "reasoning"
        assert positive["pseudo_call_in_content"] is False
