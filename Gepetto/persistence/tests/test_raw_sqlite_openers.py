"""Census pin of raw SQLite openers in maintained production code.

Every literal ``sqlite3.connect(`` / ``from sqlite3 import connect`` other
than the framework opens in ``persistence/_db.py`` bypasses marked-state admission, so
each one is classified here by purpose. A new or relocated opener fails until it is
classified -- or, better, routed through ``connect_read`` / ``connect_write``.

Deliberately a literal text scan, not an import resolver: an aliased opener
(``import sqlite3 as s``) is not caught, and is a review matter.
"""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

_PACKAGE = Path(__file__).resolve().parents[2]
_OPENER = re.compile(r"sqlite3\.connect\(|from sqlite3 import [^\n]*\bconnect\b")
# Not maintained production code: tests, their support, the device world.
_SKIP_DIRS = frozenset({"tests", ".venv", "site-packages", "__pycache__", "node_modules"})
_SKIP_PREFIXES = ("EC/device_agents/",)

# (path relative to Gepetto/, purpose) -> number of literal openers serving it.
ALLOWED: dict[tuple[str, str], int] = {
    ("E3/assessment/ec_handoff.py", "backup source: read-only WAL snapshot (mode=ro/immutable)"): 1,
    ("E3/assessment/ec_handoff.py", "backup target: scratch copy"): 1,
    ("EC/registry/consistency_scan.py", "live registry counterpart: existence-checked read-only open (mode=ro)"): 1,
    ("EC/registry/consistency_scan.py", "reconstruction oracle: scratch read"): 1,
    ("EC/registry/store.py", "RegistryStore open, mode=rw unless create=True"): 1,
    ("M2/flow/stores/sqlite_pending_store.py", "pending store per-call connection"): 1,
    ("M2/flow/stores/sqlite_result_store.py", "result store per-call connection"): 1,
    ("M2/identity/stores/_sqlite_conn.py", "identity stores shared connection"): 1,
    ("M2/service.py", "result-capture readiness probe"): 1,
    ("MK/governance/bl062_ap6_rehearse.py", "rehearsal: temp-copy reads"): 2,
    ("MK/governance/bl062_ap6_rehearse.py", "rehearsal: live DB read-only check"): 1,
    ("MK/governance/cli.py", "inspect-schema PRAGMA dump"): 1,
    ("MK/governance/testing.py", "test-support bound-slot probe"): 1,
    ("persistence/_db.py", "framework open: unmarked or file-less path"): 1,
    ("persistence/_db.py", "framework open: admitted marked path, mode=rw"): 1,
    ("persistence/_db.py", "explicit provisioning open (migrate up), mode=rwc"): 1,
    ("persistence/recovery.py", "POSIX holder probe (BEGIN EXCLUSIVE)"): 1,
}


def _production_sources():
    for path in sorted(_PACKAGE.rglob("*.py")):
        rel = path.relative_to(_PACKAGE).as_posix()
        if rel.startswith(_SKIP_PREFIXES) or _SKIP_DIRS.intersection(path.parts):
            continue
        if path.name.startswith("test_") or path.name == "conftest.py":
            continue
        yield rel, path


def _census() -> dict[str, list[int]]:
    hits: dict[str, list[int]] = {}
    for rel, path in _production_sources():
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if _OPENER.search(line):
                hits.setdefault(rel, []).append(number)
    return hits


def _allowed_per_file() -> Counter:
    counts: Counter = Counter()
    for (rel, _purpose), count in ALLOWED.items():
        counts[rel] += count
    return counts


def test_every_raw_opener_is_classified():
    allowed = _allowed_per_file()
    unclassified = [
        f"{rel}:{','.join(map(str, lines))} has {len(lines)} raw opener(s), "
        f"{allowed.get(rel, 0)} classified"
        for rel, lines in _census().items()
        if len(lines) != allowed.get(rel, 0)
    ]
    assert not unclassified, "unclassified raw sqlite3 openers:\n" + "\n".join(unclassified)


def test_no_classified_opener_is_stale():
    found = _census()
    stale = [rel for rel in _allowed_per_file() if rel not in found]
    assert not stale, f"classified openers no longer present (remove them): {stale}"


def test_the_census_is_seventeen_classified_sites():
    assert len(ALLOWED) == 17
    assert sum(ALLOWED.values()) == 18


def test_the_scan_sees_both_spellings_and_no_near_miss():
    """Non-vacuity: a prose mention or a lookalike name is not an opener."""
    assert _OPENER.search("conn = sqlite3.connect(path)")
    assert _OPENER.search("from sqlite3 import Row, connect")
    assert not _OPENER.search("a plain writable ``sqlite3.connect`` whose callers")
    assert not _OPENER.search("from sqlite3 import connection_factory")
