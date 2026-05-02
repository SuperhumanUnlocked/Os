# ---
# Header_Standard: "V1.4"
# Title: "MK Governance Bootstrap Helpers Unit Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.MK.Governance.Tests"
# FilePath: "Gepetto/MK/governance/tests/test_bootstrap.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Unit tests for Gepetto.MK.governance.bootstrap helpers
#   (BL-051 AP-1). Currently covers
#   pre_fill_workspace_root_bl051: YAML validation, plan
#   construction (occupied + unbounded slots only), dry-run
#   default discipline, real-run apply path, idempotency on
#   re-run, actor validation, and result-dict shape.
# DocID: "bca6510a0f0000000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.MK.Governance.Bootstrap"
#   - "Gepetto.MK.Governance.Tooling"
#   - "Gepetto.Persistence"
# DependsOn:
#   - "pip:pytest@8.3.3"
#   - "pip:pyyaml@6.0.1"
# ---

"""Unit tests for ``Gepetto.MK.governance.bootstrap`` (BL-051 AP-1)."""
from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
import yaml as yaml_lib

from Gepetto.MK.governance.bootstrap import pre_fill_workspace_root_bl051
from Gepetto.MK.governance.tooling import GovernanceTooling
from Gepetto.persistence.cli import DEFAULT_DB_REGISTRY, expected_version
from Gepetto.persistence.runner import MigrationRunner
from Gepetto.persistence.seed import apply_seeds

# tests/ -> governance/
_GOVERNANCE_DIR = Path(__file__).resolve().parent.parent
_GOVERNANCE_SPEC = DEFAULT_DB_REGISTRY["governance"]


# ==========================================================================
# Fixtures
# ==========================================================================


@pytest.fixture
def seeded_db_path(tmp_path):
    """Tmp-path DB with all governance migrations + seed applied.

    After this fixture, every slot has ``workspace_root = NULL``
    (Migration 003 is schema-only); four slots are bound by the
    seed (display_name set), three reserved slots have
    ``display_name = NULL``.
    """
    db_path = tmp_path / "governance.db"
    MigrationRunner(db_path, _GOVERNANCE_DIR / "migrations").migrate_up()
    apply_seeds(
        db_path,
        seeds_dir=_GOVERNANCE_DIR / "seeds",
        expected_version=expected_version(_GOVERNANCE_SPEC),
        force=False,
        db_name="governance",
    )
    return db_path


@pytest.fixture
def populated_db_path(seeded_db_path):
    """Seeded DB with the four bound slots populated to mimic post-A-6 state.

    BL-051 AP-1 pre-fill is meant to run after migrate-from-yaml has
    populated display_name for the four bound slots. The seed by
    itself only sets internal_0.display_name; this fixture sets the
    other three to mimic the post-A-6 reality.
    """
    tooling = GovernanceTooling(seeded_db_path)
    tooling.set_display_name("external_1", "Claude", actor="seed")
    tooling.set_display_name("external_2", "ChatGPT", actor="seed")
    tooling.set_display_name("internal_2", "Spark", actor="seed")
    return seeded_db_path


@pytest.fixture
def tooling(populated_db_path):
    return GovernanceTooling(populated_db_path)


@pytest.fixture
def read_row(populated_db_path):
    """Return a helper that reads a client row as a dict, or None."""
    def _read(slot: str) -> dict | None:
        with closing(sqlite3.connect(populated_db_path)) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT * FROM clients WHERE client_id = ?", (slot,)
            ).fetchone()
        return dict(row) if row is not None else None
    return _read


@pytest.fixture
def valid_yaml_path(tmp_path):
    """service.yaml fixture with a workspace.root value."""
    p = tmp_path / "service.yaml"
    p.write_text(
        yaml_lib.safe_dump({
            "service": {"name": "access", "version": "1.0"},
            "workspace": {"root": "D:\\Lab"},
            "http": {"enabled": True, "host": "127.0.0.1", "port": 8100},
        }),
        encoding="utf-8",
    )
    return p


# ==========================================================================
# TestYamlPathValidation
# ==========================================================================


