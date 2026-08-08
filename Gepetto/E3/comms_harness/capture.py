# ---
# Header_Standard: "V1.4"
# Title: "E3 Comms Harness Capture"
# DocType: "Code"
# CodeType: "CLI"
# System: "Gepetto"
# Component: "Gepetto.E3.CommsHarness.Capture"
# FilePath: "Gepetto/E3/comms_harness/capture.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Assembles the REAL payloads sent to local LLMs, via the live code paths
#   only: the four static worker segments exactly as worker_loop.py assembles
#   them, and the MCP tools/list objects from an in-process FastMCP server.
#   No text is re-authored here. Emits a segments JSON with capture provenance.
# DocID: "gepetto-e3-commsharness-capture-v1"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.WorkerBee.ToolSchema"
#   - "Gepetto.EC.Contracts.ToolCatalog"
#   - "Gepetto.EC.Contracts.ToolFailureContract"
#   - "Gepetto.EC.FileService.McpAdapter"
#   - "Gepetto.M2.Service"
#   - "Gepetto.M2.Policy.WorkerPolicy"
# DependsOn:
#   - "pip:mcp"
# ---

"""Segment capture for the BL-123 communication budget.

Every segment is produced by calling the same code the running system calls.
Nothing in this module authors model-facing text; the only literal it holds is
the workspace-root template, which mirrors `worker_loop.py` and is pinned to
that source by a test (`test_workspace_root_line_mirrors_worker_loop`).

Worker channel (static-per-run, resent every turn -- concept section 2.2):

  system_prompt        messages[0].content            worker_loop.py:182-184
  tools_block          the `tools=` argument           worker_loop.py:171-172
  workspace_root_line  prefix of messages[1].content   worker_loop.py:186-196
  codebase_overview    prefix of messages[1].content   worker_loop.py:192-196

The two prose worker segments reach S5 through the bootstrap key that M2 fills
from `worker_instructions.yaml` (`execution_router.py:208-212`): system_prompt
-> bootstrap.system_prompt, codebase_overview -> bootstrap.pre_task_context.

MCP channel: an in-process FastMCP server with the production `register_tools`
(which itself applies the wire-shaping policy and is therefore the projection
the server serves). Both the repo projection and the annotations-inclusive full
wire object are captured -- the wire figure is the one BL-123 reports.

Catalog channel: the shared content sources behind both wires, captured so a
condensation diff can attribute a byte delta to the text that moved. The
parameter-description sweep is the 34-item one INCLUDING `mcp_extra_params`;
the 32-item parameters-only sweep is not comparable to the section 2.5 baseline
and is deliberately not produced.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import date
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from Gepetto.EC.contracts import tool_catalog
from Gepetto.EC.contracts.tool_failure_contract import _REMEDIATION
from Gepetto.EC.file_service.adapters.mcp_adapter import (
    register_tools,
    tools_list_projection,
)
from Gepetto.EC.workerbee.tool_schema import format_openai_tools
from Gepetto.M2.policy.worker_policy import evaluate_permissions
from Gepetto.M2.service import load_worker_instructions, load_worker_policy

# Repo root: Gepetto/E3/comms_harness/capture.py -> up four.
REPO_ROOT = Path(__file__).resolve().parents[3]

SEGMENTS_SCHEMA_VERSION = 1

# The client slot whose whitelist the worker channel is measured against.
# Matches the M2 default (`worker_policy.evaluate_permissions`).
DEFAULT_CLIENT_ID = "internal_2"

# Mirrors worker_loop.py:189 verbatim. The only model-facing literal in this
# module; a test pins it to the worker_loop source, so a drift there fails the
# gate rather than silently mis-measuring.
_WORKSPACE_ROOT_TEMPLATE = "The workspace root is: {workspace_root}\n\n"

# MK governance, the single source for a client's workspace root -- the same
# store S1 reads to answer /health for a worker-self caller (AP-2f) and the
# same value the Governance panel shows.
_GOVERNANCE_DB = REPO_ROOT / "Gepetto" / "MK" / "governance" / "data" / "governance.db"

# MCP ToolAnnotations fields carried on the wire, in the MCP field order.
_ANNOTATION_KEYS: tuple[str, ...] = (
    "title",
    "readOnlyHint",
    "destructiveHint",
    "idempotentHint",
    "openWorldHint",
)

# Segment kinds -- how `measure`/`tokenize` must treat `content`.
KIND_PROSE = "prose"
KIND_PROSE_LIST = "prose_list"
KIND_JSON = "json"

CHANNEL_WORKER = "worker"
CHANNEL_MCP = "mcp"
CHANNEL_CATALOG = "catalog"

# The four static worker segments, in assembly order. Capture completeness is
# tested against this tuple.
WORKER_STATIC_SEGMENTS: tuple[str, ...] = (
    "system_prompt",
    "tools_block",
    "workspace_root_line",
    "codebase_overview",
)

# The annotations-inclusive wire object. BL-123 always reports this figure.
MCP_WIRE_SEGMENT = "full_wire"


def _segment(channel: str, segment: str, kind: str, content: Any) -> dict[str, Any]:
    return {"channel": channel, "segment": segment, "kind": kind, "content": content}


# ============================================================================
# Worker channel
# ============================================================================


def build_mcp_server() -> FastMCP:
    """An in-process FastMCP server carrying the production registration.

    `register_tools` applies the wire-shaping policy and logs the schema
    fingerprint, so what this server holds is what the real server serves. The
    dispatch target is a stub: registration builds signatures and schemas, it
    never invokes a handler, and the harness must not reach the filesystem.
    """
    mcp = FastMCP("Gepetto Access Service")
    register_tools(mcp, _StubAdapter())
    return mcp


class _StubAdapter:
    """Stands in for MCPAdapter during registration only.

    `register_tools` binds `getattr(adapter, handler_name)` per tool; nothing
    is ever called. Returning a no-op keeps registration total without
    constructing a real adapter (which would open governance storage).
    """

    def __getattr__(self, _name: str):
        return lambda *args, **kwargs: {}


def worker_segments(
    workspace_root: str,
    client_id: str = DEFAULT_CLIENT_ID,
) -> list[dict[str, Any]]:
    """The four static worker segments, assembled as `worker_loop.py` assembles
    them.

    `workspace_root` is the one runtime-dependent input. The live worker lifts
    it from S1 `/health`, which since AP-2f answers a worker-self caller with
    that client's MK-governance root (`preflight.check_s1_health` ->
    `http_adapter._worker_self_workspace_root`). The harness takes it as an
    explicit parameter -- resolved by default from the same governance store --
    so the figure is reproducible without starting a service.
    """
    instructions = load_worker_instructions()
    policy = load_worker_policy()
    allowed = evaluate_permissions(policy, client_id=client_id).allowed_tools

    return [
        # worker_loop.py:182-184 -- messages[0], role "system".
        _segment(
            CHANNEL_WORKER,
            "system_prompt",
            KIND_PROSE,
            instructions["system_prompt"],
        ),
        # worker_loop.py:171-172 -- the `tools=` argument of the LLM call.
        _segment(
            CHANNEL_WORKER,
            "tools_block",
            KIND_JSON,
            format_openai_tools(tool_names=allowed),
        ),
        # worker_loop.py:186-190 -- injected only when preflight returned a root.
        _segment(
            CHANNEL_WORKER,
            "workspace_root_line",
            KIND_PROSE,
            _WORKSPACE_ROOT_TEMPLATE.format(workspace_root=workspace_root),
        ),
        # worker_loop.py:192-196 -- bootstrap.pre_task_context, prefixed to the task.
        _segment(
            CHANNEL_WORKER,
            "codebase_overview",
            KIND_PROSE,
            instructions["codebase_overview"],
        ),
    ]


# ============================================================================
# MCP channel
# ============================================================================


def _annotations_dict(tool: Any) -> dict[str, Any] | None:
    """The tool's annotations as they serialize onto the wire."""
    annotations = getattr(tool, "annotations", None)
    if annotations is None:
        return None
    return {key: getattr(annotations, key) for key in _ANNOTATION_KEYS}


