"""
---
Header_Standard: "V1.4"
Title: "Profile Deploy State"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.EC.Router.Core.DeployState"
FilePath: "Gepetto/EC/router/core/deploy_state.py"
Layer: "Core"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: >
  The Router's answer to "is this Heavy profile on its device, and at which
  revision". Five closed states with a closed reason each, DERIVED from four
  inputs by a pure function. Nothing here is stored and nothing is asked of a
  device; the caller supplies the observation.
DocID: "router-deploy-state-152-001"
Visibility: "Visible"
Calls:
  - "Gepetto.EC.Router.Core.Inventory"
DependsOn:
  - "Gepetto.EC.Registry"
---

DERIVED, NEVER STORED. A deploy state is a statement about a device at an
instant, and a stored one is a claim that outlives the fact it describes. Every
answer here is recomputed from what was just read; there is no field anywhere
that remembers it.
"""

from enum import Enum
from typing import Any, NamedTuple, Optional, Sequence

from ._inventory import InventoryRead, InventoryStatus


class DeployState(str, Enum):
    """Where one Heavy profile stands between its Registry row and its device.

    Ordered by how much is known, worst first. They are answers to one
    question — *can this device serve what the Registry says?* — and exactly
    one of them is true of any row at any instant.

    NOT_GENERATABLE — the desired state cannot even be produced. The Registry
                      row refuses to generate, or the Router refuses to
                      project it. No device was consulted and none needs to
                      be: nothing could have been sent.
    UNVERIFIED      — the Router cannot say. The device was not asked, could
                      not answer, or answered without the fact needed. NEVER
                      read as absence: acting on a wrong "absent" is how a
                      profile gets redeployed over a working one.
    NOT_DEPLOYED    — the device answered COMPLETELY and this profile is not
                      among what it holds. The only state entitled to claim
                      absence, and only because `inventory_complete` was true.
    STALE           — the device holds this profile at a different revision
                      than the Registry row describes.
    DEPLOYED        — the device holds this profile at exactly the revision
                      the Registry row describes.
    """

    NOT_GENERATABLE = "NOT_GENERATABLE"
    UNVERIFIED = "UNVERIFIED"
    NOT_DEPLOYED = "NOT_DEPLOYED"
    STALE = "STALE"
    DEPLOYED = "DEPLOYED"


class DeployReason(str, Enum):
    """Why the state is what it is. Closed, and one per state occurrence.

    A caller branches on these, never on prose. Where a reason has an
    originating code from the layer that produced it — a generator refusal
    code, a projection error code — that code travels beside the reason in
    `DeployVerdict`, because it is open at its source and must not leak into
    a set this module promises is closed.
    """

    # --- NOT_GENERATABLE ---
    REGISTRY_ROW_NOT_GENERATABLE = "REGISTRY_ROW_NOT_GENERATABLE"
    PROFILE_NOT_PROJECTABLE = "PROFILE_NOT_PROJECTABLE"

    # --- UNVERIFIED ---
    CLIENT_UNBOUND = "CLIENT_UNBOUND"
    AGENT_UNREACHABLE = "AGENT_UNREACHABLE"
    AGENT_TOO_OLD = "AGENT_TOO_OLD"
    REVISION_NOT_REPORTED = "REVISION_NOT_REPORTED"
    AGENT_INVENTORY_INCOMPLETE = "AGENT_INVENTORY_INCOMPLETE"

    # --- NOT_DEPLOYED ---
    PROFILE_ABSENT_ON_DEVICE = "PROFILE_ABSENT_ON_DEVICE"

    # --- STALE ---
    REVISION_MISMATCH = "REVISION_MISMATCH"

    # --- DEPLOYED ---
    REVISION_MATCHES = "REVISION_MATCHES"


