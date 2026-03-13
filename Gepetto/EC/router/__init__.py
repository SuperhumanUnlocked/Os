"""
---
Header_Standard: "V1.4"
Title: "Router Service Package"
DocType: "Code"
CodeType: "Module"
System: "Gepetto"
Component: "Gepetto.Services.Router"
FilePath: "Gepetto/services/router/__init__.py"
Layer: "Orchestration"
C4_Level: "Container"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Draft"
Summary: >
  Platform-independent LLM router service. Routes requests to local Ollama 
  engines or external LLM providers. Config-driven, no hardcoded endpoints.
DocID: "a1b2c3d4e5f67890abcdef1234567890"
Visibility: "Visible"
Calls: []
DependsOn:
  - "pip:fastapi@0.104.1"
  - "pip:uvicorn@0.24.0"
  - "pip:pydantic@2.5.0"
---
"""

__version__ = "1.0.0-dev"
__all__ = []
