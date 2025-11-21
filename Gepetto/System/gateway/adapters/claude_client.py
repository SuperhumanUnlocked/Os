"""
---
Header_Standard: "V1.4"
Title: "Claude Client Adapter (Anthropic Messages API)"
DocType: "Code"
CodeType: "Module"
System: "Gepetto"
Component: "Gepetto.Security.Gateway.ClaudeClient"
FilePath: "Gepetto/System/gateway/adapters/claude_client.py"
Layer: "Orchestration"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Draft"
Summary: "Anthropic Messages API adapter with retry/backoff, timeout handling, and error mapping. Implements ExternalLLMClient protocol for consistent external LLM integration."
DocID: ""
Visibility: "Visible"
Calls: ["Gepetto.Security.Gateway.ExternalBase"]
DependsOn: ["pip:httpx@0.27.0", "service:Anthropic.API"]
---
"""

"""
Purpose: Anthropic Messages API client with retry logic, error mapping, and token extraction
Run: Called from /v1/external/generate endpoint
Dependencies: httpx (async HTTP client)
Error handling: Maps HTTP codes to structured exceptions (no response bodies in messages)
Configuration: Reads ANTHROPIC_API_KEY, UPSTREAM_TIMEOUT_S, EXTERNAL_RETRY_DELAYS_MS from ENV
"""

import os
import asyncio
import logging
from typing import List, Optional, Sequence

import httpx

from Gepetto.System.gateway.adapters.external_base import (
    ExternalLLMClient,
    ExternalLLMResponse,
    ExternalAuthError,
    ExternalRateLimitError,
    ExternalBadRequestError,
    ExternalUpstreamError,
    ExternalTimeoutError,
    ExternalUnknownError,
)

logger = logging.getLogger("gateway.claude_client")

# Anthropic API version (stable, hardcoded per Sprint-2 design)
ANTHROPIC_API_VERSION = "2023-06-01"


def _parse_retry_delays(env_value: str) -> List[int]:
    """Parse comma-separated retry delays from ENV.
    
    Args:
        env_value: Comma-separated milliseconds (e.g., "250,500,1000")
    
    Returns:
        List of delay values in milliseconds
    
    Example:
        >>> _parse_retry_delays("250,500,1000")
        [250, 500, 1000]
    """
    try:
        delays = [int(x.strip()) for x in env_value.split(",")]
        # Validate: max 5 retries, max 5000ms per delay
        if len(delays) > 5:
            logger.warning(f"Retry delays exceed 5 steps, truncating: {delays}")
            delays = delays[:5]
        delays = [min(d, 5000) for d in delays]
        return delays
    except Exception as e:
        logger.error(f"Failed to parse retry delays '{env_value}': {e}, using default")
        return [250, 500, 1000]


