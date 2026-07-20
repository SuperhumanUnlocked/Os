"""Full raw-log ingest regression — the parsers were only ever tested against the
15-section excerpt fixtures, never a complete init log. This class ingests real,
whole logs end-to-end. The w2 H1 log (which produced a silent empty record) is first.
"""

import copy
import json
from pathlib import Path

import pytest

from Gepetto.E3.gate import evidence as store
from Gepetto.E3.gate.adapters.local_device_state import LocalDeviceState
from Gepetto.E3.gate.adapters.manual_prp_lifecycle import ManualPrpLifecycle, runtime_key
from Gepetto.E3.gate.adapters.manual_runtime_evidence import ManualRuntimeEvidence
from Gepetto.E3.gate.cli import build_driver, main as cli_main
from Gepetto.E3.gate.parsers import trtllm_init
from Gepetto.E3.gate.ports.runtime_evidence import ExtractionResult, IngestError

FULL_LOGS = Path(__file__).parent / "fixtures" / "prp_full_logs"
H1_LOG = FULL_LOGS / "runtime-init-trtllm-20260720T153332-h1.log"
H1_DEVICE = FULL_LOGS / "device-state-20260720T153332-h1.json"
SNAPSHOTS = Path(__file__).resolve().parents[2] / "Gepetto" / "E3" / "gate" / "snapshots" / "prp"
H1_SNAPSHOT = SNAPSHOTS / "h1-qwen332b-trtllm-toolparser-qwen3.json"


def load_snapshot():
    return json.loads(H1_SNAPSHOT.read_text(encoding="utf-8"))


class TestFullLogParses:
    """The parser is fed the WHOLE 443-line log, not a curated excerpt."""

    def result(self):
        return trtllm_init.parse(H1_LOG.read_text(encoding="utf-8", errors="replace"))

    def test_full_log_yields_a_result_not_a_failure(self):
        assert isinstance(self.result(), ExtractionResult)

    def test_dual_identity_is_extracted(self):
        r = self.result()
        assert r.container_release == "26.04"
        assert r.runtime_version == "1.3.0rc21"

    def test_model_and_revision_from_the_config_dump(self):
        r = self.result()
        assert r.model_reference == "nvidia/Qwen3-32B-FP4"
        assert r.model_revision == "16426c6eb87be9e27c14cc9fb318f9c7a5f8588c"

    def test_execution_backend_and_reasoning_parser(self):
        r = self.result()
        assert r.active_execution_backend == "PyTorch"
        assert r.reasoning_parser == "qwen3"

    def test_tool_parser_is_legitimately_absent(self):
        assert self.result().tool_parser == "LEGITIMATELY_ABSENT"


class TestFullLogIngestReachesReady:
    def run_attach(self, tmp_path, family):
        root = store.ensure_layout(tmp_path / "evidence")
        provider = ManualRuntimeEvidence(family, "operator capture", LocalDeviceState())
        lifecycle = ManualPrpLifecycle(root, provider)
        prepared = lifecycle.prepare(copy.deepcopy(load_snapshot()))
        return lifecycle, lifecycle.attach_evidence(prepared, str(H1_LOG), str(H1_DEVICE))

    def test_h1_full_log_reaches_ready_valid(self, tmp_path):
        # The exact run (019f8175) that produced a silent empty INVALID now serves.
        _, result = self.run_attach(tmp_path, "trtllm")
        assert result.run_state == "READY"
        assert result.run_validity == "VALID"
        assert result.invalid_reasons == ()

    def test_absent_tool_parser_is_a_recorded_gap_not_a_reason(self, tmp_path):
        _, result = self.run_attach(tmp_path, "trtllm")
        assert any("LEGITIMATELY_ABSENT" in gap for gap in result.observability_gaps)

    def test_pytorch_case_does_not_read_as_backend_substitution(self, tmp_path):
        _, result = self.run_attach(tmp_path, "trtllm")
        assert "BACKEND_SUBSTITUTION" not in result.invalid_reasons


