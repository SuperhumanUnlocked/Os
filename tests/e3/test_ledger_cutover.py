# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Read Cutover and Evidence-Root Cutover Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.LedgerCutoverTests"
# FilePath: "tests/e3/test_ledger_cutover.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-30"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The evidence-root procedure against a temp tree -- preflight refusals, the lock-test
#   abort, the rollback after an injected postflight failure, a dry run that mutates
#   nothing -- plus verdict parity through the cut-over status command.
# Version: "0.1.0"
# DocID: "e3-llmac-ledger-cutover-tests-001"
# Visibility: "Visible"
# Calls: ["E3.Llmac.Cutover", "Gepetto.E3.LLMAC.Ledger"]
# DependsOn: ["pip:pytest"]
# ---

"""Every destructive step is tested by making it fail on purpose, because a procedure whose
rollback has never run is a procedure with an untested half.

The tree digest is taken before and after each case: a cutover moves a directory and must
never touch a byte inside it.
"""

import io
import json

import pytest

from Gepetto.E3.llmac import cli
from Gepetto.E3.llmac import cutover
from Gepetto.E3.llmac import evidence as store
from Gepetto.E3.llmac.ledger import bundles as bnd

from . import ledger_test_support as lts

FIXTURE = (
    __import__("pathlib").Path(__file__).resolve().parent
    / "fixtures" / "gate_effective_verdicts.json"
)


def make_config(tmp_path, root):
    path = tmp_path / "runtime.local.json"
    path.write_text(
        json.dumps({"paths": {"llmac_evidence_root": str(root)}}, indent=2), encoding="utf-8"
    )
    return path


@pytest.fixture
def tree(tmp_path):
    """A synthetic gate root plus the config that names it."""
    gate = lts.build_gate(tmp_path / "gate")
    return gate["root"], make_config(tmp_path, gate["root"]), gate


class TestPreflight:
    def test_a_clean_tree_passes_preflight(self, tree):
        root, config, _ = tree
        assert cutover.check_preflight(config, root, root.with_name("llmac-evidence")) == []

    def test_an_existing_target_is_refused(self, tree):
        root, config, _ = tree
        target = root.with_name("llmac-evidence")
        target.mkdir()
        faults = cutover.check_preflight(config, root, target)
        assert any("already exists" in f for f in faults)

    def test_a_missing_config_key_is_refused(self, tmp_path, tree):
        root, _, _ = tree
        empty = tmp_path / "no-key.json"
        empty.write_text(json.dumps({"paths": {}}), encoding="utf-8")
        faults = cutover.check_preflight(empty, root, root.with_name("llmac-evidence"))
        assert any("no paths.llmac_evidence_root" in f for f in faults)

    def test_a_missing_config_file_is_refused(self, tmp_path, tree):
        root, _, _ = tree
        faults = cutover.check_preflight(tmp_path / "absent.json", root, root.with_name("x"))
        assert any("config file not found" in f for f in faults)

    def test_a_missing_source_is_refused(self, tmp_path, tree):
        _, config, _ = tree
        absent = tmp_path / "no-such-root"
        faults = cutover.check_preflight(config, absent, absent.with_name("x"))
        assert any("evidence root not found" in f for f in faults)

    def test_preflight_leaves_no_probe_behind(self, tree):
        root, config, _ = tree
        cutover.check_preflight(config, root, root.with_name("llmac-evidence"))
        assert not any(p.name.startswith(".cutover-write-probe") for p in root.parent.iterdir())


class TestLockTest:
    def test_a_movable_root_round_trips(self, tree):
        root, _, _ = tree
        before = cutover.tree_digest(root)
        cutover.lock_test(root)
        assert root.is_dir()
        assert cutover.tree_digest(root) == before

    def test_a_leftover_probe_directory_aborts(self, tree):
        root, _, _ = tree
        root.with_name(root.name + cutover.LOCK_TEST_SUFFIX).mkdir()
        with pytest.raises(cutover.CutoverError, match="previous lock test"):
            cutover.lock_test(root)
        assert root.is_dir()

    def test_an_unmovable_root_aborts_before_anything_changes(self, tmp_path, tree):
        root, config, _ = tree
        before = cutover.tree_digest(root)

        def refuse(src, dst):
            raise OSError("simulated handle held")

        original = cutover.os.replace
        cutover.os.replace = refuse
        try:
            report = cutover.run_cutover(
                config_path=config, source=root, execute=True
            )
        finally:
            cutover.os.replace = original

        assert report.cause == "lock_test"
        assert not report.ok
        assert root.is_dir()
        assert cutover.tree_digest(root) == before


