"""CapabilityGate (BL-165 WO-3-D1): precheck/authorize over a real schema-7
governance DB (3-B1 fabric) and a real access.db (session + pending stores).
Nothing here touches a live DB."""

from __future__ import annotations

import hashlib
import logging
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from os_organism.EC.contracts import tool_catalog
from os_organism.EC.contracts.capability_manifest import MANIFEST, declared_clusters
from os_organism.EC.file_service.test_support import apply_access_migrations
from os_organism.M2.flow.confirmation_hub import ConfirmationHub
from os_organism.M2.identity.stores.sqlite_session_request_store import (
    SQLiteSessionRequestStore,
)
from os_organism.M2.identity.stores.sqlite_session_store import SQLiteSessionStore
from os_organism.M2.policy import capability_gate as cg
from os_organism.M2.policy.capability_gate import (
    CapabilityGate,
    CapabilityProjection,
    GateDenial,
    GatePending,
    GateReason,
    PendingRef,
    Permit,
    PollRef,
    Precheck,
    SessionGrantRef,
    compose_capability_gate,
    descriptors_from_manifest,
    grant_declaration_issues,
    registry_action_kinds,
)
from os_organism.M2.policy.governance_bundle import WORKER_CHANNEL
from os_organism.MK.governance.models import grants_to_json
from os_organism.MK.governance.store import MKStore
from os_organism.MK.governance.testing import (
    SlotActivation,
    provision_test_governance_db,
)
from os_organism.MK.governance.tooling import GovernanceTooling

pytestmark = pytest.mark.os_organism_proof("m2.capability_gate.oracle")

A = "internal_2"      # occupied, rooted
B = "external_1"      # occupied, rooted (a second requester)


_SIDECARS = ("-wal", "-shm", "-journal")


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _assert_no_sidecars(*dbs: Path) -> None:
    """A byte copy is the same database only when nothing lives beside the file."""
    for db in dbs:
        leftovers = [s for s in _SIDECARS if db.with_name(db.name + s).exists()]
        assert not leftovers, f"{db.name} left {leftovers} beside the template"


@pytest.fixture(scope="module")
def _templates(tmp_path_factory):
    """One provisioned governance DB and one migrated access.db per module.

    `env` byte-copies both and re-roots the template workspace onto its own, so
    no test pays the provisioning and no test sees another's writes.
    """
    root = tmp_path_factory.mktemp("gate-templates")
    ws = root / "ws"
    ws.mkdir()
    gov = provision_test_governance_db(
        root, clients=["internal_3"],                # internal_3: reserved slot
        default_workspace_root=ws,
        activate=[
            SlotActivation(slot=A, display_name="Spark"),
            SlotActivation(slot=B, display_name="Claude"),
            SlotActivation(slot="external_2", display_name="NoRoot",
                           workspace_root=None),
        ],
    )
    # external_2: occupied but without a root (the activation default would
    # give it one; NULL is only reachable by direct SQL).
    with closing(sqlite3.connect(gov)) as conn:
        conn.execute("UPDATE clients SET workspace_root = NULL WHERE client_id = 'external_2'")
        conn.commit()
    access = root / "access.db"
    apply_access_migrations(access)
    _assert_no_sidecars(gov, access)
    return gov, access, str(ws), {gov: _digest(gov), access: _digest(access)}


@pytest.fixture
def env(tmp_path, _templates):
    template_gov, template_access, template_ws, digests = _templates
    ws = tmp_path / "ws"
    ws.mkdir()
    gov = tmp_path / template_gov.name
    shutil.copyfile(template_gov, gov)
    with closing(sqlite3.connect(gov)) as conn:
        conn.execute(
            "UPDATE clients SET workspace_root = ? WHERE workspace_root = ?",
            (str(ws), template_ws),
        )
        conn.commit()
    t = GovernanceTooling(gov)
    (tmp_path / "data").mkdir()
    access = tmp_path / "data" / "access.db"
    shutil.copyfile(template_access, access)
    sessions = SQLiteSessionStore(access)
    requests = SQLiteSessionRequestStore(access)
    hub = ConfirmationHub(db_file=access, payload_dir=tmp_path / "payloads", write_executor=None)
    gate = CapabilityGate(
        MKStore(gov), sessions, hub.store, descriptors_from_manifest(MANIFEST),
        session_request_store=requests,
    )
    yield dict(gate=gate, tooling=t, gov=gov, ws=ws, sessions=sessions,
               requests=requests, hub=hub, tmp=tmp_path)
    for path, digest in digests.items():
        assert _digest(path) == digest, f"a test changed the shared template {path.name}"


