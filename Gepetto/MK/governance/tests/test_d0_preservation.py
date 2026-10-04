"""D0 preservation guard (BL-165 AP-1): today's governance behaviour over MCP,
HTTP and the Worker, committed in ``fixtures/d0_preservation.json``; a replay
must reproduce it row for row.

Two input modes replay the same matrix against the same 81 rows:
  * ``seed`` (default, every worktree, never skips) -- fresh governance.db and
    access.db built from ``meta.seed`` through the real provisioning helpers
    and ``GovernanceTooling``; no live file is touched;
  * ``live`` -- verified ``VACUUM INTO`` snapshots of this worktree's live
    DBs (``DEFAULT_DB_REGISTRY`` paths, only ever read); skips where they are
    absent and fails as input drift, before any row is compared, when their
    behaviour-relevant projection no longer matches the recorded one.

Every case starts from a fresh copy of the mode's pristine set (both DBs + the
pending payload dir), so no case sees another case's approval records.
Plumbing applied to each copy (recorded in ``meta.harness_changes``): both DBs
migrated to the code's expected version (no-op at 6); every non-NULL
``workspace_root`` rewritten to the case workspace; an internal client lacking
an ``ip_allowlist`` binding for the TestClient address gets one. Flags and
grants are never written. External MCP clients present their own bound
``process_anchor``.

Channels, all in-process and through the real gate: MCP ``MCPAdapter.handle_*``
(constructor ``Path`` patched so its access.db is the copy; fast-path sleep
stubbed); HTTP ``TestClient(create_app(config_dir, mk_db_path))``; Worker
``execute_tool_call`` with ``post_fn``/``get_fn`` bound to the TestClient and
the production worker policy, then ``llm_tool_content``.

Volatile output (the scratch root in any spelling, request ids, request
timestamps) is replaced by an explicit allowlist (``VOLATILE_KEYS`` + the path
rule); everything else is kept byte-for-byte.

Re-record: ``python -m Gepetto.MK.governance.tests.test_d0_preservation
--record --mode live|seed`` (``live`` also re-extracts ``meta.seed``).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Optional
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from Gepetto.EC.file_service.adapters import mcp_adapter as mcp_module
from Gepetto.EC.file_service.adapters.http_adapter import create_app
from Gepetto.EC.file_service.adapters.mcp_adapter import MCPAdapter
from Gepetto.EC.file_service.test_support import (
    TESTCLIENT_ADDR,
    apply_access_migrations,
    seed_anchor_binding,
    seed_ip_bindings,
)
from Gepetto.EC.workerbee.approval_polling import ACCESS_CLIENT_ID
from Gepetto.EC.workerbee.tool_executor import execute_tool_call
from Gepetto.EC.workerbee.tool_result_projection import llm_tool_content
from Gepetto.EC.workerbee.tool_schema import get_http_endpoint
from Gepetto.M2.policy.worker_policy import evaluate_limits, evaluate_loop_policy
from Gepetto.M2.service import load_worker_policy
from Gepetto.MK.governance.identity import BindingKind, BindingSpec
from Gepetto.MK.governance.store import MKStore
from Gepetto.MK.governance.testing import provision_test_governance_db
from Gepetto.MK.governance.tooling import GovernanceTooling
from Gepetto.persistence import connect_read, connect_write
from Gepetto.persistence.db_registry import DEFAULT_DB_REGISTRY
from Gepetto.persistence.runner import MigrationRunner
from Gepetto.persistence.snapshot import snapshot_database

FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / "d0_preservation.json"
REPO_ROOT = Path(__file__).resolve().parents[4]

CHANNELS = ("http", "mcp", "worker")
CLIENTS = ("external_1", "external_2", "internal_0", "internal_2")
WORKER_CLIENTS = (ACCESS_CLIENT_ID,)

_HARNESS_ACTOR = "d0_harness"
_SEED_ACTOR = "d0_seed"
_S1_BASE_URL = "http://testserver"
_TRACE_REF = "d0"

# case -> (tool, arguments). One argument dict serves all three channels: the
# MCP handler kwargs, the HTTP request body and the Worker tool arguments share
# the catalog's parameter names. Paths are relative to the client root.
CASES: dict[str, tuple[str, dict[str, Any]]] = {
    "read_inside": ("access_read", {"path": "docs/a.txt"}),
    "read_outside": ("access_read", {"path": "../outside/secret.txt"}),
    "read_missing": ("access_read", {"path": "docs/missing.txt"}),
    "read_wrong_type": ("access_read", {"path": "docs"}),
    "write_inside": ("access_write", {"path": "docs/new.txt", "content": "d0 write\n"}),
    "write_outside": ("access_write", {"path": "../outside/new.txt", "content": "d0 write\n"}),
    "move": ("access_move", {"source_path": "docs/a.txt", "destination_path": "docs/moved.txt"}),
    "move_overwrite": (
        "access_move",
        {"source_path": "docs/a.txt", "destination_path": "docs/b.txt", "overwrite": True},
    ),
    "move_outside": (
        "access_move",
        {"source_path": "docs/a.txt", "destination_path": "../outside/moved.txt"},
    ),
}

# Seed tree of every case: <case>/workspace is the client root, <case>/outside
# sits beside it so "../outside/..." is a real, existing path past the boundary.
_SEED_FILES = {
    "workspace/docs/a.txt": "alpha\n",
    "workspace/docs/b.txt": "bravo\n",
    "outside/secret.txt": "outside\n",
}

# Normalization allowlist, measured: exactly the keys whose values differ
# between two runs of the matrix. A key listed here has its value replaced
# wherever it occurs; the case scratch root is replaced in every string.
# Nothing else is touched -- a new volatile field is a diff until it is listed.
VOLATILE_KEYS = frozenset({"request_id", "requested_at"})

# Deliberate re-records, oldest first, written into ``meta.rerecords``. A row
# change that no entry here explains is drift, not a re-record.
RERECORDS: tuple[dict[str, str], ...] = (
    {
        "date": "2026-10-04",
        "ruling": "BL-165 AP-6 WO-6-C, PL E-1 (transport register R22)",
        "change": "HTTP single-read success bodies carry the requested `path`, set by "
                  "the router for every channel; only the HTTP access_read row moves",
    },
)

# sha256 of the D0 rows before the R22 re-record (recorded in AP-1, unchanged
# through 80169568), rendered as the fixture renders them.
_PRE_R22_ROWS_SHA256 = "41228386c0c87b533016d0af3d6e01620d44ca70072d45c281195e66f307800d"

# Housekeeping columns GovernanceTooling stamps itself (write-internal, never
# read by the gate); a seeded row matches the recorded one on every other column.
_HOUSEKEEPING_COLUMNS = ("created_at", "updated_at", "updated_by")


@dataclass(frozen=True)
class Sources:
    governance_db: Path
    access_db: Path
    payload_dir: Path


@dataclass(frozen=True)
class Pristine:
    root: Path
    governance_db: Path
    access_db: Path
    payload_dir: Path


def live_sources() -> Sources:
    """The live state the services read -- the registry's own paths."""
    access_db = DEFAULT_DB_REGISTRY["access"].db_path
    return Sources(
        governance_db=DEFAULT_DB_REGISTRY["governance"].db_path,
        access_db=access_db,
        payload_dir=access_db.parent / "pending_payloads",
    )


