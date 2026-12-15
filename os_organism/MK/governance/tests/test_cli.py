"""Unit tests for ``os_organism.MK.governance.cli``.

Same fixture / class-grouping style as ``test_store.py`` and
``test_tooling.py``.
"""
from __future__ import annotations

import pytest

from os_organism.MK.governance import cli
from os_organism.MK.governance import store as store_mod
from os_organism.MK.governance.store import MKStore
from os_organism.MK.governance.testing import (
    make_test_governance_db,
)
from os_organism.MK.governance.tests.test_store import (
    entries,
    marked_governance,
    run_as_production,
    set_schema_version,
)
from os_organism.MK.governance.tooling import GovernanceTooling
from os_organism.persistence.tests.test_state_root import mark_state_root

# ==========================================================================
# Fixtures
# ==========================================================================


@pytest.fixture
def seeded_db_path(tmp_path, governance_template):
    """Tmp-path DB with every migration (schema 7, BL-165 R2) + seed 001."""
    return governance_template(tmp_path)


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


@pytest.fixture(scope="class")
def shared_seeded_db(tmp_path_factory, governance_template):
    """One seeded DB shared by a class whose tests only read."""
    return governance_template(tmp_path_factory.mktemp("read"))


@pytest.fixture(scope="class")
def shared_bootstrap_db(tmp_path_factory, governance_template):
    """One bootstrap-only DB (+ external_1, internal_2) shared by a read-only class."""
    return governance_template(
        tmp_path_factory.mktemp("read"), clients=["external_1", "internal_2"]
    )


class _BootstrapCliBase:
    """Mixin — routes the shared ``seeded_db_path`` (and thus
    ``store`` / ``tooling`` / ``invoke``) through the bootstrap-only helper with
    ``external_1`` + ``internal_2`` provisioned via create_client. These
    setter / clear / show / deactivate / status-filter tests only need those
    clients (plus ``internal_0`` from the base) to *exist* — no seed roster
    shape — so they run seed-independent on a bootstrap-only DB.
    """

    @pytest.fixture
    def seeded_db_path(self, tmp_path, governance_template):
        return governance_template(
            tmp_path, clients=["external_1", "internal_2"]
        )


# ==========================================================================
# TestFormattingHelpers
# ==========================================================================


@pytest.mark.tier_b
class TestFormattingHelpers:
    """Formatting helpers — exercised without a DB."""

    @pytest.mark.parametrize(
        "value,expected",
        [("on", True), ("off", False), ("ON", ValueError)],
    )
    def test_parse_on_off(self, value, expected):
        if expected is ValueError:
            with pytest.raises(ValueError, match="expected 'on' or 'off'"):
                cli._parse_on_off(value)
        else:
            assert cli._parse_on_off(value) is expected

    def test_format_bool(self):
        assert cli._format_bool(True) == "1"
        assert cli._format_bool(False) == "0"

    def test_format_none(self):
        assert cli._format_none(None) == "-"
        assert cli._format_none("x") == "x"
        assert cli._format_none(42) == "42"


# ==========================================================================
# TestClientShow
# ==========================================================================
# roster no longer comes from the seed, so client-list coverage is
# gone; `client show` runs on a bootstrap-only DB (internal_0 + provisioned
# external_1).


@pytest.mark.tier_b
class TestClientShow:

    @pytest.fixture
    def seeded_db_path(self, shared_bootstrap_db):
        return shared_bootstrap_db

    def test_show_prints_all_columns(self, invoke):
        rc, out, err = invoke(["client", "show", "internal_0"])
        assert rc == 0
        assert err == ""
        # Block format: one field per line, colon-aligned
        assert "client_id:" in out
        assert "display_name:           Gepetto_UI" in out
        assert "client_type:            internal" in out
        assert "governance_authorized:  1" in out
        assert (
            "grants:                 "
            "file_access.read=session,file_access.write=confirmation"
        ) in out
        assert "auto_approve" not in out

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


@pytest.mark.tier_b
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
# TestClientGrants
# ==========================================================================