def _pre(env, client=A, action="read", **kw) -> Precheck:
    pre = env["gate"].precheck(client, action, channel="http", **kw)
    assert isinstance(pre, Precheck), pre
    return pre


def _set(env, client, kind, mode):
    env["tooling"].set_grant(client, "file_access", kind, mode, actor="t")


# ---------------------------------------------------------------------------
# GateReason: exactly today's tokens + cluster_not_granted
# ---------------------------------------------------------------------------


@pytest.mark.tier_b
def test_gate_reason_tokens_are_exact():
    assert {r.value for r in GateReason} == {
        "move_requires_two_path_authorization", "unknown_action",
        "unknown_client", "unoccupied_slot", "no_workspace_assigned",
        "cluster_not_granted",
        "session_request_recently_denied", "no_active_session_pending_approval",
        "write_auto_approved", "writes_require_confirmation",
        "rejected_workspace_change", "ownership_violation",
    }


@pytest.mark.tier_b
def test_gate_module_imports_no_mk_or_ec_at_runtime():
    import ast

    tree = ast.parse(Path(cg.__file__).read_text(encoding="utf-8"))
    runtime = set()
    for node in tree.body:   # top level only; TYPE_CHECKING block excluded
        if isinstance(node, ast.ImportFrom) and node.module:
            runtime.add(node.module)
    prefixes = tuple(".".join(("os_organism", p)) for p in ("MK", "EC"))
    assert not {m for m in runtime if m.startswith(prefixes)}


# ---------------------------------------------------------------------------
# precheck: one case per denial reason, in today's order
# ---------------------------------------------------------------------------


def test_two_path_guard_comes_first(env):
    d = env["gate"].precheck("internal_9", "move", channel="http")
    assert (d.reason, d.client_type) == (GateReason.MOVE_REQUIRES_TWO_PATH_AUTHORIZATION, "unknown")
    assert isinstance(env["gate"].precheck(A, "move", channel="http", endpoints=2), Precheck)


@pytest.mark.parametrize("action", ["bogus", "poll", ""])
def test_unknown_action(env, action):
    d = env["gate"].precheck(A, action, channel="http")
    assert d.reason is GateReason.UNKNOWN_ACTION
    assert (d.approval_mode, d.approval_outcome) == ("none", "denied")


@pytest.mark.parametrize("client,reason,client_type", [
    ("internal_9", GateReason.UNKNOWN_CLIENT, "unknown"),
    ("internal_3", GateReason.UNOCCUPIED_SLOT, "internal"),
    ("external_2", GateReason.NO_WORKSPACE_ASSIGNED, "external"),
])
def test_identity_denials(env, client, reason, client_type):
    d = env["gate"].precheck(client, "read", channel="http")
    assert isinstance(d, GateDenial)
    assert (d.reason, d.client_type, d.status) == (reason, client_type, "denied")


def test_cluster_not_granted_per_kind(env):
    env["tooling"].revoke_grant(A, "file_access", "read", actor="t")
    d = env["gate"].precheck(A, "read", channel="http")
    assert (d.reason, d.client_type) == (GateReason.CLUSTER_NOT_GRANTED, "internal")
    assert isinstance(env["gate"].precheck(A, "write", channel="http"), Precheck)


# One read and one write action: the map itself is derived from the registry
# categories (test_file_access_kind_map_is_derived_from_action_categories).
@pytest.mark.parametrize("action,kind", [("read", "read"), ("write", "write")])
def test_kind_is_the_routed_actions_category(env, action, kind):
    pre = _pre(env, action=action)
    assert (pre.cluster, pre.kind) == ("file_access", kind)
    assert pre.mode == {"read": "session", "write": "confirmation"}[kind]
    assert pre.workspace_root == str(env["ws"])


def test_move_is_a_write_over_two_endpoints(env):
    pre = _pre(env, action="move", endpoints=2)
    assert (pre.kind, pre.capability_id) == ("write", "access_move")


