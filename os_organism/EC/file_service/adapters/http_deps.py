"""Depends-compatible accessors for app.state components — keeps routers
testable and avoids wildcard app.state access.
"""

from fastapi import Request


def get_operation_router(request: Request):
    """OperationRouter from app.state. HTTP read/write handlers consume
    route_read / route_write instead of reimplementing routing inline
    (symmetric to the MCP adapter).
    """
    return request.app.state.operation_router
