"""RuntimeManager admission of the qualified Agent resolve contract."""

from unittest.mock import AsyncMock, MagicMock, patch
from pathlib import Path

import pytest

from Gepetto.EC.router.config.runtimes_schema import (
    CapabilitiesConfig,
    ProfileConfig,
    WarmupConfig,
)
from Gepetto.EC.router.core._agent_helpers import AgentResolveResult
from Gepetto.EC.router.core.runtime_manager import RuntimeManager


def _profile(max_seq_len=32768):
    return ProfileConfig(
        id="vllm-qwen32b-fp4",
        runtime="vllm",
        display="Qwen",
        model_name="nvidia/Qwen3-32B-NVFP4",
        endpoint="http://target:8001",
        health_url="http://target:8001/v1/models",
        container_name="vllm_qwen32b",
        start_script="vllm_qwen32b_start.sh",
        stop_script="vllm_stop.sh",
        max_seq_len=max_seq_len,
        warmup=WarmupConfig(prompt="Hi", max_tokens=8, timeout_sec=30),
        capabilities=CapabilitiesConfig(
            openai_chat=True, openai_models=True, tools=True, json_mode=True
        ),
    )


def _payload(max_context=32768, argv=None):
    return {
        "validated": True,
        "warnings": [],
        "effective_launch": {
            "preview": {
                "profile_id": "vllm-qwen32b-fp4",
                "runtime": "vllm",
                "effective": {
                    "max_context": max_context,
                    "container_name": "vllm_qwen32b",
                },
            },
            "exec": {
                "script_name": "vllm_qwen32b_start.sh",
                "argv": ["0.85", str(max_context), "fp8"] if argv is None else argv,
            },
        },
    }


def _manager():
    return RuntimeManager(config=MagicMock(), agent_url="http://agent")


@pytest.mark.asyncio
async def test_conformant_resolve_is_admitted():
    manager = _manager()
    with patch(
        "Gepetto.EC.router.core.runtime_manager._resolve_via_agent",
        new=AsyncMock(return_value=AgentResolveResult(ok=True, payload=_payload())),
    ):
        result = await manager._resolve_phase(_profile(), {"kv_cache_budget": 0.8})
    assert result["argv"] == ["0.85", "32768", "fp8"]
    assert manager._effective_max_seq_len == 32768


@pytest.mark.asyncio
async def test_registry_spec_context_mismatch_aborts_before_exec():
    manager = _manager()
    with patch(
        "Gepetto.EC.router.core.runtime_manager._resolve_via_agent",
        new=AsyncMock(return_value=AgentResolveResult(ok=True, payload=_payload(16384))),
    ):
        result = await manager._resolve_phase(_profile(), {})
    assert result is manager._ABORT
    assert manager.get_status()["last_error"].startswith("LAUNCH_CONTEXT_MISMATCH:")


@pytest.mark.asyncio
async def test_agent_unavailable_never_returns_legacy_launch():
    manager = _manager()
    with patch(
        "Gepetto.EC.router.core.runtime_manager._resolve_via_agent",
        new=AsyncMock(
            return_value=AgentResolveResult(ok=False, agent_down=True, error="secret")
        ),
    ):
        result = await manager._resolve_phase(_profile(), {})
    assert result is manager._ABORT
    assert manager.get_status()["last_error"] == (
        "AGENT_RESOLVE_UNAVAILABLE: qualified launch could not be resolved"
    )
    assert "secret" not in manager.get_status()["last_error"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload",
    [
        None,
        {"validated": False, "errors": [{"message": "secret"}]},
        {"validated": True},
        _payload(argv=[]),
        _payload(max_context="32768"),
    ],
)
async def test_invalid_or_incomplete_resolve_aborts_named_and_sanitized(payload):
    manager = _manager()
    with patch(
        "Gepetto.EC.router.core.runtime_manager._resolve_via_agent",
        new=AsyncMock(return_value=AgentResolveResult(ok=True, payload=payload)),
    ):
        result = await manager._resolve_phase(_profile(), {})
    assert result is manager._ABORT
    error = manager.get_status()["last_error"]
    assert error.startswith(("AGENT_RESOLVE_INVALID:", "AGENT_RESOLVE_INCOMPLETE:"))
    assert "secret" not in error


def test_runtime_manager_has_no_legacy_empty_argv_launch_source():
    source = (Path(__file__).resolve().parents[1] / "core" / "runtime_manager.py").read_text(
        encoding="utf-8"
    )
    assert "Starting with safe defaults" not in source
    assert "legacy, no argv" not in source
    assert "argv = []" not in source
