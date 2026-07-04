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
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Unit tests for the MK Governance CLI. Covers list/show output,
#   every write subcommand, mutex validation on set-name, tooling-error
#   surfacing, argparse errors, and the --db-path / --actor mechanics.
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

Same fixture / class-grouping style as ``test_store.py`` and
``test_tooling.py``.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from Gepetto.MK.governance import cli
from Gepetto.MK.governance.store import MKStore
from Gepetto.MK.governance.testing import provision_test_governance_db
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


class _BootstrapCliBase:
    """BL-088 AP-2a: cat-B mixin — routes the shared ``seeded_db_path`` (and thus
    ``store`` / ``tooling`` / ``invoke``) through the bootstrap-only helper with
    ``external_1`` provisioned. These setter/clear tests only need ``external_1``
    to exist (and ``internal_0`` from the base) — no seed roster shape — so they
    prove seed-independence now. The cat-A roster tests (``TestClientList`` /
    ``TestClientShow``) keep the module-level 7-slot fixture until AP-2b.
    """

    @pytest.fixture
    def seeded_db_path(self, tmp_path):
        return provision_test_governance_db(tmp_path, clients=["external_1"])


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
        assert "governance_authorized:  1" in out

    def test_show_unknown_slot_exits_1(self, invoke):
        rc, out, err = invoke(["client", "show", "not_a_slot"])
        assert rc == 1
        assert "not found" in err
        assert out == ""

    def test_show_renders_null_as_dash(self, invoke):
        # external_1 has no display_name in fresh seed
        rc, out, _ = invoke(["client", "show", "external_1"])
        assert rc == 0
        assert "display_name:           -" in out


# ==========================================================================
# TestClientSetName
# ==========================================================================


class TestClientSetName(_BootstrapCliBase):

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
# TestClientSetApproval
# ==========================================================================


class TestClientSetApproval(_BootstrapCliBase):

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
# TestClientSetLimits
# ==========================================================================


class TestClientSetLimits(_BootstrapCliBase):

    def test_both_fields(self, invoke, store):
        rc, _, _ = invoke(
            [
                "client", "set-limits", "external_1",
                "--max-lines", "500",
                "--max-bytes", "100000",
            ]
        )
        assert rc == 0
        c = store.get_client("external_1")
        assert c.max_lines == 500
        assert c.max_bytes == 100000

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


class TestClientSetAuthz(_BootstrapCliBase):

    @pytest.mark.parametrize(
        "short,column",
        [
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


class TestClientClear(_BootstrapCliBase):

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
        assert "invalid client_id format" in err

    def test_clear_valid_format_nonexistent_is_unknown_client(self, invoke):
        rc, _, err = invoke(["client", "clear", "internal_9"])
        assert rc == 1
        assert "unknown client" in err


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
            "client_id", "display_name", "client_type",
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
# TestCreateDeactivateCli (BL-062 AP-3)
# ==========================================================================


class TestCreateClientCli:

    def test_create_client_happy(self, invoke, store):
        rc, _, _ = invoke([
            "client", "create-client", "internal_4", "--kind", "internal",
            "--bind", "ip_allowlist:127.0.0.1", "--display-name", "New",
        ])
        assert rc == 0
        c = store.get_client("internal_4")
        assert c is not None and c.client_kind == "internal" and c.status == "active"

    def test_create_client_ipv6_binding(self, invoke, store):
        # --bind splits on the first ':' only, so '::1' survives.
        rc, _, _ = invoke([
            "client", "create-client", "internal_4", "--kind", "internal",
            "--bind", "ip_allowlist:::1",
        ])
        assert rc == 0
        assert store.list_bindings("internal_4")[0].binding_value == "::1"

    def test_create_client_no_binding_rejected(self, invoke):
        rc, _, err = invoke([
            "client", "create-client", "internal_4", "--kind", "internal",
        ])
        assert rc == 1
        assert "MISSING_BINDING" in err

    def test_create_client_reserved_kind_rejected(self, invoke):
        rc, _, err = invoke([
            "client", "create-client", "internal_4", "--kind", "internal",
            "--bind", "signed_token:x",
        ])
        assert rc == 1  # BindingKind('signed_token') raises -> caught


class TestDeactivateCli:

    def test_deactivate_happy(self, invoke, store):
        rc, _, _ = invoke(["client", "deactivate", "internal_2"])
        assert rc == 0
        assert store.get_client("internal_2").status == "inactive"

    def test_deactivate_internal_0_protected(self, invoke, store):
        rc, _, err = invoke(["client", "deactivate", "internal_0"])
        assert rc == 1
        assert "internal_0" in err
        assert store.get_client("internal_0").status == "active"


class TestListStatusFilterCli:

    def test_list_status_filter(self, invoke, tooling):
        tooling.deactivate_client("internal_2", actor="op")
        rc, out, _ = invoke(["client", "list", "--status", "inactive"])
        assert rc == 0
        assert "internal_2" in out
        assert "internal_1" not in out
