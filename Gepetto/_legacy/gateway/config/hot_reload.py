"""
---
Header_Standard: "V1.4"
Title: "Policy Hot-Reload Watcher"
DocType: "Code"
System: "Gepetto"
Component: "Gepetto.Gateway.HotReload"
FilePath: "Gepetto/System/gateway/config/hot_reload.py"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Draft"
Summary: "Async watcher for trust_policy.json with validation and atomic policy swap. 5s interval, mtime+size+sha256 change detection."
DocID: "e3b0c442-98fc-1c14-9afc-1649b934ca49"
Visibility: "Visible"
Calls: ["Gepetto.Gateway.PolicySchema", "Gepetto.Gateway.PolicyRef", "Gepetto.Gateway.Observability.Metrics"]
DependsOn: []
---

Async watcher for trust_policy.json:
- 5s interval (configurable via POLICY_WATCH_INTERVAL_S env)
- Change detection: mtime+size fast gate, then sha256 content hash
- Swap rules: revision must increase (monotonic)
- Structured logging + Prometheus metrics
- FastAPI lifespan integration

Usage:
    await start_policy_watcher(path="config/trust_policy.json", interval_s=5)
    # ... app runs ...
    await stop_policy_watcher()
"""

import asyncio
import json
import logging
import os
from contextlib import suppress
from hashlib import sha256
from json import JSONDecodeError
from typing import Optional, Tuple

from Gepetto.System.gateway.policy.schema import validate_policy, PolicyValidationError
from Gepetto.System.gateway.policy.policy_ref import get_policy_ref, init_policy_ref
from Gepetto.System.gateway.observability.metrics import (
    inc_policy_reload,
    set_policy_revision,
    set_policy_version,
    inc_policy_deprecation,
)

logger = logging.getLogger(__name__)

# Configuration constants
_MAX_BYTES = int(os.getenv("POLICY_MAX_BYTES", str(1024 * 1024)))  # 1 MiB default

# Concurrency control (serialize tick operations)
_TICK_LOCK = asyncio.Lock()

# Module state (single watcher task per process)
_STATE = {
    "running": False,
    "task": None,  # type: Optional[asyncio.Task]
    "last_sig": None,  # type: Optional[Tuple[int, int, str]]  # (mtime_ns, size, sha256_hex)
    "path": None,  # type: Optional[str]
    "interval_s": 5,
}


def _resolve_default_path() -> str:
    """Resolve default trust_policy.json path.
    
    Priority:
    1. ENV POLICIES_DIR if set
    2. Same directory as this file (gateway/config/)
    
    Returns:
        Absolute path to trust_policy.json
    """
    base = os.environ.get("POLICIES_DIR") or os.path.dirname(__file__)
    return os.path.abspath(os.path.join(base, "trust_policy.json"))


async def start_policy_watcher(
    path: Optional[str] = None, interval_s: Optional[int] = None
) -> None:
    """Start policy file watcher background task.
    
    Idempotent: Multiple calls are safe (no-op if already running).
    Initial load attempt happens on first tick inside watch loop.
    
    Args:
        path: Path to trust_policy.json (default: resolved via POLICIES_DIR env)
        interval_s: Check interval in seconds (default: POLICY_WATCH_INTERVAL_S env or 5, min: 1)
    
    Note:
        Does not block. Watcher runs in background asyncio task.
        Use stop_policy_watcher() to cleanly shut down.
    """
    if _STATE["running"]:
        logger.warning("policy_watcher_already_running")
        return

    # Initialize PolicyRef if not already done (idempotent)
    try:
        _ = get_policy_ref()
    except RuntimeError:
        init_policy_ref()  # Create empty ref

    _STATE["running"] = True
    _STATE["path"] = path or _resolve_default_path()
    
    # Resolve interval: parameter > env > default
    if interval_s is None:
        interval_s = float(os.getenv("POLICY_WATCH_INTERVAL_S", "5.0"))
    _STATE["interval_s"] = max(0.05, float(interval_s))  # Min 50ms for tests
    _STATE["last_sig"] = None  # Reset signature on start

    logger.info(
        "policy_watcher_starting",
        extra={
            "path": _STATE["path"],
            "interval_s": _STATE["interval_s"],
        },
    )

    # Start background task
    _STATE["task"] = asyncio.create_task(_watch_loop(), name="policy_watcher")


async def stop_policy_watcher() -> None:
    """Stop policy watcher background task.
    
    Cancels task cleanly and waits for graceful shutdown.
    Idempotent: Multiple calls are safe.
    Robust: Handles closed event loops gracefully.
    """
    task = _STATE.get("task")
    _STATE["running"] = False

    if not task:
        _STATE["task"] = None
        return

    # Try to cancel cleanly; ignore closed loops
    try:
        if not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError, RuntimeError):
                await task
    except RuntimeError:
        pass  # Event loop already closed (Windows tests)
    finally:
        _STATE["task"] = None

    logger.info("policy_watcher_stopped")


async def force_reload() -> bool:
    """Force immediate policy reload check (skips sleep).
    
    Useful for testing or manual triggers via admin endpoint.
    Serialized with regular watch loop via _TICK_LOCK.
    
    Returns:
        True if policy was swapped, False if skipped/failed
    """
    logger.info("policy_force_reload_triggered")
    return await _tick_once()