class TestClientGrants(_BootstrapCliBase):

    def test_set_grant(self, invoke, store):
        rc, out, err = invoke([
            "client", "set-grant", "external_1",
            "--cluster", "file_access", "--kind", "read", "--mode", "auto",
        ])
        assert (rc, out, err) == (0, "", "")
        assert dict(store.get_client("external_1").grants["file_access"]) == {
            "read": "auto", "write": "confirmation",
        }

    def test_set_grant_mode_is_argparse_choice(self):
        with pytest.raises(SystemExit) as exc:
            cli.main([
                "client", "set-grant", "external_1",
                "--cluster", "file_access", "--kind", "read", "--mode", "workflow",
            ])
        assert exc.value.code == 2

    @pytest.mark.parametrize("missing", ["--cluster", "--kind", "--mode"])
    def test_set_grant_requires_all_options(self, missing):
        argv = {"--cluster": "file_access", "--kind": "read", "--mode": "auto"}
        del argv[missing]
        with pytest.raises(SystemExit) as exc:
            cli.main(["client", "set-grant", "external_1",
                      *[x for kv in argv.items() for x in kv]])
        assert exc.value.code == 2

    def test_set_grant_blank_id_is_tooling_error(self, invoke):
        rc, _, err = invoke([
            "client", "set-grant", "external_1",
            "--cluster", " ", "--kind", "read", "--mode", "auto",
        ])
        assert rc == 1
        assert "cluster must be a non-empty, unpadded string" in err

    def test_revoke_grant(self, invoke, store):
        rc, out, _ = invoke([
            "client", "revoke-grant", "external_1",
            "--cluster", "file_access", "--kind", "write",
        ])
        assert (rc, out) == (0, "")
        assert dict(store.get_client("external_1").grants) == {
            "file_access": {"read": "session"},
        }

    def test_revoke_absent_grant_reports_and_succeeds(self, invoke):
        rc, out, _ = invoke([
            "client", "revoke-grant", "external_1",
            "--cluster", "tests", "--kind", "run",
        ])
        assert rc == 0
        assert "no grant tests.run on external_1; nothing revoked" in out

    def test_revoke_internal_0_grant(self, invoke, store):
        """BL-165 v1.2 (PL R5): internal_0's grants are revocable like any
        slot's; its bootstrap protection is its authority flags."""
        rc, _, _ = invoke([
            "client", "revoke-grant", "internal_0",
            "--cluster", "file_access", "--kind", "read",
        ])
        assert rc == 0
        client = store.get_client("internal_0")
        assert "read" not in client.grants.get("file_access", {})
        assert client.governance_authorized is True

    def test_list_renders_grants(self, invoke, tooling):
        tooling.revoke_grant("external_1", "file_access", "read", actor="op")
        tooling.revoke_grant("external_1", "file_access", "write", actor="op")
        rc, out, _ = invoke(["client", "list"])
        assert rc == 0
        lines = {line.split(" | ")[0]: line for line in out.splitlines()}
        assert "| grants=- |" in lines["external_1"]
        assert (
            "| grants=file_access.read=session,file_access.write=confirmation |"
            in lines["internal_2"]
        )

    def test_set_approval_is_gone(self):
        with pytest.raises(SystemExit) as exc:
            cli.main(["client", "set-approval", "external_1", "--read", "on"])
        assert exc.value.code == 2


# ==========================================================================
# TestClientSetVisible
# ==========================================================================


@pytest.mark.tier_b
class TestClientSetVisible(_BootstrapCliBase):

    def test_set_on(self, invoke, store):
        rc, _, _ = invoke(["client", "set-visible", "external_1", "off"])
        assert rc == 0
        assert store.get_client("external_1").visible_in_ui is False
        rc, _, _ = invoke(["client", "set-visible", "external_1", "on"])
        assert rc == 0
        assert store.get_client("external_1").visible_in_ui is True

    def test_internal_0_rejected(self, invoke, store):
        rc, _, err = invoke(["client", "set-visible", "internal_0", "on"])
        assert rc == 1
        assert "internal_0" in err
        assert store.get_client("internal_0").visible_in_ui is False


# ==========================================================================
# TestClientSetLimits
# ==========================================================================


@pytest.mark.tier_b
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


@pytest.mark.tier_b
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
        slot = "internal_0" if short == "governance" else "external_1"
        rc, _, _ = invoke(
            ["client", "set-authz", slot, short, "on"]
        )
        assert rc == 0
        client = store.get_client(slot)
        assert getattr(client, column) is True

    @pytest.mark.parametrize("slot,flag,value", [
        ("internal_0", "governance", "off"), ("internal_0", "registry", "off"),
        ("internal_2", "governance", "on"),
    ])
    def test_forbidden_assignment(self, invoke, store, slot, flag, value):
        before = store.get_client(slot)
        rc, _, _ = invoke(["client", "set-authz", slot, flag, value])
        assert rc != 0
        assert store.get_client(slot) == before

    def test_off_clears_flag(self, invoke, store, tooling):
        tooling.set_authz_flag(
            "external_1", "worker_authorized", True, actor="seed"
        )
        rc, _, _ = invoke(
            ["client", "set-authz", "external_1", "worker", "off"]
        )
        assert rc == 0
        assert store.get_client("external_1").worker_authorized is False


# ==========================================================================
# TestClientClear
# ==========================================================================


@pytest.mark.tier_b
class TestClientClear(_BootstrapCliBase):

    def test_clear_resets_occupant_data(self, invoke, store, tooling):
        tooling.set_display_name("external_1", "Claude", actor="seed")
        tooling.set_grant("external_1", "file_access", "read", "auto", actor="seed")
        rc, _, _ = invoke(["client", "clear", "external_1"])
        assert rc == 0
        c = store.get_client("external_1")
        assert c.display_name is None
        assert dict(c.grants["file_access"]) == {
            "read": "session", "write": "confirmation",
        }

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