class TestYamlPathValidation:
    """``yaml_path`` existence is checked before anything else opens the file."""

    def test_missing_yaml_raises_filenotfound(self, tooling, tmp_path):
        missing = tmp_path / "nonexistent.yaml"
        with pytest.raises(FileNotFoundError, match="service.yaml not found"):
            pre_fill_workspace_root_bl051(
                missing, tooling, actor="op", dry_run=True
            )

    def test_error_message_contains_path(self, tooling, tmp_path):
        missing = tmp_path / "nope.yaml"
        with pytest.raises(FileNotFoundError) as exc:
            pre_fill_workspace_root_bl051(
                missing, tooling, actor="op", dry_run=True
            )
        assert str(missing) in str(exc.value)


# ==========================================================================
# TestYamlContentValidation
# ==========================================================================


class TestYamlContentValidation:
    """YAML structural and value validation."""

    def test_missing_workspace_section_raises(
        self, tooling, tmp_path
    ):
        bad = tmp_path / "no_workspace.yaml"
        bad.write_text(
            yaml_lib.safe_dump({"service": {"name": "x"}}), encoding="utf-8"
        )
        with pytest.raises(ValueError, match="workspace"):
            pre_fill_workspace_root_bl051(
                bad, tooling, actor="op", dry_run=True
            )

    def test_workspace_as_string_raises(self, tooling, tmp_path):
        bad = tmp_path / "workspace_str.yaml"
        bad.write_text(
            yaml_lib.safe_dump({"workspace": "D:\\Lab"}), encoding="utf-8"
        )
        with pytest.raises(ValueError, match="workspace"):
            pre_fill_workspace_root_bl051(
                bad, tooling, actor="op", dry_run=True
            )

    def test_missing_root_key_raises(self, tooling, tmp_path):
        bad = tmp_path / "no_root.yaml"
        bad.write_text(
            yaml_lib.safe_dump({"workspace": {"other": "value"}}),
            encoding="utf-8",
        )
        with pytest.raises(ValueError, match="workspace.root"):
            pre_fill_workspace_root_bl051(
                bad, tooling, actor="op", dry_run=True
            )

    @pytest.mark.parametrize("bad_value", ["", " ", "   ", "\t"])
    def test_empty_or_whitespace_root_raises(
        self, tooling, tmp_path, bad_value
    ):
        bad = tmp_path / "empty_root.yaml"
        bad.write_text(
            yaml_lib.safe_dump({"workspace": {"root": bad_value}}),
            encoding="utf-8",
        )
        with pytest.raises(ValueError, match="non-empty"):
            pre_fill_workspace_root_bl051(
                bad, tooling, actor="op", dry_run=True
            )

    def test_non_string_root_raises(self, tooling, tmp_path):
        bad = tmp_path / "int_root.yaml"
        bad.write_text(
            yaml_lib.safe_dump({"workspace": {"root": 42}}),
            encoding="utf-8",
        )
        with pytest.raises(ValueError, match="non-empty"):
            pre_fill_workspace_root_bl051(
                bad, tooling, actor="op", dry_run=True
            )

    def test_empty_yaml_raises(self, tooling, tmp_path):
        bad = tmp_path / "empty.yaml"
        bad.write_text("", encoding="utf-8")
        with pytest.raises(ValueError, match="workspace"):
            pre_fill_workspace_root_bl051(
                bad, tooling, actor="op", dry_run=True
            )


# ==========================================================================
# TestActorValidation
# ==========================================================================


class TestActorValidation:
    """``actor`` must be non-empty/non-whitespace; checked before YAML I/O."""

    @pytest.mark.parametrize("bad_actor", ["", " ", "   ", "\t", "\n"])
    def test_empty_or_whitespace_actor_rejected(
        self, tooling, valid_yaml_path, bad_actor
    ):
        with pytest.raises(ValueError, match="actor must be"):
            pre_fill_workspace_root_bl051(
                valid_yaml_path, tooling, actor=bad_actor, dry_run=True
            )

    def test_actor_checked_before_yaml_io(self, tooling, tmp_path):
        """Actor validation happens first — even a missing YAML stays hidden."""
        missing = tmp_path / "nope.yaml"
        with pytest.raises(ValueError, match="actor"):
            pre_fill_workspace_root_bl051(
                missing, tooling, actor="", dry_run=True
            )


