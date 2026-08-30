# ---
# Header_Standard: "V1.4"
# Title: "Bootstrap Transition Capture Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Bootstrap.Tests.Capture"
# FilePath: "Gepetto/EC/bootstrap/tests/test_capture.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Unit tests for transition capture (AC5): per-service log truncation as the
#   current/last retention policy, tail extraction for the report, bootstrap
#   annotations, the campaign record, and the honest exit-code gap.
# DocID: "ec-bootstrap-test-capture-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.Bootstrap.Capture"
# DependsOn:
#   - "pip:pytest"
# ---

from __future__ import annotations

import json

from Gepetto.EC.bootstrap.capture import CaptureStore, TransitionRecord


class TestRetention:
    def test_begin_truncates_the_previous_transition(self, tmp_path):
        # Retention is current/last only: this IS the policy, not a side effect.
        store = CaptureStore(tmp_path)
        path = store.begin("access")
        path.write_text("output from the previous campaign\n", encoding="utf-8")
        store.begin("access")
        assert path.read_text(encoding="utf-8") == ""

    def test_begin_creates_the_capture_directory(self, tmp_path):
        store = CaptureStore(tmp_path / "var" / "log")
        path = store.begin("router")
        assert path.is_file()
        assert path.parent.name == "bootstrap"

    def test_each_service_gets_its_own_log(self, tmp_path):
        store = CaptureStore(tmp_path)
        assert store.log_path("access") != store.log_path("router")
        assert store.log_path("access").name == "access.log"

    def test_truncating_one_service_leaves_the_others_alone(self, tmp_path):
        store = CaptureStore(tmp_path)
        store.begin("access")
        store.note("access", "kept")
        store.begin("router")
        assert "kept" in store.log_path("access").read_text(encoding="utf-8")


class TestTail:
    def test_the_tail_is_the_last_lines_in_order(self, tmp_path):
        store = CaptureStore(tmp_path)
        store.begin("access")
        store.log_path("access").write_text(
            "\n".join(f"line {i}" for i in range(30)), encoding="utf-8"
        )
        tail = store.tail("access", lines=3)
        assert tail == ("line 27", "line 28", "line 29")

    def test_blank_lines_are_dropped(self, tmp_path):
        store = CaptureStore(tmp_path)
        store.begin("access")
        store.log_path("access").write_text("a\n\n\n  \nb\n", encoding="utf-8")
        assert store.tail("access") == ("a", "b")

    def test_a_missing_log_yields_an_empty_tail_rather_than_raising(self, tmp_path):
        assert CaptureStore(tmp_path).tail("never-started") == ()

    def test_undecodable_bytes_do_not_break_the_tail(self, tmp_path):
        store = CaptureStore(tmp_path)
        store.begin("access")
        store.log_path("access").write_bytes(b"ok\n\xff\xfe bad bytes\n")
        assert store.tail("access")


class TestNotes:
    def test_bootstrap_lines_are_prefixed_so_they_are_never_mistaken_for_service_output(
        self, tmp_path
    ):
        store = CaptureStore(tmp_path)
        store.begin("access")
        store.note("access", "argv: python -m pkg")
        assert "[bootstrap] argv: python -m pkg" in store.log_path("access").read_text(
            encoding="utf-8"
        )

    def test_notes_append_rather_than_replace(self, tmp_path):
        store = CaptureStore(tmp_path)
        store.begin("access")
        store.note("access", "first")
        store.note("access", "second")
        content = store.log_path("access").read_text(encoding="utf-8")
        assert "first" in content and "second" in content

    def test_a_note_to_an_unopened_service_still_lands(self, tmp_path):
        store = CaptureStore(tmp_path)
        store.note("late", "spawn refused")
        assert "spawn refused" in store.log_path("late").read_text(encoding="utf-8")

    def test_diagnostics_never_fail_the_campaign(self, tmp_path):
        # A note into an impossible path must not raise: capture is evidence,
        # never a gate.
        store = CaptureStore(tmp_path / "file-not-a-dir")
        (tmp_path / "file-not-a-dir").write_text("x", encoding="utf-8")
        store.note("access", "should not raise")


class TestCampaignRecord:
    def test_the_record_is_written_as_readable_json(self, tmp_path):
        store = CaptureStore(tmp_path)
        path = store.write_campaign({"verdict": "READY", "transitions": []})
        assert path is not None
        assert json.loads(path.read_text(encoding="utf-8"))["verdict"] == "READY"

    def test_an_unwritable_destination_returns_none_rather_than_raising(self, tmp_path):
        blocker = tmp_path / "bootstrap"
        blocker.write_text("not a directory", encoding="utf-8")
        assert CaptureStore(tmp_path).write_campaign({"a": 1}) is None


class TestTransitionRecord:
    def test_argv_identity_joins_the_command(self):
        record = TransitionRecord(
            identity="access",
            display_name="Access",
            outcome="READY",
            detail="ok",
            argv=("python.exe", "-m", "pkg.access"),
        )
        assert record.argv_identity == "python.exe -m pkg.access"

    def test_an_absent_exit_code_survives_serialisation_as_null(self):
        # None is a real answer here: the pane seam cannot observe one.
        record = TransitionRecord("a", "A", "STARTUP_FAILURE", "timeout")
        assert record.to_dict()["exit_code"] is None

    def test_an_observed_exit_code_is_carried(self):
        record = TransitionRecord("a", "A", "STARTUP_FAILURE", "died", exit_code=3)
        assert record.to_dict()["exit_code"] == 3

    def test_the_record_carries_everything_the_report_needs(self):
        payload = TransitionRecord(
            identity="access",
            display_name="Access Service",
            outcome="STARTUP_FAILURE",
            detail="no evidence",
            argv=("py", "-m", "x"),
            cause="STARTUP_FAILURE",
            port=8100,
            log_path="D:/log/access.log",
            output_tail=("Traceback", "OSError: bind"),
        ).to_dict()
        # AC5's four: identity, classified cause, exit code, captured output.
        assert payload["identity"] and payload["cause"]
        assert payload["argv"] == ["py", "-m", "x"]
        assert payload["output_tail"] == ["Traceback", "OSError: bind"]
        assert payload["log_path"].endswith("access.log")
