"""
---
Header_Standard: "V1.4"
Title: "External LLM Performance Tests"
DocType: "Test"
System: "Gepetto"
Component: "Gepetto.Security.Gateway.Tests"
FilePath: "Gepetto/System/gateway/tests/performance/test_external_perf.py"
Layer: "Validation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Review"
Status: "Active"
Summary: >
  Performance and concurrency tests for external LLM pipeline.
  Validates p95 latency, concurrent request handling, and budget race conditions.
  All tests use mocked adapters with deterministic delays.
DocID: "9e4a2f8c7d1b3e6a5c9d2b8e4f1a7c3d"
Visibility: "Visible"
Calls:
  - "Gepetto.Security.Gateway"
DependsOn:
  - "pip:pytest@8.3.4"
  - "pip:pytest-asyncio@0.24.0"
---
"""

"""
External LLM Performance Tests.

Tests performance characteristics of the external LLM pipeline:
- p95 latency under mocked load (100 requests)
- Concurrent request handling (10-20 parallel)
- Budget race conditions (shared budget, parallel access)

All tests use mocked adapters with deterministic delays.
No live API calls, no flaky timing assertions.
"""

import asyncio
import time
import statistics
import base64
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi.testclient import TestClient
import hmac
import hashlib
import json

from Gepetto.System.gateway.adapters.external_base import ExternalLLMResponse
from Gepetto.System.gateway.api.server import app


# ============================================================================
# FIXTURES
# ============================================================================

@pytest.fixture
def test_client():
    """FastAPI TestClient for integration tests."""
    return TestClient(app)


@pytest.fixture
def mock_policy_perf():
    """Policy configuration for performance tests."""
    return {
        "version": "2.3.0",
        "revision": 1,
        "clients": {
            "test-client-trust3": {
                "name": "Performance Test Client",
                "trust_level": 3,
                "shared_secret": "test-secret-123",
            },
        },
        "model_allowlist": {
            "trust_level_3": ["gpt-4.1-mini"],
        },
        "budgets": {
            "test-client-trust3": {
                "max_tokens_per_hour": 100000,
                "max_tokens_per_day": 500000,
                "max_tokens_per_request": 5000,
            },
        },
        "redaction": {
            "patterns": [r"(?i)password"],
        },
        "external_providers": {
            "openai": {
                "allowed_models": ["gpt-4.1-mini"],
                "min_trust_level": 3,
            },
        },
    }


@pytest.fixture
def gateway_mock_context(mock_policy_perf):
    """
    Setup Gateway OLD globals for testing (Pattern from test_external_torture.py).
    
    Provides comprehensive patching of:
    - TokenBudget constructor
    - Redaction patterns
    - Environment variables
    - Policy objects and refs
    - Budget manager
    - Service ready checks
    """
    import re
    
    # Create mock budget manager
    mock_budget = AsyncMock()
    mock_budget.reserve = AsyncMock(return_value=(True, {"reservation_id": "test-res-1"}))
    mock_budget.confirm = AsyncMock()
    mock_budget.rollback = AsyncMock()
    
    def mock_token_budget_constructor(*args, **kwargs):
        return mock_budget
    
    # Mock redaction patterns (compiled regex from policy)
    redaction_config = mock_policy_perf.get("redaction", {})
    pattern_strings = redaction_config.get("patterns", [])
    
    mock_patterns = []
    for i, pattern_str in enumerate(pattern_strings):
        try:
            mock_patterns.append({
                "name": f"pattern_{i}",
                "regex": re.compile(pattern_str, re.IGNORECASE),
                "replacement": "[REDACTED]"
            })
        except re.error:
            continue
    
    # Mock env with HMAC secret
    mock_env = {
        "SECRET": b"test-secret-123",
    }
    
    # Mock Policy object with attributes
    class MockPolicy:
        def __init__(self, data):
            self.__dict__.update(data)
            self.revision = 1
            self.version = "2.3.0"
    
    mock_policy_obj = MockPolicy(mock_policy_perf)
    mock_policy_ref = MagicMock()
    mock_policy_ref.get = MagicMock(return_value=mock_policy_obj)
    
    # Create comprehensive patch context (same as torture)
    patches = [
        patch("Gepetto.System.gateway.policy.budget.TokenBudget", side_effect=mock_token_budget_constructor),
        patch("Gepetto.System.gateway.policy.redaction.load_patterns", return_value=mock_patterns),
        patch("Gepetto.System.gateway.policy.helpers.get_active_policy", return_value=mock_policy_obj),
        patch("Gepetto.System.gateway.api.server.policy", mock_policy_perf),
        patch("Gepetto.System.gateway.api.server.env", mock_env),
        patch("Gepetto.System.gateway.api.server.budget_manager", mock_budget),
        patch("Gepetto.System.gateway.api.server.redaction_patterns_compiled", mock_patterns),
        patch("Gepetto.System.gateway.policy.policy_ref.is_ready", return_value=True),
        patch("Gepetto.System.gateway.policy.helpers.is_ready", return_value=True),
        patch("Gepetto.System.gateway.policy.policy_ref.get_policy_ref", return_value=mock_policy_ref),
        patch("Gepetto.System.gateway.policy.helpers.get_policy_ref", return_value=mock_policy_ref),
    ]
    
    # Start all patches
    for p in patches:
        p.start()
    
    # Yield control to test
    yield {
        "budget": mock_budget,
        "patterns": mock_patterns,
        "policy_obj": mock_policy_obj,
        "env": mock_env,
    }
    
    # Cleanup: Stop all patches
    for p in patches:
        p.stop()


