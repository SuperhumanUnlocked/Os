"""
---
Header_Standard: "V1.4"
Title: "Resolve API"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.EC.DeviceAgents.API.Resolve"
FilePath: "Gepetto/EC/device_agents/app/api/resolve.py"
Layer: "API"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "4 - Mature"
Status: "Active"
Summary: >
  POST /resolve endpoint. Receives profile_id + overrides from Router,
  delegates to resolver pipeline, returns validated effective_launch
  or structured errors. No side effects.
DocID: "resolve-api-2964-001"
Visibility: "Visible"
Calls:
  - "Gepetto.Spark.Agent.Core.Resolver"
  - "Gepetto.Spark.Agent.Core.Models"
  - "Gepetto.Spark.Agent.Core.SpecLoader"
DependsOn:
  - "pip:fastapi"
Phase: "2.9.6.4"
---
"""

from fastapi import APIRouter, HTTPException
from pydantic import ValidationError
import logging

from ..core.models import ResolveRequest, ResolveResponse
from ..core.resolver import resolve
from ..core.spec_loader import SpecNotFoundError

logger = logging.getLogger("spark-agent.api.resolve")

router = APIRouter()


@router.post("/resolve", response_model=ResolveResponse)
async def resolve_profile(request: ResolveRequest) -> ResolveResponse:
    """
    C3 Core - Validate and expand profile parameters.
    
    This endpoint:
    - Loads spec from disk (every request, no cache)
    - Validates overrides against constraints
    - Clamps soft violations, aborts hard violations
    - Returns preview (for UI) + exec (for launch)
    
    HTTP Strategy:
    - 200: Validation performed (check 'validated' in body)
    - 404: Spec not found
    - 422: Request schema invalid
    - 500: Agent internal error
    
    No side effects - this endpoint does NOT start containers.
    """
    logger.info(f"Resolve request: profile_id={request.profile_id}, overrides={request.overrides}")
    
    try:
        response = resolve(request)
        
        # If spec not found, return 404
        if not response.validated and response.errors:
            first_error = response.errors[0]
            if first_error.code == "SPEC_NOT_FOUND":
                raise HTTPException(status_code=404, detail=first_error.message)
        
        return response
        
    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Unexpected error in resolve: {e}")
        raise HTTPException(status_code=500, detail="Internal agent error")
