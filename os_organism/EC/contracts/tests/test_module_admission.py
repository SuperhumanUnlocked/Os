"""Second-shape proof (BL-165 AP-5, H1/AC4): a test-only ``tests/run``
executor is admitted, projected, gated, executed and removed through the
production seams, over COPIES of catalog, manifest, registry, kind map and a
temporary governance DB -- with no adapter or router change for it.

Admission (D4): declare (catalog copy) -> register (executor registry) ->
export descriptors (compose the routers) -> grant (MK). Removal (D4): revoke
every grant -> prove zero references (raw grants, all row kinds) ->
unregister every action -> drop the declaration -> every comparator equals
the pre-admission baseline. The removal refuses while any grant references
the cluster.

The only patched names are environment seams, never a declaration: the MCP
adapter's config root (so its AccessService uses this test's access.db) and
the M2 service's MK store handle (`caller_gate._get_mk_store`, its documented
test seam), as the existing fixtures do.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import sqlite3
import time
from collections.abc import Mapping
from contextlib import closing
from pathlib import Path
from typing import Any, Optional
from unittest.mock import patch

import psutil
import pytest
from fastapi.testclient import TestClient
from fastmcp import Client, FastMCP
from pydantic import BaseModel, Field

from os_organism.EC.contracts import tool_catalog
from os_organism.EC.contracts.capability_manifest import (
    CLUSTER_FILE_ACCESS,
    CLUSTER_OBSERVER_CONTROL,
    MANIFEST,
    build_manifest,
    declared_clusters,
)
from os_organism.EC.contracts.tests.fixtures.run_tests_executor import (
    ACTION,
    CLUSTER,
    RunTestsExecutor,
)
from os_organism.EC.file_service.adapters import mcp_adapter as mcp_module
from os_organism.EC.file_service.adapters.http_adapter import create_app
from os_organism.EC.file_service.adapters.http_endpoints_fileops import (
    STANDARD_REQUEST_MODELS,
    build_router,
)
from os_organism.EC.file_service.file_action_executor import build_file_access_registry
from os_organism.EC.file_service.test_support import (
    TESTCLIENT_ADDR,
    apply_access_migrations,
    seed_ip_bindings,
)
from os_organism.EC.workerbee.tool_executor import execute_tool_call
from os_organism.EC.workerbee.tool_result_projection import llm_tool_content
from os_organism.EC.workerbee.tool_schema import format_openai_tools
from os_organism.M2 import caller_gate, service
from os_organism.M2.flow.operation_router import OperationRouter
from os_organism.M2.policy.capability_gate import (
    descriptors_from_manifest,
    registry_action_kinds,
)
from os_organism.MK.governance.store import MKStore
from os_organism.MK.governance.testing import (
    SlotActivation,
    provision_test_governance_db,
)
from os_organism.MK.governance.tooling import GovernanceTooling

CLIENT = "internal_2"  # the Worker's client: one slot for all three channels
TOOL = "run_tests"
HOLDER = "external_3"  # a bare second row for the reference query
REPO_OS_ORGANISM = Path(__file__).resolve().parents[3]

# The fixture's declaration, in the catalog's own entry shape -- it lives in a
# COPY of the catalog only.
RUN_TESTS_SPEC: dict[str, Any] = {
    "channels": (tool_catalog.WORKER, tool_catalog.MCP),
    "cluster": CLUSTER,
    "special": False,
    "actions": (ACTION,),
    "http_endpoint": "/run_tests",
    "http_method": "POST",
    "governance_fields": ["client_id"],
    "worker_description": "Run a test script inside a workspace and report its exit status.",
    "parameters": {
        "workspace": {"type": "string", "description": "Workspace directory under the client root"},
        "selector": {"type": "string", "description": "Script to run, relative to the workspace",
                     "default": ""},
        "timeout_s": {"type": "integer", "description": "Wall-clock limit in seconds",
                      "default": 60, "minimum": 1, "maximum": 300},
    },
    "required": ["workspace"],
    "mcp_docstring": "Run a test script inside a workspace and report its exit status.",
    "mcp_hint": "write",
}


class RunTestsRequest(BaseModel):
    """The HTTP request model of the fixture route (test copy of the model table)."""

    client_id: Optional[str] = None
    workspace: str
    selector: str = ""
    timeout_s: int = Field(default=60, ge=1, le=300)


TEST_MODELS = {**STANDARD_REQUEST_MODELS, TOOL: RunTestsRequest}

_SCRIPTS = {
    "ok.py": "print('3 passed')\n",
    "fail.py": "import sys\nprint('1 failed')\nsys.exit(1)\n",
    # Starts a grandchild, records its pid, then outlives any short timeout.
    "spawn.py": (
        "import pathlib, subprocess, sys, time\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'],\n"
        "                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
        "pathlib.Path('child.pid').write_text(str(child.pid))\n"
        "time.sleep(120)\n"
    ),
}


# ---------------------------------------------------------------------------
# Composition over copies: admission and removal (D4)
# ---------------------------------------------------------------------------


class ClusterStillReferenced(RuntimeError):
    """The removal operation refused: a grant still references the cluster."""


def grant_references(store: MKStore, cluster: str) -> list[str]:
    """Every client whose STORED grants reference ``cluster`` -- all rows,
    whatever their status or occupancy, read raw. A row whose grants do not
    parse is a reference if its text names the cluster (fail closed: an
    unreadable grant must not let a declaration go)."""
    rows = store.list_raw_grants()
    if rows is None:
        raise RuntimeError("clients.grants is missing: the reference query cannot run")
    refs: list[str] = []
    for client_id, raw in rows:
        if raw is None:
            continue
        try:
            parsed = json.loads(raw)
        except ValueError:
            parsed = None
        if isinstance(parsed, dict):
            if cluster in parsed:
                refs.append(client_id)
        elif cluster in raw:
            refs.append(client_id)
    return refs


def _in_process(send):
    """A TestClient method as the Worker's transport seam. The executor passes
    its network ``timeout``; an in-process call has none to apply (Starlette
    deprecates the argument), so it is dropped here."""
    def call(url, **kwargs):
        kwargs.pop("timeout", None)
        return send(url, **kwargs)
    return call


class World:
    """One S1 composition per channel (HTTP app, MCP adapter) over a temp
    governance DB and access.db, plus the M2 Worker projection, all built
    from the CURRENT catalog copy / manifest / kind map."""

    def __init__(self, tmp: Path) -> None:
        self.root = tmp / "root"
        (self.root / "ws").mkdir(parents=True)
        for name, text in _SCRIPTS.items():
            (self.root / "ws" / name).write_text(text, encoding="utf-8")
        (tmp / "outside").mkdir()
        svc = tmp / "svc"
        (svc / "config").mkdir(parents=True)
        (svc / "data").mkdir()
        self.access_db = svc / "data" / "access.db"
        apply_access_migrations(self.access_db)

        self.gov = provision_test_governance_db(
            tmp, default_workspace_root=self.root, clients=[HOLDER],
            activate=[SlotActivation(slot=CLIENT, display_name="Spark", worker_authorized=True)],
        )
        seed_ip_bindings(self.gov, {CLIENT: ["127.0.0.1"]})
        self.store = MKStore(self.gov)
        self.tooling = GovernanceTooling(self.gov)

        self.app = create_app(svc / "config", mk_db_path=self.gov, data_dir=svc / "data")
        self.http = TestClient(self.app, client=TESTCLIENT_ADDR)
        with patch.object(mcp_module, "Path") as mock_path:
            mock_path.return_value.parent.parent = svc
            self.adapter = mcp_module.MCPAdapter(CLIENT, mk_db_path=self.gov, data_dir=svc / "data")
        self.registries = (
            self.app.state.access_service.executor_registry,
            self.adapter.access_service.executor_registry,
        )

        # Production copies: the starting point is exactly today's declaration.
        self.catalog: dict[str, dict[str, Any]] = dict(tool_catalog._CATALOG)
        self.clusters = frozenset({CLUSTER_FILE_ACCESS, CLUSTER_OBSERVER_CONTROL})
        self._rebuild()

    # -- composition ------------------------------------------------------

    def _rebuild(self, extra_kinds: Optional[Mapping[str, Mapping[str, str]]] = None) -> None:
        self.manifest = build_manifest(self.catalog, clusters=self.clusters)
        self.kinds = {
            **registry_action_kinds(descriptors_from_manifest(self.manifest)),
            **(extra_kinds or {}),
        }
        self.compose()

    def compose(self) -> None:
        """Export the descriptors: both routers recomposed over the copies."""
        self.app.state.operation_router = OperationRouter.compose(
            self.app.state.access_service, channel="http",
            manifest=self.manifest, action_kinds=self.kinds,
        )
        self.adapter.router = OperationRouter.compose(
            self.adapter.access_service, channel="mcp",
            manifest=self.manifest, action_kinds=self.kinds,
        )

    def admit(self, executor: RunTestsExecutor, *, mode: str = "auto") -> None:
        """D4 admission: declare -> register -> export -> grant."""
        self.catalog = {**self.catalog, TOOL: dict(RUN_TESTS_SPEC)}
        self.clusters = self.clusters | {CLUSTER}
        for registry in self.registries:
            registry.register(executor)
        self._rebuild({CLUSTER: {ACTION: "run"}})
        # HTTP: the generated route of the declared tool, no route code of its own.
        self.app.include_router(build_router(self.manifest, TEST_MODELS))
        self.tooling.set_grant(CLIENT, CLUSTER, "run", mode, actor="test_admission")

    def remove_cluster(self, cluster: str) -> None:
        """D4 removal: refuse while referenced; else unregister every action
        of the cluster's executors and drop its declaration."""
        refs = grant_references(self.store, cluster)
        if refs:
            raise ClusterStillReferenced(f"cluster {cluster!r} still granted to {refs}")
        for registry in self.registries:
            for executor in [e for e in registry.executors() if e.cluster == cluster]:
                for action in sorted(executor.actions):
                    if action in registry.actions():
                        registry.unregister(action)
        self.catalog = {n: s for n, s in self.catalog.items() if s["cluster"] != cluster}
        self.clusters = self.clusters - {cluster}
        self._rebuild()

    # -- channels ---------------------------------------------------------

    def call_http(self, **args: Any):
        return self.http.post(f"/{TOOL}", json={"client_id": CLIENT, **args})

    def call_mcp(self, **args: Any) -> dict:
        """A wire call over the whole declared channel (a client spawned
        before a grant changed still lists the tool; the call is gated)."""
        mcp = FastMCP("admission")
        mcp_module.register_tools(
            mcp, self.adapter, mcp_module.channel_tools(self.manifest), manifest=self.manifest)

        async def _call():
            async with Client(mcp) as client:
                return await client.call_tool(TOOL, args, raise_on_error=False)

        result = asyncio.run(_call())
        return json.loads(result.content[0].text)

    def call_worker(self, **args: Any) -> str:
        result = execute_tool_call(
            TOOL, dict(args), "http://testserver", "admission", 100_000,
            post_fn=_in_process(self.http.post), get_fn=_in_process(self.http.get),
            sleep_fn=lambda _s: None,
            tools=tool_catalog.worker_canonical(self.catalog),
        )
        return json.dumps(llm_tool_content(result), sort_keys=True, default=str)

    def mcp_projection(self) -> tuple[str, ...]:
        return self.adapter.projected_tools()

    def worker_projection(self) -> list[str]:
        return service._resolve_worker_tools(self.manifest, action_kinds=self.kinds)

    # -- facts ------------------------------------------------------------

    def started(self) -> bool:
        return (self.root / "ws" / ".run_tests" / "started").exists()

    def approval_records(self) -> dict[str, int]:
        with closing(sqlite3.connect(self.access_db)) as conn:
            return {
                table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                for table in ("sessions", "session_requests", "pending_writes")
            }

    def snapshot(self) -> dict[str, Any]:
        """Every comparator of the composition (AC4 baseline)."""
        mcp_tools = mcp_module.register_tools(
            FastMCP("baseline"), self.adapter, mcp_module.channel_tools(self.manifest),
            manifest=self.manifest)
        http_gate = self.app.state.operation_router.gate
        worker_schema = format_openai_tools(tools=tool_catalog.worker_canonical(self.catalog))
        return {
            "mcp_tools_list": mcp_module.tools_list_projection(mcp_tools),
            "mcp_fingerprint": mcp_module.schema_fingerprint(mcp_tools),
            "mcp_client_projection": self.mcp_projection(),
            "http_routes": sorted(
                (method, route.path)
                for route in build_router(self.manifest, TEST_MODELS).routes
                for method in route.methods
            ),
            "worker_schema_sha": hashlib.sha256(
                json.dumps(worker_schema, sort_keys=True).encode()).hexdigest(),
            "worker_projection": self.worker_projection(),
            "declared_clusters": declared_clusters(self.manifest),
            "registry": [
                (sorted(r.actions()), [id(e) for e in r.executors()]) for r in self.registries
            ],
            "kind_map": {c: dict(k) for c, k in http_gate.projection.kind_map().items()},
            "grant_vocabulary": http_gate.grant_vocabulary(),
            "grant_issues": http_gate.grant_issues(),
            "mk_grants": self.store.list_raw_grants(),
        }


