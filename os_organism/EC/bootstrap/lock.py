"""Campaign lock — cutover re-export of the single lifecycle mutation guard.

The implementation was promoted to `os_organism.EC.mainhost_lifecycle.guard`.
This module keeps the START import path and the lock filename stable so
START and STOP/RESTART contend on one file. There is no second lock.
"""

from __future__ import annotations

from os_organism.EC.mainhost_lifecycle.guard import (
    LOCK_FILENAME,
    CampaignLock,
    GuardReason,
    HolderVerdict,
    LifecycleGuard,
    LockHolder,
    LockOutcome,
    classify_holder,
    holder_is_live,
    process_is_live,
    process_start_marker,
)

__all__ = [
    "LOCK_FILENAME",
    "CampaignLock",
    "GuardReason",
    "HolderVerdict",
    "LifecycleGuard",
    "LockHolder",
    "LockOutcome",
    "classify_holder",
    "holder_is_live",
    "process_is_live",
    "process_start_marker",
]
