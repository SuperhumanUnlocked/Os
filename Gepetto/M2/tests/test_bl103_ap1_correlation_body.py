# ---
# Header_Standard: "V1.4"
# Title: "BL-103 AP-1 execute body correlation_id — shared UI/server key"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.M2.Tests.Bl103Ap1CorrelationBody"
# FilePath: "Gepetto/M2/tests/test_bl103_ap1_correlation_body.py"
# Layer: "Domain"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   Pins the BL-103 AP-1 contract: /execute accepts a UUIDv4 correlation_id in
#   the request body (str field, no 422), echoes it back unchanged in the
#   response DTO (no re-mint, no reformat), and — when the body id is absent —
#   hard-rejects with 400 CORRELATION_REQUIRED (the or-mint was removed at
#   BL-063 AP-3). Chat (ollama) rail: cheapest harness (no store / no decide_route).
# DocID: "bl103-ap1-test-correlation-body-001"
# Visibility: "Visible"
# ---

"""A body correlation_id is the shared UI/server key, echoed as-is."""

import json
import uuid
from unittest.mock import patch

from fastapi.responses import JSONResponse

from Gepetto.M2 import service
from Gepetto.M2.dtos.ui.execute import ExecuteChatResultDTO
from Gepetto.M2.service import ExecuteRequest, execute


async def _fake_ollama(**kwargs):
    return {"content": "hi", "model": "qwen2.5:32b", "tokens": {}}


async def test_execute_body_correlation_id_echoed_unchanged():
    """A UUIDv4 in the body is accepted (no 422) and echoed back unchanged."""
    service.app.state.s2_base_url = "http://fake-s2:8000"
    sent = str(uuid.uuid4())

    # Field is plain `str` (service.py:248) — a UUIDv4 string is accepted verbatim.
    req = ExecuteRequest(
        message="hi", runtime="ollama", model_id="qwen2.5:32b", correlation_id=sent,
    )
    assert req.correlation_id == sent

    with patch.object(service, "forward_to_s2_ollama", _fake_ollama):
        result = await execute(req)

    assert isinstance(result, ExecuteChatResultDTO)
    assert result.correlation_id == sent  # no re-mint, no reformat


async def test_execute_rejects_when_body_correlation_id_absent():
    """No body id -> 400 CORRELATION_REQUIRED. The or-mint was removed (D6): a
    missing correlation is a hard reject, never a silent server-side mint."""
    service.app.state.s2_base_url = "http://fake-s2:8000"

    req = ExecuteRequest(message="hi", runtime="ollama", model_id="qwen2.5:32b")
    assert req.correlation_id == ""  # default, empty

    with patch.object(service, "forward_to_s2_ollama", _fake_ollama):
        result = await execute(req)

    assert isinstance(result, JSONResponse)
    assert result.status_code == 400
    assert json.loads(result.body)["error"] == "CORRELATION_REQUIRED"
