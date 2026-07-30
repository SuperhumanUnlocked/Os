import copy
import io
import json
from pathlib import Path

import pytest

from Gepetto.E3.llmac import cli
from Gepetto.E3.llmac.driver import LlmacOutcome
from Gepetto.E3.llmac.evidence import EvidenceRootError, ensure_layout
from Gepetto.E3.llmac.ports.lifecycle import LaunchInstruction, PreparedRun

from .snapshot_builders import build_snapshot, rederive

RUN_EVENT_ID = "019f807f-4c60-753f-8fc1-859348d8b18f"


class FakeDriver:
    def __init__(self, outcome=None, rows=()):
        self.outcome = outcome or LlmacOutcome("COMPLETED", RUN_EVENT_ID, "/bundle", "VALID")
        self.rows = rows
        self.calls = []

    def prepare(self, snapshot):
        self.calls.append(("prepare", snapshot))
        return PreparedRun(
            subject_id="a" * 64,
            campaign_id="b" * 64,
            run_event_id=RUN_EVENT_ID,
            bundle_path="/bundle",
            instruction=LaunchInstruction("PRP-2026-07-20-b4", "endpoint:local-8001", 600, "/bundle", RUN_EVENT_ID),
        )

    def attach(self, run_event_id, init_log, device_state):
        self.calls.append(("attach", run_event_id, init_log, device_state))
        return self.outcome

    def execute(self, run_event_id):
        self.calls.append(("execute", run_event_id))
        return self.outcome

    def abort(self, run_event_id, reason):
        self.calls.append(("abort", run_event_id, reason))
        return self.outcome

    def status(self):
        self.calls.append(("status",))
        return self.rows


class Row:
    def __init__(self, classification="WORKING", state_dir="working"):
        self.run_event_id = RUN_EVENT_ID
        self.bundle_path = f"/root/{state_dir}/{'a' * 64}/{'b' * 64}/{RUN_EVENT_ID}"
        self.state_dir = state_dir
        self.classification = classification


def run(argv, driver=None, root=None, monkeypatch=None, tmp_path=None):
    out = io.StringIO()
    driver = driver or FakeDriver()
    resolved = root or ensure_layout(tmp_path / "evidence")
    monkeypatch.setattr(cli, "resolve_root", lambda *a, **k: resolved)
    code = cli.main(argv, driver_factory=lambda *a, **k: driver, stdout=out)
    return code, out.getvalue(), driver


def snapshot_file(tmp_path):
    path = tmp_path / "snapshot.json"
    path.write_text(json.dumps(build_snapshot()), encoding="utf-8")
    return str(path)


class TestDispatch:
    def test_prepare_dispatches_and_prints_identifiers(self, tmp_path, monkeypatch):
        code, output, driver = run(
            ["prepare-prp", snapshot_file(tmp_path)], monkeypatch=monkeypatch, tmp_path=tmp_path
        )
        assert code == cli.EXIT_OK
        assert driver.calls[0][0] == "prepare"
        assert RUN_EVENT_ID in output
        assert "a" * 64 in output

    def test_prepare_prints_the_procedure_reference_never_a_shell_string(self, tmp_path, monkeypatch):
        _, output, _ = run(
            ["prepare-prp", snapshot_file(tmp_path)], monkeypatch=monkeypatch, tmp_path=tmp_path
        )
        assert "PRP-2026-07-20-b4" in output
        for shell_char in ["docker ", "|", ";", "&&", "$(", "`"]:
            assert shell_char not in output

    def test_attach_dispatches_with_both_paths(self, tmp_path, monkeypatch):
        code, _, driver = run(
            ["attach-evidence", RUN_EVENT_ID, "init.log", "device.json"],
            monkeypatch=monkeypatch,
            tmp_path=tmp_path,
        )
        assert code == cli.EXIT_OK
        assert driver.calls[0] == ("attach", RUN_EVENT_ID, "init.log", "device.json")

    def test_execute_dispatches(self, tmp_path, monkeypatch):
        code, _, driver = run(["execute-prp", RUN_EVENT_ID], monkeypatch=monkeypatch, tmp_path=tmp_path)
        assert code == cli.EXIT_OK
        assert driver.calls[0] == ("execute", RUN_EVENT_ID)

    def test_abort_dispatches_with_a_default_reason(self, tmp_path, monkeypatch):
        code, _, driver = run(["abort", RUN_EVENT_ID], monkeypatch=monkeypatch, tmp_path=tmp_path)
        assert code == cli.EXIT_OK
        assert driver.calls[0][:2] == ("abort", RUN_EVENT_ID)
        assert driver.calls[0][2]

    def test_abort_accepts_an_explicit_reason(self, tmp_path, monkeypatch):
        _, _, driver = run(
            ["abort", RUN_EVENT_ID, "--reason", "thermal"], monkeypatch=monkeypatch, tmp_path=tmp_path
        )
        assert driver.calls[0][2] == "thermal"

    def test_status_dispatches(self, tmp_path, monkeypatch):
        code, _, driver = run(["status"], monkeypatch=monkeypatch, tmp_path=tmp_path)
        assert code == cli.EXIT_OK
        assert driver.calls[0] == ("status",)

    def test_every_command_is_registered(self):
        parser = cli.build_parser()
        actions = [a for a in parser._actions if a.dest == "command"]
        assert set(actions[0].choices) == {
            "prepare-prp",
            "attach-evidence",
            "execute-prp",
            "abort",
            "status",
            "harvest-validate",
            "bridge-validate",
            "assess-replay",
            "generate-launch",
            "verify-launch",
            "project-launch",
            "ingest",
            "ingest-bundles",
            "reconcile",
            "catalog",
            "observe",
            "descriptor",
            "export",
            "ledger-status",
            "verify",
            "restore",
        }


