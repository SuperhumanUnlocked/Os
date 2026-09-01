"""Static guards for the AP-6 RuntimeLaunch transport boundary."""

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[4]
UI = ROOT / "Gepetto" / "EC" / "ui"


def _read(relative: str) -> str:
    return (UI / relative).read_text(encoding="utf-8")


def test_runtime_specs_expose_exactly_one_heavy_parameter():
    specs = json.loads(_read("config/runtime_specs.v0.json"))
    for runtime in specs["runtimes"]:
        if runtime["id"] in {"vllm", "tensorrt"}:
            params = [p["id"] for group in runtime["groups"] for p in group["params"]]
            assert params == ["kv_cache_budget"]
            assert [p["type"] for group in runtime["groups"] for p in group["params"]] == ["select"]
    encoded = json.dumps(specs)
    for retired in ("runtime_templates", "max_context", "kv_cache_dtype", "worker_context"):
        assert retired not in encoded


def test_start_and_preview_transport_only_canonical_override():
    overrides = _read("js/panels/runtime-launch-overrides.js")
    panel = _read("js/panels/runtime-launch-panel.js")
    assert "const CANONICAL_OVERRIDE_KEYS = ['kv_cache_budget'];" in overrides
    assert "const overrides = this.getApiOverrides(slot, runtimeId);" in panel
    for retired in ("executeProfilePut", "updateProfile(", "safe-default", "Safe defaults"):
        assert retired not in overrides + panel


def test_retired_effective_launch_presentation_is_absent():
    renderer = _read("js/panels/runtime-launch-renderer.js")
    overrides = _read("js/panels/runtime-launch-overrides.js")
    panel = _read("js/panels/runtime-launch-panel.js")
    css = _read("css/runtime-launch.css")
    operator_surface = (renderer + overrides + panel).lower()
    for spelling in ("effective-launch", "effective_launch", "effective launch"):
        assert spelling not in operator_surface
    assert "effective-launch" not in css.lower()


def test_kv_control_is_a_selector_not_numeric_input():
    renderer = _read("js/panels/runtime-launch-renderer.js")
    assert '<select id="${inputId}"' in renderer
    assert 'type="number"' not in renderer


def test_runtime_client_has_no_profile_update_transport():
    client = _read("js/services/runtime-client.js")
    assert "updateProfile" not in client
    assert "method: 'PUT'" not in client