# ---------------------------------------------------------------------------
# authorize: mode x kind
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("kind,action", [("read", "read"), ("write", "write")])
def test_auto_permits(env, kind, action):
    _set(env, A, kind, "auto")
    p = env["gate"].authorize(_pre(env, action=action))
    assert isinstance(p, Permit)
    assert (p.approval_mode, p.approval_outcome, p.status) == ("auto", "approved", "allow")
    assert p.reason is (GateReason.WRITE_AUTO_APPROVED if kind == "write" else None)


@pytest.mark.parametrize("kind,action", [("read", "read"), ("write", "write")])
def test_confirmation_is_pending(env, kind, action):
    _set(env, A, kind, "confirmation")
    p = env["gate"].authorize(_pre(env, action=action))
    assert isinstance(p, GatePending)
    assert (p.status, p.reason) == ("pending_confirmation", GateReason.WRITES_REQUIRE_CONFIRMATION)
    assert (p.approval_mode, p.approval_outcome) == ("workflow", "pending")


@pytest.mark.parametrize("kind,action", [("read", "read"), ("write", "write")])
def test_session_requires_then_permits(env, kind, action):
    _set(env, A, kind, "session")
    first = env["gate"].authorize(_pre(env, action=action))
    assert isinstance(first, GatePending)
    assert (first.status, first.reason) == (
        "session_required", GateReason.NO_ACTIVE_SESSION_PENDING_APPROVAL)
    assert first.meta["request_created"] is True and first.meta["requested_at"]
    assert env["requests"].get(A) is not None
    # Operator approves the request (today's /ops/sessions/requests/approve).
    env["requests"].approve(A)
    from os_organism.M2.identity.session_manager import SessionManager
    SessionManager(env["sessions"]).create_session(
        A, env["sessions"].get_current_root_revision())
    second = env["gate"].authorize(_pre(env, action=action))
    assert isinstance(second, Permit)
    assert second.approval_mode == "session"


def test_recently_denied_session_request(env, monkeypatch):
    env["requests"].upsert(client_id=A, source_ip="t", scopes=["read"], reason="r")
    env["requests"].deny(A)
    d = env["gate"].authorize(_pre(env))
    assert isinstance(d, GateDenial)
    assert d.reason is GateReason.SESSION_REQUEST_RECENTLY_DENIED
    assert (d.approval_mode, d.approval_outcome) == ("workflow", "denied")
    assert set(d.meta) == {"denied_at", "grace_seconds", "retry_after_seconds"}
    # After the grace window the stale denial is dropped and a new request made.
    monkeypatch.setattr(cg, "SESSION_REQUEST_DENY_GRACE_SECONDS", 0)
    again = env["gate"].authorize(_pre(env))
    assert isinstance(again, GatePending) and again.status == "session_required"


# ---------------------------------------------------------------------------
# authorize revalidates (AC2a)
# ---------------------------------------------------------------------------


def test_revocation_between_precheck_and_authorize(env):
    _set(env, A, "write", "auto")
    pre = _pre(env, action="write")
    env["tooling"].revoke_grant(A, "file_access", "write", actor="t")
    d = env["gate"].authorize(pre)
    assert d.reason is GateReason.CLUSTER_NOT_GRANTED


def test_vacated_slot_between_phases(env):
    pre = _pre(env)
    env["tooling"].set_display_name(A, None, actor="t")
    assert env["gate"].authorize(pre).reason is GateReason.UNOCCUPIED_SLOT


def test_root_change_between_phases(env, tmp_path):
    pre = _pre(env)
    other = tmp_path / "other"
    other.mkdir()
    env["tooling"].set_workspace_root(A, str(other), actor="t")
    d = env["gate"].authorize(pre)
    assert d.reason is GateReason.REJECTED_WORKSPACE_CHANGE


def test_mode_is_rederived(env):
    pre = _pre(env, action="write")          # confirmation at precheck
    _set(env, A, "write", "auto")
    assert isinstance(env["gate"].authorize(pre), Permit)


def test_limits_are_read_fresh(env, monkeypatch):
    _set(env, A, "read", "auto")
    pre = _pre(env)
    env["tooling"].set_limits(A, max_lines=7, max_bytes=99, actor="t")
    # A second read would mix a later client's limits with the earlier grant.
    store = env["gate"]._store
    read = store.get_client

    def change_after_snapshot(client_id):
        client = read(client_id)
        env["tooling"].set_limits(A, max_lines=1, max_bytes=2, actor="t")
        return client

    monkeypatch.setattr(store, "get_client", change_after_snapshot)
    p = env["gate"].authorize(pre)
    assert (p.max_lines, p.max_bytes) == (7, 99)


