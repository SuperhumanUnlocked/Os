# ---
# Header_Standard: "V1.4"
# Title: "Host Observation Cache"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.Epoptis.DependencyReporting.Tests"
# FilePath: "Gepetto/Epoptis/dependency_reporting/tests/host_observation_cache.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Takes the repository scan and the host probes once per process and replays them, so tests that verify how an observation is PROCESSED stop paying to retake it twenty times."
# DocID: "3f4b9c2e51d84a7fa9c0e6d3b8271455"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""Observe once, replay after (BL-129 D23).

The offline tests in `test_adapters`, `test_liveness_and_output` and
`test_declarations` verify how a host observation is **processed** -- what the
report says about it -- not the act of observing. Taking the observation is
nevertheless where they spend their time. Each `generate_report` call:

* greps the whole repository (`consumers.scan`, `rglob` over every file), and
* spawns ~25 real host probes (`probes.run_argv` -> `subprocess.run`).

That is ~9 s a test, twenty times over: ~500 subprocess spawns per run, measured,
and inflating a further 1.47x when the gate's own test families run alongside it.

**This is a cache, not a fake.** The first call in a process is the real thing;
every later caller with the same input receives exactly what it returned. No
observation content is invented, so no assertion can pass here that would fail
against a live probe -- which is what makes it safe to install without touching
a single assertion. A test whose outcome *changed* under this would be asserting
on probe transport rather than on observation content, and would belong outside
the cache instead of being adapted to it.

Scope is deliberately the three modules that hold the heavy tests, wired per
module rather than in `conftest.py`. Two reasons: the cache should cover exactly
the tests it was classified for, and a `conftest.py` edit is `GLOBAL_TEST_INFRA_CHANGE`
to the E3 planner (`planner.py:106`) -- every future fixture tweak in this
package would broaden its own gate to GLOBAL for no semantic reason.

Live-marked tests never reach this: probing the real host IS their purpose, and
none of the three wired modules contains one.
"""

from __future__ import annotations

import copy
import hashlib
import json
from typing import Any

# Process-lifetime stores. Under xdist each worker is its own process, so the
# real observation is taken once per worker rather than once per test -- 12
# takings instead of ~500, and they overlap.
_PROBE_RESULTS: dict[str, tuple] = {}
_CONSUMER_FACTS: dict[str, Any] = {}
_CAPABILITY_EVIDENCE: dict[str, Any] = {}


def _rows_key(rows: Any, repo_root: Any) -> str:
    """Identity of a consumer scan: the manifest rows plus the tree scanned."""
    material = json.dumps(rows, sort_keys=True, default=str)
    return f"{repo_root}|{hashlib.sha256(material.encode()).hexdigest()}"


def install(monkeypatch) -> None:
    """Replay this process's first real observation instead of retaking it."""
    from Gepetto.Epoptis.dependency_reporting import (
        adapters,
        capabilities,
        probes,
        report,
        runtimes,
        worlds,
    )

    real_run_argv = probes.run_argv

    def cached_run_argv(argv, timeout=probes.PROBE_TIMEOUT_SEC):
        key = json.dumps([str(item) for item in argv])
        if key not in _PROBE_RESULTS:
            _PROBE_RESULTS[key] = real_run_argv(argv, timeout)
        # A 3-tuple of immutables, so handing back the same object is safe.
        return _PROBE_RESULTS[key]

    # `run_argv` is imported by value into four namespaces besides its own
    # (`adapters`, `worlds`, and since BL-133 AP-1 `capabilities` and
    # `runtimes`), so patching only where it is defined would leave live callers
    # still spawning.
    for module in (probes, adapters, worlds, capabilities, runtimes):
        if getattr(module, "run_argv", None) is not None:
            monkeypatch.setattr(module, "run_argv", cached_run_argv)

    real_scan = report.scan_consumers

    def cached_scan(rows, repo_root):
        key = _rows_key(rows, repo_root)
        if key not in _CONSUMER_FACTS:
            _CONSUMER_FACTS[key] = real_scan(rows, repo_root)
        # ConsumerFacts carries a mutable list and callers are free to touch it;
        # sharing one instance would let one test's report edit the next one's.
        return copy.deepcopy(_CONSUMER_FACTS[key])

    monkeypatch.setattr(report, "scan_consumers", cached_scan)

    # The capability evidence scan is a second full walk of the tree, asking a
    # different question of each file. Same reasoning, same treatment: taken once
    # per process, replayed after. Deep-copied on the way out because the records
    # carry mutable lists that a caller's report is free to touch.
    real_evidence = report.scan_capability_evidence

    def cached_evidence(repo_root, capabilities_=capabilities.REGISTRY):
        key = f"{repo_root}|{'|'.join(c.capability_id for c in capabilities_)}"
        if key not in _CAPABILITY_EVIDENCE:
            _CAPABILITY_EVIDENCE[key] = real_evidence(repo_root, capabilities_)
        return copy.deepcopy(_CAPABILITY_EVIDENCE[key])

    monkeypatch.setattr(report, "scan_capability_evidence", cached_evidence)