# ==========================================================================
# TestPlanConstruction
# ==========================================================================


class TestPlanConstruction:
    """Plan covers occupied + unbounded slots only."""

    def test_dry_run_lists_four_bound_slots(
        self, tooling, valid_yaml_path
    ):
        result = pre_fill_workspace_root_bl051(
            valid_yaml_path, tooling, actor="op", dry_run=True
        )
        assert set(result["plan"].keys()) == {
            "external_1", "external_2", "internal_0", "internal_2",
        }

    def test_dry_run_excludes_reserved_slots(
        self, tooling, valid_yaml_path
    ):
        result = pre_fill_workspace_root_bl051(
            valid_yaml_path, tooling, actor="op", dry_run=True
        )
        for slot in ("external_3", "internal_1", "internal_3"):
            assert slot not in result["plan"], (
                f"Reserved slot {slot} unexpectedly in plan"
            )

    def test_plan_entry_has_display_name_and_workspace_root(
        self, tooling, valid_yaml_path
    ):
        result = pre_fill_workspace_root_bl051(
            valid_yaml_path, tooling, actor="op", dry_run=True
        )
        entry = result["plan"]["external_1"]
        assert entry["display_name"] == "Claude"
        assert entry["workspace_root"] == "D:\\Lab"

    def test_plan_carries_yaml_root_for_all_entries(
        self, tooling, valid_yaml_path
    ):
        result = pre_fill_workspace_root_bl051(
            valid_yaml_path, tooling, actor="op", dry_run=True
        )
        for entry in result["plan"].values():
            assert entry["workspace_root"] == "D:\\Lab"

    def test_plan_internal_0_carries_seed_display_name(
        self, tooling, valid_yaml_path
    ):
        """internal_0 has display_name='Gepetto_UI' from the seed."""
        result = pre_fill_workspace_root_bl051(
            valid_yaml_path, tooling, actor="op", dry_run=True
        )
        assert result["plan"]["internal_0"]["display_name"] == "Gepetto_UI"


# ==========================================================================
# TestDryRunDiscipline
# ==========================================================================


class TestDryRunDiscipline:
    """``dry_run`` defaults to True and writes nothing in dry-run mode."""

    def test_default_is_dry_run(
        self, tooling, valid_yaml_path, read_row
    ):
        """Calling without explicit dry_run must NOT mutate the DB."""
        result = pre_fill_workspace_root_bl051(
            valid_yaml_path, tooling, actor="op"
        )
        # Result indicates dry-run.
        assert result["dry_run"] is True
        # No row was actually updated.
        for slot in (
            "external_1", "external_2", "internal_0", "internal_2",
        ):
            assert read_row(slot)["workspace_root"] is None

    def test_dry_run_true_writes_nothing(
        self, tooling, valid_yaml_path, read_row
    ):
        before = {
            slot: read_row(slot)["workspace_root"]
            for slot in (
                "external_1", "external_2", "internal_0", "internal_2",
            )
        }
        pre_fill_workspace_root_bl051(
            valid_yaml_path, tooling, actor="op", dry_run=True
        )
        for slot in before:
            assert read_row(slot)["workspace_root"] == before[slot]
            assert read_row(slot)["workspace_root"] is None

    def test_dry_run_returns_plan_not_applied(
        self, tooling, valid_yaml_path
    ):
        result = pre_fill_workspace_root_bl051(
            valid_yaml_path, tooling, actor="op", dry_run=True
        )
        assert "plan" in result
        assert "applied" not in result


# ==========================================================================
# TestRealRun
# ==========================================================================


