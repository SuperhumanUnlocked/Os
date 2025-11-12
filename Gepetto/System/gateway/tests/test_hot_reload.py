"""
---
Header_Standard: "V1.4"
Title: "Hot-Reload Watcher Tests"
DocType: "Test"
System: "Gepetto"
Component: "Gepetto.Gateway.Tests"
FilePath: "Gepetto/System/gateway/tests/test_hot_reload.py"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: "Tests for policy hot-reload watcher: load, validation, swap rules, metrics, concurrency, shutdown."
DocID: "f4a8b6c2-7d3e-4f1a-9b8c-1e5d3a7f9c2b"
Visibility: "Visible"
Calls: []
DependsOn: []
---

Tests for config/hot_reload.py policy watcher.

Coverage:
- Initial load (valid/invalid JSON)
- Change detection (mtime+size+hash)
- Swap rules (revision monotonic, downgrade blocked)
- Metrics integration (inc_policy_reload, deprecations)
- Concurrency (force_reload + watch loop)
- Clean shutdown

Run: python -m pytest tests/test_hot_reload.py -v
"""

import asyncio
import copy
import json
import os
import sys
from contextlib import suppress
from pathlib import Path
from tempfile import TemporaryDirectory

# Add parent directory to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent))

import pytest
import pytest_asyncio

from config.hot_reload import (
    start_policy_watcher,
    stop_policy_watcher,
    force_reload,
    get_current_signature,
    _reset_for_tests as _reset_watcher_state,
)
from policy.policy_ref import get_policy_ref, is_ready, _reset_for_tests
from observability.metrics import metrics


@pytest.fixture
def temp_policy_dir():
    """Create temporary directory for policy files."""
    with TemporaryDirectory() as tmpdir:
        yield tmpdir


@pytest_asyncio.fixture
async def setup_and_cleanup():
    """Setup and cleanup for each test (proper isolation)."""
    # BEFORE: Kill old tasks, reset state
    with suppress(Exception):
        await stop_policy_watcher()
    _reset_for_tests()  # PolicyRef global reset
    _reset_watcher_state()  # Watcher state reset
    
    yield
    
    # AFTER: Cleanup (robust against closed loops)
    with suppress(Exception):
        await stop_policy_watcher()
    _reset_for_tests()
    _reset_watcher_state()


@pytest.fixture
def valid_policy_v1():
    """Valid policy JSON (revision 1)."""
    return {
        "version": "2.2.0",
        "revision": 1,
        "clients": {
            "test": {"trust": 3, "budget": {"daily": 100000}}
        },
        "model_allowlist": {"gpt-4o": True},
        "budgets": {"default_max_tokens": 8192},
        "redaction": {"patterns": ["(?i)password"]},
    }


@pytest.fixture
def valid_policy_v2():
    """Valid policy JSON (revision 2)."""
    return {
        "version": "2.2.1",
        "revision": 2,
        "clients": {
            "test": {"trust": 3, "budget": {"daily": 200000}}
        },
        "model_allowlist": {"gpt-4o": True, "claude-3": True},
        "budgets": {"default_max_tokens": 16384},
        "redaction": {"patterns": ["(?i)password"]},
    }


@pytest.fixture
def deprecated_policy():
    """Policy with deprecated 'external_clients' key."""
    return {
        "version": "2.2.0",
        "revision": 1,
        "external_clients": {  # Deprecated
            "test": {"trust": 3, "budget": {"daily": 100000}}
        },
        "model_allowlist": {"gpt-4o": True},
        "budgets": {"default_max_tokens": 8192},
        "redaction": {"patterns": []},
    }


