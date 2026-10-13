"""
Per-Client Workspace Root Tests.

Test classes:
    TestStep0PerClientEnforcement (6):
        Identity (gate) + per-client containment (executor prepare) reasons,
        through the router's four-step route.
    TestApplyWorkspaceRootChangeIdempotent (5):
        Service-layer idempotency + scoped invalidation + reject-reason.
    TestPreviewWorkspaceRootChange (4):
        Read-only preview semantics + DTO field correctness.
    TestCrossClientIsolation (1):
        Two clients with disjoint roots cannot read each other's roots.
    TestEndpointsHttpContract (6):
        End-to-end HTTP behaviour incl. correlation-id propagation.

Fixture strategy mirrors test_ops_authz.py: each test builds its own
AccessService via _make_app() with explicit SlotActivation list. The
factory plumbs default_workspace_root through, so callers may either
let bound slots inherit the default or override per-slot via
SlotActivation(workspace_root=...).
"""

import re
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Iterable, Optional, Tuple

import pytest
from fastapi.testclient import TestClient

from Gepetto.EC.contracts.governance_vocab import (
    ApprovalMode,
    ApprovalOutcome,
    RequestedPathKind,
)
from Gepetto.EC.file_service.access_service import (
    WORKSPACE_ROOT_CHANGE_REJECT_REASON,
    AccessService,
    WorkspaceRootValidationError,
)
from Gepetto.EC.file_service.adapters.http_adapter import create_app
from Gepetto.EC.file_service.test_support import (
    TESTCLIENT_ADDR,
    apply_access_migrations,
    seed_ip_bindings,
)
from Gepetto.M2.flow.operation_params import ReadPreviewParams, WriteContentParams
from Gepetto.M2.flow.operation_router import OperationRouter
from Gepetto.M2.identity.stores.session_request_store import SessionRequest
from Gepetto.M2.identity.stores.session_store import SessionData
from Gepetto.MK.governance.testing import SlotActivation, provision_test_governance_db

# ============================================
# Test Helpers
# ============================================

def _make_workspace(tmp_path: Path, name: str = "workspace") -> Path:
    """Create a workspace directory with a sample file inside."""
    ws = tmp_path / name
    ws.mkdir()
    (ws / "sample.txt").write_text("hello\n")
    return ws


def _make_app(
    tmp_path: Path,
    activations: Iterable[SlotActivation],
    *,
    workspace: Optional[Path] = None,
) -> Tuple[TestClient, AccessService]:
    """Build a TestClient + return its AccessService so service-layer tests can
    bypass HTTP and call apply_/preview_workspace_root_change_for_client directly.
    """
    if workspace is None:
        workspace = _make_workspace(tmp_path)

    config_dir = workspace / "config"
    config_dir.mkdir()
    (workspace / "data").mkdir()
    apply_access_migrations(workspace / "data" / "access.db")

    # No service.yaml: AccessService has no file-backed config (BL-132 AP-2A).

    # Fixed roster -> deterministic /ops/clients count. Covers every slot
    # these tests treat as existing: internal_1/2/3 (loopback-bound below) +
    # external_1/external_2 exercised as valid-but-unoccupied (unoccupied_slot,
    # not unknown_client). Provisioned via create_client (seed-independent);
    # seed_ip_bindings below re-binds internal slots (delete+insert).
    governance_db = provision_test_governance_db(
        tmp_path,
        default_workspace_root=workspace,
        clients=["internal_1", "internal_2", "internal_3",
                 "external_1", "external_2"],
        activate=list(activations),
    )
    # resolver reads IP bindings from governance.db, not service.yaml.
    # Bind every internal slot to loopback so any internal caller resolves.
    seed_ip_bindings(governance_db, {
        "internal_0": ["127.0.0.1"], "internal_1": ["127.0.0.1"],
        "internal_2": ["127.0.0.1"], "internal_3": ["127.0.0.1"],
    })

    app = create_app(
        config_dir=str(config_dir),
        mk_db_path=str(governance_db),
        data_dir=workspace / "data",
    )
    svc: AccessService = app.state.access_service
    return TestClient(app, client=TESTCLIENT_ADDR), svc


# Reusable activations.
# internal_0 = canonical authorized admin caller (governance_authorized=1
# is already set by the seed; we re-assert it explicitly).
_AUTHORIZED_ADMIN = SlotActivation(
    slot="internal_0",
    governance_authorized=True,
)
_OCCUPIED_LOCAL_AUTHORIZED = SlotActivation(
    slot="internal_2",
    display_name="Spark",
    governance_authorized=True,
)
_OCCUPIED_EXTERNAL_AUTHORIZED = SlotActivation(
    slot="external_1",
    display_name="Claude",
    grants={"file_access": {"read": "auto"}},
    governance_authorized=True,
)


_DECISION_STATUS = {"success": "allow"}


def _route(svc: AccessService, *, client_id: str, action: str, path: str) -> SimpleNamespace:
    """Route one action through the four-step capability route (gate precheck
    -> prepare -> gate authorize -> execute, BL-165 AP-3) and view the routed
    result in decision terms: status (success -> allow), the wire reason and
    the governance diagnostics (enum-typed again for the assertions)."""
    router = OperationRouter.compose(svc, channel="http")
    if action == "read_preview":
        routed = router.route_read(client_id, action, ReadPreviewParams(path=path))
    else:
        routed = router.route_write(client_id, action, WriteContentParams(path=path, content="x"))
    diag = routed.diagnostics or {}

    def enum(cls, key):
        value = diag.get(key)
        return cls(value) if value is not None else None

    return SimpleNamespace(
        status=_DECISION_STATUS.get(routed.outcome, routed.outcome),
        reason=routed.reason,
        resolved_path=diag.get("resolved_path"),
        client_workspace_root=diag.get("client_workspace_root"),
        requested_path_kind=enum(RequestedPathKind, "requested_path_kind"),
        approval_mode=enum(ApprovalMode, "approval_mode"),
        approval_outcome=enum(ApprovalOutcome, "approval_outcome"),
    )


