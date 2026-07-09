"""
---
Header_Standard: "V1.4"
Title: "Router API Models"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.EC.Router.APIModels"
FilePath: "Gepetto/EC/router/api/models.py"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Stable"
Status: "Active"
Summary: >
  Pydantic models for Router API responses. Defines the /api/health schema
  and the standard error response.
DocID: "0abcdef1234567890a1b2c3d4e5f67890"
Visibility: "Visible"
Calls: []
DependsOn:
  - "pip:pydantic@2.5.0"
---
"""

from pydantic import BaseModel, Field
from typing import Dict, Any, Literal, Union


class HealthResponse(BaseModel):
    """Response model for /api/health.

    degraded = some backends down but still usable; backend value None =
    not yet probed (cold start). "stopped" (BL-102 AP-2) is benign: the operator
    deliberately stopped a lifecycle-managed backend, so the probe was skipped.
    It is downgrade-neutral — the aggregate reads "stopped" only when ALL
    required backends are stopped and nothing else is unhealthy/degraded.
    """
    status: Literal["starting", "healthy", "degraded", "unhealthy", "stopped"] = Field(
        ..., description="Service status"
    )
    backends: Dict[str, Union[bool, Literal["stopped"], None]] = Field(
        default_factory=dict,
        description="Backend health status (True/False/None, or 'stopped')",
    )


class ErrorResponse(BaseModel):
    """Standard error response format.

    codes: ENGINE_NOT_FOUND, BACKEND_UNHEALTHY, TIMEOUT, INVALID_REQUEST.
    """
    status: str = Field(default="error", description="Status indicator")
    error: str = Field(..., description="Human-readable error message")
    code: str = Field(..., description="Machine-readable error code")
    details: Dict[str, Any] = Field(default_factory=dict, description="Additional context")