# ---------------------------------------------------------------------------
# approvals and polls re-enter with requester identity
# ---------------------------------------------------------------------------


def _stage(env, client=A, action="write") -> str:
    return env["hub"].create_request(
        client_id=client, action=action, path="a.txt", content="x",
        client_root_at_request=str(env["ws"]),
    )


def test_pending_approval_reauthorizes_the_requester(env):
    rid = _stage(env)
    p = env["gate"].authorize(PendingRef(rid, A))
    assert isinstance(p, Permit)
    assert (p.action, p.kind, p.approval_mode) == ("write", "write", "workflow")
    assert env["gate"].authorize(PendingRef(rid, B)).reason is GateReason.OWNERSHIP_VIOLATION
    assert env["gate"].authorize(PendingRef("nope", A)).reason is GateReason.OWNERSHIP_VIOLATION
    env["tooling"].revoke_grant(A, "file_access", "write", actor="t")
    assert env["gate"].authorize(PendingRef(rid, A)).reason is GateReason.CLUSTER_NOT_GRANTED


def test_session_grant_needs_a_read_grant(env):
    assert isinstance(env["gate"].authorize(SessionGrantRef(A)), Permit)
    env["tooling"].revoke_grant(A, "file_access", "read", actor="t")
    assert env["gate"].authorize(SessionGrantRef(A)).reason is GateReason.CLUSTER_NOT_GRANTED
    assert env["gate"].authorize(SessionGrantRef("internal_3")).reason is GateReason.UNOCCUPIED_SLOT


def test_poll_checks_ownership_then_the_originating_grant(env):
    gate = env["gate"]
    assert isinstance(gate.authorize(PollRef(A, f"session:{A}")), Permit)
    assert gate.authorize(PollRef(A, f"session:{B}")).reason is GateReason.OWNERSHIP_VIOLATION
    rid = _stage(env)
    ok = gate.authorize(PollRef(A, rid))
    assert isinstance(ok, Permit) and ok.action == "write"
    assert gate.authorize(PollRef(B, rid)).reason is GateReason.OWNERSHIP_VIOLATION
    assert gate.authorize(PollRef(A, "unknown-id")).reason is GateReason.OWNERSHIP_VIOLATION
    env["tooling"].revoke_grant(A, "file_access", "write", actor="t")
    assert gate.authorize(PollRef(A, rid)).reason is GateReason.CLUSTER_NOT_GRANTED
    assert isinstance(gate.authorize(PollRef(A, f"session:{A}")), Permit)  # read still held


def test_authorize_rejects_foreign_targets(env):
    with pytest.raises(TypeError):
        env["gate"].authorize(object())


# ---------------------------------------------------------------------------
# descriptors + AC7 startup check
# ---------------------------------------------------------------------------


@pytest.mark.tier_b
def test_descriptors_mirror_the_manifest():
    descs = descriptors_from_manifest(MANIFEST)
    assert set(descs) == set(MANIFEST)
    poll = descs["access_poll"]
    assert poll.special and poll.actions == frozenset()
    assert descs["access_edit"].actions == {"edit", "edit_dry_run"}
    assert descs["access_read_multi"].actions == {"read_multi"}
    assert {d.cluster for d in descs.values()} == set(declared_clusters())
    projection = CapabilityProjection(None, descs)
    assert projection.clusters() == ("file_access", "observer_control")
    assert projection.declared_kinds("file_access") == frozenset({"read", "write"})
    # Without the HTTP composition's injected kinds observer_control grants nothing.
    assert projection.declared_kinds("observer_control") == frozenset()


def test_startup_check_valid_and_invalid(env, caplog):
    clients = MKStore(env["gov"]).list_clients()
    descs = descriptors_from_manifest(MANIFEST)
    assert grant_declaration_issues(clients, descs) == []
    env["tooling"].set_grant(A, "tests", "run", "auto", actor="t")
    env["tooling"].set_grant(B, "file_access", "delete", "auto", actor="t")
    issues = grant_declaration_issues(MKStore(env["gov"]).list_clients(), descs)
    assert issues == [
        "external_1: kind 'delete' is not an action kind of cluster 'file_access'",
        "internal_2: cluster 'tests' is not declared",
    ]
    with caplog.at_level(logging.WARNING, logger=cg.__name__):
        gate = compose_capability_gate(
            store=MKStore(env["gov"]), session_store=env["sessions"],
            session_request_store=env["requests"], pending_store=env["hub"].store,
            manifest=MANIFEST,
        )
    assert isinstance(gate, CapabilityGate)
    warnings = [r for r in caplog.records if r.name == cg.__name__]
    assert len(warnings) == 1 and "2 grant(s)" in warnings[0].getMessage()
    # An undeclared grant is never looked up: the call stays governed by file_access.
    assert gate.precheck(A, "read", channel="http").cluster == "file_access"


