# ---
# Header_Standard: "V1.4"
# Title: "Bootstrap Real-Observation Contracts"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Bootstrap.Tests.RealObservation"
# FilePath: "Gepetto/EC/bootstrap/tests/test_real_observation.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Live-OS contract for the port-usability proof (S2): it really binds, it
#   releases what it proved, it refuses a port another process holds, and it
#   never configures the socket in a way that would make the answer meaningless.
#   Home for probe-level real-observation contracts whose seam has no other
#   Bootstrap-owned test file that stays inside the boundary's own gate.
# DocID: "ec-bootstrap-test-real-observation-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.Bootstrap.Probes"
# DependsOn:
#   - "pip:pytest"
# ---

"""Real observation, for the one probe input that is not an observation.

Every other classifier input arrives as a dataclass a test constructed.
`prove_port_usable` does not: it asks the OS a question by binding a socket, and
its answer decides whether AC4 clears a TIME_WAIT candidate for a spawn. The
suite reached the real function exactly once and replaced it while doing so
(`test_smoke_polish` monkeypatches `cli.probes.prove_port_usable`), so a proof
that always answered `usable=True` would have satisfied every existing test and
turned that gate into a rubber stamp.

**Why a file of its own.** `test_ports.py` is the obvious home and is the wrong
one: it is claimed as a member of the M2 family `m2.config_dynamic_endpoint`,
whose edge is INCOMPLETE, so every edit to it broadens the gate to T2 owner
containment (35 families, 112 bound members -- measured, and true before this
file existed). The Bootstrap boundary owns its own tree at T1 with one member;
keeping these contracts here keeps them inside the gate of the boundary that
owns the seam.

Nothing here starts a service. Two sockets are opened, both on ephemeral ports
this process or its own child was handed, and both are released before the test
that opened them returns.
"""

from __future__ import annotations

import inspect
import socket
import subprocess
import sys

import pytest

from Gepetto.EC.bootstrap import probes
from Gepetto.EC.bootstrap.spawn import NO_WINDOW

# A child that takes one ephemeral port, says which, and holds it until killed.
# Printed and flushed immediately, so the parent never waits on a full pipe, and
# a child that fails to start closes stdout instead of hanging the reader.
_PORT_HOLDER = (
    "import socket, sys, time\n"
    "s = socket.socket()\n"
    "s.bind(('127.0.0.1', 0))\n"
    "s.listen(1)\n"
    "print(s.getsockname()[1], flush=True)\n"
    "time.sleep(30)\n"
)


@pytest.fixture(scope="module")
def held_port():
    """One child process holding one ephemeral port, for the whole module.

    Spawned once rather than per test: the point is a port this process does not
    own, and two spawns would only pay twice for the same fact.
    """
    holder = subprocess.Popen(
        [sys.executable, "-c", _PORT_HOLDER],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        creationflags=NO_WINDOW,
    )
    try:
        announced = holder.stdout.readline().strip()
        assert announced.isdigit(), (
            f"the holder never announced a port (exit={holder.poll()})"
        )
        yield int(announced)
    finally:
        holder.terminate()
        holder.wait(timeout=30)
        if holder.stdout is not None:
            holder.stdout.close()


def _free_ephemeral_port() -> int:
    """A port number the OS just handed out and nobody holds any more.

    The socket never accepts a connection, so closing it leaves no TIME_WAIT
    behind -- which matters here, because TIME_WAIT is the state the proof under
    test exists to adjudicate and manufacturing one would change the question.
    """
    with socket.socket() as scratch:
        scratch.bind(("127.0.0.1", 0))
        return int(scratch.getsockname()[1])


# ---------------------------------------------------------------------------
# S2 -- the usability proof, measured rather than stubbed
# ---------------------------------------------------------------------------

class TestPortUsabilityIsMeasuredNotAsserted:
    """The bind really happens, and is really undone."""

    def test_a_free_port_is_proved_usable_on_the_first_attempt(self):
        port = _free_ephemeral_port()
        result = probes.prove_port_usable(port)
        assert result.usable is True
        assert result.port == port
        assert result.attempts == 1
        assert "bind succeeded" in result.detail

    def test_the_proof_releases_the_port_it_proved(self):
        """The property AC4 rests on, and that no assertion covered.

        A proof that kept its socket would still report `usable=True`, and the
        spawn it cleared the way for would then fail to bind -- the proof itself
        having become the obstruction. Binding the same port immediately
        afterwards is the only way to see the difference.
        """
        port = _free_ephemeral_port()
        assert probes.prove_port_usable(port).usable is True
        with socket.socket() as after:
            after.bind(("127.0.0.1", port))  # raises if the proof still holds it
            after.listen(1)

    def test_a_held_port_is_refused_and_the_detail_names_the_error(self):
        port = _free_ephemeral_port()
        with socket.socket() as holder:
            holder.bind(("127.0.0.1", port))
            holder.listen(1)
            result = probes.prove_port_usable(port, attempts=2)
        assert result.usable is False
        assert result.attempts == 2, "a refusal must exhaust its attempts"
        assert "Error" in result.detail, f"unhelpful detail: {result.detail!r}"

    def test_the_proof_never_configures_its_socket(self):
        """Structural, and deliberately so.

        `SO_REUSEADDR` on Windows permits binding *over* an existing socket. A
        proof that set it would answer a different question than the one the
        service's own bind will ask, and would answer it `usable` every time --
        invisibly, because every assertion above would still pass.
        """
        source = inspect.getsource(probes.prove_port_usable)
        body = source.split('"""', 2)[-1]  # the docstring names the option to forbid it
        assert "setsockopt" not in body, "the probe configures its socket"
        assert "SO_REUSEADDR" not in body


class TestPortUsabilityLive:
    """The cross-process half: the question the proof is actually asked.

    `prove_port_usable` runs before a spawn, to decide whether a port some
    *other* process may be sitting on is free. Holding the port in this process
    proves the bind is real; holding it in another one proves it is answering
    about the machine.

    Both directions are read while the same holder is alive, on purpose. Asking
    again after killing it would be the obvious non-vacuity proof and is a race:
    a force-terminated listener leaves the port unbindable for a moment
    (`WinError 10048`), measured. A second, free port answered at the same
    instant proves the refusal is not a constant without waiting on anything.

    No host guard: taking a loopback ephemeral port is available wherever this
    suite runs, so this member has nothing to skip for.
    """

    def test_a_port_held_by_another_process_is_refused(self, held_port):
        result = probes.prove_port_usable(held_port, attempts=2)
        assert result.usable is False, (
            f":{held_port} is held by another process but was proved usable"
        )
        assert result.attempts == 2
        assert "Error" in result.detail

    def test_the_refusal_is_not_a_constant(self, held_port):
        """Same probe, same machine, same moment -- a different, free port."""
        free_port = _free_ephemeral_port()
        assert free_port != held_port
        assert probes.prove_port_usable(held_port, attempts=1).usable is False
        assert probes.prove_port_usable(free_port).usable is True