def full_wire_projection(mcp: FastMCP) -> list[dict[str, Any]]:
    """The repo projection plus the annotations block -- the whole wire object.

    `tools_list_projection` is the server's own canonical projection and stays
    the authority for name/description/inputSchema and for ordering; this adds
    the fourth wire key it omits.
    """
    by_name = {tool.name: tool for tool in mcp._tool_manager.list_tools()}
    return [
        {**entry, "annotations": _annotations_dict(by_name[entry["name"]])}
        for entry in tools_list_projection(mcp)
    ]


def mcp_segments() -> list[dict[str, Any]]:
    """The MCP `tools/list` payload, as repo projection and as full wire."""
    mcp = build_mcp_server()
    return [
        _segment(CHANNEL_MCP, "repo_projection", KIND_JSON, tools_list_projection(mcp)),
        _segment(CHANNEL_MCP, MCP_WIRE_SEGMENT, KIND_JSON, full_wire_projection(mcp)),
    ]


# ============================================================================
# Catalog channel -- the content sources feeding both wires
# ============================================================================


def _param_descriptions() -> list[str]:
    """Every parameter description on the catalog, INCLUDING `mcp_extra_params`.

    Hazard (concept section 2.5): the section 2.5 baseline of 34 descriptions /
    1 375 B counts both buckets. A parameters-only sweep yields 32 / 1 301 B and
    is NOT comparable; `diff` refuses a measurement carrying that count.
    """
    out: list[str] = []
    for spec in tool_catalog._CATALOG.values():
        for bucket in ("parameters", "mcp_extra_params"):
            for schema in spec.get(bucket, {}).values():
                description = schema.get("description")
                if description:
                    out.append(description)
    return out


