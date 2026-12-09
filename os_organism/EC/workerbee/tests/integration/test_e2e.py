"""
Testing:
  - Config layer loads correctly (runtime.json + worker_policy.yaml)
  - Thin router boundary (AD-3.8) — AST-scan of M2 for EC.workerbee imports

Tests marked `tier_b` protect shape/format only; T1/T2 plans deselect them, so they
run only at T3 or in a manual run.
"""

import ast
import json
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

    def test_runtime_json_has_m2_and_workerbee(self):
        config_path = Path(__file__).parent.parent.parent.parent.parent / "config" / "runtime.json"
        assert config_path.exists(), f"runtime.json not found: {config_path}"
        with open(config_path) as f:
            cfg = json.load(f)
        services = cfg["services"]
        assert "m2" in services
        assert services["m2"]["port"] == 8200
        assert "workerbee" in services
        assert services["workerbee"]["port"] == 8300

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
