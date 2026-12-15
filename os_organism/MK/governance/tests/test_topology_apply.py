from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from os_organism.MK.governance import cli as gov_cli
from os_organism.MK.governance.authz_manifest import SlotState
from os_organism.MK.governance.store import MKStore
from os_organism.MK.governance.tooling import GovernanceTooling
from os_organism.MK.governance.topology_apply import (
    TEMPLATE_ONLY_MARKER,
    load_and_apply_topology,
)
from os_organism.MK.governance.topology_local import TEMPLATE_TOPOLOGY_PATH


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
def db_path(tmp_path, governance_template):
    # bootstrap-only base + internal_2 / external_1 via
    # create_client so apply-topology takes the *replace* path on them (not
    # create); internal_4 stays absent for the create-missing test. Dummy
    # bindings are wiped by replace_active_client_bindings (delete+insert).
    return governance_template(
        tmp_path, clients=["internal_2", "external_1"]
    )


class TestApplyStep:
    @pytest.mark.parametrize("kind,value", [
        ("ip_allowlist", "192.168.1.0/24"), ("process_anchor", "local"),
    ])
    def test_nonlocal_bootstrap_refused_before_any_write(self, db_path, tmp_path, kind, value):
        admin = {"client_id": "internal_0", "client_kind": "internal", "workspace_root": None,
                 "bindings": [{"binding_kind": kind, "binding_value": value, "status": "active"}]}
        path = _write(tmp_path / "topo.json", _topology([_INTERNAL_2, admin]))
        before = _bindings(db_path, "internal_2")
        assert gov_cli.main(["--db-path", str(db_path), "apply-topology",
                             "--topology-path", str(path), "--check"]) != 0
        with pytest.raises(ValueError, match="loopback"):
            load_and_apply_topology(db_path=db_path, topology_path=path)
        assert _bindings(db_path, "internal_2") == before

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

    @pytest.mark.tier_b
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
        from os_organism.MK.governance.tooling import GovernanceTooling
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

    @pytest.mark.tier_b
    def test_present_client_path_sets_declared_visibility(self, db_path, tmp_path):
        # external_1 exists in the fixture (created visible=1). A topology
        # declaring visible_in_ui=false flips it via the replace path (BL-079 AP-2).
        hidden_e1 = dict(_EXTERNAL_1, visible_in_ui=False)
        f = _write(tmp_path / "topo.json", _topology([hidden_e1]))
        report = load_and_apply_topology(db_path=db_path, topology_path=f)
        assert report.replaced == ["external_1"]
        assert "external_1" in report.visibility_set
        assert _visible(db_path, "external_1") == 0

    @pytest.mark.tier_b
    def test_present_client_path_sets_declared_display_name(self, db_path, tmp_path):
        named = dict(_EXTERNAL_1, display_name="Claude")
        f = _write(tmp_path / "topo.json", _topology([named]))
        load_and_apply_topology(db_path=db_path, topology_path=f)
        assert _dname(db_path, "external_1") == "Claude"

    @pytest.mark.tier_b
    def test_null_display_name_left_untouched(self, db_path, tmp_path):
        # external_1 exists (display_name NULL). A topology entry without
        # display_name must not write -- the column default / prior value stands.
        f = _write(tmp_path / "topo.json", _topology([_EXTERNAL_1]))
        load_and_apply_topology(db_path=db_path, topology_path=f)
        assert _dname(db_path, "external_1") is None

    @pytest.mark.tier_b
    def test_present_client_path_sets_declared_description(self, db_path, tmp_path):
        named = dict(_EXTERNAL_1, description="Claude via MCP")
        f = _write(tmp_path / "topo.json", _topology([named]))
        load_and_apply_topology(db_path=db_path, topology_path=f)
        assert _desc(db_path, "external_1") == "Claude via MCP"

    @pytest.mark.tier_b
    def test_null_description_left_untouched(self, db_path, tmp_path):
        f = _write(tmp_path / "topo.json", _topology([_EXTERNAL_1]))
        load_and_apply_topology(db_path=db_path, topology_path=f)
        assert _desc(db_path, "external_1") is None

    @pytest.mark.tier_b
    def test_internal_2_present_assertion(self, db_path, tmp_path):
        f = _write(tmp_path / "topo.json", _topology([_INTERNAL_2]))
        report = load_and_apply_topology(db_path=db_path, topology_path=f)
        assert report.internal_2_present is True

    @pytest.mark.tier_b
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
    @pytest.mark.tier_b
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

    @pytest.mark.tier_b
    def test_check_shows_marker_on_missing_live(self, tmp_path, capsys):
        """--check is read-only and surfaces the template-only marker."""
        rc = gov_cli.main([
            # --db-path keeps --check's grant-slot read off the live DB.
            "--db-path", str(tmp_path / "absent.db"),
            "apply-topology", "--check",
            "--topology-path", str(tmp_path / "absent.json"),
        ])
        out, _ = capsys.readouterr()
        assert rc == 0
        assert TEMPLATE_ONLY_MARKER in out
        assert "internal_0" in out  # bootstrap template roster

    @pytest.mark.tier_b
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


