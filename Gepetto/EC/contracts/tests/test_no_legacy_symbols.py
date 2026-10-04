"""No BL-165-retired symbol comes back (BL-165 AP-6).

BL-165 moved the permission decision into the M2 capability gate and
retired the two-flag approval model, EC's own access decision, the
hand-written MCP dispatch table, the catalog's `toolset` label and the
Worker allowlist reader. This guard greps every tracked or new text file
under ``Gepetto/`` for those names and fails on any hit outside the explicit
exceptions -- history that must keep the name (the migrations that created
and dropped the flags, the rehearsal of that migration) and tests or
comments that assert the name is gone.

Not retired, so not listed: `allowed_tools` (the Worker bundle field that
carries the projection, concept D3) and `max_write_ops_per_task` (the
Worker-local cap, register R13). The D0 wire token `write_auto_approved`
is a different word and does not match.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
SELF = Path(__file__).resolve().relative_to(REPO_ROOT).as_posix()

# name -> pattern. Word-bounded, so a longer identifier that merely contains
# the name (a test called `test_set_approval_is_gone`) is not a hit.
RETIRED: dict[str, str] = {
    "read_auto_approve": r"\bread_auto_approve\b",
    "write_auto_approve": r"\bwrite_auto_approve\b",
    "set_approval": r"\bset_approval\b",
    "check_access(": r"\bcheck_access\(",
    "get_client_limits": r"\bget_client_limits\b",
    "_DISPATCH": r"\b_DISPATCH\b",
    "_META_TOOLS": r"\b_META_TOOLS\b",
    "toolset": r"\btoolset\b",
    "execution_bounds": r"\bexecution_bounds\b",
    "limits_unavailable": r"\blimits_unavailable\b",
    "access_decision_error": r"\baccess_decision_error\b",
    "evaluate_permissions": r"\bevaluate_permissions\b",
    "EC/execution": r"\bEC/execution\b",
    "BL-165_Evidence": r"\bBL-165_Evidence\b",
}

_FLAGS = frozenset({"read_auto_approve", "write_auto_approve"})
_MK = "Gepetto/MK/governance/"

# path -> the retired names it may carry, and why.
EXCEPTIONS: dict[str, frozenset[str]] = {
    # The schema history: 001 created the flags, 006 rebuilt the table with
    # them, 007 backfilled the grants from them and dropped them.
    _MK + "migrations/001_initial_schema.sql": _FLAGS,
    _MK + "migrations/006_bl062_client_topology_and_bindings.sql": _FLAGS,
    _MK + "migrations/007_client_grants.sql": _FLAGS,
    # The rehearsal of 007 seeds a v6 database and proves the flags are gone.
    _MK + "tests/test_migration_007_rehearsal.py": _FLAGS,
    # Absence checks.
    _MK + "tests/test_authz_manifest.py": _FLAGS,
    "Gepetto/EC/registry/tests/test_runtime_lifecycle_store.py": frozenset({"set_approval"}),
    # Comments recording that the dispatch table was replaced (BL-165 AP-5).
    "Gepetto/EC/file_service/tests/test_bl084_ap3_move_channels.py": frozenset({"_DISPATCH"}),
    "Gepetto/EC/file_service/tests/test_mcp_manifest_pilot.py": frozenset({"_DISPATCH"}),
    _MK + "tests/test_d0_preservation.py": frozenset({"_DISPATCH"}),
}


def _text_files() -> list[str]:
    """Tracked and new (not ignored) files under Gepetto/."""
    done = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "ls-files", "-z", "--cached", "--others",
         "--exclude-standard", "Gepetto"],
        capture_output=True, check=True,
    )
    return [p for p in done.stdout.decode("utf-8").split("\0") if p and p != SELF]


def _hits() -> dict[str, set[str]]:
    patterns = {name: re.compile(rx) for name, rx in RETIRED.items()}
    found: dict[str, set[str]] = {}
    for rel in _text_files():
        path = REPO_ROOT / rel
        if not path.is_file():
            continue  # deleted in the worktree, still in the index
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue  # binary (e.g. a tracked .db backup): not source text
        names = {name for name, rx in patterns.items() if rx.search(text)}
        if names:
            found[rel] = names
    return found


def test_no_retired_symbol_outside_the_exceptions() -> None:
    unexpected = {
        path: sorted(names - EXCEPTIONS.get(path, frozenset()))
        for path, names in _hits().items()
        if names - EXCEPTIONS.get(path, frozenset())
    }
    assert unexpected == {}


def test_every_exception_is_still_needed() -> None:
    """A stale exception would silently re-admit the name in that file."""
    hits = _hits()
    stale = {
        path: sorted(names - hits.get(path, set()))
        for path, names in EXCEPTIONS.items()
        if names - hits.get(path, set())
    }
    assert stale == {}


def test_the_guard_sees_a_planted_name() -> None:
    """The patterns match the names they claim, and only those."""
    for name, rx in RETIRED.items():
        assert re.search(rx, f"x = {name}"), name
    assert not re.search(RETIRED["write_auto_approve"], "write_auto_approved")
    assert not re.search(RETIRED["set_approval"], "def test_set_approval_is_gone")
