"""Gepetto-owned execution seam for replaceable assessment engines."""

from __future__ import annotations

import math
import multiprocessing
import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Protocol, runtime_checkable

from .contracts import AssessmentResult, AssessmentSubject, AssessmentTask
from .records import FailureOrigin


class AssessmentExecutionError(RuntimeError):
    """An engine could not produce a canonical assessment result.

    `error_type` is the class that actually failed. It is this class unless the
    error was re-raised from the spawned Method-v2 worker, where it names the
    worker-side exception (F158-04).
    """

    def __init__(
        self,
        message: str,
        *,
        failure_origin: FailureOrigin = FailureOrigin.HARNESS,
        timeout: bool = False,
        error_type: str | None = None,
    ) -> None:
        super().__init__(message)
        self.failure_origin = failure_origin
        self.timeout = timeout
        self.error_type = error_type or type(self).__name__


class UnboundWorkerError(RuntimeError):
    """The spawned worker would run other package code than its parent (BL-168 AP-4).

    Never a row outcome: the runner re-raises it, so a run whose worker is not
    bound to the parent's proven code stops before anything is published.
    """


#: The root the parent's package code runs from; its worker must run the same code.
_SOURCE_ROOT = Path(__file__).resolve().parents[3]
_PACKAGE = __name__.split(".")[0]


def _unbound_modules(root: Path) -> list[str]:
    """Loaded package modules, or package path entries, outside `root`.

    The worker's side of the parent's source-origin check (the productive
    entry proves the parent before its first write): the same rule, kept local
    because this module may not import that one.
    """
    root = root.resolve()
    unbound = []
    for name, module in sorted(sys.modules.items()):
        if module is None or (name != _PACKAGE and not name.startswith(_PACKAGE + ".")):
            continue
        origin = getattr(module, "__file__", None)
        locations = ([origin] if origin else []) + [str(entry) for entry in (getattr(module, "__path__", None) or ())]
        outside = []
        for location in locations:
            try:
                inside = Path(os.path.abspath(location)).resolve().is_relative_to(root)
            except (OSError, RuntimeError):
                inside = False
            if not inside:
                outside.append(location)
        if not locations or outside:
            unbound.append(f"{name}: {outside[0] if outside else 'no file location'}")
    return unbound


@dataclass(frozen=True, slots=True)
class AssessmentRecovery:
    """One completed durable execution remapped by its owning adapter."""

    result: AssessmentResult
    source_location: Path

    def __post_init__(self) -> None:
        if not isinstance(self.result, AssessmentResult):
            raise AssessmentExecutionError(
                "recovery result must be an AssessmentResult"
            )
        object.__setattr__(self, "source_location", Path(self.source_location))


@dataclass(frozen=True, slots=True)
class AssessmentExecutionTarget:
    """Connection material for an already-running assessment endpoint."""

    endpoint: str
    api_key: str | None = field(default=None, repr=False)
    provider_model_id: str | None = None
    provider_max_model_len: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.endpoint, str) or not self.endpoint.strip():
            raise AssessmentExecutionError("execution target endpoint must be non-empty")
        if self.api_key is not None and (
            not isinstance(self.api_key, str) or not self.api_key
        ):
            raise AssessmentExecutionError(
                "execution target api_key must be null or non-empty"
            )
        if self.provider_model_id is not None and (
            not isinstance(self.provider_model_id, str)
            or not self.provider_model_id.strip()
        ):
            raise AssessmentExecutionError(
                "execution target provider_model_id must be null or non-empty"
            )
        if self.provider_max_model_len is not None and (
            isinstance(self.provider_max_model_len, bool)
            or not isinstance(self.provider_max_model_len, int)
            or self.provider_max_model_len <= 0
        ):
            raise AssessmentExecutionError(
                "execution target provider_max_model_len must be null or positive"
            )


@runtime_checkable
class AssessmentExecutionEngine(Protocol):
    """Preflight, validate, recover, or execute through one engine adapter."""

    def preflight_target(
        self,
        *,
        subject: AssessmentSubject,
        target: AssessmentExecutionTarget,
    ) -> AssessmentExecutionTarget: ...

    def validate_target(
        self,
        *,
        subject: AssessmentSubject,
        target: AssessmentExecutionTarget,
    ) -> None: ...

    def recover_completed(
        self,
        *,
        subject: AssessmentSubject,
        task: AssessmentTask,
        target: AssessmentExecutionTarget,
        evidence_dir: Path,
    ) -> AssessmentRecovery | None: ...

    def execute(
        self,
        *,
        subject: AssessmentSubject,
        task: AssessmentTask,
        target: AssessmentExecutionTarget,
        evidence_dir: Path,
    ) -> AssessmentResult: ...


@dataclass(frozen=True)
class ExecutionDeadline:
    """Absolute monotonic deadline; includes setup, tools and evidence mapping."""

    expires_at: float
    clock: Callable[[], float] = field(default=time.monotonic, repr=False, compare=False)

    def __post_init__(self):
        if type(self.expires_at) not in (int, float) or not math.isfinite(self.expires_at):
            raise AssessmentExecutionError("deadline must be finite")

    def remaining_seconds(self) -> float:
        remaining = self.expires_at - self.clock()
        if remaining <= 0:
            raise AssessmentExecutionError("execution deadline exhausted", timeout=True)
        return remaining


