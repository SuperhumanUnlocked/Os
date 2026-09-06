# ---
# Header_Standard: "V1.4"
# Title: "Bootstrap Campaign Lock"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.Bootstrap.Lock"
# FilePath: "Gepetto/EC/bootstrap/lock.py"
# Layer: "Execution"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Cutover facade: the campaign lock is the MainHost lifecycle mutation guard.
#   Implementation lives in Gepetto.EC.mainhost_lifecycle.guard; the contention
#   path remains <logs_dir>/bootstrap-campaign.lock.
# DocID: "ec-bootstrap-lock-001"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.MainHostLifecycle.Guard"]
# DependsOn: ["pip:psutil"]
# ---

"""Campaign lock — cutover re-export of the single lifecycle mutation guard.

The implementation was promoted to `Gepetto.EC.mainhost_lifecycle.guard`.
This module keeps the START import path and the lock filename stable so a
running bootstrap campaign and a new lifecycle mutation contend on one file.
There is no second lock implementation.
"""

from __future__ import annotations

from Gepetto.EC.mainhost_lifecycle.guard import (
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
