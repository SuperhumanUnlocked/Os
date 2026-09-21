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

``baseline_release`` is the other half: a REAL release generated from the
git-tracked Registry baseline, for the tests that need Specs the resolver can
actually resolve. Since BL-050 AP-4 there are no hand-written Specs in the tree,
so every such test builds one instead of reading one.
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


# =====================================================================
# A real release, generated from the git-tracked Registry baseline
# =====================================================================
#
# The baseline carries only ``seedable-public`` columns, so `port`, `endpoint`,
# `health_url`, `container_name` and the two lifecycle-script columns are
# ABSENT from it -- they are ``seedable-local`` deployment facts. They are
# stated here as an explicit local convention rather than derived: a container
# name inferred from a profile id would be wrong for half the rows, because the
# quantization suffix is dropped inconsistently.
#
# The scripts DO follow the container name, because the emitter derives them
# from it and refuses a row that says otherwise (BL-152 F152-14). They are
# spelled out here rather than imported from the emitter on purpose: this
# fixture states what a machine-local operator would have written, and the
# release it generates is then checked against the emitter's own answer.

_REGISTRY = Path(__file__).resolve().parents[2] / "registry"
BASELINE = _REGISTRY / "seeds" / "registry_baseline.json"

# One LLM port per runtime family: a Heavy runtime is mutually exclusive on the
# device, so members of a family never listen at once.
FAMILY_PORT = {"vllm": 8001, "tensorrt": 8002}

CONTAINER_NAME = {
    "trt-gptoss120b": "trt_gptoss120b",
    "trt-qwen30b-moe-fp4": "trt_qwen30b",
    "vllm-gptoss120b": "vllm_gptoss120b",
    "vllm-llama70b-fp4": "vllm_llama70b",
    "vllm-nemotron-nano30b": "vllm_nemotron_nano30b",
    "vllm-qwen32b-fp4": "vllm_qwen32b",
}

# The generator never reads provenance timestamps; one fixed stamp keeps a
# generated release byte-stable across runs.
_STAMP = "2026-01-01T00:00:00+00:00"


def baseline_rows() -> list[dict]:
    import json

    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    return baseline["tables"]["runtime_instances"]["rows"]


def apply_local_convention(row: dict) -> dict:
    """Complete a public baseline row with the machine-local deployment facts."""
    port = FAMILY_PORT[row["runtime"]]
    endpoint = f"http://127.0.0.1:{port}"
    return {
        **row,
        "port": port,
        "endpoint": endpoint,
        "health_url": f"{endpoint}/v1/models",
        "container_name": CONTAINER_NAME[row["runtime_profile_id"]],
        "start_script": f'{CONTAINER_NAME[row["runtime_profile_id"]]}_start.sh',
        "stop_script": "vllm_stop.sh" if row["runtime"] == "vllm" else "trt_stop.sh",
    }


def baseline_instances():
    from Gepetto.EC.registry.models import RuntimeInstance

    fields = set(RuntimeInstance.__dataclass_fields__)
    out = []
    for row in baseline_rows():
        complete = {
            "last_updated": _STAMP,
            "registered_at": _STAMP,
            **apply_local_convention(row),
        }
        out.append(RuntimeInstance(**{k: v for k, v in complete.items() if k in fields}))
    return out


def generate_baseline_release(dest: Path, staged: Path):
    """Generate the six tracked profiles and stage them as specs/ + scripts/."""
    # One import of the PACKAGE, which owns emitter registration since
    # BL-152 AP-4 (F152-09/F152-12). Naming the concrete emitters here was a
    # second place that had to remember a third family exists.
    from Gepetto.EC.device_agents.deploy.build import _stage_release
    from Gepetto.EC.registry.generator import generate_client_release

    result = generate_client_release(baseline_instances(), dest, client_id=CLIENT_ID)
    assert result.ok, [str(r) for r in result.refusals]
    return _stage_release(dest, staged)


def bind_generated_specs(tmp_path_factory, monkeypatch):
    """Point spec_loader at a freshly generated release. Returns (specs, scripts).

    SPECS_DIR is a module constant bound at import, so the environment variable
    cannot redirect it after the fact -- the module attribute is patched instead.
    """
    from Gepetto.EC.device_agents.app.core import spec_loader

    specs, scripts = generate_baseline_release(
        tmp_path_factory.mktemp("generated"), tmp_path_factory.mktemp("staged"),
    )
    monkeypatch.setattr(spec_loader, "SPECS_DIR", specs)
    return specs, scripts
