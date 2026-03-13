"""
---
Header_Standard: "V1.4"
Title: "Two-Phase Token Budget Manager"
DocType: "Code"
CodeType: "Module"
System: "Gepetto"
Component: "Gepetto.Security.Gateway.Budget"
FilePath: "Gepetto/System/gateway/policy/budget.py"
Layer: "Orchestration"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Review"
Status: "Active"
Summary: "In-memory two-phase token budget tracker with hourly+daily limits, reserve/confirm/rollback, and lazy cleanup. Race-safe with asyncio.Lock."
DocID: "wp4s2-budget-manager"
Visibility: "Visible"
Calls: ["Gepetto.Security.Gateway.Policy"]
DependsOn: []
---
"""

"""Two-phase token budget manager with hourly and daily limits.

Provides race-safe budget tracking with:
- Reserve → Confirm/Rollback pattern
- Hourly + Daily limit enforcement
- Lazy cleanup of expired reservations
- Smart feedback (X-RateLimit headers + JSON body)
- PolicyRef integration (hot-reload ready)

Example:
    budget = TokenBudget()  # Reads from PolicyRef
    
    # Reserve before WorkerBee call
    ok, meta = await budget.reserve("claude", 1000)
    if not ok:
        return JSONResponse(meta, status_code=429)
    
    # Call WorkerBee
    response = await workerbee_client.query(...)
    
    # Confirm with actual usage
    await budget.confirm(meta["reservation_id"], response["tokens_used"])
"""

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Dict, Tuple, Optional
from uuid import uuid4

__version__ = "1.0.0"

__all__ = ["TokenBudget"]


