# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Test Estate Guards"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.TestGuards"
# FilePath: "tests/e3/conftest.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-08-01"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   One autouse guard: the suite may not create or write the machine's configured evidence
#   root. Fails the test that touched it and names it. Imports no collected test module.
#   Also registers `requires_harvest_tree`, so environment-dependent skips stay countable.
# Version: "0.1.0"
# DocID: "e3-llmac-test-guards-001"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.LLMAC.Evidence", "Gepetto.Config"]
# DependsOn: ["pip:pytest"]
# ---

"""A test that writes outside `tmp_path` has no upper bound on what it writes next. Today the
leak produced empty directories; the same call reached with different arguments would produce
bundles in an operator's real evidence tree.

The guard is per-test rather than per-session so it can name the offender: a session-level
check reports that something happened, which is the part nobody needs help with. It resolves
the root through `evidence.resolve_root`, never `cli.resolve_root` -- the latter calls
`ensure_layout` and would create the very thing being guarded.

Cost is one `exists()` per test while the root is absent, which is its correct state during a
run. Where a root is present the walk is real, and so is the risk it exists to catch.
"""

import os
from pathlib import Path

import pytest

from Gepetto.config.loader import load_config
from Gepetto.E3.llmac.evidence import EvidenceRootError, resolve_root


def pytest_configure(config):
    """Declared so `-m requires_harvest_tree` answers "what needs the tree" whether or not the
    tree is there — a silently skipped assertion is indistinguishable from a passing one."""
    config.addinivalue_line(
        "markers",
        "requires_harvest_tree: reads the machine's harvest evidence tree; skipped with the "
        "missing path named when absent. Audit with `-m requires_harvest_tree -rs`.",
    )


def _configured_evidence_root() -> Path | None:
    """The machine's real root, resolved without creating it. None when unconfigured."""
    try:
        return resolve_root(load_config(), os.environ)
    except (EvidenceRootError, OSError):
        return None


def _fingerprint(root: Path | None) -> list[str] | None:
    """Every path under the root, or None when the root does not exist."""
    if root is None or not root.exists():
        return None
    return sorted(str(path.relative_to(root)) for path in root.rglob("*"))


@pytest.fixture(scope="session")
def _evidence_root_baseline() -> dict:
    """Mutable on purpose: after reporting an offender the baseline heals, so one leak fails
    one test instead of every test that happens to run after it."""
    root = _configured_evidence_root()
    return {"root": root, "state": _fingerprint(root)}


@pytest.fixture(autouse=True)
def guard_the_real_evidence_root(_evidence_root_baseline, request):
    root = _evidence_root_baseline["root"]
    before = _evidence_root_baseline["state"]
    yield
    if root is None:
        return
    after = _fingerprint(root)
    if after == before:
        return
    _evidence_root_baseline["state"] = after
    if before is None:
        detail = "created it"
    else:
        appeared = sorted(set(after or []) - set(before or []))
        vanished = sorted(set(before) - set(after or []))
        detail = "; ".join(
            part
            for part in (
                f"added {', '.join(appeared[:5])}" if appeared else "",
                f"removed {', '.join(vanished[:5])}" if vanished else "",
            )
            if part
        )
    raise AssertionError(
        f"{request.node.nodeid} touched the machine's evidence root {root}: {detail}. "
        f"A test resolves its own root under tmp_path; production configuration is not a "
        f"fixture. Patch `load_config` or pass an explicit root."
    )
