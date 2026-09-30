"""
Unit tests for S0 Spec Generator.

The three public functions (generate_spec, generate_specs, verify_specs)
raise NotImplementedError pending BL-050 (Profile Generator) reactivation.
This file contains sanity tests that guard against accidental re-enablement
without the BL-050 work.
"""
from __future__ import annotations

from Gepetto.EC.registry.spec_generator import _derive_filename, _spec_to_yaml


class TestSpecSerialisationHelpers:
    """The stubs these tests used to pin were removed by BL-050 AP-2 WO-2-B3,
    which is the reactivation they were waiting for. What remains here is the
    contract the generator package imports: the filename rule and the YAML
    rendering."""

    def test_filename_is_the_registry_pk(self):
        assert _derive_filename("vllm-qwen32b-fp4") == "vllm-qwen32b-fp4.yaml"

    def test_yaml_carries_a_provenance_header(self):
        spec = {
            "schema_version": "1.1",
            "profile": {"id": "vllm-x", "runtime": "vllm", "model": "nvidia/X"},
        }
        rendered = _spec_to_yaml(spec, "vllm-x")
        assert rendered.startswith("# Profile Spec: vllm-x")
        assert "# Generated from S0 Registry" in rendered

    def test_key_order_is_preserved_not_sorted(self):
        """The Spec is read by humans in section order; sorting would put
        `constraints` before `defaults` and make a diff unreadable."""
        spec = {"schema_version": "1.1", "profile": {}, "defaults": {}}
        body = _spec_to_yaml(spec, "vllm-x")
        assert body.index("schema_version") < body.index("profile")
        assert body.index("profile") < body.index("defaults")