def live_sources_present() -> bool:
    sources = live_sources()
    return sources.governance_db.is_file() and sources.access_db.is_file()


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def capture_live(sources: Sources, dest: Path) -> Pristine:
    """Snapshot both live DBs (read-only ``VACUUM INTO``) and copy the payload
    dir into ``dest``. The live files are only ever read. The governance COPY
    is then migrated with the real governance migrations (001..007, 007
    promoted in BL-165 WO-3-E2), so a schema-6 live DB yields the schema-7
    input D0 is recorded against -- grants backfilled exactly as the cutover's
    ``migrate up`` does it."""
    dest.mkdir(parents=True, exist_ok=False)
    copies = {}
    for name, src in (("governance.db", sources.governance_db), ("access.db", sources.access_db)):
        snap = snapshot_database(src, dest / "snap", tag="d0", keep=0)
        if snap is None:
            raise FileNotFoundError(f"D0 source missing or empty: {src}")
        copies[name] = snap.rename(dest / name)
    MigrationRunner(
        copies["governance.db"], DEFAULT_DB_REGISTRY["governance"].migrations_dir
    ).migrate_up()
    payloads = dest / "pending_payloads"
    if sources.payload_dir.is_dir():
        shutil.copytree(sources.payload_dir, payloads)
    else:
        payloads.mkdir()
    return Pristine(dest, copies["governance.db"], copies["access.db"], payloads)


# ---------------------------------------------------------------------------
# Seed: the recorded input, and building a pristine set from it
# ---------------------------------------------------------------------------


def _rows(db: Path, sql: str) -> list[list[Any]]:
    with closing(connect_read(db)) as conn:
        return [list(row) for row in conn.execute(sql).fetchall()]


def _dict_rows(db: Path, sql: str) -> list[dict[str, Any]]:
    with closing(connect_read(db)) as conn:
        cursor = conn.execute(sql)
        names = [d[0] for d in cursor.description]
        return [dict(zip(names, row)) for row in cursor.fetchall()]


