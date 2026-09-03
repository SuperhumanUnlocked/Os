# ---
# Header_Standard: "V1.4"
# Title: "Host Observation Cache Contract Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.Epoptis.DependencyReporting.Tests"
# FilePath: "Gepetto/Epoptis/dependency_reporting/tests/test_host_observation_cache.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "The cache three offline suites depend on is a cache and not a fake: every namespace that binds run_argv by value is patched, the first call per key is really taken, later ones replay it unchanged, a different key is taken separately, and a replayed scan cannot be edited by its previous caller."
# DocID: "9c2e7a15b8d34f60a1e3f7c02d5b6849"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.Epoptis.DependencyReporting.Probes"
# DependsOn:
#   - "pip:pytest"
# ---

"""The cache is load-bearing, so its claims are assertions now.

`test_adapters`, `test_declarations` and `test_liveness_and_output` install
`host_observation_cache` and then assert on what a report *says*. That only
means anything while the cache's own promise holds -- *"the first call in a
process is the real thing; every later caller with the same input receives
exactly what it returned"*. If it ever stopped taking a real observation, or
stopped covering one of the namespaces `run_argv` is imported into, those three
suites would keep passing against an emptier and emptier world.

The namespace test is the one that earns its keep: `run_argv` is imported **by
value** into four modules besides its own, and that list is maintained by hand
in `install()`. A fifth import is a one-line change that nothing else notices.

Offline: the only process spawned is this interpreter, echoing a marker.
"""

from __future__ import annotations

import importlib
import pkgutil
import uuid

import Gepetto.Epoptis.dependency_reporting as package
from Gepetto.Epoptis.dependency_reporting import probes, report

from . import host_observation_cache


def _library_modules():
    """Every non-test module in the package, imported."""
    found = []
    for info in pkgutil.iter_modules(package.__path__):
        if info.ispkg or info.name == "tests":
            continue
        found.append(importlib.import_module(f"{package.__name__}.{info.name}"))
    return found


def _unique_argv(marker: str) -> list[str]:
    """An argv no earlier test in this process can have cached.

    The cache's stores are process-lifetime and deliberately never cleared, so a
    fixed argv here would leak one test's answer into another's -- which is the
    exact failure `test_a_different_argv_is_taken_separately` exists to catch.
    """
    import sys

    return [sys.executable, "-c", f"print({marker!r})"]


class TestObservationCacheIsACacheNotAFake:
    def test_every_namespace_that_binds_run_argv_is_patched(self, monkeypatch):
        """The drift this class exists for.

        `install()` names five modules. A sixth that does
        `from .probes import run_argv` keeps its own binding, keeps spawning ~25
        real probes per test, and nothing fails -- the suite just gets slower and
        the cache quietly stops being the thing it claims to be. Measured by
        asking the modules, never by re-reading the list.
        """
        real = probes.run_argv
        binders = [m for m in _library_modules() if vars(m).get("run_argv") is real]
        assert binders, "nothing binds run_argv; this test would prove nothing"

        host_observation_cache.install(monkeypatch)

        unpatched = [m.__name__ for m in binders if vars(m)["run_argv"] is real]
        assert not unpatched, (
            "these namespaces still spawn for real; add them to install(): "
            + ", ".join(unpatched)
        )

    def test_the_first_call_is_taken_and_every_later_one_replayed(self, monkeypatch):
        taken: list[list[str]] = []

        def counting(argv, timeout=probes.PROBE_TIMEOUT_SEC):
            taken.append(list(argv))
            return True, "counted", 0

        monkeypatch.setattr(probes, "run_argv", counting)
        host_observation_cache.install(monkeypatch)

        argv = _unique_argv(f"cache-{uuid.uuid4().hex}")
        first = probes.run_argv(argv)
        second = probes.run_argv(argv)

        assert len(taken) == 1, f"the cache retook the observation: {len(taken)} calls"
        assert first == (True, "counted", 0)
        assert second is first, "a replay must hand back what was taken, not a rebuild"

    def test_a_different_argv_is_taken_separately(self, monkeypatch):
        """The other direction: a cache that answered everything from one key
        would be a fake, and would make every probe report the same version."""
        taken: list[list[str]] = []

        def counting(argv, timeout=probes.PROBE_TIMEOUT_SEC):
            taken.append(list(argv))
            return True, " ".join(argv), 0

        monkeypatch.setattr(probes, "run_argv", counting)
        host_observation_cache.install(monkeypatch)

        one = _unique_argv(f"cache-a-{uuid.uuid4().hex}")
        two = _unique_argv(f"cache-b-{uuid.uuid4().hex}")
        assert probes.run_argv(one) != probes.run_argv(two)
        assert len(taken) == 2

    def test_a_replayed_scan_cannot_be_edited_by_its_previous_caller(
        self, monkeypatch, tmp_path
    ):
        """`ConsumerFacts` carries a mutable list and callers are free to touch
        it. Sharing one instance would let one test's report edit the next
        one's -- a failure that would surface as an unrelated test flaking."""
        original = ["untouched"]
        monkeypatch.setattr(report, "scan_consumers", lambda rows, repo_root: original)
        host_observation_cache.install(monkeypatch)

        first = report.scan_consumers([], tmp_path)
        first.append("edited by the first caller")
        second = report.scan_consumers([], tmp_path)

        assert second == ["untouched"]
        assert original == ["untouched"], "the store itself was edited"


class TestObservationCacheTakesALiveObservation:
    """Non-vacuity: the first call is a real process, not a recorded answer.

    Everything above would still pass if `install()` handed back a fabricated
    tuple. This is the assertion that cannot: the marker in the output exists
    only because an interpreter was actually started and printed it.

    No host guard -- spawning this interpreter is available wherever the suite
    runs -- so an all-skipped result here would be a defect, not a host.
    """

    def test_the_first_call_through_the_cache_really_spawns(self, monkeypatch):
        marker = f"gepetto-cache-live-{uuid.uuid4().hex}"
        host_observation_cache.install(monkeypatch)

        spawned, text, code = probes.run_argv(_unique_argv(marker))

        assert spawned is True
        assert code == 0
        assert marker in text, "the cache answered without ever taking an observation"

    def test_the_replay_carries_the_live_answer_unchanged(self, monkeypatch):
        marker = f"gepetto-cache-live-{uuid.uuid4().hex}"
        host_observation_cache.install(monkeypatch)
        argv = _unique_argv(marker)

        assert probes.run_argv(argv) == probes.run_argv(argv)
        assert marker in probes.run_argv(argv)[1]
