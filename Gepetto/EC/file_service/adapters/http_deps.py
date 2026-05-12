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

"""
Dependency Injection for HTTP Adapter

Provides Depends-compatible functions to access app.state components.
Keeps routers testable and avoids app.state wildcard access.

Design Decision:
- Each function returns a component from request.app.state
- No caching, no singleton logic - just pure access
- Routers use Depends(get_*) instead of request.app.state.*
"""

from fastapi import Request


def get_access_service(request: Request):
    """
    Get AccessService from app.state.
    
    Usage in endpoints:
        async def my_endpoint(
            svc: AccessService = Depends(get_access_service)
        ):
            decision = svc.check_access(...)
    """
    return request.app.state.access_service


def get_config(request: Request):
    """
    Get config dict from app.state.
    
    Usage in endpoints:
        async def my_endpoint(
            config: dict = Depends(get_config)
        ):
            workspace = config["workspace"]["root"]
    """
    return request.app.state.config


def get_confirmation_hub(request: Request):
    """
    Get ConfirmationHub from app.state.
    
    Usage in endpoints:
        async def my_endpoint(
            hub = Depends(get_confirmation_hub)
        ):
            hub.reload()
            pending = hub.get_pending_requests()
    """
    return request.app.state.access_service.confirmation_hub


def get_audit_logger(request: Request):
    """
    Get AuditLogger from app.state.
    
    Usage in endpoints:
        async def my_endpoint(
            audit = Depends(get_audit_logger)
        ):
            audit.log_with_context(...)
    """
    return request.app.state.access_service.audit_logger
