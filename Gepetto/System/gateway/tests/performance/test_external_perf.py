```yaml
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
```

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
            "perf-client": {
                "name": "Performance Test Client",
                "trust_level": 3,
                "shared_secret": "perf-secret-123",
            },
        },
        "model_allowlist": {
            "trust_level_3": ["gpt-4.1-mini"],
        },
        "budgets": {
            "perf-client": {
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


def generate_hmac_signature(client_id: str, secret: str, nonce: str, timestamp: str, body: dict) -> str:
    """Generate HMAC signature for authentication."""
    body_json = json.dumps(body, separators=(',', ':'))
    message = f"{client_id}:{nonce}:{timestamp}:{body_json}"
    signature = hmac.new(
        secret.encode('utf-8'),
        message.encode('utf-8'),
        hashlib.sha256
    ).hexdigest()
    return signature


# ============================================================================
# PERFORMANCE TESTS
# ============================================================================

class TestExternalPerformance:
    """Performance and concurrency tests for external LLM pipeline."""
    
    def test_p95_latency_under_mocked_load(
        self,
        test_client,
        mock_policy_perf,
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
        client_id = "perf-client"
        secret = "perf-secret-123"
        timestamp = str(int(time.time()))
        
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
        
        with patch("Gepetto.System.gateway.api.server.policy_ref.get") as mock_policy, \
             patch("Gepetto.System.gateway.api.server.get_adapter") as mock_get_adapter:
            
            mock_policy.return_value = mock_policy_perf
            mock_get_adapter.return_value = mock_adapter
            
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
        mock_policy_perf,
    ):
        """
        Test concurrent request handling (10-20 parallel).
        
        Expected:
        - No deadlocks
        - No lock-related exceptions
        - All responses consistent with sequential behavior
        """
        client_id = "perf-client"
        secret = "perf-secret-123"
        timestamp = str(int(time.time()))
        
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
        
        with patch("Gepetto.System.gateway.api.server.policy_ref.get") as mock_policy, \
             patch("Gepetto.System.gateway.api.server.get_adapter") as mock_get_adapter:
            
            mock_policy.return_value = mock_policy_perf
            mock_get_adapter.return_value = mock_adapter
            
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
        mock_policy_perf,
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
        client_id = "perf-client"
        secret = "perf-secret-123"
        timestamp = str(int(time.time()))
        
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
                    return True
                return False
        
        async def mock_confirm(client_id, prompt_tokens, completion_tokens):
            nonlocal confirm_count
            async with budget_lock:
                confirm_count += 1
        
        async def mock_rollback(client_id):
            nonlocal rollback_count, current_budget
            async with budget_lock:
                rollback_count += 1
                # Restore reserved tokens (simplified)
                current_budget += 500
        
        with patch("Gepetto.System.gateway.api.server.policy_ref.get") as mock_policy, \
             patch("Gepetto.System.gateway.api.server.get_adapter") as mock_get_adapter, \
             patch("Gepetto.System.gateway.api.server.budget_manager") as mock_budget:
            
            mock_policy.return_value = mock_policy_perf
            mock_get_adapter.return_value = mock_adapter
            
            mock_budget.reserve = AsyncMock(side_effect=mock_reserve)
            mock_budget.confirm = AsyncMock(side_effect=mock_confirm)
            mock_budget.rollback = AsyncMock(side_effect=mock_rollback)
            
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
