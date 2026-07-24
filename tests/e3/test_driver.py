import copy
import json
from pathlib import Path

import pytest

from Gepetto.E3.llmac.adapters.local_device_state import LocalDeviceState
from Gepetto.E3.llmac.adapters.manual_prp_lifecycle import ManualPrpLifecycle
from Gepetto.E3.llmac.adapters.manual_runtime_evidence import ManualRuntimeEvidence
from Gepetto.E3.llmac.client import ReadinessResult
from Gepetto.E3.llmac.driver import DriverError, LlmacDriver, LlmacOutcome
from Gepetto.E3.llmac.evidence import ensure_layout, read_manifest, scan
from Gepetto.E3.llmac.ports.audit import AUDIT_EVENT_TYPES, AuditEventPort
from Gepetto.E3.llmac.ports.lifecycle import ManualPrpLifecyclePort

from .identity_fakes import IdentityAwareClient, StubResult, served_name
from .snapshot_builders import MARLIN_REVISION, build_snapshot, rederive

FIXTURES = Path(__file__).parent / "fixtures" / "prp_init_logs"
MARLIN = FIXTURES / "vllm-26.06-marlin.log"


class RecordingAudit:
    def __init__(self):
        self.events = []

    def emit(self, event):
        self.events.append(event)

    @property
    def types(self):
        return [e.event_type for e in self.events]


class FakeClient(IdentityAwareClient):
    def __init__(self, ready=True, carried="content", served_model_name="", **kwargs):
        # Defaults to the name this file's subject actually carries, so the happy path
        # exercises a runtime that advertises and resolves the right id.
        super().__init__(
            served_model_name=served_model_name or served_name(vllm_snapshot()),
            ready=ready,
            **kwargs,
        )
        self.carried = carried
        self.calls = []

    def poll_readiness(self, url, budget_s):
        self.calls.append(("readiness", url, budget_s))
        return super().poll_readiness(url, budget_s)

    def probe(self, url, payload):
        self.calls.append(("probe", url, payload))
        result = super().probe(url, payload)
        result.carried_by = self.carried
        return result

    def _functional(self):
        return StubResult(status=200)

    @property
    def results(self):
        return _Endless(self._functional)

    @results.setter
    def results(self, _value):
        pass


class _Endless:
    """The boot probe has no script; the fake simply always answers."""

    def __init__(self, factory):
        self._factory = factory

    def pop(self, _index):
        return self._factory()


class ExplodingLifecycle:
    def prepare(self, snapshot):
        raise RuntimeError("adapter defect")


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


def vllm_snapshot(**extra):
    candidate = copy.deepcopy(build_snapshot())
    candidate["subject_descriptor"].update(
        {"expected_backend": "MARLIN", "expected_parser": "qwen3_coder", "model_revision": MARLIN_REVISION}
    )
    candidate.update(extra)
    return rederive(candidate)


def make_driver(tmp_path, client=None, audit=None):
    root = ensure_layout(tmp_path / "evidence")
    provider = ManualRuntimeEvidence("vllm", "docker logs prp-b1", LocalDeviceState())
    lifecycle = ManualPrpLifecycle(root, provider)
    driver = LlmacDriver(
        root=root,
        lifecycle=lifecycle,
        client=client,
        audit=audit,
        clock=lambda: "2026-07-20T09:00:00Z",
    )
    return root, driver


class TestProtocolConformance:
    def test_lifecycle_used_by_the_driver_satisfies_its_port(self, tmp_path):
        _, driver = make_driver(tmp_path)
        assert isinstance(driver.lifecycle, ManualPrpLifecyclePort)

    def test_recording_audit_satisfies_the_audit_port(self):
        assert isinstance(RecordingAudit(), AuditEventPort)


class TestHappyPath:
    def run_all(self, tmp_path, audit=None):
        client = FakeClient()
        root, driver = make_driver(tmp_path, client=client, audit=audit)
        snapshot = vllm_snapshot(
            readiness_url="http://127.0.0.1:8001/health",
            probe_url="http://127.0.0.1:8001/v1/chat/completions",
        )
        prepared = driver.prepare(snapshot)
        driver.attach(prepared.run_event_id, str(MARLIN), device_state_file(tmp_path))
        outcome = driver.execute(prepared.run_event_id)
        return root, driver, prepared, outcome, client

    def test_flow_reaches_completed(self, tmp_path):
        root, _, _, outcome, _ = self.run_all(tmp_path)
        assert outcome.state == "COMPLETED"
        assert [f["classification"] for f in scan(root)] == ["COMPLETED"]

    def test_readiness_uses_the_snapshot_url_and_budget(self, tmp_path):
        _, _, _, _, client = self.run_all(tmp_path)
        kind, url, budget = client.calls[0]
        assert kind == "readiness"
        assert url == "http://127.0.0.1:8001/health"
        assert budget == 600

    def test_probe_results_land_in_the_manifest(self, tmp_path):
        _, _, _, outcome, _ = self.run_all(tmp_path)
        manifest = read_manifest(outcome.bundle_path)
        probe = manifest["probe_results"][0]
        assert probe["carried_by"] == "content"
        assert probe["finish_reason"] == "stop"

    def test_metrics_are_recorded(self, tmp_path):
        _, _, _, outcome, _ = self.run_all(tmp_path)
        metrics = read_manifest(outcome.bundle_path)["measured_metrics"]
        assert metrics["readiness_polls"] == 1
        assert "probe_latency_s" in metrics

    def test_audit_sequence_is_exactly_the_five_points_in_order(self, tmp_path):
        audit = RecordingAudit()
        self.run_all(tmp_path, audit=audit)
        assert audit.types == [
            "assessment_started",
            "runtime_start_requested",
            "run_completed",
            "assessment_completed",
        ]
        assert set(audit.types) <= set(AUDIT_EVENT_TYPES)

    def test_run_invalid_is_not_emitted_on_a_clean_run(self, tmp_path):
        audit = RecordingAudit()
        self.run_all(tmp_path, audit=audit)
        assert "run_invalid" not in audit.types


