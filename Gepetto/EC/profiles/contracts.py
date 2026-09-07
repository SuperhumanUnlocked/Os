# ---
# Header_Standard: "V1.4"
# Title: "Profile Trigger Contracts"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.EC.Profiles"
# FilePath: "Gepetto/EC/profiles/contracts.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Vocabulary of the post-commit trigger seam: what a committed Registry
#   write announces (ProfileChange), what a reconciliation answers
#   (ProfileSyncResult), and the hook shape that carries one to the other.
# DocID: "0c1d2e3f4a5b678901234567890cdefa"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""Contracts for the BL-050 trigger seam (concept D5/D10, ruling R14).

Deliberately dependency-free: no Registry import, no `persistence` import,
no I/O. `EC/registry/tooling.py` imports this module on every write, and a
contracts module that dragged a store or a config loader in with it would
put that weight on the Registry's import path for nothing.

Two vocabularies, kept apart on purpose (D10):

    RegistryResult    = COMMITTED            <- EC decided and persisted
    ProfileSyncResult = SYNCED | UNCHANGED | ACTIVATION_UNVERIFIED
                        | DEGRADED | FAILED  <- the device converged, or did not

A remote failure never rolls back a committed EC decision merely because
an Agent is unreachable. The two answers travel together and stay
separately readable, which is what makes the combined operator-facing
failure (`REGISTRY_COMMITTED_PROFILE_SYNC_FAILED`, AC11) sayable at all.

WO-3-B1b lands the vocabulary and the writers that speak it. No hook
implementation and no factory: the reconciler is WO-3-B2, and a
placeholder here would be a second thing to delete then.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from types import MappingProxyType
from typing import Mapping, Optional, Protocol, runtime_checkable


class ProfileWriteOp(str, Enum):
    """Which sanctioned Registry write announced the change.

    `str`-valued so a log line, a JSON report and a comparison against a
    literal all agree without a caller remembering to take `.value`.

    `update_runtime_bounds` reports UPDATE rather than a fifth member: it
    writes a subset of the columns `update_instance` writes, on a row that
    already exists, and the reconciler's behaviour does not differ. The
    writer identity, where it matters, is in the log line, not here.
    """

    ADD = "ADD"
    UPDATE = "UPDATE"
    DELETE = "DELETE"
    IMPORT = "IMPORT"


class ProfileSyncStatus(str, Enum):
    """Outcome of converging one client (or of the whole change).

    The first five are D10's vocabulary. `ACTIVATION_UNVERIFIED` is not a
    failure claim: it says a mutation may have happened and could not be
    confirmed, which is the one state that must never be reported as
    either success or a bad release (R25).

    `REGISTRY_COMMITTED_PROFILE_SYNC_FAILED` is the combined operator-facing
    answer required by AC11, and is only ever an aggregate `status` —
    never a per-client value. It says both halves at once: the EC write is
    committed and will not be rolled back, *and* the sync did not complete.
    Reporting a bare FAILED there would read as though the write had failed
    too, which is exactly the confusion the split exists to prevent.
    """

    SYNCED = "SYNCED"
    UNCHANGED = "UNCHANGED"
    ACTIVATION_UNVERIFIED = "ACTIVATION_UNVERIFIED"
    DEGRADED = "DEGRADED"
    FAILED = "FAILED"
    REGISTRY_COMMITTED_PROFILE_SYNC_FAILED = "REGISTRY_COMMITTED_PROFILE_SYNC_FAILED"


