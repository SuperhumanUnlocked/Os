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

    def test_status_no_longer_routes_through_the_driver(self, tmp_path, monkeypatch):
        """After the read cutover `status` answers from the ledger, so the lifecycle
        driver is not consulted at all. Its ledger-side behaviour lives in
        test_ledger_cutover.py::TestReadCutover."""
        driver = FakeDriver()
        out = io.StringIO()
        # Same idiom as `run()`: without it `status` resolves the machine's configured root
        # and `ensure_layout` creates it, which also made EXIT_CONFIG mean the wrong thing.
        monkeypatch.setattr(
            cli, "resolve_root", lambda *a, **k: ensure_layout(tmp_path / "evidence")
        )
        code = cli.main(
            ["status", "--db", str(tmp_path / "absent.db")],
            driver_factory=lambda *a, **k: driver,
            stdout=out,
        )
        assert code == cli.EXIT_CONFIG
        assert driver.calls == []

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
            "ingest-pending",
            "reconcile",
            "campaign",
            "catalog",
            "observe",
            "descriptor",
            "export",
            "ledger-status",
            "verify",
            "restore",
            "evidence-root-cutover",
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


# TestStatusRendering retired at the read cutover: `status` no longer renders scan
# classifications from the file store. The ledger-backed rendering (states, verdicts,
# identity, empty store) is covered by test_ledger_cutover.py::TestReadCutover.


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

        # The lifecycle write path is what this test exists for. Listing the result is no
        # longer part of it: `status` reads the ledger, and a bundle reaches the ledger by
        # ingestion, not by being written to the file store.
        assert (root / "completed").is_dir()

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


class TestInFlightStatus:
    """`status` gains one file-read leg; everything else it prints stays ledger-backed."""

    def ledger_and_root(self, tmp_path):
        from Gepetto.E3.llmac.ledger import bundles as bnd

        from . import ledger_test_support as lts

        gate = lts.build_gate(tmp_path / "gate")
        db = lts.ledger_db(tmp_path)
        bnd.ingest_bundles(db, gate["root"])
        return db, gate, lts

    def invoke(self, db, root, monkeypatch):
        out = io.StringIO()
        monkeypatch.setattr(cli, "resolve_root", lambda *a, **k: root)
        code = cli.main(["status", "--db", str(db)], stdout=out)
        return code, out.getvalue()

    def block(self, text):
        return text.split("IN-FLIGHT (files, not ledger)")[1]

    def test_an_all_finalized_root_prints_none(self, tmp_path, monkeypatch):
        db, gate, _ = self.ledger_and_root(tmp_path)
        code, text = self.invoke(db, gate["root"], monkeypatch)
        assert code == cli.EXIT_OK
        assert "IN-FLIGHT (files, not ledger)" in text
        assert self.block(text).strip().splitlines()[0] == "none"

    def test_a_working_bundle_is_listed_with_its_state_and_subject(self, tmp_path, monkeypatch):
        db, gate, lts = self.ledger_and_root(tmp_path)
        working = lts.add_working_bundle(gate["root"], run_state="RUNNING")
        code, text = self.invoke(db, gate["root"], monkeypatch)
        assert code == cli.EXIT_OK
        block = self.block(text)
        assert working["run_event_id"] in block
        assert "RUNNING" in block
        assert lts.GATE_SUBJECT[:16] in block

    def test_the_block_is_labeled_as_files_not_ledger(self, tmp_path, monkeypatch):
        db, gate, lts = self.ledger_and_root(tmp_path)
        lts.add_working_bundle(gate["root"])
        _, text = self.invoke(db, gate["root"], monkeypatch)
        # The label is the whole point: a reader must not mistake it for a ledger row.
        assert "IN-FLIGHT (files, not ledger)" in text
        assert text.index("RUN_EVENT_ID") < text.index("IN-FLIGHT (files, not ledger)")

    def test_the_ledger_rows_are_unchanged_by_an_in_flight_bundle(self, tmp_path, monkeypatch):
        db, gate, lts = self.ledger_and_root(tmp_path)
        _, before = self.invoke(db, gate["root"], monkeypatch)
        lts.add_working_bundle(gate["root"])
        _, after = self.invoke(db, gate["root"], monkeypatch)
        head = lambda text: text.split("IN-FLIGHT (files, not ledger)")[0]
        assert head(after) == head(before)

    def test_an_empty_ledger_still_reports_in_flight(self, tmp_path, monkeypatch):
        from . import ledger_test_support as lts

        from Gepetto.E3.llmac.evidence import ensure_layout

        root = ensure_layout(tmp_path / "evidence")
        db = lts.ledger_db(tmp_path)
        working = lts.add_working_bundle(root)
        code, text = self.invoke(db, root, monkeypatch)
        assert code == cli.EXIT_OK
        assert "no runs found" in text
        assert working["run_event_id"] in self.block(text)


class TestCatalogAdmitDefault:
    """`--admit` empty is now the strict read; OPERATOR_INTERIM restores the old one."""

    def seeded(self, tmp_path):
        from Gepetto.E3.llmac.ledger import catalog as cat
        from Gepetto.E3.llmac.ledger import events as ev

        from . import ledger_test_support as lts

        db = lts.ledger_db(tmp_path)
        result = cat.author_entry(
            db, catalog_entry_id="scenario-demo-fc", entry_version="v1",
            entry_kind=cat.ENTRY_KIND_CATALOG, body={"probe": "fc"},
            authority_ref=ev.AUTHORITY_OPERATOR_INTERIM, operation_id="op-1",
            recorded_at="2026-07-30T12:00:00+00:00",
        )
        return db, result.entry.binding_ref

    def resolve(self, db, ref, *extra):
        out = io.StringIO()
        code = cli.main(["catalog", "resolve", ref, "--db", str(db), *extra], stdout=out)
        return code, out.getvalue()

    def test_empty_admit_refuses_a_sentinel_rooted_entry(self, tmp_path):
        db, ref = self.seeded(tmp_path)
        code, text = self.resolve(db, ref)
        assert code == cli.EXIT_FAILED
        assert "REFUSED CATALOG_UNAUTHORIZED" in text

    def test_explicit_operator_interim_resolves_it(self, tmp_path):
        db, ref = self.seeded(tmp_path)
        code, text = self.resolve(db, ref, "--admit", "OPERATOR_INTERIM")
        assert code == cli.EXIT_OK
        assert "RESULT RESOLVED" in text
        assert "scenario-demo-fc@v1" in text

    def test_the_admit_help_names_the_opt_in(self):
        from Gepetto.E3.llmac.ledger import catalog as cat

        action = self.admit_action(cli.build_parser())
        assert action.default == []
        assert "OPERATOR_INTERIM" in action.help
        assert cat.DEFAULT_ADMISSIBLE_SCHEMES == (cat.ev.SCHEME_CATALOG,)

    def admit_action(self, parser):
        catalog = [a for a in parser._actions if a.dest == "command"][0].choices["catalog"]
        resolve = [a for a in catalog._actions if a.dest == "catalog_command"][0].choices["resolve"]
        return [a for a in resolve._actions if a.dest == "admit"][0]
