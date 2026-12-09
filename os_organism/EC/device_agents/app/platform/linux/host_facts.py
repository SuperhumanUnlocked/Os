"""
---
Header_Standard: "V1.4"
Title: "Host Facts Reader"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "os_organism.EC.DeviceAgents"
FilePath: "os_organism/EC/device_agents/app/platform/linux/host_facts.py"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Review"
Status: "Active"
Summary: >
  Reads the host-level facts the workload observation carries: the GPU
  driver version (nvidia-smi query) and the running kernel release
  (uname). Read once per agent process, in the background at start,
  because both change only with a reboot; the observation only reports
  the result and never waits for it. Total: a failed read is an
  unavailable HostFact with its reason, never an exception and never a
  guessed value.
DocID: "da-host-facts-001"
Visibility: "Visible"
Calls:
  - "nvidia-smi --query-gpu=driver_version --format=csv,noheader"
DependsOn:
  - "system:nvidia-smi"
---
"""

from __future__ import annotations

import os
import subprocess
import threading
from typing import Optional

from ...core.models import HostFact, HostFacts

DRIVER_ARGV = ("nvidia-smi", "--query-gpu=driver_version", "--format=csv,noheader")
DRIVER_TIMEOUT_SEC = 5.0
KERNEL_SOURCE = "uname -r (os.uname().release)"
NOT_YET_READ = "not read yet: the agent reads host facts once, in the background, at start"

_REASON_CLIP = 400


def _unavailable(source: str, reason: str) -> HostFact:
    return HostFact(source=source, unavailable_reason=reason[:_REASON_CLIP])


def read_driver_version(runner=subprocess.run, timeout=DRIVER_TIMEOUT_SEC) -> HostFact:
    """The GPU driver version as `nvidia-smi` reports it.

    One line per GPU, and every GPU on a host runs the same driver, so the
    lines collapse to one value. More than one distinct value is reported as
    unavailable rather than resolved by picking one.
    """
    source = " ".join(DRIVER_ARGV)
    try:
        cp = runner(list(DRIVER_ARGV), capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return _unavailable(source, f"nvidia-smi timed out after {timeout}s")
    except (OSError, subprocess.SubprocessError) as e:
        return _unavailable(source, f"nvidia-smi could not be executed: {type(e).__name__}: {e}")
    if cp.returncode != 0:
        detail = (cp.stderr or cp.stdout or "").strip() or "no output"
        return _unavailable(source, f"nvidia-smi exited {cp.returncode}: {detail}")
    versions = sorted({line.strip() for line in (cp.stdout or "").splitlines() if line.strip()})
    if not versions:
        return _unavailable(source, "nvidia-smi reported no driver version")
    if len(versions) > 1:
        return _unavailable(source, f"nvidia-smi reported more than one driver version: {versions}")
    return HostFact(value=versions[0], source=source)


def read_kernel(uname=None) -> HostFact:
    """The running kernel release, as `uname -r` prints it."""
    probe = uname if uname is not None else getattr(os, "uname", None)
    if probe is None:
        return _unavailable(KERNEL_SOURCE, "this platform has no uname")
    try:
        release = probe().release
    except (OSError, AttributeError) as e:
        return _unavailable(KERNEL_SOURCE, f"uname failed: {type(e).__name__}: {e}")
    if not isinstance(release, str) or not release.strip():
        return _unavailable(KERNEL_SOURCE, "uname reported no kernel release")
    return HostFact(value=release.strip(), source=KERNEL_SOURCE)


def read_host_facts() -> HostFacts:
    """Read both facts now. Blocking: `nvidia-smi` can take seconds."""
    return HostFacts(driver_version=read_driver_version(), kernel=read_kernel())


def _unread(reason: str) -> HostFacts:
    return HostFacts(
        driver_version=HostFact(unavailable_reason=reason),
        kernel=HostFact(unavailable_reason=reason),
    )


_read: Optional[HostFacts] = None


def _remember(reader) -> None:
    global _read
    try:
        facts = reader()
    except Exception as e:  # the readers are total; this guards the guard
        facts = _unread(f"host fact read failed: {type(e).__name__}: {e}"[:_REASON_CLIP])
    _read = facts


def start_reading(reader=read_host_facts) -> threading.Thread:
    """Read both facts ONCE, in the background, at agent start.

    Both change only with a reboot, so one read per process is the whole
    truth, and a read that failed stays failed until the agent restarts. It
    runs off the request path on purpose: the observation is the Router's
    reconciliation observer, and a multi-second `nvidia-smi` must never sit
    between it and its timeout.
    """
    thread = threading.Thread(target=_remember, args=(reader,), name="host-facts", daemon=True)
    thread.start()
    return thread


def current_host_facts() -> HostFacts:
    """What the start-up read produced. Never reads; before the read has
    finished, both facts are unavailable and say so."""
    return _read if _read is not None else _unread(NOT_YET_READ)
