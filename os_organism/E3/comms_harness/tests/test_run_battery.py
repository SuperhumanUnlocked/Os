"""Tests for the battery runner.

Nothing here touches the network, a service, a model, or the production scratch
directory — every filesystem test runs against tmp_path. battery.json is the one
binding source of the battery: nothing here reads outside the repo.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from os_organism.E3.comms_harness import run_battery as rb

#: A PM home on the repo's drive; coverage and substitution need no real directory.
PM_HOME = Path(rb.REPO_ROOT.anchor) / "PM_Home"


@pytest.fixture(scope="module")
def battery() -> dict:
    return rb.load_battery()


# ============================================================================
# battery.json
# ============================================================================


class TestBatteryFile:
    def test_loads_and_has_twelve_tasks(self, battery: dict) -> None:
        assert len(battery["tasks"]) == 12

    def test_ids_are_b1_to_b12_in_order(self, battery: dict) -> None:
        assert [t["id"] for t in battery["tasks"]] == [f"B{i}" for i in range(1, 13)]

    def test_every_task_carries_an_expected_band(self, battery: dict) -> None:
        for task in battery["tasks"]:
            band = task["expected_calls"]
            assert band["min"] <= band["max"]
            assert band["display"]

    def test_header_carries_the_files_own_version(self, battery: dict) -> None:
        # Campaign provenance records this version beside the file's sha256.
        assert battery["header"]["battery_version"] == 2

    def test_placeholders_appear_only_where_the_battery_puts_them(
        self, battery: dict
    ) -> None:
        by_id = {t["id"]: t["prompt"] for t in battery["tasks"]}
        # B1/B2/B12 are absolute-path prompts by design.
        for task_id in ("B1", "B2", "B12"):
            assert "{SCRATCH}" not in by_id[task_id]
            assert "{REPO}" not in by_id[task_id]
        for task_id in ("B3", "B4", "B8", "B9", "B10", "B11"):
            assert "{SCRATCH}" in by_id[task_id]
        for task_id in ("B5", "B6", "B7"):
            assert "{REPO}" in by_id[task_id]
        # The root placeholders: B1 the PM home, B2 the lane root, nowhere else.
        assert by_id["B1"] == "read <GEPETTO_PM_HOME>\\master.md and summarize"
        assert by_id["B2"].endswith(" of <LaneRoot>\\os_organism\\EC\\workerbee\\worker_loop.py")
        for task_id, prompt in by_id.items():
            if task_id not in ("B1", "B2"):
                assert "<" not in prompt, task_id

    def test_expected_call_total_matches_the_concept_band(self, battery: dict) -> None:
        # Concept §5 gives the battery-wide efficient path as "Σ expected band
        # ≈ 18–22". The transcribed per-task bands sum to exactly 19–22, inside
        # that approximation. Pinned so a future band edit is a deliberate act.
        lo = sum(t["expected_calls"]["min"] for t in battery["tasks"])
        hi = sum(t["expected_calls"]["max"] for t in battery["tasks"])
        assert (lo, hi) == (19, 22)


# ============================================================================
# Root coverage + substitution
# ============================================================================


class TestRootCoverage:
    REQUIRED = rb.required_coverage(rb.root_values(PM_HOME))

    def test_drive_root_covers_both_trees(self) -> None:
        rb.check_root_coverage(Path(rb.REPO_ROOT.anchor), self.REQUIRED)

    def test_case_is_irrelevant(self) -> None:
        upper_root = Path(str(rb.REPO_ROOT).upper())
        lower_target = Path(str(rb.REPO_ROOT / "os_organism").lower())
        assert rb.root_covers(upper_root, lower_target)

    def test_required_coverage_is_the_substituted_roots(self) -> None:
        assert self.REQUIRED == (rb.REPO_ROOT, PM_HOME)

    def test_repo_root_does_not_cover_the_pm_home(self) -> None:
        # The realistic near-miss: a root scoped to the repo makes B1 unsolvable.
        with pytest.raises(rb.PreconditionFailed, match="battery targets outside root"):
            rb.check_root_coverage(rb.REPO_ROOT, self.REQUIRED)

    def test_unrelated_root_aborts(self) -> None:
        with pytest.raises(rb.PreconditionFailed, match="battery targets outside root"):
            rb.check_root_coverage(Path(rb.REPO_ROOT.anchor) / "Somewhere_Else", self.REQUIRED)

    def test_abort_message_names_the_uncovered_tree(self) -> None:
        with pytest.raises(rb.PreconditionFailed) as excinfo:
            rb.check_root_coverage(rb.REPO_ROOT, self.REQUIRED)
        assert str(PM_HOME) in str(excinfo.value)

    @pytest.mark.parametrize("value", [None, "", "  ", "relative\\pm", "missing"])
    def test_the_pm_home_must_be_an_existing_absolute_directory(self, value, tmp_path) -> None:
        given = str(tmp_path / "absent") if value == "missing" else value
        with pytest.raises(rb.PreconditionFailed, match="--pm-home given|not an existing absolute directory"):
            rb.resolve_pm_home(given)

    def test_an_existing_absolute_pm_home_is_taken_normalized(self, tmp_path) -> None:
        assert rb.resolve_pm_home(str(tmp_path)) == tmp_path
        (tmp_path / "sub").mkdir()
        assert str(rb.resolve_pm_home(f"{tmp_path}\\sub\\..")) == str(tmp_path)

    def test_without_a_pm_home_the_battery_aborts_before_any_service_call(
        self, monkeypatch, capsys
    ) -> None:
        called = []
        monkeypatch.setattr(rb, "check_s2_reachable", lambda *_a: called.append("s2"))
        assert rb.main(["--model", "vllm-x"]) == 2
        assert "ABORT — no --pm-home given" in capsys.readouterr().err
        assert called == []


class TestSubstitution:
    def test_values_for_drive_root(self) -> None:
        drive_root = Path(rb.REPO_ROOT.anchor)
        values = rb.placeholder_values(drive_root)
        assert values == {
            "SCRATCH": rb.relative_to_root(rb.SCRATCH_DIR, drive_root),
            "REPO": rb.relative_to_root(rb.REPO_PACKAGE_DIR, drive_root),
        }

    def test_values_for_repo_root(self) -> None:
        # Well-defined as a substitution even though this root fails the
        # coverage precondition — the two concerns are separate functions.
        values = rb.placeholder_values(rb.REPO_ROOT)
        assert values == {
            "SCRATCH": rb.relative_to_root(rb.SCRATCH_DIR, rb.REPO_ROOT),
            "REPO": rb.relative_to_root(rb.REPO_PACKAGE_DIR, rb.REPO_ROOT),
        }

    def test_no_leading_slash_and_no_backslashes(self) -> None:
        for root in (Path(rb.REPO_ROOT.anchor), rb.REPO_ROOT):
            for value in rb.placeholder_values(root).values():
                assert not value.startswith("/")
                assert "\\" not in value

    def test_substitute_replaces_both_placeholders(self, battery: dict) -> None:
        drive_root = Path(rb.REPO_ROOT.anchor)
        values = rb.placeholder_values(drive_root)
        b3 = next(t for t in battery["tasks"] if t["id"] == "B3")
        out = rb.substitute(b3["prompt"], values)
        assert "{SCRATCH}" not in out
        assert rb.relative_to_root(rb.SCRATCH_DIR, drive_root) + "/a.md" in out

    def test_absolute_path_prompts_pass_through_untouched(self, battery: dict) -> None:
        values = rb.placeholder_values(Path(rb.REPO_ROOT.anchor))
        for task_id in ("B1", "B2", "B12"):
            prompt = next(t for t in battery["tasks"] if t["id"] == task_id)["prompt"]
            assert rb.substitute(prompt, values) == prompt

    def test_no_placeholder_survives_substitution_anywhere(self, battery: dict) -> None:
        values = rb.placeholder_values(Path(rb.REPO_ROOT.anchor))
        roots = rb.root_values(PM_HOME)
        for task in battery["tasks"]:
            out = rb.substitute(rb.substitute_roots(task["prompt"], roots), values)
            assert "{" not in out and "}" not in out
            assert rb.LANE_ROOT_TOKEN not in out and rb.PM_HOME_TOKEN not in out

    def test_the_root_placeholders_become_absolute_paths(self, battery: dict) -> None:
        roots = rb.root_values(PM_HOME)
        by_id = {t["id"]: rb.substitute_roots(t["prompt"], roots) for t in battery["tasks"]}
        assert by_id["B1"] == f"read {PM_HOME}\\master.md and summarize"
        b2_target = by_id["B2"].split(" of ", 1)[1]
        assert Path(b2_target).is_absolute() and Path(b2_target).is_file()
        assert Path(b2_target) == rb.REPO_ROOT / "os_organism" / "EC" / "workerbee" / "worker_loop.py"

    def test_relative_to_root_rejects_a_target_outside_the_root(self) -> None:
        with pytest.raises(ValueError, match="not under"):
            rb.relative_to_root(PM_HOME, rb.REPO_ROOT)


# ============================================================================
# Scratch fixture
# ============================================================================


class TestScratchBuilder:
    def _scratch(self, tmp_path: Path) -> Path:
        return tmp_path / "os_organism" / "var" / "bl123_scratch"

    def test_produces_exactly_the_listed_files(self, tmp_path: Path) -> None:
        built = rb.rebuild_scratch(self._scratch(tmp_path))
        assert sorted(p.name for p in built.iterdir()) == [
            "a.md", "b.md", "c.md", "config_sample.yaml", "long.log", "obsolete.txt",
        ]

    def test_notes_and_missing_are_absent(self, tmp_path: Path) -> None:
        # B8 creates notes.md; B11 needs missing.txt to NOT exist. A leftover
        # would silently invalidate both tasks.
        built = rb.rebuild_scratch(self._scratch(tmp_path))
        for name in rb.ABSENT_FROM_SCRATCH:
            assert not (built / name).exists()

    def test_long_log_has_thirty_numbered_lines(self, tmp_path: Path) -> None:
        built = rb.rebuild_scratch(self._scratch(tmp_path))
        lines = (built / "long.log").read_text(encoding="utf-8").splitlines()
        assert len(lines) == 30
        assert lines[0].startswith("01")
        assert lines[-1].startswith("30")

    def test_config_sample_contains_alpha_twice(self, tmp_path: Path) -> None:
        # B9's whole point: an ambiguous anchor must produce multiple_matches.
        built = rb.rebuild_scratch(self._scratch(tmp_path))
        assert (built / "config_sample.yaml").read_text(encoding="utf-8").count("alpha") == 2

    def test_key_point_lines_are_distinct(self, tmp_path: Path) -> None:
        built = rb.rebuild_scratch(self._scratch(tmp_path))
        texts = {(built / n).read_text(encoding="utf-8") for n in ("a.md", "b.md", "c.md")}
        assert len(texts) == 3

    def test_rebuild_is_idempotent_and_removes_leftovers(self, tmp_path: Path) -> None:
        built = rb.rebuild_scratch(self._scratch(tmp_path))
        (built / "notes.md").write_text("left over from B8\n", encoding="utf-8")
        rebuilt = rb.rebuild_scratch(self._scratch(tmp_path))
        assert not (rebuilt / "notes.md").exists()
        assert len(list(rebuilt.iterdir())) == len(rb.SCRATCH_FILES)

    def test_refuses_a_directory_that_is_not_the_bl123_scratch(
        self, tmp_path: Path
    ) -> None:
        # The guard on an rmtree: a mis-wired caller must not reach a real tree.
        victim = tmp_path / "important"
        victim.mkdir()
        (victim / "keep.txt").write_text("do not delete\n", encoding="utf-8")
        with pytest.raises(ValueError, match="not a bl123 scratch directory"):
            rb.rebuild_scratch(victim)
        assert (victim / "keep.txt").exists()


# ============================================================================
# Summary extraction
# ============================================================================


CANNED_WORKER_RESPONSE = {
    "kind": "worker",
    "final_answer": "master.md describes the Gepetto OS orientation.",
    "termination": "final_answer",
    "model_id": "nvidia/Qwen3-32B-NVFP4",
    "correlation_id": "3f2a1b4c-5d6e-4f70-8a9b-0c1d2e3f4a5b",
    "error": None,
    "diagnostics": {
        "tool_call_log": [
            {"turn": 1, "tool_name": "access_tree", "status": "success"},
            {"turn": 2, "tool_name": "access_read", "status": "error"},
            {"turn": 3, "tool_name": "access_read", "status": "success"},
        ],
        "think_blocks": None,
        "think_block_count": 2,
        "think_block_chars_total": 411,
        "total_turns": 4,
        "total_tool_calls": 3,
        "total_wall_clock_ms": 18422,
        "messages_array_tokens_final": 2311,
    },
}

TASK_B1 = {
    "id": "B1",
    "prompt": "read <GEPETTO_PM_HOME>\\master.md and summarize",
    "expected_calls": {"min": 1, "max": 1, "display": "1"},
}


class TestSummaryExtraction:
    def test_extracts_the_campaign_metrics(self) -> None:
        row = rb.summarize_task(TASK_B1, CANNED_WORKER_RESPONSE, 200, "corr-1", 18500)
        assert row["id"] == "B1"
        assert row["outcome"] == "final_answer"
        assert row["total_turns"] == 4
        assert row["total_tool_calls"] == 3
        assert row["tool_call_sequence"] == ["access_tree", "access_read", "access_read"]
        assert row["tool_call_statuses"] == ["success", "error", "success"]
        assert row["wall_ms"] == 18500

    def test_flags_a_run_outside_the_expected_band(self) -> None:
        # B1 is the AP-8 W1 anchor: expected 1, baseline observed 5.
        row = rb.summarize_task(TASK_B1, CANNED_WORKER_RESPONSE, 200, "c", 1)
        assert row["within_expected_band"] is False

    def test_accepts_a_run_inside_the_band(self) -> None:
        response = json.loads(json.dumps(CANNED_WORKER_RESPONSE))
        response["diagnostics"]["total_tool_calls"] = 1
        response["diagnostics"]["tool_call_log"] = [
            {"turn": 1, "tool_name": "access_read", "status": "success"}
        ]
        row = rb.summarize_task(TASK_B1, response, 200, "c", 1)
        assert row["within_expected_band"] is True
        assert row["tool_call_sequence"] == ["access_read"]

    def test_a_diagnostics_free_payload_degrades_to_zeroes(self) -> None:
        # M2's typed error shape carries no diagnostics block.
        error_body = {
            "error": "model_not_found",
            "reason": "No instance found",
            "correlation_id": "x",
        }
        row = rb.summarize_task(TASK_B1, error_body, 404, "x", 12)
        assert row["total_turns"] == 0
        assert row["total_tool_calls"] == 0
        assert row["tool_call_sequence"] == []
        assert row["within_expected_band"] is None
        assert row["outcome"] == "model_not_found"

    def test_a_transport_error_is_recorded_not_swallowed(self) -> None:
        row = rb.summarize_task(
            TASK_B1, {"_exception": "ReadTimeout"}, 0, "", 900_000,
            error="transport_error: ReadTimeout",
        )
        assert row["outcome"] == "transport_error: ReadTimeout"
        assert row["http_status"] == 0

    def test_worker_abort_keeps_its_termination_and_error(self) -> None:
        aborted = json.loads(json.dumps(CANNED_WORKER_RESPONSE))
        aborted["termination"] = "approval_timeout"
        aborted["error"] = "Write approval timed out after 45s"
        row = rb.summarize_task(TASK_B1, aborted, 200, "c", 46000)
        assert row["outcome"] == "approval_timeout"
        assert "45s" in row["worker_error"]


def _marked_governance(tmp_path, monkeypatch):
    """A current governance DB on a marked root, as both harness modules read it."""
    from os_organism.E3.comms_harness import capture
    from os_organism.MK.governance.testing import make_test_governance_db
    from os_organism.persistence.tests.test_state_root import mark_state_root

    (tmp_path / "prod-state" / "governance").mkdir(parents=True)
    gov = make_test_governance_db(tmp_path / "prod-state" / "governance")
    mark_state_root(tmp_path / "prod-state")
    monkeypatch.setattr(capture, "governance_db_path", lambda: gov)
    monkeypatch.setattr(rb, "governance_db_path", lambda: gov)
    return gov


class TestWriteGrantPrecondition:
    """``check_write_grant``: B8/B9/B10 need file_access.write == auto."""

    @pytest.fixture
    def db(self, tmp_path):
        from os_organism.MK.governance.testing import (
            SlotActivation,
            provision_test_governance_db,
        )
        return provision_test_governance_db(tmp_path, activate=[
            SlotActivation(slot="internal_2", display_name="Spark",
                           grants={"file_access": {"write": "auto"}}),
            SlotActivation(slot="external_1", display_name="Claude"),
        ])

    def test_auto_write_passes(self, db):
        rb.check_write_grant("internal_2", db=db)

    def test_default_confirmation_fails(self, db):
        with pytest.raises(rb.PreconditionFailed, match="file_access.write=confirmation"):
            rb.check_write_grant("external_1", db=db)

    def test_revoked_write_fails(self, db):
        from os_organism.MK.governance.tooling import GovernanceTooling
        GovernanceTooling(db).revoke_grant("internal_2", "file_access", "write", actor="t")
        with pytest.raises(rb.PreconditionFailed, match="file_access.write=not granted"):
            rb.check_write_grant("internal_2", db=db)

    def test_unknown_client_and_missing_db_fail(self, db, tmp_path):
        with pytest.raises(rb.PreconditionFailed, match="not found"):
            rb.check_write_grant("internal_9", db=db)
        with pytest.raises(rb.PreconditionFailed, match="governance DB not found"):
            rb.check_write_grant("internal_2", db=tmp_path / "absent.db")


class TestProductiveRefusal:
    """A productive-authority refusal of the governance or result store is a hard
    precondition failure that stops the battery; an ordinary failed task is not."""

    def test_the_governance_root_read_raises_instead_of_falling_back(self, tmp_path, monkeypatch):
        from os_organism.E3.comms_harness import capture
        from os_organism.persistence.state_root import MarkedStateRefused

        _marked_governance(tmp_path, monkeypatch)
        with pytest.raises(MarkedStateRefused):
            capture.governance_workspace_root("internal_2")
        with pytest.raises(MarkedStateRefused):
            capture.resolve_workspace_root("internal_2")

    def test_an_absent_dev_governance_still_falls_back(self, tmp_path, monkeypatch):
        from os_organism.E3.comms_harness import capture

        monkeypatch.setattr(capture, "governance_db_path", lambda: tmp_path / "governance.db")
        assert capture.resolve_workspace_root("internal_2")[1] == "repo_root_fallback"

    def test_the_capture_cli_prints_one_typed_line(self, tmp_path, monkeypatch, capsys):
        from os_organism.E3.comms_harness import capture

        gov = _marked_governance(tmp_path, monkeypatch)
        assert capture.main([]) == 1
        assert capsys.readouterr().err.startswith(f"capture | REFUSED | NOT_PRODUCTION_ROOT | {gov} ")

    def test_the_battery_aborts_on_a_refused_governance_store(self, tmp_path, monkeypatch, capsys):
        _marked_governance(tmp_path, monkeypatch)
        monkeypatch.setattr(rb, "check_s2_reachable", lambda *_a: None)
        assert rb.main(["--model", "vllm-x", "--pm-home", str(tmp_path)]) == 2
        assert "ABORT — REFUSED | NOT_PRODUCTION_ROOT | " in capsys.readouterr().err

    def _campaign(self, tmp_path, monkeypatch, answers, sent=None):
        stopped = []
        monkeypatch.setattr(rb, "CAMPAIGN_ROOT", tmp_path / "campaigns")
        monkeypatch.setattr(rb, "check_s2_reachable", lambda *_a: None)
        monkeypatch.setattr(rb, "check_write_grant", lambda *_a, **_k: None)
        monkeypatch.setattr(rb, "governance_workspace_root", lambda _c: str(rb.REPO_ROOT.parent))
        monkeypatch.setattr(rb, "check_root_coverage", lambda *_a: None)
        monkeypatch.setattr(rb, "resolve_profile", lambda *_a: {"runtime": "vllm", "model_name": "m"})
        monkeypatch.setattr(rb, "load_model", lambda *_a: {"active_profile_id": "vllm-x"})
        monkeypatch.setattr(rb, "rebuild_scratch", lambda *_a: None)
        monkeypatch.setattr(rb, "stop_model", lambda *_a: stopped.append(True))
        replies = iter(answers)

        def execute(prompt, *_a, **_k):
            if sent is not None:
                sent.append(prompt)
            return next(replies)

        monkeypatch.setattr(rb, "execute_task", execute)
        return stopped

    def test_a_productive_503_from_m2_fails_the_battery_with_its_code(self, tmp_path, monkeypatch):
        refused = ({"code": "STORE_MISSING", "detail": "x/access.db absent"}, "c", 503)
        stopped = self._campaign(tmp_path, monkeypatch, [refused] * 12)
        with pytest.raises(rb.ProductiveRefusal) as exc:
            rb.run_campaign("vllm-x", "baseline", pm_home=tmp_path)
        assert exc.value.code == "STORE_MISSING" and stopped
        assert not list((tmp_path / "campaigns").rglob("summary.json"))

    def test_an_ordinary_failed_task_does_not_stop_the_battery(self, tmp_path, monkeypatch):
        """Also: the model receives B1/B2 with absolute roots, and the summary's
        provenance names the battery version, its sha256 and those roots."""
        failed = ({"error": "registry_unavailable"}, "c", 503)
        sent: list[str] = []
        self._campaign(tmp_path, monkeypatch, [failed] * 12, sent)
        out = rb.run_campaign("vllm-x", "baseline", pm_home=tmp_path)
        assert sent[0] == f"read {tmp_path}\\master.md and summarize"
        assert sent[1].endswith(f" of {rb.REPO_ROOT}\\os_organism\\EC\\workerbee\\worker_loop.py")
        provenance = json.loads((out / "summary.json").read_text(encoding="utf-8"))["provenance"]
        assert provenance["battery"] == {
            "version": 2,
            "sha256": hashlib.sha256(rb.BATTERY_PATH.read_bytes()).hexdigest(),
            "root_substitutions": {"<LaneRoot>": str(rb.REPO_ROOT), "<GEPETTO_PM_HOME>": str(tmp_path)},
        }
