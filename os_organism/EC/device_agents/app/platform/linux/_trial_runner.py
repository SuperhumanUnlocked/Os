"""Single dispatch client and independent memory supervisor for installed Trials."""

import json
import os
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import ExitStack
from pathlib import Path
from threading import Event

from ...core import _runtime_cache as cache
from ...core import profile_inventory as inventory
from ...core._trial_memory import _bound_policy, _caps
from ...core.models import TrialGuard
from . import _trial_guard as guard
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


def _verify_caps(identity, limits):
    fmt = "{{.HostConfig.Memory}}|{{.HostConfig.MemorySwap}}"
    if docker._local("inspect", "--type", "container", "--format", fmt, identity) != (
            f"{limits['memory_bytes']}|{limits['memory_swap_bytes']}\n"):
        raise ValueError("unverified Trial caps")


def verify_limits(identity, limits, trial):
    _verify_caps(identity, limits)
    guard.require_progress(identity, trial, limits["watchdog"])


def _exact(identity, owned):
    names = docker._container_names()
    if names.get(identity) != owned["name"] or identity in names.values():
        raise docker.OwnershipConflict
    docker.verify_owned(identity, **owned)
    names = docker._container_names()
    if names.get(identity) != owned["name"] or identity in names.values():
        raise docker.OwnershipConflict


def _observe(identity, owned, limits):
    names = docker._container_names()
    if identity not in names:
        return "exited" if docker.removal_confirmed(identity, owned["name"]) else "ownership"
    if identity in names.values() or names[identity] != owned["name"]:
        return "ownership"
    try:
        docker.verify_owned(identity, **owned)
    except ValueError:
        docker.verify_owned(identity, owned["name"], owned["profile"], inactive_only=True,
                            trial=owned["trial"], revision=owned["launched"][1])
        return "exited"
    try:
        _verify_caps(identity, limits)
    except Exception:
        return "caps"
    return "guarded"


def _intervene(identity, owned, attempted):
    # The launch descriptors are released on CLI completion. Acquire the same
    # pair afresh for a stop, including across Agent or supervisor loss.
    root = inventory._AGENT / "config" / "heavy"
    with inventory._activation() as active, inventory._locked(
            root / ".guard", lambda: inventory._directory(root), "r+b") as locked:
        _exact(identity, owned)
        active()
        locked()
        attempted.set()
        if docker._local("stop", identity, timeout=120, pass_fds=(active.fd, locked.fd)) != identity + "\n":
            raise ValueError("unverified Trial stop receipt")


def _launch(command, locks):
    try:
        result = subprocess.run(command, pass_fds=locks, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, check=True)
        return _receipt(result.stdout)
    finally:
        for fd in locks:
            os.close(fd)


def _http_connected(peer):
    # The SSH control session can outlive its forwarded TCP channel. Recheck
    # the exact pair after arming without spawning another inspecting client.
    local = f"0100007F:{8001:04X}"
    remote = f"0100007F:{peer:04X}"
    with Path("/proc/net/tcp").open("r", encoding="ascii") as table:
        return any(line.split()[1:4] == [local, remote, "01"] for line in table)


