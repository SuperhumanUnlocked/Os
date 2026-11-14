"""Qualified Device-Spec launch contract for the six tracked profiles.

The Specs and start scripts under test are **generated**: there
are no hand-written copies in the tree any more, so this module builds a release
from the git-tracked Registry baseline and asserts the contract against that.

Two facts shape the fixture:

* the baseline carries only ``seedable-public`` columns, so `port`, `endpoint`,
  `health_url` and `container_name` are **absent** from it — they are
  ``seedable-local`` deployment facts. They are supplied here as an explicit,
  named local convention rather than derived, because deriving a container name
  from a profile id would invent a rule the system does not have.
* `spec_loader.SPECS_DIR` is bound at import, so it is monkeypatched at the
  module object rather than through the environment.
"""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml
from pydantic import ValidationError

from Gepetto.EC.device_agents.app.core import spec_loader
from Gepetto.EC.device_agents.app.core.models import ExecBlock, ResolveRequest
from Gepetto.EC.device_agents.app.core.resolver import resolve
from Gepetto.EC.device_agents.app.core.spec_loader import SpecParseError, _validate_spec
from Gepetto.EC.device_agents.deploy.build import _stage_release

# One import of the PACKAGE: it registers every emitter it ships, so a consumer
# never names a concrete family (residue F152-12).
from Gepetto.EC.registry.generator import generate_client_release
from Gepetto.EC.registry.models import RuntimeInstance

pytestmark = pytest.mark.gepetto_proof("ec_registry.instance_lifecycle_authority.wiring.device_agents")

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT.parent / "registry" / "seeds" / "registry_baseline.json"

CLIENT_ID = "internal_2"

# --- local deployment convention (seedable-local; absent from the baseline) ---
#
# One LLM port per runtime family: a Heavy runtime is mutually exclusive on the
# device, so the members of a family never listen at once.
FAMILY_PORT = {"vllm": 8001, "tensorrt": 8002}

# Container names are a deployment fact, not a derivable one: the quantization
# suffix is dropped inconsistently across profiles, so a rule inferred from the
# ids would be wrong for half of them. Stated, not guessed.
CONTAINER_NAME = {
    "trt-gptoss120b": "trt_gptoss120b",
    "trt-qwen30b-moe-fp4": "trt_qwen30b",
    "vllm-gptoss120b": "vllm_gptoss120b",
    "vllm-llama70b-fp4": "vllm_llama70b",
    "vllm-nemotron-nano30b": "vllm_nemotron_nano30b",
    "vllm-qwen38-27b-nvfp4-nvidia": "vllm_qwen38_27b_nvfp4_nvidia",
}


def _baseline_rows() -> list[dict]:
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    return baseline["tables"]["runtime_instances"]["rows"]


def _apply_local_convention(row: dict) -> dict:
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


# Provenance timestamps are seedable-local too; the generator never reads them,
# so one fixed stamp keeps the release byte-stable across runs.
_STAMP = "2026-01-01T00:00:00+00:00"


def _instances() -> list[RuntimeInstance]:
    fields = set(RuntimeInstance.__dataclass_fields__)
    out = []
    for row in _baseline_rows():
        complete = {
            "last_updated": _STAMP,
            "registered_at": _STAMP,
            **_apply_local_convention(row),
        }
        out.append(RuntimeInstance(**{k: v for k, v in complete.items() if k in fields}))
    return out


ROWS = {row["runtime_profile_id"]: _apply_local_convention(row) for row in _baseline_rows()}
PROFILE_IDS = tuple(sorted(ROWS))


@pytest.fixture(scope="module")
def release(tmp_path_factory):
    """Generate the release once, staged into specs/ + scripts/ as on device."""
    out = tmp_path_factory.mktemp("generated")
    result = generate_client_release(_instances(), out, client_id=CLIENT_ID)
    assert result.ok, [str(r) for r in result.refusals]
    assert len(result.generated_profiles) == 6
    return _stage_release(out, tmp_path_factory.mktemp("staged"))


@pytest.fixture
def specs(release):
    return release[0]


@pytest.fixture
def scripts(release):
    return release[1]


