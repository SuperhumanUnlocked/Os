"""RuntimeManager admission of the qualified Agent resolve contract."""

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from Gepetto.EC.router.config.runtimes_schema import (
    ProfileConfig,
    WarmupConfig,
)
from Gepetto.EC.router.core._agent_helpers import AgentResolveResult
from Gepetto.EC.router.core.runtime_manager import RuntimeManager

#: Where an unseeded `RegistryStore()` lands in a worktree without a state root.
_LANE_DATA = Path(__file__).resolve().parents[4] / "Gepetto" / "var" / "data"


def _files_under(root: Path) -> set[Path]:
    return {p for p in root.rglob("*") if p.is_file()} if root.is_dir() else set()


@pytest.fixture(autouse=True)
def _no_ambient_registry(tmp_path, monkeypatch):
    """No case here may open the ambient Registry (WO-X-4).

    The manager is built without a `registry_store`, so its status and phase
    paths fall back to `RegistryStore()`, which creates `registry_db_path()`:
    `Gepetto/var/data/registry` in a clean worktree (T3 bracket drift, run
    9737a83e) and the productive registry where the lane's config names a state
    root. Redirected to this test's own file; the guard proves nothing else
    lands in the lane's data directory.
    """
    monkeypatch.setattr(
        "Gepetto.EC.registry.store._DEFAULT_DB_PATH", tmp_path / "registry.db"
    )
    before = _files_under(_LANE_DATA)
    yield
    assert _files_under(_LANE_DATA) == before, "a file appeared under Gepetto/var/data"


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
        worker_capable=True,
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
async def test_agent_spec_missing_aborts_with_its_own_code():
    """F157-06: the device holding no Spec is named as such, not as a rejection."""
    manager = _manager()
    with patch(
        "Gepetto.EC.router.core.runtime_manager._resolve_via_agent",
        new=AsyncMock(return_value=AgentResolveResult(
            ok=False, spec_missing=True, error="secret",
        )),
    ):
        result = await manager._resolve_phase(_profile(), {})
    assert result is manager._ABORT
    assert manager.get_status()["last_error"] == (
        "AGENT_RESOLVE_SPEC_NOT_FOUND: device holds no Spec for this profile"
    )


@pytest.mark.asyncio
async def test_other_agent_errors_still_abort_as_rejected():
    manager = _manager()
    with patch(
        "Gepetto.EC.router.core.runtime_manager._resolve_via_agent",
        new=AsyncMock(return_value=AgentResolveResult(ok=False, error="Agent error: HTTP 500")),
    ):
        result = await manager._resolve_phase(_profile(), {})
    assert result is manager._ABORT
    assert manager.get_status()["last_error"] == (
        "AGENT_RESOLVE_FAILED: qualified launch was rejected"
    )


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


# ---------------------------------------------------------------------------
# The refusal the operator actually reads
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_agent_refusal_names_the_rejected_field():
    """A refused launch must carry the Agent's own code and field.

    The real AP-X-2 failure: a cached panel sent the retired `max_context`
    override, the Agent answered UNSUPPORTED_OVERRIDE(max_context), and the
    Router reported only "qualified launch did not validate" — so the same
    rejected request was retried three times.
    """
    payload = {
        "validated": False,
        "errors": [{
            "code": "UNSUPPORTED_OVERRIDE",
            "field": "max_context",
            "message": "Parameter 'max_context' is not overridable. Allowed: ['kv_cache_budget']",
        }],
    }
    manager = _manager()
    with patch(
        "Gepetto.EC.router.core.runtime_manager._resolve_via_agent",
        new=AsyncMock(return_value=AgentResolveResult(ok=True, payload=payload)),
    ):
        result = await manager._resolve_phase(_profile(), {"max_context": 32768})

    assert result is manager._ABORT
    error = manager.get_status()["last_error"]
    assert error.startswith("AGENT_RESOLVE_INVALID:")
    assert "UNSUPPORTED_OVERRIDE" in error
    assert "max_context" in error
    # The Agent's message may quote submitted values; it stays out.
    assert "is not overridable" not in error


@pytest.mark.asyncio
async def test_refusal_without_codes_stays_generic_and_sanitized():
    """A payload carrying only free text adds nothing and leaks nothing."""
    manager = _manager()
    with patch(
        "Gepetto.EC.router.core.runtime_manager._resolve_via_agent",
        new=AsyncMock(return_value=AgentResolveResult(
            ok=True, payload={"validated": False, "errors": [{"message": "secret"}]},
        )),
    ):
        await manager._resolve_phase(_profile(), {})

    error = manager.get_status()["last_error"]
    assert error == "AGENT_RESOLVE_INVALID: qualified launch did not validate"
    assert "secret" not in error
