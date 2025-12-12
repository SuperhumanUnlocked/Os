# ---
# Header_Standard: "V1.4"
# Title: "Access Service Adapters Package"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.Services.Access"
# FilePath: "Gepetto/services/access/adapters/__init__.py"
# Layer: "Presentation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Package initialization for Access Service adapters (MCP, HTTP)"
# Version: "0.1.0"
# DocID: "c3d4e5f6a7b8990123456789012345cd"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""
Access Service Adapters Package

Contains transport-specific adapters:
- MCP Adapter: For external LLM clients (Claude, ChatGPT)
- HTTP Adapter: For Spark LLMs and local services (ACCESS-4)
"""

__all__ = ["mcp_adapter"]
