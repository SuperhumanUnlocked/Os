# ---
# Header_Standard: "V1.4"
# Title: "Ollama Client Adapter (sync)"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.WorkerBee.Adapters.Ollama"
# FilePath: "Gepetto/WorkerBee/adapters/ollama_client.py"
# Layer: "Data"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created: "2025-11-09"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Synchronous Ollama client with fallback chain and model tracking."
# Version: "1.0.0"
# DocID: "ollamaclient0000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.WorkerBee.Types"
# DependsOn:
#   - "pip:httpx@0.27+"
#   - "service:Ollama.11434"
# ---
"""
Ollama Client Adapter (Synchronous)

Thin HTTP client for Ollama API with fallback chain support.
Tries primary model first, then fallback models in order.

Features:
- Synchronous calls (no async/await)
- Automatic fallback chain (primary → fallback[0] → fallback[1] → ...)
- Model tracking (last_model_used attribute)
- Timeout from config (ms converted to seconds)

Usage:
    config = OllamaConfig(
        primary="qwen2.5:32b",
        fallback=["llama3.1:8b"],
        timeout_ms=30000,
        temperature=0.7
    )
    client = OllamaClient(config)
    response = client.generate(prompt="test", context=[...])
    print(client.last_model_used)  # Which model succeeded
"""

import logging
from typing import List, Optional

import httpx

from Gepetto.WorkerBee.types import OllamaConfig, SourceSnippet

logger = logging.getLogger(__name__)


class OllamaError(Exception):
    """Base exception for Ollama client errors."""


class AllModelsUnavailable(OllamaError):
    """All models in the chain failed."""


class OllamaClient:
    """
    Synchronous HTTP client for Ollama API with fallback chain.

    Args:
        config: OllamaConfig (primary + fallback + timeout + temperature)
        base_url: Ollama base URL (default http://localhost:11434)
    
    Attributes:
        last_model_used: Name of the model that last succeeded (None if all failed)
    """

    def __init__(
        self,
        config: OllamaConfig,
        base_url: str = "http://localhost:11434"
    ):
        self.config = config
        self.base_url = base_url.rstrip("/")
        self.last_model_used: Optional[str] = None
        self.models: List[str] = [config.primary] + list(config.fallback)
        self._client = httpx.Client(timeout=config.timeout_ms / 1000.0)
        logger.info(f"OllamaClient(sync) with {len(self.models)} models")

    def generate(
        self,
        prompt: str,
        context: List[SourceSnippet],
        mode: str = "rag-lite"
    ) -> str:
        """
        Generate a response using the first available model in the chain.
        
        Args:
            prompt: Full prompt string (already formatted with context)
            context: Source snippets (for logging/debugging)
            mode: Generation mode (rag-lite or strict)
        
        Returns:
            Generated response text
        
        Raises:
            AllModelsUnavailable: If all models in chain failed
        """
        for model in self.models:
            try:
                logger.info(f"Trying Ollama model: {model}")
                
                r = self._client.post(
                    f"{self.base_url}/api/generate",
                    json={
                        "model": model,
                        "prompt": prompt,
                        "stream": False,
                        "options": {"temperature": self.config.temperature},
                    },
                )
                r.raise_for_status()
                data = r.json()

                text = (data.get("response") or "").strip()
                if not text:
                    logger.warning(f"Ollama model {model} returned empty response")
                    continue

                self.last_model_used = model
                logger.info(f"Ollama model succeeded: {model} ({len(text)} chars)")
                return text

            except (httpx.ConnectError, httpx.TimeoutException) as e:
                logger.warning(f"Ollama model {model} unavailable: {e}")
                continue
            
            except httpx.HTTPStatusError as e:
                logger.warning(f"Ollama model {model} HTTP {e.response.status_code}")
                continue
            
            except Exception as e:
                logger.warning(f"Ollama model {model} unexpected error: {e}")
                continue

        # All models failed
        self.last_model_used = None
        tried = ", ".join(self.models)
        logger.error(f"All Ollama models failed: {tried}")
        raise AllModelsUnavailable(f"No Ollama models available. Tried: {tried}")

    def health_check(self) -> bool:
        """
        Check if Ollama API is healthy.
        
        Returns:
            True if Ollama is reachable, False otherwise
        """
        try:
            r = self._client.get(f"{self.base_url}/api/tags", timeout=2.0)
            return r.status_code == 200
        except Exception as e:
            logger.warning(f"Ollama health check failed: {e}")
            return False

    def close(self) -> None:
        """Close the HTTP client connection."""
        try:
            self._client.close()
        except Exception:
            pass