class TestDryRun:
    def test_a_dry_run_mutates_nothing(self, tree):
        root, config, _ = tree
        before = cutover.tree_digest(root)
        config_before = config.read_text(encoding="utf-8")
        report = cutover.run_cutover(config_path=config, source=root, execute=False)
        assert report.ok
        assert report.dry_run
        assert root.is_dir()
        assert not root.with_name("llmac-evidence").exists()
        assert cutover.tree_digest(root) == before
        assert config.read_text(encoding="utf-8") == config_before

    def test_a_dry_run_still_reports_a_preflight_fault(self, tree):
        root, config, _ = tree
        root.with_name("llmac-evidence").mkdir()
        report = cutover.run_cutover(config_path=config, source=root, execute=False)
        assert not report.ok
        assert report.cause == "preflight"

    def test_every_step_is_named_in_the_report(self, tree):
        root, config, _ = tree
        report = cutover.run_cutover(config_path=config, source=root, execute=False)
        assert [s.step for s in report.steps] == list(cutover.STEPS)


class TestExecute:
    def test_the_tree_moves_with_its_contents_untouched(self, tree):
        root, config, _ = tree
        before = cutover.tree_digest(root)
        report = cutover.run_cutover(config_path=config, source=root, execute=True)
        assert report.ok
        assert not root.exists()
        assert report.target.is_dir()
        assert cutover.tree_digest(report.target) == before

    def test_the_config_key_follows_the_directory(self, tree):
        root, config, _ = tree
        report = cutover.run_cutover(config_path=config, source=root, execute=True)
        value = json.loads(config.read_text(encoding="utf-8"))["paths"]["llmac_evidence_root"]
        assert value == str(report.target)

    def test_the_retired_directory_is_removed(self, tree):
        root, config, _ = tree
        (root / "indexes").mkdir(exist_ok=True)
        report = cutover.run_cutover(config_path=config, source=root, execute=True)
        assert not (report.target / "indexes").exists()

    def test_a_non_empty_retired_directory_aborts_before_the_rename(self, tree):
        root, config, _ = tree
        (root / "indexes").mkdir(exist_ok=True)
        (root / "indexes" / "unexpected.json").write_text("{}", encoding="utf-8")
        report = cutover.run_cutover(config_path=config, source=root, execute=True)
        assert report.cause == "retire_indexes"
        assert root.is_dir()
        assert not report.target.exists()

    def test_the_config_is_left_alone_when_the_procedure_aborts(self, tree):
        root, config, _ = tree
        (root / "indexes").mkdir(exist_ok=True)
        (root / "indexes" / "unexpected.json").write_text("{}", encoding="utf-8")
        before = config.read_text(encoding="utf-8")
        cutover.run_cutover(config_path=config, source=root, execute=True)
        assert config.read_text(encoding="utf-8") == before


class TestRollback:
    def test_a_failing_postflight_rolls_both_mutations_back(self, tree):
        root, config, _ = tree
        before = cutover.tree_digest(root)
        config_before = json.loads(config.read_text(encoding="utf-8"))

        def failing_postflight(new_root):
            raise RuntimeError("injected postflight failure")

        report = cutover.run_cutover(
            config_path=config, source=root, execute=True, postflight=failing_postflight
        )
        assert report.rolled_back
        assert report.cause == "postflight"
        assert root.is_dir()
        assert not report.target.exists()
        assert cutover.tree_digest(root) == before
        assert json.loads(config.read_text(encoding="utf-8")) == config_before

    def test_the_rollback_is_named_in_the_report(self, tree):
        root, config, _ = tree

        def failing_postflight(new_root):
            raise RuntimeError("injected")

        report = cutover.run_cutover(
            config_path=config, source=root, execute=True, postflight=failing_postflight
        )
        steps = [s.step for s in report.steps]
        assert "rollback_config" in steps
        assert "rollback_rename" in steps
        assert "ROLLBACK performed" in "\n".join(cutover.render(report))

    def test_a_passing_postflight_keeps_the_cutover(self, tree):
        root, config, _ = tree
        report = cutover.run_cutover(
            config_path=config, source=root, execute=True,
            postflight=lambda new_root: "all clear",
        )
        assert report.ok
        assert not report.rolled_back
        assert report.target.is_dir()


