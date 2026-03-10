"""
Pytest configuration for Gateway tests.

Sets up test environment variables before any test modules are imported.
"""

import os
import pytest


@pytest.fixture(scope="session", autouse=True)
def setup_test_env():
    """Set test environment variables before any tests run."""
    os.environ["GATEWAY_HMAC_SECRET"] = "test_secret_1234567890abcdefghijklmnopqrstuvwxyz"
    os.environ["GATEWAY_PORT"] = "8082"
    os.environ["GATEWAY_WORKERBEE_URL"] = "http://127.0.0.1:8083"
    os.environ["GATEWAY_CORDIS_URL"] = "http://127.0.0.1:8081"
    os.environ["GATEWAY_TRUST_POLICY_PATH"] = "Gepetto/System/gateway/config/trust_policy.json"
