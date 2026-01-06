"""
---
Header_Standard: "V1.4"
Title: "Ollama Backend Adapter"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.Services.Router.OllamaAdapter"
FilePath: "Gepetto/services/router/adapters/ollama.py"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Draft"
Summary: >
  Ollama-specific adapter. Translates router requests to Ollama API format.
  V1 implements non-streaming only (/api/generate with stream=false).
DocID: "890abcdef1234567890a1b2c3d4e5f678"
Visibility: "Visible"
Calls:
  - "Gepetto.Services.Router.ConfigSchema"
DependsOn:
  - "pip:httpx@0.25.0"
---
"""

import httpx
from typing import Dict, Any
from ..config.schema import BackendConfig, EngineConfig


class OllamaAdapter:
    """
    Ollama backend adapter.
    
    V1 Streaming Scope:
    - Implements non-streaming only (stream=false)
    - Calls Ollama /api/generate endpoint
    - Returns complete response as JSON
    
    V2 will add SSE streaming support.
    """
    
    def __init__(self, backend: BackendConfig, engine: EngineConfig):
        """
        Initialize Ollama adapter.
        
        Args:
            backend: BackendConfig for target Ollama instance
            engine: EngineConfig with model selection
        """
        self.backend = backend
        self.engine = engine
        self._timeout = backend.timeout_sec
    
    async def chat(self, prompt: str, **kwargs) -> Dict[str, Any]:
        """
        Send chat request to Ollama backend (non-streaming).
        
        Args:
            prompt: User prompt
            **kwargs: Additional Ollama parameters (temperature, top_p, etc.)
        
        Returns:
            Response dict with 'response' key containing completion
        
        Raises:
            httpx.TimeoutException: If request exceeds timeout
            httpx.HTTPStatusError: If Ollama returns non-200 status
        """
        # TODO: Implement Ollama /api/generate request
        # TODO: Build request payload with model, prompt, stream=false
        # TODO: Handle timeout (backend.timeout_sec)
        # TODO: Parse response and return standardized format
        raise NotImplementedError("Ollama adapter not yet implemented")
    
    def _build_request_payload(self, prompt: str, **kwargs) -> Dict[str, Any]:
        """
        Build Ollama API request payload.
        
        Args:
            prompt: User prompt
            **kwargs: Additional Ollama parameters
        
        Returns:
            Request payload dict
        """
        # TODO: Build Ollama-compatible request
        # TODO: Set model from engine.model
        # TODO: Set stream=false (v1 constraint)
        # TODO: Merge additional kwargs (temperature, etc.)
        raise NotImplementedError("Request payload builder not yet implemented")