class TestRetirement:
    def test_the_layout_no_longer_creates_indexes(self, tmp_path):
        root = store.ensure_layout(tmp_path / "fresh")
        assert not (root / "indexes").exists()
        assert "indexes" not in store.LAYOUT_DIRS

    def test_the_retired_set_names_it(self):
        assert cutover.RETIRED_DIRS == ("indexes",)
        assert "indexes" not in cutover.layout_without_retired()

    def test_the_other_layout_directories_survive(self, tmp_path):
        root = store.ensure_layout(tmp_path / "fresh")
        for name in ("working", "completed", "aborted", "outbox"):
            assert (root / name).is_dir()


class TestReadCutover:
    @pytest.fixture(autouse=True)
    def _isolated_root(self, tmp_path, monkeypatch):
        """`status` resolves the configured evidence root, and `resolve_root` creates it. Left
        alone these tests reach the operator's live root, which makes them machine-coupled."""
        monkeypatch.setattr(
            cli, "resolve_root", lambda *a, **k: store.ensure_layout(tmp_path / "evidence")
        )

    def test_status_reads_the_ledger_not_the_files(self, tmp_path):
        gate = lts.build_gate(tmp_path / "gate")
        db = lts.ledger_db(tmp_path)
        bnd.ingest_bundles(db, gate["root"])
        out = io.StringIO()
        code = cli.main(["status", "--db", str(db)], stdout=out)
        assert code == 0
        text = out.getvalue()
        for entry in gate["runs"].values():
            assert entry["run_event_id"] in text

    def test_status_refuses_when_the_ledger_is_absent(self, tmp_path, capsys):
        code = cli.main(["status", "--db", str(tmp_path / "absent.db")])
        assert code == cli.EXIT_CONFIG
        assert "reads the ledger" in capsys.readouterr().err

    def test_status_shows_the_superseding_verdict_and_the_superseded_one(self, tmp_path):
        gate = lts.build_gate(tmp_path / "gate")
        db = lts.ledger_db(tmp_path)
        bnd.ingest_bundles(db, gate["root"])
        out = io.StringIO()
        cli.main(["status", "--db", str(db)], stdout=out)
        line = [
            l for l in out.getvalue().splitlines()
            if l.startswith(gate["runs"]["completed-run"]["run_event_id"])
        ][0]
        assert "INVALID" in line
        assert "SUPERSEDES" in line

    def test_status_annotates_a_migrated_identity(self, tmp_path):
        gate = lts.build_gate(tmp_path / "gate")
        db = lts.ledger_db(tmp_path)
        bnd.ingest_bundles(db, gate["root"])
        out = io.StringIO()
        cli.main(["status", "--db", str(db)], stdout=out)
        assert "IDENTITY" in out.getvalue()
        assert f"SUPERSEDED -> {gate['migrated_subject_id'][:12]}" in out.getvalue()

    def test_an_empty_ledger_reports_no_runs(self, tmp_path):
        db = lts.ledger_db(tmp_path)
        out = io.StringIO()
        assert cli.main(["status", "--db", str(db)], stdout=out) == 0
        assert "no runs found" in out.getvalue()

    def test_the_verdict_renderer_reproduces_every_fixture_entry(self):
        """Parity through the command's own renderer, against the committed fixture."""
        fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
        assert len(fixture) == 8
        for run, verdict in fixture.items():
            rendered = cli._verdict_line(verdict)
            assert rendered
            assert verdict["effective"]["run_validity"] in rendered
            if verdict["superseded"]:
                assert "SUPERSEDES" in rendered

    def test_the_renderer_reports_an_absent_run_rather_than_guessing(self):
        assert cli._verdict_line(None) == "unreadable"


class TestTemplate:
    def test_the_template_carries_both_path_keys(self):
        import pathlib

        template = json.loads(
            (
                pathlib.Path(cli.__file__).resolve().parents[2]
                / "config" / "runtime.local.template.json"
            ).read_text(encoding="utf-8")
        )
        paths = template["paths"]
        assert "llmac_evidence_root" in paths
        assert "llmac_harvest_root" in paths
        assert paths["llmac_evidence_root"].endswith("llmac-evidence")

    def test_each_key_carries_a_one_line_comment(self):
        import pathlib

        template = json.loads(
            (
                pathlib.Path(cli.__file__).resolve().parents[2]
                / "config" / "runtime.local.template.json"
            ).read_text(encoding="utf-8")
        )
        paths = template["paths"]
        assert paths["_comment_llmac_evidence_root"]
        assert paths["_comment_llmac_harvest_root"]