#: Which reasons may accompany which state. The derivation is the authority;
#: this is what makes the pairing checkable rather than merely intended.
REASONS_BY_STATE: dict[DeployState, frozenset[DeployReason]] = {
    DeployState.NOT_GENERATABLE: frozenset({
        DeployReason.REGISTRY_ROW_NOT_GENERATABLE,
        DeployReason.PROFILE_NOT_PROJECTABLE,
    }),
    DeployState.UNVERIFIED: frozenset({
        DeployReason.CLIENT_UNBOUND,
        DeployReason.AGENT_UNREACHABLE,
        DeployReason.AGENT_TOO_OLD,
        DeployReason.REVISION_NOT_REPORTED,
        DeployReason.AGENT_INVENTORY_INCOMPLETE,
    }),
    DeployState.NOT_DEPLOYED: frozenset({
        DeployReason.PROFILE_ABSENT_ON_DEVICE,
    }),
    DeployState.STALE: frozenset({DeployReason.REVISION_MISMATCH}),
    DeployState.DEPLOYED: frozenset({DeployReason.REVISION_MATCHES}),
}


class DeployVerdict(NamedTuple):
    """One row's state and why.

    A NamedTuple, so it reads as the `(state, reason)` pair it is while still
    carrying the two naming fields a NOT_GENERATABLE answer needs to be
    actionable. `source_code` is the code the producing layer used verbatim —
    a generator `ProfileRefusal.code`, or a `ProfileProjectionIssue.error_code`
    — and `field` is the column or Spec field it names. Both are empty
    wherever the reason alone is the whole answer.
    """

    state: DeployState
    reason: DeployReason
    source_code: str = ""
    field: str = ""


def _first_field(missing_fields: Sequence[str]) -> str:
    """The field a refusal names, or "" when it names none.

    A refusal may list several; the first in the generator's own order is
    reported rather than a joined string, so the value stays a field name that
    a caller can act on instead of prose it would have to split.
    """
    return missing_fields[0] if missing_fields else ""


def derive_deploy_state(
    row: Any,
    refusals: Sequence[Any],
    projection_issue: Optional[Any],
    read: InventoryRead,
    *,
    desired_revision: Optional[str] = None,
) -> DeployVerdict:
    """The state of ONE profile, from four facts and nothing else.

    PURE. No I/O, no clock, no manager state, no Registry access. The four
    inputs are the whole world:

      row               the raw Registry row (`RuntimeInstance`)
      refusals          `registry.generator.check_generatable(row)` — already
                        computed by the caller, because running it is the
                        caller's I/O-free but emitter-dependent business
      projection_issue  the AP-2 `ProfileProjectionIssue` for this id, or None
      read              the `InventoryRead` for this row's device

    `desired_revision` is an optional override for the computed
    `launch_schema.profile_revision(row)`; it exists so a test can state a
    revision instead of constructing a row that digests to one, and is not
    used in production.

    ORDER IS THE DESIGN. First match wins, and the sequence is not
    interchangeable:

      1. can the desired state be produced at all?   NOT_GENERATABLE
      2. is there a device that answers for it?      UNVERIFIED/CLIENT_UNBOUND
      3. did that device answer usably?              UNVERIFIED/AGENT_*
      4. did it name this profile?                   ...

    Generatability is asked FIRST for a reason beyond precedence: the desired
    revision is only computable for a row the emitter accepts.
    `check_generatable` runs the emitter (`generator/core._evaluate`), and the
    emitter computes `profile_revision(row)` while building the Spec — so a
    row with no refusals has already had its revision computed successfully,
    and step 4 cannot be reached with a row that would raise on it.
    """
    if refusals:
        refusal = refusals[0]
        return DeployVerdict(
            DeployState.NOT_GENERATABLE,
            DeployReason.REGISTRY_ROW_NOT_GENERATABLE,
            source_code=str(getattr(refusal, "code", "")),
            field=_first_field(getattr(refusal, "missing_fields", ()) or ()),
        )

    if projection_issue is not None:
        code = getattr(projection_issue, "error_code", "")
        return DeployVerdict(
            DeployState.NOT_GENERATABLE,
            DeployReason.PROFILE_NOT_PROJECTABLE,
            source_code=getattr(code, "value", str(code)),
            field=str(getattr(projection_issue, "field", "")),
        )

    # No client, no device, no answer possible. A row naming no client is not
    # deployed anywhere and is not absent from anywhere either: there is no
    # machine it was ever owed to.
    #
    # Blank rather than NULL is the shape this takes in practice — migration
    # 005 made `client_id` NOT NULL — and `profiles.reconcile` draws its
    # client universe with the same falsy test, so both packages agree that a
    # blank names no client.
    if not (getattr(row, "client_id", None) or "").strip():
        return DeployVerdict(
            DeployState.UNVERIFIED, DeployReason.CLIENT_UNBOUND
        )

    if read.status is InventoryStatus.AGENT_TOO_OLD:
        return DeployVerdict(
            DeployState.UNVERIFIED, DeployReason.AGENT_TOO_OLD
        )

    if read.status is not InventoryStatus.REPORTED or read.inventory is None:
        return DeployVerdict(
            DeployState.UNVERIFIED, DeployReason.AGENT_UNREACHABLE
        )

    inventory = read.inventory
    entry = inventory.entry(row.runtime_profile_id)

    if entry is None:
        if not inventory.inventory_complete:
            # The device could not account for everything it holds, so its
            # silence about this id is not a statement about this id.
            return DeployVerdict(
                DeployState.UNVERIFIED, DeployReason.AGENT_INVENTORY_INCOMPLETE
            )
        return DeployVerdict(
            DeployState.NOT_DEPLOYED, DeployReason.PROFILE_ABSENT_ON_DEVICE
        )

    if entry.profile_revision is None:
        # Installed, but the agent cannot say WHICH version. Presence and
        # revision-verifiability are separate facts (agent 1.0.10), and the
        # Router will not call a profile current on the strength of its name.
        return DeployVerdict(
            DeployState.UNVERIFIED, DeployReason.REVISION_NOT_REPORTED
        )

    wanted = desired_revision
    if wanted is None:
        from Gepetto.EC.registry.launch_schema import profile_revision

        wanted = profile_revision(row)

    if entry.profile_revision == wanted:
        return DeployVerdict(DeployState.DEPLOYED, DeployReason.REVISION_MATCHES)
    return DeployVerdict(DeployState.STALE, DeployReason.REVISION_MISMATCH)


