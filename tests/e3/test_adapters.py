import copy
import dataclasses
import json
from pathlib import Path

import pytest

from Gepetto.E3.llmac.adapters.file_audit_outbox import AUDIT_LOG_NAME, FileAuditOutbox
from Gepetto.E3.llmac.adapters.local_device_state import LocalDeviceState
from Gepetto.E3.llmac.adapters.manual_prp_lifecycle import ManualPrpLifecycle
from Gepetto.E3.llmac.adapters.manual_runtime_evidence import (
    DEVICE_STATE_NAME,
    INIT_LOG_NAME,
    ManualRuntimeEvidence,
)
from Gepetto.E3.llmac.evidence import RAW_DIR_NAME, ensure_layout, read_manifest, scan
from Gepetto.E3.llmac.ports.audit import (
    AUDIT_EVENT_DTOS,
    AUDIT_EVENT_TYPES,
    AssessmentCompleted,
    AssessmentStarted,
    AuditContractError,
    AuditEventPort,
    RunCompleted,
    RunInvalid,
    RuntimeStartRequested,
)
from Gepetto.E3.llmac.ports.device_state import DeviceStateError, DeviceStatePort
from Gepetto.E3.llmac.ports.lifecycle import LifecycleError, ManualPrpLifecyclePort
from Gepetto.E3.llmac.ports.runtime_evidence import (
    EVIDENCE_ACQUISITION_MANUAL_VERIFIED,
    RuntimeEvidencePort,
)
from .snapshot_builders import MARLIN_REVISION, build_snapshot, rederive

FIXTURES = Path(__file__).parent / "fixtures" / "prp_init_logs"
MARLIN = FIXTURES / "vllm-26.06-marlin.log"
SERVED = FIXTURES / "trtllm-rc21-served.log"


def device_state_file(tmp_path, device_id="spark-node"):
    path = tmp_path / "device-state.json"
    path.write_text(
        json.dumps(
            {
                "device_id": device_id,
                "captured_at": "2026-07-20T09:00:00Z",
                "capture_command": "nvidia-smi --query-gpu=temperature.gpu --format=csv",
                "readings": {"gpu_temp_c": 41},
            }
        ),
        encoding="utf-8",
    )
    return path


def vllm_snapshot():
    candidate = copy.deepcopy(build_snapshot())
    candidate["subject_descriptor"].update(
        {
            "expected_backend": "MARLIN",
            "expected_parser": "qwen3_coder",
            "model_revision": MARLIN_REVISION,
        }
    )
    return rederive(candidate)


def lifecycle(tmp_path, family="vllm", audit=None):
    root = ensure_layout(tmp_path / "evidence")
    provider = ManualRuntimeEvidence(family, "docker logs prp-b1", LocalDeviceState())
    return root, ManualPrpLifecycle(root, provider, audit_port=audit, clock=lambda: "2026-07-20T09:00:00Z")


class TestProtocolConformance:
    def test_lifecycle_adapter_satisfies_its_port(self, tmp_path):
        _, adapter = lifecycle(tmp_path)
        assert isinstance(adapter, ManualPrpLifecyclePort)

    def test_evidence_adapter_satisfies_its_port(self):
        assert isinstance(ManualRuntimeEvidence("vllm", "cmd"), RuntimeEvidencePort)

    def test_audit_adapter_satisfies_its_port(self, tmp_path):
        assert isinstance(FileAuditOutbox(tmp_path), AuditEventPort)

    def test_device_state_adapter_satisfies_its_port(self):
        assert isinstance(LocalDeviceState(), DeviceStatePort)

    def test_unknown_runtime_family_is_rejected(self):
        with pytest.raises(ValueError, match="unknown runtime family"):
            ManualRuntimeEvidence("llama.cpp", "cmd")