@dataclass(frozen=True)
class ProfileChange:
    """What a committed, generator-relevant Registry write announces.

    Carries facts, never a store handle or a live row: the hook runs after
    the commit, and a reconciler that re-read through the writer's
    connection would be reading a second authority's state through the
    first one's transaction.

    `old_clients` / `new_clients` are separate because the reconciler owes
    work to both sides of a client move (D5): the client that lost the
    profile needs a release without it just as much as the one that gained
    it. ADD has an empty `old_clients`, DELETE an empty `new_clients`, and
    a plain field edit has both equal.

    `written_fields` is the generator-relevant subset that actually
    changed, so it is never empty on a fired change — an empty intersection
    is precisely the case that does not fire.

    A NULL `client_id` is not a client: rows carrying one are absent from
    both sets, because there is no deployment target to converge them onto.
    """

    op: ProfileWriteOp
    profile_ids: tuple[str, ...]
    old_clients: frozenset[str]
    new_clients: frozenset[str]
    written_fields: frozenset[str]

    @property
    def clients(self) -> frozenset[str]:
        """Every client this change owes a release to — old ∪ new (D5)."""
        return self.old_clients | self.new_clients

    @property
    def moved_client(self) -> bool:
        """True when the profile changed hands between clients.

        `client_id` is deliberately absent from
        `GENERATOR_RELEVANT_PROFILE_FIELDS` — it is a target dimension, not
        content, and it must not move `profile_revision` (R21). But a move
        still changes two clients' desired releases: one loses a spec, the
        other gains one, with byte-identical content on both sides. A
        content-only trigger would miss exactly the case D5's `old u new`
        rule and D6's client-move case exist for.
        """
        return self.old_clients != self.new_clients

    @property
    def owes_reconciliation(self) -> bool:
        """Whether this committed write leaves a device to converge.

        **The trigger predicate (PM1 + PL ruling, 2026-09-07):**

            (content changed) OR (placement changed)

        Two independent grounds, because a desired release can change in two
        independent ways, and neither implies the other:

          content    a generator-relevant column moved value, so the
                     generated artefacts would differ and `profile_revision`
                     moves with them.
          placement  the profile changed hands, so two clients' release
                     *sets* differ while the generated bytes are identical on
                     both sides.

        WO-3-B1b's MUST named only the content half —
        `written_fields ∩ GENERATOR_RELEVANT_PROFILE_FIELDS`. That is not
        enough on its own: `client_id` is deliberately outside that set (R21),
        so a pure client move would announce nothing and leave one client
        shipping a spec it no longer owns while the other never receives it.
        It would also make `old_clients` and `new_clients` two fields that can
        never differ on a fired change, which is the only reason they are two
        fields at all (D5: UPDATE -> old u new).
        """
        return bool(self.written_fields) or self.moved_client


@dataclass(frozen=True)
class ProfileSyncResult:
    """What one reconciliation answers back to the writer that triggered it.

    `status` is the aggregate; `per_client` is the leg-by-leg detail keyed
    by `client_id`. Both are kept: an aggregate alone cannot say *which* of
    three clients went DEGRADED, and per-client detail alone leaves every
    caller to re-derive the aggregate with its own precedence rules.

    `per_client` is normalised to a read-only mapping so a result cannot be
    edited after the reconciler returned it. That makes instances
    unhashable, which is deliberate — a sync result is a report, not a key.
    """

    status: ProfileSyncStatus
    per_client: Mapping[str, ProfileSyncStatus] = field(default_factory=dict)
    message: Optional[str] = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "per_client", MappingProxyType(dict(self.per_client))
        )

    @property
    def ok(self) -> bool:
        """True only for the two statuses that mean the device is converged.

        `UNCHANGED` counts: nothing needed doing and nothing is outstanding.
        `ACTIVATION_UNVERIFIED` does not — an unconfirmed mutation is not a
        converged one, and treating it as success is how an unverified
        activation becomes an unnoticed one.
        """
        return self.status in (
            ProfileSyncStatus.SYNCED,
            ProfileSyncStatus.UNCHANGED,
        )


@runtime_checkable
class ReconcileHook(Protocol):
    """The post-commit seam: one committed change in, one answer out.

    Unlike the snapshot hook beside it, this one **surfaces** its result to
    the writer instead of swallowing it (R14) — the writer returns it, and
    the operator sees both halves of D10. It must never raise to signal a
    sync failure (`ProfileSyncResult.FAILED` says that far better), but the
    writers treat a raise as a failed sync rather than trusting the
    contract, because a hook that raises must not be able to make a
    committed write look like a failed one.
    """

    def __call__(self, change: ProfileChange) -> ProfileSyncResult: ...
