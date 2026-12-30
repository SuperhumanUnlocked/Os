"""Single dispatch client and independent memory supervisor for installed Trials."""

import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from ...core._trial_memory import _bound_policy, _caps
from . import container_inspector as docker


def _receipt(raw):
    if not re.fullmatch(rb"[0-9a-f]{64}\n", raw):
        raise ValueError("missing detached Docker receipt")
    return raw[:-1].decode("ascii")


def _pressure(policy, counts, available, free):
    low, depleted = counts
    low = low + 1 if available < policy["available_floor_gib"] << 20 else 0
    depleted = depleted + 1 if (free < policy["free_floor_gib"] << 20
                                 and available < policy["free_available_ceiling_gib"] << 20) else 0
    return low, depleted


def _memory():
    with open("/proc/meminfo", encoding="ascii") as stream:
        readings = re.findall(r"^(MemAvailable|MemFree):\s+(\d+) kB$", stream.read(), re.M)
    if len(readings) != 2:
        raise ValueError("memory facts unavailable")
    return int(dict(readings)["MemAvailable"]), int(dict(readings)["MemFree"])


def _watch(identity, policy, owned):
    counts = (0, 0)
    deadline = time.monotonic() + policy["grace_seconds"]
    while True:
        time.sleep(policy["poll_seconds"])
        try:
            if identity not in docker._container_names():
                return
            if docker.verify_owned(identity, **owned) in docker._INACTIVE:
                return
            if time.monotonic() < deadline:
                continue
            counts = _pressure(policy, counts, *_memory())
            if max(counts) >= policy["consecutive_samples"]:
                break
        except (OSError, ValueError, KeyError, subprocess.SubprocessError):
            break
    raise RuntimeError("Trial memory protection tripped")


def _address(identity):
    return "\0os-trial-" + identity


def verify_limits(identity, limits):
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as probe:
        probe.connect(_address(identity))
    fmt = "{{.HostConfig.Memory}}|{{.HostConfig.MemorySwap}}"
    if docker._local("inspect", "--type", "container", "--format", fmt, identity) != (
            f"{limits['memory_bytes']}|{limits['memory_swap_bytes']}\n"):
        raise ValueError("unverified Trial caps")


def _supervise(command, locks, limits, owned):
    # Start the supervisor first. Agent loss cannot strand a successful launch
    # between receipt of the Docker ID and spawning its watcher.
    result = subprocess.run(command, pass_fds=locks, capture_output=True, check=True)
    identity = _receipt(result.stdout)
    for fd in locks:
        os.close(fd)
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as guard:
        try:
            guard.bind(_address(identity))
            docker.verify_owned(identity, **owned)
            verify_limits(identity, limits)
            _memory()
            os.write(1, result.stdout)
            os.close(1)
            _watch(identity, limits["watchdog"], owned)
        except BaseException:
            # Never stop by a recycled name. No automatic start or retry.
            names = docker._container_names()
            if names.get(identity) == owned["name"] and identity not in names.values():
                if docker.verify_owned(identity, **owned) not in docker._INACTIVE:
                    docker._local("stop", identity, timeout=120)
            raise


def _guarded(command, locks, limits, owned):
    import select

    child = subprocess.Popen(
        [sys.executable, "-B", "-m", "app.platform.linux._trial_runner"],
        cwd=Path(__file__).resolve().parents[3], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, start_new_session=True, pass_fds=locks)
    with child.stdout as receipt:
        with child.stdin as stream:
            stream.write(json.dumps([command, locks, limits, owned]).encode())
        if not select.select([receipt], [], [], 120)[0]:
            raise TimeoutError("watchdog launch unresolved")
        return _receipt(os.read(receipt.fileno(), 66))