class TestManifestIsPopulated:
    """A1 — the governance record must CARRY its confirming evidence, not just benefit."""

    def completed_manifest(self, tmp_path):
        root = store.ensure_layout(tmp_path / "evidence")
        provider = ManualRuntimeEvidence("trtllm", "docker logs prp-h1", LocalDeviceState())
        lifecycle = ManualPrpLifecycle(root, provider, clock=lambda: "2026-07-20T15:33:32+00:00")
        prepared = lifecycle.prepare(copy.deepcopy(load_snapshot()))
        lifecycle.attach_evidence(prepared, str(H1_LOG), str(H1_DEVICE))
        result = lifecycle.execute(prepared)
        return store.read_manifest(result.bundle_path)

    def test_confirmed_backend_parser_is_populated(self, tmp_path):
        cbp = self.completed_manifest(tmp_path)["confirmed_backend_parser"]
        assert cbp["backend"] == "PyTorch"
        assert cbp["parser"] == "LEGITIMATELY_ABSENT"
        assert cbp["backend_evidence_kind"] == "registration_confirmed"
        assert cbp["parser_evidence_kind"] == "LEGITIMATELY_ABSENT"

    def test_evidence_refs_carry_the_stored_hashes(self, tmp_path):
        refs = self.completed_manifest(tmp_path)["evidence_refs"]
        assert len(refs) == 2
        for ref in refs:
            assert ref["path"].startswith("raw/")
            assert len(ref["sha256"]) == 64
            assert ref["byte_size"] > 0

    def test_device_state_at_start_is_populated(self, tmp_path):
        device = self.completed_manifest(tmp_path)["device_state_at_start"]
        assert device["device_id"]
        assert device["captured_at"]

    def test_effective_config_diff_has_requested_and_effective(self, tmp_path):
        diff = self.completed_manifest(tmp_path)["effective_config_diff"]
        assert diff["requested"]["backend"] == "pytorch"
        assert diff["effective"]["model_reference"] == "nvidia/Qwen3-32B-FP4"
        assert diff["effective"]["runtime_version"] == "1.3.0rc21"
        # PyTorch vs pytorch is case-only, so it is NOT a divergence.
        assert not any(d["field"] == "backend" for d in diff["divergences"])

    def test_timestamps_are_populated(self, tmp_path):
        ts = self.completed_manifest(tmp_path)["timestamps"]
        assert ts["queued_at"]
        assert ts["started_at"]
        assert ts["ended_at"]

    def test_no_governance_field_is_left_empty_after_a_completed_cycle(self, tmp_path):
        manifest = self.completed_manifest(tmp_path)
        assert manifest["confirmed_backend_parser"]
        assert manifest["evidence_refs"]
        assert manifest["device_state_at_start"]
        assert manifest["effective_config_diff"]["effective"]
        assert manifest["timestamps"]["ended_at"]


class TestRuntimeKeyDerivation:
    def test_rc21_tag_maps_to_the_exemption_key(self):
        assert runtime_key({"runtime_family": "trtllm", "trtllm_version": "1.3.0rc21"}) == "trtllm-rc21"

    def test_vllm_family_keys_on_itself(self):
        assert runtime_key({"runtime_family": "vllm"}) == "vllm"

    def test_key_is_never_the_image_tag(self):
        descriptor = load_snapshot()["subject_descriptor"]
        assert runtime_key(descriptor) == "trtllm-rc21"
        assert "nvcr.io" not in runtime_key(descriptor)


