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
from Gepetto.E3.gate.parsers import trtllm_init, vllm_init
from Gepetto.E3.gate.ports.runtime_evidence import (
    EvidenceExpectation,
    ExtractionFailure,
    ExtractionResult,
    IngestError,
)

from .snapshot_builders import as_migrated, rederive

FULL_LOGS = Path(__file__).parent / "fixtures" / "prp_full_logs"
H1_LOG = FULL_LOGS / "runtime-init-trtllm-20260720T153332-h1.log"
H1_DEVICE = FULL_LOGS / "device-state-20260720T153332-h1.json"
P3_LOG = FULL_LOGS / "runtime-init-vllm-20260721T075429-p3.log"
P3_DEVICE = FULL_LOGS / "device-state-20260721T075429-p3.json"
SNAPSHOTS = Path(__file__).resolve().parents[2] / "Gepetto" / "E3" / "gate" / "snapshots" / "prp"
H1_SNAPSHOT = SNAPSHOTS / "h1-qwen332b-trtllm-toolparser-qwen3.json"
P3_SNAPSHOT = SNAPSHOTS / "p3-gemma431b-vllm-stock.json"


# The committed files are still v1; the execution door only runs the migrated form.
def load_snapshot():
    return as_migrated(json.loads(H1_SNAPSHOT.read_text(encoding="utf-8")))


def load_p3_snapshot():
    return as_migrated(json.loads(P3_SNAPSHOT.read_text(encoding="utf-8")))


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
        rederive(snap)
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


class TestDenseNoParserSubjectParses:
    """P-3: a DENSE model started with no parser flag. No MoE line can exist and
    nothing was requested, so neither absence is missing evidence."""

    def expectation(self):
        descriptor = load_p3_snapshot()["subject_descriptor"]
        return EvidenceExpectation(
            expected_backend=descriptor["expected_backend"],
            expected_parser=descriptor["expected_parser"],
        )

    def result(self):
        return vllm_init.parse(P3_LOG.read_text(encoding="utf-8", errors="replace"), self.expectation())

    def test_dense_log_yields_a_result_under_its_own_expectation(self):
        assert isinstance(self.result(), ExtractionResult)

    def test_the_same_log_fails_strict_when_no_expectation_is_supplied(self):
        # Fail-closed default: a caller that cannot say what was asked for gets the
        # strict reading, which is exactly the stage=parse failure that was reported.
        outcome = vllm_init.parse(P3_LOG.read_text(encoding="utf-8", errors="replace"))
        assert isinstance(outcome, ExtractionFailure)
        assert outcome.failure_class == "TELEMETRY_INCOMPLETE"
        assert set(outcome.missing_fields) == {"active_moe_backend", "tool_parser"}

    def test_identity_and_artifact_are_still_mandatory(self):
        r = self.result()
        assert r.runtime_version == "0.22.1+7b9cb5b7"
        assert r.container_release == "26.06"
        assert r.model_revision == "b5f38c021d5e9ac761943255d7fc07c65adace8e"

    def test_no_moe_backend_and_no_parser_were_recorded(self):
        r = self.result()
        assert r.active_moe_backend is None
        assert r.tool_parser is None

    def test_available_backend_evidence_is_still_extracted(self):
        r = self.result()
        assert r.active_linear_backend == "FlashInferCutlassNvFp4LinearKernel"
        # The enum-qualified form ("Using AttentionBackendEnum.X backend.") normalizes
        # to the same bare name as the "out of potential backends" form.
        assert r.active_attention_backend == "TRITON_ATTN"

    @pytest.mark.parametrize(
        "expected_backend,expected_parser,missing",
        [
            ("marlin", "none", "active_moe_backend"),
            ("vllm", "qwen3_coder", "tool_parser"),
        ],
    )
    def test_a_stated_expectation_is_still_mandatory_evidence(
        self, expected_backend, expected_parser, missing
    ):
        outcome = vllm_init.parse(
            P3_LOG.read_text(encoding="utf-8", errors="replace"),
            EvidenceExpectation(expected_backend=expected_backend, expected_parser=expected_parser),
        )
        assert isinstance(outcome, ExtractionFailure)
        assert outcome.failure_class == "TELEMETRY_INCOMPLETE"
        assert outcome.missing_fields == (missing,)


