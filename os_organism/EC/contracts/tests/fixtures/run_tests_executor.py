"""Test-only second executor shape (BL-165 AP-5, H1/AC4): ``tests/run``.

NOT production. Nothing outside tests imports this module; no catalog entry,
policy line, package export or discovery names it. A test declares it in a
COPY of the catalog, registers it in a test registry and grants it on a
temporary governance DB (`test_module_admission.py`).

Shape, deliberately unlike the file executor: one action ``run`` (kind
``run``), a real subprocess (no shell) confined to a workspace under the
client root, a wall-clock timeout that kills the whole process tree, and a
structured result ``{exit, summary, duration_ms, timed_out}``.
"""

from __future__ import annotations

import os
import re
import signal
import subprocess
import sys
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from os_organism.EC.contracts.containment import (
    ContainmentEvidence,
    ContainmentReason,
    EndpointEvidence,
    EndpointRole,
    TargetKind,
)
from os_organism.EC.contracts.execution import (
    Confinement,
    ExecutionResult,
    ExecutionScope,
    PreparationRefusal,
    PreparationResult,
    PreparedExecution,
)

CLUSTER = "tests"
ACTION = "run"
MAX_TIMEOUT_S = 300
SELECTOR_PATTERN = re.compile(r"[A-Za-z0-9_./-]+")
SUMMARY_MAX_CHARS = 200
# Grace for the pipes to drain once the tree is gone.
_DRAIN_TIMEOUT_S = 10

# The process the executor starts: a fixed `python -c` program (never a
# shell). It marks the run in the workspace, runs the selected script as
# __main__ (if any) and marks completion; the script's exit status is the
# run's exit status.
_RUNNER = (
    "import pathlib, runpy, sys\n"
    "sel = sys.argv[1]\n"
    "marker = pathlib.Path('.run_tests')\n"
    "marker.mkdir(exist_ok=True)\n"
    "(marker / 'started').write_text(sel or '<none>')\n"
    "if sel:\n"
    "    runpy.run_path(sel, run_name='__main__')\n"
    "(marker / 'finished').write_text('ok')\n"
)


@dataclass(frozen=True)
class RunParams:
    """Prepared parameters: the RESOLVED workspace, the selector relative to
    it ('' = none) and the timeout."""

    workspace: str
    selector: str
    timeout_s: float


def _relative(path: Path, root: Path) -> str:
    rel = os.path.relpath(path, root).replace(os.sep, "/")
    return "." if rel == "." else rel


def _within(path: Path, root: Path) -> bool:
    try:
        return os.path.commonpath([str(path), str(root)]) == str(root)
    except ValueError:  # different drives
        return False