def _store_grants(gov: Path, client_id: str, grants: dict) -> None:
    """Write a client's stored grants directly into the test DB: no production
    path writes a system cluster (BL-194 B0-1)."""
    with closing(sqlite3.connect(gov)) as conn:
        conn.execute("UPDATE clients SET grants = ? WHERE client_id = ?",
                     (grants_to_json(grants), client_id))
        conn.commit()


def test_startup_check_skips_a_cluster_this_composition_gives_no_kinds(env, caplog):
    """A cluster without kinds in a composition cannot be judged and is not
    reported; a wrong kind is reported once kinds exist -- unless the cluster
    is a system cluster, whose stored entry is inert (BL-194 B0-2a): the
    startup check of a real composition reports it under no kind map."""
    _store_grants(env["gov"], A, {
        "file_access": {"read": "session", "write": "confirmation"},
        "observer_control": {"request_scan": "auto"},
    })
    clients = MKStore(env["gov"]).list_clients()
    descs = descriptors_from_manifest(MANIFEST)
    assert grant_declaration_issues(clients, descs) == []
    assert CapabilityProjection(None, descs).declared_kinds("observer_control") == frozenset()
    kinds = {**registry_action_kinds(descs), "observer_control": {"configure_schedule": "configure_schedule"}}
    wrong = f"{A}: kind 'request_scan' is not an action kind of cluster 'observer_control'"
    assert wrong in grant_declaration_issues(clients, descs, kinds)
    system = frozenset({"observer_control"})
    assert grant_declaration_issues(clients, descs, kinds, system) == []
    for action_kinds in (None, kinds):  # the MCP and the HTTP composition
        caplog.clear()
        with caplog.at_level(logging.WARNING, logger=cg.__name__):
            gate = compose_capability_gate(
                store=MKStore(env["gov"]), session_store=env["sessions"],
                session_request_store=env["requests"], pending_store=env["hub"].store,
                manifest=MANIFEST, action_kinds=action_kinds,
            )
        assert gate.grant_issues() == []
        assert [r for r in caplog.records if r.name == cg.__name__] == []


def test_startup_check_failure_is_one_warning_not_a_crash(env, caplog):
    class _Broken:
        def code_declared_system_permissions(self):
            return MKStore(env["gov"]).code_declared_system_permissions()

        def list_clients(self):
            raise RuntimeError("db gone")

    with caplog.at_level(logging.WARNING, logger=cg.__name__):
        gate = compose_capability_gate(
            store=_Broken(), session_store=env["sessions"],
            session_request_store=env["requests"], pending_store=env["hub"].store,
            manifest=MANIFEST,
        )
    assert isinstance(gate, CapabilityGate)
    # One warning from the gate that carries the cause; its wording is not pinned.
    warnings = [r for r in caplog.records if r.name == cg.__name__]
    assert [r.levelno for r in warnings] == [logging.WARNING]
    assert "db gone" in warnings[0].getMessage()


# ---------------------------------------------------------------------------
# BL-194 B0-2a: system permissions come from the MK declaration only
# ---------------------------------------------------------------------------


def test_the_gate_reads_the_declaration_from_its_store(env):
    gate = env["gate"]
    assert gate.system_policy_available and gate.system_policy_reason is None
    assert dict(gate.projection.system_grants) == {
        "observer_control": cg.SystemGrant(
            holder="internal_0",
            kinds=gate.projection.system_grants["observer_control"].kinds,
            channel="http",
        ),
    }
    assert dict(gate.projection.system_grants["observer_control"].kinds) == {
        "configure_schedule": "auto", "request_scan": "auto"}
    # Policy is not grantable; the catalog view stays complete.
    assert set(gate.grant_vocabulary()["clusters"]) == {"file_access"}
    assert gate.projection.clusters() == ("file_access", "observer_control")


