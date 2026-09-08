"""Effective-parameter reconstruction for failure classification.

The Capability Store can only stop re-offering a value it knows crashed if the
failure entry actually carries that value. When no run manifest survives the
failure, the argv the launch ran with is the only remaining evidence, and naming
its positions is the Device Spec's job (F139-05).
"""

from __future__ import annotations

import json

import pytest

from Gepetto.EC.device_agents.app.api import failure as failure_module
from Gepetto.EC.device_agents.app.api.failure import (
    _build_effective_params_from_argv,
    _load_run_manifest,
)
from Gepetto.EC.device_agents.app.core.spec_loader import (
    argv_placeholder_order,
    argv_placeholder_positions,
    load_spec,
    placeholder_key,
)


@pytest.fixture(autouse=True)
def _generated_specs(tmp_path_factory, monkeypatch):
    """Specs are generated since BL-050 AP-4; there are none in the tree to read."""
    from ._release_fixture import bind_generated_specs

    return bind_generated_specs(tmp_path_factory, monkeypatch)

SHIPPED_PROFILES = ("vllm-qwen32b-fp4", "trt-gptoss120b")


class TestArgvProjection:
    """The one reading of exec_template.argv that both consumers share."""

    def test_placeholder_key_distinguishes_template_from_literal(self):
        assert placeholder_key("{kv_cache_budget}") == "kv_cache_budget"
        assert placeholder_key("--trust-remote-code") is None
        assert placeholder_key("{not a key}") is None
        assert placeholder_key("") is None

    def test_literals_occupy_an_argv_slot_but_name_no_fact(self):
        """The positions are what a caller needs: the fact list alone is NOT
        parallel to argv once a literal sits between two placeholders."""
        template = {"argv": ["{kv_cache_budget}", "--flag", "{max_context}"]}

        assert argv_placeholder_order(template) == ["kv_cache_budget", "max_context"]
        assert argv_placeholder_positions(template) == [
            (0, "kv_cache_budget"),
            (2, "max_context"),
        ]

    def test_reconstruction_uses_the_slot_not_the_ordinal(self):
        """A literal must not shift every following value onto the wrong name."""
        spec = {
            "defaults": {"kv_cache_budget": 0.8},
            "exec_template": {"argv": ["{kv_cache_budget}", "--flag", "{max_context}"]},
        }
        params = _build_effective_params_from_argv(spec, ["0.85", "--flag", "32768"])

        assert params["gpu_memory_utilization"] == 0.85
        assert params["max_model_len"] == 32768

    @pytest.mark.parametrize("profile_id", SHIPPED_PROFILES)
    def test_shipped_specs_carry_no_stored_argv_order(self, profile_id):
        """Order is derived from argv, never a second stored field."""
        exec_template = load_spec(profile_id)["exec_template"]

        assert "argv_order" not in exec_template
        assert argv_placeholder_order(exec_template) == [
            key for key in argv_placeholder_order(exec_template)
        ]
        assert len(argv_placeholder_order(exec_template)) == 3


class TestFallbackReconstruction:
    """Manifest absent → argv must still yield actionable params."""

    @pytest.mark.parametrize("profile_id", SHIPPED_PROFILES)
    def test_fallback_produces_actionable_params(self, profile_id):
        """Pre-fix this returned {}, so a HARD failure could block nothing."""
        spec = load_spec(profile_id)
        argv = ["0.85", "32768", "fp8"]

        params = _build_effective_params_from_argv(spec, argv)

        assert params, "empty params make the capability entry unactionable"
        assert params["gpu_memory_utilization"] == 0.85
        assert params["max_model_len"] == 32768
        # The third slot differs per runtime (kv_cache_dtype vs batch_size).
        third = argv_placeholder_order(spec["exec_template"])[2]
        assert third in params

    def test_names_match_what_the_resolver_launched_with(self):
        """Same projection on both sides, so names cannot drift from values."""
        spec = load_spec("vllm-qwen32b-fp4")
        order = argv_placeholder_order(spec["exec_template"])

        assert order == ["kv_cache_budget", "max_context", "kv_cache_dtype"]

        params = _build_effective_params_from_argv(spec, ["0.85", "32768", "fp8"])
        # kv_cache_budget/max_context are normalized to the store's spelling;
        # kv_cache_dtype keeps its name on both sides.
        assert set(params) == {
            "gpu_memory_utilization", "max_model_len", "kv_cache_dtype",
        }

    def test_missing_trailing_argv_falls_back_to_spec_default(self):
        spec = load_spec("vllm-qwen32b-fp4")
        params = _build_effective_params_from_argv(spec, [])

        # Only kv_cache_budget is defaulted by the spec contract, and its value
        # is the Registry's ruled default (D7) rather than a literal here.
        assert params == {"gpu_memory_utilization": spec["defaults"]["kv_cache_budget"]}

    def test_non_numeric_argv_is_kept_verbatim(self):
        spec = load_spec("vllm-qwen32b-fp4")
        params = _build_effective_params_from_argv(spec, ["0.85", "32768", "fp8"])

        assert params["kv_cache_dtype"] == "fp8"


class TestManifestRemainsPreferred:
    """The manifest carries hardcoded values argv never had; it must win."""

    def test_manifest_is_read_when_present(self, tmp_path, monkeypatch):
        monkeypatch.setattr(failure_module, "_MANIFEST_DIR", tmp_path)
        (tmp_path / "gepetto_run_vllm_x.json").write_text(json.dumps({
            "effective_params": {
                "gpu_memory_utilization": 0.7,
                "max_model_len": 16384,
                "dtype": "bfloat16",
                "quantization": "modelopt",
            }
        }), encoding="utf-8")

        params = _load_run_manifest("vllm_x")

        assert params is not None
        # dtype/quantization are hardcoded in the script and absent from argv —
        # exactly why the manifest stays the preferred source.
        assert params["dtype"] == "bfloat16"
        assert params["quantization"] == "modelopt"

    def test_absent_manifest_reports_none_so_the_caller_falls_back(
        self, tmp_path, monkeypatch
    ):
        monkeypatch.setattr(failure_module, "_MANIFEST_DIR", tmp_path)
        assert _load_run_manifest("nothing_here") is None

    def test_malformed_manifest_reports_none_rather_than_half_data(
        self, tmp_path, monkeypatch
    ):
        monkeypatch.setattr(failure_module, "_MANIFEST_DIR", tmp_path)
        (tmp_path / "gepetto_run_broken.json").write_text("{not json", encoding="utf-8")
        assert _load_run_manifest("broken") is None

        (tmp_path / "gepetto_run_noparams.json").write_text(
            json.dumps({"created_at": "x"}), encoding="utf-8"
        )
        assert _load_run_manifest("noparams") is None


class TestIncompleteSpecStaysExplicit:
    """A spec that states nothing must yield nothing — never invented params."""

    def test_absent_exec_template_yields_no_params(self):
        assert _build_effective_params_from_argv({}, ["0.85"]) == {}

    def test_absent_argv_yields_no_params(self):
        spec = {"defaults": {}, "exec_template": {"script_name": "s.sh"}}
        assert _build_effective_params_from_argv(spec, ["0.85"]) == {}

    def test_non_string_argv_entries_are_skipped_not_guessed(self):
        template = {"argv": ["{kv_cache_budget}", 7, "{max_context}"]}
        assert argv_placeholder_positions(template) == [
            (0, "kv_cache_budget"),
            (2, "max_context"),
        ]