class TestLifecycleFlow:
    def test_prepare_creates_the_bundle_before_any_launch(self, tmp_path):
        root, adapter = lifecycle(tmp_path)
        prepared = adapter.prepare(vllm_snapshot())
        bundle = Path(prepared.bundle_path)
        assert bundle.is_dir()
        assert read_manifest(bundle)["run_state"] == "AWAITING_MANUAL_LAUNCH"

    def test_launch_instruction_references_a_procedure_not_a_command(self, tmp_path):
        _, adapter = lifecycle(tmp_path)
        instruction = adapter.prepare(vllm_snapshot()).instruction
        assert instruction.launch_reference == "PRP-2026-07-20-b4"
        for shell_char in [";", "|", "&", "$", "`", ">", " "]:
            assert shell_char not in instruction.launch_reference

    def test_full_flow_reaches_ready_then_completed(self, tmp_path):
        root, adapter = lifecycle(tmp_path)
        prepared = adapter.prepare(vllm_snapshot())
        attached = adapter.attach_evidence(prepared, str(MARLIN), str(device_state_file(tmp_path)))
        assert attached.run_state == "READY"
        assert attached.run_validity == "VALID"
        executed = adapter.execute(prepared)
        assert executed.run_state == "COMPLETED"
        assert Path(executed.bundle_path).parts[-4] == "completed"

    def test_completed_bundle_passes_the_scan(self, tmp_path):
        root, adapter = lifecycle(tmp_path)
        prepared = adapter.prepare(vllm_snapshot())
        adapter.attach_evidence(prepared, str(MARLIN), str(device_state_file(tmp_path)))
        adapter.execute(prepared)
        assert [f["classification"] for f in scan(root)] == ["COMPLETED"]

    def test_backend_substitution_yields_invalid(self, tmp_path):
        root, adapter = lifecycle(tmp_path)
        candidate = vllm_snapshot()
        candidate["subject_descriptor"]["expected_backend"] = "VLLM_CUTLASS"
        rederive(candidate)
        prepared = adapter.prepare(candidate)
        attached = adapter.attach_evidence(prepared, str(MARLIN), str(device_state_file(tmp_path)))
        assert attached.run_state == "INVALID"
        assert "BACKEND_SUBSTITUTION" in attached.invalid_reasons

    def test_parser_substitution_yields_invalid(self, tmp_path):
        root, adapter = lifecycle(tmp_path)
        candidate = vllm_snapshot()
        candidate["subject_descriptor"]["expected_parser"] = "hermes"
        rederive(candidate)
        prepared = adapter.prepare(candidate)
        attached = adapter.attach_evidence(prepared, str(MARLIN), str(device_state_file(tmp_path)))
        assert attached.run_state == "INVALID"
        assert "BACKEND_SUBSTITUTION" in attached.invalid_reasons

    def test_invalid_manifest_records_the_reasons(self, tmp_path):
        root, adapter = lifecycle(tmp_path)
        candidate = vllm_snapshot()
        candidate["subject_descriptor"]["expected_backend"] = "EMULATION"
        rederive(candidate)
        prepared = adapter.prepare(candidate)
        adapter.attach_evidence(prepared, str(MARLIN), str(device_state_file(tmp_path)))
        manifest = read_manifest(prepared.bundle_path)
        assert manifest["run_state"] == "INVALID"
        assert "BACKEND_SUBSTITUTION" in manifest["invalid_reasons"]

    def test_execute_requires_ready(self, tmp_path):
        root, adapter = lifecycle(tmp_path)
        prepared = adapter.prepare(vllm_snapshot())
        with pytest.raises(LifecycleError, match="requires READY"):
            adapter.execute(prepared)

    def test_evidence_cannot_be_attached_twice(self, tmp_path):
        root, adapter = lifecycle(tmp_path)
        prepared = adapter.prepare(vllm_snapshot())
        adapter.attach_evidence(prepared, str(MARLIN), str(device_state_file(tmp_path)))
        with pytest.raises(LifecycleError, match="awaiting launch"):
            adapter.attach_evidence(prepared, str(MARLIN), str(device_state_file(tmp_path)))


