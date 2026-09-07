# ---
# Header_Standard: "V1.4"
# Title: "Device Agent Test Fixtures"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.DeviceAgents.Tests"
# FilePath: "Gepetto/EC/device_agents/tests/_release_fixture.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Shared helper for the deploy tests: writes a synthetic generated-release
#   directory in the flat shape the Registry generator emits, which is now the
#   only build input for both bundle kinds. Deliberately NOT a conftest.py --
#   the planner treats that name as GLOBAL test infra (planner.py:192), which
#   would escalate every future deploy change to a global elevated gate.
# DocID: "da-tests-release-fixture-001"
# Visibility: "Visible"
# Calls: []
# DependsOn:
#   - "pip:pytest"
# ---

"""Shared deploy-test release helper.

The build no longer reads ``targets/<type>/{specs,scripts}``; it reads a
generated release. These helpers write one by hand rather than invoking the
Registry generator, so the deploy tests stay independent of the dev database
and of every emitter's current output — a build test must fail when the *build*
changes, not when a start-script template gains a line.

Shape mirrors the real generator: FLAT, with ``<id>.yaml`` specs,
``<container>_start.sh`` scripts, family ``<family>_stop.sh`` scripts, and
``<container>.llmargs.yaml`` configs for TensorRT only.
"""
from __future__ import annotations

from pathlib import Path

CLIENT_ID = "internal_2"


def _spec(profile_id: str, runtime: str, container: str) -> str:
    """Minimal spec carrying exactly what the build reads: profile.id and
    exec_template.script_name. Not a resolver-valid Spec — the build never
    resolves one, and pretending otherwise would couple these tests to the
    Agent's launch contract."""
    return (
        "profile:\n"
        f"  id: {profile_id}\n"
        f"  runtime: {runtime}\n"
        "exec_template:\n"
        f"  script_name: {container}_start.sh\n"
    )


def write_release(root: Path, *, profiles=None) -> Path:
    """Write a flat generated release into ``root``. Returns ``root``.

    ``profiles`` is a list of ``(profile_id, runtime, container)``; the default
    covers both families and therefore both branches of the config-entry rule.
    """
    if profiles is None:
        profiles = [
            ("trt-alpha", "tensorrt", "trt_alpha"),
            ("vllm-beta", "vllm", "vllm_beta"),
        ]
    root.mkdir(parents=True, exist_ok=True)
    families = set()
    for profile_id, runtime, container in profiles:
        (root / f"{profile_id}.yaml").write_text(
            _spec(profile_id, runtime, container), encoding="utf-8", newline="\n"
        )
        (root / f"{container}_start.sh").write_text(
            f"#!/usr/bin/env bash\necho start {container}\n",
            encoding="utf-8", newline="\n",
        )
        family = container.split("_")[0]
        families.add(family)
        if family == "trt":
            # TensorRT alone carries a derived LlmArgs config beside its script.
            (root / f"{container}.llmargs.yaml").write_text(
                "backend: pytorch\n", encoding="utf-8", newline="\n"
            )
    for family in sorted(families):
        (root / f"{family}_stop.sh").write_text(
            f"#!/usr/bin/env bash\necho stop {family}\n",
            encoding="utf-8", newline="\n",
        )
    return root