class _DeclaringStore:
    """The real MK store with its declaration replaced (or absent)."""

    def __init__(self, gov: Path, declared):
        self._real, self._declared = MKStore(gov), declared

    def __getattr__(self, name):
        if name == "code_declared_system_permissions":
            if self._declared is _ABSENT:
                raise AttributeError(name)
            if isinstance(self._declared, Exception):
                def fail():
                    raise self._declared
                return fail
            return lambda: self._declared
        return getattr(self._real, name)


_ABSENT = object()


def _permission(**overrides):
    fields = {"cluster": "observer_control", "holder": "internal_0",
              "kinds": {"request_scan": "auto"}, "channel": "http", **overrides}
    return type("P", (), fields)()


# (declaration the store hands out, the reason the gate names)
@pytest.mark.parametrize("declared, reason", [
    pytest.param(_ABSENT, "the store has no code_declared_system_permissions()",
                 id="no-accessor"),
    pytest.param(RuntimeError("policy gone"),
                 "code_declared_system_permissions() raised RuntimeError: policy gone",
                 id="accessor-raises"),
    pytest.param([_permission()], "the declaration is a list, not a tuple", id="not-a-tuple"),
    pytest.param((), "the declaration declares no system permission", id="empty"),
    pytest.param((_permission(kinds={"request_scan": "session"}),),
                 "cluster 'observer_control': kind 'request_scan' has mode 'session', not 'auto'",
                 id="non-auto-mode"),
    pytest.param((_permission(kinds={}),), "cluster 'observer_control': no kinds", id="no-kinds"),
    pytest.param((_permission(holder=None),), "cluster 'observer_control': no holder",
                 id="no-holder"),
    pytest.param((_permission(), _permission()), "cluster 'observer_control' is declared twice",
                 id="repeated-cluster"),
])
def test_an_unreadable_declaration_fails_closed(env, caplog, declared, reason):
    """No stored grant is consulted for a cluster that might be a system one:
    with the declaration unreadable -- an empty one included, which would make
    observer_control an ordinary cluster again -- nothing is granted, projected
    or grantable; one warning naming the failed check, no start refusal."""
    _set(env, A, "read", "auto")
    env["tooling"].set_workspace_root("internal_0", str(env["ws"]), actor="t")
    _store_grants(env["gov"], "internal_0", {
        "file_access": {"read": "auto", "write": "auto"},
        "observer_control": {"request_scan": "auto", "configure_schedule": "auto"},
    })
    kinds = {**registry_action_kinds(env["gate"].descriptors),
             "observer_control": {"request_scan": "request_scan",
                                  "configure_schedule": "configure_schedule"}}
    with caplog.at_level(logging.WARNING, logger=cg.__name__):
        gate = compose_capability_gate(
            store=_DeclaringStore(env["gov"], declared), session_store=env["sessions"],
            session_request_store=env["requests"], pending_store=env["hub"].store,
            manifest=MANIFEST, action_kinds=kinds,
        )
    assert not gate.system_policy_available
    assert gate.system_policy_reason == reason
    # One warning from the gate that carries the served reason; its wording is not pinned.
    warnings = [r for r in caplog.records if r.name == cg.__name__]
    assert [r.levelno for r in warnings] == [logging.WARNING]
    assert gate.system_policy_reason in warnings[0].getMessage()
    for client, action in ((A, "read"), ("internal_0", "read"), ("internal_0", "request_scan")):
        denial = gate.precheck(client, action, channel="http")
        assert isinstance(denial, GateDenial) and denial.reason is GateReason.CLUSTER_NOT_GRANTED
    assert gate.resolve_capabilities(A, "mcp") == ()
    assert gate.grant_vocabulary()["clusters"] == {}


# ---------------------------------------------------------------------------
# BL-165 AP-4: action -> kind map (D4 v1.2) and channel projection (D3)
# ---------------------------------------------------------------------------

_READS = frozenset({
    "access_list", "access_read", "access_stat", "access_read_preview",
    "access_read_tail", "access_read_range", "access_search_content",
    "access_read_multi", "access_find", "access_tree",
})
_WORKER_MAX = frozenset(tool_catalog.worker_tool_names())
_MCP_MAX = frozenset(tool_catalog.mcp_tool_names())


def _ids(env, client, channel):
    return {d.capability_id for d in env["gate"].resolve_capabilities(client, channel)}


