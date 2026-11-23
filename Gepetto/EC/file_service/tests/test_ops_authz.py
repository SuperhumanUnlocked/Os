"""
Ops Endpoint Authorization Tests.

The central helper extract_and_validate_ops_client gates every /ops/*
router family. These tests verify the gate works end-to-end via the
FastAPI test client against a real AccessService backed by an ephemeral
governance.db.

Matrix:
    1.  /ops/clients GET   authorized   -> 200 + all slots + grant vocabulary
    2.  /ops/clients GET   unauthorized -> 403 (governance_authorized=0)
    3.  /ops/clients/{slot}/grants PUT/DELETE authorized   -> 200 + grant applied
    4.  /ops/clients/{slot}/grants PUT/DELETE unauthorized -> 403
    5.  unoccupied_slot caller          -> 403 (Layer-3 negative case)
    6.  /ops/pending GET   unauthorized -> 403 (M2/flow router covered)
    7.  Actor!=Actor still enforced (rename regression)
    8.  /ops/sessions  GET unauthorized -> 403 (M2/identity router covered)
    9.  /ops/* across all 3 routers, authorized caller -> not 403
    10. /ops/sessions/self/poll: worker-self exception (worker_authorized,
        NOT governance_authorized) + Anti-IDOR (server-derived anchor)

Fixture strategy: each test builds its own AccessService via the shared
_make_app() helper. The helper accepts a list of SlotActivation objects
so each test seeds the exact governance state it needs. ip_client_binding
is pinned to 127.0.0.1 -> [internal_0, internal_2, external_1] so that
any of those slots may be used as caller without IP-binding noise.
"""

import inspect
import json
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Iterable

import pytest
from fastapi.testclient import TestClient

from Gepetto.EC.file_service.adapters.http_adapter import create_app
from Gepetto.EC.file_service.adapters.http_common import routed_poll_to_http
from Gepetto.EC.file_service.test_support import (
    TESTCLIENT_ADDR,
    apply_access_migrations,
    seed_ip_bindings,
)
from Gepetto.M2.identity.session_manager import (
    DEFAULT_SESSION_TIMEOUT_MINUTES,
    SessionManager,
)
from Gepetto.MK.governance.testing import SlotActivation, provision_test_governance_db

pytestmark = [
    pytest.mark.gepetto_proof("governance.ops_authorization.oracle"),
    pytest.mark.gepetto_proof("m2.displaced_s1_evidence.oracle"),
]

# ============================================
# Test Helpers
# ============================================

def _make_app(
    tmp_path: Path,
    activations: Iterable[SlotActivation],
) -> TestClient:
    """Each call produces a fresh workspace, fresh config, fresh governance.db
    and a fresh FastAPI app via the canonical create_app factory. Test
    isolation is per-call. The TestClient presents 127.0.0.1 (not the default
    "testclient" host) so the resolver can match an ip_allowlist binding.
    """
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "sample.txt").write_text("hello\n")

    config_dir = workspace / "config"
    config_dir.mkdir()
    (workspace / "data").mkdir()
    apply_access_migrations(workspace / "data" / "access.db")

    # No service.yaml: AccessService has no file-backed config (BL-132 AP-2A).

    # bootstrap-only base (internal_0) + the internal roster this
    # harness binds below, provisioned via create_client. seed_ip_bindings then
    # re-binds them (delete+insert supersedes the create dummy). Provisioning is
    # fixed to internal_1/2/3 so the /ops/clients roster count is deterministic.
    governance_db = provision_test_governance_db(
        tmp_path,
        default_workspace_root=workspace,
        clients=["internal_1", "internal_2", "internal_3"],
        activate=list(activations),
    )
    # bind every internal slot to loopback so any internal caller
    # resolves. External slots stay unbound on the HTTP path -- external-over-
    # HTTP is a KIND_MISMATCH by design (externals use the MCP process_anchor
    # path), so they are never HTTP callers here.
    seed_ip_bindings(governance_db, {
        "internal_0": ["127.0.0.1"],
        "internal_1": ["127.0.0.1"],
        "internal_2": ["127.0.0.1"],
        "internal_3": ["127.0.0.1"],
    })

    app = create_app(
        config_dir=str(config_dir),
        mk_db_path=str(governance_db),
        data_dir=workspace / "data",
    )
    return TestClient(app, client=TESTCLIENT_ADDR)