@pytest.fixture(autouse=True)
def _bind_spec_loader(release, monkeypatch):
    """SPECS_DIR is a module constant bound at import, so the environment
    variable cannot redirect it after the fact."""
    monkeypatch.setattr(spec_loader, "SPECS_DIR", release[0])


def load_spec(profile_id):
    return spec_loader.load_spec(profile_id)


def _script(scripts_dir: Path, spec) -> str:
    return (scripts_dir / spec["exec_template"]["script_name"]).read_text(encoding="utf-8")


# =====================================================================
# The generated release is six profiles, and they resolve
# =====================================================================


def test_generated_release_covers_every_tracked_profile(specs, scripts):
    assert len(PROFILE_IDS) == 6
    assert {p.stem for p in specs.glob("*.yaml")} == set(PROFILE_IDS)
    # Every family that emitted a start script also emitted its stop script.
    assert {"vllm_stop.sh", "trt_stop.sh"} <= {p.name for p in scripts.glob("*.sh")}


@pytest.mark.parametrize("profile_id", PROFILE_IDS)
def test_spec_resolves_complete_required_argv(profile_id):
    spec = load_spec(profile_id)
    with patch(
        "Gepetto.EC.device_agents.app.core.resolver.DockerInspector.image_identity",
        return_value=None,
    ):
        result = resolve(ResolveRequest(profile_id=profile_id))

    assert result.validated is True
    assert result.errors == []
    assert spec["overridables"] == ["kv_cache_budget"]
    assert set(spec["defaults"]) == {"kv_cache_budget"}
    assert result.ui_schema.overridables == ["kv_cache_budget"]
    assert set(result.ui_schema.constraints) == {"kv_cache_budget"}
    launch = result.effective_launch
    assert launch is not None
    assert launch.preview.effective["max_context"] == spec["qualified"]["max_context"]
    assert launch.exec.argv_order == [
        "kv_cache_budget",
        "max_context",
        "kv_cache_dtype" if spec["profile"]["runtime"] == "vllm" else "batch_size",
    ]
    assert len(launch.exec.argv) == 3
    assert all(launch.exec.argv)
    assert set(launch.exec.model_dump()) == {
        "abi_version",
        "argv_order",
        "script_name",
        "argv",
    }
    assert "env" not in spec["exec_template"]


def test_exec_contract_and_generated_specs_have_no_environment_transport(specs):
    assert "env" not in ExecBlock.model_fields
    with pytest.raises(ValidationError):
        ExecBlock(argv_order=[], script_name="start.sh", argv=[], env={})
    core = ROOT / "app" / "core"
    resolver_source = (core / "resolver.py").read_text(encoding="utf-8")
    assert 'exec_template.get("env"' not in resolver_source
    assert "HF_TOKEN" not in resolver_source
    for spec_path in sorted(specs.glob("*.yaml")):
        spec = yaml.safe_load(spec_path.read_text(encoding="utf-8"))
        assert "env" not in spec["exec_template"], spec_path.name


def test_resolver_invents_no_script_name_for_an_incomplete_spec():
    """script_name is a qualified Device-Spec fact, never derived or defaulted.

    The retired resolver derived it from an `exec_template.script:` path and
    fell back to a literal stand-in, which would have shipped a launch the
    Router could only reject one hop later.
    """
    source = (ROOT / "app" / "core" / "resolver.py").read_text(encoding="utf-8")
    assert "unknown.sh" not in source
    assert 'exec_template.get("script"' not in source

    spec = deepcopy(load_spec(PROFILE_IDS[0]))
    del spec["exec_template"]["script_name"]
    with pytest.raises(SpecParseError, match="Incomplete exec template"):
        _validate_spec(spec, PROFILE_IDS[0])


def test_spec_loader_rejects_retired_environment_transport():
    spec = deepcopy(load_spec(PROFILE_IDS[0]))
    spec["exec_template"]["env"] = {"HF_TOKEN": "${HF_TOKEN}"}
    with pytest.raises(
        SpecParseError,
        match="Exec template environment transport is not supported",
    ):
        _validate_spec(spec, PROFILE_IDS[0])


