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
from typing import List, Optional, Dict, Any, Literal, Union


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


class Message(BaseModel):
    """Single message in chat conversation (OpenAI-style)."""
    role: str = Field(..., description="Message role (user/assistant/system)")
    content: str = Field(..., description="Message content")


class ChatRequest(BaseModel):
    """Request model for /api/chat.

    OpenAI-style messages[], NOT a prompt string; v1 non-streaming only
    (stream=False); engine falls back to default_engine; messages flattened
    to prompt by OllamaAdapter.
    """
    messages: List[Message] = Field(..., description="Conversation messages (OpenAI-style)")
    engine: Optional[str] = Field(default=None, description="Engine ID to use")
    stream: bool = Field(default=False, description="Stream responses (v1: must be false)")
    temperature: Optional[float] = Field(default=None, description="Temperature override")
    max_tokens: Optional[int] = Field(default=None, description="Max tokens override")


class ChatResponse(BaseModel):
    """Response model for /api/chat (non-streaming).

    content is the required completion text (OpenAI-compatible key).
    """
    content: str = Field(..., description="Model completion")
    model: Optional[str] = Field(default=None, description="Model identifier")
    engine: Optional[str] = Field(default=None, description="Engine used")
    tokens: Optional[Dict[str, int]] = Field(default=None, description="Token usage")


class ErrorResponse(BaseModel):
    """Standard error response format.

    codes: ENGINE_NOT_FOUND, BACKEND_UNHEALTHY, TIMEOUT, INVALID_REQUEST.
    """
    status: str = Field(default="error", description="Status indicator")
    error: str = Field(..., description="Human-readable error message")
    code: str = Field(..., description="Machine-readable error code")
    details: Dict[str, Any] = Field(default_factory=dict, description="Additional context")
