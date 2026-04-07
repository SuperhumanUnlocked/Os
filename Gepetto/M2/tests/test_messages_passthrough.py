# ---
# Header_Standard: "V1.4"
# Title: "AP-11 Messages Passthrough Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.M2.Tests.MessagesPassthrough"
# FilePath: "Gepetto/M2/tests/test_messages_passthrough.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   AP-11: Tests for conversation history (messages) passthrough.
#   Verifies messages reach S2 forward functions but NOT S5.
# DocID: "m2-test-messages-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Flow.ExecutionRouter"
# DependsOn:
#   - "pip:pytest@8.0.0"
#   - "pip:httpx@0.25.0"
# ---

"""
AP-11: Messages Passthrough Tests.

1. forward_to_s2 with messages -> payload uses provided history
2. forward_to_s2_ollama with messages -> payload uses provided history
3. forward_to_s5 never receives messages (Worker-Isolation)
"""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import httpx

from Gepetto.M2.flow.execution_router import (
    forward_to_s2,
    forward_to_s2_ollama,
)


SAMPLE_HISTORY = [
    {"role": "user", "content": "Hello"},
    {"role": "assistant", "content": "Hi there!"},
    {"role": "user", "content": "What is 2+2?"},
]


# =============================================================================
# forward_to_s2: messages passthrough
# =============================================================================


def test_forward_to_s2_uses_provided_messages():
    """forward_to_s2 with messages -> payload uses full history, not single-turn."""
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"content": "4", "model": "test"}

    mock_client = AsyncMock()
    mock_client.post.return_value = mock_resp

    with patch("Gepetto.M2.flow.execution_router.httpx.AsyncClient") as MockAC:
        MockAC.return_value.__aenter__.return_value = mock_client
        asyncio.run(forward_to_s2(
            "http://localhost:8000", "What is 2+2?", "vllm-test", "corr-100",
            messages=SAMPLE_HISTORY,
        ))

    payload = mock_client.post.call_args.kwargs.get("json")
    assert payload["messages"] == SAMPLE_HISTORY
    assert len(payload["messages"]) == 3


# =============================================================================
# forward_to_s2_ollama: messages passthrough
# =============================================================================


def test_forward_to_s2_ollama_uses_provided_messages():
    """forward_to_s2_ollama with messages -> payload uses full history."""
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"content": "4", "model": "qwen2.5:32b", "tokens": {}}

    mock_client = AsyncMock()
    mock_client.post.return_value = mock_resp

    with patch("Gepetto.M2.flow.execution_router.httpx.AsyncClient") as MockAC:
        MockAC.return_value.__aenter__.return_value = mock_client
        asyncio.run(forward_to_s2_ollama(
            "http://localhost:8000", "What is 2+2?", "qwen2.5:32b", "corr-101",
            messages=SAMPLE_HISTORY,
        ))

    payload = mock_client.post.call_args.kwargs.get("json")
    assert payload["messages"] == SAMPLE_HISTORY
    assert payload["model"] == "qwen2.5:32b"


# =============================================================================
# Worker-Isolation: S5 never gets messages
# =============================================================================


def test_forward_to_s5_has_no_messages_parameter():
    """forward_to_s5 signature has no messages param (Worker-Isolation)."""
    from Gepetto.M2.flow.execution_router import forward_to_s5
    import inspect

    sig = inspect.signature(forward_to_s5)
    param_names = list(sig.parameters.keys())
    assert "messages" not in param_names, (
        "forward_to_s5 must NOT accept 'messages' (Worker-Isolation)"
    )