def _regrant(env, client, grants):
    """Replace ``client``'s file_access grants with ``grants`` ({kind: mode})."""
    for kind in ("read", "write"):
        env["tooling"].revoke_grant(client, "file_access", kind, actor="t")
    for kind, mode in grants.items():
        env["tooling"].set_grant(client, "file_access", kind, mode, actor="t")


def test_file_access_kind_map_is_derived_from_action_categories():
    """`action_kinds[file_access] = {action: kind}` from ActionCategory --
    `edit_dry_run` routes as a read, the real `edit` as a write."""
    kinds = registry_action_kinds(descriptors_from_manifest(MANIFEST))
    assert set(kinds) == {"file_access", "observer_control"}
    # observer_control (BL-192 AP-6b) routes outside REGISTRY: the derivation
    # gives it no kind, so a composition that does not inject its kinds (MCP)
    # can never grant or route its actions.
    assert kinds["observer_control"] == {}
    fa = kinds["file_access"]
    assert fa["edit_dry_run"] == "read" and fa["edit"] == "write"
    assert fa["move"] == "write" and fa["read_multi"] == "read"
    assert set(fa.values()) == {"read", "write"}
    projection = CapabilityProjection(None, descriptors_from_manifest(MANIFEST))
    assert projection.action_kinds("file_access") == fa
    assert projection.action_kinds("tests") == {}


@pytest.mark.tier_b
def test_channel_ids_are_the_catalog_channels():
    """M2 restates the catalog's Worker channel id (no EC import in M2 policy)."""
    assert WORKER_CHANNEL == tool_catalog.WORKER
    assert len(_WORKER_MAX) == 16 and len(_MCP_MAX) == 17


def test_inactive_owner_loses_authority_but_remains_inspectable(env):
    gate = env["gate"]
    rid = _stage(env)
    env["tooling"].deactivate_client(A, actor="operator")
    assert gate.identity(A).reason is GateReason.UNKNOWN_CLIENT
    assert gate.identity(A, active_only=False).status == "inactive"
    assert not _ids(env, A, "worker")
    assert not _ids(env, A, "mcp")
    assert gate.authorize(PollRef(A, rid)).reason is GateReason.UNKNOWN_CLIENT
    assert gate.authorize(PollRef(A, f"session:{B}")).reason is GateReason.OWNERSHIP_VIOLATION


def test_full_grant_projects_the_whole_channel(env):
    """H2: a client holding file_access read + write sees every declared tool
    of the channel -- today's 16 Worker / 17 MCP tools."""
    assert _ids(env, A, "worker") == _WORKER_MAX
    assert _ids(env, A, "mcp") == _MCP_MAX
    assert _ids(env, B, "mcp") == _MCP_MAX


@pytest.mark.tier_b
def test_projection_is_in_catalog_order(env):
    ordered = [d.capability_id for d in env["gate"].resolve_capabilities(A, "mcp")]
    assert ordered == [name for name in MANIFEST if name in _MCP_MAX]


def test_read_only_grant_projects_reads_and_the_multi_action_edit(env):
    """Frozen multi-action rule: a tool is projected when ANY of its actions is
    granted -- `access_edit` stays visible on a read grant (its dry run is a
    read); the call then checks the exact action."""
    _regrant(env, A, {"read": "auto"})
    assert _ids(env, A, "worker") == _READS | {"access_edit"}
    assert _ids(env, A, "mcp") == _READS | {"access_edit", "access_poll"}
    denied = env["gate"].precheck(A, "edit", channel="http")
    assert denied.reason is GateReason.CLUSTER_NOT_GRANTED
    assert isinstance(env["gate"].precheck(A, "edit_dry_run", channel="http"), Precheck)


def test_write_only_grant(env):
    _regrant(env, A, {"write": "confirmation"})
    writes = _WORKER_MAX - _READS
    assert _ids(env, A, "worker") == writes
    assert _ids(env, A, "mcp") == writes | {"access_poll"}


def test_no_grant_projects_nothing_not_even_the_poll(env):
    """`access_poll` (special, no actions) is projected iff the client holds
    some grant in its cluster -- with none, the projection is empty."""
    _regrant(env, A, {})
    assert _ids(env, A, "worker") == set()
    assert _ids(env, A, "mcp") == set()


@pytest.mark.parametrize("client", ["external_2", "internal_3", "nobody_9"])
def test_non_viable_clients_project_nothing(env, client):
    """Same viability as precheck: rootless, reserved and unknown slots."""
    assert env["gate"].resolve_capabilities(client, "mcp") == ()
    assert env["gate"].resolve_capabilities(client, "worker") == ()