class ClaudeClient:
    """Anthropic Messages API client implementing ExternalLLMClient protocol.
    
    Features:
    - Async HTTP with httpx
    - Exponential backoff retry (configurable via ENV)
    - Per-request timeout
    - HTTP status → structured exception mapping
    - Token usage extraction from Anthropic response (input_tokens/output_tokens)
    
    Configuration:
        ANTHROPIC_API_KEY: API key (required)
        ANTHROPIC_BASE_URL: Base URL (default: https://api.anthropic.com/v1/messages)
        UPSTREAM_TIMEOUT_S: Per-request timeout in seconds (default: 30)
        EXTERNAL_RETRY_DELAYS_MS: Comma-separated retry delays (default: "250,500,1000")
    
    Example:
        client = ClaudeClient()
        response = await client.generate(
            prompt="Hello",
            model="claude-3-5-sonnet-20240620",
            max_tokens=512,
            temperature=0.7
        )
    """
    
    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        http_client: Optional[httpx.AsyncClient] = None,
        timeout_s: Optional[float] = None,
        retry_delays_ms: Optional[Sequence[int]] = None,
    ):
        """Initialize Claude client.
        
        Args:
            api_key: Anthropic API key (default: from ANTHROPIC_API_KEY env)
            base_url: API base URL (default: https://api.anthropic.com/v1/messages)
            http_client: Optional httpx client for testing (default: creates new client)
            timeout_s: Request timeout in seconds (default: from UPSTREAM_TIMEOUT_S or 30)
            retry_delays_ms: Retry delays in milliseconds (default: from EXTERNAL_RETRY_DELAYS_MS or [250,500,1000])
        """
        self.api_key = api_key or os.getenv("ANTHROPIC_API_KEY", "")
        if not self.api_key:
            logger.warning("ANTHROPIC_API_KEY not set, client will fail at runtime")
        
        self.base_url = base_url or os.getenv(
            "ANTHROPIC_BASE_URL",
            "https://api.anthropic.com/v1/messages"
        )
        
        # Timeout configuration
        timeout_env = os.getenv("UPSTREAM_TIMEOUT_S", "30")
        try:
            self.timeout_s = timeout_s if timeout_s is not None else float(timeout_env)
        except ValueError:
            logger.warning(f"Invalid UPSTREAM_TIMEOUT_S '{timeout_env}', using 30s")
            self.timeout_s = 30.0
        
        # Retry configuration
        if retry_delays_ms is not None:
            self.retry_delays_ms = list(retry_delays_ms)
        else:
            retry_env = os.getenv("EXTERNAL_RETRY_DELAYS_MS", "250,500,1000")
            self.retry_delays_ms = _parse_retry_delays(retry_env)
        
        # HTTP client (injected for tests, or created)
        if http_client:
            self._http_client = http_client
            self._owns_client = False
        else:
            self._http_client = httpx.AsyncClient(timeout=self.timeout_s)
            self._owns_client = True
    
    async def close(self):
        """Close HTTP client if owned."""
        if self._owns_client:
            await self._http_client.aclose()
    
    def _build_headers(self) -> dict:
        """Build HTTP headers for Anthropic API.
        
        Returns:
            Dict with required headers (x-api-key, anthropic-version, content-type)
        """
        return {
            "x-api-key": self.api_key,
            "anthropic-version": ANTHROPIC_API_VERSION,
            "content-type": "application/json",
        }
    
    def _build_payload(
        self,
        prompt: str,
        model: str,
        max_tokens: int,
        temperature: float,
    ) -> dict:
        """Build Anthropic Messages API request payload.
        
        Args:
            prompt: User prompt text
            model: Model identifier (e.g., "claude-3-5-sonnet-20240620")
            max_tokens: Maximum tokens to generate
            temperature: Sampling temperature (0.0-1.0)
        
        Returns:
            Dict with Anthropic API payload (model, max_tokens, temperature, messages)
        
        Note:
            No system prompt in Sprint-2 (consistent with ChatGPT adapter)
        """
        return {
            "model": model,
            "max_tokens": max_tokens,
            "temperature": temperature if temperature is not None else 0.0,
            "messages": [
                {
                    "role": "user",
                    "content": prompt,
                }
            ],
        }
    
    def _map_usage(self, usage: dict) -> tuple[int, int, int]:
        """Map Anthropic usage fields to normalized token counts.
        
        Args:
            usage: Usage dict from Anthropic response
        
        Returns:
            Tuple of (prompt_tokens, completion_tokens, total_tokens)
        
        Example:
            >>> _map_usage({"input_tokens": 10, "output_tokens": 20})
            (10, 20, 30)
        """
        try:
            input_tokens = usage.get("input_tokens", 0)
            output_tokens = usage.get("output_tokens", 0)
            total = input_tokens + output_tokens
            return input_tokens, output_tokens, total
        except Exception as e:
            logger.warning(f"Failed to parse usage tokens: {e}")
            return 0, 0, 0
    
    def _map_error(self, status_code: int, response_text: str) -> Exception:
        """Map HTTP status code to structured exception.
        
        Args:
            status_code: HTTP status code
            response_text: Response body (not included in exception message)
        
        Returns:
            Appropriate ExternalLLMError subclass
        
        Mapping:
            401, 403 → ExternalAuthError
            429 → ExternalRateLimitError
            400, 404, 413, 422 → ExternalBadRequestError
            500, 502, 503, 504 → ExternalUpstreamError
        """
        if status_code in (401, 403):
            return ExternalAuthError(f"Authentication failed (HTTP {status_code})")
        elif status_code == 429:
            return ExternalRateLimitError(f"Rate limit exceeded (HTTP {status_code})")
        elif status_code in (400, 404, 413, 422):
            return ExternalBadRequestError(f"Bad request (HTTP {status_code})")
        elif status_code in (500, 502, 503, 504):
            return ExternalUpstreamError(f"Upstream error (HTTP {status_code})")
        else:
            return ExternalUnknownError(f"Unexpected status code {status_code}")
    
    async def _call_api(
        self,
        payload: dict,
        headers: dict,
    ) -> dict:
        """Make single API call to Anthropic (no retry logic).
        
        Args:
            payload: Request JSON payload
            headers: HTTP headers
        
        Returns:
            Response JSON dict
        
        Raises:
            ExternalAuthError: Authentication failed (401, 403)
            ExternalRateLimitError: Rate limit exceeded (429)
            ExternalBadRequestError: Invalid request (400, 404, 413, 422)
            ExternalUpstreamError: Provider error (5xx) or network error
            ExternalTimeoutError: Request timeout
        """
        try:
            response = await self._http_client.post(
                self.base_url,
                json=payload,
                headers=headers,
            )
            
            # Success case
            if response.status_code == 200:
                return response.json()
            
            # Error cases
            raise self._map_error(response.status_code, response.text)
        
        except httpx.TimeoutException as e:
            raise ExternalTimeoutError(f"Request timeout: {e}")
        except httpx.RequestError as e:
            # Network errors (DNS, connection refused, etc.)
            raise ExternalUpstreamError(f"Network error: {e}")
        except (ExternalAuthError, ExternalRateLimitError, ExternalBadRequestError, 
                ExternalUpstreamError, ExternalTimeoutError):
            # Re-raise structured errors
            raise
        except Exception as e:
            # Catch-all for unexpected errors
            raise ExternalUnknownError(f"Unexpected error: {e}")
    
    async def generate(
        self,
        prompt: str,
        model: str,
        max_tokens: int,
        temperature: Optional[float] = None,
        request_id: Optional[str] = None,
    ) -> ExternalLLMResponse:
        """Generate completion from Anthropic Claude.
        
        Args:
            prompt: User prompt text
            model: Model identifier (e.g., "claude-3-5-sonnet-20240620")
            max_tokens: Maximum tokens to generate
            temperature: Sampling temperature (default: 0.0)
            request_id: Optional request ID for logging
        
        Returns:
            ExternalLLMResponse with text, model, and token usage
        
        Raises:
            ExternalAuthError: Authentication failed
            ExternalRateLimitError: Rate limit exceeded
            ExternalBadRequestError: Invalid request
            ExternalUpstreamError: Provider error
            ExternalTimeoutError: Request timeout
            ExternalUnknownError: Unexpected error
        
        Note:
            Retries automatically on ExternalUpstreamError and ExternalTimeoutError
            using configured retry_delays_ms.
        """
        payload = self._build_payload(prompt, model, max_tokens, temperature or 0.0)
        headers = self._build_headers()
        
        # Retry loop (only for upstream/timeout errors)
        last_error = None
        for attempt in range(len(self.retry_delays_ms) + 1):
            try:
                response_data = await self._call_api(payload, headers)
                
                # Parse response
                content_list = response_data.get("content", [])
                if not content_list:
                    raise ExternalUpstreamError("Empty response from Anthropic")
                
                text = content_list[0].get("text", "")
                if not text:
                    raise ExternalUpstreamError("Empty text in response from Anthropic")
                
                model_used = response_data.get("model", model)
                usage = response_data.get("usage", {})
                prompt_tokens, completion_tokens, total_tokens = self._map_usage(usage)
                
                return ExternalLLMResponse(
                    text=text,
                    model=model_used,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    total_tokens=total_tokens,
                    raw=response_data,
                )
            
            except (ExternalUpstreamError, ExternalTimeoutError) as e:
                last_error = e
                # Retry if we have more attempts
                if attempt < len(self.retry_delays_ms):
                    delay_ms = self.retry_delays_ms[attempt]
                    logger.warning(
                        f"Attempt {attempt + 1} failed ({type(e).__name__}), "
                        f"retrying in {delay_ms}ms"
                    )
                    await asyncio.sleep(delay_ms / 1000.0)
                    continue
                else:
                    # Final attempt failed
                    raise
            
            except (ExternalAuthError, ExternalRateLimitError, ExternalBadRequestError):
                # No retry for auth/rate-limit/bad-request errors
                raise
        
        # Should not reach here, but safety net
        if last_error:
            raise last_error
        raise ExternalUnknownError("Retry loop exhausted without error")