class TestAttachAtomicity:
    """A2 — attach validates everything BEFORE any transition; a failure is retryable."""

    def prepared_run(self, tmp_path):
        root, adapter = lifecycle(tmp_path)
        return root, adapter, adapter.prepare(vllm_snapshot())

    def test_missing_init_log_leaves_state_unchanged(self, tmp_path):
        root, adapter, prepared = self.prepared_run(tmp_path)
        with pytest.raises(FileNotFoundError):
            adapter.attach_evidence(prepared, str(tmp_path / "absent.log"), device_state_file(tmp_path))
        assert read_manifest(prepared.bundle_path)["run_state"] == "AWAITING_MANUAL_LAUNCH"

    def test_missing_device_state_leaves_state_unchanged(self, tmp_path):
        root, adapter, prepared = self.prepared_run(tmp_path)
        with pytest.raises(FileNotFoundError):
            adapter.attach_evidence(prepared, str(MARLIN), str(tmp_path / "absent.json"))
        assert read_manifest(prepared.bundle_path)["run_state"] == "AWAITING_MANUAL_LAUNCH"

    def test_malformed_device_state_leaves_state_unchanged(self, tmp_path):
        from Gepetto.E3.llmac.ports.device_state import DeviceStateError

        root, adapter, prepared = self.prepared_run(tmp_path)
        bad = tmp_path / "bad.json"
        bad.write_text("{not json", encoding="utf-8")
        with pytest.raises(DeviceStateError):
            adapter.attach_evidence(prepared, str(MARLIN), str(bad))
        assert read_manifest(prepared.bundle_path)["run_state"] == "AWAITING_MANUAL_LAUNCH"

    def test_wrong_runtime_log_leaves_state_unchanged(self, tmp_path):
        from Gepetto.E3.llmac.ports.runtime_evidence import IngestError

        root, adapter = lifecycle(tmp_path, family="trtllm")  # trtllm parser, vLLM log
        prepared = adapter.prepare(vllm_snapshot())
        with pytest.raises(IngestError):
            adapter.attach_evidence(prepared, str(MARLIN), device_state_file(tmp_path))
        assert read_manifest(prepared.bundle_path)["run_state"] == "AWAITING_MANUAL_LAUNCH"

    def test_a_second_attach_succeeds_after_a_failed_one(self, tmp_path):
        root, adapter, prepared = self.prepared_run(tmp_path)
        with pytest.raises(FileNotFoundError):
            adapter.attach_evidence(prepared, str(tmp_path / "absent.log"), device_state_file(tmp_path))
        # The run was never advanced, so a correct retry works.
        result = adapter.attach_evidence(prepared, str(MARLIN), device_state_file(tmp_path))
        assert result.run_state == "READY"


class TestPrpOnlyGuard:
    def test_qualification_eligible_snapshot_is_rejected(self, tmp_path):
        _, adapter = lifecycle(tmp_path)
        candidate = vllm_snapshot()
        candidate["qualification_eligible"] = True
        with pytest.raises(Exception) as excinfo:
            adapter.prepare(candidate)
        assert "qualification_eligible" in str(excinfo.value) or "PRP" in str(excinfo.value)

    def test_invalid_snapshot_never_creates_a_bundle(self, tmp_path):
        root, adapter = lifecycle(tmp_path)
        candidate = vllm_snapshot()
        del candidate["context_cap"]
        with pytest.raises(Exception):
            adapter.prepare(candidate)
        assert scan(root) == []


class TestTrtDetectionKeysOffRuntimeFamily:
    """Fixed: family is declared, so a backend NAME containing 'trtllm' no longer misfires."""

    def test_vllm_backend_named_flashinfer_trtllm_is_not_a_trt_subject(self):
        from Gepetto.E3.llmac.subjects import validate_snapshot

        candidate = vllm_snapshot()
        candidate["subject_descriptor"]["expected_backend"] = "FLASHINFER_TRTLLM"
        rederive(candidate)
        assert validate_snapshot(candidate) is not None

    def test_declared_trtllm_family_still_requires_dual_identity(self):
        from Gepetto.E3.llmac.subjects import SubjectValidationError, validate_snapshot

        candidate = vllm_snapshot()
        candidate["subject_descriptor"]["runtime_family"] = "trtllm"
        rederive(candidate)
        with pytest.raises(SubjectValidationError, match="dual identity"):
            validate_snapshot(candidate)

    def test_image_tag_alone_no_longer_implies_trt(self):
        from Gepetto.E3.llmac.subjects import validate_snapshot

        candidate = vllm_snapshot()
        candidate["subject_descriptor"]["runtime_image_tag"] = "tensorrt-llm-adjacent:26.06"
        rederive(candidate)
        assert validate_snapshot(candidate) is not None