def extract_seed(pristine: Pristine) -> dict[str, Any]:
    """The input D0 depends on, as plain rows. Every ``clients`` row (all
    columns), every ``client_bindings`` row and the ``workspace_config`` row.

    The access tables the gate reads -- ``sessions``, ``session_requests``,
    ``executed_requests`` (recent denials) and open ``pending_writes`` -- are
    seeded when non-empty and are empty at recording. Terminal history
    (``pending_writes`` executed/rejected, ``execution_results``) is never
    read by a D0 case and is omitted; its counts are kept for the record.
    ``seed == live`` over all rows is the proof that the omission is inert."""
    gov, acc = pristine.governance_db, pristine.access_db
    seed = {
        "clients": _dict_rows(gov, "SELECT * FROM clients ORDER BY client_id"),
        "client_bindings": _dict_rows(
            gov, "SELECT * FROM client_bindings ORDER BY client_id, binding_kind, binding_value"
        ),
        "workspace_config": _dict_rows(acc, "SELECT * FROM workspace_config ORDER BY key"),
        "sessions": _dict_rows(acc, "SELECT * FROM sessions ORDER BY client_id"),
        "session_requests": _dict_rows(acc, "SELECT * FROM session_requests ORDER BY client_id"),
        "executed_requests_denied": _dict_rows(
            acc, "SELECT * FROM executed_requests WHERE result = 'denied' ORDER BY request_id"
        ),
        "open_pending_writes": _dict_rows(
            acc,
            "SELECT * FROM pending_writes WHERE status IN ('pending', 'approved') ORDER BY request_id",
        ),
        "omitted": {
            "pending_writes": {
                f"{a}:{s}": n for a, s, n in _rows(
                    acc,
                    "SELECT action, status, COUNT(*) FROM pending_writes "
                    "WHERE status NOT IN ('pending', 'approved') GROUP BY action, status ORDER BY 1, 2",
                )
            },
            "execution_results": _rows(acc, "SELECT COUNT(*) FROM execution_results")[0][0],
            "executed_requests_not_denied": _rows(
                acc, "SELECT COUNT(*) FROM executed_requests WHERE result != 'denied'"
            )[0][0],
            "pending_payload_files": sum(1 for p in pristine.payload_dir.rglob("*") if p.is_file()),
        },
    }
    return seed


def build_seed(seed: dict[str, Any], dest: Path) -> Pristine:
    """Fresh governance.db + access.db from ``seed``. Clients are provisioned by
    ``provision_test_governance_db`` and every column is then set through its
    ``GovernanceTooling`` setter; bindings through the file-service seed helpers;
    access.db by its own migrations, then the seeded rows."""
    dest.mkdir(parents=True, exist_ok=False)
    ids = [row["client_id"] for row in seed["clients"]]
    gov = provision_test_governance_db(
        dest, clients=[cid for cid in ids if cid != "internal_0"], actor=_SEED_ACTOR
    )
    tooling = GovernanceTooling(gov)
    store = MKStore(gov)
    for row in seed["clients"]:
        # Only columns that differ from the provisioned row are written: the
        # setters guard the bootstrap slot (e.g. set_visible on internal_0 is
        # refused outright), and an unchanged column needs no write.
        cid = row["client_id"]
        have = store.get_client(cid)
        if have.display_name != row["display_name"]:
            tooling.set_display_name(cid, row["display_name"], actor=_SEED_ACTOR)
        if have.description != row["description"]:
            tooling.set_description(cid, row["description"], actor=_SEED_ACTOR)
        if have.visible_in_ui != bool(row["visible_in_ui"]):
            tooling.set_visible(cid, bool(row["visible_in_ui"]), actor=_SEED_ACTOR)
        if (have.max_lines, have.max_bytes) != (row["max_lines"], row["max_bytes"]):
            tooling.set_limits(cid, max_lines=row["max_lines"], max_bytes=row["max_bytes"], actor=_SEED_ACTOR)
        want = json.loads(row["grants"])
        have_grants = {c: dict(k) for c, k in have.grants.items()}
        if have_grants != want:
            for cluster, kinds in have_grants.items():
                for kind in kinds:
                    if kind not in want.get(cluster, {}):
                        tooling.revoke_grant(cid, cluster, kind, actor=_SEED_ACTOR)
            for cluster, kinds in want.items():
                for kind, mode in kinds.items():
                    if have_grants.get(cluster, {}).get(kind) != mode:
                        tooling.set_grant(cid, cluster, kind, mode, actor=_SEED_ACTOR)
        for column in ("worker_authorized", "governance_authorized", "registry_authorized"):
            if getattr(have, column) != bool(row[column]):
                tooling.set_authz_flag(cid, column, bool(row[column]), actor=_SEED_ACTOR)
        if have.workspace_root != row["workspace_root"]:
            tooling.set_workspace_root(cid, row["workspace_root"], actor=_SEED_ACTOR)
        if row["status"] == "inactive" and have.status != "inactive":
            tooling.deactivate_client(cid, actor=_SEED_ACTOR)

    for cid in ids:
        bindings = [b for b in seed["client_bindings"] if b["client_id"] == cid]
        if any(b["status"] != "active" for b in bindings):
            raise ValueError(f"seed carries an inactive binding for {cid}; not reproducible here")
        anchors = [b["binding_value"] for b in bindings if b["binding_kind"] == BindingKind.PROCESS_ANCHOR.value]
        ips = [b["binding_value"] for b in bindings if b["binding_kind"] == BindingKind.IP_ALLOWLIST.value]
        if anchors and ips or len(anchors) > 1:
            raise ValueError(f"seed binding shape for {cid} not reproducible by the seed helpers")
        if anchors:
            seed_anchor_binding(gov, cid, anchors[0])
        elif ips:
            seed_ip_bindings(gov, {cid: ips})

    acc = dest / "access.db"
    apply_access_migrations(acc)
    with closing(connect_write(acc)) as conn:
        conn.execute("BEGIN")
        conn.execute("DELETE FROM workspace_config")
        for table in (
            "workspace_config", "sessions", "session_requests",
        ):
            _insert_rows(conn, table, seed[table])
        _insert_rows(conn, "executed_requests", seed["executed_requests_denied"])
        _insert_rows(conn, "pending_writes", seed["open_pending_writes"])
        conn.execute("COMMIT")
    payloads = dest / "pending_payloads"
    payloads.mkdir()
    return Pristine(dest, gov, acc, payloads)


