# ---
# Header_Standard: "V1.4"
# Title: "Ops Endpoint Authorization Tests"
# DocType: "Test"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Tests.OpsAuthz"
# FilePath: "Gepetto/EC/file_service/tests/test_ops_authz.py"
# Layer: "Presentation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Test matrix for the BL-046 Slice 1 C-3 / Q3-B authorization gate:
#   /ops/* routes are authorized via MKStore.governance_authorized,
#   checked centrally in extract_and_validate_ops_client. Covers all 4
#   Ops router families (clients, pending, workspace, sessions) plus the
#   Actor!=Actor invariant regression.
# Version: "1.0.0"
# DocID: "f0a1b2c3d4e5f60718293a4b5c6d7e8f"
# Visibility: "Visible"
# DependsOn:
#   - "pip:pytest@7.4.3"
#   - "pip:fastapi@0.104.1"
# ---

"""
Ops Endpoint Authorization Tests (BL-046 Slice 1 C-3 / DR-4)

The central helper extract_and_validate_ops_client gates every /ops/*
router family. These tests verify the gate works end-to-end via the
FastAPI test client against a real AccessService backed by an ephemeral
governance.db.

Matrix:
    1.  /ops/clients GET   authorized   -> 200 + all 7 slots
    2.  /ops/clients GET   unauthorized -> 403 (governance_authorized=0)
    3.  /ops/clients PUT   authorized   -> 200 + set_approval applied
    4.  /ops/clients PUT   unauthorized -> 403
    5.  unoccupied_slot caller          -> 403 (Layer-3 negative case)
    6.  /ops/pending GET   unauthorized -> 403 (M2/flow router covered)
    7.  Actor!=Actor still enforced (rename regression)
    8.  /ops/workspace GET unauthorized -> 403 (M2/boundary router covered)
    9.  /ops/sessions  GET unauthorized -> 403 (M2/identity router covered)
    10. /ops/* across all 4 routers, authorized caller -> not 403

Fixture strategy: each test builds its own AccessService via the shared
_make_app() helper. The helper accepts a list of SlotActivation objects
so each test seeds the exact governance state it needs. ip_client_binding
is pinned to 127.0.0.1 -> [internal_0, internal_2, external_1] so that
any of those slots may be used as caller without IP-binding noise.
"""

import json
from pathlib import Path
from typing import Iterable

import yaml
from fastapi.testclient import TestClient

from Gepetto.EC.file_service.adapters.http_adapter import create_app
from Gepetto.MK.governance.testing import make_test_governance_db, SlotActivation


# ============================================
# Test Helpers
# ============================================

def _write_service_yaml(config_dir: Path, workspace: Path) -> None:
    """Write a minimal service.yaml suitable for /ops/* tests.

    ip_client_binding allows the three slot IDs that tests use as callers
    (internal_0 = admin, internal_2 = local, external_1 = external) on
    the loopback IP. ops.enabled = True so all routers mount.

    TestClient sends requests from 'testclient' (sometimes resolved as
    127.0.0.1 by the IP allowlist middleware). Both must be in allowed_ips.
    """
    cfg = {
        "service": {"name": "Test Access Service", "version": "0.1.0"},
        "workspace": {"root": str(workspace)},
        "sessions": {"timeout_minutes": 240},
        "confirmations": {"default_timeout_minutes": 60},
        "logging": {
            "audit_log_path": "data/access_log.jsonl",
            "level": "INFO",
            "audit": {"store_absolute_paths": False},
        },
        "http": {
            "enabled": True,
            "host": "127.0.0.1",
            "port": 8100,
            "allowed_ips": ["127.0.0.1", "testclient"],
            "ip_client_binding": {
                "127.0.0.1": ["internal_0", "internal_2", "external_1"],
                "testclient": ["internal_0", "internal_2", "external_1"],
            },
            "ops": {
                "enabled": True,
            },
            "mcp": {"enabled": False},
        },
    }
    (config_dir / "service.yaml").write_text(yaml.dump(cfg))


def _write_zones_yaml(policies_dir: Path) -> None:
    """Write a permissive zones.yaml so policy evaluation does not interfere."""
    zones = {
        "zones": [
            {
                "name": "default",
                "path_prefix": "",
                "priority": 0,
                "policies": {
                    "external": {"read": "allow", "write": "require_confirmation"},
                    "local_remote": {"read": "allow", "write": "allow"},
                    "admin": {"read": "allow", "write": "allow"},
                },
            }
        ]
    }
    (policies_dir / "zones.yaml").write_text(yaml.dump(zones))