@pytest.fixture
def world(tmp_path, monkeypatch) -> World:
    w = World(tmp_path)
    # The M2 service's MK store seam (test seam by its own docstring).
    monkeypatch.setattr(caller_gate, "_get_mk_store", lambda: w.store)
    return w


def _payload(response) -> dict:
    assert response.status_code == 200, response.text
    return response.json()


# ---------------------------------------------------------------------------
# (a) projected and callable on every channel only with the grant
# ---------------------------------------------------------------------------


def test_a_admitted_shape_is_projected_and_runs_on_every_channel(world: World) -> None:
    assert TOOL not in world.mcp_projection()
    world.admit(RunTestsExecutor())

    assert TOOL in world.mcp_projection()
    assert TOOL in world.worker_projection()
    assert world.app.state.operation_router.serves(ACTION)

    http = _payload(world.call_http(workspace="ws", selector="ok.py"))
    assert http["status"] == "success"
    assert (http["exit"], http["summary"], http["timed_out"]) == (0, "3 passed", False)
    assert isinstance(http["duration_ms"], int)
    assert world.started()

    mcp = world.call_mcp(workspace="ws", selector="fail.py")
    assert (mcp["status"], mcp["exit"], mcp["summary"]) == ("success", 1, "1 failed")

    worker = world.call_worker(workspace="ws", selector="ok.py")
    assert "3 passed" in worker


