# ---
# Header_Standard: "V1.4"
# Title: "MainHost Lifecycle Authority"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.MainHostLifecycle"
# FilePath: "Gepetto/EC/mainhost_lifecycle/__init__.py"
# Layer: "Execution"
# C4_Level: "Container"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Bounded MainHost lifecycle authority for the five Workbench services:
#   typed observation, one reclaimable mutation guard, pure controller
#   decisions, measured Windows leaf control, and one operation API for
#   START, STATUS, STOP and RESTART.
# DocID: "ec-mainhost-lifecycle-pkg-001"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Bootstrap.Facts"]
# DependsOn: []
# ---

"""MainHost lifecycle authority (BL-145).

Managed scope is exactly the identities in `SERVICE_FACTS`. Typed state, the
single mutation guard, controller decisions, Windows leaf control, and the
START|STATUS|STOP|RESTART operation API live here.
"""

from __future__ import annotations

from .controller import (
    MutationDecision,
    ScopeError,
    decide_mutation,
    derive_lifecycle_state,
    managed_facts,
    mutation_permitted,
    project_observation,
    project_scope,
    resolve_scope,
    scoped_facts,
    standalone_status,
    stop_order,
)
from .guard import (
    LOCK_FILENAME,
    CampaignLock,
    GuardReason,
    HolderVerdict,
    LifecycleGuard,
    LockHolder,
    LockOutcome,
    classify_holder,
    holder_is_live,
    process_is_live,
    process_start_marker,
)
from .models import (
    OPERATION_LOCAL_STATES,
    STATUS_STATES,
    LifecycleState,
    LifecycleVerb,
    MainHostProcessObservation,
    ObservationEvidence,
    OwnershipState,
    PresenceState,
    StatusState,
    new_observation,
)
from .win_process import (
    BreakResult,
    BreakStatus,
    DiscoveryVerdict,
    LeafDiscovery,
    ProcessIncarnation,
    ResourceProof,
    StopHooks,
    StopKind,
    StopResult,
    TerminateResult,
    TerminateStatus,
    discover_leaf,
    discover_service_leaf,
    mutation_allowed,
    prove_incarnation,
    prove_resource_reusable,
    retire_pane,
    same_incarnation,
    send_ctrl_break,
    stop_leaf,
    terminate_if_same,
)

__all__ = [
    "LOCK_FILENAME",
    "OPERATION_LOCAL_STATES",
    "STATUS_STATES",
    "CampaignLock",
    "GuardReason",
    "HolderVerdict",
    "LifecycleGuard",
    "LifecycleState",
    "LifecycleVerb",
    "LockHolder",
    "MainHostOperations",
    "OperationResult",
    "ExitClass",
    "HEAVY_UNCHANGED",
    "LockOutcome",
    "MainHostProcessObservation",
    "MutationDecision",
    "ObservationEvidence",
    "OwnershipState",
    "PresenceState",
    "ScopeError",
    "ServiceOutcome",
    "StatusState",
    "StopHooks",
    "StopKind",
    "StopResult",
    "TerminateResult",
    "TerminateStatus",
    "BreakResult",
    "BreakStatus",
    "DiscoveryVerdict",
    "LeafDiscovery",
    "ProcessIncarnation",
    "ResourceProof",
    "classify_holder",
    "discover_leaf",
    "discover_service_leaf",
    "decide_mutation",
    "derive_lifecycle_state",
    "holder_is_live",
    "managed_facts",
    "mutation_allowed",
    "mutation_permitted",
    "new_observation",
    "process_is_live",
    "process_start_marker",
    "project_observation",
    "project_scope",
    "prove_incarnation",
    "prove_resource_reusable",
    "resolve_scope",
    "run",
    "scoped_facts",
    "stop_order",
    "retire_pane",
    "same_incarnation",
    "send_ctrl_break",
    "standalone_status",
    "stop_leaf",
    "terminate_if_same",
]

_OPERATIONS_EXPORTS = frozenset(
    {
        "HEAVY_UNCHANGED",
        "ExitClass",
        "MainHostOperations",
        "OperationResult",
        "ServiceOutcome",
        "run",
    }
)


def __getattr__(name: str):
    # Lazy: bootstrap.lock imports this package via guard. Eagerly importing
    # operations would load campaign while campaign is still importing lock.
    if name in _OPERATIONS_EXPORTS:
        from . import operations as _operations

        return getattr(_operations, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
