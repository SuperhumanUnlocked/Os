"""
---
Header_Standard: "V1.4"
Title: "Ollama Backend Adapter"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.Services.Router.Adapters.Ollama"
FilePath: "Gepetto/services/router/adapters/ollama.py"
Layer: "Adapters"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Draft"
Summary: >
  Ollama backend adapter for chat generation. Converts OpenAI-style messages
  to Ollama prompts, handles HTTP communication with /api/generate, and
  performs error handling with health probe integration.
DocID: "a1b2c3d4e5f67890abcdef1234567890"
Visibility: "Visible"
Calls:
  - "httpx.AsyncClient"
  - "Gepetto.Services.Router.Core.Health.HealthProber.force_unhealthy"
DependsOn:
  - "pip:httpx@0.27.0"
  - "Gepetto.Services.Router.Core.Health"
---
"""

import httpx
import logging
from typing import Any

logger = logging.getLogger(__name__)


def messages_to_prompt(messages: list[dict[str, str]]) -> str:
    """
    Convert OpenAI-style messages to Ollama prompt string.
    
    V1 Logic (minimal, deterministic):
    - Optional: System message as prefix
    - Required: Last user message as main prompt
    - No multi-turn concatenation (avoids prompt duplication)
    - No tool messages (v1 doesn't support tools)
    
    Args:
        messages: List of message dicts with 'role' and 'content'
    
    Returns:
        Prompt string for Ollama /api/generate
    
    Raises:
        ValueError: If no user message found in list
    
    Examples:
        >>> messages_to_prompt([{"role": "user", "content": "Hello"}])
        "Hello"
        
        >>> messages_to_prompt([
        ...     {"role": "system", "content": "You are helpful"},
        ...     {"role": "user", "content": "What is 2+2?"}
        ... ])
        "You are helpful\\n\\nWhat is 2+2?"
    """
    # Extract system message (optional)
    system_msg = next(
        (m["content"] for m in messages if m.get("role") == "system"),
        None
    )
    
    # Extract last user message (required)
    user_messages = [m for m in messages if m.get("role") == "user"]
    if not user_messages:
        raise ValueError("No user message found in messages list")
    
    user_prompt = user_messages[-1]["content"]
    
    # Combine system + user
    if system_msg:
        return f"{system_msg}\n\n{user_prompt}"
    return user_prompt


class OllamaAdapter:
    """
    Adapter for Ollama backend communication.
    
    Responsibilities:
    - Convert messages[] to prompt string
    - POST to /api/generate (non-streaming)
    - Parse Ollama response
    - Handle errors (timeout, connection, 404 model not found)
    - Force backend unhealthy on network failures
    
    V1 Constraints:
    - Non-streaming only (stream=False)
    - No tool calls support
    - Token counts: real values or null (no estimation)
    """
    
    def __init__(self, backend_id: str, base_url: str, health_prober: Any):
        """
        Initialize Ollama adapter.
        
        Args:
            backend_id: Backend identifier (for force_unhealthy calls)
            base_url: Ollama base URL (e.g., 'http://192.168.50.197:11434')
            health_prober: HealthProber instance for force_unhealthy calls
        """
        self.backend_id = backend_id
        self.base_url = base_url
        self.health_prober = health_prober
        logger.info(f"OllamaAdapter initialized for {backend_id} at {base_url}")
    
    async def generate(
        self,
        messages: list[dict[str, str]],
        model: str,
        temperature: float = 0.7,
        max_tokens: int | None = None
    ) -> dict[str, Any]:
        """
        Generate chat completion via Ollama /api/generate.
        
        Args:
            messages: OpenAI-style messages list
            model: Ollama model name (e.g., 'qwen2.5-coder:7b')
            temperature: Sampling temperature (default: 0.7)
            max_tokens: Max completion tokens (optional)
        
        Returns:
            Success response:
            {
                "content": "Generated text",
                "model": "qwen2.5-coder:7b",
                "tokens": {
                    "prompt": 15 or None,
                    "completion": 8 or None,
                    "total": 23 or None
                }
            }
            
            Error response (model not found):
            {
                "status": "error",
                "code": "MODEL_NOT_FOUND",
                "error": "Model 'invalid:7b' not found on backend"
            }
        
        Raises:
            httpx.TimeoutException: Request timeout (after force_unhealthy)
            httpx.ConnectError: Connection failed (after force_unhealthy)
        """
        # Convert messages to prompt
        try:
            prompt = messages_to_prompt(messages)
        except ValueError as e:
            return {
                "status": "error",
                "code": "INVALID_REQUEST",
                "error": str(e)
            }
        
        # Build Ollama request
        payload = {
            "model": model,
            "prompt": prompt,
            "stream": False,
            "options": {
                "temperature": temperature
            }
        }
        
        if max_tokens:
            payload["options"]["num_predict"] = max_tokens
        
        # HTTP POST to /api/generate
        url = f"{self.base_url}/api/generate"
        
        try:
            async with httpx.AsyncClient() as client:
                logger.debug(f"POST {url} with model={model}")
                response = await client.post(
                    url,
                    json=payload,
                    timeout=300.0  # 5 minute timeout for generation
                )
                
                # Handle 404 model not found (NOT a health issue)
                if response.status_code == 404:
                    error_data = response.json()
                    logger.warning(f"Model not found: {model} on {self.backend_id}")
                    return {
                        "status": "error",
                        "code": "MODEL_NOT_FOUND",
                        "error": f"Model '{model}' not found on backend '{self.backend_id}'",
                        "details": {
                            "backend_id": self.backend_id,
                            "model": model,
                            "ollama_error": error_data.get("error", "Unknown error")
                        }
                    }
                
                # Handle other HTTP errors
                if response.status_code != 200:
                    logger.error(f"Ollama HTTP error: {response.status_code}")
                    return {
                        "status": "error",
                        "code": "BACKEND_ERROR",
                        "error": f"HTTP {response.status_code} from Ollama"
                    }
                
                # Parse response
                data = response.json()
                
                # Extract token counts (real or null, no estimation)
                prompt_tokens = data.get("prompt_eval_count")
                completion_tokens = data.get("eval_count")
                
                total_tokens = None
                if prompt_tokens is not None and completion_tokens is not None:
                    total_tokens = prompt_tokens + completion_tokens
                
                return {
                    "content": data["response"],
                    "model": data.get("model", model),
                    "tokens": {
                        "prompt": prompt_tokens,
                        "completion": completion_tokens,
                        "total": total_tokens
                    }
                }
        
        except httpx.TimeoutException as e:
            # Force backend unhealthy + re-raise for failover
            logger.error(f"Timeout calling {self.backend_id}: {e}")
            self.health_prober.force_unhealthy(
                backend_id=self.backend_id,
                reason="timeout",
                cooldown_s=30
            )
            raise
        
        except httpx.ConnectError as e:
            # Force backend unhealthy + re-raise for failover
            logger.error(f"Connection error to {self.backend_id}: {e}")
            self.health_prober.force_unhealthy(
                backend_id=self.backend_id,
                reason="connection_error",
                cooldown_s=30
            )
            raise