def test_a_revoked_grant_leaves_every_projection(world: World) -> None:
    world.admit(RunTestsExecutor())
    world.tooling.revoke_grant(CLIENT, CLUSTER, "run", actor="t")

    assert TOOL not in world.mcp_projection()
    assert TOOL not in world.worker_projection()


# ---------------------------------------------------------------------------
# (b) no grant -> denied / cluster_not_granted, nothing runs
# ---------------------------------------------------------------------------


def test_b_without_the_grant_every_channel_is_denied_and_nothing_runs(world: World) -> None:
    world.admit(RunTestsExecutor())
    world.tooling.revoke_grant(CLIENT, CLUSTER, "run", actor="t")
    before = world.approval_records()

    http = world.call_http(workspace="ws", selector="ok.py")
    assert http.status_code == 403
    assert http.json()["reason"] == "cluster_not_granted"

    mcp = world.call_mcp(workspace="ws", selector="ok.py")
    assert (mcp["status"], mcp["reason"]) == ("denied", "cluster_not_granted")

    assert "cluster_not_granted" in world.call_worker(workspace="ws", selector="ok.py")

    assert not world.started()
    assert world.approval_records() == before


# ---------------------------------------------------------------------------
# (c) containment refusal and authorize denial create no record
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("args,reason", [
    ({"workspace": "../outside"}, "workspace_boundary_violation"),
    ({"workspace": "ws", "selector": "ok.py;rm"}, "invalid_path"),
    ({"workspace": "ws", "selector": "missing.py"}, "file_not_found"),
    ({"workspace": "nowhere"}, "path_not_found"),
])
def test_c_containment_refusal_creates_no_record(world: World, args, reason) -> None:
    world.admit(RunTestsExecutor())
    before = world.approval_records()

    response = world.call_http(**args)

    assert response.status_code == 403
    assert response.json()["reason"] == reason
    assert not world.started()
    assert world.approval_records() == before


