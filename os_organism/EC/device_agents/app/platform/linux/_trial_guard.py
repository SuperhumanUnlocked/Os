"""One bounded D10 diagnostic per installation, never evidence of vacancy."""

import os
import re
import socket
import time

from ...core import profile_inventory as inventory
from ...core.models import TrialGuard, TrialGuardEvidence


def now():
    return time.monotonic_ns() // 1_000_000


def memory():
    with open("/proc/meminfo", encoding="ascii") as stream:
        readings = re.findall(r"^(MemAvailable|MemFree):\s+(\d+) kB$", stream.read(), re.M)
    if len(readings) != 2 or len(dict(readings)) != 2:
        raise ValueError("memory facts unavailable")
    facts = dict(readings)
    available, free = int(facts["MemAvailable"]), int(facts["MemFree"])
    if max(available, free) >= 2**63:
        raise ValueError("invalid memory facts")
    return available, free


def address(operation, *, proof=False):
    return "\0os-trial-" + operation + (".healthy" if proof else "")


def _path():
    return inventory._AGENT / "config" / ".trial-guard.json"


def save(record):
    path = _path()
    inventory._directory(path.parent)
    # One writer while the supervisor is live. A stranded temporary file is
    # never read as progress and is replaced on the next publication.
    pending = path.with_suffix(".pending")
    pending.unlink(missing_ok=True)
    with pending.open("xb") as stream:
        stream.write(record.model_dump_json().encode("ascii"))
    os.replace(pending, path)


def read():
    path = _path()
    if inventory._existing(path) is None:
        return None
    inventory._directory(path.parent)
    return TrialGuard.model_validate_json(inventory._regular(path, 4096))


def _alive(record, *, proof=False):
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(address(record.operation, proof=proof))
        except (ConnectionRefusedError, FileNotFoundError):
            return False
    return True


def evidence():
    record = read()
    if record is None:
        raise ValueError("no Trial guard evidence")
    fresh = (record.phase == "guarded" and record.instance_id is not None and record.samples >= 2
             and record.trigger is None and record.intervention == "none"
             and record.tripped_ms is None and record.intervention_ms is None
             and record.started_ms <= record.sampled_ms <= record.updated_ms <= now()
             and _alive(record) and _alive(record, proof=True)
             and 0 <= now() - record.sampled_ms < 2000 * record.poll_seconds)
    return TrialGuardEvidence(guard=record, fresh=fresh)


def require_progress(identity, trial, watchdog):
    result = evidence()
    record = result.guard
    if (not result.fresh or record.instance_id != identity
            or (record.candidate_session_id, record.candidate_bundle_id) != tuple(trial)
            or type(watchdog["grace_seconds"]) is not int or watchdog["grace_seconds"] != 0
            or any(type(watchdog[key]) is not int or getattr(record, key) != watchdog[key] for key in (
                "poll_seconds", "consecutive_samples", "available_floor_gib",
                "free_floor_gib", "free_available_ceiling_gib"))):
        raise ValueError("unverified Trial guard progress")


def require_recovery(*, persist=True):
    """Called only after a complete physical vacancy survey under both D6 locks."""
    record = read()
    if record is None or record.phase == "recovered":
        return
    if _alive(record) or (record.instance_id is None and record.phase != "aborted"):
        raise PermissionError("previous Trial operation unresolved")
    # A dead supervisor cannot report exit. The fresh survey above, not the
    # last diagnostic, establishes vacancy after loss of the dispatch clients.
    available, free = memory()
    if (available < record.available_floor_gib << 20
            or (free < record.free_floor_gib << 20 and available < record.free_available_ceiling_gib << 20)):
        raise PermissionError("Trial memory pressure unresolved")
    if persist:
        record.phase = "recovered"
        record.updated_ms = now()
        save(record)