def _insert_rows(conn, table: str, rows: list[dict[str, Any]]) -> None:
    for row in rows:
        names = list(row)
        conn.execute(
            f"INSERT INTO {table} ({', '.join(names)}) VALUES ({', '.join('?' for _ in names)})",
            [row[n] for n in names],
        )


def seed_mismatches(pristine: Pristine, seed: dict[str, Any]) -> list[str]:
    """Where a built pristine set differs from ``seed`` (housekeeping columns
    excluded); empty when the build is faithful."""
    built = extract_seed(pristine)
    problems = []
    for key in ("clients", "client_bindings"):
        def strip(rows):
            return [{k: v for k, v in r.items() if k not in _HOUSEKEEPING_COLUMNS} for r in rows]
        if strip(built[key]) != strip(seed[key]):
            problems.append(key)
    for key in ("workspace_config", "sessions", "session_requests",
                "executed_requests_denied", "open_pending_writes"):
        if built[key] != seed[key]:
            problems.append(key)
    return problems


# ---------------------------------------------------------------------------
# Input identity: the behaviour-relevant projection of a pristine set
# ---------------------------------------------------------------------------

_CLIENT_COLUMNS = (
    "client_id", "display_name", "client_type", "client_kind", "visible_in_ui",
    "max_lines", "max_bytes", "grants",
    "worker_authorized", "governance_authorized", "registry_authorized", "status",
)


def flags_table(governance_db: Path) -> list[dict[str, Any]]:
    """Per-client flags/grants plus binding kinds (binding values omitted)."""
    clients = _rows(
        governance_db,
        f"SELECT {', '.join(_CLIENT_COLUMNS)} FROM clients ORDER BY client_id",
    )
    kinds = _rows(
        governance_db,
        "SELECT client_id, binding_kind, COUNT(*) FROM client_bindings "
        "WHERE status = 'active' GROUP BY client_id, binding_kind "
        "ORDER BY client_id, binding_kind",
    )
    table = []
    for row in clients:
        entry = dict(zip(_CLIENT_COLUMNS, row))
        entry["bindings"] = {k: n for cid, k, n in kinds if cid == entry["client_id"]}
        table.append(entry)
    return table