class TestTrtllmThroughTheLifecycle:
    def trt_snapshot(self):
        candidate = copy.deepcopy(build_snapshot())
        candidate["subject_descriptor"].update(
            {
                "runtime_family": "trtllm",
                "runtime_image_tag": "trtllm-rc21",
                "runtime_image_digest": "sha256:bbbb",
                "container_release": "26.04",
                "trtllm_version": "1.3.0rc21",
                "expected_backend": "PyTorch",
                "expected_parser": "qwen3_coder",
                "model_revision": "16426c6eb87be9e27c14cc9fb318f9c7a5f8588c",
            }
        )
        return rederive(candidate)

    def test_legitimately_absent_parser_is_not_read_as_substitution(self, tmp_path):
        root, adapter = lifecycle(tmp_path, family="trtllm")
        prepared = adapter.prepare(self.trt_snapshot())
        attached = adapter.attach_evidence(
            prepared, str(SERVED), str(device_state_file(tmp_path))
        )
        assert "BACKEND_SUBSTITUTION" not in attached.invalid_reasons

    def test_trtllm_reaches_ready_with_a_confirmed_backend(self, tmp_path):
        # The re-cut execution-backend record confirms the backend outright; only the
        # tool-parser axis remains a recorded gap.
        root, adapter = lifecycle(tmp_path, family="trtllm")
        prepared = adapter.prepare(self.trt_snapshot())
        attached = adapter.attach_evidence(
            prepared, str(SERVED), str(device_state_file(tmp_path))
        )
        assert attached.run_state == "READY"
        assert attached.run_validity == "VALID"
        assert any("parser_registration" in g for g in attached.observability_gaps)
        assert not any("backend_registration" in g for g in attached.observability_gaps)

    def test_trtllm_run_completes_end_to_end(self, tmp_path):
        root, adapter = lifecycle(tmp_path, family="trtllm")
        prepared = adapter.prepare(self.trt_snapshot())
        adapter.attach_evidence(prepared, str(SERVED), str(device_state_file(tmp_path)))
        executed = adapter.execute(prepared)
        assert executed.run_state == "COMPLETED"
        assert [f["classification"] for f in scan(root)] == ["COMPLETED"]


class TestAbort:
    def test_abort_moves_the_bundle_and_records_the_reason(self, tmp_path):
        root, adapter = lifecycle(tmp_path)
        prepared = adapter.prepare(vllm_snapshot())
        result = adapter.abort(prepared, "operator cancelled")
        assert result.run_state == "ABORTED"
        assert Path(result.bundle_path).parts[-4] == "aborted"
        assert read_manifest(result.bundle_path)["abort_reason"] == "operator cancelled"

    def test_aborted_bundle_is_healthy_in_the_scan(self, tmp_path):
        root, adapter = lifecycle(tmp_path)
        prepared = adapter.prepare(vllm_snapshot())
        adapter.abort(prepared, "cancelled")
        assert [f["classification"] for f in scan(root)] == ["ABORTED"]

    def test_abort_after_completion_is_refused(self, tmp_path):
        root, adapter = lifecycle(tmp_path)
        prepared = adapter.prepare(vllm_snapshot())
        adapter.attach_evidence(prepared, str(MARLIN), str(device_state_file(tmp_path)))
        adapter.execute(prepared)
        with pytest.raises(Exception):
            adapter.abort(prepared, "too late")


class TestStatus:
    def test_status_is_scan_backed(self, tmp_path):
        root, adapter = lifecycle(tmp_path)
        prepared = adapter.prepare(vllm_snapshot())
        statuses = adapter.status()
        assert len(statuses) == 1
        assert statuses[0].run_event_id == prepared.run_event_id
        assert statuses[0].classification == "WORKING"


