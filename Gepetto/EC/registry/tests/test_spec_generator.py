# ---
# Header_Standard: "V1.4"
# Title: "S0 Spec Generator Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry"
# FilePath: "Gepetto/EC/registry/tests/test_spec_generator.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Spec generator tests — sanity checks that public surface raises NotImplementedError pending BL-050."
# DocID: "c3d4e5f6a7b8901234567890123cdef3"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry"]
# DependsOn: ["pip:pytest@8.0.0"]
# ---
"""
Unit tests for S0 Spec Generator.

The three public functions (generate_spec, generate_specs, verify_specs)
raise NotImplementedError pending BL-050 (Profile Generator) reactivation.
This file contains sanity tests that guard against accidental re-enablement
without the BL-050 work.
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
    """The three public functions must raise NotImplementedError pending BL-050."""

    def test_generate_spec_raises(self):
        with pytest.raises(NotImplementedError, match="BL-050"):
            generate_spec(None)  # type: ignore[arg-type]

    def test_generate_specs_raises(self, tmp_path):
        with pytest.raises(NotImplementedError, match="BL-050"):
            generate_specs(None, tmp_path)  # type: ignore[arg-type]

    def test_verify_specs_raises(self, tmp_path):
        with pytest.raises(NotImplementedError, match="BL-050"):
            verify_specs(None, tmp_path)  # type: ignore[arg-type]