class _RevokingExecutor(RunTestsExecutor):
    """Revokes the grant while preparing: the grant is gone between precheck
    and authorize (TOCTOU), so the final authorization must deny."""

    def __init__(self, tooling: GovernanceTooling) -> None:
        self._tooling = tooling

    def prepare(self, scope, params, *, action):
        self._tooling.revoke_grant(CLIENT, CLUSTER, "run", actor="toctou")
        return super().prepare(scope, params, action=action)


def test_c_authorize_denial_creates_no_record_and_runs_nothing(world: World) -> None:
    world.admit(_RevokingExecutor(world.tooling))
    before = world.approval_records()

    response = world.call_http(workspace="ws", selector="ok.py")

    assert response.status_code == 403
    assert response.json()["reason"] == "cluster_not_granted"
    assert not world.started()
    assert world.approval_records() == before


# ---------------------------------------------------------------------------
# (d) the timeout kills the whole process tree
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("platform", ["nt", "posix"])
def test_d_timeout_kills_the_process_tree(world: World, platform: str) -> None:
    if os.name != platform:
        pytest.skip(f"tree-kill branch for {platform!r}; this host runs {os.name!r}")
    world.admit(RunTestsExecutor())

    body = _payload(world.call_http(workspace="ws", selector="spawn.py", timeout_s=3))

    assert body["timed_out"] is True
    assert body["summary"] == "timed out after 3s"
    pid_file = world.root / "ws" / "child.pid"
    assert pid_file.exists(), "the run never reached its grandchild"
    grandchild = int(pid_file.read_text())
    deadline = time.monotonic() + 10
    while psutil.pid_exists(grandchild) and time.monotonic() < deadline:
        try:
            if psutil.Process(grandchild).status() == psutil.STATUS_ZOMBIE:
                break
        except psutil.NoSuchProcess:
            break
        time.sleep(0.2)
    alive = psutil.pid_exists(grandchild)
    if alive:
        try:
            alive = psutil.Process(grandchild).status() != psutil.STATUS_ZOMBIE
        except psutil.NoSuchProcess:
            alive = False
    assert not alive, f"grandchild {grandchild} survived the timeout"
    assert not (world.root / "ws" / ".run_tests" / "finished").exists()