class TestWrongFamilyIsLoud:
    def test_the_reported_defect_now_raises_instead_of_emptying(self, tmp_path):
        # The reproduction: a vLLM provider fed a TRT log used to yield an empty
        # TELEMETRY_INCOMPLETE record. It now raises a typed IngestError.
        root = store.ensure_layout(tmp_path / "evidence")
        provider = ManualRuntimeEvidence("vllm", "op", LocalDeviceState())
        lifecycle = ManualPrpLifecycle(root, provider)
        prepared = lifecycle.prepare(copy.deepcopy(load_snapshot()))
        with pytest.raises(IngestError) as excinfo:
            lifecycle.attach_evidence(prepared, str(H1_LOG), str(H1_DEVICE))
        assert excinfo.value.stage == "parse"
        assert excinfo.value.failure_class == "WRONG_RUNTIME"

    def test_a_loud_failure_leaves_the_run_retryable(self, tmp_path):
        root = store.ensure_layout(tmp_path / "evidence")
        provider = ManualRuntimeEvidence("vllm", "op", LocalDeviceState())
        lifecycle = ManualPrpLifecycle(root, provider)
        prepared = lifecycle.prepare(copy.deepcopy(load_snapshot()))
        with pytest.raises(IngestError):
            lifecycle.attach_evidence(prepared, str(H1_LOG), str(H1_DEVICE))
        manifest = store.read_manifest(prepared.bundle_path)
        assert manifest["run_state"] == "AWAITING_MANUAL_LAUNCH"


class TestCliSelectsTheRuntimeFamily:
    """The CLI must parse with the run's own family, not the vLLM default."""

    def write_snapshot(self, tmp_path):
        path = tmp_path / "snapshot.json"
        path.write_text(json.dumps(load_snapshot()), encoding="utf-8")
        return path

    def invoke(self, argv, root, monkeypatch, out):
        import Gepetto.E3.gate.cli as cli

        monkeypatch.setattr(cli, "resolve_root", lambda *a, **k: root)
        return cli.main(argv, stdout=out)

    def test_full_cli_cycle_reaches_ready_and_prints_the_gap(self, tmp_path, monkeypatch, capsys):
        import io

        root = store.ensure_layout(tmp_path / "evidence")
        snap = self.write_snapshot(tmp_path)
        out = io.StringIO()
        assert self.invoke(["prepare-prp", str(snap)], root, monkeypatch, out) == 0
        run_event_id = out.getvalue().strip().splitlines()[-1].split()[-1]

        out = io.StringIO()
        code = self.invoke(
            ["attach-evidence", run_event_id, str(H1_LOG), str(H1_DEVICE)], root, monkeypatch, out
        )
        text = out.getvalue()
        assert code == 0
        assert f"RESULT READY {run_event_id}" in text
        assert "LEGITIMATELY_ABSENT" in text  # the gap prints verbatim


class TestCliInvalidPrintsReasonsAndGaps:
    """Finding: INVALID output must print invalid_reasons + observability_gaps, not 'evidence gate'."""

    def test_invalid_output_prints_reasons_verbatim(self, tmp_path, monkeypatch):
        import io

        import Gepetto.E3.gate.cli as cli

        root = store.ensure_layout(tmp_path / "evidence")
        # A snapshot whose expected backend cannot match, forcing a populated INVALID.
        snap = copy.deepcopy(load_snapshot())
        snap["subject_descriptor"]["expected_backend"] = "cuda_graph"
        snap_path = tmp_path / "snapshot.json"
        snap_path.write_text(json.dumps(snap), encoding="utf-8")

        monkeypatch.setattr(cli, "resolve_root", lambda *a, **k: root)
        out = io.StringIO()
        cli.main(["prepare-prp", str(snap_path)], stdout=out)
        run_event_id = out.getvalue().strip().splitlines()[-1].split()[-1]

        out = io.StringIO()
        code = cli.main(["attach-evidence", run_event_id, str(H1_LOG), str(H1_DEVICE)], stdout=out)
        text = out.getvalue()
        assert code == 0
        assert f"RESULT INVALID {run_event_id}" in text
        assert "BACKEND_SUBSTITUTION" in text
        assert "evidence gate" not in text


class TestFixtureFrozen:
    def test_h1_full_log_bytes_are_pinned(self):
        import hashlib

        digest = hashlib.sha256(H1_LOG.read_bytes()).hexdigest()
        assert digest == "c63030768a4cb9aedc291e778834281c68c01f4192e5194df09ef0bc740afad4"
