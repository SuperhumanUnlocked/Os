# ---
# Header_Standard: "V1.4"
# Title: "Topology Apply-Step + apply-topology CLI Unit Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.MK.Governance.Tests"
# FilePath: "Gepetto/MK/governance/tests/test_topology_apply.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "1 - Draft"
# Status: "Active"
# Summary: >
#   Unit tests for the BL-062 AP-3.5c apply-step + apply-topology CLI: create-
#   missing / replace-existing, workspace_root (non-null only), authz via the
#   manifest (sole grant), idempotency (no drift on re-run), internal_2
#   assertion, and the LOCAL_TOPOLOGY_TEMPLATE_ONLY marker surfaces.
# DocID: "bca6510a110000000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.MK.Governance.TopologyApply"
#   - "Gepetto.MK.Governance.Cli"
# DependsOn:
#   - "pip:pytest@8.3.3"
# ---

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from Gepetto.MK.governance import cli as gov_cli
from Gepetto.MK.governance.store import MKStore
from Gepetto.MK.governance.testing import provision_test_governance_db
from Gepetto.MK.governance.topology_apply import (
    TEMPLATE_ONLY_MARKER,
    load_and_apply_topology,
)
from Gepetto.MK.governance.topology_local import TEMPLATE_TOPOLOGY_PATH


def _topology(clients) -> dict:
    return {"version": 1, "clients": clients}


def _write(path: Path, obj) -> Path:
    path.write_text(json.dumps(obj), encoding="utf-8")
    return path


def _bindings(db_path: Path, client_id: str) -> set:
    with closing(sqlite3.connect(str(db_path))) as conn:
        rows = conn.execute(
            "SELECT binding_kind, binding_value, status FROM client_bindings "
            "WHERE client_id = ?",
            (client_id,),
        ).fetchall()
    return set(rows)


def _authz(db_path: Path, client_id: str) -> tuple:
    with closing(sqlite3.connect(str(db_path))) as conn:
        return conn.execute(
            "SELECT worker_authorized, governance_authorized, "
            "registry_authorized FROM clients WHERE client_id = ?",
            (client_id,),
        ).fetchone()


def _wsroot(db_path: Path, client_id: str):
    with closing(sqlite3.connect(str(db_path))) as conn:
        return conn.execute(
            "SELECT workspace_root FROM clients WHERE client_id = ?",
            (client_id,),
        ).fetchone()[0]


def _visible(db_path: Path, client_id: str) -> int:
    with closing(sqlite3.connect(str(db_path))) as conn:
        return conn.execute(
            "SELECT visible_in_ui FROM clients WHERE client_id = ?",
            (client_id,),
        ).fetchone()[0]


def _dname(db_path: Path, client_id: str):
    with closing(sqlite3.connect(str(db_path))) as conn:
        return conn.execute(
            "SELECT display_name FROM clients WHERE client_id = ?",
            (client_id,),
        ).fetchone()[0]


def _desc(db_path: Path, client_id: str):
    with closing(sqlite3.connect(str(db_path))) as conn:
        return conn.execute(
            "SELECT description FROM clients WHERE client_id = ?",
            (client_id,),
        ).fetchone()[0]


_INTERNAL_2 = {
    "client_id": "internal_2",
    "client_kind": "internal",
    "workspace_root": "D:\\Lab",
    "bindings": [
        {"binding_kind": "ip_allowlist", "binding_value": "127.0.0.1",
         "status": "active"},
        {"binding_kind": "ip_allowlist", "binding_value": "192.168.50.197",
         "status": "active"},
    ],
}
_EXTERNAL_1 = {
    "client_id": "external_1",
    "client_kind": "external",
    "workspace_root": None,
    "bindings": [
        {"binding_kind": "ip_allowlist", "binding_value": "::1",
         "status": "active"},
    ],
}


@pytest.fixture
def db_path(tmp_path):
    # bootstrap-only base + internal_2 / external_1 via
    # create_client so apply-topology takes the *replace* path on them (not
    # create); internal_4 stays absent for the create-missing test. Dummy
    # bindings are wiped by replace_active_client_bindings (delete+insert).
    return provision_test_governance_db(
        tmp_path, clients=["internal_2", "external_1"]
    )