def get_current_signature() -> Optional[Tuple[int, int, str]]:
    """Get current policy file signature.
    
    Returns:
        Tuple of (mtime_ns, size, sha256_hex) or None if not yet loaded
    """
    return _STATE["last_sig"]


def _reset_for_tests() -> None:
    """Hard reset of watcher state (TESTS ONLY).
    
    WARNING: Only for test isolation. Clears all module state.
    Not exported in __all__.
    """
    _STATE["running"] = False
    _STATE["task"] = None
    _STATE["last_sig"] = None
    _STATE["path"] = None
    _STATE["interval_s"] = 5


async def _watch_loop() -> None:
    """Main watcher loop (runs until cancelled).
    
    Checks policy file every interval_s seconds.
    Gracefully handles CancelledError on shutdown.
    Serialized with force_reload() via _TICK_LOCK.
    """
    try:
        while _STATE["running"]:
            await _tick_once()
            await asyncio.sleep(_STATE["interval_s"])
    except asyncio.CancelledError:
        logger.debug("policy_watcher_cancelled")
        return


async def _tick_once() -> bool:
    """Single policy check iteration (serialized via lock).
    
    Serializes with force_reload() and watch loop to prevent races.
    Delegates to _tick_once_locked() for actual work.
    
    Returns:
        True if policy was swapped, False if skipped/failed
    """
    async with _TICK_LOCK:
        return await _tick_once_locked()


async def _tick_once_locked() -> bool:
    """Single policy check iteration (lock already held).
    
    Change detection flow:
    1. Fast gate: mtime+size unchanged → skip
    2. Read file bytes → sha256 hash
    3. Hash unchanged → skip (touch mtime/size only)
    4. Parse JSON → validate_policy()
    5. Check revision rules → swap or reject
    
    Returns:
        True if policy was swapped, False if skipped/failed
    """
    path = _STATE["path"]

    try:
        # Step 1: Stat file (fast gate)
        st = os.stat(path)
        mtime_ns, size = st.st_mtime_ns, st.st_size

        # Failsafe: Reject files > configured max
        if size > _MAX_BYTES:
            inc_policy_reload("validation_error")
            logger.error(
                "policy_file_too_large",
                extra={"size": size, "limit": _MAX_BYTES, "path": path},
            )
            return False

        # Fast gate: mtime+size unchanged → skip
        fast_sig = (mtime_ns, size)
        last = _STATE["last_sig"]
        if last and fast_sig[:2] == last[:2]:
            return False  # No change detected

        # Step 2: Read file bytes
        with open(path, "rb") as f:
            raw = f.read()

        # Step 3: Content hash
        h = sha256(raw).hexdigest()
        if last and h == last[2]:
            # Content unchanged, only mtime/size touched (e.g., editor save without edit)
            _STATE["last_sig"] = (mtime_ns, size, h)
            return False

        # Step 4: Parse JSON
        data = json.loads(raw)

        # Step 5: Validate policy schema
        new = validate_policy(data)

        # Step 6: Check swap rules
        ref = get_policy_ref()
        cur = ref.get()

        if cur is None or new.revision > cur.revision:
            # Swap allowed: first load OR revision increased
            ref.set(new)
            _STATE["last_sig"] = (mtime_ns, size, h)

            # Update metrics
            set_policy_revision(new.revision)
            set_policy_version(new.version)
            for key in new.deprecated_keys:
                inc_policy_deprecation(key)
            inc_policy_reload("ok")

            # Structured logging
            logger.info(
                "policy_reload_ok",
                extra={
                    "revision": new.revision,
                    "version": new.version,
                    "clients": len(new.clients),
                    "models_enabled": sum(
                        1 for v in new.model_allowlist.values() if v
                    ),
                },
            )
            return True

        elif new.revision == cur.revision:
            # Same revision, different content → Warning
            inc_policy_reload("revision_not_bumped")
            logger.warning(
                "policy_revision_not_bumped",
                extra={"revision": new.revision, "hash_prefix": h[:8]},
            )
            _STATE["last_sig"] = (mtime_ns, size, h)  # Update sig to avoid re-warnings
            return False

        else:
            # new.revision < cur.revision → Downgrade blocked
            inc_policy_reload("downgrade_blocked")
            logger.error(
                "policy_downgrade_blocked",
                extra={"current_revision": cur.revision, "new_revision": new.revision},
            )
            return False

    except FileNotFoundError:
        inc_policy_reload("io_error")
        logger.error("policy_file_missing", extra={"path": path})
        return False

    except JSONDecodeError as e:
        inc_policy_reload("json_error")
        logger.error(
            "policy_json_error",
            extra={"json_line": getattr(e, "lineno", None), "path": path},
        )
        return False

    except PolicyValidationError as e:
        inc_policy_reload("validation_error")
        logger.error(
            "policy_validation_failed",
            extra={"field": e.field, "reason": e.reason, "value": e.value, "path": path},
        )
        return False

    except Exception:
        inc_policy_reload("unknown_error")
        logger.exception("policy_unknown_error", extra={"path": path})
        return False
