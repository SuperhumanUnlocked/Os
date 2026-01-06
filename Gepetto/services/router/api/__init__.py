"""
---
Header_Standard: "V1.4"
Title: "Router API Module"
DocType: "Code"
CodeType: "Module"
System: "Gepetto"
Component: "Gepetto.Services.Router.API"
FilePath: "Gepetto/services/router/api/__init__.py"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Draft"
Summary: >
  FastAPI routes and models for Router service. Implements /api/models,
  /api/health, /api/chat endpoints with UI compatibility.
DocID: "90abcdef1234567890a1b2c3d4e5f6789"
Visibility: "Visible"
Calls: []
DependsOn:
  - "pip:fastapi@0.104.1"
---
"""

from .routes import router
from .models import ChatRequest, ChatResponse, ModelsResponse, HealthResponse

__all__ = ["router", "ChatRequest", "ChatResponse", "ModelsResponse", "HealthResponse"]
