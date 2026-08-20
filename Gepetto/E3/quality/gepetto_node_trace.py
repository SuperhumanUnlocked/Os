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
TRACE_SCHEMA = "gepetto-node-trace-v1"
PLUGIN_MODULE = "gepetto_node_trace"


def _write_trace(path: Path, nodeids: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(
        {"nodeids": sorted(set(nodeids)), "schema": TRACE_SCHEMA},
        separators=(",", ":"),
    ).encode("utf-8")
    temporary = path.with_name(path.name + f".{os.getpid()}.tmp")
    try:
        temporary.write_bytes(payload)
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def _read_shard(path: Path) -> set[str]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return set()
    if not isinstance(raw, dict) or raw.get("schema") != TRACE_SCHEMA:
        return set()
    nodeids = raw.get("nodeids")
    if not isinstance(nodeids, list):
        return set()
    return {item for item in nodeids if isinstance(item, str) and item}


class _NodeTracePlugin:
    """Accumulate ``pytest_runtest_logreport.report.nodeid`` for one invocation."""

    def __init__(self, path: Path, worker_id: str | None) -> None:
        self.path = path
        self.worker_id = worker_id
        self.nodeids: set[str] = set()

    def pytest_runtest_logreport(self, report: object) -> None:
        nodeid = getattr(report, "nodeid", "")
        if nodeid:
            self.nodeids.add(str(nodeid))

    def pytest_sessionfinish(self, session: object, exitstatus: object) -> None:
        if self.worker_id is not None:
            shard = self.path.with_name(f"{self.path.name}.shard.{self.worker_id}")
            _write_trace(shard, sorted(self.nodeids))
            return
        merged = set(self.nodeids)
        for shard in self.path.parent.glob(self.path.name + ".shard.*"):
            merged.update(_read_shard(shard))
            try:
                shard.unlink()
            except OSError:
                pass
        _write_trace(self.path, sorted(merged))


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