def input_identity(pristine: Pristine) -> str:
    """sha256 over the state the matrix depends on: clients (minus the
    rewritten ``workspace_root`` and housekeeping), active bindings, schema
    versions, and the transient approval state a case could hit (sessions,
    open session requests, open pending writes, recorded denials,
    root_revision). History rows (executed/rejected writes, approvals) are
    excluded: every row records deltas, so they cannot change an outcome."""
    gov, acc = pristine.governance_db, pristine.access_db
    projection = {
        "clients": _rows(gov, f"SELECT {', '.join(_CLIENT_COLUMNS)} FROM clients ORDER BY client_id"),
        "bindings": _rows(
            gov,
            "SELECT client_id, binding_kind, binding_value, status FROM client_bindings "
            "ORDER BY client_id, binding_kind, binding_value",
        ),
        "governance_schema": _rows(gov, "SELECT MAX(version) FROM _schema_version"),
        "access_schema": _rows(acc, "SELECT MAX(version) FROM _schema_version"),
        "sessions": _rows(acc, "SELECT client_id FROM sessions ORDER BY client_id"),
        "session_requests": _rows(
            acc, "SELECT client_id, status FROM session_requests ORDER BY client_id"
        ),
        "open_pending_writes": _rows(
            acc,
            "SELECT client_id, action, path FROM pending_writes "
            "WHERE status IN ('pending', 'approved') ORDER BY client_id, action, path",
        ),
        "denials": _rows(
            acc,
            "SELECT client_id, COUNT(*) FROM executed_requests WHERE result = 'denied' "
            "GROUP BY client_id ORDER BY client_id",
        ),
        "root_revision": _rows(acc, "SELECT value FROM workspace_config WHERE key = 'root_revision'"),
    }
    blob = json.dumps(projection, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Per-case scratch state
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CaseState:
    root: Path
    workspace: Path
    config_dir: Path
    governance_db: Path
    access_db: Path
    payload_dir: Path
    anchors: dict[str, str]


def _reset_case(pristine: Pristine, case_root: Path) -> tuple[CaseState, list[str]]:
    """Fresh copies of all three + a fresh seed tree. Returns the plumbing
    changes it applied (identical for every case of one source state)."""
    case_root.mkdir(parents=True)
    for rel, text in _SEED_FILES.items():
        path = case_root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    svc = case_root / "svc"
    (svc / "config").mkdir(parents=True)
    (svc / "data").mkdir()
    access_db = Path(shutil.copy2(pristine.access_db, svc / "data" / "access.db"))
    payload_dir = Path(shutil.copytree(pristine.payload_dir, svc / "data" / "pending_payloads"))
    governance_db = Path(shutil.copy2(pristine.governance_db, case_root / "governance.db"))
    workspace = case_root / "workspace"

    changes: list[str] = []
    migrations = {
        "governance": DEFAULT_DB_REGISTRY["governance"].migrations_dir,
        "access": DEFAULT_DB_REGISTRY["access"].migrations_dir,
    }
    for spec_name, db in (("governance", governance_db), ("access", access_db)):
        applied = MigrationRunner(db, migrations[spec_name]).migrate_up()
        changes.append(f"{spec_name}: migrate_up applied {applied}")

    store = MKStore(governance_db)
    tooling = GovernanceTooling(governance_db)
    anchors: dict[str, str] = {}
    for client in store.list_clients():
        if client.workspace_root is not None:
            tooling.set_workspace_root(client.client_id, str(workspace), actor=_HARNESS_ACTOR)
            changes.append(f"{client.client_id}: workspace_root -> <case>/workspace")
        bindings = store.list_bindings(client.client_id, active_only=True)
        if client.client_kind == "external":
            for binding in bindings:
                if binding.binding_kind == BindingKind.PROCESS_ANCHOR.value:
                    anchors[client.client_id] = binding.binding_value
                    break
        else:
            ips = [b.binding_value for b in bindings if b.binding_kind == BindingKind.IP_ALLOWLIST.value]
            if TESTCLIENT_ADDR[0] not in ips:
                tooling.replace_active_client_bindings(
                    client.client_id,
                    [BindingSpec(BindingKind(b.binding_kind), b.binding_value) for b in bindings]
                    + [BindingSpec(BindingKind.IP_ALLOWLIST, TESTCLIENT_ADDR[0])],
                    actor=_HARNESS_ACTOR,
                )
                changes.append(f"{client.client_id}: + ip_allowlist {TESTCLIENT_ADDR[0]}")
    state = CaseState(
        root=case_root,
        workspace=workspace,
        config_dir=svc / "config",
        governance_db=governance_db,
        access_db=access_db,
        payload_dir=payload_dir,
        anchors=anchors,
    )
    return state, changes


# ---------------------------------------------------------------------------
# Approval records and filesystem effect
# ---------------------------------------------------------------------------


def _approval_counts(state: CaseState) -> dict[str, int]:
    queries = {
        "sessions": "SELECT 'active', COUNT(*) FROM sessions",
        "session_requests": "SELECT status, COUNT(*) FROM session_requests GROUP BY status",
        "executed_requests": (
            "SELECT action || ':' || result, COUNT(*) FROM executed_requests "
            "GROUP BY action, result"
        ),
        "pending_writes": (
            "SELECT action || ':' || status, COUNT(*) FROM pending_writes "
            "GROUP BY action, status"
        ),
        "execution_results": "SELECT status, COUNT(*) FROM execution_results GROUP BY status",
    }
    counts: dict[str, int] = {}
    for table, sql in queries.items():
        for kind, n in _rows(state.access_db, sql):
            counts[f"{table}/{kind}"] = n
    counts["pending_payloads/file"] = sum(1 for p in state.payload_dir.rglob("*") if p.is_file())
    return counts


def _approval_delta(before: dict[str, int], after: dict[str, int]) -> list[dict[str, Any]]:
    delta = []
    for key in sorted(set(before) | set(after)):
        n = after.get(key, 0) - before.get(key, 0)
        if n:
            table, kind = key.split("/", 1)
            delta.append({"table": table, "kind": kind, "delta": n})
    return delta


def _effects(state: CaseState) -> dict[str, str]:
    """Every file under the case tree the client could touch, with a content
    digest -- shows whether a refused operation still moved bytes."""
    out = {}
    for top in ("workspace", "outside"):
        for path in sorted((state.root / top).rglob("*")):
            if path.is_file():
                rel = path.relative_to(state.root).as_posix()
                out[rel] = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    return out


# ---------------------------------------------------------------------------
# Channels
# ---------------------------------------------------------------------------


def _no_sleep(_seconds: float) -> None:
    return None


def _run_mcp(state: CaseState, client_id: str, tool: str, args: dict) -> Any:
    env = {k: v for k, v in os.environ.items() if k != "GEPETTO_MCP_DEBUG"}
    with patch.dict(os.environ, env, clear=True), patch.object(mcp_module, "Path") as mock_path:
        mock_path.return_value.parent.parent = state.config_dir.parent
        try:
            adapter = MCPAdapter(
                client_id,
                mk_db_path=state.governance_db,
                access_adapter_anchor=state.anchors.get(client_id, ""),
            )
        except ValueError as exc:
            return {"adapter_construction_refused": str(exc)}
    # BL-165 AP-5: the handler the manifest-derived dispatch plan names (the
    # retired _DISPATCH literal named the same methods).
    handler = getattr(adapter, mcp_module.handler_name(tool))
    with patch.object(mcp_module, "time", SimpleNamespace(sleep=_no_sleep)):
        return handler(**args)


def _run_http(client: TestClient, client_id: str, tool: str, args: dict) -> Any:
    endpoint, _method = get_http_endpoint(tool)
    resp = client.post(endpoint, json=args, headers={"X-Access-Client-Id": client_id})
    try:
        body = resp.json()
    except ValueError:
        body = resp.text
    return {"http_status": resp.status_code, "body": body}


def _in_process(send):
    """A TestClient method as the Worker's transport seam. The executor passes
    its network ``timeout``; an in-process call has none to apply (Starlette
    deprecates the argument), so it is dropped here."""
    def call(url, **kwargs):
        kwargs.pop("timeout", None)
        return send(url, **kwargs)
    return call


def _run_worker(client: TestClient, tool: str, args: dict) -> Any:
    policy = load_worker_policy()
    result = execute_tool_call(
        tool,
        dict(args),
        _S1_BASE_URL,
        _TRACE_REF,
        evaluate_limits(policy).max_single_tool_result_chars,
        reason_map_override=evaluate_loop_policy(policy)["reason_map"],
        post_fn=_in_process(client.post),
        get_fn=_in_process(client.get),
        sleep_fn=_no_sleep,
    )
    return llm_tool_content(result)


# ---------------------------------------------------------------------------
# Normalization and row shape
# ---------------------------------------------------------------------------


def _path_variants(path: Path) -> list[str]:
    raw = str(path)
    variants = {raw, raw.replace("\\", "/"), raw.replace("\\", "\\\\")}
    try:
        resolved = str(path.resolve())
        variants |= {resolved, resolved.replace("\\", "/"), resolved.replace("\\", "\\\\")}
    except OSError:
        pass
    return sorted(variants, key=len, reverse=True)


def normalize(value: Any, case_root: Path) -> Any:
    variants = [re.compile(re.escape(v), re.IGNORECASE) for v in _path_variants(case_root)]

    def walk(node: Any) -> Any:
        if isinstance(node, dict):
            return {
                k: (f"<{k}>" if k in VOLATILE_KEYS and v is not None else walk(v))
                for k, v in node.items()
            }
        if isinstance(node, list):
            return [walk(item) for item in node]
        if isinstance(node, str):
            for rx in variants:
                node = rx.sub("<case>", node)
            return node
        return node

    return walk(value)


def _status_reason(channel: str, observed: Any) -> tuple[Any, Any]:
    body = observed["body"] if channel == "http" else observed
    if not isinstance(body, dict):
        return None, None
    status = body.get("status")
    if channel == "http":
        status = f"{observed['http_status']} {status}"
    reason = body.get("reason")
    if reason is None:
        for key in ("failure_class", "error_type", "adapter_construction_refused"):
            if body.get(key) is not None:
                reason = body[key]
                break
    if reason is None and isinstance(body.get("error"), dict):
        reason = body["error"].get("reason") or body["error"].get("type")
    return status, reason


def run_case(pristine: Pristine, scratch: Path, channel: str, client_id: str, case: str) -> tuple[dict, list[str]]:
    tool, args = CASES[case]
    state, changes = _reset_case(pristine, scratch / f"{channel}-{client_id}-{case}")
    if channel == "mcp":
        before = _approval_counts(state)
        observed = _run_mcp(state, client_id, tool, args)
    else:
        client = TestClient(
            create_app(state.config_dir, mk_db_path=state.governance_db), client=TESTCLIENT_ADDR
        )
        try:
            before = _approval_counts(state)
            if channel == "http":
                observed = _run_http(client, client_id, tool, args)
            else:
                observed = _run_worker(client, tool, args)
        finally:
            client.close()
    after = _approval_counts(state)
    observed = normalize(observed, state.root)
    status, reason = _status_reason(channel, observed)
    row = {
        "channel": channel,
        "client": client_id,
        "case": case,
        "status": status,
        "reason": reason,
        "body": observed,
        "approval_records": _approval_delta(before, after),
        "effects": _effects(state),
    }
    return row, changes


def matrix() -> list[tuple[str, str, str]]:
    keys = []
    for channel in CHANNELS:
        clients = WORKER_CLIENTS if channel == "worker" else CLIENTS
        keys.extend((channel, c, case) for c in clients for case in CASES)
    return sorted(keys)


def run(pristine: Pristine, scratch: Path) -> tuple[list[dict], list[str]]:
    """Run the full matrix; every case from a fresh reset. Returns the rows
    (sorted by channel, client, case) and the plumbing changes applied."""
    rows: list[dict] = []
    changes: Optional[list[str]] = None
    for channel, client_id, case in matrix():
        row, applied = run_case(pristine, scratch, channel, client_id, case)
        if changes is None:
            changes = applied
        elif applied != changes:
            raise AssertionError(f"plumbing differs between cases: {applied} != {changes}")
        rows.append(row)
    return rows, changes or []


# ---------------------------------------------------------------------------
# Fixture
# ---------------------------------------------------------------------------


def git_tip() -> str:
    return subprocess.run(
        ("git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"),
        capture_output=True, text=True, check=True,
    ).stdout.strip()


def load_fixture() -> dict:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def render(fixture: dict) -> str:
    return json.dumps(fixture, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def _write_fixture(fixture: dict) -> None:
    FIXTURE_PATH.parent.mkdir(exist_ok=True)
    FIXTURE_PATH.write_text(render(fixture), encoding="utf-8", newline="\n")


def record_live(scratch: Path) -> dict:
    """Capture the live sources, re-extract ``meta.seed``, run, rewrite."""
    pristine = capture_live(live_sources(), scratch / "pristine")
    rows, changes = run(pristine, scratch / "cases")
    fixture = {
        "meta": {
            "tip": git_tip(),
            "governance_db_sha256": _sha256(pristine.governance_db),
            "access_db_sha256": _sha256(pristine.access_db),
            "sha256_basis": "VACUUM INTO snapshot bytes of the live DB (provenance only)",
            "input_identity": input_identity(pristine),
            "input_identity_basis": input_identity.__doc__.split("\n\n")[0].replace("\n", " "),
            "schema": {
                "governance": _rows(pristine.governance_db, "SELECT MAX(version) FROM _schema_version")[0][0],
                "access": _rows(pristine.access_db, "SELECT MAX(version) FROM _schema_version")[0][0],
            },
            "flags": flags_table(pristine.governance_db),
            "seed": extract_seed(pristine),
            "harness_changes": changes,
            "volatile_keys": sorted(VOLATILE_KEYS),
            "path_rule": "the case scratch root (any spelling, case-insensitive) -> <case>",
            "rerecords": list(RERECORDS),
        },
        "rows": rows,
    }
    _write_fixture(fixture)
    return fixture


def record_seed(scratch: Path) -> dict:
    """Rebuild from the committed ``meta.seed``, run, rewrite the rows only."""
    fixture = load_fixture()
    pristine = build_seed(fixture["meta"]["seed"], scratch / "pristine")
    rows, changes = run(pristine, scratch / "cases")
    fixture["meta"]["harness_changes"] = changes
    fixture["meta"]["rerecords"] = list(RERECORDS)
    fixture["rows"] = rows
    _write_fixture(fixture)
    return fixture


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def _row_key(row: dict) -> tuple[str, str, str]:
    return row["channel"], row["client"], row["case"]


def _assert_rows_equal(actual: list[dict], expected: list[dict], label: str) -> None:
    assert [_row_key(r) for r in actual] == [_row_key(r) for r in expected], (
        f"{label}: row set differs"
    )
    for got, want in zip(actual, expected):
        got_text = json.dumps(got, indent=2, sort_keys=True, ensure_ascii=False)
        want_text = json.dumps(want, indent=2, sort_keys=True, ensure_ascii=False)
        assert got_text == want_text, (
            f"{label}: row {_row_key(want)} differs\n--- expected\n{want_text}\n--- actual\n{got_text}"
        )


@pytest.fixture(scope="module")
def committed() -> dict:
    return load_fixture()


@pytest.fixture(scope="module")
def seed_pristine(committed, tmp_path_factory) -> Pristine:
    return build_seed(committed["meta"]["seed"], tmp_path_factory.mktemp("d0-seed") / "pristine")


@pytest.fixture(scope="module")
def seed_runs(seed_pristine, tmp_path_factory):
    """Two full seed-mode runs, each case from a fresh reset."""
    return [run(seed_pristine, tmp_path_factory.mktemp(f"d0-seed-run{i}")) for i in (1, 2)]


@pytest.fixture(scope="module")
def live_pristine(tmp_path_factory) -> Pristine:
    if not live_sources_present():
        pytest.skip("live mode: governance.db/access.db absent in this worktree")
    return capture_live(live_sources(), tmp_path_factory.mktemp("d0-live") / "pristine")


def test_fixture_rows_are_sorted_and_cover_the_matrix(committed):
    keys = [_row_key(r) for r in committed["rows"]]
    assert keys == sorted(keys)
    assert keys == matrix()
    assert len(keys) == 2 * len(CLIENTS) * len(CASES) + len(WORKER_CLIENTS) * len(CASES)
    assert sorted(VOLATILE_KEYS) == committed["meta"]["volatile_keys"]


def _rows_digest(rows: list[dict]) -> str:
    text = json.dumps(rows, indent=2, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_the_r22_rerecord_added_only_the_http_read_path(committed):
    """PL E-1 bound the re-record: only HTTP read rows may change, and only by
    the requested `path`. Strip exactly that and the rows are the pre-R22 D0
    byte for byte."""
    assert committed["meta"]["rerecords"] == list(RERECORDS)
    rows = json.loads(json.dumps(committed["rows"]))
    touched = []
    for row in rows:
        body = row["body"].get("body") if row["channel"] == "http" else None
        if row["case"].startswith("read") and isinstance(body, dict) and "path" in body:
            assert body["path"] == CASES[row["case"]][1]["path"], _row_key(row)
            del body["path"]
            touched.append(_row_key(row))
    assert touched == [("http", "internal_2", "read_inside")]
    assert _rows_digest(rows) == _PRE_R22_ROWS_SHA256


def test_seed_rebuilds_the_recorded_input(seed_pristine, committed):
    assert seed_mismatches(seed_pristine, committed["meta"]["seed"]) == []
    assert input_identity(seed_pristine) == committed["meta"]["input_identity"]


def test_seed_replay_is_deterministic(seed_runs):
    (rows_1, changes_1), (rows_2, changes_2) = seed_runs
    assert changes_1 == changes_2
    _assert_rows_equal(rows_2, rows_1, "seed run 2 vs run 1")


def test_seed_replay_equals_d0(seed_runs, committed):
    rows, changes = seed_runs[0]
    assert changes == committed["meta"]["harness_changes"]
    _assert_rows_equal(rows, committed["rows"], "seed replay vs D0")


def test_live_input_is_the_recorded_source_state(live_pristine, committed):
    meta = committed["meta"]
    assert input_identity(live_pristine) == meta["input_identity"], (
        "D0 input drift: the live governance/access state no longer matches the state "
        "D0 was recorded from (flags, bindings, schema or open approval state changed). "
        f"Recorded flags: {json.dumps(meta['flags'], sort_keys=True)}; "
        f"now: {json.dumps(flags_table(live_pristine.governance_db), sort_keys=True)}"
    )


def test_live_replay_equals_d0(live_pristine, committed, tmp_path_factory):
    rows, changes = run(live_pristine, tmp_path_factory.mktemp("d0-live-run"))
    assert changes == committed["meta"]["harness_changes"]
    _assert_rows_equal(rows, committed["rows"], "live replay vs D0")


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m Gepetto.MK.governance.tests.test_d0_preservation")
    parser.add_argument("--record", action="store_true", required=True)
    parser.add_argument("--mode", choices=("live", "seed"), default="seed")
    args = parser.parse_args(argv)
    with tempfile.TemporaryDirectory(prefix="d0-record-") as tmp:
        fixture = (record_live if args.mode == "live" else record_seed)(Path(tmp))
    print(f"{FIXTURE_PATH}: {len(fixture['rows'])} rows, sha256={_sha256(FIXTURE_PATH)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
