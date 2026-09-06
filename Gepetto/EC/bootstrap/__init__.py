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
#   MainHost bootstrap — deterministic, evidence-capable start of the five
#   managed Workbench services. Holds the pure decision core (service facts,
#   preflight, port classification, plan) and the impure apply half (spawn,
#   campaign lock, capture, report) behind the `gepetto.cmd` operator entry.
# DocID: "ec-bootstrap-pkg-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.Config.Loader"
# DependsOn: []
# ---

"""
MainHost Bootstrap — facts + plan core (BL-085 AP-1).

Pipeline (concept D3 "plan/apply", P11 core):

    facts + preflight results + observations   ->  plan()   ->  StartPlan
    StartPlan                                  ->  apply()  ->  campaign outcome

Both halves live here. `plan()` stays a pure function regardless: it never
spawns, never touches the OS, never calls `exit()`, and returns a result for
the caller to act on.

Module map — the pure decision core:
  facts         service knowledge as data (D3) — no orchestration branches
  observations  the injection boundary: what the impure edge must supply
  preflight     pure prerequisite verdict incl. the L3 ENV mapping
  ports         pure port classifier (AC4 + L2)
  planning      pure plan generation + campaign verdict (L4)
  report        the terminal report and the single verdict -> exit-code map

...and the impure half, which is allowed to change things:
  probes        the sanctioned read-only edge — collectors, never mutation
  campaign      apply(): lock, DB preflight, ENV export, spawns, evidence waits
  spawn         pane spawn seams + App Execution Alias resolution
  lock          the campaign lock (L1) and Win32 process liveness
  capture       transition logs, phase marks, campaign.json
  __main__      the operator CLI behind `gepetto.cmd` — composes, decides nothing

Boundary:
  - Config is read ONLY through `Gepetto.config.loader` (AC8); this package
    owns no ENV precedence, no defaulting and no config semantics.
  - Managed scope is the five launcher-started services (D6). The tunnel and
    the MCP stdio adapters are explicitly out (P7).
  - No resident monitor and no STOP/RESTART lifecycle exist by design (D2).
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
from .report import AUTHORITY_VACUUM, CampaignReport, LivingService, render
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
    "AUTHORITY_VACUUM",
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