def _composed(summary, spec, proof, image, serve, values, limits):
    container = proof["container"]
    cmd = [*docker._LOCAL_DOCKER, "run", "--pull=never", "--name", spec["qualified"]["container_name"],
           "--detach", "--gpus", "all", "--network", "host", "--ipc=host",
           "--ulimit", "memlock=-1", "--ulimit", "stack=67108864",
           "--label", "gepetto.profile_id=" + summary.display_name,
           "--label", "gepetto.profile_revision=" + summary.revision,
           *docker.trial_labels(summary.session, summary.bundle)]
    env = dict(container.get("env", {}))
    env.update(zip(container.get("env_names", []), values, strict=True))
    for key, value in sorted(env.items()):
        cmd.extend(["--env", f"{key}={value}"])
    for _, mount in sorted(container["mounts"].items()):
        cmd.extend(["--volume", mount])
    cmd.extend(["--memory", str(limits["memory_bytes"]), "--memory-swap", str(limits["memory_swap_bytes"])])
    return [*cmd, image, *serve]


def _check_limits(spec, argv, policy, limits):
    """Require the complete admitted plan before either process can start."""
    bound = _bound_policy(spec)
    memory = bound["memory"]
    if (policy != bound or not isinstance(limits, dict) or limits.keys() != {
            "gmu_millis", "estimated_kv_mib", "explicit_reserve_warning",
            "memory_bytes", "memory_swap_bytes", "watchdog"}
            or type(limits["explicit_reserve_warning"]) is not bool
            or type(limits["gmu_millis"]) is not int
            or limits["gmu_millis"] != round(float(argv[0]) * 1000)
            or str(memory["context_tokens"]) != argv[1]
            or type(limits["estimated_kv_mib"]) is not int
            or limits["estimated_kv_mib"] < memory["min_kv_mib"]
            or limits["watchdog"] != memory["watchdog"]
            or any(type(value) is not int for value in limits["watchdog"].values())):
        raise ValueError("missing or inconsistent Trial protection")
    budget = memory["fixed_estimate_mib"] + limits["estimated_kv_mib"]
    for key, cap in _caps(budget, memory["cgroup_slack_gib"]).items():
        if type(limits[key]) is not int or limits[key] != cap:
            raise ValueError("inconsistent Trial cap")


def dispatch(slot, material, limits, check):
    (summary, proof, image, _, invocation, _, spec, entry, files), argv, policy = material
    name = spec["qualified"]["container_name"]
    trial = summary.session, summary.bundle
    owned = dict(name=name, profile=summary.display_name, trial=trial)
    if "composition" in spec["metadata"]:
        if proof is None or invocation is None:
            raise ValueError("missing composed Trial evidence")
        _check_limits(spec, argv, policy, limits)
        _, values, serve = invocation
        cmd = _composed(summary, spec, proof, image, serve, values, limits)
        check()
        identity = _guarded(cmd, check.pass_fds, limits, owned)
        verify_limits(identity, limits)
    else:
        if ("activation" in spec["metadata"] or "composition" in spec
                or any(value is not None for value in (proof, invocation, policy, limits))
                or b"COMPOSED_LAUNCH_NOT_ADMITTED" in files[entry["start_script"]]):
            raise ValueError("unexpected composed Trial material")
        # Only the verified plain script and its small adjacent config. Never
        # source a composed preview or stage external asset bytes.
        with tempfile.TemporaryDirectory(dir=slot.root) as directory:
            for key in ("start_script", "config"):
                if entry[key]:
                    (Path(directory) / entry[key]).write_bytes(files[entry[key]])
            cmd = docker.mediated_command(Path(directory) / entry["start_script"], argv, name,
                                          reference=summary.image, pinned=image, trial=trial)
            check()
            result = subprocess.run(cmd, pass_fds=check.pass_fds, capture_output=True, timeout=120, check=True)
            identity = _receipt(result.stdout)
    docker.verify_owned(identity, **owned, launched=(image, summary.revision))
    if docker.named_container(name) != identity:
        raise ValueError("Trial name changed")
    check()
    return identity


if __name__ == "__main__":
    _supervise(*json.load(sys.stdin))
