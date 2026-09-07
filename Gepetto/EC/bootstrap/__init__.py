# ---
# Header_Standard: "V1.4"
# Title: "MainHost Bootstrap Package"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.Bootstrap"
# FilePath: "Gepetto/EC/bootstrap/__init__.py"
# Layer: "Execution"
# C4_Level: "Container"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   MainHost bootstrap — START campaign machinery for the five Workbench
#   services: facts, preflight, port classification, plan, apply. Operator
#   verbs start|status|stop|restart are dispatched by __main__ into
#   MainHostOperations.
# DocID: "ec-bootstrap-pkg-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.Config.Loader"
# DependsOn: []
# ---

"""MainHost Bootstrap — START campaign machinery.

    facts + preflight + observations  ->  plan()   ->  StartPlan
    StartPlan                         ->  apply()  ->  campaign outcome

`plan()` is pure: it never spawns, never touches the OS, never calls `exit()`.
Operator STOP/STATUS/RESTART live in `Gepetto.EC.mainhost_lifecycle`; this
package does not grow a resident monitor.

Module map — pure decision core:
  facts, observations, preflight, ports, planning, report

Impure half:
  probes, campaign (apply), spawn, lock (facade to the lifecycle guard),
  capture, __main__ (CLI: parse argv, print, return OperationResult.exit_code)

Boundary:
  - Config is read ONLY through `Gepetto.config.loader` (AC8).
  - Managed scope is the five launcher-started services. Tunnel and MCP stdio
    adapters are out. Heavy is a separate lifecycle scope.
"""

from __future__ import annotations

from .campaign import (
    Runtime,
    apply,
    campaign_outcome,
    default_runtime,
    export_env,
)
from .capture import CaptureStore, TransitionRecord
from .facts import (
    SERVICE_FACTS,
    CwdAnchor,
    EvidenceKind,
    LaunchKind,
    LaunchSpec,
    LifecycleFact,
    LifecycleResourceKind,
    ServiceFact,
    StartupEvidence,
    fact_for,
    managed_identities,
    resolve_placeholders,
)
from .lock import CampaignLock, LockHolder, LockOutcome
from .observations import (
    CampaignObservations,
    EnvironmentObservation,
    EvidenceObservation,
    PersistenceDryRun,
    PortObservation,
    PortUsabilityProof,
    ProcessObservation,
)
from .planning import (
    BlockReason,
    CampaignCause,
    CampaignVerdict,
    PlanAction,
    ServicePlan,
    StartPlan,
    plan,
)
from .ports import PortClass, PortClassification, classify_port, owner_signature
from .preflight import (
    CheckStatus,
    PreflightCheck,
    PreflightResult,
    caddyfile_env_keys,
    required_env_keys,
    run_preflight,
)
from .report import CampaignReport, LivingService, render
from .spawn import (
    DirectSpawner,
    ServiceLaunch,
    Spawner,
    SpawnResult,
    WindowsTerminalSpawner,
)

__version__ = "0.1.0-dev"

__all__ = [
    "apply",
    "BlockReason",
    "caddyfile_env_keys",
    "campaign_outcome",
    "CampaignCause",
    "CampaignLock",
    "CampaignObservations",
    "CampaignReport",
    "CampaignVerdict",
    "CaptureStore",
    "CheckStatus",
    "classify_port",
    "CwdAnchor",
    "default_runtime",
    "DirectSpawner",
    "EnvironmentObservation",
    "EvidenceKind",
    "EvidenceObservation",
    "export_env",
    "fact_for",
    "LaunchKind",
    "LaunchSpec",
    "LifecycleFact",
    "LifecycleResourceKind",
    "LivingService",
    "LockHolder",
    "LockOutcome",
    "managed_identities",
    "owner_signature",
    "PersistenceDryRun",
    "plan",
    "PlanAction",
    "PortClass",
    "PortClassification",
    "PortObservation",
    "PortUsabilityProof",
    "PreflightCheck",
    "PreflightResult",
    "ProcessObservation",
    "render",
    "required_env_keys",
    "resolve_placeholders",
    "run_preflight",
    "Runtime",
    "SERVICE_FACTS",
    "ServiceFact",
    "ServiceLaunch",
    "ServicePlan",
    "Spawner",
    "SpawnResult",
    "StartPlan",
    "StartupEvidence",
    "TransitionRecord",
    "WindowsTerminalSpawner",
]
