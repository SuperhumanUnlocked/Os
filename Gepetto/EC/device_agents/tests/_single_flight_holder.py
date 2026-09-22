# ---
# Header_Standard: "V1.4"
# Title: "Deploy Single-Flight Holder"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.DeviceAgents.Tests"
# FilePath: "Gepetto/EC/device_agents/tests/_single_flight_holder.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "A second PROCESS that holds one device's deploy lock, so the cross-process half of the single-flight can be tested rather than assumed."
# DocID: "da-tests-single-flight-holder-001"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.DeviceAgents.Deploy.SingleFlight"]
# DependsOn: []
# ---

"""Hold one device's deploy lock in a separate process, then exit.

A thread would prove nothing. The lock exists because the four deploy triggers
do NOT share a process — the boot campaign runs its reconcile out-of-process on
purpose — so an in-process test would pass just as happily against a lock that
only works within one interpreter.

Deliberately NOT a `conftest.py`, and not a test module either: it is a program
`test_deploy_single_flight.py` spawns. It touches no ssh, no scp and no device;
it opens one file under a directory the caller names.

    python -m Gepetto.EC.device_agents.tests._single_flight_holder \\
        <locks_dir> <ssh_user> <host> <ready_file> <release_file>

Exit codes: 0 held then released cleanly · 3 could not acquire ·
4 nobody released it before the deadline (the parent test failed or hung).
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

# Nothing in this file may outlive a forgotten test: if the parent never writes
# the release file, the holder gives up rather than pinning a lock forever.
_DEADLINE_S = 120.0
_POLL_S = 0.02


class _Binding:
    """Only the two fields `device_key` reads."""

    def __init__(self, ssh_user: str, host: str) -> None:
        self.ssh_user = ssh_user
        self.host = host


def main(argv: list[str]) -> int:
    from Gepetto.EC.device_agents.deploy.single_flight import (
        DeployInProgressError,
        single_flight,
    )

    locks_dir, ssh_user, host, ready_file, release_file = argv
    binding = _Binding(ssh_user, host)

    try:
        with single_flight(binding, locks_dir_override=Path(locks_dir)):
            # Announce only AFTER the lock is held, so the parent never races
            # ahead of the acquisition it is testing against.
            Path(ready_file).write_text("held\n", encoding="utf-8")
            deadline = time.monotonic() + _DEADLINE_S
            while not Path(release_file).exists():
                if time.monotonic() > deadline:
                    return 4
                time.sleep(_POLL_S)
    except DeployInProgressError:
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
