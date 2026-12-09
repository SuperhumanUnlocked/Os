"""System permissions: grants MK declares as immutable policy (BL-194 B0-1).

A system permission is a capability cluster held by one fixed client with fixed
modes. It is policy, not operator state: no ordinary grant path (``set_grant``,
``revoke_grant``, client creation, the authz manifest, the topology plan) may
create or change an entry of a system cluster; they refuse it with
``tooling.SystemClusterRefused``.

A ``clients.grants`` entry of a system cluster that a store already holds (the
seed wrote one for ``internal_0`` before this declaration existed) stays as
inert history: provisioning never revokes, rewrites or converges it.

This module only declares. It imports nothing outside MK.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from .models import GrantMode


@dataclass(frozen=True)
class SystemPermission:
    """One system cluster: its holder, each allowed kind with its mode, and the
    channel it is exercised on."""

    cluster: str
    holder: str
    kinds: Mapping[str, str]
    channel: str


# The Observer control actions of the operator (BL-192 AP-6b), on HTTP only.
SYSTEM_PERMISSIONS: tuple[SystemPermission, ...] = (
    SystemPermission(
        cluster="observer_control",
        holder="internal_0",
        kinds=MappingProxyType({
            "configure_schedule": GrantMode.AUTO.value,
            "request_scan": GrantMode.AUTO.value,
        }),
        channel="http",
    ),
)

_SYSTEM_CLUSTERS: frozenset[str] = frozenset(p.cluster for p in SYSTEM_PERMISSIONS)


def is_system_cluster(cluster: object) -> bool:
    """True iff ``cluster`` is declared here and so is system-managed."""
    return cluster in _SYSTEM_CLUSTERS