def _make_session(client_id: str, workspace_root_revision: int = 1) -> SessionData:
    """Build a SessionData ready for SessionStore.set()."""
    now = datetime.now(timezone.utc)
    return SessionData(
        session_id=f"sess_{uuid.uuid4().hex[:12]}",
        client_id=client_id,
        workspace_root_revision=workspace_root_revision,
        started_at=now,
        last_activity=now,
        expires_at=now + timedelta(minutes=240),
    )


def _make_session_request(client_id: str) -> SessionRequest:
    """Build a SessionRequest ready for SessionRequestStore.set()."""
    return SessionRequest(
        client_id=client_id,
        requested_at=datetime.now(timezone.utc),
        source_ip="127.0.0.1",
        scopes=["read"],
        reason="test fixture",
        status="pending",
    )


# ============================================
# TestStep0PerClientEnforcement (6 tests)
# ============================================

class TestStep0PerClientEnforcement:
    """Gate identity + per-client containment, routed (BL-165 AP-3)."""

    def test_null_workspace_root_denies_with_reason(self, tmp_path):
        """Bound slot with workspace_root IS NULL → denied/no_workspace_assigned."""
        # Custom path: do not use _make_app, because it always passes
        # default_workspace_root. We need a NULL workspace_root here.
        workspace = _make_workspace(tmp_path)
        config_dir = workspace / "config"
        config_dir.mkdir()
        (workspace / "data").mkdir()
        apply_access_migrations(workspace / "data" / "access.db")
        # No service.yaml (BL-132 AP-2A).
        governance_db = provision_test_governance_db(
            tmp_path,
            # default_workspace_root intentionally omitted → NULL stays NULL
            activate=[
                SlotActivation(
                    slot="internal_2",
                    display_name="Spark",
                    governance_authorized=True,
                ),
            ],
        )
        app = create_app(
            config_dir=str(config_dir),
            mk_db_path=str(governance_db),
            data_dir=workspace / "data",
        )
        svc: AccessService = app.state.access_service

        decision = _route(
            svc,
            client_id="internal_2",
            action="read_preview",
            path="sample.txt",
        )
        assert decision.status == "denied"
        assert decision.reason == "no_workspace_assigned"

    def test_path_within_client_root_allows(self, tmp_path):
        """A path inside the per-client workspace_root passes Step 0b."""
        _, svc = _make_app(tmp_path, [_OCCUPIED_EXTERNAL_AUTHORIZED])
        decision = _route(
            svc,
            client_id="external_1",
            action="read_preview",
            path="sample.txt",
        )
        # We do not assert decision.status here — downstream layers
        # (read gate, policy) decide that. Step 0b passing means the
        # reason is NOT a workspace_boundary_violation.
        assert decision.reason is None or "workspace_boundary_violation" not in (
            decision.reason or ""
        )

    def test_path_outside_client_root_denies(self, tmp_path):
        """A path that escapes the per-client root via traversal → denied."""
        _, svc = _make_app(tmp_path, [_OCCUPIED_EXTERNAL_AUTHORIZED])
        # Absolute path to tmp_path itself is one level above workspace.
        outside_abs = str(tmp_path.resolve())
        decision = _route(
            svc,
            client_id="external_1",
            action="read_preview",
            path=outside_abs,
        )
        assert decision.status == "denied"
        assert decision.reason is not None
        assert "workspace_boundary_violation" in decision.reason

    def test_drive_mismatch_denies(self, tmp_path):
        """A path on a different Windows drive → denied with drive reason.

        Skip on non-Windows because Path.drive on POSIX is always empty,
        so the drive-mismatch branch is unreachable there.
        """
        import sys
        if sys.platform != "win32":
            pytest.skip("Drive-letter mismatch only meaningful on Windows")
        _, svc = _make_app(tmp_path, [_OCCUPIED_EXTERNAL_AUTHORIZED])
        # tmp_path is typically on C: in CI; pick a different drive.
        # If the test machine puts tmp_path elsewhere, fall back to E:.
        ws_drive = Path(tmp_path).drive.lower()
        other_drive = "e:" if ws_drive != "e:" else "f:"
        bogus = f"{other_drive}\\some\\path"
        decision = _route(
            svc,
            client_id="external_1",
            action="read_preview",
            path=bogus,
        )
        assert decision.status == "denied"
        assert decision.reason is not None
        assert "workspace_boundary_violation" in decision.reason

    def test_relative_traversal_denies(self, tmp_path):
        """A relative path with .. that escapes the root → denied."""
        _, svc = _make_app(tmp_path, [_OCCUPIED_EXTERNAL_AUTHORIZED])
        decision = _route(
            svc,
            client_id="external_1",
            action="read_preview",
            path="../../etc/passwd",
        )
        assert decision.status == "denied"
        assert decision.reason is not None
        assert "workspace_boundary_violation" in decision.reason


# ============================================
# TestApplyWorkspaceRootChangeIdempotent (5 tests)
# ============================================