class TestHotReloadBasic:
    """Basic hot-reload functionality tests."""

    @pytest.mark.asyncio
    async def test_initial_load_ok(self, temp_policy_dir, valid_policy_v1, setup_and_cleanup):
        """Test: Initial load of valid policy succeeds."""
        # Setup
        policy_path = os.path.join(temp_policy_dir, "trust_policy.json")
        with open(policy_path, "w") as f:
            json.dump(valid_policy_v1, f)
        os.utime(policy_path, None)  # Ensure mtime updated

        # Baseline metrics
        before_ok = metrics.get_counter("policy_reload_total", {"result": "ok"})

        # Start watcher with fast interval
        await start_policy_watcher(path=policy_path, interval_s=0.1)
        
        # Wait for first tick
        await asyncio.sleep(0.2)

        # Verify
        assert is_ready(), "Policy should be loaded"
        policy = get_policy_ref().get()
        assert policy is not None
        assert policy.revision == 1
        assert policy.version == "2.2.0"
        
        # Check metrics (delta)
        after_ok = metrics.get_counter("policy_reload_total", {"result": "ok"})
        assert after_ok == before_ok + 1, "Should increment ok counter by 1"
        
        print("✅ test_initial_load_ok PASSED")

    @pytest.mark.asyncio
    async def test_invalid_json_then_fix(self, temp_policy_dir, valid_policy_v1, setup_and_cleanup):
        """Test: Invalid JSON logs error, then valid JSON swaps policy."""
        # Setup: Invalid JSON
        policy_path = os.path.join(temp_policy_dir, "trust_policy.json")
        with open(policy_path, "w") as f:
            f.write("{invalid json")
        os.utime(policy_path, None)

        # Baseline metrics
        before_json_error = metrics.get_counter("policy_reload_total", {"result": "json_error"})

        await start_policy_watcher(path=policy_path, interval_s=0.1)
        await asyncio.sleep(0.3)  # Give first tick time

        # Verify: No policy loaded, json_error metric incremented
        after_json_error = metrics.get_counter("policy_reload_total", {"result": "json_error"})
        assert after_json_error >= before_json_error + 1, "Should increment json_error counter"

        # Fix: Write valid JSON
        before_ok = metrics.get_counter("policy_reload_total", {"result": "ok"})
        with open(policy_path, "w") as f:
            json.dump(valid_policy_v1, f)
        os.utime(policy_path, None)

        await asyncio.sleep(0.2)

        # Verify: Policy loaded, ok metric incremented
        assert is_ready(), "Policy should now be loaded"
        policy = get_policy_ref().get()
        assert policy is not None
        assert policy.revision == 1
        after_ok = metrics.get_counter("policy_reload_total", {"result": "ok"})
        assert after_ok == before_ok + 1, "Should increment ok counter by 1"
        
        print("✅ test_invalid_json_then_fix PASSED")


class TestSwapRules:
    """Test policy swap rules (revision monotonic)."""

    @pytest.mark.asyncio
    async def test_revision_not_bumped(
        self, temp_policy_dir, valid_policy_v1, setup_and_cleanup
    ):
        """Test: Same revision, different content → warning, no swap."""
        # Setup: Load initial policy
        policy_path = os.path.join(temp_policy_dir, "trust_policy.json")
        with open(policy_path, "w") as f:
            json.dump(valid_policy_v1, f)
        os.utime(policy_path, None)

        await start_policy_watcher(path=policy_path, interval_s=0.1)
        await asyncio.sleep(0.2)

        initial_policy = get_policy_ref().get()
        assert initial_policy.revision == 1

        # Modify content, keep revision same (deep copy!)
        modified = copy.deepcopy(valid_policy_v1)
        modified["clients"]["test"]["budget"]["daily"] = 999999  # Change content
        
        before_not_bumped = metrics.get_counter("policy_reload_total", {"result": "revision_not_bumped"})
        
        with open(policy_path, "w") as f:
            json.dump(modified, f)
        os.utime(policy_path, None)

        await asyncio.sleep(0.3)  # Windows mtime needs more time

        # Verify: Policy NOT swapped, warning metric incremented
        current_policy = get_policy_ref().get()
        assert current_policy.revision == 1
        assert current_policy.clients["test"].budget["daily"] == 100000  # Old value
        after_not_bumped = metrics.get_counter("policy_reload_total", {"result": "revision_not_bumped"})
        assert after_not_bumped >= before_not_bumped + 1, "Should increment revision_not_bumped counter"
        
        print("✅ test_revision_not_bumped PASSED")

    @pytest.mark.asyncio
    async def test_downgrade_blocked(
        self, temp_policy_dir, valid_policy_v1, valid_policy_v2, setup_and_cleanup
    ):
        """Test: Lower revision → error, no swap."""
        # Setup: Load v2 first
        policy_path = os.path.join(temp_policy_dir, "trust_policy.json")
        with open(policy_path, "w") as f:
            json.dump(valid_policy_v2, f)
        os.utime(policy_path, None)

        await start_policy_watcher(path=policy_path, interval_s=0.1)
        await asyncio.sleep(0.3)  # Give first tick time

        assert get_policy_ref().get().revision == 2

        # Try to "downgrade" to v1
        before_downgrade = metrics.get_counter("policy_reload_total", {"result": "downgrade_blocked"})
        
        with open(policy_path, "w") as f:
            json.dump(valid_policy_v1, f)
        os.utime(policy_path, None)

        await asyncio.sleep(0.2)

        # Verify: Policy NOT swapped, downgrade blocked metric incremented
        current_policy = get_policy_ref().get()
        assert current_policy.revision == 2  # Still v2
        after_downgrade = metrics.get_counter("policy_reload_total", {"result": "downgrade_blocked"})
        assert after_downgrade >= before_downgrade + 1, "Should increment downgrade_blocked counter"
        
        print("✅ test_downgrade_blocked PASSED")


