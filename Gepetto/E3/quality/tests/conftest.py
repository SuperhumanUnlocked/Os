# ---
# Header_Standard: "V1.4"
# Title: "Quality Test Temp Isolation"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.E3.QualityTests.Conftest"
# FilePath: "Gepetto/E3/quality/tests/conftest.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Gives every quality test its own system temp root, so machine-global paths derived from tempfile.gettempdir() -- the node trace above all -- cannot be shared between xdist workers."
# DocID: "bl138-quality-tests-conftest-v1"
# Visibility: "Visible"
# Calls: []
# DependsOn: ["pip:pytest"]
# ---

"""Per-test isolation of the system temp root.

THE DEFECT THIS CLOSES (BL-138 AP-6 WO-2b, measured in WO-2).
`member_coverage.node_trace_path` derives a MACHINE-GLOBAL path from the plan
digest and the batch token alone:

    <tempfile.gettempdir()>/gepetto-node-trace/<plan digest[-16:]>-<token>.nodeids

Two tests that build the same plan therefore address the same file, and
`prepare_node_trace` UNLINKS it before every invocation. Run serially they take
turns and nothing shows; run under `-n auto` they are on different workers at
the same moment, and one deletes the trace the other is about to be judged on.
Measured at `befbe186` with the AP-6 edits removed: `Gepetto/E3/quality -n auto`
failed 3 of 4 runs, each on a *different* test, while serial was clean. 1,921
stale traces had accumulated in that root; nothing ever cleans it.

It is a TEST-ISOLATION defect and not a production one -- a real gate runs one
batch per plan per lane, so the production path never collides -- which is why
the fix is here and `node_trace_path` is untouched.

WHY THE TEMP ROOT AND NOT THE TRACE FUNCTION. Patching
`member_coverage.node_trace_path` would fix the trace and leave its siblings:
`integration.py` derives its T3 basetemp under `<gettempdir()>/gepetto-t3` from
the same plan digest, and `gate_timing` puts its store under
`<gettempdir()>/gepetto-gate-timing`. All three are the same FI-1 class -- a
test writing to a shared location outside its `tmp_path` -- and all three follow
`tempfile.gettempdir()`, which is read at call time. Redirecting the root closes
the class in one place instead of chasing each derivation as it is added.
"""

from __future__ import annotations

import tempfile

import pytest

#: The real system temp root, captured before any test redirects it. A test that
#: needs to assert something about the true location asks for `real_temp_root`,
#: which also opts it out of the redirect below.
REAL_TEMP_ROOT = tempfile.gettempdir()


@pytest.fixture
def real_temp_root() -> str:
    """The unredirected system temp root; requesting it disables the redirect.

    For a test whose subject IS the absolute location -- "the store is outside
    every worktree", say -- where asserting against a redirected root would
    prove only that the fixture ran.
    """
    return REAL_TEMP_ROOT


@pytest.fixture(autouse=True)
def isolated_temp_root(request, tmp_path, monkeypatch):
    """Point `tempfile.gettempdir()` at this test's own directory.

    Autouse and opt-out rather than opt-in: the collision is between tests that
    never reference each other, so any module left out reintroduces it for every
    module that opted in. `tempfile.tempdir` is the documented override and is
    consulted on every `gettempdir()` call, so every derivation follows without
    a single production import being patched. `monkeypatch` restores it.
    """
    if "real_temp_root" in request.fixturenames:
        return None
    root = tmp_path / "systemp"
    root.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(tempfile, "tempdir", str(root))
    return root