# ---------------------------------------------------------------------------
# How a refusal is said — once, so the 409 and the task result cannot diverge
# ---------------------------------------------------------------------------

#: What each refusing state means to the operator, in one sentence.
#:
#: Prose for a human, beside the codes rather than instead of them. A caller
#: never has to read it: `deploy_refusal_payload` carries the same fact as
#: closed values.
_EXPLANATION: dict[DeployState, str] = {
    DeployState.NOT_GENERATABLE: (
        "its Registry row cannot produce a device Spec"
    ),
    DeployState.UNVERIFIED: (
        "the device could not confirm which version it holds"
    ),
    DeployState.NOT_DEPLOYED: (
        "the device does not have it"
    ),
    DeployState.STALE: (
        "the device holds a different version than the Registry describes"
    ),
}


def deploy_refusal_text(profile_id: str, verdict: DeployVerdict) -> str:
    """The human sentence for one refusal.

    Names the profile, the state, the reason and — where there is one — the
    field, so a log line is self-contained. The machine-readable form is
    `deploy_refusal_payload`; this is never the thing a caller parses.
    """
    detail = _EXPLANATION.get(verdict.state, "it is not deployed")
    text = (
        f"Refusing to start {profile_id}: {detail} "
        f"({verdict.state.value}/{verdict.reason.value})"
    )
    if verdict.field:
        text += f" — {verdict.source_code or 'field'}: {verdict.field}"
    return text


def deploy_refusal_payload(verdict: DeployVerdict) -> dict:
    """The machine-readable refusal.

    Flat, closed values, no prose. Carried on the 409 body and on the task
    result, so both say the same thing in the same shape and a caller written
    against one works against the other.

    `source_code` and `field` are present but empty where the reason alone is
    the whole answer — a fixed shape beats a key that comes and goes.
    """
    return {
        "deploy_state": verdict.state.value,
        "deploy_reason": verdict.reason.value,
        "source_code": verdict.source_code,
        "field": verdict.field,
    }
