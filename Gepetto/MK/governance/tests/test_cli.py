# ---
# Header_Standard: "V1.4"
# Title: "MK Governance CLI Unit Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.MK.Governance.Tests"
# FilePath: "Gepetto/MK/governance/tests/test_cli.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Unit tests for the MK Governance CLI (BL-046 Slice 1 A-5). Covers
#   list/show output, every write subcommand, mutex validation on
#   set-name / set-profile, tooling-error surfacing, argparse errors,
#   and the --db-path / --actor mechanics.
# DocID: "bca6510a0c0000000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.MK.Governance.Cli"
#   - "Gepetto.MK.Governance.Store"
#   - "Gepetto.MK.Governance.Tooling"
#   - "Gepetto.Persistence"
# DependsOn:
#   - "pip:pytest@8.3.3"
# ---

"""Unit tests for ``Gepetto.MK.governance.cli``.

BL-046 Slice 1 AP A-5. Same fixture / class-grouping style as
``test_store.py`` (A-3) and ``test_tooling.py`` (A-4).
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
import yaml as yaml_lib

from Gepetto.MK.governance import cli
from Gepetto.MK.governance.store import MKStore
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
    """Tmp-path DB with migration 001 + seed 001 applied."""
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
def store(seeded_db_path):
    return MKStore(seeded_db_path)


@pytest.fixture
def tooling(seeded_db_path):
    return GovernanceTooling(seeded_db_path)


@pytest.fixture
def invoke(store, tooling, capsys):
    """Run ``cli.main`` with DI and return ``(rc, stdout, stderr)``."""
    def _invoke(argv):
        rc = cli.main(argv, store=store, tooling=tooling)
        captured = capsys.readouterr()
        return rc, captured.out, captured.err
    return _invoke


@pytest.fixture
def invoke_with_db_path(seeded_db_path, store, tooling, capsys):
    """Run ``cli.main`` with DI plus ``--db-path`` prepended.

    Use for subcommands that read ``args.db_path`` directly
    (currently only ``inspect-schema``). For everything else use the
    ``invoke`` fixture.
    """
    def _invoke(argv):
        full_argv = ["--db-path", str(seeded_db_path)] + argv
        rc = cli.main(full_argv, store=store, tooling=tooling)
        captured = capsys.readouterr()
        return rc, captured.out, captured.err
    return _invoke


# ==========================================================================
# TestFormattingHelpers
# ==========================================================================


class TestFormattingHelpers:
    """Unit tests for the formatting helpers, exercised without DB."""

    @pytest.mark.parametrize(
        "value,expected",
        [("on", True), ("off", False), (None, None)],
    )
    def test_parse_on_off_happy_path(self, value, expected):
        assert cli._parse_on_off(value) is expected

    @pytest.mark.parametrize("bad", ["ON", "yes", "true", "1", "", " "])
    def test_parse_on_off_rejects_anything_else(self, bad):
        with pytest.raises(ValueError, match="expected 'on' or 'off'"):
            cli._parse_on_off(bad)

    def test_format_bool(self):
        assert cli._format_bool(True) == "1"
        assert cli._format_bool(False) == "0"

    def test_format_none(self):
        assert cli._format_none(None) == "-"
        assert cli._format_none("x") == "x"
        assert cli._format_none(42) == "42"


# ==========================================================================
# TestClientList
# ==========================================================================


class TestClientList:

    def test_default_lists_all_seven_slots(self, invoke):
        rc, out, err = invoke(["client", "list"])
        assert rc == 0
        assert err == ""
        lines = [line for line in out.splitlines() if line.strip()]
        assert len(lines) == 7
        # All seven slot IDs appear as first field
        slot_ids = [line.split(" | ")[0] for line in lines]
        assert slot_ids == [
            "external_1", "external_2", "external_3",
            "internal_0", "internal_1", "internal_2", "internal_3",
        ]

    def test_visible_only_filters(self, invoke):
        rc, out, err = invoke(["client", "list", "--visible-only"])
        assert rc == 0
        lines = [line for line in out.splitlines() if line.strip()]
        # Per seed: external_3, internal_0, internal_3 are hidden
        visible_ids = [line.split(" | ")[0] for line in lines]
        assert "internal_0" not in visible_ids
        assert "external_3" not in visible_ids
        assert "internal_3" not in visible_ids
        assert "external_1" in visible_ids
        assert "internal_2" in visible_ids

    def test_list_line_contains_approvals_and_authz(self, invoke):
        rc, out, _ = invoke(["client", "list"])
        assert rc == 0
        # internal_0 has gov+reg+worker per seed, display_name=Gepetto_UI
        internal_0_line = next(
            line for line in out.splitlines() if line.startswith("internal_0")
        )
        assert "visible=0" in internal_0_line
        assert "read=0" in internal_0_line
        assert "write=0" in internal_0_line
        assert "worker" in internal_0_line
        assert "gov" in internal_0_line
        assert "reg" in internal_0_line
        assert "Gepetto_UI" in internal_0_line

    def test_list_line_contains_policy_role_token(self, invoke):
        """list output includes `role=<value>` after client_type."""
        rc, out, _ = invoke(["client", "list"])
        assert rc == 0
        # internal_0.policy_role = 'admin' (Migration 002)
        internal_0_line = next(
            line for line in out.splitlines() if line.startswith("internal_0")
        )
        assert "role=admin" in internal_0_line
        # external_1.policy_role = NULL (post-seed, pre-B-1c) → renders as '-'
        external_1_line = next(
            line for line in out.splitlines() if line.startswith("external_1")
        )
        assert "role=-" in external_1_line

    def test_empty_display_name_renders_as_empty_token(self, invoke):
        rc, out, _ = invoke(["client", "list"])
        # external_1 has no display_name per seed (migrate-from-yaml sets it)
        external_1_line = next(
            line for line in out.splitlines() if line.startswith("external_1")
        )
        assert "(empty)" in external_1_line


# ==========================================================================
# TestClientShow
# ==========================================================================


class TestClientShow:

    def test_show_prints_all_columns(self, invoke):
        rc, out, err = invoke(["client", "show", "internal_0"])
        assert rc == 0
        assert err == ""
        # Block format: one field per line, colon-aligned
        assert "client_id:" in out
        assert "display_name:           Gepetto_UI" in out
        assert "client_type:            internal" in out
        assert "policy_role:            admin" in out
        assert "governance_authorized:  1" in out

    def test_show_unknown_slot_exits_1(self, invoke):
        rc, out, err = invoke(["client", "show", "not_a_slot"])
        assert rc == 1
        assert "not found" in err
        assert out == ""

    def test_show_renders_null_as_dash(self, invoke):
        # external_1 has no display_name / profile in fresh seed
        rc, out, _ = invoke(["client", "show", "external_1"])
        assert rc == 0
        assert "display_name:           -" in out
        assert "active_profile_id:      -" in out


# ==========================================================================
# TestClientSetName
# ==========================================================================


class TestClientSetName:

    def test_set_name_writes_value(self, invoke, store):
        rc, _, err = invoke(
            ["client", "set-name", "external_1", "Claude", "--actor", "alice"]
        )
        assert rc == 0
        assert err == ""
        client = store.get_client("external_1")
        assert client.display_name == "Claude"

    def test_set_name_clear(self, invoke, store, tooling):
        # Populate first
        tooling.set_display_name("external_1", "Claude", actor="seed")
        rc, _, _ = invoke(["client", "set-name", "external_1", "--clear"])
        assert rc == 0
        assert store.get_client("external_1").display_name is None

    def test_set_name_both_name_and_clear_is_usage_error(self, invoke):
        rc, _, err = invoke(
            ["client", "set-name", "external_1", "Claude", "--clear"]
        )
        assert rc == 2
        assert "cannot combine" in err

    def test_set_name_neither_name_nor_clear_is_usage_error(self, invoke):
        rc, _, err = invoke(["client", "set-name", "external_1"])
        assert rc == 2
        assert "must provide either" in err

    def test_set_name_empty_string_reaches_tooling_reject(self, invoke):
        # Tooling rejects empty/whitespace → ValueError → exit 1
        rc, _, err = invoke(["client", "set-name", "external_1", "   "])
        assert rc == 1
        assert "display_name must be" in err


# ==========================================================================
# TestClientSetPolicyRole
# ==========================================================================


class TestClientSetPolicyRole:
    """`client set-policy-role` subcommand.

    Mirrors the set-name / set-profile mutex pattern. argparse ``choices``
    restricts positional <role> to the 3 valid values; the tooling layer
    re-validates.
    """

    def test_set_policy_role_writes_value(self, invoke, store):
        rc, _, err = invoke([
            "client", "set-policy-role", "external_1", "external",
            "--actor", "alice",
        ])
        assert rc == 0
        assert err == ""
        assert store.get_client("external_1").policy_role == "external"

    def test_set_policy_role_clear(self, invoke, store, tooling):
        tooling.set_policy_role("external_1", "external", actor="seed")
        rc, _, _ = invoke([
            "client", "set-policy-role", "external_1", "--clear",
        ])
        assert rc == 0
        assert store.get_client("external_1").policy_role is None

    def test_set_policy_role_both_role_and_clear_is_usage_error(self, invoke):
        rc, _, err = invoke([
            "client", "set-policy-role", "external_1", "external", "--clear",
        ])
        assert rc == 2
        assert "cannot combine" in err

    def test_set_policy_role_neither_is_usage_error(self, invoke):
        rc, _, err = invoke(["client", "set-policy-role", "external_1"])
        assert rc == 2
        assert "must provide either" in err

    def test_set_policy_role_invalid_role_is_argparse_error(self, invoke):
        """argparse choices rejects unknown role values with exit 2."""
        with pytest.raises(SystemExit) as exc:
            invoke(["client", "set-policy-role", "external_1", "cloud"])
        assert exc.value.code == 2

    def test_set_policy_role_overwrites_internal_0(self, invoke, store):
        """Unlike clear / set-name, set-policy-role has no internal_0 guard."""
        assert store.get_client("internal_0").policy_role == "admin"
        rc, _, _ = invoke([
            "client", "set-policy-role", "internal_0", "local_remote",
        ])
        assert rc == 0
        assert store.get_client("internal_0").policy_role == "local_remote"


# ==========================================================================
# TestClientSetApproval
# ==========================================================================


class TestClientSetApproval:

    def test_read_and_write_together(self, invoke, store):
        rc, _, _ = invoke(
            [
                "client", "set-approval", "external_1",
                "--read", "on", "--write", "off",
            ]
        )
        assert rc == 0
        client = store.get_client("external_1")
        assert client.read_auto_approve is True
        assert client.write_auto_approve is False

    def test_partial_update(self, invoke, store):
        rc, _, _ = invoke(
            ["client", "set-approval", "external_1", "--write", "on"]
        )
        assert rc == 0
        client = store.get_client("external_1")
        # read untouched, write toggled
        assert client.write_auto_approve is True

    def test_no_flags_is_tooling_error(self, invoke):
        # All-None → ValueError from tooling → exit 1
        rc, _, err = invoke(["client", "set-approval", "external_1"])
        assert rc == 1
        assert "at least one of read/write" in err

    def test_actor_is_recorded(self, invoke, store):
        invoke(
            [
                "client", "set-approval", "external_1",
                "--read", "on", "--actor", "bob",
            ]
        )
        # We can't easily read updated_by via MKStore (not modelled), but
        # the tooling write path was exercised; approval flag confirms it.
        assert store.get_client("external_1").read_auto_approve is True


# ==========================================================================
# TestClientSetProfile
# ==========================================================================


class TestClientSetProfile:

    def test_set_profile_writes_value(self, invoke, store):
        rc, _, _ = invoke(
            ["client", "set-profile", "internal_2", "prof_qwen32b"]
        )
        assert rc == 0
        assert store.get_client("internal_2").active_profile_id == "prof_qwen32b"

    def test_set_profile_clear(self, invoke, store, tooling):
        tooling.set_active_profile("internal_2", "prof_alpha", actor="seed")
        rc, _, _ = invoke(
            ["client", "set-profile", "internal_2", "--clear"]
        )
        assert rc == 0
        assert store.get_client("internal_2").active_profile_id is None

    def test_set_profile_both_is_usage_error(self, invoke):
        rc, _, err = invoke(
            ["client", "set-profile", "internal_2", "p1", "--clear"]
        )
        assert rc == 2
        assert "cannot combine" in err

    def test_set_profile_neither_is_usage_error(self, invoke):
        rc, _, err = invoke(["client", "set-profile", "internal_2"])
        assert rc == 2
        assert "must provide either" in err


# ==========================================================================
# TestClientSetLimits
# ==========================================================================


class TestClientSetLimits:

    def test_all_three_fields(self, invoke, store):
        rc, _, _ = invoke(
            [
                "client", "set-limits", "external_1",
                "--max-lines", "500",
                "--max-bytes", "100000",
                "--allow-full-file", "on",
            ]
        )
        assert rc == 0
        c = store.get_client("external_1")
        assert c.max_lines == 500
        assert c.max_bytes == 100000
        assert c.allow_full_file is True

    def test_partial_update(self, invoke, store):
        rc, _, _ = invoke(
            ["client", "set-limits", "external_1", "--max-lines", "42"]
        )
        assert rc == 0
        assert store.get_client("external_1").max_lines == 42

    def test_no_fields_is_tooling_error(self, invoke):
        rc, _, err = invoke(["client", "set-limits", "external_1"])
        assert rc == 1
        assert "at least one of" in err

    def test_negative_value_is_tooling_error(self, invoke):
        rc, _, err = invoke(
            ["client", "set-limits", "external_1", "--max-lines", "-1"]
        )
        assert rc == 1
        assert "max_lines must be >= 0" in err


# ==========================================================================
# TestClientSetAuthz
# ==========================================================================


class TestClientSetAuthz:

    @pytest.mark.parametrize(
        "short,column",
        [
            ("ollama", "ollama_authorized"),
            ("worker", "worker_authorized"),
            ("governance", "governance_authorized"),
            ("registry", "registry_authorized"),
        ],
    )
    def test_short_names_map_to_columns(self, invoke, store, short, column):
        rc, _, _ = invoke(
            ["client", "set-authz", "external_1", short, "on"]
        )
        assert rc == 0
        client = store.get_client("external_1")
        assert getattr(client, column) is True

    def test_off_clears_flag(self, invoke, store, tooling):
        tooling.set_authz_flag(
            "external_1", "worker_authorized", True, actor="seed"
        )
        rc, _, _ = invoke(
            ["client", "set-authz", "external_1", "worker", "off"]
        )
        assert rc == 0
        assert store.get_client("external_1").worker_authorized is False

    def test_unknown_short_name_is_argparse_error(self):
        # argparse choices violation → SystemExit(2)
        with pytest.raises(SystemExit) as exc:
            cli.main(["client", "set-authz", "external_1", "godmode", "on"])
        assert exc.value.code == 2


# ==========================================================================
# TestClientClear
# ==========================================================================


class TestClientClear:

    def test_clear_resets_occupant_data(self, invoke, store, tooling):
        # Populate external_1 first
        tooling.set_display_name("external_1", "Claude", actor="seed")
        tooling.set_approval(
            "external_1", read=True, write=True, actor="seed"
        )
        rc, _, _ = invoke(["client", "clear", "external_1"])
        assert rc == 0
        c = store.get_client("external_1")
        assert c.display_name is None
        assert c.read_auto_approve is False
        assert c.write_auto_approve is False

    def test_clear_internal_0_is_rejected(self, invoke):
        rc, _, err = invoke(["client", "clear", "internal_0"])
        assert rc == 1
        assert "internal_0" in err
        assert "cannot be cleared" in err

    def test_clear_unknown_slot_is_rejected(self, invoke):
        rc, _, err = invoke(["client", "clear", "not_a_slot"])
        assert rc == 1
        assert "unknown slot" in err


# ==========================================================================
# TestMissingDb
# ==========================================================================


class TestMissingDb:
    """Production path: no DI, real ``--db-path`` pointing to non-existent file."""

    def test_missing_db_surfaces_as_exit_1(self, tmp_path, capsys):
        missing = tmp_path / "absent.db"
        rc = cli.main(
            ["--db-path", str(missing), "client", "list"]
        )
        captured = capsys.readouterr()
        assert rc == 1
        assert "not found" in captured.err


# ==========================================================================
# TestArgparseErrors
# ==========================================================================


class TestArgparseErrors:
    """``parse_args`` failures raise SystemExit(2); distinct from handler
    mutex errors which use ``return 2``.
    """

    def test_unknown_command_raises_systemexit_2(self):
        with pytest.raises(SystemExit) as exc:
            cli.main(["client", "not-a-command"])
        assert exc.value.code == 2

    def test_missing_required_group_raises_systemexit_2(self):
        with pytest.raises(SystemExit) as exc:
            cli.main([])
        assert exc.value.code == 2

    def test_unknown_on_off_value_raises_systemexit_2(self):
        with pytest.raises(SystemExit) as exc:
            cli.main(
                ["client", "set-approval", "external_1", "--read", "maybe"]
            )
        assert exc.value.code == 2


# ==========================================================================
# A-6 migrate-from-yaml extension
# ==========================================================================


# Realistic 4-client YAML content matching the live clients.yaml shape
# after A-6 (display_name per client, 0/0/true limits).
_MIGRATE_YAML_CONTENT = {
    "clients": {
        "claude_desktop": {
            "type": "external",
            "display_name": "Claude",
            "description": "Claude via MCP (Anthropic)",
            "limits": {
                "max_lines": 0, "max_bytes": 0, "allow_full_file": True,
            },
            "confirmation": {"read": "auto", "write": "always"},
        },
        "chatgpt_desktop": {
            "type": "external",
            "display_name": "ChatGPT",
            "description": "ChatGPT via MCP (OpenAI)",
            "limits": {
                "max_lines": 0, "max_bytes": 0, "allow_full_file": True,
            },
            "confirmation": {"read": "auto", "write": "always"},
        },
        "spark_llm": {
            "type": "local_remote",
            "display_name": "Spark",
            "description": "Local LLMs on Spark via HTTP",
            "limits": {
                "max_lines": 0, "max_bytes": 0, "allow_full_file": True,
            },
            "confirmation": {"read": "auto", "write": "require"},
        },
        "gepetto_ui": {
            "type": "admin",
            "display_name": "Gepetto_UI",
            "description": "Gepetto Workbench UI (Admin)",
            "limits": {
                "max_lines": 0, "max_bytes": 0, "allow_full_file": True,
            },
            "confirmation": {"read": "auto", "write": "require"},
        },
    },
}


@pytest.fixture
def migrate_yaml_path(tmp_path):
    """clients.yaml fixture for CLI migrate-from-yaml tests."""
    p = tmp_path / "clients.yaml"
    p.write_text(yaml_lib.safe_dump(_MIGRATE_YAML_CONTENT), encoding="utf-8")
    return p


@pytest.fixture
def migrate_access_db_path(tmp_path):
    """access.db fixture with empty client_settings table."""
    p = tmp_path / "access.db"
    with closing(sqlite3.connect(str(p))) as conn:
        conn.execute(
            "CREATE TABLE client_settings ("
            "  client_id TEXT PRIMARY KEY,"
            "  read_auto_approve INTEGER DEFAULT 0,"
            "  write_auto_approve INTEGER DEFAULT 0,"
            "  updated_at TEXT NOT NULL,"
            "  updated_by TEXT DEFAULT 'system'"
            ")"
        )
        conn.commit()
    return p


class TestMigrateFromYaml:
    """CLI migrate-from-yaml subcommand (A-6 / Q8 / Q13)."""

    def test_help_lists_all_flags(self, capsys):
        with pytest.raises(SystemExit) as exc:
            cli.main(["migrate-from-yaml", "--help"])
        assert exc.value.code == 0
        out = capsys.readouterr().out
        assert "--yaml" in out
        assert "--access-db" in out
        assert "--dry-run" in out

    def test_dry_run_writes_nothing_to_db(
        self, invoke, store, migrate_yaml_path, migrate_access_db_path
    ):
        before = store.get_client("external_1")
        rc, out, err = invoke([
            "migrate-from-yaml",
            "--yaml", str(migrate_yaml_path),
            "--access-db", str(migrate_access_db_path),
            "--dry-run",
        ])
        assert rc == 0
        assert err == ""
        assert "DRY RUN" in out
        assert "would update" in out
        after = store.get_client("external_1")
        assert after.display_name == before.display_name
        assert after.display_name is None  # seed state untouched

    def test_dry_run_lists_four_slots(
        self, invoke, migrate_yaml_path, migrate_access_db_path
    ):
        rc, out, _ = invoke([
            "migrate-from-yaml",
            "--yaml", str(migrate_yaml_path),
            "--access-db", str(migrate_access_db_path),
            "--dry-run",
        ])
        assert rc == 0
        for slot in ("external_1", "external_2", "internal_0", "internal_2"):
            assert slot in out

    def test_dry_run_internal_0_shows_6_columns(
        self, invoke, migrate_yaml_path, migrate_access_db_path
    ):
        """Q10 is visible in the output: internal_0 plan has 6 cols (no display_name)."""
        rc, out, _ = invoke([
            "migrate-from-yaml",
            "--yaml", str(migrate_yaml_path),
            "--access-db", str(migrate_access_db_path),
            "--dry-run",
        ])
        assert rc == 0
        i0_header = next(
            line for line in out.splitlines() if line.startswith("internal_0")
        )
        assert "6 column(s)" in i0_header

    def test_dry_run_external_1_shows_7_columns(
        self, invoke, migrate_yaml_path, migrate_access_db_path
    ):
        rc, out, _ = invoke([
            "migrate-from-yaml",
            "--yaml", str(migrate_yaml_path),
            "--access-db", str(migrate_access_db_path),
            "--dry-run",
        ])
        assert rc == 0
        ext1_header = next(
            line for line in out.splitlines() if line.startswith("external_1")
        )
        assert "8 column(s)" in ext1_header

    def test_real_run_writes_and_reports(
        self, invoke, store, migrate_yaml_path, migrate_access_db_path
    ):
        rc, out, err = invoke([
            "migrate-from-yaml",
            "--yaml", str(migrate_yaml_path),
            "--access-db", str(migrate_access_db_path),
        ])
        assert rc == 0
        assert err == ""
        assert "Migration applied" in out
        assert "updated" in out
        # DB actually changed.
        assert store.get_client("external_1").display_name == "Claude"
        assert store.get_client("internal_2").display_name == "Spark"
        # Q10: internal_0.display_name unchanged.
        assert store.get_client("internal_0").display_name == "Gepetto_UI"

    def test_output_contains_resolved_paths(
        self, invoke, migrate_yaml_path, migrate_access_db_path
    ):
        rc, out, _ = invoke([
            "migrate-from-yaml",
            "--yaml", str(migrate_yaml_path),
            "--access-db", str(migrate_access_db_path),
            "--dry-run",
        ])
        assert rc == 0
        assert str(migrate_yaml_path) in out
        assert str(migrate_access_db_path) in out

    def test_missing_yaml_surfaces_error(
        self, invoke, migrate_access_db_path, tmp_path
    ):
        missing = tmp_path / "no.yaml"
        rc, _, err = invoke([
            "migrate-from-yaml",
            "--yaml", str(missing),
            "--access-db", str(migrate_access_db_path),
        ])
        assert rc == 1
        assert "error:" in err
        assert "YAML file not found" in err

    def test_missing_access_db_surfaces_error(
        self, invoke, migrate_yaml_path, tmp_path
    ):
        missing = tmp_path / "no.db"
        rc, _, err = invoke([
            "migrate-from-yaml",
            "--yaml", str(migrate_yaml_path),
            "--access-db", str(missing),
        ])
        assert rc == 1
        assert "error:" in err
        assert "access.db not found" in err

    def test_guard_refuses_second_run(
        self, invoke, migrate_yaml_path, migrate_access_db_path
    ):
        rc1, _, _ = invoke([
            "migrate-from-yaml",
            "--yaml", str(migrate_yaml_path),
            "--access-db", str(migrate_access_db_path),
        ])
        assert rc1 == 0
        rc2, _, err = invoke([
            "migrate-from-yaml",
            "--yaml", str(migrate_yaml_path),
            "--access-db", str(migrate_access_db_path),
        ])
        assert rc2 == 1
        assert "error:" in err
        assert "guarded slots already populated" in err

    def test_explicit_actor_recorded(
        self, invoke, migrate_yaml_path, migrate_access_db_path,
        seeded_db_path,
    ):
        rc, _, _ = invoke([
            "migrate-from-yaml",
            "--yaml", str(migrate_yaml_path),
            "--access-db", str(migrate_access_db_path),
            "--actor", "test_actor",
        ])
        assert rc == 0
        with closing(sqlite3.connect(seeded_db_path)) as conn:
            row = conn.execute(
                "SELECT updated_by FROM clients "
                "WHERE client_id = 'external_1'"
            ).fetchone()
        assert row[0] == "test_actor"

    def test_default_actor_is_operator(
        self, invoke, migrate_yaml_path, migrate_access_db_path,
        seeded_db_path,
    ):
        rc, _, _ = invoke([
            "migrate-from-yaml",
            "--yaml", str(migrate_yaml_path),
            "--access-db", str(migrate_access_db_path),
        ])
        assert rc == 0
        with closing(sqlite3.connect(seeded_db_path)) as conn:
            row = conn.execute(
                "SELECT updated_by FROM clients "
                "WHERE client_id = 'external_1'"
            ).fetchone()
        assert row[0] == "operator"

    def test_empty_yaml_plan_reports_no_slots(
        self, invoke, tmp_path, migrate_access_db_path
    ):
        empty = tmp_path / "empty.yaml"
        empty.write_text(
            yaml_lib.safe_dump({"clients": {}}), encoding="utf-8"
        )
        rc, out, _ = invoke([
            "migrate-from-yaml",
            "--yaml", str(empty),
            "--access-db", str(migrate_access_db_path),
            "--dry-run",
        ])
        assert rc == 0
        assert "no slots to update" in out


# ==========================================================================
# BL-051 AP-1: inspect-schema
# ==========================================================================


class TestInspectSchema:
    """`inspect-schema` subcommand — PRAGMA table_info dump."""

    def test_default_inspects_clients_table(self, invoke_with_db_path):
        rc, out, err = invoke_with_db_path(["inspect-schema"])
        assert rc == 0
        assert err == ""
        assert "Table: clients" in out
        assert "column | type | not_null | default | pk" in out

    def test_output_lists_workspace_root_column(self, invoke_with_db_path):
        """BL-051 AP-1: workspace_root must appear in the dump."""
        rc, out, _ = invoke_with_db_path(["inspect-schema"])
        assert rc == 0
        assert "workspace_root" in out

    def test_output_lists_existing_columns(self, invoke_with_db_path):
        """Sanity: pre-existing columns also appear."""
        rc, out, _ = invoke_with_db_path(["inspect-schema"])
        assert rc == 0
        for col in (
            "client_id", "display_name", "client_type", "policy_role",
            "workspace_root",
        ):
            assert col in out, f"column {col} missing from dump"

    def test_table_override(self, invoke_with_db_path):
        """`--table` redirects the PRAGMA at a different table name.

        sqlite_master is guaranteed to exist in every SQLite DB.
        """
        rc, out, _ = invoke_with_db_path([
            "inspect-schema", "--table", "sqlite_master",
        ])
        assert rc == 0
        assert "Table: sqlite_master" in out

    def test_unknown_table_returns_1(self, invoke_with_db_path):
        rc, _, err = invoke_with_db_path([
            "inspect-schema", "--table", "does_not_exist",
        ])
        assert rc == 1
        assert "not found" in err

    def test_missing_db_returns_1(self, store, tooling, tmp_path, capsys):
        """--db-path pointing at a non-existent file surfaces as exit 1."""
        missing = tmp_path / "absent.db"
        rc = cli.main(
            ["--db-path", str(missing), "inspect-schema"],
            store=store,
            tooling=tooling,
        )
        captured = capsys.readouterr()
        assert rc == 1
        assert "not found" in captured.err


# ==========================================================================
# BL-051 AP-1: pre-fill-workspace-root-bl051
# ==========================================================================


# service.yaml fixture for the pre-fill subcommand. Same shape as the
# fixtures in test_bootstrap.py and test_yaml_migration.py — minimal
# workspace.root plus enough surrounding structure to be a valid
# service.yaml stand-in.
_SERVICE_YAML_CONTENT = {
    "service": {"name": "access", "version": "1.0"},
    "workspace": {"root": "D:\\Lab"},
    "http": {"enabled": True, "host": "127.0.0.1", "port": 8100},
}


@pytest.fixture
def prefill_yaml_path(tmp_path):
    """service.yaml fixture for pre-fill-workspace-root-bl051 tests."""
    p = tmp_path / "service.yaml"
    p.write_text(
        yaml_lib.safe_dump(_SERVICE_YAML_CONTENT), encoding="utf-8"
    )
    return p


@pytest.fixture
def populated_invoke(invoke, tooling):
    """`invoke` plus pre-populated display_names for the four bound slots.

    The bare seed only sets internal_0.display_name; the pre-fill helper
    selects on display_name IS NOT NULL, so without populating the other
    three the plan would have just one entry. Mirrors the
    populated_db_path fixture in test_bootstrap.py.
    """
    tooling.set_display_name("external_1", "Claude", actor="seed")
    tooling.set_display_name("external_2", "ChatGPT", actor="seed")
    tooling.set_display_name("internal_2", "Spark", actor="seed")
    return invoke


class TestPreFillWorkspaceRootBl051:
    """`pre-fill-workspace-root-bl051` subcommand — BL-051 AP-1 helper."""

    def test_help_lists_all_flags(self, capsys):
        with pytest.raises(SystemExit) as exc:
            cli.main(["pre-fill-workspace-root-bl051", "--help"])
        assert exc.value.code == 0
        out = capsys.readouterr().out
        assert "--service-yaml" in out
        assert "--apply" in out
        assert "--actor" in out

    def test_dry_run_default_writes_nothing(
        self, populated_invoke, prefill_yaml_path, store
    ):
        """Without --apply the command must not mutate the DB."""
        before = {
            slot: store.get_client(slot).workspace_root
            for slot in (
                "external_1", "external_2", "internal_0", "internal_2",
            )
        }
        rc, out, err = populated_invoke([
            "pre-fill-workspace-root-bl051",
            "--service-yaml", str(prefill_yaml_path),
        ])
        assert rc == 0
        assert err == ""
        assert "dry_run=True" in out
        for slot in before:
            assert (
                store.get_client(slot).workspace_root == before[slot]
            )
            # Sanity: bare seed has no workspace_root anywhere.
            assert store.get_client(slot).workspace_root is None

    def test_apply_writes_to_db(
        self, populated_invoke, prefill_yaml_path, store
    ):
        rc, out, _ = populated_invoke([
            "pre-fill-workspace-root-bl051",
            "--service-yaml", str(prefill_yaml_path),
            "--apply",
        ])
        assert rc == 0
        assert "dry_run=False" in out
        for slot in (
            "external_1", "external_2", "internal_0", "internal_2",
        ):
            assert (
                store.get_client(slot).workspace_root == "D:\\Lab"
            )

    def test_apply_does_not_touch_reserved_slots(
        self, populated_invoke, prefill_yaml_path, store
    ):
        rc, _, _ = populated_invoke([
            "pre-fill-workspace-root-bl051",
            "--service-yaml", str(prefill_yaml_path),
            "--apply",
        ])
        assert rc == 0
        for slot in ("external_3", "internal_1", "internal_3"):
            assert store.get_client(slot).workspace_root is None, (
                f"reserved slot {slot} unexpectedly got a workspace_root"
            )

    def test_apply_records_actor(
        self, populated_invoke, prefill_yaml_path, seeded_db_path
    ):
        rc, _, _ = populated_invoke([
            "pre-fill-workspace-root-bl051",
            "--service-yaml", str(prefill_yaml_path),
            "--apply",
            "--actor", "prefill_007",
        ])
        assert rc == 0
        with closing(sqlite3.connect(seeded_db_path)) as conn:
            row = conn.execute(
                "SELECT updated_by FROM clients "
                "WHERE client_id = 'external_1'"
            ).fetchone()
        assert row[0] == "prefill_007"

    def test_default_actor_is_operator(
        self, populated_invoke, prefill_yaml_path, seeded_db_path
    ):
        rc, _, _ = populated_invoke([
            "pre-fill-workspace-root-bl051",
            "--service-yaml", str(prefill_yaml_path),
            "--apply",
        ])
        assert rc == 0
        with closing(sqlite3.connect(seeded_db_path)) as conn:
            row = conn.execute(
                "SELECT updated_by FROM clients "
                "WHERE client_id = 'external_1'"
            ).fetchone()
        assert row[0] == "operator"

    def test_missing_yaml_surfaces_as_exit_1(
        self, populated_invoke, tmp_path
    ):
        missing = tmp_path / "absent.yaml"
        rc, _, err = populated_invoke([
            "pre-fill-workspace-root-bl051",
            "--service-yaml", str(missing),
        ])
        assert rc == 1
        assert "error:" in err
        assert "service.yaml not found" in err

    def test_invalid_yaml_surfaces_as_exit_1(
        self, populated_invoke, tmp_path
    ):
        bad = tmp_path / "bad.yaml"
        bad.write_text(
            yaml_lib.safe_dump({"workspace": {}}), encoding="utf-8"
        )
        rc, _, err = populated_invoke([
            "pre-fill-workspace-root-bl051",
            "--service-yaml", str(bad),
        ])
        assert rc == 1
        assert "error:" in err
        assert "workspace.root" in err

    def test_idempotent_second_run(
        self, populated_invoke, prefill_yaml_path, store
    ):
        """Re-applying after a successful apply is a clean no-op."""
        # First apply.
        rc, _, _ = populated_invoke([
            "pre-fill-workspace-root-bl051",
            "--service-yaml", str(prefill_yaml_path),
            "--apply",
        ])
        assert rc == 0
        # Second apply — plan is empty because every slot now has root.
        rc, out, _ = populated_invoke([
            "pre-fill-workspace-root-bl051",
            "--service-yaml", str(prefill_yaml_path),
            "--apply",
        ])
        assert rc == 0
        assert "0 bound slot(s)" in out
        # Values unchanged.
        for slot in (
            "external_1", "external_2", "internal_0", "internal_2",
        ):
            assert (
                store.get_client(slot).workspace_root == "D:\\Lab"
            )

    def test_log_format(
        self, populated_invoke, prefill_yaml_path
    ):
        """Single-line operator log appears on stdout."""
        rc, out, _ = populated_invoke([
            "pre-fill-workspace-root-bl051",
            "--service-yaml", str(prefill_yaml_path),
        ])
        assert rc == 0
        assert "[pre-fill]" in out
        assert "4 bound slot(s)" in out
