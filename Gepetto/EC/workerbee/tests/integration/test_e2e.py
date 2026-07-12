# ---
# Header_Standard: "V1.4"
# Title: "WorkerBee Integration E2E Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.WorkerBee.Tests.Integration.E2E"
# FilePath: "Gepetto/EC/workerbee/tests/integration/test_e2e.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Integration checks for the workerbee/M2 wiring: config layer loads, all
#   workerbee + M2 modules import cleanly, and the AD-3.8 thin-router boundary
#   holds (no M2 file imports EC.workerbee). The M2 /execute routing-flow tests
#   moved to Gepetto/M2/tests/test_m2_execution_integration.py (BL-063 AP-7 F-A).
# DocID: "wb-test-integ-e2e-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Service"
#   - "Gepetto.EC.WorkerBee.HttpAdapter"
# DependsOn:
#   - "pip:pytest@8.0.0"
# ---

"""
Testing:
  - Config layer loads correctly (runtime.json + worker_policy.yaml)
  - All workerbee/M2 modules import cleanly
  - Thin router boundary (AD-3.8) — AST-scan of M2 for EC.workerbee imports
"""

import ast
import json
from pathlib import Path

from Gepetto.M2.service import load_worker_policy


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
        assert "tool_permissions" in policy
        assert policy["safety_limits"]["max_turns"] == 15


class TestModuleImports:

    def test_result_envelope(self):
        from Gepetto.EC.workerbee.result_envelope import WorkerResult, GovernanceBundle

    def test_turn_degeneration(self):
        from Gepetto.EC.workerbee.turn_degeneration import TurnDegenerationTracker

    def test_execution_profiles(self):
        from Gepetto.EC.workerbee.execution_profiles import load_execution_profiles
        profiles = load_execution_profiles()
        assert len(profiles) >= 1

    def test_preflight(self):
        from Gepetto.EC.workerbee.preflight import run_preflight, run_preflight_offline

    def test_worker_loop(self):
        from Gepetto.EC.workerbee.worker_loop import run_worker_task

    def test_http_adapter(self):
        from Gepetto.EC.workerbee.http_adapter import app
        assert app.title == "Gepetto S5 Worker Bee"

    def test_m2_service(self):
        from Gepetto.M2.service import app
        assert app.title == "Gepetto M2 Service"

    def test_m2_execution_router(self):
        from Gepetto.M2.flow.execution_router import decide_route, forward_to_s5

    def test_m2_governance_bundle(self):
        from Gepetto.M2.policy.governance_bundle import assemble_governance_bundle

    def test_m2_worker_policy(self):
        from Gepetto.M2.policy.worker_policy import evaluate_permissions, evaluate_limits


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
            f"AD-3.8 VIOLATION — M2 imports EC.workerbee:\n"
            + "\n".join(violations)
        )