def _make_app(
    tmp_path: Path,
    activations: Iterable[SlotActivation],
) -> TestClient:
    """Build a FastAPI TestClient against an ephemeral AccessService.

    Each call produces a fresh workspace, fresh config, fresh governance.db
    and a fresh FastAPI app via the canonical create_app factory. Test
    isolation is per-call.
    """
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "sample.txt").write_text("hello\n")

    config_dir = workspace / "config"
    config_dir.mkdir()
    policies_dir = workspace / "policies"
    policies_dir.mkdir()
    (workspace / "data").mkdir()

    _write_service_yaml(config_dir, workspace)
    _write_zones_yaml(policies_dir)

    governance_db = make_test_governance_db(
        tmp_path,
        default_workspace_root=workspace,
        activate=list(activations),
    )

    app = create_app(
        config_dir=str(config_dir),
        policies_dir=str(policies_dir),
        mk_db_path=str(governance_db),
    )
    return TestClient(app)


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
    policy_role="local_remote",
    governance_authorized=True,
)
_OCCUPIED_LOCAL_UNAUTHORIZED = SlotActivation(
    slot="internal_2",
    display_name="Spark",
    policy_role="local_remote",
    governance_authorized=False,
)


# ============================================
# Tests 1-2: /ops/clients GET authz
# ============================================

