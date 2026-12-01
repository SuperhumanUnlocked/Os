"""Topology apply-step.

Provisions governance.db from ``client_topology.local.json``:

  * client missing  -> ``create_client(id, kind, bindings)`` (authz flags denied;
    default grants file_access read=session / write=confirmation)
  * client exists   -> ``replace_active_client_bindings`` (+ ``set_workspace_root``)
  * then the authz manifest is applied via ``set_authz_flag`` / ``set_grant`` -- the
    ONLY step that grants beyond create's default. Capability grants go only to the
    manifest roles whose client was absent or reserved BEFORE this run wrote
    anything; an occupied client keeps its runtime grants unless ``reset_grants``
    re-provisions every role explicitly, with one audit line per overwritten
    (occupied) client. Reset only re-sets the entries the manifest names: a stored
    entry of a system cluster (``system_permissions``) is never revoked or
    rewritten, by a reset or otherwise.

**Stage ownership:** this step owns stage 2 (topology) + stage 3 (authz) of the
four-stage recovery chain. Stage 1 (``seed``, persistence CLI) and stage 4 (registry
baseline import, persistence CLI) are ADJACENT commands and are NOT called from here --
the step never reaches into EC/registry. It only *asserts* ``internal_2`` exists after
its run (an operator warning before the registry FK step), it does not run that step.

Uses ONLY existing writers; adds none. Idempotent: ``replace`` is delete+insert
and the authz flags are set-to-value, so re-running against the same file drifts nothing.

**workspace_root:** applied only when the file carries a non-null value. A ``null``
in the file means "not provisioned here" (the bootstrap template default), NOT "clear the
DB" -- clearing would overwrite the runtime SoT and break idempotency. governance.db stays
the runtime owner; the file restores the provision-time baseline only.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from .authz_manifest import (
    _BOOTSTRAP_CLIENT,
    DEFAULT_MANIFEST_PATH,
    GrantSlot,
    SlotState,
    apply_authz_manifest,
    classify_grant_slots,
    load_manifest,
    select_grant_targets,
)
from .identity import ClientKind
from .models import grants_to_json
from .store import MKStore
from .tooling import GovernanceTooling
from .topology_local import (
    DEFAULT_TOPOLOGY_PATH,
    ClientTopology,
    load_client_topology,
)
from .topology_plan import build_topology_plan

_APPLY_ACTOR = "apply_topology"

logger = logging.getLogger(__name__)

TEMPLATE_ONLY_MARKER = "LOCAL_TOPOLOGY_TEMPLATE_ONLY"


@dataclass
class TopologyApplyReport:
    """Apply-topology run outcome; surfaced by the CLI."""

    source_path: Path
    template_only: bool
    created: list[str] = field(default_factory=list)
    replaced: list[str] = field(default_factory=list)
    workspace_roots_set: list[str] = field(default_factory=list)
    visibility_set: list[str] = field(default_factory=list)
    authz_warnings: list[str] = field(default_factory=list)
    internal_2_present: bool = False
    # Pre-run occupancy of every manifest role, the clients that
    # received the manifest grants, and one audit line per occupied client a
    # reset overwrote.
    grant_slots: dict[str, GrantSlot] = field(default_factory=dict)
    grant_targets: frozenset[str] = frozenset()
    grant_audit: list[str] = field(default_factory=list)


def apply_topology(
    topology: ClientTopology,
    *,
    store: MKStore,
    tooling: GovernanceTooling,
    manifest: dict,
    reset_grants: bool = False,
    actor: str = _APPLY_ACTOR,
) -> TopologyApplyReport:
    """Apply the parsed topology + authz manifest to governance.db (stages 2+3).

    Grant targets are classified FIRST, before any write: absent and
    reserved slots receive the manifest grants, occupied ones keep theirs.
    ``reset_grants`` makes every manifest role a target and records one audit
    line (old -> new grants) per occupied client it overwrote.

    Plan -> execute: ``build_topology_plan`` computes the full DB-row effects
    (pure); this function executes them. Per declared client: create if absent
    (authz flags denied, default grants), else replace its bindings; set
    workspace_root when the plan carries one; set the declared visibility (skipping the seed-owned
    bootstrap slot); set the declared display_name (create passes it, replace sets
    it only when non-null). Then apply the authz manifest (the only step that
    grants beyond create's default, incl. auto-approval flags) -- delegated
    unchanged, since its missing-client skip/fatal needs the store. Returns a report; asserts ``internal_2`` presence
    for the operator warning before the registry step.
    """
    plan = build_topology_plan(topology, manifest)

    report = TopologyApplyReport(
        source_path=topology.source_path,
        template_only=topology.template_only,
    )

    # Occupancy is read before this run creates or names anything.
    report.grant_slots = classify_grant_slots(manifest, store)
    report.grant_targets = select_grant_targets(
        {cid: slot.state for cid, slot in report.grant_slots.items()},
        reset=reset_grants,
    )

    for provision in plan.clients:
        if store.get_client(provision.client_id) is None:
            # create_client sets all authz flags to 0 (denied) and writes the
            # default grants (file_access read=session / write=confirmation);
            # the manifest below is the only step that grants beyond them. It
            # also enforces the atomic-create invariant (kind<->binding).
            # ClientKind conversion is create-only (a replace never re-evaluates
            # kind).
            tooling.create_client(
                provision.client_id,
                ClientKind(provision.client_kind),
                provision.bindings,
                display_name=provision.display_name,
                description=provision.description,
                actor=actor,
            )
            report.created.append(provision.client_id)
        else:
            tooling.replace_active_client_bindings(
                provision.client_id, provision.bindings, actor=actor
            )
            report.replaced.append(provision.client_id)
            # display_name / description on the replace path only when declared
            # (non-null) -- null leaves the current value (create seeds at NULL).
            if provision.display_name is not None:
                tooling.set_display_name(
                    provision.client_id, provision.display_name, actor=actor
                )
            if provision.description is not None:
                tooling.set_description(
                    provision.client_id, provision.description, actor=actor
                )

        # workspace_root only when provisioned (non-null) -- null = leave the
        # runtime SoT untouched, which also keeps re-runs drift-free.
        if provision.workspace_root is not None:
            tooling.set_workspace_root(
                provision.client_id, provision.workspace_root, actor=actor
            )
            report.workspace_roots_set.append(provision.client_id)

        # visibility: declared value applied on both create and replace paths.
        # internal_0 is skipped -- its visible_in_ui=0 is seed-owned and
        # set_visible refuses the bootstrap slot (self-lockout guard); the
        # declared false is consistent with that immutable seed state.
        if provision.client_id != _BOOTSTRAP_CLIENT:
            tooling.set_visible(
                provision.client_id, provision.visible_in_ui, actor=actor
            )
            report.visibility_set.append(provision.client_id)

    # Stage 3: authz manifest -- the ONLY authz grant step (plan.grants mirrors
    # its effects; the write stays delegated to preserve missing-client semantics).
    report.authz_warnings = apply_authz_manifest(
        manifest, store=store, tooling=tooling,
        grant_targets=report.grant_targets, actor=actor,
    )
    if reset_grants:
        for cid, slot in report.grant_slots.items():
            if slot.state is not SlotState.OCCUPIED:
                continue
            client = store.get_client(cid)
            new = grants_to_json(client.grants) if client is not None else None
            line = (
                f"grants reset: {cid} {slot.grants_text} -> {new} "
                f"(actor={actor})"
            )
            report.grant_audit.append(line)
            logger.warning("apply_topology: %s", line)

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
    reset_grants: bool = False,
) -> TopologyApplyReport:
    """Load topology + manifest, build store/tooling from ``db_path``, apply.

    The CLI entry point. Missing live topology file -> template fallback
    (``template_only``); missing DB -> ``GovernanceTooling`` raises with the
    bootstrap hint. ``snapshot_hook`` is passed through to the writer for the
    post-success curation snapshot, matching the ``client`` CLI path.
    """
    topology = load_client_topology(topology_path)
    manifest = load_manifest(manifest_path)
    store = MKStore(db_path)
    tooling = GovernanceTooling(db_path, snapshot_hook=snapshot_hook)
    return apply_topology(
        topology, store=store, tooling=tooling, manifest=manifest,
        reset_grants=reset_grants, actor=actor,
    )
