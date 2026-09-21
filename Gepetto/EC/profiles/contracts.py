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


class ClientSyncStatus(str, Enum):
    """How converging ONE client ended. A leg result, never an aggregate.

    Kept apart from `ProfileSyncStatus` because D8 is explicit that
    `DEGRADED` "is an AP-3 aggregate, never a leg result" — and a single
    enum spanning both lets a reconciler write `DEGRADED` against one
    client, which reads as a fact about that device when it is really a
    fact about the run. WO-3-B1b typed `per_client` as `ProfileSyncStatus`
    and so allowed exactly that; this is the correction.

    Eight of these are `deploy.ops`' D8 primitive classes, carried through
    verbatim rather than re-spelled: the reconciler adds no judgement to
    what the deploy port observed, and a translation table here would be a
    second vocabulary to keep in step with the first.

    Six are the reconciler's own, and all six mean *no remote call was
    made*:

      UNBOUND            an EC client with no deployment binding. Not a
                         failure: the profiles are real, the device is not
                         configured here (D5).
      REFUSED            the release did not generate. A local, semantic
                         refusal — the Registry does not hold enough
                         evidence to launch a profile, and shipping a
                         partial release would hide that.
      PROVISIONING       the narrow, expected slice of REFUSED: the only
      _REQUIRED          things missing are the per-host facts nobody can
                         know before a host exists (`PROVISIONABLE_FIELDS`).
                         A fresh MainHost is in this state by construction,
                         and calling it REFUSED would fail a first boot on
                         the one condition a first boot is guaranteed to
                         have.
      PROFILE_COMPLETION the other expected slice of REFUSED: every refusal
      _REQUIRED          is still only "this column is NULL", but at least
                         one of the columns is NOT a per-host fact — so
                         provisioning is the wrong advice and completing the
                         row is the right one. A row staged by `add-instance`
                         and not yet finished is in this state by
                         construction, and as REFUSED it made the next
                         `gepetto start` of the whole MainHost exit 3 and
                         spawn nothing (BL-152 F152-22). Nothing has been
                         generated and nothing was ever deployed, so no
                         device can diverge while it stands. It degrades for
                         ROOT_NOT_EXTERNAL's reason and not
                         PROVISIONING_REQUIRED's: the boot is not the place
                         to refuse work nobody has started yet.
      ROOT_NOT_EXTERNAL  the fail-closed root guard. The state root sits
                         inside a checkout, so this is a dev lane and must
                         not mutate a device.
      NOT_STATE_ROOT_    the fail-closed AUTHORITY guard (BL-152 AP-3B,
      REGISTRY           F152-01B). The rows came from a database that is
                         not the Registry of the active state root, so they
                         are not this host's desired state and may not be
                         published to a device. A different question from
                         ROOT_NOT_EXTERNAL, which asks where the state root
                         IS, never where the rows came FROM — and the one
                         that was missing when a temp database converged
                         `spark-509a` during AP-1. Nothing is generated and
                         nothing is deployed; a Registry write that
                         triggered it still COMMITS.

    FAILED is the catch-all for a reconciliation that raised before it
    could classify itself.
    """

    ACTIVATED = "ACTIVATED"
    UNCHANGED = "UNCHANGED"
    UNREACHABLE = "UNREACHABLE"
    DEPLOYMENT_BUSY = "DEPLOYMENT_BUSY"
    # This MainHost declined to start because another process holds the target
    # device's deploy lock. Not the same fact as DEPLOYMENT_BUSY, which is the
    # DEVICE declining: there, the far end was asked and said no; here, it was
    # never addressed at all.
    DEPLOY_IN_PROGRESS = "DEPLOY_IN_PROGRESS"
    INVALID_RELEASE_ROLLED_BACK = "INVALID_RELEASE_ROLLED_BACK"
    ROLLBACK_FAILED = "ROLLBACK_FAILED"
    ACTIVATION_UNVERIFIED = "ACTIVATION_UNVERIFIED"
    UNBOUND = "UNBOUND"
    REFUSED = "REFUSED"
    PROVISIONING_REQUIRED = "PROVISIONING_REQUIRED"
    PROFILE_COMPLETION_REQUIRED = "PROFILE_COMPLETION_REQUIRED"
    ROOT_NOT_EXTERNAL = "ROOT_NOT_EXTERNAL"
    NOT_STATE_ROOT_REGISTRY = "NOT_STATE_ROOT_REGISTRY"
    FAILED = "FAILED"

    @property
    def converged(self) -> bool:
        """The device is in the state the Registry says it should be in.

        `UNBOUND` is not converged and not a failure: there is no device to
        be in any state. It is counted as an acceptable outcome by the
        aggregate, which is a different question and answered there.
        """
        return self in (ClientSyncStatus.ACTIVATED, ClientSyncStatus.UNCHANGED)