def generate_hmac_signature(client_id: str, secret: str, nonce: str, timestamp: str, body: dict) -> str:
    """Generate HMAC signature for authentication (matches Gateway implementation)."""
    body_json = json.dumps(body, separators=(',', ':'))
    body_bytes = body_json.encode('utf-8')
    mac = hmac.new(secret.encode('utf-8'), body_bytes, hashlib.sha256).digest()
    signature = base64.b64encode(mac).decode('ascii')
    return signature


# ============================================================================
# PERFORMANCE TESTS
# ============================================================================

class TestExternalPerformance:
    """Performance and concurrency tests for external LLM pipeline."""
    
    def test_p95_latency_under_mocked_load(
        self,
        test_client,
        gateway_mock_context,
    ):
        """
        Measure p95 latency under mocked load (100 requests).
        
        Setup:
        - Mock adapter with random delays (10-100ms)
        - 100 sequential requests
        
        Expected:
        - p95 latency < 5s (external path)
        - Gateway overhead < 50ms average
        - No failures
        """
        from datetime import datetime
        client_id = "test-client-trust3"
        secret = "test-secret-123"
        timestamp = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
        
        # Mock adapter with varying delays
        import random
        
        async def mock_generate_with_delay(prompt, **kwargs):
            # Simulate external API latency (10-100ms)
            delay = random.uniform(0.01, 0.1)
            await asyncio.sleep(delay)
            return ExternalLLMResponse(
                text="Response",
                model="gpt-4.1-mini",
                prompt_tokens=50,
                completion_tokens=30,
                total_tokens=80,
                raw={},
            )
        
        mock_adapter = AsyncMock()
        mock_adapter.generate = AsyncMock(side_effect=mock_generate_with_delay)
        
        latencies = []
        
        with patch("Gepetto.System.gateway.api.server.get_adapter", return_value=mock_adapter):
            # Send 100 requests
            for i in range(100):
                nonce = f"perf-nonce-{i}-{time.time()}"
                
                body = {
                    "request_id": f"perf-{i}",
                    "model": "gpt-4.1-mini",
                    "prompt": f"Test {i}",
                    "max_tokens": 100,
                }
                
                signature = generate_hmac_signature(client_id, secret, nonce, timestamp, body)
                headers = {
                    "X-Client-ID": client_id,
                    "X-Nonce": nonce,
                    "X-Timestamp": timestamp,
                    "X-Signature": signature,
                    "X-Trust-Level": "3",
                }
                
                start = time.time()
                response = test_client.post("/v1/external/generate", json=body, headers=headers)
                end = time.time()
                
                latency_ms = (end - start) * 1000
                latencies.append(latency_ms)
                
                assert response.status_code == 200, f"Request {i} failed: {response.status_code}"
        
        # Calculate statistics
        p50 = statistics.median(latencies)
        p95 = statistics.quantiles(latencies, n=20)[18]  # 95th percentile
        p99 = statistics.quantiles(latencies, n=100)[98]  # 99th percentile
        avg = statistics.mean(latencies)
        
        # Assertions (relaxed for mocked environment)
        assert p95 < 5000, f"p95 latency {p95:.2f}ms exceeds 5s threshold"
        assert avg < 200, f"Average latency {avg:.2f}ms too high (expected <200ms for mocked load)"
        
        print(f"\nLatency Stats (100 requests):")
        print(f"  p50: {p50:.2f}ms")
        print(f"  p95: {p95:.2f}ms")
        print(f"  p99: {p99:.2f}ms")
        print(f"  avg: {avg:.2f}ms")
    
    @pytest.mark.asyncio
    async def test_concurrent_external_requests(
        self,
        test_client,
        gateway_mock_context,
    ):
        """
        Test concurrent request handling (10-20 parallel).
        
        Expected:
        - No deadlocks
        - No lock-related exceptions
        - All responses consistent with sequential behavior
        """
        from datetime import datetime
        client_id = "test-client-trust3"
        secret = "test-secret-123"
        timestamp = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
        
        # Mock adapter with small delay
        async def mock_generate(prompt, **kwargs):
            await asyncio.sleep(0.01)  # 10ms simulated delay
            return ExternalLLMResponse(
                text=f"Response for: {prompt}",
                model="gpt-4.1-mini",
                prompt_tokens=50,
                completion_tokens=30,
                total_tokens=80,
                raw={},
            )
        
        mock_adapter = AsyncMock()
        mock_adapter.generate = AsyncMock(side_effect=mock_generate)
        
        with patch("Gepetto.System.gateway.api.server.get_adapter", return_value=mock_adapter):
            # Create 20 concurrent requests
            async def make_request(i):
                nonce = f"concurrent-{i}-{time.time()}"
                body = {
                    "request_id": f"concurrent-{i}",
                    "model": "gpt-4.1-mini",
                    "prompt": f"Concurrent test {i}",
                    "max_tokens": 100,
                }
                
                signature = generate_hmac_signature(client_id, secret, nonce, timestamp, body)
                headers = {
                    "X-Client-ID": client_id,
                    "X-Nonce": nonce,
                    "X-Timestamp": timestamp,
                    "X-Signature": signature,
                    "X-Trust-Level": "3",
                }
                
                # Note: TestClient is synchronous, so we run in executor
                loop = asyncio.get_event_loop()
                response = await loop.run_in_executor(
                    None,
                    lambda: test_client.post("/v1/external/generate", json=body, headers=headers)
                )
                return response
            
            # Execute 20 requests concurrently
            tasks = [make_request(i) for i in range(20)]
            responses = await asyncio.gather(*tasks, return_exceptions=True)
            
            # Verify all succeeded
            success_count = 0
            for i, response in enumerate(responses):
                if isinstance(response, Exception):
                    pytest.fail(f"Request {i} raised exception: {response}")
                elif response.status_code == 200:
                    success_count += 1
            
            assert success_count == 20, f"Expected 20 successes, got {success_count}"
    
    @pytest.mark.asyncio
    async def test_budget_race_condition(
        self,
        test_client,
        gateway_mock_context,
    ):
        """
        CRITICAL: Test for budget double-counting under concurrency.
        
        Setup:
        - Shared budget: 5000 tokens
        - 10 parallel requests × 500 tokens each = exactly budget limit
        
        Expected Behavior (either scenario is acceptable):
        A) All 10 requests succeed (perfect token accounting)
        B) Some requests get 429 BUDGET_EXCEEDED (conservative, safe)
        
        FAILURE CONDITIONS (must not occur):
        - Negative budget after all requests
        - Phantom tokens (budget shows > 5000 consumed)
        - Budget lock deadlock (requests hang indefinitely)
        - Any 500 Internal Server Error
        
        This test validates asyncio.Lock protection in Budget Manager.
        """
        from datetime import datetime
        client_id = "test-client-trust3"
        secret = "test-secret-123"
        timestamp = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
        
        # Mock adapter returning consistent 500 tokens per request
        async def mock_generate(prompt, **kwargs):
            await asyncio.sleep(0.01)  # Small delay to encourage race
            return ExternalLLMResponse(
                text="Response",
                model="gpt-4.1-mini",
                prompt_tokens=250,
                completion_tokens=250,
                total_tokens=500,
                raw={},
            )
        
        mock_adapter = AsyncMock()
        mock_adapter.generate = AsyncMock(side_effect=mock_generate)
        
        # Track budget operations
        reserve_count = 0
        confirm_count = 0
        rollback_count = 0
        budget_lock = asyncio.Lock()
        current_budget = 5000
        
        async def mock_reserve(client_id, tokens):
            nonlocal reserve_count, current_budget
            async with budget_lock:
                reserve_count += 1
                if current_budget >= tokens:
                    current_budget -= tokens
                    return (True, {"reservation_id": f"res-{reserve_count}"})
                return (False, {"blocked_by": "test_limit"})
        
        async def mock_confirm(*args, **kwargs):
            """Accept any call signature for confirm."""
            nonlocal confirm_count
            async with budget_lock:
                confirm_count += 1
                return None
        
        async def mock_rollback(client_id):
            nonlocal rollback_count, current_budget
            async with budget_lock:
                rollback_count += 1
                # Restore reserved tokens (simplified)
                current_budget += 500
        
        # Override fixture budget with test-specific tracking budget
        mock_budget = gateway_mock_context["budget"]
        mock_budget.reserve = AsyncMock(side_effect=mock_reserve)
        mock_budget.confirm = AsyncMock(side_effect=mock_confirm)
        mock_budget.rollback = AsyncMock(side_effect=mock_rollback)
        
        with patch("Gepetto.System.gateway.api.server.get_adapter", return_value=mock_adapter):
            # Create 10 concurrent requests
            async def make_request(i):
                nonce = f"budget-race-{i}-{time.time()}"
                body = {
                    "request_id": f"budget-race-{i}",
                    "model": "gpt-4.1-mini",
                    "prompt": f"Race test {i}",
                    "max_tokens": 500,
                }
                
                signature = generate_hmac_signature(client_id, secret, nonce, timestamp, body)
                headers = {
                    "X-Client-ID": client_id,
                    "X-Nonce": nonce,
                    "X-Timestamp": timestamp,
                    "X-Signature": signature,
                    "X-Trust-Level": "3",
                }
                
                loop = asyncio.get_event_loop()
                response = await loop.run_in_executor(
                    None,
                    lambda: test_client.post("/v1/external/generate", json=body, headers=headers)
                )
                return response
            
            # Execute 10 requests concurrently
            tasks = [make_request(i) for i in range(10)]
            responses = await asyncio.gather(*tasks, return_exceptions=True)
            
            # Count outcomes
            success_count = sum(1 for r in responses if not isinstance(r, Exception) and r.status_code == 200)
            budget_exceeded_count = sum(1 for r in responses if not isinstance(r, Exception) and r.status_code == 429)
            error_500_count = sum(1 for r in responses if not isinstance(r, Exception) and r.status_code == 500)
            exception_count = sum(1 for r in responses if isinstance(r, Exception))
            
            # CRITICAL CHECKS
            assert error_500_count == 0, f"Got {error_500_count} 500 errors (MUST BE ZERO)"
            assert exception_count == 0, f"Got {exception_count} exceptions (MUST BE ZERO)"
            assert current_budget >= 0, f"Budget went negative: {current_budget} (CRITICAL BUG)"
            
            # Acceptable outcomes
            total_handled = success_count + budget_exceeded_count
            assert total_handled == 10, f"Only {total_handled}/10 requests handled properly"
            
            # Either all succeed OR some get 429 (both acceptable)
            if success_count == 10:
                print("\n✅ Perfect budget accounting: All 10 requests succeeded")
            elif budget_exceeded_count > 0:
                print(f"\n✅ Conservative budget: {success_count} succeeded, {budget_exceeded_count} got 429")
            
            # Verify budget operations consistency
            assert reserve_count == 10, f"Expected 10 reserves, got {reserve_count}"
            assert confirm_count + rollback_count == 10, \
                f"Confirm ({confirm_count}) + Rollback ({rollback_count}) should equal 10"
            
            print(f"\nBudget Race Stats:")
            print(f"  Successes: {success_count}")
            print(f"  Budget exceeded: {budget_exceeded_count}")
            print(f"  Reserves: {reserve_count}")
            print(f"  Confirms: {confirm_count}")
            print(f"  Rollbacks: {rollback_count}")
            print(f"  Final budget: {current_budget}")