class TestRuntimeEvidenceProvider:
    def test_stores_both_captures_under_raw(self, tmp_path):
        root, adapter = lifecycle(tmp_path)
        prepared = adapter.prepare(vllm_snapshot())
        provider = ManualRuntimeEvidence("vllm", "docker logs prp-b1", LocalDeviceState())
        result = provider.ingest(prepared.bundle_path, str(MARLIN), str(device_state_file(tmp_path)))
        raw = Path(prepared.bundle_path) / RAW_DIR_NAME
        assert (raw / INIT_LOG_NAME).is_file()
        assert (raw / DEVICE_STATE_NAME).is_file()
        assert {f.relative_path for f in result.files} == {
            f"{RAW_DIR_NAME}/{INIT_LOG_NAME}",
            f"{RAW_DIR_NAME}/{DEVICE_STATE_NAME}",
        }

    def test_hash_is_over_the_stored_file_not_the_source(self, tmp_path):
        import hashlib

        root, adapter = lifecycle(tmp_path)
        prepared = adapter.prepare(vllm_snapshot())
        provider = ManualRuntimeEvidence("vllm", "cmd", LocalDeviceState())
        result = provider.ingest(prepared.bundle_path, str(MARLIN), str(device_state_file(tmp_path)))
        stored = Path(prepared.bundle_path) / RAW_DIR_NAME / INIT_LOG_NAME
        ref = next(f for f in result.files if f.relative_path.endswith(INIT_LOG_NAME))
        assert ref.sha256 == hashlib.sha256(stored.read_bytes()).hexdigest()
        assert ref.byte_size == stored.stat().st_size

    def test_complete_file_is_copied_not_the_extracted_lines(self, tmp_path):
        root, adapter = lifecycle(tmp_path)
        prepared = adapter.prepare(vllm_snapshot())
        provider = ManualRuntimeEvidence("vllm", "cmd", LocalDeviceState())
        provider.ingest(prepared.bundle_path, str(MARLIN), str(device_state_file(tmp_path)))
        stored = Path(prepared.bundle_path) / RAW_DIR_NAME / INIT_LOG_NAME
        assert stored.read_bytes() == MARLIN.read_bytes()

    def test_provenance_is_complete(self, tmp_path):
        root, adapter = lifecycle(tmp_path)
        prepared = adapter.prepare(vllm_snapshot())
        provider = ManualRuntimeEvidence("vllm", "docker logs prp-b1", LocalDeviceState())
        result = provider.ingest(prepared.bundle_path, str(MARLIN), str(device_state_file(tmp_path)))
        prov = result.provenance
        assert prov.evidence_acquisition == EVIDENCE_ACQUISITION_MANUAL_VERIFIED
        assert prov.capture_command == "docker logs prp-b1"
        assert prov.source_path.endswith("vllm-26.06-marlin.log")
        assert prov.captured_at == "2026-07-20T09:00:00Z"

    def test_extracted_lines_carry_line_references(self, tmp_path):
        root, adapter = lifecycle(tmp_path)
        prepared = adapter.prepare(vllm_snapshot())
        provider = ManualRuntimeEvidence("vllm", "cmd", LocalDeviceState())
        result = provider.ingest(prepared.bundle_path, str(MARLIN), str(device_state_file(tmp_path)))
        assert result.extraction.line_refs
        assert all(ref.line_number > 0 for ref in result.extraction.line_refs)

    def test_failed_extraction_raises_a_typed_ingest_error(self, tmp_path):
        # A parse failure is loud and typed — never a silent empty record.
        from Gepetto.E3.llmac.ports.runtime_evidence import IngestError

        root, adapter = lifecycle(tmp_path, family="trtllm")
        prepared = adapter.prepare(vllm_snapshot())
        provider = ManualRuntimeEvidence("trtllm", "cmd", LocalDeviceState())
        failed = FIXTURES / "trtllm-rc21.log"
        with pytest.raises(IngestError) as excinfo:
            provider.ingest(prepared.bundle_path, str(failed), str(device_state_file(tmp_path)))
        assert excinfo.value.stage == "parse"
        assert excinfo.value.failure_class == "TELEMETRY_INCOMPLETE"
        assert "model_reference" in excinfo.value.missing_fields

    def test_missing_capture_file_raises(self, tmp_path):
        root, adapter = lifecycle(tmp_path)
        prepared = adapter.prepare(vllm_snapshot())
        provider = ManualRuntimeEvidence("vllm", "cmd", LocalDeviceState())
        with pytest.raises(FileNotFoundError):
            provider.ingest(prepared.bundle_path, str(tmp_path / "nope.log"), str(device_state_file(tmp_path)))