class RunTestsExecutor:
    """``Executor`` for the test-only ``tests`` cluster."""

    cluster = CLUSTER
    actions = frozenset({ACTION})
    confinement = Confinement(workspace_bound=True, timeout_s=MAX_TIMEOUT_S, kills_tree=True)

    def __repr__(self) -> str:
        return "RunTestsExecutor()"

    # -- prepare: facts only -------------------------------------------------

    def prepare(
        self, scope: ExecutionScope, params: object, *, action: str
    ) -> PreparationResult:
        if action != ACTION:
            raise ValueError(f"RunTestsExecutor does not serve action {action!r}")
        if not isinstance(params, Mapping):
            raise ValueError("run params must be a mapping")
        workspace = str(params.get("workspace", ""))
        selector = str(params.get("selector") or "")
        timeout_s = params.get("timeout_s", 60)
        if (
            isinstance(timeout_s, bool) or not isinstance(timeout_s, (int, float))
            or not 0 < timeout_s <= MAX_TIMEOUT_S
        ):
            raise ValueError(f"timeout_s must be in (0, {MAX_TIMEOUT_S}], got {timeout_s!r}")

        root = Path(os.path.realpath(scope.workspace_root))
        requested = workspace if not selector else f"{workspace}/{selector}"

        def refuse(reason: ContainmentReason, resolved: Path | None = None) -> PreparationRefusal:
            endpoint = EndpointEvidence(
                role=EndpointRole.TARGET, requested_path=requested, reason=reason,
                resolved_path=str(resolved) if resolved is not None else None,
            )
            return PreparationRefusal(
                evidence=ContainmentEvidence(client_root=str(root), endpoints=(endpoint,)),
                reason=reason, role=EndpointRole.TARGET,
            )

        if not workspace or not SELECTOR_PATTERN.fullmatch(workspace):
            return refuse(ContainmentReason.INVALID_PATH)
        if selector and not SELECTOR_PATTERN.fullmatch(selector):
            return refuse(ContainmentReason.INVALID_PATH)
        ws = Path(os.path.realpath(root / workspace))
        if not _within(ws, root):
            return refuse(ContainmentReason.WORKSPACE_BOUNDARY_VIOLATION, ws)
        if not ws.exists():
            return refuse(ContainmentReason.PATH_NOT_FOUND, ws)
        if not ws.is_dir():
            return refuse(ContainmentReason.NOT_A_DIRECTORY, ws)

        target, kind = ws, TargetKind.DIRECTORY
        if selector:
            target = Path(os.path.realpath(ws / selector))
            if not _within(target, ws):
                return refuse(ContainmentReason.WORKSPACE_BOUNDARY_VIOLATION, target)
            if not target.exists():
                return refuse(ContainmentReason.FILE_NOT_FOUND, target)
            if not target.is_file():
                return refuse(ContainmentReason.NOT_A_FILE, target)
            kind = TargetKind.FILE

        endpoint = EndpointEvidence(
            role=EndpointRole.TARGET, requested_path=requested, resolved_path=str(target),
            relative_path=_relative(target, root), target_kind=kind,
        )
        return PreparedExecution(
            client_id=scope.client_id, action=action, cluster=CLUSTER,
            params=RunParams(
                workspace=str(ws),
                selector=_relative(target, ws) if selector else "",
                timeout_s=float(timeout_s),
            ),
            containment=ContainmentEvidence(client_root=str(root), endpoints=(endpoint,)),
            scope=scope,
        )

    # -- execute -------------------------------------------------------------

    def execute(self, prepared: PreparedExecution) -> ExecutionResult:
        params = prepared.params
        if not isinstance(params, RunParams):
            raise ValueError("RunTestsExecutor executes only its own prepared runs")
        # Re-resolve before acting: the workspace must still be under the root.
        root = Path(os.path.realpath(prepared.containment.client_root))
        workspace = Path(os.path.realpath(params.workspace))
        if not _within(workspace, root) or not workspace.is_dir():
            raise ValueError("workspace no longer contained")

        popen_kwargs: dict[str, Any] = {
            "cwd": str(workspace),
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.STDOUT,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
        }
        if os.name == "nt":
            popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            popen_kwargs["start_new_session"] = True  # own process group

        started = time.monotonic()
        proc = subprocess.Popen(
            [sys.executable, "-c", _RUNNER, params.selector], **popen_kwargs
        )
        timed_out = False
        try:
            output, _ = proc.communicate(timeout=params.timeout_s)
        except subprocess.TimeoutExpired:
            timed_out = True
            kill_tree(proc.pid)
            try:
                output, _ = proc.communicate(timeout=_DRAIN_TIMEOUT_S)
            except subprocess.TimeoutExpired:
                proc.kill()
                output, _ = proc.communicate()
        duration_ms = int((time.monotonic() - started) * 1000)

        lines = [line for line in (output or "").splitlines() if line.strip()]
        summary = (lines[-1] if lines else f"exit {proc.returncode}")[:SUMMARY_MAX_CHARS]
        if timed_out:
            summary = f"timed out after {params.timeout_s:g}s"
        return ExecutionResult(outcome="success", payload={
            "exit": proc.returncode,
            "summary": summary,
            "duration_ms": duration_ms,
            "timed_out": timed_out,
        })


def kill_tree(pid: int) -> None:
    """Kill ``pid`` and every descendant: ``taskkill /T /F`` on Windows, the
    process group (the run is its leader) on POSIX."""
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(pid)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
        )
        return
    try:
        os.killpg(pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
