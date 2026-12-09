"""MainHost Bootstrap — START campaign machinery.

    facts + preflight + observations  ->  plan()   ->  StartPlan
    StartPlan                         ->  apply()  ->  campaign outcome

`plan()` is pure: it never spawns, never touches the OS, never calls `exit()`.
Operator STOP/STATUS/RESTART live in `os_organism.EC.mainhost_lifecycle`; this
package does not grow a resident monitor.

Module map — pure decision core:
  facts, observations, preflight, ports, planning, report

Impure half:
  probes, campaign (apply), spawn, lock (facade to the lifecycle guard),
  capture, __main__ (CLI: parse argv, print, return OperationResult.exit_code)

Boundary:
  - Config is read ONLY through `os_organism.config.loader` (AC8).
  - Managed scope is six services: the five launcher-started Workbench
    services and the optional Epoptis Observer (`epoptis`). Tunnel and MCP
    stdio adapters are out. Heavy is a separate lifecycle scope.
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