class TestDenseNoParserSubjectAttaches:
    def attach(self, tmp_path, snapshot=None):
        root = store.ensure_layout(tmp_path / "evidence")
        provider = ManualRuntimeEvidence("vllm", "docker logs prp-p3", LocalDeviceState())
        lifecycle = ManualPrpLifecycle(root, provider, clock=lambda: "2026-07-21T07:54:29+00:00")
        prepared = lifecycle.prepare(snapshot or load_p3_snapshot())
        return lifecycle, prepared, lifecycle.attach_evidence(prepared, str(P3_LOG), str(P3_DEVICE))

    def test_p3_attaches_clean(self, tmp_path):
        _, _, result = self.attach(tmp_path)
        assert result.run_state == "READY"
        assert result.run_validity == "VALID"
        assert result.invalid_reasons == ()

    def test_an_unrequested_parser_is_not_an_observability_gap(self, tmp_path):
        _, _, result = self.attach(tmp_path)
        assert result.observability_gaps == ()

    def test_the_family_expectation_is_confirmed_by_the_runtime_itself(self, tmp_path):
        _, prepared, _ = self.attach(tmp_path)
        manifest = store.read_manifest(prepared.bundle_path)
        assert manifest["confirmed_backend_parser"]["backend"] == "vllm"
        assert manifest["confirmed_backend_parser"]["parser"] is None

    def test_the_kernels_that_were_seen_are_still_recorded(self, tmp_path):
        _, prepared, _ = self.attach(tmp_path)
        effective = store.read_manifest(prepared.bundle_path)["effective_config_diff"]["effective"]
        assert effective["moe_backend"] is None
        assert effective["linear_backend"] == "FlashInferCutlassNvFp4LinearKernel"
        assert effective["quantization"] == "NVFP4"

    def test_no_spurious_backend_divergence_against_a_family_expectation(self, tmp_path):
        _, prepared, _ = self.attach(tmp_path)
        diff = store.read_manifest(prepared.bundle_path)["effective_config_diff"]
        assert diff["divergences"] == []

    def test_the_operator_cli_path_reaches_ready(self, tmp_path, monkeypatch):
        # The exact command pair that failed with stage=parse.
        import io

        import Gepetto.E3.gate.cli as cli

        root = store.ensure_layout(tmp_path / "evidence")
        snap = tmp_path / "p3.json"
        snap.write_text(json.dumps(load_p3_snapshot()), encoding="utf-8")
        monkeypatch.setattr(cli, "resolve_root", lambda *a, **k: root)

        out = io.StringIO()
        assert cli.main(["prepare-prp", str(snap)], stdout=out) == 0
        run_event_id = out.getvalue().strip().splitlines()[-1].split()[-1]

        out = io.StringIO()
        assert cli.main(["attach-evidence", run_event_id, str(P3_LOG), str(P3_DEVICE)], stdout=out) == 0
        assert f"RESULT READY {run_event_id}" in out.getvalue()

    def test_a_kernel_expectation_still_demands_the_kernel_line(self, tmp_path):
        # The concession is expectation-relative, not a blanket relaxation.
        snapshot = load_p3_snapshot()
        snapshot["subject_descriptor"]["expected_backend"] = "marlin"
        rederive(snapshot)
        root = store.ensure_layout(tmp_path / "evidence")
        provider = ManualRuntimeEvidence("vllm", "op", LocalDeviceState())
        lifecycle = ManualPrpLifecycle(root, provider)
        prepared = lifecycle.prepare(snapshot)
        with pytest.raises(IngestError) as excinfo:
            lifecycle.attach_evidence(prepared, str(P3_LOG), str(P3_DEVICE))
        assert excinfo.value.failure_class == "TELEMETRY_INCOMPLETE"
        assert excinfo.value.missing_fields == ("active_moe_backend",)


class TestFixtureFrozen:
    @pytest.mark.parametrize(
        "path,digest",
        [
            (H1_LOG, "c63030768a4cb9aedc291e778834281c68c01f4192e5194df09ef0bc740afad4"),
            (P3_LOG, "cd1827baefc9179d4766c09bbe1b37b993f84b36161868ba21bf842660f8164f"),
        ],
        ids=["h1-trtllm", "p3-vllm"],
    )
    def test_full_log_bytes_are_pinned(self, path, digest):
        import hashlib

        assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
