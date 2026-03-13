"""
---
Header_Standard: "V1.4"
Title: "Replay Attack Protection"
DocType: "Code"
System: "Gepetto"
Component: "Gepetto.Gateway.Auth.Replay"
FilePath: "Gepetto/System/gateway/auth/replay.py"
Layer: "Validation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: "LRU nonce cache with TTL for replay attack prevention."
DocID: "gw-auth-replay-001"
Visibility: "Visible"
Calls: []
DependsOn: []
---
"""

"""
Purpose: Maintain LRU cache of seen nonces with TTL to prevent replay attacks
Run: Instantiated once at Gateway startup, checked per request
Dependencies: time, collections.OrderedDict (Python stdlib)
Error handling: Returns False for duplicate nonces, auto-purges expired entries
"""

import time
from collections import OrderedDict


class NonceCache:
    """
    LRU cache for tracking used nonces with automatic expiration.
    
    Prevents replay attacks by ensuring each nonce is used exactly once
    within its TTL window.
    """
    
    def __init__(self, ttl: int = 300, max_items: int = 5000):
        """
        Initialize nonce cache.
        
        Args:
            ttl: Time-to-live in seconds (default: 5 minutes)
            max_items: Maximum cache size before LRU eviction (default: 5000)
        """
        self.ttl = ttl
        self.max = max_items
        self.store = OrderedDict()
    
    def check_and_add(self, nonce: str) -> bool:
        """
        Check if nonce is unused and add it to cache.
        
        Args:
            nonce: Unique nonce string from request
            
        Returns:
            True if nonce was unused (now added), False if duplicate
        """
        now = time.time()
        
        # Purge expired entries
        for key, timestamp in list(self.store.items()):
            if now - timestamp > self.ttl:
                self.store.pop(key, None)
            else:
                break  # OrderedDict maintains insertion order
        
        # Check for duplicate
        if nonce in self.store:
            return False
        
        # Add new nonce
        self.store[nonce] = now
        
        # LRU eviction if needed
        if len(self.store) > self.max:
            self.store.popitem(last=False)
        
        return True
