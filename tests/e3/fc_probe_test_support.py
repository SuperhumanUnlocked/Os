# ---
# Header_Standard: "V1.4"
# Title: "LLMAC FC Probe Test Support"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.FcProbeTestSupport"
# FilePath: "tests/e3/fc_probe_test_support.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-28"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The probe-result fake, the device-state file and the FC snapshot shared by the probe
#   and identity-gate suites. Neutral owner so no collected test module has to import
#   another; not collected by pytest.
# Version: "0.1.0"
# DocID: "3f6a1d0e9c47b25a8d1f0b6e3c92d47a5b8e0c1f7a2d9b4e6c3f0a8d5b1e7c24"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.SnapshotBuilders"]
# DependsOn: []
# ---

"""Moved out of `test_fc_probe` unchanged so the identity-gate suite stops importing a
collected module. Each helper still returns a fresh object per call.
"""

import copy
import json
from pathlib import Path

from .snapshot_builders import MARLIN_REVISION, build_snapshot, rederive

FIXTURES = Path(__file__).parent / "fixtures" / "prp_init_logs"
MARLIN = FIXTURES / "vllm-26.06-marlin.log"


class FakeProbeResult:
    def __init__(self, content="", reasoning="", tool_calls=(), finish_reason="stop", status=200):
        self.content = content
        self.reasoning = reasoning
        self.tool_calls = tuple(tool_calls)
        self.finish_reason = finish_reason
        self.status = status
        self.latency_s = 0.4
        self.ttft_s = None
        self.body = ""
        self.error = ""
        self.carried_by = _carried(content, reasoning)


def _carried(content, reasoning):
    c, r = bool((content or "").strip()), bool((reasoning or "").strip())
    return "both" if c and r else "content" if c else "reasoning" if r else "neither"


def device_state_file(tmp_path):
    path = tmp_path / "device-state.json"
    path.write_text(
        json.dumps(
            {
                "device_id": "spark-node",
                "captured_at": "2026-07-20T09:00:00Z",
                "capture_command": "nvidia-smi",
                "readings": {"gpu_temp_c": 41},
            }
        ),
        encoding="utf-8",
    )
    return str(path)


def fc_snapshot(**extra):
    candidate = copy.deepcopy(build_snapshot())
    candidate["subject_descriptor"].update(
        {"expected_backend": "MARLIN", "expected_parser": "qwen3_coder", "model_revision": MARLIN_REVISION}
    )
    candidate["sampling_regime_defaults"] = {"temperature": 0.0, "probe_version": "PROBE-2-v2"}
    candidate["readiness_url"] = "http://127.0.0.1:8001/health_generate"
    candidate["probe_url"] = "http://127.0.0.1:8001/v1/chat/completions"
    candidate.update(extra)
    return rederive(candidate)
