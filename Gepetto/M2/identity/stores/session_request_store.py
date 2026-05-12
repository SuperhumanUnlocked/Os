# ---
# Header_Standard: "V1.4"
# Title: "Session Request Store"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.M2.Identity.Stores.SessionRequestStore"
# FilePath: "Gepetto/M2/identity/stores/session_request_store.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Manages pending session requests for external clients.
#   Stores requests in-memory until admin approval/denial.
# Version: "1.0.0"
# DocID: "acc1000007e5f6789012345678901234567890ab"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""
Session Request Store for Access Service

Purpose: Manages pending session requests before admin approval
Lifecycle: Request created → Pending → Approved/Denied → Cleanup
Storage: In-memory (no persistence required for v1)

Request Flow:
1. External client requests read without session
2. Service creates/updates SessionRequest (idempotent)
3. Request stays in store until admin action
4. Approve → Creates active Session + removes request
5. Deny → Removes request without session
6. Expired → Auto-cleanup after 60min

Design Decisions:
- Idempotent upsert: 20x read from same client = 1 request (updated timestamp)
- No persistence: Restart clears pending requests (acceptable for v1)
- Client-ID as key: One pending request per client maximum
- Atomic operations: No race conditions between approve/deny
"""

from dataclasses import dataclass, field, asdict
from datetime import datetime, timedelta
from typing import Dict, List, Optional
import json
import os
from pathlib import Path


@dataclass
class SessionRequest:
    """
    Pending session request from external client.
    
    Attributes:
        client_id: Client identifier (e.g., 'claude_desktop')
        requested_at: Initial request timestamp (updated on repeated requests)
        source_ip: Client IP address (for audit/security)
        scopes: Requested permissions (default: ['read'])
        reason: Human-readable reason (e.g., 'MCP read operation')
        status: Request status ('pending', 'approved', 'denied', 'expired')
    """
    client_id: str
    requested_at: datetime
    source_ip: str
    scopes: List[str] = field(default_factory=lambda: ["read"])
    reason: str = "MCP read operation"
    status: str = "pending"  # pending, approved, denied, expired
    
    def to_dict(self) -> Dict:
        """Convert to JSON-serializable dict"""
        data = asdict(self)
        # Convert datetime to ISO string
        data['requested_at'] = self.requested_at.isoformat()
        return data
    
    def is_expired(self, max_age_minutes: int = 60) -> bool:
        """Check if request is older than max_age"""
        age = datetime.now() - self.requested_at
        return age > timedelta(minutes=max_age_minutes)


class SessionRequestStore:
    """
    In-memory store for pending session requests.
    
    Operations:
    - upsert(): Create or update request (idempotent)
    - list_pending(): Get all pending requests
    - approve(): Remove request and mark as approved
    - deny(): Remove request and mark as denied
    - cleanup_expired(): Remove old requests
    
    Thread-Safety: NOT thread-safe in v1 (single-threaded FastAPI ok)
    Persistence: None (restart clears store)
    """
    
    def __init__(self, max_age_minutes: int = 60, store_file: Optional[Path] = None):
        """
        Initialize request store with optional file persistence.
        
        Args:
            max_age_minutes: Requests older than this are auto-expired
            store_file: Path to JSON file for persistence (default: data/session_requests.json)
        """
        self._requests: Dict[str, SessionRequest] = {}
        self.max_age_minutes = max_age_minutes
        self.store_file = store_file or Path("data/session_requests.json")
        
        # Ensure parent directory exists
        self.store_file.parent.mkdir(parents=True, exist_ok=True)
        
        # Load existing requests from file
        self._load_from_file()
    
    def upsert(
        self,
        client_id: str,
        source_ip: str,
        scopes: Optional[List[str]] = None,
        reason: Optional[str] = None
    ) -> SessionRequest:
        """
        Create or update session request (idempotent).
        
        If request already exists for client_id, updates timestamp only.
        This prevents duplicate requests from spamming the approval queue.
        
        Args:
            client_id: Client identifier
            source_ip: Client IP address
            scopes: Requested permissions (default: ['read'])
            reason: Human-readable reason
        
        Returns:
            SessionRequest (created or updated)
        
        Example:
            # First call: Creates new request
            req1 = store.upsert('claude_desktop', '192.168.1.100')
            
            # Second call (5min later): Updates timestamp, no duplicate
            req2 = store.upsert('claude_desktop', '192.168.1.100')
            assert req1.client_id == req2.client_id
        """
        if client_id in self._requests:
            # Update existing request (refresh timestamp)
            req = self._requests[client_id]
            req.requested_at = datetime.now()
            req.source_ip = source_ip  # Update IP (might change)
            req.status = "pending"  # Reset if was denied/expired
        else:
            # Create new request
            req = SessionRequest(
                client_id=client_id,
                requested_at=datetime.now(),
                source_ip=source_ip,
                scopes=scopes or ["read"],
                reason=reason or "MCP read operation",
                status="pending"
            )
            self._requests[client_id] = req
        
        # Persist to file
        self._save_to_file()
        
        return req
    
    def list_pending(self) -> List[SessionRequest]:
        """
        Get all pending session requests.
        
        Reloads from file to catch changes from other processes (MCP).
        
        Returns:
            List of SessionRequest objects with status='pending'
        
        Note: Expired requests are NOT filtered here (use cleanup_expired)
        """
        # Reload from file (multi-process sync)
        self._load_from_file()
        
        return [
            req for req in self._requests.values()
            if req.status == "pending"
        ]
    
    def get(self, client_id: str) -> Optional[SessionRequest]:
        """
        Get specific session request.
        
        Reloads from file to catch changes from other processes (MCP).
        
        Args:
            client_id: Client identifier
        
        Returns:
            SessionRequest if exists, None otherwise
        """
        # Reload from file (multi-process sync)
        self._load_from_file()
        
        return self._requests.get(client_id)
    
    def approve(self, client_id: str) -> Optional[SessionRequest]:
        """
        Approve session request and remove from store.
        
        Atomic operation: Returns request ONLY if status is 'pending'.
        After approval, caller should create active Session.
        
        Args:
            client_id: Client identifier
        
        Returns:
            SessionRequest if approved, None if not found or not pending
        
        Example:
            req = store.approve('claude_desktop')
            if req:
                session_id = session_manager.create_session(req.client_id)
                audit_log(f"Session approved: {session_id}")
        """
        req = self._requests.pop(client_id, None)
        
        if req and req.status == "pending":
            req.status = "approved"
            # Persist to file
            self._save_to_file()
            return req
        
        # Request not found or already processed
        return None
    
    def deny(self, client_id: str) -> bool:
        """
        Deny session request and remove from store.
        
        Args:
            client_id: Client identifier
        
        Returns:
            True if request was denied, False if not found
        
        Example:
            if store.deny('claude_desktop'):
                audit_log("Session request denied")
        """
        req = self._requests.pop(client_id, None)
        
        if req:
            req.status = "denied"
            # Persist to file
            self._save_to_file()
            return True
        
        return False
    
    def cleanup_expired(self) -> int:
        """
        Remove expired requests from store.
        
        Should be called periodically (e.g., every 5min).
        
        Returns:
            Number of requests cleaned up
        
        Example:
            # In background task or startup
            cleaned = store.cleanup_expired()
            if cleaned > 0:
                logger.info(f"Cleaned {cleaned} expired session requests")
        """
        now = datetime.now()
        max_age = timedelta(minutes=self.max_age_minutes)
        
        expired_ids = [
            client_id for client_id, req in self._requests.items()
            if (now - req.requested_at) > max_age
        ]
        
        for client_id in expired_ids:
            req = self._requests.pop(client_id)
            req.status = "expired"
        
        if expired_ids:
            # Persist to file
            self._save_to_file()
        
        return len(expired_ids)
    
    def clear(self) -> int:
        """
        Clear all requests (for testing or admin override).
        
        Returns:
            Number of requests cleared
        """
        count = len(self._requests)
        self._requests.clear()
        return count
    
    def count(self) -> int:
        """Get total number of pending requests"""
        return len([r for r in self._requests.values() if r.status == "pending"])
    
    def _load_from_file(self) -> None:
        """
        Load session requests from JSON file.
        
        Gracefully handles missing file (starts empty).
        Logs warning on corrupted JSON.
        """
        if not self.store_file.exists():
            # Normal - first run or after cleanup
            # IMPORTANT: Clear memory to avoid stale data!
            self._requests = {}
            return
        
        try:
            with open(self.store_file, 'r', encoding='utf-8') as f:
                data = json.load(f)
            
            # Reconstruct SessionRequest objects
            for client_id, req_data in data.items():
                # Parse ISO datetime
                requested_at = datetime.fromisoformat(req_data['requested_at'])
                
                self._requests[client_id] = SessionRequest(
                    client_id=req_data['client_id'],
                    requested_at=requested_at,
                    source_ip=req_data['source_ip'],
                    scopes=req_data['scopes'],
                    reason=req_data['reason'],
                    status=req_data['status']
                )
        
        except json.JSONDecodeError as e:
            # Corrupted file - log warning and start fresh
            print(f"Warning: Corrupted session_requests.json, starting fresh: {e}")
            self._requests = {}
        
        except Exception as e:
            # Other errors (permissions, etc.) - fail loud
            raise RuntimeError(f"Failed to load session requests from {self.store_file}: {e}")
    
    def _save_to_file(self) -> None:
        """
        Save session requests to JSON file atomically.
        
        Uses tmp → rename pattern for atomic write (Windows-safe).
        
        Error Handling:
        - Fails loud on write errors (governance-critical!)
        - Atomic: Either full write or no change
        """
        # Convert to JSON-serializable dict
        data = {
            client_id: req.to_dict()
            for client_id, req in self._requests.items()
        }
        
        # Write to temp file first
        tmp_path = self.store_file.with_suffix('.tmp')
        
        try:
            with open(tmp_path, 'w', encoding='utf-8') as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
                f.flush()  # Ensure written to disk
                os.fsync(f.fileno())  # Force OS flush
            
            # Atomic replace (Windows-safe since Python 3.3)
            os.replace(tmp_path, self.store_file)
        
        except Exception as e:
            # Cleanup temp file on error
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except:
                    pass
            
            # Fail loud - this is governance-critical!
            raise RuntimeError(f"Failed to save session requests to {self.store_file}: {e}")


# Export
__all__ = ['SessionRequest', 'SessionRequestStore']