# Standard activations reused across tests.
# internal_0 is the canonical authorized caller (admin slot, governance_authorized=1
# is already set by the seed; we re-assert it explicitly for self-documentation).
_AUTHORIZED_ADMIN = SlotActivation(
    slot="internal_0",
    governance_authorized=True,
)
# internal_2 with governance_authorized flipped on demand.
_OCCUPIED_LOCAL_AUTHORIZED = SlotActivation(
    slot="internal_2",
    display_name="Spark",
    governance_authorized=True,
)
_OCCUPIED_LOCAL_UNAUTHORIZED = SlotActivation(
    slot="internal_2",
    display_name="Spark",
    governance_authorized=False,
)
# Worker-self poll identities.
# internal_2 is the worker slot (worker_authorized=1, governance=0): it can
# reach /ops/sessions/self/poll but NOT the governance-gated mgmt routes.
# create_client no longer inherits the seed's worker default, so
# the flag is set explicitly here.
_WORKER_SELF = SlotActivation(
    slot="internal_2",
    display_name="Spark",
    worker_authorized=True,
)
# internal_1 seeds with zero authz flags: occupied but not worker_authorized.
# (an internal slot -- externals cannot authenticate over HTTP.)
_OCCUPIED_NON_WORKER = SlotActivation(
    slot="internal_1",
    display_name="Local Non-Worker",
)


# ============================================
# Tests 1-2: /ops/clients GET authz
# ============================================