# ---------------------------------------------------------------------------
# (e) removal in the D4 order restores the baseline; refused while referenced
# ---------------------------------------------------------------------------


def test_e_removal_refuses_while_referenced_then_restores_the_baseline(world: World) -> None:
    baseline = world.snapshot()
    baseline_manifest = world.manifest
    assert baseline_manifest == MANIFEST

    world.admit(RunTestsExecutor())
    admitted = world.snapshot()
    assert admitted != baseline
    assert _payload(world.call_http(workspace="ws", selector="ok.py"))["exit"] == 0

    with pytest.raises(ClusterStillReferenced):
        world.remove_cluster(CLUSTER)
    assert world.app.state.operation_router.serves(ACTION)  # nothing was removed

    # D4: revoke every grant -> zero references -> unregister -> drop.
    world.tooling.revoke_grant(CLIENT, CLUSTER, "run", actor="t")
    assert grant_references(world.store, CLUSTER) == []
    world.remove_cluster(CLUSTER)

    after = world.snapshot()
    assert after == baseline
    assert world.manifest == baseline_manifest
    assert TOOL not in world.mcp_projection() and TOOL not in world.worker_projection()
    assert after["grant_issues"] == []  # conformance green
    # The fixture route still mounted on this app now dispatches nowhere.
    assert not world.app.state.operation_router.serves(ACTION)
    late = world.call_http(workspace="ws", selector="ok.py")
    assert (late.status_code, late.json()["reason"]) == (403, "unknown_action")


