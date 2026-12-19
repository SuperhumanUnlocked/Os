"""
Testing:
  - Config layer loads correctly (runtime.json + worker_policy.yaml)
  - Thin router boundary (AD-3.8) — AST-scan of M2 for EC.workerbee imports

Tests marked `tier_b` protect shape/format only; T1/T2 plans deselect them, so they
run only at T3 or in a manual run.
"""

import ast
from pathlib import Path

import pytest

from os_organism.M2.service import load_worker_policy

pytestmark = [
    pytest.mark.tier_b,
    pytest.mark.os_organism_proof("m2.component_journey.wiring.workerbee"),
    pytest.mark.os_organism_proof("m2.governance_bundle.wiring.workerbee"),
    pytest.mark.os_organism_proof("m2.worker_policy_actions.wiring.workerbee"),
]


class TestConfigIntegration:

    def test_worker_policy_yaml_loads(self):
        policy = load_worker_policy()
        assert "safety_limits" in policy
        assert "loop_policy" in policy
        assert policy["safety_limits"]["max_turns"] == 15


# Thin router boundary (AD-3.8)


class TestThinRouterBoundaryComprehensive:
    """Scan ALL M2 Python files for EC.workerbee imports."""

    def test_no_workerbee_imports_in_any_m2_file(self):
        m2_dir = Path(__file__).parent.parent.parent.parent.parent / "M2"
        violations = []

        for py_file in m2_dir.rglob("*.py"):
            if "__pycache__" in str(py_file):
                continue
            try:
                source = py_file.read_text(encoding="utf-8")
                tree = ast.parse(source)
                for node in ast.walk(tree):
                    if isinstance(node, ast.Import):
                        for alias in node.names:
                            if "workerbee" in alias.name.lower():
                                violations.append(f"{py_file}: import {alias.name}")
                    elif isinstance(node, ast.ImportFrom):
                        if node.module and "workerbee" in node.module.lower():
                            violations.append(f"{py_file}: from {node.module}")
            except SyntaxError:
                pass

        assert violations == [], (
            "AD-3.8 VIOLATION — M2 imports EC.workerbee:\n"
            + "\n".join(violations)
        )
