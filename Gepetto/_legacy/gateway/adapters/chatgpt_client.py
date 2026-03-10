"""
---
Header_Standard: "V1.4"
Title: "ChatGPT Client Adapter"
DocType: "Code"
CodeType: "Module"
System: "Gepetto"
Component: "Gepetto.Security.Gateway.ChatGPTClient"
FilePath: "Gepetto/System/gateway/adapters/chatgpt_client.py"
Layer: "Orchestration"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: "OpenAI API adapter with retry/backoff, timeout handling, and error mapping. Implements ExternalLLMClient protocol for consistent external LLM integration."
DocID: "b2f4e9c3d5b67f8901abcdef2345678901abcdef2345678901abcdef23456789"
Visibility: "Visible"
Calls: ["Gepetto.Security.Gateway.ExternalBase"]
DependsOn: ["pip:httpx@0.27.0"]
---
"""

"""
Purpose: OpenAI API client with retry logic, error mapping, and token extraction
Run: Called from /v1/external/generate endpoint
Dependencies: httpx (async HTTP client)
Error handling: Maps HTTP codes to structured exceptions (no response bodies in messages)
Configuration: Reads OPENAI_API_KEY, UPSTREAM_TIMEOUT_S, EXTERNAL_RETRY_DELAYS_MS from ENV
"""

import os
import asyncio
import logging
from typing import List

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

logger = logging.getLogger("gateway.chatgpt_client")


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


