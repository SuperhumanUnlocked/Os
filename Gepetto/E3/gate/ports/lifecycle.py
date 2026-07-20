"""Protocol/DTO/error contracts only: subject lifecycle (concept §3.8)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable


@dataclass(frozen=True)
class LaunchInstruction:
    """References a procedure the operator runs; never a composed shell string."""

    launch_reference: str
    endpoint_reference: str
    readiness_budget: int
    bundle_path: str
    run_event_id: str


@dataclass(frozen=True)
class PreparedRun:
    subject_id: str
    campaign_id: str
    run_event_id: str
    bundle_path: str
    instruction: LaunchInstruction


@dataclass(frozen=True)
class AttachResult:
    run_state: str
    run_validity: str
    invalid_reasons: tuple[str, ...] = ()
    observability_gaps: tuple[str, ...] = ()
    bundle_path: str = ""


@dataclass(frozen=True)
class RunStatus:
    run_event_id: str
    bundle_path: str
    state_dir: str
    classification: str


class LifecycleError(RuntimeError):
    """Lifecycle contract violated (wrong state, ineligible subject)."""


@runtime_checkable
class ManualPrpLifecyclePort(Protocol):
    def prepare(self, snapshot: dict) -> PreparedRun: ...

    def attach_evidence(
        self, prepared: PreparedRun, init_log_path: str, device_state_path: str
    ) -> AttachResult: ...

    def execute(self, prepared: PreparedRun) -> AttachResult: ...

    def abort(self, prepared: PreparedRun, reason: str) -> AttachResult: ...

    def status(self) -> tuple[RunStatus, ...]: ...
