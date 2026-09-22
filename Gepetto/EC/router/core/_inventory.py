"""
---
Header_Standard: "V1.4"
Title: "Device Profile Inventory Reader"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.EC.Router.Core.Inventory"
FilePath: "Gepetto/EC/router/core/_inventory.py"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: >
  One bounded, total read of a Device Agent's GET /profiles. Never raises:
  timeout, transport fault, non-JSON body and schema violation resolve to
  AGENT_UNREACHABLE, and a 404 resolves to AGENT_TOO_OLD.
DocID: "router-inventory-reader-152-001"
Visibility: "Visible"
Calls:
  - "Gepetto.EC.Router.Core.AgentHelpers"
DependsOn:
  - "pip:httpx2"
  - "pip:pydantic"
---

The Router and the Device Agent are separate deployables, so the response
contract is MIRRORED here rather than imported, exactly as `_observation.py`
mirrors `RuntimeObservation`. It must be changed in lockstep with
`device_agents/app/core/models.py` (agent 1.0.10, BL-152 AP-3A); a parity test
compares the two directly rather than pinning each side against its own
literal.
"""

from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable, Optional

import httpx2
from pydantic import BaseModel, ValidationError

from ._agent_helpers import agent_get

INVENTORY_PATH = "/profiles"

# Hard ceiling for ONE inventory read.
#
# Deliberately NOT the 10 s `observe_runtime` default. An observation asks the
# agent to interrogate Docker about a live container, which can legitimately
# take seconds; an inventory is a sorted listing of a handful of YAML files in
# one local directory, parsed in memory (`app/core/profile_inventory.py`). It
# involves no network hop beyond this one, no container, no venv and no device
# work at all, so a reply that has not arrived in three seconds is not an agent
# working hard — it is an agent not answering.
#
# The cost of waiting is paid where it is least affordable: this read sits
# behind a per-profile listing, and a caller that stalls for ten seconds to
# learn "unverified" is worse off than one that learns it in three. Being
# wrong in the impatient direction is cheap here, because every failure lands
# in UNVERIFIED — an honest "cannot say", never a claim of absence.
DEFAULT_INVENTORY_TIMEOUT = 3.0


class InventoryStatus(str, Enum):
    """How the read ended. Closed, and the whole vocabulary of the outcome.

    REPORTED          — the agent answered and the body validated.
    AGENT_UNREACHABLE — no usable answer: timeout, transport fault, any HTTP
                        status error other than 404, a non-JSON body, or a
                        payload that does not match the contract. They are one
                        class on purpose: each means the same thing to a
                        caller, which is that this device did not say.
    AGENT_TOO_OLD     — HTTP 404 on `/profiles`. Kept apart from every other
                        status error because it is the one that is not a
                        fault: an agent before 1.0.10 has no such endpoint, and
                        telling an operator to go and investigate an
                        unreachable device would send them after a deploy they
                        simply have not done yet.
    """

    REPORTED = "REPORTED"
    AGENT_UNREACHABLE = "AGENT_UNREACHABLE"
    AGENT_TOO_OLD = "AGENT_TOO_OLD"


class InstalledProfile(BaseModel):
    """One profile the agent holds. Mirrors agent `InstalledProfile`."""

    profile_id: str
    profile_revision: Optional[str] = None


class InventoryIssue(BaseModel):
    """One Spec file the agent could not turn into an entry."""

    code: str
    spec_file: str
    profile_id: Optional[str] = None


class ProfileInventory(BaseModel):
    """The agent's answer to "what could I launch right now".

    `inventory_complete` is the field that gives the rest its meaning: while
    it is false, a profile_id missing from `profiles` is NOT evidence the
    device lacks that profile, only that this pass could not account for
    everything the device holds.
    """

    profile_bundle_id: Optional[str] = None
    inventory_complete: bool
    profiles: list[InstalledProfile] = []
    issues: list[InventoryIssue] = []

    def entry(self, profile_id: str) -> Optional[InstalledProfile]:
        """The entry for one id, or None when the agent did not list it."""
        for installed in self.profiles:
            if installed.profile_id == profile_id:
                return installed
        return None


@dataclass(frozen=True)
class InventoryRead:
    """The complete result of ONE read of ONE device.

    `inventory` is present iff `status is REPORTED`; the dataclass does not
    enforce that, `read_profile_inventory` is the only producer and it holds
    the invariant. `diagnostic` names what went wrong in words for a log and
    is never the thing a decision is made on — that is `status`.
    """

    status: InventoryStatus
    inventory: Optional[ProfileInventory] = None
    diagnostic: str = ""

    @property
    def reported(self) -> bool:
        return self.status is InventoryStatus.REPORTED


def _unreachable(diagnostic: str) -> InventoryRead:
    return InventoryRead(
        status=InventoryStatus.AGENT_UNREACHABLE, diagnostic=diagnostic
    )


async def read_profile_inventory(
    agent_url: str,
    *,
    timeout: float = DEFAULT_INVENTORY_TIMEOUT,
    transport: Optional[Callable[..., Any]] = None,
) -> InventoryRead:
    """Read one Device Agent's profile inventory. ONE request, bounded, total.

    TOTAL: no exception escapes. Every way this can fail resolves to a typed
    status, for the same reason `observe_runtime` does it — a caller that has
    to interpret an exception will guess, and the guess that costs most here
    is "the profile is not on the device", which is a claim this function is
    never entitled to make.

    `transport` is injected rather than patched so a test can count calls and
    prove the once-per-device rule; production leaves it None and gets
    `agent_get`.
    """
    send = transport if transport is not None else agent_get
    where = f"{agent_url}{INVENTORY_PATH}"

    try:
        payload = await send(agent_url, INVENTORY_PATH, timeout=timeout)
    except httpx2.TimeoutException as e:
        return _unreachable(f"inventory read timed out after {timeout}s: {e}")
    except httpx2.HTTPStatusError as e:
        # Checked BEFORE the generic HTTPError below, which it subclasses.
        status_code = getattr(getattr(e, "response", None), "status_code", None)
        if status_code == 404:
            return InventoryRead(
                status=InventoryStatus.AGENT_TOO_OLD,
                diagnostic=(
                    f"{where} answered 404; this agent predates 1.0.10 and "
                    "serves no profile inventory"
                ),
            )
        return _unreachable(f"inventory read failed: HTTP {status_code}: {e}")
    except httpx2.HTTPError as e:
        return _unreachable(
            f"inventory read failed: {type(e).__name__}: {e}"
        )
    except Exception as e:  # noqa: BLE001 - totality is the contract
        # `agent_get` raises ValueError for a non-JSON body; anything else
        # here is unforeseen and is still "this device did not say".
        return _unreachable(f"inventory read error: {type(e).__name__}: {e}")

    if not isinstance(payload, dict):
        return _unreachable(
            f"unexpected inventory payload type: {type(payload).__name__}"
        )

    try:
        inventory = ProfileInventory.model_validate(payload)
    except ValidationError as e:
        return _unreachable(
            f"unexpected inventory payload: {e.error_count()} schema "
            f"violation(s): {e.errors(include_url=False)[:3]}"
        )

    return InventoryRead(status=InventoryStatus.REPORTED, inventory=inventory)