class TestRealRun:
    """``dry_run=False`` writes the plan to the DB."""

    def test_writes_workspace_root_to_all_bound_slots(
        self, tooling, valid_yaml_path, read_row
    ):
        pre_fill_workspace_root_bl051(
            valid_yaml_path, tooling, actor="op", dry_run=False
        )
        for slot in (
            "external_1", "external_2", "internal_0", "internal_2",
        ):
            assert read_row(slot)["workspace_root"] == "D:\\Lab"

    def test_reserved_slots_remain_null(
        self, tooling, valid_yaml_path, read_row
    ):
        pre_fill_workspace_root_bl051(
            valid_yaml_path, tooling, actor="op", dry_run=False
        )
        for slot in ("external_3", "internal_1", "internal_3"):
            assert read_row(slot)["workspace_root"] is None

    def test_returns_applied_not_plan(
        self, tooling, valid_yaml_path
    ):
        result = pre_fill_workspace_root_bl051(
            valid_yaml_path, tooling, actor="op", dry_run=False
        )
        assert result["dry_run"] is False
        assert "applied" in result
        assert "plan" not in result

    def test_actor_recorded_in_updated_by(
        self, tooling, valid_yaml_path, read_row
    ):
        pre_fill_workspace_root_bl051(
            valid_yaml_path, tooling, actor="migrator_007", dry_run=False
        )
        for slot in (
            "external_1", "external_2", "internal_0", "internal_2",
        ):
            assert read_row(slot)["updated_by"] == "migrator_007"

    def test_dry_run_plan_matches_real_applied(
        self, populated_db_path, valid_yaml_path
    ):
        """The dry-run plan IS what gets applied."""
        # Two separate tooling instances against two independent DB copies
        # so the dry-run does not poison the real-run state.
        import shutil
        copy_path = populated_db_path.parent / "governance_copy.db"
        shutil.copy(populated_db_path, copy_path)

        tooling_dry = GovernanceTooling(populated_db_path)
        tooling_real = GovernanceTooling(copy_path)

        plan_result = pre_fill_workspace_root_bl051(
            valid_yaml_path, tooling_dry, actor="op", dry_run=True
        )
        applied_result = pre_fill_workspace_root_bl051(
            valid_yaml_path, tooling_real, actor="op", dry_run=False
        )
        assert plan_result["plan"] == applied_result["applied"]


# ==========================================================================
# TestIdempotency
# ==========================================================================


class TestIdempotency:
    """Re-runs are clean no-ops (already-bounded slots are skipped)."""

    def test_second_run_produces_empty_plan(
        self, tooling, valid_yaml_path
    ):
        # First run applies.
        pre_fill_workspace_root_bl051(
            valid_yaml_path, tooling, actor="op", dry_run=False
        )
        # Second run: every bound slot now has a non-NULL boundary,
        # so the plan is empty.
        result = pre_fill_workspace_root_bl051(
            valid_yaml_path, tooling, actor="op", dry_run=True
        )
        assert result["plan"] == {}

    def test_second_real_run_does_not_overwrite(
        self, tooling, valid_yaml_path, read_row
    ):
        """Once a slot has a boundary, pre-fill leaves it alone.

        This is the safety contract: a later pre-fill invocation
        (e.g. operator re-runs the CLI by mistake) cannot revert
        a slot to the legacy global value if the operator has
        since narrowed it via ``set_workspace_root`` directly.
        """
        # First pre-fill establishes baseline.
        pre_fill_workspace_root_bl051(
            valid_yaml_path, tooling, actor="op", dry_run=False
        )
        # Operator narrows external_1 manually.
        tooling.set_workspace_root(
            "external_1", "D:\\Lab\\workspace", actor="manual"
        )
        # Re-run pre-fill — must NOT touch external_1.
        pre_fill_workspace_root_bl051(
            valid_yaml_path, tooling, actor="op", dry_run=False
        )
        assert read_row("external_1")["workspace_root"] == "D:\\Lab\\workspace"


# ==========================================================================
# TestSlotSelectionEdgeCases
# ==========================================================================