class _Watch:
    """Only the sampler changes evidence. Docker workers cannot delay its clock."""

    def __init__(self, limits, owned, operation, deadline):
        self.window = None
        self.limits = limits
        self.owned = owned
        self.deadline = deadline
        self.policy = policy = limits["watchdog"]
        self.interval = policy["poll_seconds"] * 1000
        self.counts = (0, 0)
        self.reply_open = True
        self.launch = self.probe = self.stop = None
        self.attempted = Event()
        self.health = None
        self.retry_stop = 0
        self.timeouts = 0
        self.next_probe = 0
        self.next_sample = 0
        session, bundle = _progress_key(owned)
        self.record = TrialGuard(
            operation=operation, candidate_session_id=session, candidate_bundle_id=bundle,
            instance_id=None, phase="pending", trigger=None, intervention="none",
            started_ms=guard.now(), sampled_ms=0, updated_ms=0, tripped_ms=None, intervention_ms=None,
            samples=0, available_kib=0, free_kib=0, poll_seconds=policy["poll_seconds"],
            consecutive_samples=policy["consecutive_samples"],
            available_floor_gib=policy["available_floor_gib"], free_floor_gib=policy["free_floor_gib"],
            free_available_ceiling_gib=policy["free_available_ceiling_gib"])

    def trip(self, reason):
        record = self.record
        if record.trigger is None:
            # Revoke positive proof independently of the diagnostic filesystem.
            # The operation socket continues to exclude recovery.
            if self.health is not None:
                self.health.close()
            record.trigger = reason
            record.tripped_ms = guard.now()
            if record.samples:
                record.trigger_available_kib = record.available_kib
                record.trigger_free_kib = record.free_kib
            record.phase = "unresolved"
        if self.reply_open:
            self.reply_open = False
            os.close(1)

    def publish(self):
        self.record.updated_ms = guard.now()
        try:
            guard.save(self.record)
        except Exception:
            self.trip("record")

    def sample(self):
        record = self.record
        try:
            available, free = guard.memory()
        except Exception:
            self.trip("reading")
            self.next_sample = guard.now() + self.interval
            return
        now = guard.now()
        if self.next_sample and now - record.sampled_ms >= 2 * self.interval:
            self.trip("progress")
        record.samples += 1
        record.sampled_ms = now
        record.available_kib, record.free_kib = available, free
        self.counts = _pressure(self.policy, self.counts, available, free)
        if max(self.counts) >= self.policy["consecutive_samples"]:
            self.trip("pressure")
        self.next_sample = (self.next_sample or now) + self.interval
        if self.next_sample <= now:
            self.next_sample = now + self.interval

    def arm(self, pool, command, locks):
        if type(self.policy["grace_seconds"]) is not int or self.policy["grace_seconds"] != 0:
            raise ValueError("Trial guard requires zero grace")
        self.health = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.health.bind(guard.address(self.record.operation, proof=True))
        self.sample()
        self.publish()
        try:
            cache.admit(command)
        except cache.Refused:
            self.record.phase = "aborted"
            self.publish()
            raise
        now = guard.now()
        if self.record.trigger or now >= min(self.deadline, self.next_sample):
            self.trip("progress")
            self.record.phase = "aborted"
            self.publish()
            raise ValueError("Trial guard arming failed")
        if inventory.DEVELOPMENT:
            import select

            # The parent may have disappeared while the interpreter or arm
            # was blocked. Never issue a delayed launch on a dead channel.
            fd, parent, until, peer = self.window
            poll = select.poll()
            poll.register(fd, select.POLLIN | select.POLLERR | select.POLLHUP | select.POLLRDHUP)
            if (os.getppid() != parent or guard.now() >= until or poll.poll(0)
                    or not _http_connected(peer) or guard.now() >= min(until, self.next_sample) or poll.poll(0)):
                self.record.phase = "aborted"
                self.publish()
                raise PermissionError("Development channel expired")
            os.close(fd)
        self.launch = pool.submit(_launch, command, locks)

    def advance(self, pool):
        record = self.record
        now = guard.now()
        changed = now >= self.next_sample
        if changed:
            self.sample()
        if self.reply_open and guard.now() >= self.deadline:
            self.trip("dispatch")
            changed = True
        if self.launch and self.launch.done():
            if self.launch.cancelled():  # worker never ran
                self.trip("dispatch")
                record.phase = "aborted"
                self.publish()
                return False
            try:
                record.instance_id = self.launch.result()
            except Exception:
                # Client failure or unusable stdout cannot rule out execution.
                # Keep sampling without guessing an ID or retrying the launch.
                self.trip("dispatch")
            self.launch = None
            changed = True
        # Observe completion first so a fast stop cannot overwrite its final
        # outcome with "attempted" on the next tick.
        stop_done = self.stop is not None and self.stop.done()
        if self.attempted.is_set() and record.intervention_ms is None:
            record.intervention_ms = guard.now()
            record.intervention = "attempted"
            changed = True
        if stop_done:
            try:
                self.stop.result()
                record.intervention = "acknowledged"
            except (FileExistsError, TimeoutError, subprocess.TimeoutExpired) as exc:
                # The worker is finished. Only a clear event proves that no
                # stop could have been issued. Never reuse the previous probe.
                record.intervention = "unresolved"
                if not self.attempted.is_set():
                    if not isinstance(exc, FileExistsError):
                        self.timeouts += 1
                    if self.timeouts < 3:
                        record.intervention = "none"
                        self.retry_stop = guard.now() + 1000
            except Exception:
                record.intervention = "unresolved"
            self.stop = None
            changed = True
        if self.probe and self.probe.done():
            try:
                state = self.probe.result()
            except Exception:
                state = "ownership"
            self.probe = None
            self.next_probe = guard.now() + min(self.interval, 5000)
            changed = True
            if state == "exited" and not self.stop:
                record.phase = "exited"
                self.publish()
                return False
            if state in ("ownership", "caps"):
                self.trip(state)
            elif state == "guarded" and not record.trigger:
                record.phase = "guarded"
        if record.instance_id and (record.samples >= 2 or record.trigger):
            if record.trigger and record.intervention == "none" and now >= self.retry_stop:
                record.intervention = "verifying"
                self.stop = pool.submit(_intervene, record.instance_id, self.owned, self.attempted)
                changed = True
            if self.probe is None and now >= self.next_probe:
                self.probe = pool.submit(_observe, record.instance_id, self.owned, self.limits)
        if changed:
            self.publish()
        if self.reply_open and record.phase == "guarded" and record.samples >= 2:
            try:
                if guard.now() >= min(self.deadline, record.sampled_ms + 2 * self.interval):
                    self.trip("progress")
                else:
                    os.write(1, (record.instance_id + "\n").encode("ascii"))
                    os.close(1)
                    self.reply_open = False
            except OSError:
                self.trip("parent")
            if record.trigger:
                self.publish()
        return True

    def run(self, pool):
        while self.advance(pool):
            deadlines = [self.next_sample]
            if self.reply_open:
                deadlines.append(self.deadline)
            if self.record.instance_id and self.record.intervention == "none" and self.record.trigger:
                deadlines.append(self.retry_stop)
            if self.record.instance_id and not self.probe and (self.record.samples >= 2 or self.record.trigger):
                deadlines.append(self.next_probe)
            timeout = max(0, min(deadlines) - guard.now()) / 1000
            tasks = [task for task in (self.launch, self.probe, self.stop) if task]
            if tasks:
                wait(tasks, timeout=timeout, return_when=FIRST_COMPLETED)
            else:
                time.sleep(timeout)