def catalog_segments() -> list[dict[str, Any]]:
    """Shared content sources, so a byte delta can be attributed to its text."""
    catalog = tool_catalog._CATALOG
    return [
        _segment(
            CHANNEL_CATALOG,
            "worker_descriptions",
            KIND_PROSE_LIST,
            [s["worker_description"] for s in catalog.values() if s.get("worker_description")],
        ),
        _segment(
            CHANNEL_CATALOG,
            "mcp_docstrings",
            KIND_PROSE_LIST,
            [s["mcp_docstring"] for s in catalog.values() if s.get("mcp_docstring")],
        ),
        _segment(
            CHANNEL_CATALOG,
            "param_descriptions",
            KIND_PROSE_LIST,
            _param_descriptions(),
        ),
        _segment(
            CHANNEL_CATALOG,
            "remediation_strings",
            KIND_PROSE_LIST,
            list(_REMEDIATION.values()),
        ),
    ]


# ============================================================================
# Capture
# ============================================================================


def governance_workspace_root(client_id: str) -> str | None:
    """The client's workspace root from MK governance, or None if unreadable.

    Since AP-2f this is the value a live run actually receives: S1 answers
    /health with exactly this for an authenticated worker-self caller and S5
    preflight lifts it (`preflight.check_s1_health`). Reading the same store
    keeps the harness mirroring live assembly instead of guessing a root.

    None (no DB, no client, no root) rather than a raise: capture must still
    work on a machine without a provisioned governance DB, and the caller then
    falls back to the repo root and records that it did.
    """
    if not _GOVERNANCE_DB.exists():
        return None
    try:
        from Gepetto.MK.governance.store import MKStore

        client = MKStore(_GOVERNANCE_DB).get_client(client_id)
    except Exception:
        return None
    return getattr(client, "workspace_root", None) if client is not None else None


def _git_sha() -> str | None:
    """HEAD of the capture worktree, or None if git cannot answer.

    Read-only; a capture on a machine without git still produces measurements,
    it just cannot state which tree they came from.
    """
    try:
        completed = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0:
        return None
    return completed.stdout.strip() or None


def resolve_workspace_root(client_id: str) -> tuple[str, str]:
    """The root to capture with, and where it came from.

    Governance first -- that is what a live run receives. The repo root is only
    a fallback for a machine without a provisioned governance DB, and the source
    is recorded in the capture meta so a measurement can never silently claim a
    root the live path would not have used.
    """
    root = governance_workspace_root(client_id)
    if root is not None:
        return root, "mk_governance"
    return str(REPO_ROOT), "repo_root_fallback"


def capture(
    workspace_root: str,
    client_id: str = DEFAULT_CLIENT_ID,
    capture_date: str | None = None,
    workspace_root_source: str = "explicit",
) -> dict[str, Any]:
    """The full capture: every segment plus the provenance to reproduce it.

    The result is JSON-normalized before it is returned, so an in-memory capture
    and one round-tripped through a file are the same object. The catalog
    carries some facets as tuples (`enum` comes from a value set), and a tuple
    survives `json.dumps` as an array but comes back a list -- byte-identical,
    object-unequal. Normalizing here means measurements taken in-process and
    from a stored artifact cannot silently diverge.
    """
    payload = {
        "meta": {
            "schema_version": SEGMENTS_SCHEMA_VERSION,
            "git_sha": _git_sha(),
            "capture_date": capture_date or date.today().isoformat(),
            "client_id": client_id,
            "workspace_root": workspace_root,
            "workspace_root_source": workspace_root_source,
        },
        "segments": worker_segments(workspace_root, client_id)
        + mcp_segments()
        + catalog_segments(),
    }
    return json.loads(json.dumps(payload))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m Gepetto.E3.comms_harness.capture",
        description="Capture the real worker and MCP payload segments.",
    )
    parser.add_argument(
        "--out",
        type=Path,
        help="write the segments JSON here (default: stdout)",
    )
    parser.add_argument(
        "--workspace-root",
        default=None,
        help=(
            "workspace root the live worker is given by S1 /health; recorded in "
            "meta (default: the client's MK-governance root, else this repo root)"
        ),
    )
    parser.add_argument(
        "--client-id",
        default=DEFAULT_CLIENT_ID,
        help=f"policy slot whose tool whitelist to project (default: {DEFAULT_CLIENT_ID})",
    )
    parser.add_argument(
        "--capture-date",
        help="override the capture date (ISO 8601); default is today",
    )
    args = parser.parse_args(argv)

    if args.workspace_root is None:
        workspace_root, source = resolve_workspace_root(args.client_id)
    else:
        workspace_root, source = args.workspace_root, "explicit"

    payload = capture(
        workspace_root=workspace_root,
        client_id=args.client_id,
        capture_date=args.capture_date,
        workspace_root_source=source,
    )
    text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