class TestSlotSelectionEdgeCases:
    """Slot selection respects display_name and workspace_root NULL state."""

    def test_unbound_slots_excluded(
        self, seeded_db_path, valid_yaml_path
    ):
        """Reserved slots (display_name=NULL) must never appear in the plan.

        Uses the seeded_db_path directly (without the populated_db_path
        fixture) so external_1/external_2/internal_2 also have
        display_name=NULL. Only internal_0 (set by seed) should appear.

        Note: this test deliberately does NOT depend on the ``read_row``
        fixture, because ``read_row`` chains through ``populated_db_path``
        and would auto-trigger the population we want to avoid here.
        """
        tooling = GovernanceTooling(seeded_db_path)
        result = pre_fill_workspace_root_bl051(
            valid_yaml_path, tooling, actor="op", dry_run=True
        )
        # Only internal_0 has a display_name in the bare seed state.
        assert set(result["plan"].keys()) == {"internal_0"}

    def test_already_bounded_slot_excluded(
        self, populated_db_path, valid_yaml_path
    ):
        """Slots already carrying a workspace_root are skipped."""
        tooling = GovernanceTooling(populated_db_path)
        # Pre-bind external_1 to a custom value.
        tooling.set_workspace_root(
            "external_1", "D:\\custom", actor="op"
        )
        result = pre_fill_workspace_root_bl051(
            valid_yaml_path, tooling, actor="op", dry_run=True
        )
        # external_1 is already bounded → not in plan.
        assert "external_1" not in result["plan"]
        # Others still in plan.
        assert "external_2" in result["plan"]
        assert "internal_0" in result["plan"]
        assert "internal_2" in result["plan"]


# ==========================================================================
# TestResultDict
# ==========================================================================


class TestResultDict:

    def test_dry_run_result_keys(self, tooling, valid_yaml_path):
        result = pre_fill_workspace_root_bl051(
            valid_yaml_path, tooling, actor="op", dry_run=True
        )
        assert set(result.keys()) == {
            "dry_run", "yaml_path", "yaml_root", "plan",
        }

    def test_real_run_result_keys(self, tooling, valid_yaml_path):
        result = pre_fill_workspace_root_bl051(
            valid_yaml_path, tooling, actor="op", dry_run=False
        )
        assert set(result.keys()) == {
            "dry_run", "yaml_path", "yaml_root", "applied",
        }

    def test_yaml_path_rendered_as_string(
        self, tooling, valid_yaml_path
    ):
        result = pre_fill_workspace_root_bl051(
            valid_yaml_path, tooling, actor="op", dry_run=True
        )
        assert result["yaml_path"] == str(valid_yaml_path)

    def test_yaml_root_carries_extracted_value(
        self, tooling, valid_yaml_path
    ):
        result = pre_fill_workspace_root_bl051(
            valid_yaml_path, tooling, actor="op", dry_run=True
        )
        assert result["yaml_root"] == "D:\\Lab"


# ==========================================================================
# TestLogging
# ==========================================================================


class TestLogging:
    """The single-line operator log fires on every invocation."""

    def test_dry_run_log_uses_would_be(
        self, tooling, valid_yaml_path, capsys
    ):
        pre_fill_workspace_root_bl051(
            valid_yaml_path, tooling, actor="op", dry_run=True
        )
        out = capsys.readouterr().out
        assert "[pre-fill]" in out
        assert "dry_run=True" in out
        assert "would be" in out
        assert "4 bound slot(s)" in out
        # The path is rendered via repr() in the log line, so a single
        # backslash in the source value becomes two in the output.
        # Check the repr form, which is what the operator actually sees.
        assert repr("D:\\Lab") in out

    def test_real_run_log_uses_were(
        self, tooling, valid_yaml_path, capsys
    ):
        pre_fill_workspace_root_bl051(
            valid_yaml_path, tooling, actor="op", dry_run=False
        )
        out = capsys.readouterr().out
        assert "[pre-fill]" in out
        assert "dry_run=False" in out
        assert "were" in out
        assert "4 bound slot(s)" in out

    def test_zero_slots_logs_zero(
        self, tooling, valid_yaml_path, capsys
    ):
        # First run drains the plan.
        pre_fill_workspace_root_bl051(
            valid_yaml_path, tooling, actor="op", dry_run=False
        )
        capsys.readouterr()  # drain
        # Second run: empty plan.
        pre_fill_workspace_root_bl051(
            valid_yaml_path, tooling, actor="op", dry_run=True
        )
        out = capsys.readouterr().out
        assert "0 bound slot(s)" in out
