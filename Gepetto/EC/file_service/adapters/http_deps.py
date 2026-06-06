# ---
# Header_Standard: "V1.4"
# Title: "HTTP Adapter Dependencies"
# DocType: "Code"
# CodeType: "Service"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.HttpDeps"
# FilePath: "Gepetto/EC/file_service/adapters/http_deps.py"
# Layer: "Presentation"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Dependency injection for FastAPI endpoints.
#   Central access to app.state for testability.
# Version: "1.0.0"
# DocID: "d4e5f6a789012345678901abcdef1234"
# Visibility: "Visible"
# DependsOn:
#   - "pip:fastapi@0.104.1"
# ---

"""Depends-compatible accessors for app.state components — keeps routers
testable and avoids wildcard app.state access.
"""

from fastapi import Request


def get_config(request: Request):
    """Config dict from app.state."""
    return request.app.state.config


def get_operation_router(request: Request):
    """OperationRouter from app.state. HTTP read/write handlers consume
    route_read / route_write instead of reimplementing routing inline
    (symmetric to the MCP adapter).
    """
    return request.app.state.operation_router
