"""
---
Header_Standard: "V1.4"
Title: "Gateway Authentication Tests"
DocType: "Test"
System: "Gepetto"
Component: "Gepetto.Gateway.Tests.Auth"
FilePath: "Gepetto/System/gateway/tests/test_auth.py"
Layer: "Validation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: "Pytest suite for HMAC, replay, allowlist, and timestamp validation."
DocID: "gw-test-auth-001"
Visibility: "Visible"
Calls:
  - "Gepetto.Gateway.Auth.HMAC"
  - "Gepetto.Gateway.Auth.Replay"
  - "Gepetto.Gateway.Auth.Allowlist"
DependsOn:
  - "pip:pytest@7.4.0"
---
"""

"""
Purpose: Unit tests for Gateway authentication components
Run: pytest Gepetto/System/gateway/tests/test_auth.py -v
Dependencies: pytest, all auth modules
"""

import pytest
import hmac
import hashlib
import base64
import time
from Gepetto.System.gateway.auth.hmac import verify_signature
from Gepetto.System.gateway.auth.replay import NonceCache
from Gepetto.System.gateway.auth.allowlist import is_allowed, verify_api_key


class TestHMAC:
    """Test HMAC signature verification."""
    
    def test_valid_signature(self):
        """Valid signature should return True."""
        secret = b"test-secret-key-32-characters!!"
        body = b'{"test": "data"}'
        
        # Generate valid signature
        mac = hmac.new(secret, body, hashlib.sha256).digest()
        signature = base64.b64encode(mac).decode("ascii")
        
        assert verify_signature(secret, body, signature) is True
    
    def test_invalid_signature(self):
        """Invalid signature should return False."""
        secret = b"test-secret-key-32-characters!!"
        body = b'{"test": "data"}'
        wrong_signature = "wrong-signature-base64"
        
        assert verify_signature(secret, body, wrong_signature) is False
    
    def test_empty_signature(self):
        """Empty signature should return False."""
        secret = b"test-secret-key-32-characters!!"
        body = b'{"test": "data"}'
        
        assert verify_signature(secret, body, "") is False


class TestReplay:
    """Test replay attack protection."""
    
    def test_duplicate_nonce(self):
        """Duplicate nonce should be rejected."""
        cache = NonceCache(ttl=300)
        nonce = "test-nonce-123"
        
        # First use should succeed
        assert cache.check_and_add(nonce) is True
        
        # Duplicate should fail
        assert cache.check_and_add(nonce) is False
    
    def test_expired_nonce(self):
        """Expired nonce should be purged and reusable."""
        cache = NonceCache(ttl=1)  # 1 second TTL
        nonce = "test-nonce-456"
        
        # Add nonce
        assert cache.check_and_add(nonce) is True
        
        # Wait for expiration
        time.sleep(1.5)
        
        # Should be reusable after expiration
        assert cache.check_and_add(nonce) is True
    
    def test_lru_eviction(self):
        """Cache should evict oldest entries when full."""
        cache = NonceCache(ttl=300, max_items=3)
        
        # Fill cache
        assert cache.check_and_add("nonce-1") is True
        assert cache.check_and_add("nonce-2") is True
        assert cache.check_and_add("nonce-3") is True
        
        # Add 4th item (should evict nonce-1)
        assert cache.check_and_add("nonce-4") is True
        
        # nonce-1 should now be reusable (was evicted)
        assert cache.check_and_add("nonce-1") is True


class TestAllowlist:
    """Test client allowlist validation."""
    
    def test_allowed_client(self):
        """Known client should be allowed."""
        policy = {
            "external_clients": {
                "test-client": {}
            }
        }
        
        assert is_allowed("test-client", policy) is True
    
    def test_unknown_client(self):
        """Unknown client should be rejected."""
        policy = {
            "external_clients": {
                "test-client": {}
            }
        }
        
        assert is_allowed("unknown-client", policy) is False
    
    def test_api_key_not_required(self):
        """Client without API key requirement should pass."""
        policy = {
            "external_clients": {
                "test-client": {}
            }
        }
        
        assert verify_api_key("test-client", None, policy) is True
    
    def test_api_key_valid(self):
        """Valid API key should pass verification."""
        api_key = "test-api-key"
        key_hash = hashlib.sha256(api_key.encode("utf-8")).hexdigest()
        
        policy = {
            "external_clients": {
                "test-client": {
                    "api_key_hash": f"sha256:{key_hash}"
                }
            }
        }
        
        assert verify_api_key("test-client", api_key, policy) is True
    
    def test_api_key_invalid(self):
        """Invalid API key should fail verification."""
        correct_key = "correct-key"
        wrong_key = "wrong-key"
        key_hash = hashlib.sha256(correct_key.encode("utf-8")).hexdigest()
        
        policy = {
            "external_clients": {
                "test-client": {
                    "api_key_hash": key_hash
                }
            }
        }
        
        assert verify_api_key("test-client", wrong_key, policy) is False


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
