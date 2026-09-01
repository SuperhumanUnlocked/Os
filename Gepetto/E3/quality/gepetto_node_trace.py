# ---
# Header_Standard: "V1.4"
# Title: "Gepetto Pytest Node Trace Plugin"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.E3.QualityNodeTracePlugin"
# FilePath: "Gepetto/E3/quality/gepetto_node_trace.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Stdlib-only pytest plugin that records pytest_runtest_logreport.nodeid into one invocation-bound trace; loaded by -p, never as a pytest11 entry point."
# DocID: "bl136-quality-node-trace-plugin-v1"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""Record exact reported pytest node ids for one provider invocation.

Imported as the top-level module ``gepetto_node_trace`` (the quality directory is
put on PYTHONPATH by the provider runner) so a stub ``Gepetto`` tree in cwd
cannot shadow the plugin.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

TRACE_OPTION = "--gepetto-node-trace"
TRACE_SCHEMA = "gepetto-node-trace-v2"
PLUGIN_MODULE = "gepetto_node_trace"

# BL-138. v1 recorded node ids and nothing else, so a member whose every node
# skipped was indistinguishable from one that really ran: `owned_basetemps` in
# test_lane_exec.py skips to protect the live session's basetemp, the node was
# still reported, and coverage read that as evidence. v2 records the OUTCOME
# beside the id, which is the whole difference between attesting and pretending.
#
# No v1 compatibility, deliberately. `prepare_node_trace` unlinks a stale trace
# before every invocation, so a v1 file can only reach a v2 reader by accident --
# and accepting it would restore exactly the blindness this version removes. A
# v1 file is malformed to a v2 reader, which is the same fail-closed treatment
# any other unknown schema already gets.
PASSED = "passed"
FAILED = "failed"
SKIPPED = "skipped"
OUTCOMES: tuple[str, ...] = (PASSED, FAILED, SKIPPED)

# Worst-wins, evaluated across the setup/call/teardown reports of one node.
# `failed` beats `skipped` beats `passed`: a node whose teardown failed did not
# pass, and a node skipped at setup did not run even though its teardown report
# says `passed`. An xfail arrives as `skipped` and is counted as such -- it
# produced no evidence either.
_RANK = {PASSED: 0, SKIPPED: 1, FAILED: 2}


def _worst(left: str, right: str) -> str:
    return left if _RANK.get(left, 0) >= _RANK.get(right, 0) else right


def _merge(into: dict[str, str], other: dict[str, str]) -> None:
    for nodeid, outcome in other.items():
        into[nodeid] = _worst(into.get(nodeid, PASSED), outcome)


def _write_trace(path: Path, nodes: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(
        {"nodes": dict(sorted(nodes.items())), "schema": TRACE_SCHEMA},
        separators=(",", ":"),
    ).encode("utf-8")
    temporary = path.with_name(path.name + f".{os.getpid()}.tmp")
    try:
        temporary.write_bytes(payload)
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def _read_shard(path: Path) -> dict[str, str]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return {}
    if not isinstance(raw, dict) or raw.get("schema") != TRACE_SCHEMA:
        return {}
    nodes = raw.get("nodes")
    if not isinstance(nodes, dict):
        return {}
    return {
        key: value
        for key, value in nodes.items()
        if isinstance(key, str) and key and value in OUTCOMES
    }


class _NodeTracePlugin:
    """Accumulate one outcome per ``pytest_runtest_logreport.report.nodeid``."""

    def __init__(self, path: Path, worker_id: str | None) -> None:
        self.path = path
        self.worker_id = worker_id
        self.nodes: dict[str, str] = {}

    def pytest_runtest_logreport(self, report: object) -> None:
        nodeid = getattr(report, "nodeid", "")
        if not nodeid:
            return
        outcome = str(getattr(report, "outcome", PASSED))
        if outcome not in OUTCOMES:
            # An unknown outcome must never read as evidence. Recorded as the
            # worst thing it could be rather than silently as `passed`.
            outcome = FAILED
        nodeid = str(nodeid)
        self.nodes[nodeid] = _worst(self.nodes.get(nodeid, PASSED), outcome)

    def pytest_sessionfinish(self, session: object, exitstatus: object) -> None:
        if self.worker_id is not None:
            shard = self.path.with_name(f"{self.path.name}.shard.{self.worker_id}")
            _write_trace(shard, self.nodes)
            return
        merged = dict(self.nodes)
        for shard in self.path.parent.glob(self.path.name + ".shard.*"):
            _merge(merged, _read_shard(shard))
            try:
                shard.unlink()
            except OSError:
                pass
        _write_trace(self.path, merged)


def pytest_addoption(parser: object) -> None:
    parser.addoption(  # type: ignore[attr-defined]
        TRACE_OPTION,
        action="store",
        default=None,
        dest="gepetto_node_trace",
        help="Write reported pytest node ids for Gepetto member coverage",
    )


def pytest_configure(config: object) -> None:
    path_text = config.getoption("gepetto_node_trace", default=None)  # type: ignore[attr-defined]
    if not path_text:
        return
    workerinput = getattr(config, "workerinput", None)
    worker_id = None
    if isinstance(workerinput, dict):
        worker_id = str(workerinput.get("workerid") or "") or None
    plugin = _NodeTracePlugin(Path(path_text), worker_id)
    config.pluginmanager.register(plugin, "gepetto-node-trace")  # type: ignore[attr-defined]
