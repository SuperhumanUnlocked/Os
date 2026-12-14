"""The workspace-root injection chain, end to end.

Before AP-2f this chain was broken at its first joint: `preflight.check_s1_health`
read a `workspace_root` key that S1's /health never emitted, so the value was
structurally always None and the line was never injected — while the system
prompt promised a root "provided at task start".

Three things are pinned here, in order:

  1. S1 side — /health carries `workspace_root` ONLY for an authenticated
     worker-self caller, and it is that client's own governance boundary.
  2. The joint — the real `check_s1_health` lifts it through the real app.
  3. Worker side — the assembled first user message starts with the root line
     carrying the real root (asserted on the lifted value in section 2).

Step 3 reproduces `worker_loop.py`'s assembly rather than importing it, because
the fix must not touch worker-loop control flow. The literal is pinned to
`worker_loop.py` independently by the E3 harness
(`test_workspace_root_line_mirrors_worker_loop`), so a drift there fails that
gate; here it is the *value* that is under test.
"""

import json
from pathlib import Path
from typing import Iterable

import pytest
from fastapi.testclient import TestClient

from os_organism.EC.file_service.adapters.http_adapter import create_app
from os_organism.EC.file_service.test_support import (
    TESTCLIENT_ADDR,
    apply_access_migrations,
    seed_anchor_binding,
    seed_ip_bindings,
)
from os_organism.EC.workerbee.approval_polling import ACCESS_CLIENT_ID
from os_organism.EC.workerbee.preflight import check_s1_health
from os_organism.MK.governance.testing import (
    SlotActivation,
    provision_test_governance_db,
)
from os_organism.persistence import state_root

pytestmark = [
    pytest.mark.os_organism_proof("s1.workspace_root_isolation.oracle"),
    pytest.mark.os_organism_proof("m2.routing.wiring"),
]

# A root that is nothing like the repo root or a temp path, so an assertion
# cannot pass on a coincidence.
WORKSPACE_ROOT = r"D:\AP2F_Root"


def _make_client(
    tmp_path: Path,
    activations: Iterable[SlotActivation],
    workspace_root: str = WORKSPACE_ROOT,
    ip_bindings: dict[str, list[str]] | None = None,
) -> TestClient:
    """A fresh app over a fresh ephemeral governance.db. Never the live DB."""
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    config_dir = workspace / "config"
    config_dir.mkdir()
    (workspace / "data").mkdir()
    apply_access_migrations(workspace / "data" / "access.db")
    # No service.yaml: AccessService has no file-backed config (BL-132 AP-2A).

    governance_db = provision_test_governance_db(
        tmp_path,
        default_workspace_root=workspace_root,
        clients=["internal_1", "internal_2", "internal_3"],
        activate=list(activations),
    )
    seed_ip_bindings(governance_db, ip_bindings or {
        "internal_0": ["127.0.0.1"],
        "internal_1": ["127.0.0.1"],
        "internal_2": ["127.0.0.1"],
        "internal_3": ["127.0.0.1"],
    })

    app = create_app(config_dir=str(config_dir), mk_db_path=str(governance_db), data_dir=workspace / "data")
    return TestClient(app, client=TESTCLIENT_ADDR)


_WORKER_SELF = SlotActivation(
    slot="internal_2", display_name="Spark", worker_authorized=True,
)
_NON_WORKER = SlotActivation(
    slot="internal_1", display_name="Plain", worker_authorized=False,
)


# ============================================================================
# 1. S1 side — who gets the key
# ============================================================================