class TestResultLine:
    def last_line(self, output):
        return output.strip().splitlines()[-1]

    def test_result_line_is_the_last_line(self, tmp_path, monkeypatch):
        _, output, _ = run(["execute-prp", RUN_EVENT_ID], monkeypatch=monkeypatch, tmp_path=tmp_path)
        assert self.last_line(output) == f"RESULT COMPLETED {RUN_EVENT_ID}"

    def test_result_line_is_machine_parsable(self, tmp_path, monkeypatch):
        _, output, _ = run(["execute-prp", RUN_EVENT_ID], monkeypatch=monkeypatch, tmp_path=tmp_path)
        prefix, state, event = self.last_line(output).split()
        assert prefix == cli.RESULT_PREFIX
        assert state == "COMPLETED"
        assert event == RUN_EVENT_ID

    def test_invalid_run_still_produces_a_result_line(self, tmp_path, monkeypatch):
        driver = FakeDriver(
            LlmacOutcome("INVALID", RUN_EVENT_ID, "/bundle", "INVALID", ("BACKEND_SUBSTITUTION",))
        )
        _, output, _ = run(
            ["execute-prp", RUN_EVENT_ID], driver=driver, monkeypatch=monkeypatch, tmp_path=tmp_path
        )
        assert self.last_line(output) == f"RESULT INVALID {RUN_EVENT_ID}"

    def test_prepare_result_line_reports_awaiting_launch(self, tmp_path, monkeypatch):
        _, output, _ = run(
            ["prepare-prp", snapshot_file(tmp_path)], monkeypatch=monkeypatch, tmp_path=tmp_path
        )
        assert self.last_line(output) == f"RESULT AWAITING_MANUAL_LAUNCH {RUN_EVENT_ID}"


class TestExitCodes:
    def test_completed_run_exits_zero(self, tmp_path, monkeypatch):
        code, _, _ = run(["execute-prp", RUN_EVENT_ID], monkeypatch=monkeypatch, tmp_path=tmp_path)
        assert code == 0

    def test_recorded_invalid_also_exits_zero(self, tmp_path, monkeypatch):
        # Finding-15 semantics: the command completed; the STATE carries the verdict.
        driver = FakeDriver(
            LlmacOutcome("INVALID", RUN_EVENT_ID, "/bundle", "INVALID", ("BACKEND_SUBSTITUTION",))
        )
        code, output, _ = run(
            ["execute-prp", RUN_EVENT_ID], driver=driver, monkeypatch=monkeypatch, tmp_path=tmp_path
        )
        assert code == 0
        assert "BACKEND_SUBSTITUTION" in output

    def test_missing_evidence_root_exits_with_the_config_code(self, monkeypatch, capsys):
        def boom(*args, **kwargs):
            raise EvidenceRootError(
                "Evidence root is not configured. Set GEPETTO_LLMAC_EVIDENCE_ROOT to an absolute path."
            )

        monkeypatch.setattr(cli, "resolve_root", boom)
        code = cli.main(["status"], driver_factory=lambda *a, **k: FakeDriver())
        assert code == cli.EXIT_CONFIG
        assert code != 0
        assert "GEPETTO_LLMAC_EVIDENCE_ROOT" in capsys.readouterr().err

    def test_a_driver_defect_exits_nonzero(self, tmp_path, monkeypatch, capsys):
        class Exploding(FakeDriver):
            def execute(self, run_event_id):
                raise RuntimeError("driver defect")

        code, _, _ = run(
            ["execute-prp", RUN_EVENT_ID], driver=Exploding(), monkeypatch=monkeypatch, tmp_path=tmp_path
        )
        assert code == cli.EXIT_FAILED
        assert "driver defect" in capsys.readouterr().err

    def test_a_missing_snapshot_file_exits_nonzero(self, tmp_path, monkeypatch):
        code, _, _ = run(
            ["prepare-prp", str(tmp_path / "absent.json")], monkeypatch=monkeypatch, tmp_path=tmp_path
        )
        assert code == cli.EXIT_FAILED

    def test_an_unknown_command_exits_with_a_usage_code(self):
        with pytest.raises(SystemExit) as excinfo:
            cli.main(["not-a-command"])
        assert excinfo.value.code == cli.EXIT_USAGE

    def test_no_command_exits_with_a_usage_code(self):
        with pytest.raises(SystemExit) as excinfo:
            cli.main([])
        assert excinfo.value.code == cli.EXIT_USAGE


