"""Pure topology planner.

``build_topology_plan(topology, authz_manifest) -> TopologyPlan`` describes every
governance.db row effect ``apply_topology`` produces: per-client provision rows
(identity + active bindings + workspace_root), the authz role column-writes and
the capability grant writes.
DB rows ONLY -- filesystem effects (workspace dir creation) are not modelled;
they stay in execute (concept ruling). ``visible_in_ui`` is not yet planned
(AP-2 adds the declared topology field + its write).

Purity: no store access, no file I/O, no mutation. Two decisions are runtime and
therefore NOT in the plan -- create-vs-replace (client existence) and the
authz missing-client skip/fatal -- both live in ``topology_apply`` execute. The
grant projection mirrors ``apply_authz_manifest``'s write set for an existing
client (bootstrap-protected strips excluded, since apply refuses them); the
authz write itself stays delegated to that applier, unchanged.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

# Reuse the applier's role->column map + bootstrap-protection rule rather
# than restate them: one representation, so a manifest-contract change can never
# drift the plan away from what apply actually writes.
from .authz_manifest import (
    _GRANTS_KEY,
    _ROLE_TO_COLUMN,
    is_bootstrap_protected,
    refuse_system_grants,
)
from .identity import BindingKind, BindingSpec, LifecycleStatus, permitted_binding
from .topology_local import ClientTopology, TopologyClient


@dataclass(frozen=True)
class ClientProvision:
    """The governance.db row effects apply writes for one topology client:
    identity (client_id + kind), the active binding set, the workspace_root value
    (``None`` meaning "no workspace_root write" -- E7: leave the runtime SoT
    untouched), the declared ``visible_in_ui`` (reconstructed verbatim, except the
    bootstrap slot whose visibility is seed-owned and set_visible-refused), and the
    declared ``display_name`` and ``description`` (``None`` meaning "no write" --
    the column default / seed value stands). ``client_kind`` is the raw declared
    string (execute converts to ``ClientKind``
    only on the create path, matching apply: a replace never re-evaluates kind).
    Whether execute creates or replaces is a runtime existence decision; the
    written identity/bindings are the same either way."""

    client_id: str
    client_kind: str
    bindings: tuple[BindingSpec, ...]
    workspace_root: Optional[str]
    visible_in_ui: bool
    display_name: Optional[str]
    description: Optional[str]


@dataclass(frozen=True)
class GrantIntent:
    """One authz-flag column write the manifest intends for a client. A
    bootstrap-protected strip (internal_0 governance/registry -> False) is NOT an
    intent -- apply refuses it -- so it never appears here."""

    client_id: str
    column: str
    value: bool


@dataclass(frozen=True)
class CapabilityGrantIntent:
    """One ``clients.grants`` entry the manifest intends for a client (one
    ``set_grant`` call): ``cluster``/``kind`` granted with ``mode``."""

    client_id: str
    cluster: str
    kind: str
    mode: str


@dataclass(frozen=True)
class TopologyPlan:
    """Everything apply_topology writes to governance.db, and nothing else:
    per-client provision rows + the authz role column-writes + the capability
    grant writes."""

    clients: tuple[ClientProvision, ...]
    grants: tuple[GrantIntent, ...]
    capability_grants: tuple[CapabilityGrantIntent, ...]


def _client_bindings(client: TopologyClient) -> tuple[BindingSpec, ...]:
    """Project the file's binding declarations to enum-typed ``BindingSpec``.

    A bad enum value (unknown binding_kind / status) raises ``ValueError`` -- the
    file passed the loader's structural check but names a kind/status the contract
    doesn't define, a loud provisioning error (same failure apply raised inline).
    """
    return tuple(
        BindingSpec(
            BindingKind(b.binding_kind),
            b.binding_value,
            LifecycleStatus(b.status),
        )
        for b in client.bindings
    )


def _grant_intents(authz_manifest: dict) -> tuple[GrantIntent, ...]:
    """Project the manifest roles to the authz column-writes apply performs.

    Mirrors ``apply_authz_manifest`` for an existing client: every role flag maps
    to its column, EXCEPT a strip of internal_0's protected flags (refused there,
    so not an effect here). The missing-client skip/fatal is runtime (execute).
    """
    grants: list[GrantIntent] = []
    for client_id, role in authz_manifest["roles"].items():
        for grant_key, column in _ROLE_TO_COLUMN.items():
            value = bool(role[grant_key])
            if is_bootstrap_protected(client_id, grant_key) and not value:
                continue
            grants.append(GrantIntent(client_id, column, value))
    return tuple(grants)


def _capability_grant_intents(
    authz_manifest: dict,
) -> tuple[CapabilityGrantIntent, ...]:
    """Project the manifest roles' ``grants`` to the ``set_grant`` calls apply
    performs, in manifest order. None is bootstrap-protected (re-moding is
    always allowed); the missing-client skip/fatal is runtime (execute)."""
    return tuple(
        CapabilityGrantIntent(client_id, cluster, kind, mode)
        for client_id, role in authz_manifest["roles"].items()
        for cluster, kinds in role[_GRANTS_KEY].items()
        for kind, mode in kinds.items()
    )


def build_topology_plan(
    topology: ClientTopology, authz_manifest: dict
) -> TopologyPlan:
    """Pure plan of the full governance.db row effects ``apply_topology`` produces.

    Consumes already-parsed structures (the same objects apply loads) -- never
    reads a file or a store. Raises ``ValueError`` on a binding kind/status the
    contract doesn't define, and ``SystemClusterRefused`` (a ``ValueError``) on a
    role grant of a system cluster (``system_permissions``): a system cluster is
    never a grant intent.
    """
    refuse_system_grants(authz_manifest, operation="build_topology_plan")
    clients = tuple(
        ClientProvision(
            client_id=c.client_id,
            client_kind=c.client_kind,
            bindings=_client_bindings(c),
            workspace_root=c.workspace_root,
            visible_in_ui=c.visible_in_ui,
            display_name=c.display_name,
            description=c.description,
        )
        for c in topology.clients
    )
    for client in clients:
        for binding in client.bindings:
            if not permitted_binding(client.client_id, binding.binding_kind, binding.binding_value):
                raise ValueError("internal_0 requires loopback IP bindings")
    return TopologyPlan(
        clients=clients,
        grants=_grant_intents(authz_manifest),
        capability_grants=_capability_grant_intents(authz_manifest),
    )
