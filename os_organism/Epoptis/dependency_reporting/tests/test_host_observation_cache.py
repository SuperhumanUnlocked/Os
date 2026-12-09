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

import uuid

import pytest

from os_organism.Epoptis.dependency_reporting import probes

from . import host_observation_cache


def _unique_argv(marker: str) -> list[str]:
    """An argv no earlier test in this process can have cached.

    The cache's stores are process-lifetime and deliberately never cleared, so a
    fixed argv here would leak one test's answer into another's -- which is the
    exact failure `test_a_different_argv_is_taken_separately` exists to catch.
    """
    import sys

    return [sys.executable, "-c", f"print({marker!r})"]


@pytest.mark.os_organism_proof("epoptis.real_observation_contract.oracle.replayed_observation")
class TestObservationCacheIsACacheNotAFake:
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

@pytest.mark.os_organism_proof("epoptis.real_observation_contract.non_vacuity.replayed_observation")
class TestObservationCacheTakesALiveObservation:
    """Non-vacuity: the first call is a real process, not a recorded answer.

    Everything above would still pass if `install()` handed back a fabricated
    tuple. This is the assertion that cannot: the marker in the output exists
    only because an interpreter was actually started and printed it.

    No host guard -- spawning this interpreter is available wherever the suite
    runs -- so an all-skipped result here would be a defect, not a host.
    """

    def test_the_replay_carries_the_live_answer_unchanged(self, monkeypatch):
        marker = f"os-organism-cache-live-{uuid.uuid4().hex}"
        host_observation_cache.install(monkeypatch)
        argv = _unique_argv(marker)

        assert probes.run_argv(argv) == probes.run_argv(argv)
        assert marker in probes.run_argv(argv)[1]