class TestApplyWorkspaceRootChangeIdempotent:
    """Service-layer apply_workspace_root_change_for_client behaviour."""

    def test_same_value_invalidates_nothing(self, tmp_path):
        """Idempotent identity call → status=='noop', no invalidation."""
        workspace = _make_workspace(tmp_path)
        _, svc = _make_app(
            tmp_path,
            [_OCCUPIED_EXTERNAL_AUTHORIZED],
            workspace=workspace,
        )
        # Seed an active session and a pending request to prove they
        # survive a noop apply.
        svc.session_store.set("external_1", _make_session("external_1"))
        svc.session_request_store.set(
            "external_1", _make_session_request("external_1")
        )
        req_id = svc.confirmation_hub.create_request(
            client_id="external_1",
            action="write",
            path="sample.txt",
            content="ignored",
            client_root_at_request=str(workspace),
        )

        result = svc.apply_workspace_root_change_for_client(
            svc.mk_store.get_client("external_1"),
            new_root=str(workspace),
            actor="internal_0",
        )

        assert result["status"] == "noop"
        assert result["pending_writes_rejected"] == 0
        assert result["session_requests_cleared"] == 0
        assert result["sessions_revoked"] == 0
        # Pre-existing state untouched.
        assert svc.session_store.get("external_1") is not None
        assert svc.session_request_store.get("external_1") is not None
        assert svc.confirmation_hub.store.get(req_id).status == "pending"

    def test_different_value_invalidates_only_target_client(self, tmp_path):
        """A real change drops the target's session + pending; other
        clients remain untouched."""
        workspace = _make_workspace(tmp_path)
        _, svc = _make_app(
            tmp_path,
            [_OCCUPIED_EXTERNAL_AUTHORIZED, _OCCUPIED_LOCAL_AUTHORIZED],
            workspace=workspace,
        )
        svc.session_store.set("external_1", _make_session("external_1"))
        svc.session_store.set("internal_2", _make_session("internal_2"))
        svc.session_request_store.set(
            "external_1", _make_session_request("external_1")
        )
        svc.session_request_store.set(
            "internal_2", _make_session_request("internal_2")
        )
        ext_req = svc.confirmation_hub.create_request(
            client_id="external_1",
            action="write",
            path="sample.txt",
            content="x",
            client_root_at_request=str(workspace),
        )
        int_req = svc.confirmation_hub.create_request(
            client_id="internal_2",
            action="write",
            path="sample.txt",
            content="y",
            client_root_at_request=str(workspace),
        )

        new_root = workspace.parent / "new_root"
        new_root.mkdir()
        result = svc.apply_workspace_root_change_for_client(
            svc.mk_store.get_client("external_1"),
            new_root=str(new_root),
            actor="internal_0",
        )

        assert result["status"] == "ok"
        assert result["sessions_revoked"] == 1
        assert result["session_requests_cleared"] == 1
        assert result["pending_writes_rejected"] == 1

        # Target wiped.
        assert svc.session_store.get("external_1") is None
        assert svc.session_request_store.get("external_1") is None
        assert svc.confirmation_hub.store.get(ext_req).status == "rejected"
        # Neighbour intact.
        assert svc.session_store.get("internal_2") is not None
        assert svc.session_request_store.get("internal_2") is not None
        assert svc.confirmation_hub.store.get(int_req).status == "pending"

    def test_different_value_rejects_pending_with_correct_reason(self, tmp_path):
        """Pending write rejection carries WORKSPACE_ROOT_CHANGE_REJECT_REASON."""
        workspace = _make_workspace(tmp_path)
        _, svc = _make_app(
            tmp_path,
            [_OCCUPIED_EXTERNAL_AUTHORIZED],
            workspace=workspace,
        )
        req_id = svc.confirmation_hub.create_request(
            client_id="external_1",
            action="write",
            path="sample.txt",
            content="x",
            client_root_at_request=str(workspace),
        )

        new_root = workspace.parent / "new_root"
        new_root.mkdir()
        svc.apply_workspace_root_change_for_client(
            svc.mk_store.get_client("external_1"),
            new_root=str(new_root),
            actor="internal_0",
        )

        # The reject_request call records reason in store.result_json as JSON;
        # decode and read it back via the store (canonical surface).
        import json as _json
        rejected_record = svc.confirmation_hub.store.get(req_id)
        assert rejected_record.status == "rejected"
        rj = _json.loads(rejected_record.result_json) if rejected_record.result_json else {}
        assert rj.get("reason") == WORKSPACE_ROOT_CHANGE_REJECT_REASON

    def test_other_clients_sessions_untouched(self, tmp_path):
        """Sessions of OTHER clients survive a per-client root change."""
        workspace = _make_workspace(tmp_path)
        _, svc = _make_app(
            tmp_path,
            [_OCCUPIED_EXTERNAL_AUTHORIZED, _OCCUPIED_LOCAL_AUTHORIZED],
            workspace=workspace,
        )
        # Three sessions: one for the target, one for the neighbour,
        # one for a third bound slot (internal_0).
        svc.session_store.set("external_1", _make_session("external_1"))
        svc.session_store.set("internal_2", _make_session("internal_2"))
        svc.session_store.set("internal_0", _make_session("internal_0"))

        new_root = workspace.parent / "new_root_b"
        new_root.mkdir()
        svc.apply_workspace_root_change_for_client(
            svc.mk_store.get_client("external_1"),
            new_root=str(new_root),
            actor="internal_0",
        )
        assert svc.session_store.get("external_1") is None
        assert svc.session_store.get("internal_2") is not None
        assert svc.session_store.get("internal_0") is not None

    def test_other_clients_pending_untouched(self, tmp_path):
        """Pending writes of OTHER clients survive a per-client root change."""
        workspace = _make_workspace(tmp_path)
        _, svc = _make_app(
            tmp_path,
            [_OCCUPIED_EXTERNAL_AUTHORIZED, _OCCUPIED_LOCAL_AUTHORIZED],
            workspace=workspace,
        )
        ext_req = svc.confirmation_hub.create_request(
            client_id="external_1",
            action="write",
            path="sample.txt",
            content="x",
            client_root_at_request=str(workspace),
        )
        int_req = svc.confirmation_hub.create_request(
            client_id="internal_2",
            action="write",
            path="sample.txt",
            content="y",
            client_root_at_request=str(workspace),
        )

        new_root = workspace.parent / "new_root_c"
        new_root.mkdir()
        svc.apply_workspace_root_change_for_client(
            svc.mk_store.get_client("external_1"),
            new_root=str(new_root),
            actor="internal_0",
        )
        assert svc.confirmation_hub.store.get(ext_req).status == "rejected"
        assert svc.confirmation_hub.store.get(int_req).status == "pending"


# ============================================
# TestPreviewWorkspaceRootChange (4 tests)
# ============================================