class TestInvalidPath:
    def run_invalid(self, tmp_path, audit=None):
        root, driver = make_driver(tmp_path, client=FakeClient(), audit=audit)
        snapshot = vllm_snapshot()
        snapshot["subject_descriptor"]["expected_backend"] = "EMULATION"
        rederive(snapshot)
        prepared = driver.prepare(snapshot)
        outcome = driver.attach(prepared.run_event_id, str(MARLIN), device_state_file(tmp_path))
        return root, outcome

    def test_invalid_is_a_typed_result_not_an_exception(self, tmp_path):
        _, outcome = self.run_invalid(tmp_path)
        assert isinstance(outcome, LlmacOutcome)
        assert outcome.state == "INVALID"
        assert "BACKEND_SUBSTITUTION" in outcome.invalid_reasons

    def test_invalid_bundle_is_finalized_to_a_terminal_state(self, tmp_path):
        root, outcome = self.run_invalid(tmp_path)
        assert Path(outcome.bundle_path).parts[-4] == "aborted"
        assert [f["classification"] for f in scan(root)] == ["ABORTED"]

    def test_invalid_manifest_records_the_reasons(self, tmp_path):
        _, outcome = self.run_invalid(tmp_path)
        manifest = read_manifest(outcome.bundle_path)
        assert manifest["run_state"] == "INVALID"
        assert "BACKEND_SUBSTITUTION" in manifest["invalid_reasons"]

    def test_run_invalid_event_is_emitted(self, tmp_path):
        audit = RecordingAudit()
        self.run_invalid(tmp_path, audit=audit)
        assert audit.types == ["assessment_started", "runtime_start_requested", "run_invalid"]

    def test_readiness_timeout_invalidates_the_run(self, tmp_path):
        audit = RecordingAudit()
        root, driver = make_driver(tmp_path, client=FakeClient(ready=False), audit=audit)
        snapshot = vllm_snapshot(readiness_url="http://127.0.0.1:8001/health")
        prepared = driver.prepare(snapshot)
        driver.attach(prepared.run_event_id, str(MARLIN), device_state_file(tmp_path))
        outcome = driver.execute(prepared.run_event_id)
        assert outcome.state == "INVALID"
        assert "DEVICE_PRECONDITION" in outcome.invalid_reasons
        assert "run_invalid" in audit.types


class TestDefectVsContractOutcome:
    def test_an_adapter_defect_raises(self, tmp_path):
        root = ensure_layout(tmp_path / "evidence")
        driver = LlmacDriver(root=root, lifecycle=ExplodingLifecycle())
        with pytest.raises(RuntimeError, match="adapter defect"):
            driver.prepare(vllm_snapshot())

    def test_an_unknown_run_event_id_is_a_defect(self, tmp_path):
        _, driver = make_driver(tmp_path)
        with pytest.raises(DriverError, match="no bundle found"):
            driver.execute("019f807f-0000-7000-8000-000000000000")

    def test_a_validity_verdict_is_never_an_exception(self, tmp_path):
        root, driver = make_driver(tmp_path, client=FakeClient())
        snapshot = vllm_snapshot()
        snapshot["subject_descriptor"]["expected_parser"] = "hermes"
        rederive(snapshot)
        prepared = driver.prepare(snapshot)
        outcome = driver.attach(prepared.run_event_id, str(MARLIN), device_state_file(tmp_path))
        assert outcome.state == "INVALID"


class TestResumability:
    def test_each_step_resolves_the_run_from_the_store_alone(self, tmp_path):
        root, driver = make_driver(tmp_path, client=FakeClient())
        snapshot = vllm_snapshot(readiness_url="http://127.0.0.1:8001/health")
        run_event_id = driver.prepare(snapshot).run_event_id

        # A fresh driver instance, as a separate CLI invocation would build.
        _, resumed = make_driver(tmp_path, client=FakeClient())
        resumed.root = root
        resumed.lifecycle = driver.lifecycle
        resolved = resumed.resolve(run_event_id)
        assert resolved.run_event_id == run_event_id
        assert resolved.instruction.launch_reference == "PRP-2026-07-20-b4"
        assert resolved.instruction.readiness_budget == 600

    def test_abort_moves_the_run_to_aborted(self, tmp_path):
        root, driver = make_driver(tmp_path)
        prepared = driver.prepare(vllm_snapshot())
        outcome = driver.abort(prepared.run_event_id, "operator cancelled")
        assert outcome.state == "ABORTED"
        assert [f["classification"] for f in scan(root)] == ["ABORTED"]

    def test_status_is_scan_backed(self, tmp_path):
        _, driver = make_driver(tmp_path)
        driver.prepare(vllm_snapshot())
        rows = driver.status()
        assert len(rows) == 1
        assert rows[0].classification == "WORKING"


class TestNoClientConfigured:
    def test_execute_without_readiness_url_skips_the_client(self, tmp_path):
        client = FakeClient()
        root, driver = make_driver(tmp_path, client=client)
        prepared = driver.prepare(vllm_snapshot())
        driver.attach(prepared.run_event_id, str(MARLIN), device_state_file(tmp_path))
        outcome = driver.execute(prepared.run_event_id)
        assert outcome.state == "COMPLETED"
        assert client.calls == []
