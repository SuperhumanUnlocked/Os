"""
---
Header_Standard: "V1.4"
Title: "Profiles API"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "os_organism.EC.DeviceAgents"
FilePath: "os_organism/EC/device_agents/app/api/profiles.py"
Layer: "API"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: >
  GET /profiles — which profiles this agent could launch from what it holds
  right now, and at which revision. Always 200, read-only, no side effects.
DocID: "profiles-api-152-001"
Visibility: "Visible"
Calls:
  - "os_organism.EC.DeviceAgents.Core.ProfileInventory"
  - "os_organism.EC.DeviceAgents.Core.Models"
DependsOn:
  - "pip:fastapi"
---
"""

import logging

from fastapi import APIRouter

from ..core.models import (
    ProfileInventoryIssue,
    ProfileInventoryIssueCode,
    ProfilesResponse,
)
from ..core.profile_inventory import collect_profile_inventory

logger = logging.getLogger("spark-agent.api.profiles")

router = APIRouter()


@router.get("/profiles", response_model=ProfilesResponse)
async def profiles() -> ProfilesResponse:
    """Report the profile inventory this agent holds.

    ALWAYS 200. The question is "what do you have", and an agent that has
    nothing, or cannot tell what it has, is answering that question — not
    failing to. Those answers are carried in the body, where a caller can
    read them, rather than in a status code that flattens them into "error".

    READ-ONLY OBSERVATION. Nothing here starts, stops or changes anything,
    and nothing here is an input to a permission, trust or admission
    decision, in this agent or in any caller. It reports; it decides nothing.

    FAIL-CLOSED READING. `inventory_complete == false` means at least one file
    could not be accounted for, and while it is false a profile_id missing
    from `profiles` is NOT proof this agent lacks that profile — only that
    this pass could not account for everything on the device. Absence may be
    read as absence only while `inventory_complete` is true.
    """
    try:
        return collect_profile_inventory()
    except Exception as e:
        # The endpoint's own contract is that it always answers. An unforeseen
        # failure is still an inventory this agent could not take, which is
        # exactly what INVENTORY_UNAVAILABLE says -- and saying it keeps the
        # caller's fail-closed reading correct, where a 500 would leave it
        # guessing whether absence meant absence.
        logger.exception("Profile inventory failed: %s", e)
        return ProfilesResponse(
            profile_bundle_id=None,
            inventory_complete=False,
            profiles=[],
            issues=[
                ProfileInventoryIssue(
                    code=ProfileInventoryIssueCode.INVENTORY_UNAVAILABLE,
                    spec_file="",
                )
            ],
        )