class TestOpsClientsGetAuthz:
    """GET /ops/clients gate via governance_authorized."""

    def test_ops_clients_get_authorized(self, tmp_path):
        """Authorized caller -> 200 with all 7 slots projected as DTOs."""
        client = _make_app(tmp_path, [_AUTHORIZED_ADMIN])
        resp = client.get(
            "/ops/clients",
            headers={"X-Access-Client-Id": "internal_0"},
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["status"] == "success"
        assert len(body["clients"]) == 7  # All 7 slots, no filter
        # BL-051 AP-6: DTO is GovernanceClientDTO (trust + boundary only).
        # Runtime fields (active_profile_id, max_lines, allow_full_file)
        # remain excluded; AP-6 additionally drops *_authorized fields and
        # adds the computed `is_bound` plus per-client `workspace_root`.
        first = body["clients"][0]
        # Present:
        assert "client_id" in first
        assert "display_name" in first
        assert "client_type" in first
        assert "read_auto_approve" in first
        assert "write_auto_approve" in first
        assert "workspace_root" in first
        assert "is_bound" in first  # computed field surfaces in model_dump()
        # Absent (excluded by AP-6 GovernanceClientDTO contract):
        assert "governance_authorized" not in first
        assert "policy_role" not in first
        assert "max_lines" not in first
        assert "active_profile_id" not in first

    def test_ops_clients_get_unauthorized(self, tmp_path):
        """governance_authorized=False -> 403 not_governance_authorized."""
        client = _make_app(tmp_path, [_OCCUPIED_LOCAL_UNAUTHORIZED])
        resp = client.get(
            "/ops/clients",
            headers={"X-Access-Client-Id": "internal_2"},
        )
        assert resp.status_code == 403, resp.text
        assert resp.json()["reason"] == "not_governance_authorized"


# ============================================
# Tests 3-4: /ops/clients PUT authz
# ============================================

class TestOpsClientsPutAuthz:
    """PUT /ops/clients/{slot_id} gate + set_approval wiring."""

    def test_ops_clients_put_authorized(self, tmp_path):
        """Authorized caller -> 200 + set_approval persisted to MKStore."""
        client = _make_app(
            tmp_path,
            [_AUTHORIZED_ADMIN, _OCCUPIED_LOCAL_AUTHORIZED],
        )
        resp = client.put(
            "/ops/clients/internal_2",
            json={"read_auto_approve": True, "write_auto_approve": True},
            headers={"X-Access-Client-Id": "internal_0"},
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["status"] == "success"
        assert body["slot_id"] == "internal_2"
        assert body["updated"] == {
            "read_auto_approve": True,
            "write_auto_approve": True,
        }

        # Verify persistence: GET must reflect the update
        get_resp = client.get(
            "/ops/clients",
            headers={"X-Access-Client-Id": "internal_0"},
        )
        target = next(
            c for c in get_resp.json()["clients"] if c["client_id"] == "internal_2"
        )
        assert target["read_auto_approve"] is True
        assert target["write_auto_approve"] is True

    def test_ops_clients_put_unauthorized(self, tmp_path):
        """governance_authorized=False caller -> 403, no write occurs."""
        client = _make_app(tmp_path, [_OCCUPIED_LOCAL_UNAUTHORIZED])
        resp = client.put(
            "/ops/clients/internal_2",
            json={"read_auto_approve": True},
            headers={"X-Access-Client-Id": "internal_2"},
        )
        assert resp.status_code == 403, resp.text
        assert resp.json()["reason"] == "not_governance_authorized"


# ============================================
# Test 5: Layer-3 negative case (unoccupied caller slot)
# ============================================

class TestOpsAuthzNegativeCases:
    """Layer-3 negative case: caller is a valid slot but unoccupied.

    The unknown_client branch is defense-in-depth and unreachable in
    production given the 7-row seed invariant; it is therefore not
    covered by an integration test. unoccupied_slot is reachable: any
    of the 7 slots may be missing a display_name in real life.
    """

    def test_unoccupied_caller_slot_returns_403(self, tmp_path):
        """Caller IS a valid slot ID but display_name IS NULL -> 403.

        external_1 is in the IP binding, but with no SlotActivation it
        stays at seed defaults: display_name=NULL. Layer 3 must reject.
        """
        client = _make_app(tmp_path, [_AUTHORIZED_ADMIN])
        resp = client.get(
            "/ops/clients",
            headers={"X-Access-Client-Id": "external_1"},
        )
        assert resp.status_code == 403, resp.text
        assert resp.json()["reason"] == "unoccupied_slot"


# ============================================
# Test 6: /ops/pending GET unauthorized (M2/flow router)
# ============================================

class TestOpsPendingAuthz:
    """M2/flow router /ops/pending/* inherits the central authz gate."""

    def test_ops_pending_unauthorized_returns_403(self, tmp_path):
        """governance_authorized=False -> 403 for /ops/pending GET."""
        client = _make_app(tmp_path, [_OCCUPIED_LOCAL_UNAUTHORIZED])
        resp = client.get(
            "/ops/pending",
            headers={"X-Access-Client-Id": "internal_2"},
        )
        assert resp.status_code == 403, resp.text
        assert resp.json()["reason"] == "not_governance_authorized"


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
# Test 8: /ops/workspace GET unauthorized (M2/boundary router)
# ============================================

class TestOpsWorkspaceAuthz:
    """M2/boundary router /ops/workspace/* inherits the central authz gate."""

    def test_ops_workspace_unauthorized_returns_403(self, tmp_path):
        """governance_authorized=False -> 403 for /ops/workspace/current."""
        client = _make_app(tmp_path, [_OCCUPIED_LOCAL_UNAUTHORIZED])
        resp = client.get(
            "/ops/workspace/current",
            headers={"X-Access-Client-Id": "internal_2"},
        )
        assert resp.status_code == 403, resp.text
        assert resp.json()["reason"] == "not_governance_authorized"


# ============================================
# Test 9: /ops/sessions GET unauthorized (M2/identity router)
# ============================================

class TestOpsSessionsAuthz:
    """M2/identity router /ops/sessions/* inherits the central authz gate."""

    def test_ops_sessions_unauthorized_returns_403(self, tmp_path):
        """governance_authorized=False -> 403 for /ops/sessions/list."""
        client = _make_app(tmp_path, [_OCCUPIED_LOCAL_UNAUTHORIZED])
        resp = client.get(
            "/ops/sessions/list",
            headers={"X-Access-Client-Id": "internal_2"},
        )
        assert resp.status_code == 403, resp.text
        assert resp.json()["reason"] == "not_governance_authorized"


# ============================================
# Test 10: All 4 routers, authorized happy path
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

        # /ops/workspace/current (M2/boundary) -> not 403 from authz
        r3 = client.get("/ops/workspace/current", headers=headers)
        assert r3.status_code != 403, f"/ops/workspace/current blocked by authz: {r3.text}"

        # /ops/sessions/list (M2/identity) -> not 403 from authz
        r4 = client.get("/ops/sessions/list", headers=headers)
        assert r4.status_code != 403, f"/ops/sessions/list blocked by authz: {r4.text}"
