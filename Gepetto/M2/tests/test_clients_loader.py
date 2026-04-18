# ---
# Header_Standard: "V1.4"
# Title: "M2 Clients Loader Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.M2.Service"
# FilePath: "Gepetto/M2/tests/test_clients_loader.py"
# Layer: "Orchestration"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Unit tests for load_clients() + is_worker_authorized() helpers added in BL-032 AP-a3."
# DocID: "m2-t-clients-001"
# Visibility: "Visible"
# Calls: ["Gepetto.M2.Service"]
# DependsOn: ["pip:pytest@8.0.0", "pip:pyyaml@6.0.1"]
# ---
"""
Unit tests for M2 clients.yaml loader and worker_authorized gate (BL-032 AP-a3).

Scope:
  - load_clients(): reads the MK/policies/clients.yaml file and returns the
    'clients' subtree keyed by client_id
  - is_worker_authorized(): fail-closed gate for worker-route eligibility

These tests deliberately avoid the FastAPI lifespan: they exercise the
pure-function loader/gate against both the live MK/policies/clients.yaml
and against tmp_path-based fixture files.
"""
from pathlib import Path

import pytest
import yaml

from Gepetto.M2.clients_policy import (
    MK_POLICIES_DIR,
    is_worker_authorized,
    load_clients,
)


# =====================================================================
# Fixtures
# =====================================================================


@pytest.fixture
def policies_dir(tmp_path) -> Path:
    """Create a temporary policies dir with a valid clients.yaml fixture."""
    p = tmp_path / "policies"
    p.mkdir()
    fixture = {
        "clients": {
            "claude_desktop":  {"type": "external",    "worker_authorized": False},
            "chatgpt_desktop": {"type": "external",    "worker_authorized": False},
            "spark_llm":       {"type": "local_remote", "worker_authorized": True},
            "gepetto_ui":      {"type": "admin",       "worker_authorized": False},
        }
    }
    (p / "clients.yaml").write_text(yaml.dump(fixture), encoding="utf-8")
    return p


# =====================================================================
# load_clients
# =====================================================================


class TestLoadClients:

    def test_reads_all_four_clients_from_fixture(self, policies_dir):
        clients = load_clients(policies_dir)
        assert set(clients.keys()) == {
            "claude_desktop", "chatgpt_desktop", "spark_llm", "gepetto_ui",
        }

    def test_worker_authorized_field_is_present_for_each_client(self, policies_dir):
        clients = load_clients(policies_dir)
        for client_id, config in clients.items():
            assert "worker_authorized" in config, (
                f"Client '{client_id}' is missing the worker_authorized field"
            )

    def test_missing_file_returns_empty_dict(self, tmp_path):
        """Loader is fail-open: missing file → {}, caller applies fail-closed default."""
        assert load_clients(tmp_path) == {}

    def test_empty_yaml_file_returns_empty_dict(self, tmp_path):
        """Pathological but plausible: empty YAML file."""
        (tmp_path / "clients.yaml").write_text("", encoding="utf-8")
        assert load_clients(tmp_path) == {}

    def test_live_clients_yaml_has_worker_authorized_for_all_clients(self):
        """The repo's live MK/policies/clients.yaml defines worker_authorized
        for every registered client (BL-032 AP-a3 DoD)."""
        clients = load_clients(MK_POLICIES_DIR)
        assert clients, "Live clients.yaml is empty — check MK_POLICIES_DIR"
        for client_id, config in clients.items():
            assert "worker_authorized" in config, (
                f"Live client '{client_id}' missing worker_authorized in clients.yaml"
            )


# =====================================================================
# is_worker_authorized
# =====================================================================


class TestIsWorkerAuthorized:

    def test_true_for_spark_llm(self, policies_dir):
        clients = load_clients(policies_dir)
        assert is_worker_authorized(clients, "spark_llm") is True

    def test_false_for_external_clients(self, policies_dir):
        clients = load_clients(policies_dir)
        assert is_worker_authorized(clients, "claude_desktop") is False
        assert is_worker_authorized(clients, "chatgpt_desktop") is False

    def test_false_for_admin_ui(self, policies_dir):
        clients = load_clients(policies_dir)
        assert is_worker_authorized(clients, "gepetto_ui") is False

    def test_fail_closed_for_unknown_client(self, policies_dir):
        clients = load_clients(policies_dir)
        assert is_worker_authorized(clients, "does_not_exist") is False

    def test_fail_closed_on_empty_registry(self):
        assert is_worker_authorized({}, "spark_llm") is False

    def test_fail_closed_when_field_missing(self):
        """Client exists but worker_authorized field absent → deny."""
        clients = {"legacy_client": {"type": "external"}}
        assert is_worker_authorized(clients, "legacy_client") is False

    def test_fail_closed_on_non_true_value(self):
        """Only literal True is accepted; truthy-but-not-True values deny."""
        for val in [1, "true", "yes", "True", [True], {"x": True}]:
            clients = {"cid": {"type": "external", "worker_authorized": val}}
            assert is_worker_authorized(clients, "cid") is False, (
                f"worker_authorized={val!r} should fail-close"
            )

    def test_live_clients_yaml_spark_llm_authorized(self):
        """Live MK config: spark_llm is the sole worker-authorized client."""
        clients = load_clients(MK_POLICIES_DIR)
        assert is_worker_authorized(clients, "spark_llm") is True
        assert is_worker_authorized(clients, "claude_desktop") is False
        assert is_worker_authorized(clients, "chatgpt_desktop") is False
        assert is_worker_authorized(clients, "gepetto_ui") is False