class TestPreviewWorkspaceRootChange:
    """preview_workspace_root_change_for_client read-only semantics."""

    def test_same_root_returns_empty_lists(self, tmp_path):
        """Identity preview → all lists empty, all bool flags False."""
        workspace = _make_workspace(tmp_path)
        _, svc = _make_app(
            tmp_path,
            [_OCCUPIED_EXTERNAL_AUTHORIZED],
            workspace=workspace,
        )
        # Seed state to prove identity preview ignores it.
        svc.session_store.set("external_1", _make_session("external_1"))
        svc.session_request_store.set(
            "external_1", _make_session_request("external_1")
        )
        svc.confirmation_hub.create_request(
            client_id="external_1",
            action="write",
            path="sample.txt",
            content="x",
            client_root_at_request=str(workspace),
        )

        dto = svc.preview_workspace_root_change_for_client(
            svc.mk_store.get_client("external_1"),
            proposed_root=str(workspace),
        )
        assert dto.current_root == str(workspace)
        assert dto.proposed_root == str(workspace)
        assert dto.would_invalidate_active_session is False
        assert dto.affected_session_ids == []
        assert dto.would_invalidate_session_request is False
        assert dto.would_invalidate_pending_writes is False
        assert dto.affected_pending_request_ids == []

    def test_different_root_returns_session_ids(self, tmp_path):
        """A real proposal lists the active session id."""
        workspace = _make_workspace(tmp_path)
        _, svc = _make_app(
            tmp_path,
            [_OCCUPIED_EXTERNAL_AUTHORIZED],
            workspace=workspace,
        )
        sess = _make_session("external_1")
        svc.session_store.set("external_1", sess)

        new_root = workspace.parent / "new_root_p1"
        new_root.mkdir()
        dto = svc.preview_workspace_root_change_for_client(
            svc.mk_store.get_client("external_1"),
            proposed_root=str(new_root),
        )
        assert dto.would_invalidate_active_session is True
        assert dto.affected_session_ids == [sess.session_id]

    def test_different_root_returns_pending_ids(self, tmp_path):
        """A real proposal lists pending write-confirmation IDs."""
        workspace = _make_workspace(tmp_path)
        _, svc = _make_app(
            tmp_path,
            [_OCCUPIED_EXTERNAL_AUTHORIZED],
            workspace=workspace,
        )
        req_id_a = svc.confirmation_hub.create_request(
            client_id="external_1",
            action="write",
            path="sample.txt",
            content="x",
            client_root_at_request=str(workspace),
        )
        req_id_b = svc.confirmation_hub.create_request(
            client_id="external_1",
            action="write",
            path="sample.txt",
            content="y",
            client_root_at_request=str(workspace),
        )

        new_root = workspace.parent / "new_root_p2"
        new_root.mkdir()
        dto = svc.preview_workspace_root_change_for_client(
            svc.mk_store.get_client("external_1"),
            proposed_root=str(new_root),
        )
        assert dto.would_invalidate_pending_writes is True
        assert set(dto.affected_pending_request_ids) == {req_id_a, req_id_b}

    def test_would_invalidate_flags_correct(self, tmp_path):
        """Bool flags align with their corresponding list/state contents."""
        workspace = _make_workspace(tmp_path)
        _, svc = _make_app(
            tmp_path,
            [_OCCUPIED_EXTERNAL_AUTHORIZED],
            workspace=workspace,
        )
        # Only session_request, no session, no pending writes.
        svc.session_request_store.set(
            "external_1", _make_session_request("external_1")
        )

        new_root = workspace.parent / "new_root_p3"
        new_root.mkdir()
        dto = svc.preview_workspace_root_change_for_client(
            svc.mk_store.get_client("external_1"),
            proposed_root=str(new_root),
        )
        assert dto.would_invalidate_active_session is False
        assert dto.affected_session_ids == []
        assert dto.would_invalidate_session_request is True
        assert dto.would_invalidate_pending_writes is False
        assert dto.affected_pending_request_ids == []


# ============================================
# TestCrossClientIsolation (1 test)
# ============================================

class TestCrossClientIsolation:
    """Two clients with disjoint roots cannot read into each other."""

    def test_external_1_cannot_access_internal_2_root(self, tmp_path):
        """external_1 with root A; internal_2 with root B; external_1
        attempting to read a path under B → workspace_boundary_violation."""
        workspace_a = _make_workspace(tmp_path, name="workspace_a")
        workspace_b = tmp_path / "workspace_b"
        workspace_b.mkdir()
        (workspace_b / "secret.txt").write_text("secret\n")

        # _make_app's default_workspace_root is workspace_a (the one
        # passed in). We override internal_2's root explicitly to
        # workspace_b via SlotActivation.workspace_root.
        _, svc = _make_app(
            tmp_path,
            [
                _OCCUPIED_EXTERNAL_AUTHORIZED,  # gets workspace_a default
                SlotActivation(
                    slot="internal_2",
                    display_name="Spark",
                    governance_authorized=True,
                    workspace_root=str(workspace_b),  # explicit override
                ),
            ],
            workspace=workspace_a,
        )

        # Sanity: each client can read inside its own root.
        own_decision = _route(
            svc,
            client_id="external_1",
            action="read_preview",
            path="sample.txt",
        )
        assert own_decision.reason is None or (
            "workspace_boundary_violation" not in (own_decision.reason or "")
        )

        # Cross attempt: external_1 tries an absolute path into B.
        cross_decision = _route(
            svc,
            client_id="external_1",
            action="read_preview",
            path=str(workspace_b / "secret.txt"),
        )
        assert cross_decision.status == "denied"
        assert cross_decision.reason is not None
        assert "workspace_boundary_violation" in cross_decision.reason


# ============================================
# TestEndpointsHttpContract (6 tests)
# ============================================

