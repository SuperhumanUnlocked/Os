# ---
# Header_Standard: "V1.4"
# Title: "MK Governance Topology Apply-Step"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.MK.Governance.TopologyApply"
# FilePath: "Gepetto/MK/governance/topology_apply.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "1 - Draft"
# Status: "Active"
# Summary: >
#   BL-062 AP-3.5c apply-step: provisions governance.db from the machine-local
#   client_topology.local.json using ONLY existing primitives (create_client /
#   replace_active_client_bindings / set_workspace_root, then the authz manifest
#   applier). Owns stage 2 (topology) + 3 (authz) of the recovery chain; seed
#   (1) and registry import (4) are adjacent commands, never called here.
# DocID: "bca6510a100000000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.MK.Governance.TopologyLocal"
#   - "Gepetto.MK.Governance.AuthzManifest"
#   - "Gepetto.MK.Governance.Store"
#   - "Gepetto.MK.Governance.Tooling"
# DependsOn: []
# ---

"""Topology apply-step (BL-062 AP-3.5c Scope A).

Provisions governance.db from ``client_topology.local.json`` (concept §6):

  * client missing  -> ``create_client(id, kind, bindings)`` (authz-default-denied)
  * client exists   -> ``replace_active_client_bindings`` (+ ``set_workspace_root``)
  * then the authz manifest is applied via ``set_authz_flag`` -- the ONLY grant step.

**Stage ownership (§6):** this step owns stage 2 (topology) + stage 3 (authz) of the
four-stage recovery chain. Stage 1 (``seed``, persistence CLI) and stage 4 (registry
baseline import, persistence CLI) are ADJACENT commands and are NOT called from here --
the step never reaches into EC/registry. It only *asserts* ``internal_2`` exists after
its run (an operator warning before the registry FK step), it does not run that step.

Uses ONLY existing writers (AP-3.5a); adds none. Idempotent: ``replace`` is delete+insert
and the authz flags are set-to-value, so re-running against the same file drifts nothing.

**workspace_root (E7):** applied only when the file carries a non-null value. A ``null``
in the file means "not provisioned here" (the bootstrap template default), NOT "clear the
DB" -- clearing would overwrite the runtime SoT and break idempotency. governance.db stays
the runtime owner; the file restores the provision-time baseline only.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from .authz_manifest import (
    DEFAULT_MANIFEST_PATH,
    apply_authz_manifest,
    load_manifest,
)
from .identity import BindingKind, BindingSpec, ClientKind, LifecycleStatus
from .store import MKStore
from .tooling import GovernanceTooling
from .topology_local import (
    DEFAULT_TOPOLOGY_PATH,
    ClientTopology,
    TopologyClient,
    load_client_topology,
)

_APPLY_ACTOR = "apply_topology"

TEMPLATE_ONLY_MARKER = "LOCAL_TOPOLOGY_TEMPLATE_ONLY"


@dataclass
class TopologyApplyReport:
    """Outcome of an apply-topology run (surfaced by the CLI)."""

    source_path: Path
    template_only: bool
    created: list[str] = field(default_factory=list)
    replaced: list[str] = field(default_factory=list)
    workspace_roots_set: list[str] = field(default_factory=list)
    authz_warnings: list[str] = field(default_factory=list)
    internal_2_present: bool = False


def _specs(client: TopologyClient) -> list[BindingSpec]:
    """Project the file's binding declarations to ``BindingSpec`` (enum-typed).

    A bad enum value (unknown binding_kind / status) raises ``ValueError`` --
    the file passed the loader's structural check but names a kind/status the
    contract doesn't define, which is a loud provisioning error.
    """
    return [
        BindingSpec(
            BindingKind(b.binding_kind),
            b.binding_value,
            LifecycleStatus(b.status),
        )
        for b in client.bindings
    ]


def apply_topology(
    topology: ClientTopology,
    *,
    store: MKStore,
    tooling: GovernanceTooling,
    manifest: dict,
    actor: str = _APPLY_ACTOR,
) -> TopologyApplyReport:
    """Apply the parsed topology + authz manifest to governance.db (stages 2+3).

    Per declared client: create if absent (authz-default-denied), else replace
    its bindings; set workspace_root when the file carries one. Then apply the
    authz manifest (the sole grant step). Returns a report; asserts
    ``internal_2`` presence for the operator warning before the registry step.
    """
    report = TopologyApplyReport(
        source_path=topology.source_path,
        template_only=topology.template_only,
    )

    for client in topology.clients:
        specs = _specs(client)
        if store.get_client(client.client_id) is None:
            # create_client sets all authz flags to 0 (default-denied); the
            # manifest below is the only grant step (§6). It also enforces the
            # atomic-create invariant (kind<->binding), so a NEW external client
            # with an ip_allowlist binding is rejected until AP-4 -- external
            # clients exist via seed today, so this path is internal-new only.
            tooling.create_client(
                client.client_id,
                ClientKind(client.client_kind),
                specs,
                actor=actor,
            )
            report.created.append(client.client_id)
        else:
            tooling.replace_active_client_bindings(
                client.client_id, specs, actor=actor
            )
            report.replaced.append(client.client_id)

        # workspace_root only when provisioned (non-null) -- null = leave the
        # runtime SoT untouched (E7), which also keeps re-runs drift-free.
        if client.workspace_root is not None:
            tooling.set_workspace_root(
                client.client_id, client.workspace_root, actor=actor
            )
            report.workspace_roots_set.append(client.client_id)

    # Stage 3: authz manifest -- the ONLY authz grant step (§6).
    report.authz_warnings = apply_authz_manifest(
        manifest, store=store, tooling=tooling, actor=actor
    )

    # Assert (do not run) the registry-FK precondition: internal_2 must exist
    # before stage 4 (registry baseline import) or its 16 FK rows fail.
    report.internal_2_present = store.get_client("internal_2") is not None
    return report


def load_and_apply_topology(
    *,
    db_path: Path,
    topology_path: Path = DEFAULT_TOPOLOGY_PATH,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    actor: str = _APPLY_ACTOR,
    snapshot_hook: Optional[Callable[[str], None]] = None,
) -> TopologyApplyReport:
    """Load topology + manifest, build store/tooling from ``db_path``, apply.

    The CLI entry point. Missing live topology file -> template fallback
    (``template_only``); missing DB -> ``GovernanceTooling`` raises with the
    bootstrap hint. ``snapshot_hook`` is passed through to the writer for the
    post-success curation snapshot (BL-054), matching the ``client`` CLI path.
    """
    topology = load_client_topology(topology_path)
    manifest = load_manifest(manifest_path)
    store = MKStore(db_path)
    tooling = GovernanceTooling(db_path, snapshot_hook=snapshot_hook)
    return apply_topology(
        topology, store=store, tooling=tooling, manifest=manifest, actor=actor
    )
