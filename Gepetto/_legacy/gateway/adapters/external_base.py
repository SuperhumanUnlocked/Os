"""
---
Header_Standard: "V1.4"
Title: "External LLM Client Interface"
DocType: "Code"
CodeType: "Module"
System: "Gepetto"
Component: "Gepetto.Security.Gateway.ExternalBase"
FilePath: "Gepetto/System/gateway/adapters/external_base.py"
Layer: "Orchestration"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: "Protocol and error hierarchy for external LLM providers (OpenAI, Anthropic). Defines normalized response format and exception types for consistent error handling across adapters."
DocID: "a1f3e8c2d4b56f7890abcdef1234567890abcdef1234567890abcdef12345678"
Visibility: "Visible"
Calls: []
DependsOn: []
---
"""

from typing import Protocol
from dataclasses import dataclass


# ============================================================================
# Error Hierarchy
# ============================================================================

class ExternalLLMError(Exception):
    """Base exception for external LLM errors."""
    pass


class ExternalAuthError(ExternalLLMError):
    """Authentication failed (401, 403)."""
    pass


class ExternalRateLimitError(ExternalLLMError):
    """Rate limit exceeded (429)."""
    pass


class ExternalBadRequestError(ExternalLLMError):
    """Invalid request (400, 404, 413)."""
    pass


class ExternalUpstreamError(ExternalLLMError):
    """Provider/network error (500, 502, 503, DNS, TLS)."""
    pass


class ExternalTimeoutError(ExternalLLMError):
    """Request timeout."""
    pass


class ExternalUnknownError(ExternalLLMError):
    """Unexpected error (catch-all)."""
    pass


# ============================================================================
# Response Format
# ============================================================================

@dataclass
class ExternalLLMResponse:
    """Normalized response from external LLM providers.
    
    Attributes:
        text: Generated completion text
        model: Model identifier used
        prompt_tokens: Input tokens consumed
        completion_tokens: Output tokens generated
        total_tokens: Sum of prompt + completion tokens
        raw: Provider-specific raw response (IN-MEMORY ONLY, never persist)
    """
    text: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    raw: dict  # Provider-specific, not for audit/storage


# ============================================================================
# Protocol Interface
# ============================================================================

class ExternalLLMClient(Protocol):
    """Interface for external LLM providers (OpenAI, Anthropic, etc.).
    
    All implementations must:
    - Support async/await
    - Handle retries internally (configurable via ENV)
    - Map provider errors to structured exceptions
    - Return normalized ExternalLLMResponse
    
    Error Handling:
        ExternalAuthError: Invalid API key (401, 403)
        ExternalRateLimitError: Rate limit exceeded (429)
        ExternalBadRequestError: Invalid request (400, 404, 413)
        ExternalUpstreamError: Provider error (500, 502, 503, network)
        ExternalTimeoutError: Request timeout
        ExternalUnknownError: Unexpected error
    """
    
    async def generate(
        self,
        prompt: str,
        *,
        model: str,
        max_tokens: int,
        temperature: float,
        timeout_s: float
    ) -> ExternalLLMResponse:
        """Generate completion from external LLM.
        
        Args:
            prompt: User input text
            model: Model identifier (e.g., "gpt-4.1-mini", "claude-3.5-sonnet")
            max_tokens: Maximum tokens to generate
            temperature: Sampling temperature (0.0-1.0)
            timeout_s: Per-request timeout in seconds
        
        Returns:
            ExternalLLMResponse with normalized fields
        
        Raises:
            ExternalAuthError: Authentication failed
            ExternalRateLimitError: Rate limit exceeded
            ExternalBadRequestError: Invalid request parameters
            ExternalUpstreamError: Provider/network error
            ExternalTimeoutError: Request timeout
            ExternalUnknownError: Unexpected error
        """
        ...
