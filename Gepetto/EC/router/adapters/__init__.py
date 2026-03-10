"""
---
Header_Standard: "V1.4"
Title: "Backend Adapters Module"
DocType: "Code"
CodeType: "Module"
System: "Gepetto"
Component: "Gepetto.Services.Router.Adapters"
FilePath: "Gepetto/services/router/adapters/__init__.py"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Draft"
Summary: >
  Backend-specific adapters for Ollama, OpenAI, Anthropic. Handle
  protocol translation and backend-specific quirks.
DocID: "7890abcdef1234567890a1b2c3d4e5f67"
Visibility: "Visible"
Calls: []
DependsOn: []
---
"""

from .ollama import OllamaAdapter

__all__ = ["OllamaAdapter"]
