"""HTTP router for /ops/observer/* -- the two governed Observer actions,
the only realization of the ``observer_control`` cluster.

Each route: the operator check first (``extract_and_validate_ops_client``:
identity, binding, ``governance_authorized``), then the JSON body as the
payload to ``route_capability`` (capability gate precheck with the MK grant,
the executor's ``prepare``, ``authorize``, ``execute``), run in a worker thread
so the executor's bounded waits never stall the event loop. The answer is
``ObserverActionResponse``; its ``status`` decides, not the HTTP code alone.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from os_organism.EC.file_service import observer_control_executor as oc
from os_organism.EC.file_service.adapters.http_common import (
    extract_and_validate_ops_client,
)
from os_organism.EC.file_service.adapters.http_endpoints_fileops import HTTP_CHANNEL
from os_organism.EC.file_service.dtos.ui.observer import ObserverActionResponse

router = APIRouter(prefix="/ops/observer")

#: The longest request body read (bytes); the payload has at most four short fields.
MAX_BODY = 4096


@router.post("/request-scan", response_model=ObserverActionResponse)
async def request_scan(request: Request):
    return await _act(request, oc.REQUEST_SCAN)


@router.post("/configure-schedule", response_model=ObserverActionResponse)
async def configure_schedule(request: Request):
    return await _act(request, oc.CONFIGURE_SCHEDULE)


async def _act(request: Request, action: str) -> JSONResponse:
    client_id, error = extract_and_validate_ops_client(request)
    if error is not None:
        return error
    raw = await request.body()
    payload: Any = None
    if len(raw) <= MAX_BODY:
        try:
            payload = json.loads(raw.decode("utf-8")) if raw else None
        except (UnicodeDecodeError, ValueError):
            payload = None
    if not isinstance(payload, dict):
        return _answer(
            200,
            status="refused",
            failure=oc.OBSERVER_REQUEST_INVALID.name,
            detail=f"the body must be one JSON object of at most {MAX_BODY} bytes",
        )
    router_ = request.app.state.operation_router
    routed = await asyncio.to_thread(
        router_.route_capability, client_id, action, payload, HTTP_CHANNEL
    )
    return _render(routed, action, payload)


def _render(routed: Any, action: str, payload: dict) -> JSONResponse:
    if routed.outcome == "success":
        body = routed.payload
        return _answer(
            200,
            status="success",
            outcome=body.get("outcome"),
            targets=body.get("targets") or [],
            instance=body.get("instance"),
            start_id=body.get("start_id"),
            action_id=body.get("action_id"),
        )
    if routed.outcome == "denied":
        if routed.reason == oc.OBSERVER_REQUEST_INVALID.name:
            # The executor's prepare refused the payload; nothing was sent.
            _, why = oc.validate(action, payload)
            return _answer(
                200, status="refused", failure=oc.OBSERVER_REQUEST_INVALID.name, detail=why
            )
        return _answer(403, status="denied", reason=routed.reason)
    result = routed.result
    failure = getattr(result, "failure", None)
    if failure is not None and failure.name in oc.FAILURES:
        carried = routed.payload
        return _answer(
            200,
            status="refused",
            failure=failure.name,
            reason=carried.get("reason"),
            detail=carried.get("detail"),
        )
    # unsupported_action: the grant's mode is not ``auto`` (the generic route
    # runs auto only) -- a governance setting the operator can change, not a
    # server fault; s1_unavailable: S1 could not decide.
    status_code = {"unsupported_action": 409, "s1_unavailable": 503}.get(
        routed.failure_class, 500
    )
    return _answer(status_code, status="error", failure_class=routed.failure_class)


def _answer(status_code: int, **fields: Any) -> JSONResponse:
    body = ObserverActionResponse(**fields).model_dump()
    return JSONResponse(status_code=status_code, content=body)
