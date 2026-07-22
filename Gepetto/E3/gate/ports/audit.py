"""Protocol/DTO/error contracts only: audit emission (concept §3.8).

Audit records what happened, never how well it went. The event DTOs are frozen
dataclasses with closed field sets, so a score has no slot to occupy.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

EVENT_ASSESSMENT_STARTED = "assessment_started"
EVENT_RUNTIME_START_REQUESTED = "runtime_start_requested"
EVENT_RUN_COMPLETED = "run_completed"
EVENT_RUN_INVALID = "run_invalid"
EVENT_ASSESSMENT_COMPLETED = "assessment_completed"

AUDIT_EVENT_TYPES = (
    EVENT_ASSESSMENT_STARTED,
    EVENT_RUNTIME_START_REQUESTED,
    EVENT_RUN_COMPLETED,
    EVENT_RUN_INVALID,
    EVENT_ASSESSMENT_COMPLETED,
)


@dataclass(frozen=True)
class AssessmentStarted:
    event_type: str
    occurred_at: str
    subject_id: str
    campaign_id: str
    correlation_id: str


@dataclass(frozen=True)
class RuntimeStartRequested:
    event_type: str
    occurred_at: str
    subject_id: str
    run_event_id: str
    launch_reference: str
    correlation_id: str


@dataclass(frozen=True)
class RunCompleted:
    event_type: str
    occurred_at: str
    subject_id: str
    run_event_id: str
    bundle_path: str
    correlation_id: str


@dataclass(frozen=True)
class RunInvalid:
    event_type: str
    occurred_at: str
    subject_id: str
    run_event_id: str
    invalid_reasons: tuple[str, ...]
    correlation_id: str


@dataclass(frozen=True)
class AssessmentCompleted:
    event_type: str
    occurred_at: str
    subject_id: str
    campaign_id: str
    run_event_ids: tuple[str, ...]
    correlation_id: str


AUDIT_EVENT_DTOS = (
    AssessmentStarted,
    RuntimeStartRequested,
    RunCompleted,
    RunInvalid,
    AssessmentCompleted,
)


class AuditContractError(ValueError):
    """Event violates the audit contract."""


@runtime_checkable
class AuditEventPort(Protocol):
    def emit(self, event: object) -> None: ...
