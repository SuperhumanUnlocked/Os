"""Tests marked `tier_b` protect shape/format only; T1/T2 plans deselect them, so they
run only at T3 or in a manual run."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from os_organism.M2.flow.execution_router import (
    forward_to_s2,
    forward_to_s2_ollama,
)

pytestmark = [
    pytest.mark.tier_b,
    pytest.mark.os_organism_proof("m2.s2_forwarding.oracle"),
]

SAMPLE_HISTORY = [
    {"role": "user", "content": "Hello"},
    {"role": "assistant", "content": "Hi there!"},
    {"role": "user", "content": "What is 2+2?"},
]


# forward_to_s2: messages passthrough


def test_forward_to_s2_uses_provided_messages():
    """forward_to_s2 with messages -> payload uses full history, not single-turn."""
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"content": "4", "model": "test"}

    mock_client = AsyncMock()
    mock_client.post.return_value = mock_resp

    with patch("os_organism.M2.flow.execution_router.httpx2.AsyncClient") as MockAC:
        MockAC.return_value.__aenter__.return_value = mock_client
        asyncio.run(forward_to_s2(
            "http://localhost:8000", "What is 2+2?", "corr-100",
            messages=SAMPLE_HISTORY,
        ))

    payload = mock_client.post.call_args.kwargs.get("json")
    assert payload["messages"] == SAMPLE_HISTORY
    assert len(payload["messages"]) == 3


def _s2_payload(**kwargs):
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"content": "4", "model": "test"}
    mock_client = AsyncMock()
    mock_client.post.return_value = mock_resp
    with patch("os_organism.M2.flow.execution_router.httpx2.AsyncClient") as MockAC:
        MockAC.return_value.__aenter__.return_value = mock_client
        asyncio.run(forward_to_s2("http://localhost:8000", "hi", "corr-101", **kwargs))
    return mock_client.post.call_args.kwargs.get("json")


def test_forward_to_s2_omits_an_unstated_max_tokens():
    """BL-157 AP-4-pre: no hardcoded 2048 here. Omitted, S2 resolves the
    profile's `default_max_tokens` (the E-2 rule temperature already follows)."""
    assert "max_tokens" not in _s2_payload()
    assert "max_tokens" not in _s2_payload(max_tokens=None)


def test_forward_to_s2_passes_an_explicit_max_tokens():
    assert _s2_payload(max_tokens=16384)["max_tokens"] == 16384


# forward_to_s2_ollama: messages passthrough


def test_forward_to_s2_ollama_uses_provided_messages():
    """forward_to_s2_ollama with messages -> payload uses full history."""
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"content": "4", "model": "qwen2.5:32b", "tokens": {}}

    mock_client = AsyncMock()
    mock_client.post.return_value = mock_resp

    with patch("os_organism.M2.flow.execution_router.httpx2.AsyncClient") as MockAC:
        MockAC.return_value.__aenter__.return_value = mock_client
        asyncio.run(forward_to_s2_ollama(
            "http://localhost:8000", "What is 2+2?", "qwen2.5:32b", "corr-101",
            messages=SAMPLE_HISTORY,
        ))

    payload = mock_client.post.call_args.kwargs.get("json")
    assert payload["messages"] == SAMPLE_HISTORY
    assert payload["model"] == "qwen2.5:32b"


# Worker-Isolation: S5 never gets messages


def test_forward_to_s5_has_no_messages_parameter():
    """forward_to_s5 signature has no messages param (Worker-Isolation)."""
    import inspect

    from os_organism.M2.flow.execution_router import forward_to_s5

    sig = inspect.signature(forward_to_s5)
    param_names = list(sig.parameters.keys())
    assert "messages" not in param_names, (
        "forward_to_s5 must NOT accept 'messages' (Worker-Isolation)"
    )