class TestEndpointsHttpContract:
    """End-to-end HTTP behaviour for the two new endpoints + GET shape."""

    def test_put_200_audit_fed_from_server_minted_request_id(self, tmp_path):
        """PUT → 200; the audit correlation is fed from the adapter's
        server-minted X-Request-ID (http_<8hex>), no client value honored."""
        workspace = _make_workspace(tmp_path)
        client, _ = _make_app(
            tmp_path,
            [_AUTHORIZED_ADMIN, _OCCUPIED_EXTERNAL_AUTHORIZED],
            workspace=workspace,
        )
        new_root = workspace.parent / "new_root_http_a"
        new_root.mkdir()
        resp = client.put(
            "/ops/clients/external_1/workspace_root",
            json={"workspace_root": str(new_root)},
            headers={
                "X-Access-Client-Id": "internal_0",
            },
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["status"] == "success"
        assert body["slot_id"] == "external_1"
        assert body["result"]["status"] == "ok"
        # Audit value == the echoed server-minted per-request marker.
        req_id = resp.headers.get("x-request-id", "")
        assert re.fullmatch(r"http_[0-9a-f]{8}", req_id)
        assert body["result"]["correlation_id"] == req_id

    def test_post_preview_200(self, tmp_path):
        """POST preview → 200 with full DTO shape."""
        workspace = _make_workspace(tmp_path)
        client, _ = _make_app(
            tmp_path,
            [_AUTHORIZED_ADMIN, _OCCUPIED_EXTERNAL_AUTHORIZED],
            workspace=workspace,
        )
        new_root = workspace.parent / "new_root_http_c"
        new_root.mkdir()
        resp = client.post(
            "/ops/clients/external_1/workspace_root/preview",
            json={"workspace_root": str(new_root)},
            headers={"X-Access-Client-Id": "internal_0"},
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["status"] == "success"
        assert body["slot_id"] == "external_1"
        preview = body["preview"]
        # All 7 DTO fields must be present.
        for key in (
            "current_root",
            "proposed_root",
            "would_invalidate_active_session",
            "affected_session_ids",
            "would_invalidate_session_request",
            "would_invalidate_pending_writes",
            "affected_pending_request_ids",
        ):
            assert key in preview, f"Missing preview field: {key}"
        assert preview["proposed_root"] == str(new_root)

    def test_put_unoccupied_slot_409(self, tmp_path):
        """PUT against a valid but unoccupied slot → 409."""
        workspace = _make_workspace(tmp_path)
        client, _ = _make_app(
            tmp_path,
            [_AUTHORIZED_ADMIN],  # external_1 stays unoccupied
            workspace=workspace,
        )
        new_root = workspace.parent / "new_root_http_d"
        new_root.mkdir()
        resp = client.put(
            "/ops/clients/external_1/workspace_root",
            json={"workspace_root": str(new_root)},
            headers={"X-Access-Client-Id": "internal_0"},
        )
        assert resp.status_code == 409, resp.text

    def test_put_unknown_slot_404(self, tmp_path):
        """PUT against an unknown slot id → 404."""
        workspace = _make_workspace(tmp_path)
        client, _ = _make_app(
            tmp_path,
            [_AUTHORIZED_ADMIN],
            workspace=workspace,
        )
        new_root = workspace.parent / "new_root_http_e"
        new_root.mkdir()
        resp = client.put(
            "/ops/clients/internal_99/workspace_root",
            json={"workspace_root": str(new_root)},
            headers={"X-Access-Client-Id": "internal_0"},
        )
        assert resp.status_code == 404, resp.text

    def test_get_clients_returns_governance_dto_shape(self, tmp_path):
        """GET /ops/clients projects rows through GovernanceClientDTO.

        Pin-test: shape includes grants + is_bound + workspace_root and excludes
        the legacy *_authorized + policy_role + runtime fields. Mirrors
        test_ops_authz.test_ops_clients_get_authorized.
        """
        client, _ = _make_app(tmp_path, [_AUTHORIZED_ADMIN])
        resp = client.get(
            "/ops/clients",
            headers={"X-Access-Client-Id": "internal_0"},
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["status"] == "success"
        # bootstrap base + provisioned internal_1/2/3 +
        # external_1/external_2 = 6.
        assert len(body["clients"]) == 6
        first = body["clients"][0]
        # Present:
        for key in (
            "client_id",
            "display_name",
            "client_type",
            "grants",
            "workspace_root",
            "is_bound",
        ):
            assert key in first, f"Missing DTO field: {key}"
        # Absent:
        for key in (
            "governance_authorized",
            "policy_role",
            "max_lines",
        ):
            assert key not in first, f"Unexpected leakage: {key}"
        # grants: {cluster: {kind: mode}} for every slot.
        for row in body["clients"]:
            assert all(
                isinstance(kinds, dict) for kinds in row["grants"].values()
            ), row
        assert set(body["grant_vocabulary"]["clusters"]) == {"file_access"}


# ============================================
# TestApplyWorkspaceRootPathValidation (7 tests)
# Eager path validation in apply_workspace_root_change_for_client.
# ============================================

class TestApplyWorkspaceRootPathValidation:
    """Eager path validation rejects invalid new_root before any side-effect.

    Validation runs AFTER slot/display_name checks and BEFORE the
    idempotency check, so an invalid root is rejected even when it
    equals the current value (idempotency must not preserve a broken
    root). On rejection NO sessions / pending requests / DB rows are
    touched.
    """

    def test_apply_rejects_non_existing_path(self, tmp_path):
        """Path that does not exist on disk -> WorkspaceRootValidationError
        with reason workspace_root_not_found."""
        workspace = _make_workspace(tmp_path)
        _, svc = _make_app(
            tmp_path,
            [_OCCUPIED_EXTERNAL_AUTHORIZED],
            workspace=workspace,
        )
        bogus = workspace.parent / "definitely_does_not_exist_xyz"
        with pytest.raises(WorkspaceRootValidationError) as exc_info:
            svc.apply_workspace_root_change_for_client(
                svc.mk_store.get_client("external_1"),
                new_root=str(bogus),
                actor="internal_0",
            )
        assert exc_info.value.reason == "workspace_root_not_found"
        assert str(bogus) in exc_info.value.message

    def test_apply_rejects_file_path_not_directory(self, tmp_path):
        """Path that exists but is a file -> WorkspaceRootValidationError
        with reason workspace_root_not_directory."""
        workspace = _make_workspace(tmp_path)
        _, svc = _make_app(
            tmp_path,
            [_OCCUPIED_EXTERNAL_AUTHORIZED],
            workspace=workspace,
        )
        a_file = workspace.parent / "a_file.txt"
        a_file.write_text("not a directory")
        with pytest.raises(WorkspaceRootValidationError) as exc_info:
            svc.apply_workspace_root_change_for_client(
                svc.mk_store.get_client("external_1"),
                new_root=str(a_file),
                actor="internal_0",
            )
        assert exc_info.value.reason == "workspace_root_not_directory"
        assert str(a_file) in exc_info.value.message

    def test_apply_accepts_valid_directory(self, tmp_path):
        """Existing directory path -> apply succeeds, status=='ok'."""
        workspace = _make_workspace(tmp_path)
        _, svc = _make_app(
            tmp_path,
            [_OCCUPIED_EXTERNAL_AUTHORIZED],
            workspace=workspace,
        )
        new_root = workspace.parent / "valid_new_root"
        new_root.mkdir()
        result = svc.apply_workspace_root_change_for_client(
            svc.mk_store.get_client("external_1"),
            new_root=str(new_root),
            actor="internal_0",
        )
        assert result["status"] == "ok"
        assert result["new_root"] == str(new_root)

    def test_apply_invalid_path_does_not_invalidate_sessions(self, tmp_path):
        """Side-effect-protection: rejected validation leaves the active
        session and the pending session-request untouched."""
        workspace = _make_workspace(tmp_path)
        _, svc = _make_app(
            tmp_path,
            [_OCCUPIED_EXTERNAL_AUTHORIZED],
            workspace=workspace,
        )
        svc.session_store.set("external_1", _make_session("external_1"))
        svc.session_request_store.set(
            "external_1", _make_session_request("external_1")
        )
        bogus = workspace.parent / "nope"
        with pytest.raises(WorkspaceRootValidationError):
            svc.apply_workspace_root_change_for_client(
                svc.mk_store.get_client("external_1"),
                new_root=str(bogus),
                actor="internal_0",
            )
        # Both intact.
        assert svc.session_store.get("external_1") is not None
        assert svc.session_request_store.get("external_1") is not None

    def test_apply_invalid_path_does_not_reject_pending_writes(self, tmp_path):
        """Side-effect-protection: rejected validation leaves pending
        write-confirmation requests in 'pending' state."""
        workspace = _make_workspace(tmp_path)
        _, svc = _make_app(
            tmp_path,
            [_OCCUPIED_EXTERNAL_AUTHORIZED],
            workspace=workspace,
        )
        req_id = svc.confirmation_hub.create_request(
            client_id="external_1",
            action="write",
            path="sample.txt",
            content="x",
            client_root_at_request=str(workspace),
        )
        bogus = workspace.parent / "nope"
        with pytest.raises(WorkspaceRootValidationError):
            svc.apply_workspace_root_change_for_client(
                svc.mk_store.get_client("external_1"),
                new_root=str(bogus),
                actor="internal_0",
            )
        assert svc.confirmation_hub.store.get(req_id).status == "pending"

    def test_apply_rejects_when_current_root_invalid_and_same_new_root(self, tmp_path):
        """Idempotency must NOT preserve a broken root.

        Scenario: the current root was deleted from disk between set
        and re-apply. Re-applying the same string must still fail
        validation, because the path is no longer a directory.
        """
        workspace = _make_workspace(tmp_path)
        _, svc = _make_app(
            tmp_path,
            [_OCCUPIED_EXTERNAL_AUTHORIZED],
            workspace=workspace,
        )
        # First, move the client to a transient root that we will then
        # remove from disk.
        transient = workspace.parent / "transient_root"
        transient.mkdir()
        svc.apply_workspace_root_change_for_client(
            svc.mk_store.get_client("external_1"),
            new_root=str(transient),
            actor="internal_0",
        )
        transient.rmdir()
        # Re-applying the SAME string must now fail validation.
        with pytest.raises(WorkspaceRootValidationError) as exc_info:
            svc.apply_workspace_root_change_for_client(
                svc.mk_store.get_client("external_1"),
                new_root=str(transient),
                actor="internal_0",
            )
        assert exc_info.value.reason == "workspace_root_not_found"

    def test_endpoint_returns_400_for_invalid_path(self, tmp_path):
        """PUT with an invalid new_root -> HTTP 400 with structured body
        {"error": <reason>, "message": <human readable>}. Not 500."""
        workspace = _make_workspace(tmp_path)
        client, _ = _make_app(
            tmp_path,
            [_AUTHORIZED_ADMIN, _OCCUPIED_EXTERNAL_AUTHORIZED],
            workspace=workspace,
        )
        bogus = workspace.parent / "http_does_not_exist"
        resp = client.put(
            "/ops/clients/external_1/workspace_root",
            json={"workspace_root": str(bogus)},
            headers={"X-Access-Client-Id": "internal_0"},
        )
        assert resp.status_code == 400, resp.text
        body = resp.json()
        assert body["error"] == "workspace_root_not_found"
        assert str(bogus) in body["message"]


# ============================================
# TestAccessDecisionDiagnostics (4 tests)
# AccessDecision carries resolver context.
# ============================================

class TestAccessDecisionDiagnostics:
    """AccessDecision carries resolved_path, client_workspace_root, and
    requested_path_kind whenever the resolver ran. Identity-only failure
    paths leave the fields None.

    These fields let callers (Claude/MCP) distinguish
    file-not-found-because-deleted from file-not-found-because-root-changed
    without re-running the resolver.
    """

    def test_access_decision_includes_resolved_path_on_file_not_found(self, tmp_path):
        """Read against a non-existent path -> AccessDecision carries
        resolved_path, client_workspace_root, and requested_path_kind."""
        workspace = _make_workspace(tmp_path)
        _, svc = _make_app(
            tmp_path,
            [_OCCUPIED_EXTERNAL_AUTHORIZED],
            workspace=workspace,
        )
        decision = _route(
            svc,
            client_id="external_1",
            action="read_preview",
            path="does_not_exist.md",
        )
        assert decision.status == "denied"
        assert decision.reason == "file_not_found"
        assert decision.resolved_path is not None
        assert "does_not_exist.md" in decision.resolved_path
        assert decision.client_workspace_root == str(workspace)
        assert decision.requested_path_kind is RequestedPathKind.RELATIVE

    def test_access_decision_includes_client_workspace_root_on_boundary_violation(self, tmp_path):
        """Read of an absolute path outside the per-client root ->
        diagnostics fields are populated (boundary violation case)."""
        workspace = _make_workspace(tmp_path)
        _, svc = _make_app(
            tmp_path,
            [_OCCUPIED_EXTERNAL_AUTHORIZED],
            workspace=workspace,
        )
        outside = workspace.parent / "outside_root"
        outside.mkdir()
        (outside / "file.txt").write_text("x")
        decision = _route(
            svc,
            client_id="external_1",
            action="read_preview",
            path=str(outside / "file.txt"),
        )
        assert decision.status == "denied"
        assert decision.reason.startswith("workspace_boundary_violation")
        assert decision.client_workspace_root == str(workspace)
        assert decision.requested_path_kind is RequestedPathKind.ABSOLUTE
        # resolved_path is set even on boundary violation — it shows
        # WHERE the path resolved to, which is exactly what makes the
        # boundary violation diagnosable.
        assert decision.resolved_path is not None

    def test_access_decision_resolved_path_none_for_unknown_client(self, tmp_path):
        """Identity-only failure (unknown_client) -> diagnostics fields
        remain None because the resolver did not run."""
        workspace = _make_workspace(tmp_path)
        _, svc = _make_app(
            tmp_path,
            [_OCCUPIED_EXTERNAL_AUTHORIZED],
            workspace=workspace,
        )
        decision = _route(
            svc,
            client_id="nonexistent_client",
            action="read_preview",
            path="any.md",
        )
        assert decision.status == "denied"
        assert decision.reason == "unknown_client"
        assert decision.resolved_path is None
        assert decision.client_workspace_root is None
        assert decision.requested_path_kind is None

    def test_access_decision_includes_diagnostics_on_successful_relative_read(self, tmp_path):
        """Successful read decision -> diagnostics are populated as well
        (not only on errors). Claude needs to see WHERE its relative
        path resolved to even when the call succeeds.

        _OCCUPIED_EXTERNAL_AUTHORIZED already grants file_access/read=auto,
        so the routed read succeeds for an existing file.
        """
        workspace = _make_workspace(tmp_path)
        _, svc = _make_app(
            tmp_path,
            [_OCCUPIED_EXTERNAL_AUTHORIZED],
            workspace=workspace,
        )
        # Create a file inside the workspace so existence + type checks pass.
        target = workspace / "hello.md"
        target.write_text("hello")
        decision = _route(
            svc,
            client_id="external_1",
            action="read_preview",
            path="hello.md",
        )
        assert decision.status == "allow", (
            f"Expected allow, got {decision.status} ({decision.reason})"
        )
        assert decision.resolved_path is not None
        assert "hello.md" in decision.resolved_path
        assert decision.client_workspace_root == str(workspace)
        assert decision.requested_path_kind is RequestedPathKind.RELATIVE


# ============================================
# TestApprovalModeOutcome (6 tests)
# AccessDecision.approval_mode + approval_outcome describe HOW the
# decision was reached, separate from WHAT it was.
# ============================================

class TestApprovalModeOutcome:
    """AccessDecision carries approval_mode + approval_outcome at every
    return point that is past identity validation.

    These two fields let LLMs (Claude via MCP, internal LLMs via HTTP)
    see WHICH approval pathway produced a given decision — auto-approve,
    active session, workflow approval, or no approval pathway at all.
    Two orthogonal axes: a successful read may be `auto+approved`,
    `session+approved`, or `workflow+approved` — same status, different
    paths.
    """

    def test_decision_mode_outcome_for_auto_read(self, tmp_path):
        """Read with an auto read grant -> auto + approved."""
        workspace = _make_workspace(tmp_path)
        _, svc = _make_app(
            tmp_path,
            [_OCCUPIED_EXTERNAL_AUTHORIZED],  # read grant: auto
            workspace=workspace,
        )
        target = workspace / "hello.md"
        target.write_text("hello")
        decision = _route(
            svc,
            client_id="external_1",
            action="read_preview",
            path="hello.md",
        )
        assert decision.status == "allow"
        assert decision.approval_mode is ApprovalMode.AUTO
        assert decision.approval_outcome is ApprovalOutcome.APPROVED

    def test_decision_mode_outcome_for_session_required(self, tmp_path):
        """External read without auto-approve and without active
        session -> creates pending session_request and returns
        session_required with workflow + pending."""
        workspace = _make_workspace(tmp_path)
        # External slot with a session read grant: builds the pending
        # session-request path.
        external_no_auto = SlotActivation(
            slot="external_1",
            display_name="Claude",
            grants={"file_access": {"read": "session"}},
            governance_authorized=True,
        )
        _, svc = _make_app(
            tmp_path,
            [external_no_auto],
            workspace=workspace,
        )
        target = workspace / "hello.md"
        target.write_text("hello")
        decision = _route(
            svc,
            client_id="external_1",
            action="read_preview",
            path="hello.md",
        )
        assert decision.status == "session_required"
        assert decision.approval_mode is ApprovalMode.WORKFLOW
        assert decision.approval_outcome is ApprovalOutcome.PENDING

    def test_decision_mode_outcome_for_session_recently_denied(self, tmp_path):
        """Within the F2 grace window after a denied session_request ->
        workflow + denied (NOT 'rejected').

        'rejected' is reserved for ConfirmationHub-style active operator
        rejection of a write request; read-session deny within the grace
        window is a 'denied' outcome.
        """
        workspace = _make_workspace(tmp_path)
        external_no_auto = SlotActivation(
            slot="external_1",
            display_name="Claude",
            grants={"file_access": {"read": "session"}},
            governance_authorized=True,
        )
        _, svc = _make_app(
            tmp_path,
            [external_no_auto],
            workspace=workspace,
        )
        # Seed a recently-denied session_request to put the client in
        # the F2 grace window.
        svc.session_request_store.upsert(
            client_id="external_1",
            source_ip="unknown",
            scopes=["read"],
            reason="prior denied request",
        )
        svc.session_request_store.deny("external_1")
        target = workspace / "hello.md"
        target.write_text("hello")
        decision = _route(
            svc,
            client_id="external_1",
            action="read_preview",
            path="hello.md",
        )
        assert decision.status == "denied"
        assert decision.reason == "session_request_recently_denied"
        assert decision.approval_mode is ApprovalMode.WORKFLOW
        # Read-session deny within the grace window: 'denied', not 'rejected'.
        assert decision.approval_outcome is ApprovalOutcome.DENIED

    def test_decision_mode_outcome_for_auto_write(self, tmp_path):
        """Write with an auto write grant -> auto + approved."""
        workspace = _make_workspace(tmp_path)
        external_auto_write = SlotActivation(
            slot="external_1",
            display_name="Claude",
            grants={"file_access": {"read": "auto", "write": "auto"}},
            governance_authorized=True,
        )
        _, svc = _make_app(
            tmp_path,
            [external_auto_write],
            workspace=workspace,
        )
        decision = _route(
            svc,
            client_id="external_1",
            action="write",
            path="new_file.md",
        )
        assert decision.status == "allow"
        assert decision.approval_mode is ApprovalMode.AUTO
        assert decision.approval_outcome is ApprovalOutcome.APPROVED

    def test_decision_mode_outcome_for_workflow_write(self, tmp_path):
        """Write without auto-approve -> pending_confirmation with
        workflow + pending."""
        workspace = _make_workspace(tmp_path)
        # _OCCUPIED_EXTERNAL_AUTHORIZED keeps the default write grant
        # (confirmation), so writes go through ConfirmationHub.
        _, svc = _make_app(
            tmp_path,
            [_OCCUPIED_EXTERNAL_AUTHORIZED],
            workspace=workspace,
        )
        decision = _route(
            svc,
            client_id="external_1",
            action="write",
            path="new_file.md",
        )
        assert decision.status == "pending_confirmation"
        assert decision.approval_mode is ApprovalMode.WORKFLOW
        assert decision.approval_outcome is ApprovalOutcome.PENDING

    def test_decision_mode_outcome_for_denied_paths(self, tmp_path):
        """Identity-only and resolver-stage denials carry
        none + denied. Covers four representative reasons."""
        workspace = _make_workspace(tmp_path)
        _, svc = _make_app(
            tmp_path,
            [_OCCUPIED_EXTERNAL_AUTHORIZED],
            workspace=workspace,
        )

        # 1. Unknown client (identity-only)
        d1 = _route(
            svc,
            client_id="nonexistent_client",
            action="read_preview",
            path="hello.md",
        )
        assert d1.reason == "unknown_client"
        assert d1.approval_mode is ApprovalMode.NONE
        assert d1.approval_outcome is ApprovalOutcome.DENIED

        # 2. File not found (resolver-stage)
        d2 = _route(
            svc,
            client_id="external_1",
            action="read_preview",
            path="does_not_exist.md",
        )
        assert d2.reason == "file_not_found"
        assert d2.approval_mode is ApprovalMode.NONE
        assert d2.approval_outcome is ApprovalOutcome.DENIED

        # 3. Boundary violation (resolver-stage)
        outside = workspace.parent / "outside"
        outside.mkdir()
        (outside / "file.txt").write_text("x")
        d3 = _route(
            svc,
            client_id="external_1",
            action="read_preview",
            path=str(outside / "file.txt"),
        )
        assert d3.reason.startswith("workspace_boundary_violation")
        assert d3.approval_mode is ApprovalMode.NONE
        assert d3.approval_outcome is ApprovalOutcome.DENIED

        # 4. Unoccupied slot (identity-only)
        # external_2 stays unoccupied (only external_1 is bound)
        d4 = _route(
            svc,
            client_id="external_2",
            action="read_preview",
            path="hello.md",
        )
        assert d4.reason == "unoccupied_slot"
        assert d4.approval_mode is ApprovalMode.NONE
        assert d4.approval_outcome is ApprovalOutcome.DENIED


# ============================================
# TestGlobalRootAndConfigRetirement (2 tests)
# The global workspace root and the whole file-backed config surface are
# retired: GEPETTO_WORKSPACE_ROOT is inert, AccessService holds no
# workspace_root, and the service boots and serves with NO service.yaml at all.
# ============================================

class TestGlobalRootAndConfigRetirement:
    """Global-root + config-block retirement guards."""

    def test_global_root_env_is_inert_and_attribute_gone(self, tmp_path, monkeypatch):
        """GEPETTO_WORKSPACE_ROOT points at a fake root, but the per-client
        root still governs: a read inside the client root is allowed, a read
        under the fake env root is rejected as a boundary violation, and the
        service carries no workspace_root attribute (zombie-state guard).
        """
        fake_root = tmp_path / "fake_env_root"
        fake_root.mkdir()
        (fake_root / "decoy.txt").write_text("decoy\n")
        monkeypatch.setenv("GEPETTO_WORKSPACE_ROOT", str(fake_root))

        workspace = _make_workspace(tmp_path)
        _, svc = _make_app(
            tmp_path,
            [_OCCUPIED_EXTERNAL_AUTHORIZED],
            workspace=workspace,
        )

        # Zombie-state guard: the global attribute is gone for good.
        assert not hasattr(svc, "workspace_root")

        # A path inside the per-client root is governed by that root, not
        # by the env var: the read is allowed.
        inside = _route(
            svc,
            client_id="external_1",
            action="read_preview",
            path="sample.txt",
        )
        assert inside.status == "allow"

        # The fake env root is not a valid root: an absolute path under it
        # is rejected as a boundary violation despite the env var being set.
        outside = _route(
            svc,
            client_id="external_1",
            action="read_preview",
            path=str(fake_root / "decoy.txt"),
        )
        assert outside.status == "denied"
        assert outside.reason is not None
        assert "workspace_boundary_violation" in outside.reason

    def test_service_boots_without_service_yaml(self, tmp_path):
        """The service boots cleanly with no service.yaml on disk and serves a
        per-client read end-to-end (BL-132 AP-2A).
        """
        workspace = _make_workspace(tmp_path)
        client, svc = _make_app(
            tmp_path,
            [_OCCUPIED_EXTERNAL_AUTHORIZED],
            workspace=workspace,
        )
        # No fixture wrote one, and nothing created one on construction.
        config_dir = workspace / "config"
        assert not (config_dir / "service.yaml").exists()

        # The file-backed config transport is gone for good (zombie guard):
        # neither the service nor the app carries a config dict any more.
        assert not hasattr(svc, "service_config")
        assert not hasattr(client.app.state, "config")

        # And it actually serves: a read inside the per-client root works.
        decision = _route(
            svc,
            client_id="external_1",
            action="read_preview",
            path="sample.txt",
        )
        assert decision.status == "allow"
