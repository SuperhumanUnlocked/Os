"""
---
Header_Standard: "V1.4"
Title: "Router API Models"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.Services.Router.APIModels"
FilePath: "Gepetto/services/router/api/models.py"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Draft"
Summary: >
  Pydantic models for Router API requests/responses. Defines /api/models,
  /api/health, /api/chat schemas with UI compatibility.
DocID: "0abcdef1234567890a1b2c3d4e5f67890"
Visibility: "Visible"
Calls: []
DependsOn:
  - "pip:pydantic@2.5.0"
---
"""

from pydantic import BaseModel, Field
from typing import List, Optional, Dict, Any, Literal


# ============================================================================
# /api/models Response
# ============================================================================

class EngineInfo(BaseModel):
    """
    Engine information for /api/models response.
    
    UI expects:
    - id: REQUIRED (engine identifier)
    - display_name: Optional (human-readable name)
    - available: Optional (for disabled state)
    - backend: Optional (backend identifier)
    - model: Optional (model name on backend)
    - role: Optional (worker/planner)
    - tags: Optional (for filtering/grouping)
    """
    id: str = Field(..., description="Unique engine identifier")
    display_name: str = Field(..., description="Human-readable name")
    primary: bool = Field(default=False, description="Primary engine flag for UI")
    available: bool = Field(default=True, description="Availability status")
    backend: Optional[str] = Field(default=None, description="Backend identifier")
    model: Optional[str] = Field(default=None, description="Model name")
    role: Optional[str] = Field(default=None, description="Role descriptor")
    tags: List[str] = Field(default_factory=list, description="Tags for filtering")


class ModelsResponse(BaseModel):
    """Response model for /api/models endpoint."""
    engines: List[EngineInfo] = Field(..., description="List of available engines")


# ============================================================================
# /api/health Response
# ============================================================================

class HealthResponse(BaseModel):
    """
    Response model for /api/health endpoint.
    
    Status values:
    - "starting": Cold start, backends not yet probed
    - "healthy": All backends operational
    - "degraded": Some backends down (but service still usable)
    - "unhealthy": All backends down
    
    Backend health:
    - True: Backend healthy
    - False: Backend unhealthy
    - None: Backend not yet probed (cold start)
    """
    status: Literal["starting", "healthy", "degraded", "unhealthy"] = Field(
        ..., description="Service status"
    )
    backends: Dict[str, Optional[bool]] = Field(
        default_factory=dict, description="Backend health status (True/False/None)"
    )


# ============================================================================
# /api/chat Request/Response
# ============================================================================

class Message(BaseModel):
    """Single message in chat conversation (OpenAI-style)."""
    role: str = Field(..., description="Message role (user/assistant/system)")
    content: str = Field(..., description="Message content")


class ChatRequest(BaseModel):
    """
    Request model for /api/chat endpoint.
    
    CRITICAL: Uses OpenAI-style messages[] format, NOT prompt string!
    
    V1 Constraints:
    - stream must be false (non-streaming only)
    - engine is optional (falls back to default_engine)
    - messages[] is converted to prompt internally by OllamaAdapter
    """
    messages: List[Message] = Field(..., description="Conversation messages (OpenAI-style)")
    engine: Optional[str] = Field(default=None, description="Engine ID to use")
    stream: bool = Field(default=False, description="Stream responses (v1: must be false)")
    temperature: Optional[float] = Field(default=None, description="Temperature override")
    max_tokens: Optional[int] = Field(default=None, description="Max tokens override")


class ChatResponse(BaseModel):
    """
    Response model for /api/chat endpoint (non-streaming).
    
    UI expects:
    - content: REQUIRED (completion text) - CHANGED from 'response' to match OpenAI
    - model: Optional (model identifier)
    - tokens: Optional (token usage stats)
    """
    content: str = Field(..., description="Model completion")
    model: Optional[str] = Field(default=None, description="Model identifier")
    engine: Optional[str] = Field(default=None, description="Engine used")
    tokens: Optional[Dict[str, int]] = Field(default=None, description="Token usage")


# ============================================================================
# Error Response
# ============================================================================

class ErrorResponse(BaseModel):
    """
    Standard error response format.
    
    V1 Error Codes:
    - ENGINE_NOT_FOUND: Requested engine doesn't exist
    - BACKEND_UNHEALTHY: Backend is unhealthy with no fallback
    - TIMEOUT: Request exceeded timeout
    - INVALID_REQUEST: Malformed request
    """
    status: str = Field(default="error", description="Status indicator")
    error: str = Field(..., description="Human-readable error message")
    code: str = Field(..., description="Machine-readable error code")
    details: Dict[str, Any] = Field(default_factory=dict, description="Additional context")