def _supervise(command, locks, limits, owned, deadline, window=None):
    operation = secrets.token_hex(16)
    owned["launched"] = tuple(owned["launched"])
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as live, ThreadPoolExecutor(max_workers=3) as pool:
        live.bind(guard.address(operation))
        watch = _Watch(limits, owned, operation, deadline)
        watch.window = window
        try:
            watch.arm(pool, command, locks)
            watch.run(pool)
        finally:
            if watch.health is not None:
                watch.health.close()


def _guarded(command, locks, limits, owned, *, expected, window=None):
    import select

    # Check the effective pinned image before arming, never during sampling.
    image = owned["launched"][0]
    config = docker._image_config(image)
    if (config.get("Entrypoint"), config.get("Cmd")) != expected or command.count(image) != 1:
        raise PermissionError("changed image invocation")
    options = command[:command.index(image)]
    mounts = [options[i+1].split(":")[1] for i, arg in enumerate(options) if arg == "--volume"]
    if expected[0] == [docker.NVIDIA_ENTRYPOINT]:
        mounts.append("/opt/nvidia")
    overrides = [options[i+1] for i, arg in enumerate(options) if arg == "--env"]
    cache.image_paths(config.get("Env"), config.get("Volumes"), mounts, overrides=overrides)
    deadline = guard.now() + 120_000
    # An anonymous input avoids a blocking pipe write to a stalled child.
    with ExitStack() as stack:
        scratch = inventory._DEV_ROOT / "tmp" if inventory.DEVELOPMENT else None
        stream = stack.enter_context(tempfile.TemporaryFile(dir=scratch))
        passed = locks
        args = [command, locks, limits, owned, deadline]
        if inventory.DEVELOPMENT:
            channel, peer, until = window()
            fd = os.dup(channel)
            stack.callback(os.close, fd)
            passed = (*locks, fd)
            args.append((fd, os.getpid(), until, peer))
        stream.write(json.dumps(args).encode())
        stream.seek(0)
        child = subprocess.Popen(
            [sys.executable, "-B", "-m", "app.platform.linux._trial_runner"],
            cwd=Path(__file__).resolve().parents[3], stdin=stream, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, start_new_session=True, pass_fds=passed)
    with child.stdout as receipt:
        remaining = (deadline - guard.now()) / 1000
        if remaining <= 0 or not select.select([receipt], [], [], remaining)[0]:
            raise TimeoutError("watchdog launch unresolved")
        raw = os.read(receipt.fileno(), 66)
        if guard.now() >= deadline:
            raise TimeoutError("watchdog launch unresolved")
        return _receipt(raw)