class TestOpsClientsGetAuthz:
    """GET /ops/clients gate via governance_authorized."""

    @pytest.mark.tier_b
    def test_ops_clients_get_authorized(self, tmp_path):
        """Authorized caller -> 200 with the provisioned roster projected as DTOs."""
        client = _make_app(tmp_path, [_AUTHORIZED_ADMIN])
        resp = client.get(
            "/ops/clients",
            headers={"X-Access-Client-Id": "internal_0"},
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["status"] == "success"
        # bootstrap-only base + provisioned internal_1/2/3 = 4
        # (the harness no longer seeds the 7-slot roster; no filter applied).
        assert len(body["clients"]) == 4
        # grants: {cluster: {kind: mode}} for every slot.
        for row in body["clients"]:
            assert all(
                isinstance(kinds, dict) for kinds in row["grants"].values()
            ), row
        # GovernanceClientDTO contract: identity + grants + boundary only.
        # Runtime fields, *_authorized fields and policy_role are excluded;
        # the computed `is_bound` plus per-client `workspace_root` are added.
        first = body["clients"][0]
        # Present:
        assert "client_id" in first
        assert "display_name" in first
        assert "client_type" in first
        assert "grants" in first
        assert "workspace_root" in first
        assert "is_bound" in first  # computed field surfaces in model_dump()
        # Absent (excluded by GovernanceClientDTO contract):
        assert "governance_authorized" not in first
        assert "policy_role" not in first
        assert "max_lines" not in first
        # The grant vocabulary the UI renders the per-cluster groups from.
        # BL-192 AP-6b: the HTTP composition also declares observer_control,
        # one grant kind per action, so the operator can grant and revoke it.
        assert body["grant_vocabulary"] == {
            "clusters": {
                "file_access": ["read", "write"],
                "observer_control": ["configure_schedule", "request_scan"],
            },
            "modes": ["auto", "session", "confirmation"],
        }
        # The approved-session validity the UI's grant-mode explanation
        # states: SessionManager's named default (F165-04) ...
        assert DEFAULT_SESSION_TIMEOUT_MINUTES == 240
        assert (
            inspect.signature(SessionManager.__init__).parameters["timeout_minutes"].default
            == DEFAULT_SESSION_TIMEOUT_MINUTES
        )
        assert client.app.state.access_service.session_manager.timeout_delta == timedelta(
            minutes=DEFAULT_SESSION_TIMEOUT_MINUTES
        )
        assert body["session_ttl"] == "4 hours"
        # ... read per request from the SessionManager that issues sessions,
        # not a second copy of the number.
        client.app.state.access_service.session_manager.timeout_delta = timedelta(minutes=90)
        resp = client.get("/ops/clients", headers={"X-Access-Client-Id": "internal_0"})
        assert resp.status_code == 200, resp.text
        assert resp.json()["session_ttl"] == "1 hour 30 minutes"

    @pytest.mark.parametrize(
        "route",
        [
            "/ops/clients",
            # M2/flow router /ops/pending/* inherits the central authz gate.
            "/ops/pending",
            # M2/identity router /ops/sessions/* inherits the central authz gate.
            "/ops/sessions/list",
        ],
        ids=[
            "test_ops_clients_get_unauthorized",
            "ops_pending_unauthorized_returns_403",
            "ops_sessions_unauthorized_returns_403",
        ],
    )
    def test_ops_clients_get_unauthorized(self, tmp_path, route):
        """governance_authorized=False -> 403 not_governance_authorized on every
        ops router family (EC /ops/clients, M2/flow, M2/identity)."""
        client = _make_app(tmp_path, [_OCCUPIED_LOCAL_UNAUTHORIZED])
        resp = client.get(
            route,
            headers={"X-Access-Client-Id": "internal_2"},
        )
        assert resp.status_code == 403, resp.text
        assert resp.json()["reason"] == "not_governance_authorized"


# ============================================
# Tests 3-4: /ops/clients/{slot}/grants authz + wiring
# ============================================

_ADMIN = {"X-Access-Client-Id": "internal_0"}


def _grants_of(client, slot):
    resp = client.get("/ops/clients", headers=_ADMIN)
    return next(c for c in resp.json()["clients"] if c["client_id"] == slot)["grants"]


class TestOpsClientsGrantAuthz:
    """PUT/DELETE /ops/clients/{slot_id}/grants gate + set_grant/revoke_grant wiring."""

    def test_set_grant_authorized(self, tmp_path):
        """Authorized caller -> 200 + the grant persisted to MKStore."""
        client = _make_app(
            tmp_path,
            [_AUTHORIZED_ADMIN, _OCCUPIED_LOCAL_AUTHORIZED],
        )
        resp = client.put(
            "/ops/clients/internal_2/grants",
            json={"cluster": "file_access", "kind": "write", "mode": "auto"},
            headers=_ADMIN,
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["status"] == "success"
        assert body["slot_id"] == "internal_2"
        assert body["updated"] == {
            "cluster": "file_access", "kind": "write", "mode": "auto",
        }
        assert body["grants"]["file_access"]["write"] == "auto"

        # Verify persistence: GET must reflect the update; the other kind is
        # untouched (R3 default read=session).
        assert _grants_of(client, "internal_2") == {
            "file_access": {"read": "session", "write": "auto"},
        }

    def test_set_grant_unauthorized(self, tmp_path):
        """governance_authorized=False caller -> 403, no write occurs."""
        client = _make_app(tmp_path, [_OCCUPIED_LOCAL_UNAUTHORIZED])
        resp = client.put(
            "/ops/clients/internal_2/grants",
            json={"cluster": "file_access", "kind": "read", "mode": "auto"},
            headers={"X-Access-Client-Id": "internal_2"},
        )
        assert resp.status_code == 403, resp.text
        assert resp.json()["reason"] == "not_governance_authorized"
        svc = client.app.state.access_service
        assert svc.mk_store.get_client("internal_2").grants["file_access"]["read"] == "session"

    def test_revoke_grant_authorized(self, tmp_path):
        """Revoke removes the pair; a second revoke answers revoked=false."""
        client = _make_app(
            tmp_path,
            [_AUTHORIZED_ADMIN, _OCCUPIED_LOCAL_AUTHORIZED],
        )
        resp = client.delete(
            "/ops/clients/internal_2/grants/file_access/write", headers=_ADMIN,
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["status"] == "success"
        assert body["slot_id"] == "internal_2"
        assert body["updated"] == {"cluster": "file_access", "kind": "write", "mode": None}
        assert body["revoked"] is True
        assert body["grants"] == {"file_access": {"read": "session"}}
        assert _grants_of(client, "internal_2") == {"file_access": {"read": "session"}}

        again = client.delete(
            "/ops/clients/internal_2/grants/file_access/write", headers=_ADMIN,
        )
        assert again.status_code == 200, again.text
        assert again.json()["revoked"] is False

    def test_revoke_grant_unauthorized(self, tmp_path):
        """governance_authorized=False caller -> 403, the grant stays."""
        client = _make_app(tmp_path, [_OCCUPIED_LOCAL_UNAUTHORIZED])
        resp = client.delete(
            "/ops/clients/internal_2/grants/file_access/read",
            headers={"X-Access-Client-Id": "internal_2"},
        )
        assert resp.status_code == 403, resp.text
        assert resp.json()["reason"] == "not_governance_authorized"
        svc = client.app.state.access_service
        assert "read" in svc.mk_store.get_client("internal_2").grants["file_access"]

    def test_revoke_bootstrap_slot_grant(self, tmp_path):
        """BL-165 v1.2 (PL R5): internal_0's grants are revocable like any
        other slot's; its bootstrap protection is governance_authorized, which
        the revoke leaves alone -- the same caller still administers."""
        client = _make_app(tmp_path, [_AUTHORIZED_ADMIN])
        resp = client.delete(
            "/ops/clients/internal_0/grants/file_access/read", headers=_ADMIN,
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["revoked"] is True
        assert "read" not in _grants_of(client, "internal_0").get("file_access", {})
        assert client.get("/ops/clients", headers=_ADMIN).status_code == 200

    @pytest.mark.parametrize(
        ("grant", "error", "revoke_path", "read_stays_session"),
        [
            (
                {"cluster": "shell_access", "kind": "read", "mode": "auto"},
                "undeclared_cluster",
                "/ops/clients/internal_2/grants/shell_access/read",
                False,
            ),
            (
                {"cluster": "file_access", "kind": "execute", "mode": "auto"},
                "undeclared_kind",
                None,
                False,
            ),
            (
                {"cluster": "file_access", "kind": "read", "mode": "always"},
                "invalid_grant_mode",
                None,
                True,
            ),
        ],
        ids=[
            "undeclared_cluster_is_400",
            "test_undeclared_kind_is_400",
            "invalid_mode_is_400_and_writes_nothing",
        ],
    )
    def test_undeclared_kind_is_400(
        self, tmp_path, grant, error, revoke_path, read_stays_session
    ):
        """A grant outside the declared vocabulary -> 400 with the vocabulary error."""
        client = _make_app(
            tmp_path, [_AUTHORIZED_ADMIN, _OCCUPIED_LOCAL_AUTHORIZED]
        )
        resp = client.put(
            "/ops/clients/internal_2/grants",
            json=grant,
            headers=_ADMIN,
        )
        assert resp.status_code == 400, resp.text
        assert resp.json()["error"] == error
        if revoke_path is not None:
            revoke = client.delete(revoke_path, headers=_ADMIN)
            assert revoke.status_code == 400, revoke.text
            assert revoke.json()["error"] == error
        if read_stays_session:
            assert _grants_of(client, "internal_2")["file_access"]["read"] == "session"

    def test_unknown_and_unoccupied_slot(self, tmp_path):
        """404 unknown slot, 409 unoccupied slot (identity through the gate)."""
        client = _make_app(tmp_path, [_AUTHORIZED_ADMIN])
        grant = {"cluster": "file_access", "kind": "read", "mode": "auto"}
        unknown = client.put("/ops/clients/internal_9/grants", json=grant, headers=_ADMIN)
        assert unknown.status_code == 404, unknown.text
        unoccupied = client.put("/ops/clients/internal_3/grants", json=grant, headers=_ADMIN)
        assert unoccupied.status_code == 409, unoccupied.text

    # ---- pending-remaining feedback when a write grant becomes auto ----

    def _seed_pending(self, client, slot, path, action="write", content="x"):
        hub = client.app.state.access_service.confirmation_hub
        return hub.create_request(
            client_id=slot, action=action, path=path,
            content=(None if action == "delete" else content),
            client_root_at_request="/seed/root",
        )

    def _set(self, client, kind, mode, slot="internal_2"):
        return client.put(
            f"/ops/clients/{slot}/grants",
            json={"cluster": "file_access", "kind": kind, "mode": mode},
            headers=_ADMIN,
        )

    def test_write_to_auto_reports_pending_remaining_and_does_not_touch(self, tmp_path):
        """write -> auto surfaces N still-pending writes AND leaves them pending."""
        client = _make_app(
            tmp_path, [_AUTHORIZED_ADMIN, _OCCUPIED_LOCAL_AUTHORIZED]
        )
        hub = client.app.state.access_service.confirmation_hub
        r1 = self._seed_pending(client, "internal_2", "a.txt")
        r2 = self._seed_pending(client, "internal_2", "b.txt", action="delete")

        resp = self._set(client, "write", "auto")
        assert resp.status_code == 200, resp.text
        assert resp.json()["pending_remaining_manual"] == 2

        # OA: the change is a birth-gate change only; the pending rows are untouched.
        assert hub.store.get(r1).status == "pending"
        assert hub.store.get(r2).status == "pending"

    @pytest.mark.tier_b
    def test_write_to_auto_zero_pendings_reports_zero(self, tmp_path):
        """write -> auto with no queue reports 0 (present regardless)."""
        client = _make_app(
            tmp_path, [_AUTHORIZED_ADMIN, _OCCUPIED_LOCAL_AUTHORIZED]
        )
        resp = self._set(client, "write", "auto")
        assert resp.status_code == 200, resp.text
        assert resp.json()["pending_remaining_manual"] == 0

    @pytest.mark.tier_b
    def test_pending_count_is_per_client(self, tmp_path):
        """The count is scoped to the changed slot, not the whole queue."""
        client = _make_app(
            tmp_path, [_AUTHORIZED_ADMIN, _OCCUPIED_LOCAL_AUTHORIZED,
                       SlotActivation(slot="internal_3", display_name="Other")],
        )
        self._seed_pending(client, "internal_2", "a.txt")
        self._seed_pending(client, "internal_3", "other.txt")  # different client

        resp = self._set(client, "write", "auto")
        assert resp.status_code == 200, resp.text
        assert resp.json()["pending_remaining_manual"] == 1  # only internal_2's

    @pytest.mark.tier_b
    @pytest.mark.parametrize(
        ("kind", "mode"),
        [("write", "confirmation"), ("read", "auto")],
        ids=[
            "test_write_to_confirmation_omits_pending_remaining",
            "read_change_omits_pending_remaining",
        ],
    )
    def test_write_to_confirmation_omits_pending_remaining(self, tmp_path, kind, mode):
        """write -> confirmation, or any read grant change: no count (None),
        even with pendings queued."""
        client = _make_app(
            tmp_path, [_AUTHORIZED_ADMIN, _OCCUPIED_LOCAL_AUTHORIZED]
        )
        self._seed_pending(client, "internal_2", "a.txt")
        resp = self._set(client, kind, mode)
        assert resp.status_code == 200, resp.text
        assert resp.json().get("pending_remaining_manual") is None


# ============================================
# Test 5: Layer-3 negative case (unoccupied caller slot)
# ============================================

class TestOpsAuthzNegativeCases:
    """Layer-3 negative case: caller is a valid slot but unoccupied.

    The seed holds only internal_0; this harness provisions the other
    slots itself (create_client). The unknown_client branch is not
    covered in this class. unoccupied_slot is reachable: any provisioned
    slot may be missing a display_name in real life.
    """

    def test_unoccupied_caller_slot_returns_403(self, tmp_path):
        """Caller IS a valid slot ID but display_name IS NULL -> 403.

        internal_1 is IP-bound (loopback) by the harness, but with no
        SlotActivation it stays at seed defaults: display_name=NULL. It
        resolves at Layer 2 (bound), so Layer 3 must reject it.
        """
        client = _make_app(tmp_path, [_AUTHORIZED_ADMIN])
        resp = client.get(
            "/ops/clients",
            headers={"X-Access-Client-Id": "internal_1"},
        )
        assert resp.status_code == 403, resp.text
        assert resp.json()["reason"] == "unoccupied_slot"


# ============================================
# Test 6: /ops/pending GET unauthorized (M2/flow router) -- a row of
# TestOpsClientsGetAuthz::test_ops_clients_get_unauthorized
# ============================================


# ============================================
# Test 7: Actor!=Actor regression after rename
# ============================================

class TestActorNonIdentityRegression:
    """Regression test: the rename from check_ops_authorization to
    check_actor_non_identity must not have removed the Actor!=Actor
    guard from the approve/reject paths.

    We exercise the helper directly. A real /ops/pending/{id}/approve
    end-to-end test would also need a real pending request and the
    full approval pipeline; that is out of scope for the C-3 authz
    matrix. This unit-level check pins the contract.
    """

    def test_check_actor_non_identity_blocks_self_approval(self):
        """Same approver and requester -> 403 with Actor!=Actor reason."""
        from Gepetto.EC.file_service.adapters.http_common import (
            check_actor_non_identity,
        )
        resp = check_actor_non_identity(
            approving_client_id="internal_0",
            requesting_client_id="internal_0",
        )
        assert resp is not None
        assert resp.status_code == 403
        body = json.loads(resp.body)
        # Reason string contains the canonical Actor-not-Actor token
        # ('Actor != Actor' with the unicode unequal sign in the source).
        assert "Actor" in body["reason"]
        assert "own request" in body["reason"]

    def test_check_actor_non_identity_allows_distinct_actors(self):
        """Different approver and requester -> None."""
        from Gepetto.EC.file_service.adapters.http_common import (
            check_actor_non_identity,
        )
        resp = check_actor_non_identity(
            approving_client_id="internal_0",
            requesting_client_id="internal_2",
        )
        assert resp is None


# ============================================
# Test 8: /ops/sessions GET unauthorized (M2/identity router) -- a row of
# TestOpsClientsGetAuthz::test_ops_clients_get_unauthorized
# ============================================


# ============================================
# Test 9: All 3 routers, authorized happy path
# ============================================

class TestAllOpsRoutersAuthorized:
    """Cross-router happy-path: an authorized caller passes Layer 3 on
    every Ops router family. We do not assert response shape strictly --
    the contract under test is 'no 403 from extract_and_validate_ops_client'.
    A 4xx other than 403, or a 2xx, both prove the gate let the request
    through (a downstream 404/422 is acceptable for routers we don't
    seed full data for).
    """

    def test_authorized_caller_passes_all_routers(self, tmp_path):
        client = _make_app(tmp_path, [_AUTHORIZED_ADMIN])
        headers = {"X-Access-Client-Id": "internal_0"}

        # /ops/clients (EC) -> must succeed
        r1 = client.get("/ops/clients", headers=headers)
        assert r1.status_code == 200, r1.text

        # /ops/pending (M2/flow) -> 2xx or non-403 4xx, never 403 from authz
        r2 = client.get("/ops/pending", headers=headers)
        assert r2.status_code != 403, f"/ops/pending blocked by authz: {r2.text}"

        # /ops/sessions/list (M2/identity) -> not 403 from authz
        r4 = client.get("/ops/sessions/list", headers=headers)
        assert r4.status_code != 403, f"/ops/sessions/list blocked by authz: {r4.text}"


# ============================================
# Test 10: GET /ops/sessions/self/poll
# ============================================

def _poll_stub(outcome, *, failure_class=None, reason=None, meta=None,
               data=None, diagnostics=None):
    """Minimal duck-typed RoutedPollResult for pure-mapper unit tests."""
    return SimpleNamespace(
        outcome=outcome, failure_class=failure_class, reason=reason,
        meta=meta, data=data, diagnostics=diagnostics or {},
    )


class TestRoutedPollToHttp:
    """Pure unit tests for the routed_poll_to_http wire mapper. Every non-error
    poll state is a 200 (the worker discriminates on `outcome`); only true poll
    errors carry a non-200, mapped by failure_class.
    """

    @pytest.mark.parametrize(
        ("stub", "expected_status", "expected_body"),
        [
            (
                _poll_stub("session_required", meta={"requested_at": "t0"}),
                200,
                [(("outcome",), "session_required"), (("meta",), {"requested_at": "t0"})],
            ),
            (
                _poll_stub("approved", meta={"repeat_original_call": True}),
                200,
                [(("outcome",), "approved"), (("meta", "repeat_original_call"), True)],
            ),
            (_poll_stub("denied"), 200, [(("outcome",), "denied")]),
            (
                _poll_stub("error", failure_class="ownership_violation"),
                403,
                [(("outcome",), "error"), (("failure_class",), "ownership_violation")],
            ),
            (_poll_stub("error", failure_class="s1_unavailable"), 503, []),
            (_poll_stub("error", failure_class="operation_failed"), 500, []),
        ],
        ids=[
            "session_required_is_200_with_meta",
            "approved_is_200",
            "denied_is_200",
            "test_ownership_violation_is_403",
            "s1_unavailable_is_503",
            "unmapped_error_is_500",
        ],
    )
    def test_ownership_violation_is_403(self, stub, expected_status, expected_body):
        """Each poll state maps to its HTTP status; the body carries the
        expected fields (a True flag is checked by identity)."""
        status, body = routed_poll_to_http(stub)
        assert status == expected_status
        for keys, expected in expected_body:
            value = body
            for key in keys:
                value = value[key]
            if expected is True:
                assert value is True
            else:
                assert value == expected

    @pytest.mark.tier_b
    def test_error_carries_reason_data_meta_omits_diagnostics(self):
        # poll body keeps reason/data/functional-meta; diagnostics omitted.
        status, body = routed_poll_to_http(
            _poll_stub(
                "error",
                failure_class="operation_failed",
                reason="executor_failed",
                data={"attempt": 2},
                meta={"request_id": "req-1"},
                diagnostics={"client_id": "external_1"},
            )
        )

        assert status == 500
        assert body["outcome"] == "error"
        assert body["failure_class"] == "operation_failed"
        assert body["reason"] == "executor_failed"
        assert body["data"] == {"attempt": 2}
        assert body["meta"] == {"request_id": "req-1"}
        assert "client_id" not in body


class TestOpsSessionsSelfPoll:
    """GET /ops/sessions/self/poll -- the worker-self exception to the otherwise
    governance-gated /ops/sessions/* surface. Auth is worker_authorized; the
    session anchor is server-derived (session:<client_id>), never wire-supplied
    (Anti-IDOR). End-to-end through the real OperationRouter + session stores.
    """

    @staticmethod
    def _seed_pending(client, cid):
        svc = client.app.state.access_service
        svc.session_request_store.upsert(
            client_id=cid, source_ip="127.0.0.1",
            scopes=["read"], reason="test read",
        )

    @staticmethod
    def _approve(client, cid):
        svc = client.app.state.access_service
        svc.session_request_store.approve(cid)
        rev = svc.session_store.get_current_root_revision()
        svc.session_manager.create_session(cid, rev)

    def test_pending_returns_session_required(self, tmp_path):
        client = _make_app(tmp_path, [_WORKER_SELF])
        self._seed_pending(client, "internal_2")
        resp = client.get(
            "/ops/sessions/self/poll",
            headers={"X-Access-Client-Id": "internal_2"},
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["outcome"] == "session_required"

    @pytest.mark.tier_b
    def test_approved_returns_approved_with_repeat_hint(self, tmp_path):
        client = _make_app(tmp_path, [_WORKER_SELF])
        self._seed_pending(client, "internal_2")
        self._approve(client, "internal_2")
        resp = client.get(
            "/ops/sessions/self/poll",
            headers={"X-Access-Client-Id": "internal_2"},
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["outcome"] == "approved"
        assert body["meta"]["repeat_original_call"] is True

    def test_no_session_row_is_403_ownership(self, tmp_path):
        # Anti-IDOR: an unknown anchor collapses to ownership_violation -> 403.
        client = _make_app(tmp_path, [_WORKER_SELF])
        resp = client.get(
            "/ops/sessions/self/poll",
            headers={"X-Access-Client-Id": "internal_2"},
        )
        assert resp.status_code == 403, resp.text
        assert resp.json().get("failure_class") == "ownership_violation"

    def test_non_worker_is_403_not_worker_authorized(self, tmp_path):
        client = _make_app(tmp_path, [_OCCUPIED_NON_WORKER])
        resp = client.get(
            "/ops/sessions/self/poll",
            headers={"X-Access-Client-Id": "internal_1"},
        )
        assert resp.status_code == 403, resp.text
        assert resp.json().get("reason") == "not_worker_authorized"

    def test_external_over_http_is_denied_kind_mismatch(self, tmp_path):
        """Sharp cut: an external client cannot authenticate over HTTP.

        external_1 is client_kind=external -> the resolver expects a
        process_anchor binding, but an HTTP caller presents an IP -> the
        identity resolution fails (KIND_MISMATCH / unbound) at Layer 2, before
        the governance gate. Externals use the MCP process_anchor path only.
        """
        client = _make_app(
            tmp_path,
            [SlotActivation(slot="external_1", display_name="Claude Desktop")],
        )
        resp = client.get(
            "/ops/clients",
            headers={"X-Access-Client-Id": "external_1"},
        )
        assert resp.status_code == 403, resp.text
        assert "not resolved" in resp.json()["reason"]

    def test_supplied_client_id_is_ignored(self, tmp_path):
        # The anchor is derived from the authenticated header, never from a wire
        # param: a caller authenticated as internal_2 cannot target internal_0
        # by passing ?client_id=internal_0.
        client = _make_app(tmp_path, [_WORKER_SELF])
        self._seed_pending(client, "internal_2")
        resp = client.get(
            "/ops/sessions/self/poll?client_id=internal_0",
            headers={"X-Access-Client-Id": "internal_2"},
        )
        # Still polls internal_2's own seeded session, not internal_0's.
        assert resp.status_code == 200, resp.text
        assert resp.json()["outcome"] == "session_required"

    def test_worker_only_slot_bypasses_governance_gate(self, tmp_path):
        # internal_2 is worker-only (governance_authorized=0): denied on the
        # management route, allowed on /self/poll. Proves the exception is real.
        client = _make_app(tmp_path, [_WORKER_SELF])
        mgmt = client.get(
            "/ops/sessions/list",
            headers={"X-Access-Client-Id": "internal_2"},
        )
        assert mgmt.status_code == 403, mgmt.text
        self._seed_pending(client, "internal_2")
        poll = client.get(
            "/ops/sessions/self/poll",
            headers={"X-Access-Client-Id": "internal_2"},
        )
        assert poll.status_code == 200, poll.text