def _method_worker(connection, payload):
    """Spawn entry: only plain JSON values cross the process boundary."""
    if os.name != "nt":
        os.setsid()
    try:
        # BL-168 AP-4 (MUST 2): the spawn child inherits the parent's import path and cwd;
        # this proves it resolved the same code before any engine runs.
        root = payload.get("source_root")
        unbound = [] if root is None else _unbound_modules(Path(root))
        if unbound:
            raise UnboundWorkerError(f"UNBOUND_CHILD: worker modules outside {root}: {unbound[:5]}")
        from .inspect_adapter import InspectExecutionEngine
        task = AssessmentTask.from_dict(payload["task"])
        subject = AssessmentSubject.from_dict(payload["subject"])
        target = AssessmentExecutionTarget(**payload["target"])
        deadline = ExecutionDeadline(payload["expires_at"])
        # BL-158 WO-4-B (DP28): one CALIBRATION run's request overrides, plain values.
        overrides = payload.get("request_overrides")
        if "catalog_spec" in task.inputs:
            from .catalog_engine import CatalogExecutionEngine, CatalogTaskSpec
            spec = dict(task.inputs["catalog_spec"])
            spec.pop("schema_version")
            engine = CatalogExecutionEngine([CatalogTaskSpec(**spec)], request_overrides=overrides)
        elif task.assets.get("engine") == "pretest":
            # BL-158 WO-1-C2: protocol-level checks, same wall and deadline.
            if overrides:
                raise AssessmentExecutionError("PRETEST runs the bound Subject's sampling, never overrides")
            from fractions import Fraction

            from .instruments.pretest.engine import PretestExecutionEngine
            # BL-158 WO-5-A (F158-60): the run's Subject factor scales each check's own limit.
            factor = payload.get("pretest_time_factor") or {"numerator": 1, "denominator": 1}
            engine = PretestExecutionEngine(time_factor=Fraction(factor["numerator"], factor["denominator"]))
        else:
            # The run's resolved oracle runtime crosses the wall as plain values (WO-1-D2).
            oracle = payload.get("oracle_runtime")
            if oracle is not None:
                from .oracle_runtime import OracleRuntime
                oracle = OracleRuntime(**oracle)
            engine = InspectExecutionEngine(oracle_runtime=oracle, request_overrides=overrides)
        deadline.remaining_seconds()
        target = engine.preflight_target(subject=subject, target=target)
        result = engine.execute(subject=subject, task=task, target=target,
                                evidence_dir=Path(payload["evidence_dir"]), deadline=deadline)
        deadline.remaining_seconds()
        connection.send({"result": result.to_dict()})
    except Exception as error:
        # Lossless across the wall (F158-04): the original class, message and
        # origin. An exception that names no origin is the engine's own: HARNESS.
        origin = getattr(error, "failure_origin", None)
        connection.send({"error": getattr(error, "error_type", None) or type(error).__name__,
                         "message": str(error),
                         "failure_origin": origin.value if isinstance(origin, FailureOrigin) else None,
                         "timeout": bool(isinstance(error, TimeoutError) or getattr(error, "timeout", False))})
    finally:
        connection.close()


def _stop_worker(process):
    """Kill the owned process tree, including any repository oracle child."""
    if not process.is_alive():
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                       capture_output=True, timeout=5, check=False,
                       creationflags=subprocess.CREATE_NO_WINDOW)
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            process.kill()
    process.join(timeout=1)
    if process.is_alive():
        process.kill()
        process.join(timeout=1)


class MethodExecutionEngine:
    """Hard wall boundary for Method-v2; V1's synchronous seam is unchanged.

    The worker's request deadlines are cooperative; the parent's process deadline
    also bounds imports, preflight, dataset construction and blocking file tools.
    """

    safety_maximum_ms = 18000000

    def __init__(self, *, oracle_runtime=None) -> None:
        #: The run's resolved `oracle_runtime.OracleRuntime` (WO-1-D2), or None.
        self.oracle_runtime = oracle_runtime

    def execute(self, *, subject, task, target, evidence_dir, deadline, request_overrides=None,
                pretest_time_factor=None):
        """`request_overrides` (BL-158 WO-4-B): a CALIBRATION run's overrides for this task only.
        `pretest_time_factor` (WO-5-A): `{numerator, denominator}`, the Subject factor a PRETEST
        check scales its own limit by."""
        from dataclasses import asdict
        context = multiprocessing.get_context("spawn")
        reader, writer = context.Pipe(duplex=False)
        payload = {"subject": subject.to_dict(), "task": task.to_dict(),
                   "target": asdict(target), "evidence_dir": str(evidence_dir),
                   "expires_at": deadline.expires_at, "source_root": str(_SOURCE_ROOT)}
        if self.oracle_runtime is not None:
            payload["oracle_runtime"] = self.oracle_runtime.to_dict()
        if request_overrides:
            payload["request_overrides"] = dict(request_overrides)
        if pretest_time_factor:
            payload["pretest_time_factor"] = dict(pretest_time_factor)
        process = context.Process(target=_method_worker, args=(writer, payload))
        try:
            deadline.remaining_seconds()
            process.start()
            writer.close()
            if not reader.poll(deadline.remaining_seconds()):
                raise AssessmentExecutionError("execution deadline exhausted", timeout=True)
            try:
                message = reader.recv()
            except EOFError as error:
                raise AssessmentExecutionError("execution worker exited without evidence") from error
            deadline.remaining_seconds()
            if message.get("error") == UnboundWorkerError.__name__:
                raise UnboundWorkerError(message.get("message"))
            if "error" in message:
                origin = message.get("failure_origin")
                raise AssessmentExecutionError(
                    message.get("message") or message["error"],
                    failure_origin=FailureOrigin(origin) if origin else FailureOrigin.HARNESS,
                    timeout=message["timeout"], error_type=message["error"])
            return AssessmentResult.from_dict(message["result"])
        finally:
            if process.pid is not None:
                _stop_worker(process)
                process.join(timeout=1)
                process.close()
            reader.close()
            writer.close()