def _composed(summary, spec, proof, image, serve, values, limits, device, scratch_bytes):
    container = proof["container"]
    cmd = [*docker._LOCAL_DOCKER, "run", "--pull=never", "--name", spec["qualified"]["container_name"],
           "--detach", "--gpus", "all", "--network", "host", "--ipc=host",
           "--ulimit", "memlock=-1", "--ulimit", "stack=67108864",
           "--label", "gepetto.profile_id=" + summary.display_name,
           "--label", "gepetto.profile_revision=" + summary.revision,
           *(docker.trial_labels(summary.session, summary.bundle) if hasattr(summary, "session") else [])]
    if inventory.DEVELOPMENT:
        cmd.extend(["--label", "gepetto.installation=development"])
    env = dict(container.get("env", {}))
    env.update(zip(container.get("env_names", []), values, strict=True))
    namespace = "trial" if hasattr(summary, "session") else "productive"
    cmd.extend(cache.frame(device, namespace, spec, proof, env, serve, scratch_bytes))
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
    # The cap rounds the budget down to whole GiB before adding slack.
    # Only the remaining bytes can back scratch inside that same cap.
    return limits["memory_bytes"] - (budget << 20)


def _progress_key(owned):
    if owned["trial"] is not None:
        return owned["trial"]
    # Productive supervision binds the pinned local image and profile revision.
    image, revision = owned["launched"]
    return image.removeprefix("sha256:"), revision


def protected(material, limits, check, *, trial, slot=None):
    from ...core._productive import Binding

    (summary, proof, image, _, invocation, _, spec, _, _), argv, policy = material
    if trial is None:
        if type(summary) is not Binding:
            raise ValueError("missing productive binding")
    elif trial != (summary.session, summary.bundle):
        raise ValueError("wrong Trial binding")
    owned = dict(name=spec["qualified"]["container_name"], profile=summary.display_name, trial=trial)
    if proof is None or invocation is None:
        raise ValueError("missing composed Trial evidence")
    scratch_bytes = _check_limits(spec, argv, policy, limits)
    _, values, serve = invocation
    device = (summary.device if trial is None else
              slot._record(summary.generation)["deployment"]["target"]["device_id"])
    cmd = _composed(summary, spec, proof, image, serve, values, limits, device, scratch_bytes)
    check()
    owned["launched"] = (image, summary.revision)
    if inventory.DEVELOPMENT:
        from ...core import resolver

        if spec["profile"]["port"] != check.window_port:
            raise ValueError("unbound served port")
        def authorize():
            confirmation = check.window()
            if resolver._memory_plan(policy, argv) != limits:
                raise ValueError("changed Development memory plan")
            return confirmation

        identity = _guarded(cmd, check.pass_fds, limits, owned, expected=invocation[0], window=authorize)
    else:
        identity = _guarded(cmd, check.pass_fds, limits, owned, expected=invocation[0])
    # Exact ownership and caps were checked before the supervisor replied.
    # Do not put another blocking Docker round trip outside its deadline.
    check()
    guard.require_progress(identity, _progress_key(owned), limits["watchdog"])
    return identity


def dispatch(slot, material, limits, check):
    (summary, proof, image, _, invocation, _, spec, entry, files), argv, policy = material
    name = spec["qualified"]["container_name"]
    trial = summary.session, summary.bundle
    owned = dict(name=name, profile=summary.display_name, trial=trial)
    if "composition" in spec["metadata"]:
        return protected(material, limits, check, trial=trial, slot=slot)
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
            if inventory.DEVELOPMENT:
                check.window()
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
    try:
        _supervise(*json.load(sys.stdin))
    except Exception:
        # Keep command, environment and diagnostic details off the channel.
        sys.exit(1)