class TestStatusRendering:
    def test_empty_store_reports_no_runs(self, tmp_path, monkeypatch):
        _, output, _ = run(["status"], driver=FakeDriver(rows=()), monkeypatch=monkeypatch, tmp_path=tmp_path)
        assert "no runs found" in output
        assert output.strip().splitlines()[-1] == "RESULT EMPTY -"

    @pytest.mark.parametrize(
        "classification,state_dir",
        [("WORKING", "working"), ("COMPLETED", "completed"), ("ABORTED", "aborted"), ("CORRUPT", "working")],
    )
    def test_each_scan_state_renders(self, tmp_path, monkeypatch, classification, state_dir):
        driver = FakeDriver(rows=(Row(classification, state_dir),))
        _, output, _ = run(["status"], driver=driver, monkeypatch=monkeypatch, tmp_path=tmp_path)
        row = next(line for line in output.splitlines() if RUN_EVENT_ID in line)
        # STATE is the scan classification; the redundant state_dir column was dropped.
        assert classification in row
        assert row.count(classification) == 1

    def test_header_row_is_present(self, tmp_path, monkeypatch):
        driver = FakeDriver(rows=(Row(),))
        _, output, _ = run(["status"], driver=driver, monkeypatch=monkeypatch, tmp_path=tmp_path)
        assert "RUN_EVENT_ID" in output and "STATE" in output and "VERDICT" in output