class TestApplyStep:
    def test_replaces_existing_and_sets_workspace_root(self, db_path, tmp_path):
        f = _write(tmp_path / "topo.json", _topology([_INTERNAL_2]))
        report = load_and_apply_topology(db_path=db_path, topology_path=f)
        assert report.replaced == ["internal_2"]
        assert report.created == []
        assert report.workspace_roots_set == ["internal_2"]
        assert _bindings(db_path, "internal_2") == {
            ("ip_allowlist", "127.0.0.1", "active"),
            ("ip_allowlist", "192.168.50.197", "active"),
        }
        assert _wsroot(db_path, "internal_2") == "D:\\Lab"

    def test_external_ip_allowlist_replaced_kind_agnostic(self, db_path, tmp_path):
        """Existing external client keeps its transitional ip_allowlist binding."""
        f = _write(tmp_path / "topo.json", _topology([_EXTERNAL_1]))
        load_and_apply_topology(db_path=db_path, topology_path=f)
        assert _bindings(db_path, "external_1") == {
            ("ip_allowlist", "::1", "active"),
        }

    def test_creates_missing_client_default_denied(self, db_path, tmp_path):
        new = {
            "client_id": "internal_4",
            "client_kind": "internal",
            "workspace_root": None,
            "bindings": [{"binding_kind": "ip_allowlist",
                          "binding_value": "10.0.0.4", "status": "active"}],
        }
        f = _write(tmp_path / "topo.json", _topology([new]))
        report = load_and_apply_topology(db_path=db_path, topology_path=f)
        assert report.created == ["internal_4"]
        # authz-default-denied at create; manifest doesn't list internal_4.
        assert _authz(db_path, "internal_4") == (0, 0, 0)

    def test_null_workspace_root_left_untouched(self, db_path, tmp_path):
        """A null workspace_root must not clear an existing DB value (E7)."""
        # internal_0 is seeded with display_name but null workspace_root; set one.
        from Gepetto.MK.governance.tooling import GovernanceTooling
        GovernanceTooling(db_path).set_workspace_root(
            "internal_0", "D:\\Existing", actor="pre"
        )
        i0 = {"client_id": "internal_0", "client_kind": "internal",
              "workspace_root": None,
              "bindings": [{"binding_kind": "ip_allowlist",
                            "binding_value": "127.0.0.1", "status": "active"}]}
        f = _write(tmp_path / "topo.json", _topology([i0]))
        report = load_and_apply_topology(db_path=db_path, topology_path=f)
        assert "internal_0" not in report.workspace_roots_set
        assert _wsroot(db_path, "internal_0") == "D:\\Existing"

    def test_authz_manifest_is_the_grant_step(self, db_path, tmp_path):
        f = _write(tmp_path / "topo.json", _topology([_INTERNAL_2]))
        load_and_apply_topology(db_path=db_path, topology_path=f)
        # shipped manifest: internal_0 gov/reg preserved, worker stripped;
        # internal_2 worker on, gov/reg off.
        assert _authz(db_path, "internal_0") == (0, 1, 1)
        assert _authz(db_path, "internal_2") == (1, 0, 0)

    def test_present_client_path_sets_declared_visibility(self, db_path, tmp_path):
        # external_1 exists in the fixture (created visible=1). A topology
        # declaring visible_in_ui=false flips it via the replace path (BL-079 AP-2).
        hidden_e1 = dict(_EXTERNAL_1, visible_in_ui=False)
        f = _write(tmp_path / "topo.json", _topology([hidden_e1]))
        report = load_and_apply_topology(db_path=db_path, topology_path=f)
        assert report.replaced == ["external_1"]
        assert "external_1" in report.visibility_set
        assert _visible(db_path, "external_1") == 0

    def test_present_client_path_sets_declared_display_name(self, db_path, tmp_path):
        named = dict(_EXTERNAL_1, display_name="Claude")
        f = _write(tmp_path / "topo.json", _topology([named]))
        load_and_apply_topology(db_path=db_path, topology_path=f)
        assert _dname(db_path, "external_1") == "Claude"

    def test_null_display_name_left_untouched(self, db_path, tmp_path):
        # external_1 exists (display_name NULL). A topology entry without
        # display_name must not write -- the column default / prior value stands.
        f = _write(tmp_path / "topo.json", _topology([_EXTERNAL_1]))
        load_and_apply_topology(db_path=db_path, topology_path=f)
        assert _dname(db_path, "external_1") is None

    def test_present_client_path_sets_declared_description(self, db_path, tmp_path):
        named = dict(_EXTERNAL_1, description="Claude via MCP")
        f = _write(tmp_path / "topo.json", _topology([named]))
        load_and_apply_topology(db_path=db_path, topology_path=f)
        assert _desc(db_path, "external_1") == "Claude via MCP"

    def test_null_description_left_untouched(self, db_path, tmp_path):
        f = _write(tmp_path / "topo.json", _topology([_EXTERNAL_1]))
        load_and_apply_topology(db_path=db_path, topology_path=f)
        assert _desc(db_path, "external_1") is None

    def test_internal_2_present_assertion(self, db_path, tmp_path):
        f = _write(tmp_path / "topo.json", _topology([_INTERNAL_2]))
        report = load_and_apply_topology(db_path=db_path, topology_path=f)
        assert report.internal_2_present is True

    def test_template_only_signal_propagates(self, db_path, tmp_path):
        report = load_and_apply_topology(
            db_path=db_path, topology_path=tmp_path / "absent.json"
        )
        assert report.template_only is True
        assert report.source_path == TEMPLATE_TOPOLOGY_PATH


