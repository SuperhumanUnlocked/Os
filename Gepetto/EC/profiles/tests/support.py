# ---
# Header_Standard: "V1.4"
# Title: "Profile Test Support"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.EC.Profiles.Tests"
# FilePath: "Gepetto/EC/profiles/tests/support.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Shared builders for the profile-reconciler suites: fake deploy port, fake binding, a generatable row."
# DocID: "3fb01c2d3e4f567890123456789fa3fb"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry"]
# DependsOn: ["Gepetto.EC.Registry"]
# ---

"""Builders shared by the reconciler suites.

A module rather than a `conftest.py` export: these are values a test
constructs, not fixtures pytest injects, and importing them by name says where
they come from. The one real fixture -- an open `RegistryStore` on `tmp_path`,
bound as the authoritative Registry -- lives in `_fixtures.py`, loaded as a
pytest plugin module. There is no `conftest.py` in this package and there must
not be: the planner classifies any file with that name as global test infra.
"""
from __future__ import annotations

from pathlib import Path

from Gepetto.EC.registry.models import RuntimeInstance

TS = "2026-09-07T00:00:00+00:00"


class _Binding:
    """The three fields the deploy port reads off a binding."""

    def __init__(self, client_id: str) -> None:
        self.client_id = client_id
        self.name = f"target-{client_id}"
        self.target_type = "dgx_spark"


class _DeployResult:
    def __init__(self, status: str, phase: str = "activate", bundle: str = "") -> None:
        self.status = status
        self.phase = phase
        self.profile_bundle_id = bundle
        self.detail = ""


class _FakeDeploy:
    """Records every call and answers with a scripted class per client.

    Recording is the point for the negative assertions: "no remote mutation"
    is only provable by showing the port was never entered, and a fake that
    merely returned a benign value would pass whether or not it was called.
    """

    def __init__(self, answers: dict | None = None, default: str = "ACTIVATED") -> None:
        self.answers = answers or {}
        self.default = default
        self.calls: list[str] = []
        # The release's file names as the port SAW them. The reconciler builds
        # the release in a temporary tree and removes it on the way out, so a
        # test that listed the path after the call would be listing nothing --
        # the contents have to be snapshotted here, inside the call.
        self.release_contents: list[tuple[str, ...]] = []

    def __call__(self, binding, release_dir, *, budget=None):
        self.calls.append(binding.client_id)
        self.release_contents.append(
            tuple(sorted(p.name for p in Path(release_dir).iterdir()))
        )
        status = self.answers.get(binding.client_id, self.default)
        return _DeployResult(status)


def _row(profile_id: str, *, client_id: str, runtime: str = "vllm", **over):
    """A row complete enough for the vLLM emitter to generate from."""
    fields = dict(
        runtime_profile_id=profile_id,
        model_id=f"nvidia/{profile_id}",
        runtime=runtime,
        device="spark",
        last_updated=TS,
        registered_at=TS,
        client_id=client_id,
        container_name=profile_id.replace("-", "_"),
        container_image="nvcr.io/nvidia/vllm:26.07-py3",
        port=8001,
        endpoint="http://127.0.0.1:8001",
        health_url="http://127.0.0.1:8001/v1/models",
        start_script=f"{profile_id.replace('-', '_')}_start.sh",
        stop_script="vllm_stop.sh",
        dtype="bfloat16",
        context_max_technical=32768,
        context_ui_max=32768,
        kv_cache_budget_default=0.90,
        kv_cache_budget_ui_max=0.95,
        kv_cache_budget_max_technical=0.95,
        kv_cache_dtype="fp8",
        kv_cache_dtype_allowed='["auto", "fp8"]',
        # `none` is evidenced absence, not UNRECORDED -- the emitter needs the
        # field decided, and "this profile uses no parser" is a decision.
        tool_parser="none",
        reasoning_parser="none",
        served_model_name=profile_id,
        model_display_name=profile_id,
        worker_status="supported",
    )
    fields.update(over)
    return RuntimeInstance(**fields)


def _external():
    """Stand-in for a genuinely external state root."""
    return True


def _internal():
    return False