class ChatGPTClient:
    """OpenAI API client implementing ExternalLLMClient protocol.
    
    Features:
    - Async HTTP with httpx
    - Exponential backoff retry (configurable via ENV)
    - Per-request timeout
    - HTTP status → structured exception mapping
    - Token usage extraction from OpenAI response
    
    Configuration:
        OPENAI_API_KEY: API key (required)
        UPSTREAM_TIMEOUT_S: Per-request timeout in seconds (default: 30)
        EXTERNAL_RETRY_DELAYS_MS: Comma-separated retry delays (default: "250,500,1000")
    
    Example:
        client = ChatGPTClient()
        response = await client.generate(
            prompt="Hello",
            model="gpt-4.1-mini",
            max_tokens=512,
            temperature=0.7,
            timeout_s=30.0
        )
    """
    
    def __init__(self):
        """Initialize ChatGPT client with ENV configuration.
        
        Raises:
            ValueError: If OPENAI_API_KEY is not set
        """
        self.api_key = os.getenv("OPENAI_API_KEY")
        if not self.api_key:
            raise ValueError("OPENAI_API_KEY environment variable is required")
        
        self.base_url = "https://api.openai.com/v1/chat/completions"
        
        # Parse configuration
        timeout_str = os.getenv("UPSTREAM_TIMEOUT_S", "30")
        try:
            self.default_timeout_s = float(timeout_str)
        except ValueError:
            logger.warning(f"Invalid UPSTREAM_TIMEOUT_S '{timeout_str}', using 30s")
            self.default_timeout_s = 30.0
        
        retry_delays_str = os.getenv("EXTERNAL_RETRY_DELAYS_MS", "250,500,1000")
        self.retry_delays_ms = _parse_retry_delays(retry_delays_str)
        
        logger.info(
            f"ChatGPT client initialized: "
            f"timeout={self.default_timeout_s}s, "
            f"retry_delays={self.retry_delays_ms}ms"
        )
    
    async def _call_openai(
        self,
        prompt: str,
        model: str,
        max_tokens: int,
        temperature: float,
        timeout_s: float
    ) -> ExternalLLMResponse:
        """Make single API call to OpenAI (no retry logic).
        
        Args:
            prompt: User input text
            model: Model identifier (e.g., "gpt-4.1-mini")
            max_tokens: Maximum tokens to generate
            temperature: Sampling temperature (0.0-1.0)
            timeout_s: Request timeout in seconds
        
        Returns:
            ExternalLLMResponse with normalized fields
        
        Raises:
            ExternalAuthError: 401, 403
            ExternalRateLimitError: 429
            ExternalBadRequestError: 400, 404, 413
            ExternalUpstreamError: 500+, network errors
            ExternalTimeoutError: Timeout
        """
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json"
        }
        
        payload = {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": max_tokens,
            "temperature": temperature
        }
        
        try:
            async with httpx.AsyncClient(timeout=timeout_s) as client:
                response = await client.post(
                    self.base_url,
                    headers=headers,
                    json=payload
                )
                response.raise_for_status()
                
                # Parse successful response
                data = response.json()
                
                # Extract text
                choices = data.get("choices", [])
                if not choices:
                    raise ExternalUpstreamError(f"OpenAI returned empty choices array")
                
                text = choices[0].get("message", {}).get("content", "")
                
                # Extract token usage
                usage = data.get("usage", {})
                prompt_tokens = usage.get("prompt_tokens", 0)
                completion_tokens = usage.get("completion_tokens", 0)
                total_tokens = usage.get("total_tokens", prompt_tokens + completion_tokens)
                
                return ExternalLLMResponse(
                    text=text,
                    model=model,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    total_tokens=total_tokens,
                    raw=data  # In-memory only, never persisted
                )
        
        except httpx.TimeoutException as e:
            logger.warning(f"OpenAI timeout after {timeout_s}s: {e}")
            raise ExternalTimeoutError(f"OpenAI timeout after {timeout_s}s")
        
        except httpx.HTTPStatusError as e:
            status = e.response.status_code
            
            # Map HTTP status to structured exceptions
            # CRITICAL: No response body in exception message (privacy/security)
            if status in [401, 403]:
                logger.warning(f"OpenAI auth failed: {status}")
                raise ExternalAuthError(f"OpenAI auth failed: {status}")
            
            elif status == 429:
                logger.warning(f"OpenAI rate limit: {status}")
                raise ExternalRateLimitError(f"OpenAI rate limit: {status}")
            
            elif status in [400, 404, 413]:
                logger.warning(f"OpenAI bad request: {status}")
                raise ExternalBadRequestError(f"OpenAI bad request: {status}")
            
            elif status >= 500:
                logger.error(f"OpenAI server error: {status}")
                raise ExternalUpstreamError(f"OpenAI server error: {status}")
            
            else:
                logger.error(f"OpenAI unexpected status: {status}")
                raise ExternalUnknownError(f"OpenAI unexpected status: {status}")
        
        except (httpx.NetworkError, httpx.ConnectError) as e:
            logger.error(f"OpenAI network error: {type(e).__name__}")
            raise ExternalUpstreamError(f"OpenAI network error: {type(e).__name__}")
        
        except Exception as e:
            logger.error(f"OpenAI unexpected error: {type(e).__name__}")
            raise ExternalUnknownError(f"OpenAI unexpected error: {type(e).__name__}")
    
    async def generate(
        self,
        prompt: str,
        *,
        model: str,
        max_tokens: int,
        temperature: float,
        timeout_s: float
    ) -> ExternalLLMResponse:
        """Generate completion with retry/backoff logic.
        
        Implements ExternalLLMClient protocol.
        
        Retry behavior:
        - Retries on ExternalUpstreamError and ExternalTimeoutError only
        - Auth errors (401/403) and bad requests (400) are NOT retried
        - Rate limits (429) are NOT retried (caller should handle backoff)
        - Exponential backoff delays from EXTERNAL_RETRY_DELAYS_MS
        
        Args:
            prompt: User input text
            model: Model identifier (e.g., "gpt-4.1-mini")
            max_tokens: Maximum tokens to generate
            temperature: Sampling temperature (0.0-1.0)
            timeout_s: Per-request timeout in seconds
        
        Returns:
            ExternalLLMResponse on success
        
        Raises:
            ExternalAuthError: Authentication failed (no retry)
            ExternalRateLimitError: Rate limit exceeded (no retry)
            ExternalBadRequestError: Invalid request (no retry)
            ExternalUpstreamError: Provider/network error (after all retries)
            ExternalTimeoutError: Request timeout (after all retries)
            ExternalUnknownError: Unexpected error
        """
        last_error = None
        
        for attempt, delay_ms in enumerate(self.retry_delays_ms):
            try:
                logger.info(f"OpenAI attempt {attempt + 1}/{len(self.retry_delays_ms)}")
                return await self._call_openai(
                    prompt=prompt,
                    model=model,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    timeout_s=timeout_s
                )
            
            except (ExternalUpstreamError, ExternalTimeoutError) as e:
                last_error = e
                
                # Last attempt - don't sleep, just raise
                if attempt == len(self.retry_delays_ms) - 1:
                    logger.error(f"OpenAI all retries exhausted: {e}")
                    raise
                
                # Sleep before next retry
                logger.warning(f"OpenAI retry {attempt + 1} failed: {e}, waiting {delay_ms}ms")
                await asyncio.sleep(delay_ms / 1000.0)
            
            except (ExternalAuthError, ExternalRateLimitError, ExternalBadRequestError) as e:
                # Don't retry auth/rate-limit/bad-request errors
                logger.error(f"OpenAI non-retryable error: {type(e).__name__}: {e}")
                raise
        
        # Should never reach here (last attempt raises), but safety fallback
        if last_error:
            raise last_error
        raise ExternalUnknownError("OpenAI retry loop completed without result")