class TestDeviceState:
    def test_reads_a_valid_capture(self, tmp_path):
        state = LocalDeviceState().capture(str(device_state_file(tmp_path)))
        assert state.device_id == "spark-node"
        assert state.readings["gpu_temp_c"] == 41

    def test_missing_file_raises(self, tmp_path):
        with pytest.raises(DeviceStateError, match="not found"):
            LocalDeviceState().capture(str(tmp_path / "absent.json"))

    def test_unparseable_file_raises(self, tmp_path):
        path = tmp_path / "bad.json"
        path.write_text("{not json", encoding="utf-8")
        with pytest.raises(DeviceStateError, match="unreadable"):
            LocalDeviceState().capture(str(path))

    @pytest.mark.parametrize("field", ["device_id", "captured_at", "capture_command"])
    def test_missing_required_field_raises(self, tmp_path, field):
        payload = json.loads(device_state_file(tmp_path).read_text(encoding="utf-8"))
        del payload[field]
        path = tmp_path / "partial.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        with pytest.raises(DeviceStateError, match=field):
            LocalDeviceState().capture(str(path))

    def test_non_object_root_raises(self, tmp_path):
        path = tmp_path / "list.json"
        path.write_text("[1,2,3]", encoding="utf-8")
        with pytest.raises(DeviceStateError, match="JSON object"):
            LocalDeviceState().capture(str(path))


class TestAuditOutbox:
    def events(self):
        return [
            AssessmentStarted("assessment_started", "t0", "s1", "c1", "corr"),
            RuntimeStartRequested("runtime_start_requested", "t1", "s1", "e1", "PRP-1", "corr"),
            RunCompleted("run_completed", "t2", "s1", "e1", "/bundle", "corr"),
            RunInvalid("run_invalid", "t3", "s1", "e1", ("BACKEND_SUBSTITUTION",), "corr"),
            AssessmentCompleted("assessment_completed", "t4", "s1", "c1", ("e1",), "corr"),
        ]

    def test_all_five_event_types_are_declared(self):
        assert len(AUDIT_EVENT_TYPES) == 5
        assert len(AUDIT_EVENT_DTOS) == 5

    def test_writes_one_line_per_event(self, tmp_path):
        outbox = FileAuditOutbox(ensure_layout(tmp_path / "evidence"))
        for event in self.events():
            outbox.emit(event)
        lines = outbox.path.read_text(encoding="utf-8").strip().splitlines()
        assert len(lines) == 5
        assert [json.loads(line)["event_type"] for line in lines] == list(AUDIT_EVENT_TYPES)

    def test_jsonl_survives_repeated_appends(self, tmp_path):
        root = ensure_layout(tmp_path / "evidence")
        for _ in range(3):
            outbox = FileAuditOutbox(root)
            for event in self.events():
                outbox.emit(event)
        assert len(FileAuditOutbox(root).read_all()) == 15

    def test_outbox_lands_in_the_layout_outbox_dir(self, tmp_path):
        root = ensure_layout(tmp_path / "evidence")
        outbox = FileAuditOutbox(root)
        outbox.emit(self.events()[0])
        assert outbox.path == root / "outbox" / AUDIT_LOG_NAME

    def test_non_dto_payloads_are_refused(self, tmp_path):
        outbox = FileAuditOutbox(ensure_layout(tmp_path / "evidence"))
        for hostile in [{"event_type": "run_completed", "score": 0.9}, "run_completed", 42, None]:
            with pytest.raises(AuditContractError, match="declared port DTOs"):
                outbox.emit(hostile)

    def test_score_fields_are_structurally_impossible(self):
        forbidden = ("score", "grade", "rating", "pass_rate", "accuracy", "outcome", "metric")
        for dto in AUDIT_EVENT_DTOS:
            names = {f.name.lower() for f in dataclasses.fields(dto)}
            assert not any(any(bad in name for bad in forbidden) for name in names), dto

    def test_dtos_are_frozen_so_a_score_cannot_be_attached(self):
        event = self.events()[0]
        with pytest.raises(dataclasses.FrozenInstanceError):
            event.score = 0.9  # type: ignore[attr-defined]

    def test_emitted_json_contains_only_declared_fields(self, tmp_path):
        outbox = FileAuditOutbox(ensure_layout(tmp_path / "evidence"))
        outbox.emit(self.events()[3])
        payload = outbox.read_all()[0]
        assert set(payload) == {f.name for f in dataclasses.fields(RunInvalid)}