class TestMetrics:
    """Test metrics integration."""

    @pytest.mark.asyncio
    async def test_deprecation_metric(self, temp_policy_dir, deprecated_policy, setup_and_cleanup):
        """Test: Deprecated key usage increments metric."""
        # Setup
        policy_path = os.path.join(temp_policy_dir, "trust_policy.json")
        
        before_deprecation = metrics.get_counter(
            "policy_deprecations_total", {"key": "external_clients"}
        )
        
        with open(policy_path, "w") as f:
            json.dump(deprecated_policy, f)
        os.utime(policy_path, None)

        await start_policy_watcher(path=policy_path, interval_s=0.1)
        await asyncio.sleep(0.2)

        # Verify: Deprecation metric incremented
        assert is_ready()
        after_deprecation = metrics.get_counter(
            "policy_deprecations_total", {"key": "external_clients"}
        )
        assert after_deprecation >= before_deprecation + 1, "Should increment external_clients deprecation counter"
        
        print("✅ test_deprecation_metric PASSED")


class TestConcurrency:
    """Test concurrency and shutdown."""

    @pytest.mark.asyncio
    async def test_stop_cancels_task(self, temp_policy_dir, valid_policy_v1, setup_and_cleanup):
        """Test: stop_policy_watcher() cleanly cancels task."""
        # Setup
        policy_path = os.path.join(temp_policy_dir, "trust_policy.json")
        with open(policy_path, "w") as f:
            json.dump(valid_policy_v1, f)

        await start_policy_watcher(path=policy_path, interval_s=0.1)
        await asyncio.sleep(0.2)

        assert is_ready()

        # Stop watcher
        await stop_policy_watcher()

        # Verify: No exceptions, clean shutdown
        # (If stop() raises, test fails)
        
        print("✅ test_stop_cancels_task PASSED")

    @pytest.mark.asyncio
    async def test_force_reload_triggers_immediately(
        self, temp_policy_dir, valid_policy_v1, valid_policy_v2, setup_and_cleanup
    ):
        """Test: force_reload() triggers immediate check."""
        # Setup: Load v1
        policy_path = os.path.join(temp_policy_dir, "trust_policy.json")
        with open(policy_path, "w") as f:
            json.dump(valid_policy_v1, f)
        os.utime(policy_path, None)

        await start_policy_watcher(path=policy_path, interval_s=999)  # Long interval
        await asyncio.sleep(0.2)

        assert get_policy_ref().get().revision == 1

        # Change to v2 WITHOUT waiting for interval
        with open(policy_path, "w") as f:
            json.dump(valid_policy_v2, f)
        os.utime(policy_path, None)

        # Force reload (should check immediately)
        result = await force_reload()

        # Verify: Policy swapped immediately
        assert result is True, "force_reload should return True on swap"
        assert get_policy_ref().get().revision == 2
        
        print("✅ test_force_reload_triggers_immediately PASSED")


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