class TestRealEndToEnd:
    """No mocked driver: the actual adapters, over a tmp evidence root, across
    separate main() calls — the resumability the CLI exists to provide."""

    FIXTURE = Path(__file__).parent / "fixtures" / "prp_init_logs" / "vllm-26.06-marlin.log"

    def setup_files(self, tmp_path):
        from .snapshot_builders import MARLIN_REVISION

        snapshot = copy.deepcopy(build_snapshot())
        snapshot["subject_descriptor"].update(
            {
                "expected_backend": "MARLIN",
                "expected_parser": "qwen3_coder",
                "model_revision": MARLIN_REVISION,
            }
        )
        rederive(snapshot)
        snap = tmp_path / "snapshot.json"
        snap.write_text(json.dumps(snapshot), encoding="utf-8")
        device = tmp_path / "device-state.json"
        device.write_text(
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
        return snap, device

    def invoke(self, argv, root, monkeypatch):
        out = io.StringIO()
        monkeypatch.setattr(cli, "resolve_root", lambda *a, **k: root)
        code = cli.main(argv, stdout=out)
        return code, out.getvalue()

    def test_prepare_attach_execute_across_separate_invocations(self, tmp_path, monkeypatch):
        root = ensure_layout(tmp_path / "evidence")
        snap, device = self.setup_files(tmp_path)

        code, output = self.invoke(["prepare-prp", str(snap)], root, monkeypatch)
        assert code == 0
        run_event_id = output.strip().splitlines()[-1].split()[-1]

        code, output = self.invoke(
            ["attach-evidence", run_event_id, str(self.FIXTURE), str(device)], root, monkeypatch
        )
        assert code == 0
        assert f"RESULT READY {run_event_id}" in output

        code, output = self.invoke(["execute-prp", run_event_id], root, monkeypatch)
        assert code == 0
        assert f"RESULT COMPLETED {run_event_id}" in output

        code, output = self.invoke(["status"], root, monkeypatch)
        assert code == 0
        assert run_event_id in output
        assert "COMPLETED" in output

    def test_status_shows_classification_and_verdict_without_duplication(self, tmp_path, monkeypatch):
        root = ensure_layout(tmp_path / "evidence")
        snap, device = self.setup_files(tmp_path)
        _, output = self.invoke(["prepare-prp", str(snap)], root, monkeypatch)
        run_event_id = output.strip().splitlines()[-1].split()[-1]
        _, output = self.invoke(["status"], root, monkeypatch)
        row = next(line for line in output.splitlines() if run_event_id in line)
        assert "WORKING" in row
        assert row.count("WORKING") == 1

    def test_abort_path_end_to_end(self, tmp_path, monkeypatch):
        root = ensure_layout(tmp_path / "evidence")
        snap, _ = self.setup_files(tmp_path)
        _, output = self.invoke(["prepare-prp", str(snap)], root, monkeypatch)
        run_event_id = output.strip().splitlines()[-1].split()[-1]
        code, output = self.invoke(["abort", run_event_id, "--reason", "thermal"], root, monkeypatch)
        assert code == 0
        assert f"RESULT ABORTED {run_event_id}" in output
        assert "thermal" in output

    def test_audit_outbox_records_the_run(self, tmp_path, monkeypatch):
        root = ensure_layout(tmp_path / "evidence")
        snap, device = self.setup_files(tmp_path)
        _, output = self.invoke(["prepare-prp", str(snap)], root, monkeypatch)
        run_event_id = output.strip().splitlines()[-1].split()[-1]
        self.invoke(["attach-evidence", run_event_id, str(self.FIXTURE), str(device)], root, monkeypatch)
        self.invoke(["execute-prp", run_event_id], root, monkeypatch)

        lines = (root / "outbox" / "audit-events.jsonl").read_text(encoding="utf-8").strip().splitlines()
        assert [json.loads(line)["event_type"] for line in lines] == [
            "assessment_started",
            "runtime_start_requested",
            "run_completed",
            "assessment_completed",
        ]

    def test_unknown_run_event_id_exits_nonzero(self, tmp_path, monkeypatch):
        root = ensure_layout(tmp_path / "evidence")
        code, _ = self.invoke(["execute-prp", RUN_EVENT_ID], root, monkeypatch)
        assert code == cli.EXIT_FAILED


class TestEntryPoint:
    def test_main_module_delegates_to_cli_main(self):
        source = (Path(cli.__file__).parent / "__main__.py").read_text(encoding="utf-8")
        assert "from Gepetto.E3.llmac.cli import main" in source
        assert "sys.exit(main())" in source


class TestEvidenceRootResolution:
    """The CLI must read the config layer, not only the ENV key (concept 3.5)."""

    def test_config_layer_value_resolves(self, tmp_path, monkeypatch):
        target = tmp_path / "from_config"
        monkeypatch.setattr(cli, "load_config", lambda: {"paths": {"llmac_evidence_root": str(target)}})
        root = cli.resolve_root(env={})
        assert root == target
        assert (root / "working").is_dir()

    def test_config_layer_is_wired_into_main(self, tmp_path, monkeypatch):
        target = tmp_path / "from_config"
        monkeypatch.setattr(cli, "load_config", lambda: {"paths": {"llmac_evidence_root": str(target)}})
        monkeypatch.delenv("GEPETTO_LLMAC_EVIDENCE_ROOT", raising=False)
        code = cli.main(["status"], driver_factory=lambda *a, **k: FakeDriver(rows=()))
        assert code == cli.EXIT_OK

    def test_env_key_still_resolves_when_config_is_empty(self, tmp_path, monkeypatch):
        target = tmp_path / "from_env"
        monkeypatch.setattr(cli, "load_config", lambda: {})
        root = cli.resolve_root(env={"GEPETTO_LLMAC_EVIDENCE_ROOT": str(target)})
        assert root == target
        assert (root / "working").is_dir()

    def test_neither_source_raises_naming_both(self, monkeypatch):
        monkeypatch.setattr(cli, "load_config", lambda: {})
        with pytest.raises(EvidenceRootError) as ei:
            cli.resolve_root(env={})
        message = str(ei.value)
        assert "GEPETTO_LLMAC_EVIDENCE_ROOT" in message
        assert "paths.llmac_evidence_root" in message