class TestIdempotency:
    def test_reapply_no_drift(self, db_path, tmp_path):
        f = _write(tmp_path / "topo.json",
                   _topology([_INTERNAL_2, _EXTERNAL_1]))
        load_and_apply_topology(db_path=db_path, topology_path=f)
        before = (
            _bindings(db_path, "internal_2"), _bindings(db_path, "external_1"),
            _authz(db_path, "internal_2"), _authz(db_path, "internal_0"),
            _wsroot(db_path, "internal_2"),
        )
        load_and_apply_topology(db_path=db_path, topology_path=f)
        after = (
            _bindings(db_path, "internal_2"), _bindings(db_path, "external_1"),
            _authz(db_path, "internal_2"), _authz(db_path, "internal_0"),
            _wsroot(db_path, "internal_2"),
        )
        assert before == after


class TestApplyTopologyCli:
    def test_apply_command_exit_zero_and_output(self, db_path, tmp_path, capsys):
        f = _write(tmp_path / "topo.json", _topology([_INTERNAL_2]))
        rc = gov_cli.main([
            "--db-path", str(db_path),
            "apply-topology",
            "--topology-path", str(f),
        ])
        out, _ = capsys.readouterr()
        assert rc == 0
        assert "replaced: internal_2" in out
        assert TEMPLATE_ONLY_MARKER not in out  # live file present

    def test_check_shows_marker_on_missing_live(self, tmp_path, capsys):
        """--check is read-only and surfaces the template-only marker."""
        rc = gov_cli.main([
            "apply-topology", "--check",
            "--topology-path", str(tmp_path / "absent.json"),
        ])
        out, _ = capsys.readouterr()
        assert rc == 0
        assert TEMPLATE_ONLY_MARKER in out
        assert "internal_0" in out  # bootstrap template roster

    def test_apply_marker_on_missing_live(self, db_path, tmp_path, capsys):
        rc = gov_cli.main([
            "--db-path", str(db_path),
            "apply-topology",
            "--topology-path", str(tmp_path / "absent.json"),
        ])
        out, _ = capsys.readouterr()
        assert rc == 0
        assert TEMPLATE_ONLY_MARKER in out

    def test_bad_binding_kind_surfaces_as_error(self, db_path, tmp_path, capsys):
        bad = {"client_id": "internal_2", "client_kind": "internal",
               "workspace_root": None,
               "bindings": [{"binding_kind": "signed_token",
                             "binding_value": "x", "status": "active"}]}
        f = _write(tmp_path / "topo.json", _topology([bad]))
        rc = gov_cli.main([
            "--db-path", str(db_path), "apply-topology",
            "--topology-path", str(f),
        ])
        out, err = capsys.readouterr()
        assert rc == 1
        assert "error:" in err
