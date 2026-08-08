# ---
# Header_Standard: "V1.4"
# Title: "S1 Health Workspace-Root Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Tests.HealthWorkspaceRoot"
# FilePath: "Gepetto/EC/file_service/tests/test_health_workspace_root.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Covers the AP-2f joint: S1 /health names the caller's OWN governance
#   workspace root for an authenticated worker-self caller and nobody else,
#   S5 preflight lifts exactly that value, and the first user message of a
#   worker run therefore carries the workspace-root line with the real root.
# DocID: "fs-test-health-workspace-root-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.FileService.HttpAdapter"
#   - "Gepetto.EC.WorkerBee.Preflight"
# DependsOn:
#   - "pip:pytest"
#   - "pip:fastapi"
# ---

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
     carrying the real root.

Step 3 reproduces `worker_loop.py`'s assembly rather than importing it, because
the fix must not touch worker-loop control flow. The literal is pinned to
`worker_loop.py` independently by the E3 harness
(`test_workspace_root_line_mirrors_worker_loop`), so a drift there fails that
gate; here it is the *value* that is under test.
"""

from pathlib import Path
from typing import Iterable

import yaml
from fastapi.testclient import TestClient

from Gepetto.EC.file_service.adapters.http_adapter import create_app
from Gepetto.EC.file_service.test_support import (
    TESTCLIENT_ADDR,
    apply_access_migrations,
    seed_ip_bindings,
)
from Gepetto.EC.workerbee.approval_polling import ACCESS_CLIENT_ID
from Gepetto.EC.workerbee.preflight import check_s1_health
from Gepetto.MK.governance.testing import SlotActivation, provision_test_governance_db

# A root that is nothing like the repo root or a temp path, so an assertion
# cannot pass on a coincidence.
WORKSPACE_ROOT = r"D:\AP2F_Root"


def _write_service_yaml(config_dir: Path) -> None:
    cfg = {
        "service": {"name": "Test Access Service", "version": "0.1.0"},
        "sessions": {"timeout_minutes": 240},
        "confirmations": {"default_timeout_minutes": 60},
        "logging": {"level": "INFO"},
        "http": {
            "enabled": True,
            "host": "127.0.0.1",
            "port": 8100,
            "ops": {"enabled": True},
        },
    }
    (config_dir / "service.yaml").write_text(yaml.dump(cfg))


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
    _write_service_yaml(config_dir)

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

    app = create_app(config_dir=str(config_dir), mk_db_path=str(governance_db))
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

    def test_anonymous_health_body_is_unchanged(self, tmp_path):
        # The liveness contract other services poll must not move.
        client = _make_client(tmp_path, [_WORKER_SELF])
        body = client.get("/health").json()
        assert body["status"] == "healthy"
        assert set(body) == {
            "status", "service", "version", "http_enabled", "ip_allowlist_count",
        }
        assert "workspace_root" not in body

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
        """Route preflight's httpx.get at the in-process app."""
        def _get(url, timeout=None, headers=None):
            path = url.split("/", 3)[-1]
            return client.get(f"/{path}", headers=headers or {})
        return _get

    def test_check_s1_health_returns_the_real_root(self, tmp_path, monkeypatch):
        client = _make_client(tmp_path, [_WORKER_SELF])
        monkeypatch.setattr(
            "Gepetto.EC.workerbee.preflight.httpx.get", self._patched_get(client)
        )
        check, workspace_root = check_s1_health("http://127.0.0.1:8100")
        assert check.passed is True
        assert workspace_root == WORKSPACE_ROOT

    def test_preflight_sends_the_worker_identity(self, tmp_path, monkeypatch):
        # Without this header S1 cannot know whose root to name — the exact
        # reason the lift was always None before AP-2f.
        seen: dict = {}
        client = _make_client(tmp_path, [_WORKER_SELF])
        inner = self._patched_get(client)

        def _get(url, timeout=None, headers=None):
            seen.update(headers or {})
            return inner(url, timeout=timeout, headers=headers)

        monkeypatch.setattr("Gepetto.EC.workerbee.preflight.httpx.get", _get)
        check_s1_health("http://127.0.0.1:8100")
        assert seen.get("X-Access-Client-Id") == ACCESS_CLIENT_ID
        assert ACCESS_CLIENT_ID == "internal_2"


# ============================================================================
# 3. Worker side — the first user message carries the line
# ============================================================================


class TestFirstMessageCarriesTheRoot:
    def test_first_user_message_starts_with_the_real_root_line(
        self, tmp_path, monkeypatch
    ):
        client = _make_client(tmp_path, [_WORKER_SELF])
        monkeypatch.setattr(
            "Gepetto.EC.workerbee.preflight.httpx.get",
            TestPreflightLiftsTheRoot()._patched_get(client),
        )
        _check, workspace_root = check_s1_health("http://127.0.0.1:8100")

        # worker_loop.py:186-196, reproduced verbatim.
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

    def test_no_root_means_no_line_and_the_task_still_runs(self):
        # The regression shape: absent root degrades to no line, never to a
        # blank or a literal "None".
        workspace_root = None
        workspace_info = f"The workspace root is: {workspace_root}\n\n" if workspace_root else ""
        prefix = workspace_info + "overview"
        task_content = f"{prefix}\n\n task"
        assert "workspace root" not in task_content
        assert "None" not in task_content
