"""The exact AP-X-2 start failure, through the productive resolve contract.

A cached pre-AP-6 panel kept sending the retired `max_context` override
alongside `kv_cache_budget`. The Agent refused it (HTTP 200, validated=false),
so every start failed before `_start_phase` — while the no-override request the
current UI actually emits resolves cleanly. Both halves are pinned here.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

from Gepetto.EC.device_agents.app.core.models import ResolveRequest
from Gepetto.EC.device_agents.app.core.resolver import resolve
from Gepetto.EC.device_agents.app.core.spec_loader import load_spec


@pytest.fixture(autouse=True)
def _generated_specs(tmp_path_factory, monkeypatch):
    """Specs are generated since BL-050 AP-4; there are none in the tree to read."""
    from ._release_fixture import bind_generated_specs

    return bind_generated_specs(tmp_path_factory, monkeypatch)

# The literal payload the browser sent, recovered from the deployed Agent's own
# request log for the three failed 2026-09-01 09:18–09:20 attempts.
STALE_CLIENT_OVERRIDES = {"kv_cache_budget": 0.9, "max_context": 32768}

VLLM_PROFILES = ("vllm-nemotron-nano30b", "vllm-qwen32b-fp4")


@pytest.fixture(autouse=True)
def _no_docker():
    """Image identity is a device fact; the contract under test is not."""
    with patch(
        "Gepetto.EC.device_agents.app.core.resolver.DockerInspector.image_identity",
        return_value=None,
    ):
        yield


@pytest.mark.parametrize("profile_id", VLLM_PROFILES)
def test_no_override_start_resolves(profile_id):
    """What the current UI emits must validate — this is the productive path."""
    result = resolve(ResolveRequest(profile_id=profile_id, overrides={}))

    assert result.validated is True, [(e.code, e.field) for e in result.errors]
    assert result.errors == []
    launch = result.effective_launch
    assert launch is not None
    assert len(launch.exec.argv) == 3 and all(launch.exec.argv)


def test_stale_client_payload_is_refused_by_name():
    """The retired key must be refused, and the refusal must name it.

    Not merely "invalid": the operator can only act on the field name.
    """
    result = resolve(ResolveRequest(
        profile_id="vllm-nemotron-nano30b", overrides=STALE_CLIENT_OVERRIDES,
    ))

    assert result.validated is False
    assert result.effective_launch is None
    assert [(e.code, e.field) for e in result.errors] == [
        ("UNSUPPORTED_OVERRIDE", "max_context"),
    ]


@pytest.mark.parametrize("profile_id", VLLM_PROFILES)
def test_registry_context_conforms_to_resolved_spec_context(profile_id):
    """Registry max_seq_len == resolved max_context, or the Router aborts the
    launch on a conformance mismatch it cannot safely resolve."""
    import json
    from pathlib import Path

    baseline = json.loads(
        (Path(__file__).resolve().parents[2] / "registry" / "seeds"
         / "registry_baseline.json").read_text(encoding="utf-8")
    )
    row = next(
        r for r in baseline["tables"]["runtime_instances"]["rows"]
        if r["runtime_profile_id"] == profile_id
    )
    result = resolve(ResolveRequest(profile_id=profile_id, overrides={}))

    # context_ui_max, not the retired max_seq_len: it is the column the Router,
    # M2 and the generator all read since BL-050 AP-2.
    assert result.effective_launch.preview.effective["max_context"] == row["context_ui_max"]
    assert load_spec(profile_id)["qualified"]["max_context"] == row["context_ui_max"]


@pytest.mark.parametrize("profile_id", VLLM_PROFILES)
def test_only_kv_cache_budget_is_an_admitted_operator_override(profile_id):
    spec = load_spec(profile_id)

    assert spec["overridables"] == ["kv_cache_budget"]
    result = resolve(ResolveRequest(profile_id=profile_id, overrides={}))
    assert result.ui_schema.overridables == ["kv_cache_budget"]
