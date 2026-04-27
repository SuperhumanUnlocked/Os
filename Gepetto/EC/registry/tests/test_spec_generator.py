# ---
# Header_Standard: "V1.4"
# Title: "S0 Spec Generator Tests (DEFERRED)"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry"
# FilePath: "Gepetto/EC/registry/tests/test_spec_generator.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Spec generator tests deferred to BL-046 Slice 2 Compact Phase 3.7."
# DocID: "c3d4e5f6a7b8901234567890123cdef3"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry"]
# DependsOn: ["pip:pytest@8.0.0"]
# ---
"""
Unit tests for S0 Spec Generator — DEFERRED to BL-046 Slice 2 Compact Phase 3.7.

The previous test suite (~39 tests) targeted the old data model where
spec_generator read everything from the `agent_spec` JSON column. Phase 1
unpacked only the structurally clean parts (KV-cache, context); the rest
of the spec YAML fields (overridables, exec_template.argv, expansion,
metadata) require datamodel decisions that belong to Phase 3.7.

The old tests are preserved in git history (see commit 63451d3 for the
last working state). Phase 3.7 will rewrite them against the new model.

This file currently contains a single sanity test that the public spec
generator surface raises NotImplementedError as expected — guarding
against accidental re-enablement without the Phase 3.7 work.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from Gepetto.EC.registry.spec_generator import (
    generate_spec,
    generate_specs,
    verify_specs,
)


class TestSpecGeneratorDeferred:
    """The three public functions must raise NotImplementedError until Phase 3.7."""

    def test_generate_spec_raises(self):
        with pytest.raises(NotImplementedError, match="Phase 3.7"):
            generate_spec(None)  # type: ignore[arg-type]

    def test_generate_specs_raises(self, tmp_path):
        with pytest.raises(NotImplementedError, match="Phase 3.7"):
            generate_specs(None, tmp_path)  # type: ignore[arg-type]

    def test_verify_specs_raises(self, tmp_path):
        with pytest.raises(NotImplementedError, match="Phase 3.7"):
            verify_specs(None, tmp_path)  # type: ignore[arg-type]
