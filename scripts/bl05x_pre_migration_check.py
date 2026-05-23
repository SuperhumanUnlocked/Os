# ---
# Header_Standard: "V1.4"
# Title: "BL-05X Pre-Cutover Migration Check"
# DocType: "Script"
# CodeType: "Tool"
# System: "Gepetto"
# Component: "Scripts.BL05X.PreMigrationCheck"
# FilePath: "scripts/bl05x_pre_migration_check.py"
# Layer: "Tooling"
# Owner: "Mirko Kubin"
# Maturity: "1 - One-shot"
# Status: "Active"
# Summary: >
#   One-shot pre-cutover verification for BL-05X. Replays the legacy
#   pending_queue.jsonl event log and exits non-zero if any request_id
#   remains in a non-terminal state (pending or approved). Run before
#   merging feature/bl-05x to master to ensure no in-flight requests
#   would be lost in the cutover.
# DocID: "f8e9d0c1b2a3456789012345678901ab"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""
BL-05X Pre-Cutover Migration Check.

Concept §3 TQ-5 mandates: before cutover, verify the legacy
pending_queue.jsonl carries zero in-flight (`pending` or `approved`)
records. If any straggler exists, the operator must resolve it via the
legacy system before merge.

Behaviour
---------
Replays the JSONL event stream into a per-request_id state machine.
Allowed transitions mirror the legacy ConfirmationHub semantics:

    (none)   --created-->          pending
    pending  --approved-->         approved
    pending  --rejected-->         rejected   (terminal)
    pending  --expired-->          expired    (terminal)
    approved --executed-->         executed   (terminal)
    approved --execution_failed--> failed     (terminal)

Records ending in `pending` or `approved` are stragglers. The script
prints them to stdout and exits 1. Otherwise it exits 0.

Usage
-----
    python scripts/bl05x_pre_migration_check.py
    python scripts/bl05x_pre_migration_check.py --queue <path>

Default queue path: <repo>/Gepetto/EC/file_service/data/pending_queue.jsonl

If the queue file does not exist, the script treats that as success
(nothing to migrate).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# Terminal-Event-Übergänge: { (current_state, event) -> next_state }
_TRANSITIONS = {
    (None, "created"): "pending",
    ("pending", "approved"): "approved",
    ("pending", "rejected"): "rejected",
    ("pending", "expired"): "expired",
    ("approved", "executed"): "executed",
    ("approved", "execution_failed"): "failed",
}

_NON_TERMINAL = {"pending", "approved"}


def _default_queue_path() -> Path:
    # scripts/bl05x_pre_migration_check.py -> <repo>/Gepetto/EC/...
    repo_root = Path(__file__).resolve().parents[1]
    return repo_root / "Gepetto" / "EC" / "file_service" / "data" / "pending_queue.jsonl"


def replay(queue_file: Path) -> dict[str, str]:
    """Replay JSONL events and return final {request_id: status} map.

    Unknown event types and malformed transitions are skipped silently
    (mirrors the legacy _load_queue tolerance - we are only interested
    in the terminal status of each request, not in audit completeness).
    """
    states: dict[str, str | None] = {}

    if not queue_file.exists():
        return {}

    with queue_file.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue

            request_id = event.get("request_id")
            event_type = event.get("event")
            if not request_id or not event_type:
                continue

            current = states.get(request_id)
            transition = (current, event_type)
            if transition in _TRANSITIONS:
                states[request_id] = _TRANSITIONS[transition]
            # Else: skip silently (orphan / invalid / duplicate)

    return {rid: state for rid, state in states.items() if state is not None}


def find_stragglers(states: dict[str, str]) -> list[tuple[str, str]]:
    """Return [(request_id, status)] for all non-terminal records."""
    return sorted(
        (rid, state) for rid, state in states.items() if state in _NON_TERMINAL
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument(
        "--queue",
        type=Path,
        default=None,
        help="Path to pending_queue.jsonl (default: repo-relative)",
    )
    args = parser.parse_args()

    queue_file = args.queue if args.queue is not None else _default_queue_path()

    if not queue_file.exists():
        print(f"[bl05x-pre-check] queue file not found: {queue_file}")
        print("[bl05x-pre-check] nothing to migrate, cutover safe")
        return 0

    states = replay(queue_file)
    stragglers = find_stragglers(states)

    if not stragglers:
        terminal_count = len(states)
        print(f"[bl05x-pre-check] queue file: {queue_file}")
        print(f"[bl05x-pre-check] {terminal_count} terminal records, 0 in-flight")
        print("[bl05x-pre-check] cutover safe")
        return 0

    print(f"[bl05x-pre-check] queue file: {queue_file}")
    print(f"[bl05x-pre-check] {len(stragglers)} in-flight record(s) - cutover BLOCKED:")
    for rid, state in stragglers:
        print(f"  {rid}  status={state}")
    print()
    print("[bl05x-pre-check] resolve stragglers via the legacy system before merge.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
