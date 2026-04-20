# ---
# Header_Standard: "V1.4"
# Title: "M2 Clients Policy Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.M2.Policy.Tests.ClientsPolicy"
# FilePath: "Gepetto/M2/policy/tests/test_clients_policy.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: >
#   Unit tests for is_worker_authorized: fail-closed semantics, literal-
#   True enforcement, unknown-client handling. BL-032 AP-c1a.
# DocID: "m2-test-clientspolicy-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Policy.ClientsPolicy"
# DependsOn:
#   - "pip:pytest@8.0.0"
# ---

"""
Tests for is_worker_authorized (BL-032 AP-c1a, Concept v1.0.0 §2.4).

Fail-closed means: the only shape that returns True is an explicit
boolean True under the 'worker_authorized' key of a known client.
Every other shape (missing, None, truthy-but-not-True) returns False.
"""

from Gepetto.M2.policy.clients_policy import is_worker_authorized


CLIENTS = {
    "spark_llm":     {"type": "local_remote", "worker_authorized": True},
    "claude_desktop": {"type": "external",    "worker_authorized": False},
    "legacy_missing": {"type": "external"},  # no worker_authorized field
    "oddly_typed":    {"type": "external",    "worker_authorized": "true"},
    "numeric_one":    {"type": "external",    "worker_authorized": 1},
}


class TestIsWorkerAuthorized:

    def test_authorized_client_returns_true(self):
        assert is_worker_authorized(CLIENTS, "spark_llm") is True

    def test_deauthorized_client_returns_false(self):
        assert is_worker_authorized(CLIENTS, "claude_desktop") is False

    def test_unknown_client_returns_false(self):
        """Fail-closed: unknown client_id → False."""
        assert is_worker_authorized(CLIENTS, "nobody") is False

    def test_missing_field_returns_false(self):
        """Fail-closed: client exists but flag not set → False."""
        assert is_worker_authorized(CLIENTS, "legacy_missing") is False

    def test_non_bool_truthy_returns_false(self):
        """Literal True required — string 'true' is NOT True."""
        assert is_worker_authorized(CLIENTS, "oddly_typed") is False

    def test_integer_one_returns_false(self):
        """Literal True required — integer 1 is NOT True."""
        assert is_worker_authorized(CLIENTS, "numeric_one") is False

    def test_empty_clients_dict_returns_false(self):
        assert is_worker_authorized({}, "spark_llm") is False