@pytest.mark.parametrize("row_kind", ["inactive_client", "unreadable_grants", "empty_kinds"])
def test_e_every_row_kind_counts_as_a_reference(world: World, row_kind: str) -> None:
    world.admit(RunTestsExecutor())
    world.tooling.revoke_grant(CLIENT, CLUSTER, "run", actor="t")
    assert grant_references(world.store, CLUSTER) == []

    holder = HOLDER
    with closing(sqlite3.connect(world.gov)) as conn:
        grants = {
            "inactive_client": json.dumps({CLUSTER: {"run": "auto"}}),
            "unreadable_grants": '{"tests": {"run": "auto"',  # truncated JSON
            "empty_kinds": json.dumps({CLUSTER: {}}),
        }[row_kind]
        conn.execute("UPDATE clients SET grants = ? WHERE client_id = ?", (grants, holder))
        if row_kind == "inactive_client":
            conn.execute("UPDATE clients SET status = 'inactive' WHERE client_id = ?", (holder,))
        conn.commit()

    assert grant_references(world.store, CLUSTER) == [holder]
    with pytest.raises(ClusterStillReferenced):
        world.remove_cluster(CLUSTER)



# ---------------------------------------------------------------------------
# (f) production holds nothing of the second shape
# ---------------------------------------------------------------------------


def test_f_production_declares_registers_and_imports_nothing_of_it() -> None:
    # The production vocabulary: file_access and (BL-192 AP-6b) observer_control.
    assert declared_clusters() == ("file_access", "observer_control")
    assert CLUSTER not in {spec["cluster"] for spec in tool_catalog._CATALOG.values()}
    assert TOOL not in MANIFEST and build_manifest() == MANIFEST
    production = build_file_access_registry(object(), object())  # type: ignore[arg-type]
    assert {e.cluster for e in production.executors()} == {"file_access"}
    assert ACTION not in production.actions()

    offenders = []
    for path in REPO_OS_ORGANISM.rglob("*.py"):
        parts = set(path.relative_to(REPO_OS_ORGANISM).parts)
        if "tests" in parts or ".venv" in parts or "__pycache__" in parts:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if "run_tests_executor" in text or "RunTestsExecutor" in text:
            offenders.append(str(path))
    assert offenders == []
    contracts_init = (REPO_OS_ORGANISM / "EC" / "contracts" / "__init__.py").read_text(encoding="utf-8")
    assert contracts_init.strip() == ""


# ---------------------------------------------------------------------------
# (g) non-auto modes are refused with today's token, nothing runs (F165-06)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("mode", ["session", "confirmation"])
def test_g_non_auto_grant_is_refused_and_runs_nothing(world: World, mode: str) -> None:
    world.admit(RunTestsExecutor(), mode=mode)
    before = world.approval_records()

    response = world.call_http(workspace="ws", selector="ok.py")

    assert response.status_code == 400
    assert response.json()["failure_class"] == "unsupported_action"
    assert not world.started()
    assert world.approval_records() == before
