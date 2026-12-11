"""Execution contract: what an executor receives, what it returns, and the
shape of an executor.

Two phases (BL-165 D4, AP-3 additive): ``prepare(scope, params, action=...)``
establishes the containment facts and returns a ``PreparationResult`` -- a
``PreparedExecution`` or a typed ``PreparationRefusal`` -- before any approval
state exists; ``execute(prepared)`` acts. ``ExecutionScope`` and
``Confinement`` are primitives only, so an executor never sees an M2 or MK
type.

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

from os_organism.EC.contracts.containment import (
    ROOT_REASONS,
    ContainmentEvidence,
    ContainmentReason,
    EndpointRole,
)
from os_organism.EC.contracts.domains.fileops import FailureReason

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


def _require_count(owner: str, name: str, value: object) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{owner}: {name} must be an int >= 0, got {value!r}")


@dataclass(frozen=True, slots=True)
class ExecutionScope:
    """Who an operation runs for and inside what, as primitives (no MK/M2 type).

    ``workspace_root`` is the client's root as the gate read it -- untrusted
    input, re-resolved by the executor. ``max_lines`` / ``max_bytes`` are the
    client's limits snapshot (0 = the executor's documented default).
    ``channel`` names the entry surface (e.g. ``mcp`` / ``http`` / ``worker``).
    """

    client_id: str
    workspace_root: str
    max_lines: int
    max_bytes: int
    channel: str

    def __post_init__(self) -> None:
        owner = "ExecutionScope"
        _require_text(owner, "client_id", self.client_id)
        _require_text(owner, "workspace_root", self.workspace_root)
        _require_text(owner, "channel", self.channel)
        _require_count(owner, "max_lines", self.max_lines)
        _require_count(owner, "max_bytes", self.max_bytes)


@dataclass(frozen=True, slots=True)
class Confinement:
    """What an executor guarantees about the blast radius of ``execute``:
    bound to the client workspace, an optional wall-clock limit, and whether a
    timeout kills the whole process tree."""

    workspace_bound: bool
    timeout_s: float | None
    kills_tree: bool

    def __post_init__(self) -> None:
        owner = "Confinement"
        for name in ("workspace_bound", "kills_tree"):
            if not isinstance(getattr(self, name), bool):
                raise ValueError(f"{owner}: {name} must be a bool")
        if self.timeout_s is not None and (
            isinstance(self.timeout_s, bool)
            or not isinstance(self.timeout_s, (int, float))
            or self.timeout_s <= 0
        ):
            raise ValueError(f"{owner}: timeout_s must be > 0 or None, got {self.timeout_s!r}")
        if self.kills_tree and self.timeout_s is None:
            raise ValueError(f"{owner}: kills_tree needs a timeout_s")


@dataclass(frozen=True, slots=True)
class PreparedExecution:
    """One authorized, contained operation, ready for its executor.

    ``params`` are the validated action parameters, held opaquely: any frozen
    dataclass instance (the M2 params family is one). Preparing an operation
    whose containment failed is a contract violation -- the gate refuses
    before anything is prepared.

    AP-3 additions (optional, so AP-2 producers stay valid): ``scope`` -- the
    ``ExecutionScope`` ``prepare`` ran under (same ``client_id``); ``artifact``
    -- an executor-private preparation result held opaquely (e.g. a move plan
    with the endpoint fingerprints a pending request must record).
    """

    client_id: str
    action: str
    cluster: str
    params: object
    containment: ContainmentEvidence
    scope: ExecutionScope | None = None
    artifact: object | None = None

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
        if self.scope is not None:
            if not isinstance(self.scope, ExecutionScope):
                raise ValueError(f"{owner}: scope must be an ExecutionScope")
            if self.scope.client_id != self.client_id:
                raise ValueError(f"{owner}: scope.client_id differs from client_id")


@dataclass(frozen=True, slots=True)
class PreparationRefusal:
    """``prepare`` declined: nothing is prepared and no approval state may be
    created for it (P9).

    Exactly one kind:
      containment -- ``reason`` is the ``ContainmentReason``, ``failure``
        None. A root reason equals ``evidence.root_reason``; an endpoint
        reason is the reason of the endpoint named by ``role`` (the producer's
        check order decides which endpoint refused first, so it need not be
        the evidence's first uncontained endpoint);
      plan -- the endpoints are contained but the operation's own plan is
        refused (e.g. a move onto an existing destination): ``reason`` None,
        ``failure`` the typed ``FailureReason``, ``payload`` exactly its
        ``data_fields``.
    ``role`` names the endpoint the refusal is about (optional for a root
    reason, where it records which endpoint's resolution met the root fault).
    ``detail`` is the producer's free text (never normative, reason text only).
    """

    evidence: ContainmentEvidence
    reason: ContainmentReason | None = None
    role: EndpointRole | None = None
    failure: FailureReason | None = None
    payload: Mapping[str, Any] | None = None
    detail: str | None = None

    def __post_init__(self) -> None:
        owner = "PreparationRefusal"
        if not isinstance(self.evidence, ContainmentEvidence):
            raise ValueError(f"{owner}: evidence must be ContainmentEvidence")
        if self.payload is not None:
            if not isinstance(self.payload, Mapping):
                raise ValueError(f"{owner}: payload must be a mapping or None")
            object.__setattr__(self, "payload", MappingProxyType(dict(self.payload)))
        if self.detail is not None and not isinstance(self.detail, str):
            raise ValueError(f"{owner}: detail must be a string or None")
        if self.role is not None and not isinstance(self.role, EndpointRole):
            raise ValueError(f"{owner}: role must be an EndpointRole or None")
        if self.reason is not None:
            if not isinstance(self.reason, ContainmentReason):
                raise ValueError(f"{owner}: reason must be a ContainmentReason")
            if self.failure is not None or self.payload is not None:
                raise ValueError(f"{owner}: a containment refusal carries no failure/payload")
            if self.reason in ROOT_REASONS:
                if self.evidence.root_reason is not self.reason:
                    raise ValueError(f"{owner}: a root reason must be the evidence's root_reason")
                return
            endpoint = next(
                (e for e in self.evidence.endpoints if e.role is self.role), None
            )
            if endpoint is None or endpoint.reason is not self.reason:
                raise ValueError(
                    f"{owner}: an endpoint reason needs the role of an endpoint "
                    "carrying that reason"
                )
            return
        if not isinstance(self.failure, FailureReason):
            raise ValueError(f"{owner}: needs a ContainmentReason or a FailureReason")
        if not self.evidence.contained:
            raise ValueError(f"{owner}: a plan refusal needs contained evidence")
        carried = frozenset(self.payload or ())
        if carried != frozenset(self.failure.data_fields):
            raise ValueError(
                f"{owner}: refusal {self.failure.name!r} must carry exactly "
                f"{sorted(self.failure.data_fields)}, got {sorted(carried)}"
            )


PreparationResult = PreparedExecution | PreparationRefusal
"""What ``Executor.prepare`` returns."""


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
    executes, its confinement, and two calls -- ``prepare`` (facts only, no
    side effect, no approval state) then ``execute``. Structural -- nothing
    registers by subclassing."""

    cluster: str
    actions: frozenset[str]
    confinement: Confinement

    def prepare(
        self, scope: ExecutionScope, params: object, *, action: str
    ) -> PreparationResult: ...

    def execute(self, prepared: PreparedExecution) -> ExecutionResult: ...
