"""Execution contract: what an executor receives, what it returns, and the
shape of an executor.

A dumb container (PL R1-R3, BL-165 AP-2): types, invariants and a structural
Protocol. No executor lives here, nothing is executed, and nothing imports a
runtime package. Executors are extracted from the M2 router in AP-3.

Precedents: the frozen params family in ``M2/flow/operation_params.py`` (the
``params`` carried here are such an object, held opaquely -- this module never
imports M2); the closed refusal set ``domains/fileops.FailureReason``.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Literal, Protocol, runtime_checkable

from Gepetto.EC.contracts.containment import ContainmentEvidence
from Gepetto.EC.contracts.domains.fileops import FailureReason

ExecutionOutcome = Literal["success", "refused"]
"""``success``: the action ran. ``refused``: the executor declined with a typed
``FailureReason`` (e.g. stale_base, destination_exists) and changed nothing.
An executor fault is an exception, never a result."""

_OUTCOMES: frozenset[str] = frozenset({"success", "refused"})


def _require_text(owner: str, name: str, value: object) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{owner}: {name} must be a non-empty string, got {value!r}")


def _is_frozen_dataclass_instance(value: object) -> bool:
    return (
        dataclasses.is_dataclass(value)
        and not isinstance(value, type)
        and type(value).__dataclass_params__.frozen  # type: ignore[attr-defined]
    )


@dataclass(frozen=True, slots=True)
class PreparedExecution:
    """One authorized, contained operation, ready for its executor.

    ``params`` are the validated action parameters, held opaquely: any frozen
    dataclass instance (the M2 params family is one). Preparing an operation
    whose containment failed is a contract violation -- the gate refuses
    before anything is prepared.
    """

    client_id: str
    action: str
    cluster: str
    params: object
    containment: ContainmentEvidence

    def __post_init__(self) -> None:
        owner = "PreparedExecution"
        _require_text(owner, "client_id", self.client_id)
        _require_text(owner, "action", self.action)
        _require_text(owner, "cluster", self.cluster)
        if not _is_frozen_dataclass_instance(self.params):
            raise ValueError(f"{owner}: params must be a frozen dataclass instance")
        if not isinstance(self.containment, ContainmentEvidence):
            raise ValueError(f"{owner}: containment must be ContainmentEvidence")
        if not self.containment.contained:
            raise ValueError(
                f"{owner}: containment failed ({self.containment.reason.value}); "
                "an uncontained operation is never prepared"
            )


@dataclass(frozen=True, slots=True)
class ExecutionResult:
    """What an executor returns.

    ``success``: ``failure`` is None; ``payload`` is the action's result data
    (or None). ``refused``: ``failure`` names the typed reason and ``payload``
    carries exactly that reason's ``data_fields`` (None when it declares none).
    ``payload`` is the only untyped region and is stored read-only.
    """

    outcome: ExecutionOutcome
    payload: Mapping[str, Any] | None = None
    failure: FailureReason | None = None

    def __post_init__(self) -> None:
        owner = "ExecutionResult"
        if self.outcome not in _OUTCOMES:
            raise ValueError(f"{owner}: outcome {self.outcome!r} not in {sorted(_OUTCOMES)}")
        if self.payload is not None:
            if not isinstance(self.payload, Mapping):
                raise ValueError(f"{owner}: payload must be a mapping or None")
            object.__setattr__(self, "payload", MappingProxyType(dict(self.payload)))
        if self.outcome == "success":
            if self.failure is not None:
                raise ValueError(f"{owner}: a success carries no failure")
            return
        if not isinstance(self.failure, FailureReason):
            raise ValueError(f"{owner}: a refusal needs a FailureReason")
        carried = frozenset(self.payload or ())
        if carried != frozenset(self.failure.data_fields):
            raise ValueError(
                f"{owner}: refusal {self.failure.name!r} must carry exactly "
                f"{sorted(self.failure.data_fields)}, got {sorted(carried)}"
            )

    @property
    def ok(self) -> bool:
        return self.outcome == "success"


@runtime_checkable
class Executor(Protocol):
    """The shape every executor has: the cluster it serves, the actions it
    executes, and one call. Structural -- nothing registers by subclassing."""

    cluster: str
    actions: frozenset[str]

    def execute(self, prepared: PreparedExecution) -> ExecutionResult: ...
