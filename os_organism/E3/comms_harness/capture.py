"""Segment capture for the BL-123 communication budget.

Every segment is produced by calling the same code the running system calls.
Nothing in this module authors model-facing text; the only literal it holds is
the workspace-root template, which mirrors `worker_loop.run_worker_task` and is pinned to
that source by a test (`test_workspace_root_line_mirrors_worker_loop`).

Worker channel (static-per-run, resent every turn -- concept section 2.2),
each assembled in `worker_loop.run_worker_task`:

  system_prompt        messages[0].content (role "system")
  tools_block          the `tools=` argument of the LLM call
  workspace_root_line  prefix of messages[1].content (`workspace_info`)
  codebase_overview    prefix of messages[1].content (`pre_task_context`)

The two prose worker segments reach S5 through the bootstrap key that M2 fills
from `worker_instructions.yaml` (`execution_router.forward_to_s5`): system_prompt
-> bootstrap.system_prompt, codebase_overview -> bootstrap.pre_task_context.

MCP channel: an in-process FastMCP server with the production `register_tools`
(which itself applies the wire-shaping policy and is therefore the projection
the server serves). Three views are captured, and the budget they belong to is
the difference between them (BL-132 AP-6, policy SEPARATE_CONTENT_AND_FRAMEWORK_BUDGET):

  content          the Os-controlled tool contract data -- name,
                   description, inputSchema minus framework-owned keys. This is
                   the only MCP view BL-123 gates; the frozen 6 806 B ceiling
                   applies to it and to nothing else.
  repo_projection  the server's own canonical projection, the object
                   `schema_fingerprint` hashes. Observation only.
  wire             the REAL `tools/list` payload, serialized by FastMCP itself
                   via `Tool.to_mcp_tool()`. Observation only.

`wire` is produced by the framework's own serializer, never hand-assembled: a
field the server does not emit must never appear in a measurement. Verified
byte-identical to a real stdio `initialize -> tools/list` at BL-132 AP-6 WO-4
(8 740 B). Framework structure is therefore `wire - content`, reported and
never gated.

Catalog channel: the shared content sources behind both wires, captured so a
condensation diff can attribute a byte delta to the text that moved. The
parameter-description sweep INCLUDES `mcp_extra_params`; its population is
`diff.PARAM_DESCRIPTIONS_REQUIRED_COUNT` (the parameters-only sweep,
`PARAM_DESCRIPTIONS_SWEEP_COUNT`, is not comparable and is deliberately not
produced). `mcp_docstrings` holds the docstrings of the tools the MCP channel
serves (`mcp_adapter.channel_tools`), in catalog order.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Any

from fastmcp import FastMCP
from fastmcp.tools import Tool

from os_organism.EC.contracts import tool_catalog
from os_organism.EC.contracts.tool_failure_contract import _REMEDIATION
from os_organism.EC.file_service.adapters.mcp_adapter import (
    channel_tools,
    register_tools,
    tools_list_projection,
)
from os_organism.EC.workerbee.tool_schema import format_openai_tools
from os_organism.M2.service import load_worker_instructions
from os_organism.persistence.db_registry import DEFAULT_DB_REGISTRY

# Repo root: os_organism/E3/comms_harness/capture.py -> up four.
REPO_ROOT = Path(__file__).resolve().parents[3]

SEGMENTS_SCHEMA_VERSION = 1

# The Worker's client slot: whose MK workspace root the worker segments are
# captured with. It does not choose the tools -- the tools_block is the
# maximal declared Worker projection, client-independent (BL-165 AP-4, PL R1).
DEFAULT_CLIENT_ID = "internal_2"

# Mirrors `workspace_info` in `worker_loop.run_worker_task` verbatim. The only model-facing literal in this
# module; a test pins it to the worker_loop source, so a drift there fails the
# gate rather than silently mis-measuring.
_WORKSPACE_ROOT_TEMPLATE = "The workspace root is: {workspace_root}\n\n"

# MK governance, the single source for a client's workspace root -- the same
# store S1 reads to answer /health for a worker-self caller (AP-2f) and the
# same value the Governance panel shows. The path is the governance DbSpec on
# the state root, resolved at call time; `_GOVERNANCE_DB` is only an override
# seam (tests point it at a scratch file), None in production.
_GOVERNANCE_DB: Path | None = None


def governance_db_path() -> Path:
    """The governance DB the harness reads: the override seam, else the DbSpec."""
    if _GOVERNANCE_DB is not None:
        return _GOVERNANCE_DB
    return DEFAULT_DB_REGISTRY["governance"].db_path

# The `tools/list` keys the Os tool contract authors. Declared by
# INCLUSION, not exclusion: any key the framework adds to the wire lands in the
# structure figure by construction and becomes visible, instead of being
# silently absorbed into a content budget nothing in this repo controls.
_CONTENT_WIRE_KEYS: tuple[str, ...] = ("name", "description", "inputSchema")

# Root inputSchema keys FastMCP emits that no Os source authors.
# `additionalProperties: false` is KEPT on the wire (PL ruling, BL-132 AP-6) --
# it is a true statement about this server, whose generated arg model rejects an
# undeclared argument. It is excluded from the CONTENT view only, because it is
# framework structure: no catalog entry, manifest signature or facet produces it.
_FRAMEWORK_SCHEMA_KEYS: tuple[str, ...] = ("additionalProperties",)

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

# The Os-controlled contract data -- the only MCP view BL-123 gates.
MCP_CONTENT_SEGMENT = "content"

# The server's own canonical projection (`schema_fingerprint` input). Observed.
MCP_REPO_PROJECTION_SEGMENT = "repo_projection"

# The REAL `tools/list` payload as FastMCP serializes it. Observed, never gated.
MCP_WIRE_SEGMENT = "wire"

# Capture completeness for the MCP channel is tested against this tuple.
MCP_SEGMENTS: tuple[str, ...] = (
    MCP_CONTENT_SEGMENT,
    MCP_REPO_PROJECTION_SEGMENT,
    MCP_WIRE_SEGMENT,
)


def _segment(channel: str, segment: str, kind: str, content: Any) -> dict[str, Any]:
    return {"channel": channel, "segment": segment, "kind": kind, "content": content}


# ============================================================================
# Worker channel
# ============================================================================


def build_mcp_server() -> list[Tool]:
    """The production registration, performed on an in-process FastMCP server.

    `register_tools` applies the wire-shaping policy and logs the schema
    fingerprint, so what it returns is what the real server serves. The
    dispatch target is a stub: registration builds signatures and schemas, it
    never invokes a handler, and the harness must not reach the filesystem.

    Returns the registered Tool handles rather than the server, because that is
    the only synchronous view FastMCP supports of its own registration -- and
    it is exactly what the projection functions consume.
    """
    return register_tools(FastMCP("Os Access Service"), _StubAdapter(), channel_tools())


class _StubAdapter:
    """Stands in for MCPAdapter during registration only.

    `register_tools` binds `getattr(adapter, handler_name)` per tool; nothing
    is ever called. Returning a no-op keeps registration total without
    constructing a real adapter (which would open governance storage).
    """

    def __getattr__(self, _name: str):
        return lambda *args, **kwargs: {}


def worker_segments(workspace_root: str) -> list[dict[str, Any]]:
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

    return [
        # run_worker_task: messages[0], role "system".
        _segment(
            CHANNEL_WORKER,
            "system_prompt",
            KIND_PROSE,
            instructions["system_prompt"],
        ),
        # run_worker_task: the `tools=` argument of the LLM call, at
        # its maximum: every tool the catalog declares for the Worker channel.
        # A live task sends its client's grant projection, a subset of this
        # (BL-165 AP-4, PL R1), so the budget bounds every client at once.
        _segment(
            CHANNEL_WORKER,
            "tools_block",
            KIND_JSON,
            format_openai_tools(),
        ),
        # run_worker_task: `workspace_info`, only when preflight returned a root.
        _segment(
            CHANNEL_WORKER,
            "workspace_root_line",
            KIND_PROSE,
            _WORKSPACE_ROOT_TEMPLATE.format(workspace_root=workspace_root),
        ),
        # run_worker_task: bootstrap.pre_task_context, prefixed to the task.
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


def wire_projection(tools: Sequence[Tool]) -> list[dict[str, Any]]:
    """The REAL `tools/list` payload, serialized by FastMCP's own model.

    `Tool.to_mcp_tool()` is the same conversion the server performs to answer
    `tools/list`, and the dump arguments are the MCP serialization contract:
    `by_alias` emits `_meta` under its wire name, `exclude_none` is why the
    annotations block is SPARSE -- a hint the catalog does not set is absent
    from the wire, not present as null. Nothing here adds a key: if FastMCP
    stops emitting a field, this view stops carrying it, which is the point.

    Ordering is by name, for capture determinism. The live server answers in
    MANIFEST order; the two are byte-identical in total (same element set) and
    the difference is a reported finding, not a measurement error.
    """
    return [
        tool.to_mcp_tool().model_dump(by_alias=True, exclude_none=True, mode="json")
        for tool in sorted(tools, key=lambda t: t.name)
    ]


def content_projection(tools: Sequence[Tool]) -> list[dict[str, Any]]:
    """The Os-controlled contract data inside the served wire.

    Derived FROM `wire_projection`, not rebuilt beside it, so the gated figure
    is provably a sub-view of what the server actually sends. Everything the
    framework owns -- annotations, `_meta`, and the root schema keys in
    `_FRAMEWORK_SCHEMA_KEYS` -- is dropped here and counted as structure.
    """
    projected: list[dict[str, Any]] = []
    for entry in wire_projection(tools):
        content = {key: entry[key] for key in _CONTENT_WIRE_KEYS}
        content["inputSchema"] = {
            key: value
            for key, value in content["inputSchema"].items()
            if key not in _FRAMEWORK_SCHEMA_KEYS
        }
        projected.append(content)
    return projected


def mcp_segments() -> list[dict[str, Any]]:
    """The MCP channel: gated content, canonical projection, real wire."""
    tools = build_mcp_server()
    return [
        _segment(CHANNEL_MCP, MCP_CONTENT_SEGMENT, KIND_JSON, content_projection(tools)),
        _segment(
            CHANNEL_MCP,
            MCP_REPO_PROJECTION_SEGMENT,
            KIND_JSON,
            tools_list_projection(tools),
        ),
        _segment(CHANNEL_MCP, MCP_WIRE_SEGMENT, KIND_JSON, wire_projection(tools)),
    ]


# ============================================================================
# Catalog channel -- the content sources feeding both wires
# ============================================================================


def _param_descriptions() -> list[str]:
    """Every parameter description on the catalog, INCLUDING `mcp_extra_params`.

    Hazard (concept section 2.5): the comparable population counts both
    buckets, `diff.PARAM_DESCRIPTIONS_REQUIRED_COUNT`; a parameters-only sweep
    (`diff.PARAM_DESCRIPTIONS_SWEEP_COUNT`) is NOT comparable, and `diff`
    refuses a measurement carrying that count.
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
    """Shared content sources, so a byte delta can be attributed to its text.

    `mcp_docstrings` is the MCP channel's population: the tools
    `mcp_adapter.channel_tools` serves, in catalog order. The two
    `observer_control` entries carry a docstring but are operator routes on
    neither channel, so they are not in it. A measurement taken before this
    population (19 docstrings, those two included) is not directly comparable
    for this segment.
    """
    catalog = tool_catalog._CATALOG
    mcp_tools = set(channel_tools())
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
            [s["mcp_docstring"] for name, s in catalog.items() if name in mcp_tools],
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
    falls back to the repo root and records that it did. A productive-authority
    refusal (``NOT_PRODUCTION_ROOT``, ``STORE_MISSING``,
    ``SCHEMA_VERSION_MISMATCH``) is raised instead.
    """
    from os_organism.MK.governance.store import GOVERNANCE_REFUSALS, MKStore

    db = governance_db_path()
    try:
        client = MKStore(db).get_client(client_id)
    except GOVERNANCE_REFUSALS:
        # A store this code may not use is not "no governance DB": falling
        # back to the repo root would record a measurement the live path
        # never takes. Only an ordinary unreadable store falls back.
        raise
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
        "segments": worker_segments(workspace_root)
        + mcp_segments()
        + catalog_segments(),
    }
    return json.loads(json.dumps(payload))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m os_organism.E3.comms_harness.capture",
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
        help=f"slot whose MK workspace root is captured (default: {DEFAULT_CLIENT_ID})",
    )
    parser.add_argument(
        "--capture-date",
        help="override the capture date (ISO 8601); default is today",
    )
    args = parser.parse_args(argv)

    if args.workspace_root is None:
        from os_organism.MK.governance.store import GOVERNANCE_REFUSALS

        try:
            workspace_root, source = resolve_workspace_root(args.client_id)
        except GOVERNANCE_REFUSALS as refusal:
            sys.stderr.write(
                f"capture | REFUSED | {refusal.code} | {refusal.path} {refusal.detail}\n")
            return 1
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