@pytest.mark.tier_b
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


@pytest.mark.tier_b
class TestArgparseErrors:
    """``parse_args`` failures raise SystemExit(2); distinct from handler
    mutex errors which use ``return 2``.
    """

    @pytest.mark.parametrize("argv", [
        ["client", "not-a-command"],
        [],
        ["client", "set-visible", "external_1"],
        ["client", "set-authz", "external_1", "godmode", "on"],
    ], ids=["unknown-command", "no-group", "missing-state", "unknown-choice"])
    def test_parse_failure_raises_systemexit_2(self, argv):
        with pytest.raises(SystemExit) as exc:
            cli.main(argv)
        assert exc.value.code == 2


# ==========================================================================
# inspect-schema
# ==========================================================================


@pytest.mark.tier_b
class TestInspectSchema:
    """`inspect-schema` subcommand — PRAGMA table_info dump."""

    @pytest.fixture
    def seeded_db_path(self, shared_seeded_db):
        return shared_seeded_db

    def test_default_inspects_clients_table(self, invoke_with_db_path):
        rc, out, err = invoke_with_db_path(["inspect-schema"])
        assert rc == 0
        assert err == ""
        assert "Table: clients" in out
        assert "column | type | not_null | default | pk" in out

    def test_output_lists_workspace_root_column(self, invoke_with_db_path):
        """workspace_root must appear in the dump."""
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
# TestCreateDeactivateCli
# ==========================================================================


class TestCreateClientCli(_BootstrapCliBase):

    def test_create_client_happy(self, invoke, store):
        rc, _, _ = invoke([
            "client", "create-client", "internal_4", "--kind", "internal",
            "--bind", "ip_allowlist:127.0.0.1", "--display-name", "New",
        ])
        assert rc == 0
        c = store.get_client("internal_4")
        assert c is not None and c.client_kind == "internal" and c.status == "active"

    @pytest.mark.tier_b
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

    @pytest.mark.tier_b
    def test_create_client_reserved_kind_rejected(self, invoke):
        rc, _, err = invoke([
            "client", "create-client", "internal_4", "--kind", "internal",
            "--bind", "signed_token:x",
        ])
        assert rc == 1  # BindingKind('signed_token') raises -> caught


class TestDeactivateCli(_BootstrapCliBase):

    @pytest.mark.tier_b
    def test_deactivate_happy(self, invoke, store):
        rc, _, _ = invoke(["client", "deactivate", "internal_2"])
        assert rc == 0
        assert store.get_client("internal_2").status == "inactive"

    def test_deactivate_internal_0_protected(self, invoke, store):
        rc, _, err = invoke(["client", "deactivate", "internal_0"])
        assert rc == 1
        assert "internal_0" in err
        assert store.get_client("internal_0").status == "active"


@pytest.mark.tier_b
class TestListStatusFilterCli(_BootstrapCliBase):

    def test_list_status_filter(self, invoke, tooling):
        tooling.deactivate_client("internal_2", actor="op")
        rc, out, _ = invoke(["client", "list", "--status", "inactive"])
        assert rc == 0
        assert "internal_2" in out
        assert "internal_1" not in out


class TestRefusalLine:
    """A refused governance open is one typed stderr line and exit 1 -- no
    traceback, nothing written."""

    def test_dev_code_on_a_marked_root(self, tmp_path, capsys):
        db = marked_governance(tmp_path / "prod-state")
        before = entries(tmp_path / "prod-state")
        assert cli.main(["--db-path", str(db), "client", "list"]) == 1
        err = capsys.readouterr().err
        assert err.startswith(f"client list | REFUSED | NOT_PRODUCTION_ROOT | {db} ")
        assert "Traceback" not in err
        assert entries(tmp_path / "prod-state") == before

    def test_an_absent_productive_store(self, tmp_path, monkeypatch, capsys):
        state = tmp_path / "own-state"
        mark_state_root(state)
        run_as_production(tmp_path, monkeypatch, state)
        db = state / "governance" / "governance.db"
        assert cli.main(["--db-path", str(db), "client", "set-visible", "internal_0", "off"]) == 1
        assert capsys.readouterr().err.startswith(
            f"client set-visible | REFUSED | STORE_MISSING | {db} ")
        assert not db.parent.exists()

    def test_inspect_schema_on_a_newer_schema(self, tmp_path, capsys):
        db = make_test_governance_db(tmp_path)
        set_schema_version(db, store_mod._expected() + 1)
        assert cli.main(["--db-path", str(db), "inspect-schema"]) == 1
        assert capsys.readouterr().err.startswith(
            f"inspect-schema | REFUSED | SCHEMA_VERSION_MISMATCH | {db} ")