class TestHealthWorkspaceRoot:
    def test_worker_self_caller_gets_its_own_root(self, tmp_path):
        client = _make_client(tmp_path, [_WORKER_SELF])
        resp = client.get("/health", headers={"X-Access-Client-Id": "internal_2"})
        assert resp.status_code == 200
        assert resp.json()["workspace_root"] == WORKSPACE_ROOT

    @pytest.mark.tier_b
    def test_anonymous_health_body_is_unchanged(self, tmp_path):
        # The liveness contract other services poll must not move.
        client = _make_client(tmp_path, [_WORKER_SELF])
        resp = client.get("/health")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "healthy"
        assert set(body) == {
            "status", "service", "version", "http_enabled", "ip_allowlist_count",
        }
        assert "workspace_root" not in body

    @pytest.mark.parametrize("case, label", [
        ("release", " exact-tag+1 "),
        ("checkout", "development"),
        ("plain", "unknown"),
        ("damaged", "unknown"),
        ("unsafe", "unknown"),
    ])
    def test_health_version_is_the_own_release_label(self, tmp_path, monkeypatch, case, label):
        """F205-48: `version` keeps its key and string type; its value is the
        executing code's own-release label (`state_root.release_label`), the
        same string as OpenAPI `info.version`. Only an isolated own root is
        read (foreign configuration: test_state_root / test_api_release)."""
        own = tmp_path / "own"
        own.mkdir()
        assert not state_root._inside_vcs_tree(own.resolve())
        doc = {
            "schema_version": 1, "tag": label if case == "release" else "bad\nline",
            "commit": "a" * 40, "source_digest": "sha256:" + "b" * 64,
            "tree_digest": "sha256:" + "c" * 64, "lock_digest": "sha256:" + "d" * 64,
            "python": "3.14.0", "uv_version": "0.9.0", "materializer_version": "1",
            "caddy": {"version": "2.8.4", "sha256": "e" * 64},
            "venv_digest": "sha256:" + "f" * 64, "rehearsal": False,
            "materialized_at": "2026-11-29T00:00:00Z",
        }
        if case in ("release", "unsafe"):
            (own / "release.json").write_text(json.dumps(doc), encoding="utf-8")
        elif case == "checkout":
            (own / ".git").mkdir()
        elif case == "damaged":
            (own / ".git").mkdir()
            (own / "release.json").write_text("{", encoding="utf-8")
        monkeypatch.setattr(state_root, "_code_root", lambda: own)
        client = _make_client(tmp_path, [_WORKER_SELF])
        body = client.get("/health").json()
        assert set(body) == {
            "status", "service", "version", "http_enabled", "ip_allowlist_count",
        }
        assert body["version"] == label
        assert client.get("/openapi.json").json()["info"]["version"] == label

    @pytest.mark.tier_b
    def test_ip_allowlist_count_counts_only_ip_bindings(self, tmp_path):
        # A process_anchor binding is not an allowlist entry.
        client = _make_client(tmp_path, [_WORKER_SELF])
        seed_anchor_binding(
            client.app.state.access_service.mk_store.db_path, "internal_3", "anchor-x",
        )
        body = client.get("/health").json()
        assert body["ip_allowlist_count"] == 3

    def test_non_worker_authorized_caller_gets_no_key(self, tmp_path):
        client = _make_client(tmp_path, [_WORKER_SELF, _NON_WORKER])
        body = client.get("/health", headers={"X-Access-Client-Id": "internal_1"}).json()
        assert body["status"] == "healthy"
        assert "workspace_root" not in body

    def test_unknown_client_gets_no_key_and_health_still_passes(self, tmp_path):
        # Fail-soft: a bad header must never make S1 look unhealthy.
        client = _make_client(tmp_path, [_WORKER_SELF])
        resp = client.get("/health", headers={"X-Access-Client-Id": "internal_9"})
        assert resp.status_code == 200
        assert resp.json()["status"] == "healthy"
        assert "workspace_root" not in resp.json()

    def test_caller_from_an_unbound_ip_gets_no_key(self, tmp_path):
        # IP binding is a real layer here, not decoration: internal_2 is
        # worker_authorized but bound to a different address.
        client = _make_client(
            tmp_path, [_WORKER_SELF],
            ip_bindings={"internal_0": ["127.0.0.1"], "internal_2": ["10.9.9.9"]},
        )
        body = client.get("/health", headers={"X-Access-Client-Id": "internal_2"}).json()
        assert body["status"] == "healthy"
        assert "workspace_root" not in body

    def test_key_tracks_governance_not_a_constant(self, tmp_path):
        # A second app with a different governance root must report that root —
        # proves the value is read from MK governance per request.
        other = r"D:\Some_Other_Root"
        client = _make_client(tmp_path, [_WORKER_SELF], workspace_root=other)
        body = client.get("/health", headers={"X-Access-Client-Id": "internal_2"}).json()
        assert body["workspace_root"] == other


# ============================================================================
# 2. The joint — the real preflight read, through the real app
# ============================================================================


class TestPreflightLiftsTheRoot:
    def _patched_get(self, client: TestClient):
        """Route preflight's httpx2.get at the in-process app."""
        def _get(url, timeout=None, headers=None):
            path = url.split("/", 3)[-1]
            return client.get(f"/{path}", headers=headers or {})
        return _get

    def test_check_s1_health_returns_the_real_root(self, tmp_path, monkeypatch):
        client = _make_client(tmp_path, [_WORKER_SELF])
        monkeypatch.setattr(
            "os_organism.EC.workerbee.preflight.httpx2.get", self._patched_get(client)
        )
        check, workspace_root = check_s1_health("http://127.0.0.1:8100")
        assert check.passed is True
        assert workspace_root == WORKSPACE_ROOT

        # 3. Worker side: worker_loop.py:152-162, reproduced verbatim.
        workspace_info = ""
        if workspace_root:
            workspace_info = f"The workspace root is: {workspace_root}\n\n"
        pre_task_context = "Gepetto OS — Architecture Snapshot"
        task = "List the workerbee directory."
        prefix = workspace_info + (pre_task_context or "")
        task_content = f"{prefix}\n\n{task}" if prefix else task

        assert task_content.startswith(f"The workspace root is: {WORKSPACE_ROOT}\n\n")
        assert pre_task_context in task_content
        assert task_content.endswith(task)

    def test_preflight_sends_the_worker_identity(self, tmp_path, monkeypatch):
        # Without this header S1 cannot know whose root to name — the exact
        # reason the lift was always None before AP-2f.
        seen: dict = {}
        client = _make_client(tmp_path, [_WORKER_SELF])
        inner = self._patched_get(client)

        def _get(url, timeout=None, headers=None):
            seen.update(headers or {})
            return inner(url, timeout=timeout, headers=headers)

        monkeypatch.setattr("os_organism.EC.workerbee.preflight.httpx2.get", _get)
        check_s1_health("http://127.0.0.1:8100")
        assert seen.get("X-Access-Client-Id") == ACCESS_CLIENT_ID
        assert ACCESS_CLIENT_ID == "internal_2"