RETIRED_KEYS = ("max_context", "kv_cache_dtype", "batch_size", "dtype", "quantization", "parser")


# The refusal is per key and profile-independent: every retired key on one
# profile, and one retired key on every other profile.
@pytest.mark.parametrize(
    "profile_id, retired_key",
    [(PROFILE_IDS[0], key) for key in RETIRED_KEYS]
    + [(profile_id, RETIRED_KEYS[0]) for profile_id in PROFILE_IDS[1:]],
)
def test_every_non_budget_override_is_rejected(profile_id, retired_key):
    result = resolve(
        ResolveRequest(profile_id=profile_id, overrides={retired_key: "synthetic"})
    )
    assert result.validated is False
    assert result.errors[0].code == "UNSUPPORTED_OVERRIDE"
    assert result.errors[0].field == retired_key


# =====================================================================
# Start adapters carry no semantic defaults
# =====================================================================


@pytest.mark.parametrize("profile_id", PROFILE_IDS)
def test_start_adapter_has_no_semantic_argv_defaults(profile_id, scripts):
    spec = load_spec(profile_id)
    script = _script(scripts, spec)
    assert "${1:-" not in script
    assert "${2:-" not in script
    assert "${3:-" not in script
    assert "${1:?kv_cache_budget argv is required}" in script
    assert "${2:?max_context argv is required}" in script
    third = "kv_cache_dtype" if spec["profile"]["runtime"] == "vllm" else "batch_size"
    assert f"${{3:?{third} argv is required}}" in script


@pytest.mark.parametrize("profile_id", PROFILE_IDS)
def test_retained_adapter_facts_conform_to_spec(profile_id, scripts):
    spec = load_spec(profile_id)
    qualified = spec["qualified"]
    profile = spec["profile"]
    script = _script(scripts, spec)
    assert f'CONTAINER_NAME="{qualified["container_name"]}"' in script
    assert f'MODEL="{profile["model"]}"' in script
    assert f'IMAGE="{profile["image"]}"' in script
    assert f"--port {profile['port']}" in script
    if qualified["dtype"] is not None:
        assert f'--dtype "{qualified["dtype"]}"' in script
    if qualified["parser"] is not None and profile["runtime"] == "vllm":
        assert f"--tool-call-parser {qualified['parser']}" in script


@pytest.mark.parametrize("script_name", ["vllm_stop.sh", "trt_stop.sh"])
def test_stop_adapter_requires_registry_container_name(script_name, scripts):
    script = (scripts / script_name).read_text(encoding="utf-8")
    assert "${1:?container_name argv is required}" in script
    assert "${1:-" not in script


# =====================================================================
# Registry rows are the source the generated release came from
# =====================================================================


def test_all_tracked_registry_contexts_conform_to_specs(specs):
    """Canonical columns, not the retired ones.

    `context_ui_max` is what the Router and M² read and what the generator
    projects into `qualified.max_context`; `max_seq_len` has had no semantic
    reader since BL-050 AP-2 and is deliberately not asserted here.
    """
    rows = _baseline_rows()
    assert len(rows) == len(PROFILE_IDS) == 6
    assert {row["runtime_profile_id"] for row in rows} == set(PROFILE_IDS)
    for row in rows:
        spec = yaml.safe_load(
            (specs / f'{row["runtime_profile_id"]}.yaml').read_text(encoding="utf-8")
        )
        assert row["context_ui_max"] == spec["qualified"]["max_context"]
        assert row["model_id"] == spec["profile"]["model"]
        assert row["container_image"] == spec["profile"]["image"]


def test_local_convention_reaches_the_generated_artefacts(specs, scripts):
    """The deployment facts the public baseline cannot carry still have to
    arrive intact, or the release would be launchable only by accident."""
    for profile_id in PROFILE_IDS:
        spec = yaml.safe_load((specs / f"{profile_id}.yaml").read_text(encoding="utf-8"))
        row = ROWS[profile_id]
        assert spec["profile"]["port"] == row["port"] == FAMILY_PORT[row["runtime"]]
        assert spec["qualified"]["container_name"] == row["container_name"]
        assert f"--port {row['port']}" in _script(scripts, spec)