# ---------------------------------------------------------------------------
# F165-01: manifest grants go only to slots absent/reserved BEFORE the run
# ---------------------------------------------------------------------------

_R3 = {"read": "session", "write": "confirmation"}

# internal_0 occupied (seed), internal_2 made occupied below, external_1
# reserved (named by THIS run's topology), internal_4 absent (created by it).
_F165_MANIFEST = {"version": 1, "roles": {
    cid: {"required": cid == "internal_0", "worker": False,
          "governance": cid == "internal_0", "registry": cid == "internal_0",
          "grants": {"file_access": dict(_R3)}}
    for cid in ("internal_0", "internal_2", "external_1", "internal_4")
}}


def _grants(db_path: Path, client_id: str) -> dict:
    with closing(sqlite3.connect(str(db_path))) as conn:
        (text,) = conn.execute(
            "SELECT grants FROM clients WHERE client_id = ?", (client_id,)
        ).fetchone()
    return json.loads(text)


class TestGrantTargets:
    @pytest.fixture
    def setup(self, db_path, tmp_path):
        t = GovernanceTooling(db_path)
        t.set_display_name("internal_2", "Spark", actor="op")
        for cid in ("internal_0", "internal_2", "external_1"):
            t.set_grant(cid, "file_access", "read", "auto", actor="op")
        topo = _write(tmp_path / "topo.json", _topology([
            _INTERNAL_2,
            {**_EXTERNAL_1, "display_name": "Claude"},
            {"client_id": "internal_4", "client_kind": "internal",
             "display_name": "Node4", "workspace_root": None,
             "bindings": [{"binding_kind": "ip_allowlist",
                           "binding_value": "10.0.0.4", "status": "active"}]},
        ]))
        manifest = _write(tmp_path / "manifest.json", _F165_MANIFEST)
        return db_path, topo, manifest

    def _apply(self, setup, **kw):
        db, topo, manifest = setup
        return load_and_apply_topology(
            db_path=db, topology_path=topo, manifest_path=manifest, **kw
        )

    def test_classified_before_any_write(self, setup):
        report = self._apply(setup)
        assert {c: s.state for c, s in report.grant_slots.items()} == {
            "internal_0": SlotState.OCCUPIED,
            "internal_2": SlotState.OCCUPIED,
            "external_1": SlotState.RESERVED,   # named by this run, still a target
            "internal_4": SlotState.ABSENT,     # created by this run, still a target
        }
        assert report.grant_targets == {"external_1", "internal_4"}
        assert report.grant_audit == []

    def test_occupied_keeps_runtime_grants(self, setup):
        db = setup[0]
        self._apply(setup)
        assert _grants(db, "internal_0")["file_access"]["read"] == "auto"
        assert _grants(db, "internal_2")["file_access"]["read"] == "auto"

    def test_reserved_receives(self, setup):
        db = setup[0]
        self._apply(setup)
        assert _grants(db, "external_1") == {"file_access": _R3}
        assert _dname(db, "external_1") == "Claude"

    def test_absent_receives(self, setup):
        db = setup[0]
        self._apply(setup)
        assert _grants(db, "internal_4") == {"file_access": _R3}

    def test_reset_overwrites_occupied_with_one_audit_line_each(self, setup):
        db = setup[0]
        report = self._apply(setup, reset_grants=True, actor="opx")
        assert report.grant_targets == set(_F165_MANIFEST["roles"])
        # internal_0 keeps its seeded observer_control entry (a system cluster,
        # inert history): reset rewrites the manifest's clusters only.
        observer = {"observer_control": {"configure_schedule": "auto", "request_scan": "auto"}}
        for cid in _F165_MANIFEST["roles"]:
            want = {"file_access": _R3, **(observer if cid == "internal_0" else {})}
            assert _grants(db, cid) == want, cid
        old = '{"file_access":{"read":"auto","write":"confirmation"}}'
        new = '{"file_access":{"read":"session","write":"confirmation"}}'
        oc = ',"observer_control":{"configure_schedule":"auto","request_scan":"auto"}}'
        assert report.grant_audit == [
            f"grants reset: internal_0 {old[:-1] + oc} -> {new[:-1] + oc} (actor=opx)",
            f"grants reset: internal_2 {old} -> {new} (actor=opx)",
        ]

    def test_reapply_without_reset_is_stable(self, setup):
        db = setup[0]
        self._apply(setup)
        before = {c: _grants(db, c) for c in _F165_MANIFEST["roles"]}
        GovernanceTooling(db).set_grant(
            "external_1", "file_access", "write", "auto", actor="op")
        report = self._apply(setup)
        # external_1 and internal_4 are occupied now: nobody is a target.
        assert report.grant_targets == frozenset()
        assert _grants(db, "external_1")["file_access"]["write"] == "auto"
        assert _grants(db, "internal_4") == before["internal_4"]

    def test_cli_reset_prints_audit(self, setup, capsys):
        db, topo, manifest = setup
        rc = gov_cli.main([
            "--db-path", str(db), "apply-topology", "--reset-grants",
            "--topology-path", str(topo), "--manifest-path", str(manifest),
        ])
        out, _ = capsys.readouterr()
        assert rc == 0
        assert "grant targets: external_1, internal_0, internal_2, internal_4" in out
        assert out.count("grants reset: ") == 2

    @pytest.mark.parametrize("reset", [False, True])
    def test_cli_check_classifies_and_writes_nothing(self, setup, capsys, reset):
        db, topo, manifest = setup
        before = [
            (c.client_id, dict(c.grants["file_access"]))
            for c in MKStore(db).list_clients()
        ]
        rc = gov_cli.main([
            "--db-path", str(db), "apply-topology", "--check",
            "--topology-path", str(topo), "--manifest-path", str(manifest),
            *(["--reset-grants"] if reset else []),
        ])
        out, _ = capsys.readouterr()
        assert rc == 0
        occupied = "overwrite (--reset-grants)" if reset else "keep runtime grants"
        assert f"grant slot: internal_0 occupied -> {occupied}" in out
        assert f"grant slot: internal_2 occupied -> {occupied}" in out
        assert "grant slot: external_1 reserved -> receive" in out
        assert "grant slot: internal_4 absent -> receive" in out
        assert "grant intent: external_1 file_access.read=session" in out
        assert ("grant intent: internal_2 file_access.read=session" in out) is reset
        assert [
            (c.client_id, dict(c.grants["file_access"]))
            for c in MKStore(db).list_clients()
        ] == before