#: The fields a profile can be missing and still be merely *unprovisioned*
#: rather than *unevidenced* (BL-050 AP-3 WO-3-B2b).
#:
#: All five are per-HOST operator decisions, not facts about a model:
#:
#:   port                       deployment convention — one LLM per device,
#:                              one port per runtime family. WO-3-B1b M7
#:                              removed it from the ingest precisely because
#:                              no manifest owns it, which is what leaves a
#:                              fresh host with NULLs here.
#:   kv_cache_budget_default    the operator's chosen operating point on a
#:                              qualified ceiling. A ruling, made per host.
#:   container_name             the docker name this host runs the profile
#:                              under. Not `seedable-public` either, so a
#:                              baseline restore leaves it NULL exactly as it
#:                              leaves `port` NULL, and one operator naming
#:                              convention per host is the whole content of
#:                              the decision.
#:
#: `container_name` joined the set in BL-050 AP-5 (WO-5-B2, PM ruling A) after
#: WO-5-B1 replayed a real fresh host and found the degrade did not fire: with
#: only the first two members, a baseline-restored client answered `REFUSED`
#: (exit 3) rather than `PROVISIONING_REQUIRED` (exit 2), because the
#: classification is all-or-nothing per client and `container_name` was NULL
#: alongside `port`. Exit 3 stops a startup campaign -- so the set that existed
#: to keep first boot alive did nothing on the one state first boot is
#: guaranteed to be in. Of the original two, only `port` is ever actually NULL
#: after a restore: `kv_cache_budget_default` IS seedable-public and comes back
#: populated.
#:
#:   start_script / stop_script
#:                              the names of the files the generator writes
#:                              for this host's container. They joined the set
#:                              in BL-152 F152-14 (WO-F14-A), for the reason
#:                              `container_name` joined it: both are
#:                              `seedable-local`, both come back NULL from a
#:                              baseline restore, and once the generator
#:                              started refusing a row that does not name its
#:                              own artefacts, a restored-and-half-provisioned
#:                              client answered REFUSED (exit 3) on the one
#:                              state first boot is guaranteed to be in. They
#:                              follow `container_name` and are the same class
#:                              of decision -- and, unlike it, the operator
#:                              does not even choose the value: the refusal
#:                              states the exact string to write.
#:
#: Anything else missing is a column of the ROW rather than of the host, so
#: the advice is to finish the row and the status is
#: `PROFILE_COMPLETION_REQUIRED` (BL-152 AP-7). Both degrade; this set decides
#: only WHICH of the two, which is why it stays a closed enumeration rather
#: than a rule -- a new required field is a deliberate decision about which
#: machine its absence sends the operator to.
#:
#: NULL is the whole qualification, and it decides neither status on its own.
#: A script column holding the WRONG name is a defect, not an absence, and
#: leaves this set's remit entirely: `classify_refusals` sees a different
#: refusal code for it and answers REFUSED.
PROVISIONABLE_FIELDS: frozenset[str] = frozenset({
    "port",
    "kv_cache_budget_default",
    "container_name",
    "start_script",
    "stop_script",
})


@dataclass(frozen=True)
class ClientSyncResult:
    """One client's leg of a reconciliation, with the evidence behind it.

    `profile_bundle_id` is present even for a client that was never
    contacted (UNBOUND, ROOT_NOT_EXTERNAL): the release was generated and
    its identity computed locally before the remote question was asked, and
    an operator comparing what a device *would* receive against what it has
    needs that id from a run that deliberately did not deploy.

    It is empty only for REFUSED — a release that did not generate has no
    identity to report.
    """

    client_id: str
    status: ClientSyncStatus
    profile_bundle_id: str = ""
    profile_ids: tuple[str, ...] = ()
    refusals: tuple[str, ...] = ()
    phase: str = ""
    detail: str = ""

    @property
    def deployed(self) -> bool:
        """Whether this leg actually reached the device."""
        return self.phase != ""


@dataclass(frozen=True)
class ProfileSyncResult:
    """What one reconciliation answers back to the writer that triggered it.

    `status` is the aggregate, in the aggregate vocabulary; `per_client`
    maps `client_id` to that client's leg result, in the leg vocabulary.
    Both are kept: an aggregate alone cannot say *which* of three clients
    went UNREACHABLE, and per-client detail alone leaves every caller to
    re-derive the aggregate with its own precedence rules.

    `per_client` is normalised to a read-only mapping so a result cannot be
    edited after the reconciler returned it. That makes instances
    unhashable, which is deliberate — a sync result is a report, not a key.
    """

    status: ProfileSyncStatus
    per_client: Mapping[str, ClientSyncStatus] = field(default_factory=dict)
    message: Optional[str] = None
    # The per-client evidence, when there is any. Empty for the results the
    # write path builds without running a reconciliation (a raising hook),
    # populated by `reconcile_all`. Additive on purpose: a caller that only
    # wants the aggregate and the status map is unaffected by its presence.
    clients: tuple[ClientSyncResult, ...] = ()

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


class BundleRefusal(str, Enum):
    """Why a client-bundle reconcile was not ATTEMPTED at all.

    Closed, and deliberately not a `ClientSyncStatus`: those describe how
    converging a client ENDED, and every one of them presupposes that the run
    got far enough to have a client universe. A binding file that will not
    parse is a fault in the question, not an answer to it, and folding it into
    the leg vocabulary would put a machine fault where a caller reads device
    outcomes.

    One member today. It is an enum rather than a bool so the second reason —
    whatever it turns out to be — arrives as a value here rather than as a
    string somebody parses (CI-5).
    """

    BINDING_FILE_UNREADABLE = "BINDING_FILE_UNREADABLE"


@dataclass(frozen=True)
class ClientBundleOutcome:
    """The answer to "reconcile this client's whole profile bundle".

    Exactly one of `sync` and `refusal` is set. `sync` is the reconciler's own
    verdict, carried verbatim — this type adds no judgement to it. `refusal`
    means nothing was generated, nothing was shipped and no device was
    contacted, so there is no sync result to report and inventing an empty one
    would read as a run that found nothing to do.
    """

    client_id: str
    sync: Optional[ProfileSyncResult] = None
    refusal: Optional[BundleRefusal] = None
    detail: str = ""

    def __post_init__(self) -> None:
        if (self.sync is None) == (self.refusal is None):
            raise ValueError(
                "ClientBundleOutcome carries exactly one of sync / refusal"
            )

    @property
    def attempted(self) -> bool:
        """Whether the reconciler ran. False means the request never started."""
        return self.refusal is None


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
