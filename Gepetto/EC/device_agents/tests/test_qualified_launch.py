"""Qualified Device-Spec launch contract for the six shipped profiles."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml
from pydantic import ValidationError

from Gepetto.EC.device_agents.app.core.models import ExecBlock, ResolveRequest
from Gepetto.EC.device_agents.app.core.resolver import resolve
from Gepetto.EC.device_agents.app.core.spec_loader import (
    SpecParseError,
    _validate_spec,
    load_spec,
)


ROOT = Path(__file__).resolve().parents[1]
SPECS = ROOT / "targets" / "dgx_spark" / "specs"
SCRIPTS = ROOT / "targets" / "dgx_spark" / "scripts"
BASELINE = ROOT.parent / "registry" / "seeds" / "registry_baseline.json"
PROFILE_IDS = tuple(path.stem for path in sorted(SPECS.glob("*.yaml")))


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


def test_exec_contract_and_tracked_specs_have_no_environment_transport():
    assert "env" not in ExecBlock.model_fields
    with pytest.raises(ValidationError):
        ExecBlock(argv_order=[], script_name="start.sh", argv=[], env={})
    core = ROOT / "app" / "core"
    assert 'exec_template.get("env"' not in (core / "resolver.py").read_text(
        encoding="utf-8"
    )
    assert "HF_TOKEN" not in (core / "resolver.py").read_text(encoding="utf-8")
    for spec_path in sorted(SPECS.glob("*.yaml")):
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


@pytest.mark.parametrize("profile_id", PROFILE_IDS)
@pytest.mark.parametrize(
    "retired_key",
    ["max_context", "kv_cache_dtype", "batch_size", "dtype", "quantization", "parser"],
)
def test_every_non_budget_override_is_rejected(profile_id, retired_key):
    result = resolve(
        ResolveRequest(profile_id=profile_id, overrides={retired_key: "synthetic"})
    )
    assert result.validated is False
    assert result.errors[0].code == "UNSUPPORTED_OVERRIDE"
    assert result.errors[0].field == retired_key


@pytest.mark.parametrize("profile_id", PROFILE_IDS)
def test_start_adapter_has_no_semantic_argv_defaults(profile_id):
    spec = load_spec(profile_id)
    script = (SCRIPTS / spec["exec_template"]["script_name"]).read_text(
        encoding="utf-8"
    )
    assert "${1:-" not in script
    assert "${2:-" not in script
    assert "${3:-" not in script
    assert "${1:?kv_cache_budget argv is required}" in script
    assert "${2:?qualified max_context argv is required}" in script
    third = "kv_cache_dtype" if spec["profile"]["runtime"] == "vllm" else "batch_size"
    assert f"${{3:?qualified {third} argv is required}}" in script


@pytest.mark.parametrize("profile_id", PROFILE_IDS)
def test_retained_adapter_facts_conform_to_spec(profile_id):
    spec = load_spec(profile_id)
    qualified = spec["qualified"]
    profile = spec["profile"]
    script = (SCRIPTS / spec["exec_template"]["script_name"]).read_text(
        encoding="utf-8"
    )
    assert f'CONTAINER_NAME="{qualified["container_name"]}"' in script
    assert f'MODEL="{profile["model"]}"' in script
    assert f'IMAGE="{profile["image"]}"' in script
    assert f'PORT={profile["port"]}' in script
    if qualified["dtype"] is not None:
        assert f'DTYPE="{qualified["dtype"]}"' in script
    if qualified["parser"] is not None:
        assert f'--tool-call-parser {qualified["parser"]}' in script
    if profile["runtime"] == "vllm" and qualified["quantization"] is not None:
        assert f'--quantization {qualified["quantization"]}' in script


def test_all_tracked_registry_contexts_conform_to_specs():
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    rows = baseline["tables"]["runtime_instances"]["rows"]
    assert len(rows) == len(PROFILE_IDS) == 6
    assert {row["runtime_profile_id"] for row in rows} == set(PROFILE_IDS)
    for row in rows:
        spec = yaml.safe_load(
            (SPECS / f'{row["runtime_profile_id"]}.yaml').read_text(encoding="utf-8")
        )
        assert row["max_seq_len"] == spec["qualified"]["max_context"]
        assert row["model_id"] == spec["profile"]["model"]
        assert row["container_image"] == spec["profile"]["image"]


@pytest.mark.parametrize("script_name", ["vllm_stop.sh", "trt_stop.sh"])
def test_stop_adapter_requires_registry_container_name(script_name):
    script = (SCRIPTS / script_name).read_text(encoding="utf-8")
    assert "${1:?container_name argv is required}" in script
    assert "${1:-" not in script