class TokenBudget:
    """Two-phase token budget manager with hourly+daily limits.
    
    Thread-safe via asyncio.Lock for concurrent requests.
    Automatically cleans up old windows and expired reservations.
    """
    
    def __init__(self, reserve_ttl_sec: int = 120):
        """Initialize budget manager with PolicyRef integration.
        
        Args:
            reserve_ttl_sec: Reservation expiry timeout (default: 120s)
            
        Raises:
            PolicyNotReadyError: If policy not yet loaded by watcher
        """
        from .helpers import get_active_policy, PolicyNotReadyError
        
        # Validate policy is ready
        _ = get_active_policy()  # Raises if not ready
        
        self._ttl = reserve_ttl_sec
        self._lock = asyncio.Lock()
        
        # Hourly windows: {client:YYYYMMDDHH -> used_tokens}
        self._hourly_windows: Dict[str, int] = {}
        
        # Daily windows: {client:YYYYMMDD -> used_tokens}
        self._daily_windows: Dict[str, int] = {}
        
        # Active reservations: {reservation_id -> {client, max_tokens, expires_at}}
        self._reservations: Dict[str, Dict] = {}
    
    async def reserve(self, client_id: str, max_tokens: int) -> Tuple[bool, Dict]:
        """Reserve tokens before WorkerBee call.
        
        Checks both hourly and daily limits. If either would be exceeded,
        returns detailed rate limit info. Otherwise creates reservation.
        
        Args:
            client_id: Client identifier
            max_tokens: Maximum tokens for this request
            
        Returns:
            (success, metadata)
            If success=True: metadata contains reservation_id + remaining limits
            If success=False: metadata contains rate limit details + suggestion
        """
        async with self._lock:
            self._lazy_cleanup()
            
            hourly_key = self._current_hourly_key(client_id)
            daily_key = self._current_daily_key(client_id)
            
            hourly_used = self._hourly_windows.get(hourly_key, 0)
            daily_used = self._daily_windows.get(daily_key, 0)
            
            hourly_limit = self._limit_for(client_id, "hourly")
            daily_limit = self._limit_for(client_id, "daily")
            
            # Check hourly limit
            if hourly_used + max_tokens > hourly_limit:
                return False, self._limit_meta(client_id, hourly_used, daily_used, "hourly")
            
            # Check daily limit
            if daily_used + max_tokens > daily_limit:
                return False, self._limit_meta(client_id, hourly_used, daily_used, "daily")
            
            # Create reservation
            rid = str(uuid4())
            expires = datetime.now(timezone.utc) + timedelta(seconds=self._ttl)
            self._reservations[rid] = {
                "client": client_id,
                "max_tokens": max_tokens,
                "expires_at": expires
            }
            
            # Reserve budget
            self._hourly_windows[hourly_key] = hourly_used + max_tokens
            self._daily_windows[daily_key] = daily_used + max_tokens
            
            meta = self._limit_meta(client_id, hourly_used + max_tokens, daily_used + max_tokens, None)
            meta["reservation_id"] = rid
            
            return True, meta
    
    async def confirm(self, reservation_id: str, actual_tokens: int) -> None:
        """Confirm reservation with actual token usage.
        
        Releases the reserved amount and books the actual usage.
        If reservation not found (already rolled back or expired), silently succeeds.
        
        Args:
            reservation_id: ID from reserve() call
            actual_tokens: Actual tokens used by WorkerBee
        """
        async with self._lock:
            r = self._reservations.pop(reservation_id, None)
            if not r:
                return  # Already rolled back or expired
            
            hourly_key = self._current_hourly_key(r["client"])
            daily_key = self._current_daily_key(r["client"])
            
            reserved = r["max_tokens"]
            actual = max(0, min(actual_tokens, reserved))
            
            # Step 1: Release reservation
            self._hourly_windows[hourly_key] = max(0, 
                self._hourly_windows.get(hourly_key, 0) - reserved)
            self._daily_windows[daily_key] = max(0,
                self._daily_windows.get(daily_key, 0) - reserved)
            
            # Step 2: Book actual usage
            self._hourly_windows[hourly_key] = self._hourly_windows.get(hourly_key, 0) + actual
            self._daily_windows[daily_key] = self._daily_windows.get(daily_key, 0) + actual
    
    async def rollback(self, reservation_id: str) -> None:
        """Rollback reservation on error.
        
        Releases reserved budget without booking any usage.
        If reservation not found, silently succeeds.
        
        Args:
            reservation_id: ID from reserve() call
        """
        async with self._lock:
            r = self._reservations.pop(reservation_id, None)
            if not r:
                return  # Already confirmed or expired
            
            hourly_key = self._current_hourly_key(r["client"])
            daily_key = self._current_daily_key(r["client"])
            
            # Release reservation
            self._hourly_windows[hourly_key] = max(0,
                self._hourly_windows.get(hourly_key, 0) - r["max_tokens"])
            self._daily_windows[daily_key] = max(0,
                self._daily_windows.get(daily_key, 0) - r["max_tokens"])
    
    def _lazy_cleanup(self) -> None:
        """Remove old windows and expired reservations.
        
        Called under lock before every reserve() operation.
        Cleans up:
        - Hourly windows older than current hour
        - Daily windows older than current day
        - Expired reservations (and reclaims their budget)
        """
        now = datetime.now(timezone.utc)
        current_hour = now.strftime('%Y%m%d%H')
        current_day = now.strftime('%Y%m%d')
        
        # Drop old hourly windows
        self._hourly_windows = {
            k: v for k, v in self._hourly_windows.items()
            if k.split(':', 1)[1] == current_hour
        }
        
        # Drop old daily windows
        self._daily_windows = {
            k: v for k, v in self._daily_windows.items()
            if k.split(':', 1)[1] == current_day
        }
        
        # Reclaim expired reservations
        expired = []
        for rid, r in self._reservations.items():
            if r["expires_at"] <= now:
                hourly_key = self._current_hourly_key(r["client"])
                daily_key = self._current_daily_key(r["client"])
                
                # Give budget back
                self._hourly_windows[hourly_key] = max(0,
                    self._hourly_windows.get(hourly_key, 0) - r["max_tokens"])
                self._daily_windows[daily_key] = max(0,
                    self._daily_windows.get(daily_key, 0) - r["max_tokens"])
                
                expired.append(rid)
        
        for rid in expired:
            del self._reservations[rid]
    
    def _current_hourly_key(self, client_id: str) -> str:
        """Get current hourly window key (client:YYYYMMDDHH)."""
        now = datetime.now(timezone.utc)
        return f"{client_id}:{now.strftime('%Y%m%d%H')}"
    
    def _current_daily_key(self, client_id: str) -> str:
        """Get current daily window key (client:YYYYMMDD)."""
        now = datetime.now(timezone.utc)
        return f"{client_id}:{now.strftime('%Y%m%d')}"
    
    def _limit_for(self, client_id: str, limit_type: str) -> int:
        """Get limit for client (hourly or daily) from PolicyRef.
        
        Uses policy loader functions with fallback chain:
        client-specific → level-based → default
        
        Args:
            client_id: Client identifier
            limit_type: "hourly" or "daily"
            
        Returns:
            Token limit as integer
        """
        from . import get_hourly_limit, get_daily_limit
        from .helpers import get_active_policy
        
        policy = get_active_policy()
        
        if limit_type == "hourly":
            return get_hourly_limit(policy, client_id)
        elif limit_type == "daily":
            return get_daily_limit(policy, client_id)
        else:
            raise ValueError(f"Unknown limit_type: {limit_type}")
    
    def _limit_meta(
        self,
        client_id: str,
        hourly_used: int,
        daily_used: int,
        blocked_by: Optional[str]
    ) -> Dict:
        """Generate rate limit metadata for response from PolicyRef.
        
        Provides detailed info for both hourly and daily limits,
        including remaining tokens and reset times.
        
        Args:
            client_id: Client identifier
            hourly_used: Current hourly usage
            daily_used: Current daily usage
            blocked_by: "hourly", "daily", or None (if not blocked)
            
        Returns:
            Metadata dict with tokens, window, suggestion
        """
        from . import get_hourly_limit, get_daily_limit
        from .helpers import get_active_policy
        
        policy = get_active_policy()
        hourly_limit = get_hourly_limit(policy, client_id)
        daily_limit = get_daily_limit(policy, client_id)
        
        now = datetime.now(timezone.utc)
        
        # Calculate reset times
        hourly_reset = (now.replace(minute=0, second=0, microsecond=0) 
                        + timedelta(hours=1))
        daily_reset = (now.replace(hour=0, minute=0, second=0, microsecond=0)
                       + timedelta(days=1))
        
        meta = {
            "tokens": {
                "hourly_limit": hourly_limit,
                "hourly_used": hourly_used,
                "hourly_remaining": max(0, hourly_limit - hourly_used),
                "daily_limit": daily_limit,
                "daily_used": daily_used,
                "daily_remaining": max(0, daily_limit - daily_used)
            },
            "window": {
                "hourly_reset_at": hourly_reset.isoformat().replace("+00:00", "Z"),
                "hourly_reset_in_sec": int((hourly_reset - now).total_seconds()),
                "daily_reset_at": daily_reset.isoformat().replace("+00:00", "Z"),
                "daily_reset_in_sec": int((daily_reset - now).total_seconds())
            }
        }
        
        # Add error info if blocked
        if blocked_by:
            meta["error"] = "RATE_LIMIT"
            meta["blocked_by"] = blocked_by
            meta["message"] = f"{'Hourly' if blocked_by == 'hourly' else 'Daily'} token limit exceeded."
            meta["suggestion"] = "Reduce prompt length or wait for limit reset."
        
        return meta
    
    def get_usage(self, client_id: str) -> Dict[str, int]:
        """Get current usage for client (for rate-limit headers).
        
        Returns dict with: hourly_limit, hourly_used, hourly_remaining,
                           daily_limit, daily_used, daily_remaining
        
        This is a synchronous helper for generating X-RateLimit-* headers
        in successful responses. Unlike reserve(), this doesn't modify state.
        
        Args:
            client_id: Client identifier
            
        Returns:
            Dict with 6 keys: hourly_limit, hourly_used, hourly_remaining,
                              daily_limit, daily_used, daily_remaining
        """
        hourly_key = self._current_hourly_key(client_id)
        daily_key = self._current_daily_key(client_id)
        
        hourly_used = self._hourly_windows.get(hourly_key, 0)
        daily_used = self._daily_windows.get(daily_key, 0)
        
        hourly_limit = self._limit_for(client_id, "hourly")
        daily_limit = self._limit_for(client_id, "daily")
        
        return {
            "hourly_limit": hourly_limit,
            "hourly_used": hourly_used,
            "hourly_remaining": max(0, hourly_limit - hourly_used),
            "daily_limit": daily_limit,
            "daily_used": daily_used,
            "daily_remaining": max(0, daily_limit - daily_used)
        }
