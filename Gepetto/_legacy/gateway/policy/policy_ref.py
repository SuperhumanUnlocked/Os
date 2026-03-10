"""
---
Header_Standard: "V1.4"
Title: "Policy Reference Container with Atomic Swap"
DocType: "Code"
System: "Gepetto"
Component: "Gepetto.Gateway.PolicyRef"
FilePath: "Gepetto/System/gateway/policy/policy_ref.py"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Draft"
Summary: "Thread-safe atomic reference container for Policy objects. Supports lock-free reads and atomic swaps for hot-reload. Process-wide singleton with swap callbacks."
DocID: "9c8b7a6d-5e4f-3a2b-1c0d-9e8f7a6b5c4d"
Visibility: "Visible"
Calls: ["Gepetto.Gateway.PolicySchema"]
DependsOn: []
---

Policy Reference Container with Atomic Swap

Thread-safety:
- Reads are lock-free (single reference read is atomic in CPython)
- Writes use threading.Lock for safety and future extensibility
- Process-wide singleton ensures all tasks see same policy

Design:
- Simple class with __slots__ for minimal overhead
- Write lock protects set() for future side effects (metrics, logging)
- Immutable Policy objects prevent mutation races
- Optional swap callback for metrics/logging integration
"""

import threading
from typing import Callable, Optional

from .schema import Policy


__all__ = ["init_policy_ref", "get_policy_ref", "is_ready", "get_required"]


class _AtomicPolicyRef:
    """
    Atomic reference container for Policy objects.
    
    Thread-safe for concurrent reads and atomic writes.
    Reads are lock-free, writes use a lock for safety.
    
    Internal implementation class - use module-level functions instead.
    """
    __slots__ = ("_policy", "_lock")
    
    def __init__(self, initial: Optional[Policy] = None):
        """
        Initialize PolicyRef with optional initial policy.
        
        Args:
            initial: Initial Policy object (None = not yet loaded)
        """
        self._policy: Optional[Policy] = initial
        self._lock = threading.Lock()
    
    def get(self) -> Optional[Policy]:
        """
        Get current policy snapshot (thread-safe, lock-free).
        
        Returns:
            Current Policy object or None if not yet loaded
        """
        return self._policy
    
    def get_required(self) -> Policy:
        """
        Get current policy, raise if not loaded (cold-start guard).
        
        Returns:
            Current Policy object
            
        Raises:
            RuntimeError: If policy not yet loaded
        """
        policy = self._policy
        if policy is None:
            raise RuntimeError("Policy not loaded (cold start)")
        return policy
    
    def set(self, policy: Policy, on_swap: Optional[Callable] = None) -> None:
        """
        Atomically swap to new policy (thread-safe).
        
        Write lock protects against races and provides extension point
        for future side effects (metrics, logging).
        
        Args:
            policy: New Policy object to activate
            on_swap: Optional callback(old_policy, new_policy) for side effects
            
        Raises:
            TypeError: If policy is not a Policy instance
            
        Note:
            on_swap exceptions are logged but don't fail the swap
        """
        if not isinstance(policy, Policy):
            raise TypeError(f"Expected Policy, got {type(policy).__name__}")
        
        with self._lock:
            old_policy = self._policy
            self._policy = policy
        
        # Execute swap callback outside lock (non-critical path)
        if on_swap is not None:
            try:
                on_swap(old_policy, policy)
            except Exception:
                # Log error but don't fail the swap
                # TODO: Add logging when logger available
                pass
    
    def is_loaded(self) -> bool:
        """Check if policy has been loaded at least once"""
        return self._policy is not None


# Global singleton instance
_ref: Optional[_AtomicPolicyRef] = None
_ref_lock = threading.Lock()


def init_policy_ref(initial: Optional[Policy] = None) -> _AtomicPolicyRef:
    """
    Initialize global PolicyRef (called once in server.py startup).
    
    Idempotent: Multiple calls with None are safe.
    Allows late initialization: init_policy_ref(None) followed by
    init_policy_ref(policy) will set the policy on second call.
    Guards against accidental re-initialization with different policy.
    
    Args:
        initial: Optional initial policy
        
    Returns:
        Initialized PolicyRef instance
        
    Raises:
        RuntimeError: If already initialized with different policy
    """
    global _ref
    
    with _ref_lock:
        if _ref is None:
            _ref = _AtomicPolicyRef(initial)
            return _ref
        
        # Idempotent: init with None always returns existing ref
        if initial is None:
            return _ref
        
        # Late initialization: allow setting if currently None
        existing = _ref.get()
        if existing is None:
            _ref.set(initial)
            return _ref
        
        # Forbid silent overwrite with different policy
        if existing is not initial:
            raise RuntimeError(
                "PolicyRef already initialized with different policy"
            )
        
        return _ref


def get_policy_ref() -> _AtomicPolicyRef:
    """
    Get global PolicyRef instance.
    
    Returns:
        Global PolicyRef singleton
        
    Raises:
        RuntimeError: If not initialized (server startup incomplete)
    """
    ref = _ref
    if ref is None:
        raise RuntimeError("PolicyRef not initialized - server startup incomplete")
    return ref


def is_ready() -> bool:
    """
    Fast check if policy is loaded and ready.
    
    Use for cold-start guards in route handlers.
    
    Returns:
        True if policy loaded, False otherwise
    """
    ref = _ref
    return ref is not None and ref.is_loaded()


def get_required() -> Policy:
    """
    Get current policy, raise if not loaded (convenience wrapper).
    
    Returns:
        Current Policy object
        
    Raises:
        RuntimeError: If policy not yet loaded
    """
    return get_policy_ref().get_required()


def _reset_for_tests() -> None:
    """Reset global singleton (TESTS ONLY).
    
    WARNING: Not exported in __all__. Import explicitly in tests.
    Prevents double-registration errors in pytest.
    """
    global _ref
    with _ref_lock:
        _ref = None