def test_projection_follows_grants_on_one_gate(env):
    """AC2b at the source: no cache -- each call reads the grants as they are."""
    assert "access_write" in _ids(env, A, "worker")
    env["tooling"].revoke_grant(A, "file_access", "write", actor="t")
    assert "access_write" not in _ids(env, A, "worker")
    env["tooling"].set_grant(A, "file_access", "write", "auto", actor="t")
    assert "access_write" in _ids(env, A, "worker")


def test_undeclared_grants_widen_nothing(env):
    """AC7: a grant naming an undeclared cluster or kind projects no tool."""
    _regrant(env, A, {})
    env["tooling"].set_grant(A, "tests", "run", "auto", actor="t")
    env["tooling"].set_grant(A, "file_access", "delete", "auto", actor="t")
    assert _ids(env, A, "worker") == set()
    # the poll follows the cluster key, which an undeclared kind still creates
    assert _ids(env, A, "mcp") <= {"access_poll"}


# The mixed grant; read-only, write-only and empty grants each have their own
# projection test above.
@pytest.mark.parametrize("grants", [{"read": "auto", "write": "confirmation"}])
def test_client_projection_is_a_subset_of_the_channel_maximum(env, grants):
    """PL R1 (H2 subset): whatever a client is granted, its projection stays
    inside the maximal declared channel projection the budget pin measures.
    (The byte half -- a subset never outgrows the measured block -- is pinned
    beside the budget, `test_comms_harness`, since M2 may not import the
    Worker's schema module.)"""
    _regrant(env, A, grants)
    assert _ids(env, A, "worker") <= _WORKER_MAX
    assert _ids(env, A, "mcp") <= _MCP_MAX


@pytest.mark.tier_b
def test_the_kind_map_is_a_seam(env):
    """D4 v1.2: a cluster whose actions are not M2 file actions supplies its own
    `{action: kind}`; projection and kinds follow it without a gate change
    (AP-5 proves the full second shape)."""
    from dataclasses import replace

    descs = dict(descriptors_from_manifest(MANIFEST))
    descs["x_run"] = replace(
        descs["access_list"], capability_id="x_run", cluster="tests",
        actions=frozenset({"run"}), channels=frozenset({"worker"}),
    )
    kinds = {**registry_action_kinds(descriptors_from_manifest(MANIFEST)), "tests": {"run": "run"}}
    projection = CapabilityProjection(MKStore(env["gov"]), descs, action_kinds=kinds)
    assert projection.declared_kinds("tests") == frozenset({"run"})
    assert "x_run" not in {d.capability_id for d in projection.resolve_capabilities(A, "worker")}
    env["tooling"].set_grant(A, "tests", "run", "auto", actor="t")
    assert "x_run" in {d.capability_id for d in projection.resolve_capabilities(A, "worker")}



@pytest.mark.tier_b
def test_compose_passes_an_injected_kind_map_through(env):
    """BL-165 AP-5 seam: compose_capability_gate(action_kinds=) decides and
    projects a non-file cluster from a test manifest; the default derives
    file_access only."""
    from dataclasses import replace

    manifest = {
        **MANIFEST,
        "x_run": replace(MANIFEST["access_list"], name="x_run", cluster="tests",
                         actions=("run",), channels=("worker",)),
    }
    kinds = {**registry_action_kinds(descriptors_from_manifest(MANIFEST)), "tests": {"run": "run"}}
    stores = dict(store=MKStore(env["gov"]), session_store=env["sessions"],
                  session_request_store=env["requests"], pending_store=env["hub"].store)
    gate = compose_capability_gate(manifest=manifest, action_kinds=kinds, **stores)

    assert gate.projection.declared_kinds("tests") == frozenset({"run"})
    denied = gate.precheck(A, "run", channel="http")
    assert isinstance(denied, GateDenial) and denied.reason is GateReason.CLUSTER_NOT_GRANTED
    env["tooling"].set_grant(A, "tests", "run", "auto", actor="t")
    pre = gate.precheck(A, "run", channel="http")
    assert (pre.cluster, pre.kind, pre.mode) == ("tests", "run", "auto")

    default = compose_capability_gate(manifest=MANIFEST, **stores)
    assert "tests" not in default.projection.kind_map()
