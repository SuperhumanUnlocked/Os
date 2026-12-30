"""Installed Development bridge. No HTTP approval or deployment routes."""

import json
import os
import re
import signal
import sys
import time
from contextlib import closing, contextmanager
from contextvars import ContextVar
from dataclasses import asdict
from pathlib import Path

from ..platform.linux import _trial_guard
from . import _productive, _trial_deploy, resolver
from . import profile_inventory as inventory
from .models import TrialStart, TrialStop
from .profile_inventory import _canonical, _sha

_active = ContextVar("development_operation")


def require(condition):
    if not condition:
        raise PermissionError("unverified Development operation")


def _ports(lines, port, pid, instance, peer, *, connected=False):
    listeners = []
    clients = []
    for line in lines:
        fields = line.split()
        state, local, remote = fields[0], fields[3], fields[4]
        if state == "TIME-WAIT":
            continue
        require(not local.endswith(":8000"))
        if local.endswith(":8001") and state == "LISTEN":
            require(local == "127.0.0.1:8001" and re.findall(r"pid=(\d+)", line) == [str(pid)])
            listeners.append(local)
        elif local.endswith(f":{port}") and state == "LISTEN":
            require(instance and re.fullmatch("[a-f0-9]{64}", instance)
                    and re.search(r"/docker-" + instance + r"\.scope(?:\s|$)", line))
            listeners.append(local)
        elif local.endswith(f":{port}") or local.endswith(":8001"):
            require(state == "ESTAB" and remote.startswith("127.0.0.1:")
                    and any(other.split()[3:5] == [remote, local] and f"pid={peer}," in other for other in lines))
            if local.endswith(f":{port}"):
                clients.append(remote)
    require(listeners.count("127.0.0.1:8001") == 1 and len(listeners) <= 1 + bool(instance)
            and len(clients) == int(connected))
    return len(listeners) == 2


def _environment(w, proof, instance=None, *, connected=False):
    item = proof["item"]
    require(inventory.DEVELOPMENT and inventory._AGENT == w.DEV
            and w.development.boot_id() == proof["boot"]
            and not w.command(w.CTL, "list-jobs", "--no-legend", "--no-pager"))
    prod, dev = (w.unit(name, proof["account"]) for name in (w.PROD_UNIT, w.DEV_UNIT))
    require(not prod[0] and list(dev[:2]) == proof["process"] and dev[0] and dev[2][0] == item["unit"]
            and w.installation(proof, (prod, dev), offline=True) == proof["original"])
    w.check_workers({os.getpid(), dev[0]}, supervising=bool(instance))
    require(_sha(inventory._agent_release()) == item["code"]
            and _sha(inventory._installed_profiles()[3]) == item["profiles"]
            and w.document((w.DEV / "config/identity.json").read_bytes()) == proof["identity"])
    require(w.get("/info", development=True) == dict(
        proof["identity"], platform="linux", target_type="dgx_spark", agent_version=item["version"],
        release_id=item["release"], profile_bundle_version=item["bundle_version"], profile_bundle_id=item["bundle"]))
    return _ports(w.command("/usr/bin/ss", "-Hantp", "--cgroup").splitlines(),
                  proof["trial"]["port"], dev[0], instance, os.getppid(), connected=connected)


@contextmanager
def _exclusive(w):
    import fcntl

    fd = os.open(w.ROOT, os.O_DIRECTORY | os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield fd
    finally:
        os.close(fd)


def _v2(proof, expected, *, approve=False):
    args = dict(target=proof["target"], image=expected["binding"]["image"], served=expected["binding"]["served"])
    request = expected["request"]
    binding = _productive.Binding(**expected["binding"])
    require(binding.release == proof["item"]["payload"] and binding.client == proof["target"]["client_id"]
            and binding.device == proof["target"]["device_id"] and binding.bundle == request["profile_bundle_id"]
            and binding.revision == request["profile_revision"] and binding.display_name == request["profile_id"]
            and resolver._pinned_image(binding.image)[0] == binding.local_image)
    if approve:
        result = _productive.approve(_canonical(args["target"]), proof["item"]["payload"], request,
                                     assets=expected["assets"], **args)
    else:
        result, _ = _productive.verify(request, expected_profiles=expected["expected_profiles"], **args)
    require(asdict(result) == expected["binding"] and result.release == proof["item"]["payload"])
    return asdict(result)


def _frame(limit):
    header = sys.stdin.buffer.read(4)
    size = int.from_bytes(header, "big")
    require(len(header) == 4 and size <= limit)
    raw = sys.stdin.buffer.read(size)
    require(len(raw) == size)
    return raw


def _slot(w, proof, outer):
    target, payload = _frame(4096), _frame(64).decode("ascii")
    require(target == _canonical(proof["target"]) and payload == proof["item"]["payload"]
            and _frame(128).decode("ascii") == proof["account"])
    order = _frame(32 << 20)
    if not order:
        return json.loads(_trial_deploy._readback(target, payload))
    package = _frame(32 << 20)
    command = w.document(order)
    require(command["release"] == payload)
    if command["operation"] == "assign":
        require(_sha(package) == proof["trial"]["package"]
                and _sha(_canonical(command["launch"])) == proof["trial"]["launch"])
    _environment(w, proof)
    w.connected()

    def revalidate():
        _environment(w, proof)
        w.connected()

    with closing(_trial_deploy._receive(target, order, package or None, window=(outer, revalidate))) as exchange:
        frame = next(exchange)
        for phase in ("prepare", "commit"):
            signal.alarm(30)
            _send(frame)
            reply = _frame(65536)
            signal.alarm(3600 if phase == "prepare" else 30)
            _environment(w, proof)
            w.connected()
            try:
                frame = exchange.send(reply)
            except StopIteration as done:
                require(phase == "commit")
                return json.loads(done.value)
    raise ValueError("incomplete assignment")


def _send(raw):
    sys.stdout.buffer.write(len(raw).to_bytes(4, "big") + raw)
    sys.stdout.buffer.flush()


def bind(check, slot, request):
    """Run under both D6 locks, again immediately before each capable client."""
    w, proof, action, outer = _active.get()
    require(action["body"] == request.model_dump() and check.agent_manifest
            and _sha(check.agent_manifest) == proof["item"]["code"])
    check.pass_fds = (*check.pass_fds, outer)
    check.window_port = proof["trial"]["port"]

    def confirm():
        require(asdict(slot.summary()) == action["slot"])
        _environment(w, proof, getattr(request, "expected_instance_id", None))
        until = time.monotonic() + 30
        nonce = os.urandom(16).hex()
        w.send(dict(confirm=nonce))
        require(w.read() == nonce)
        _environment(w, proof, getattr(request, "expected_instance_id", None))
        if type(request) is TrialStart:
            slot._require_free(check)
        w.connected()
        check()
        require(time.monotonic() < until)

    check.window = confirm


def _survey(w, proof, action):
    state = resolver.runtime_state()
    require(state.live_complete and state.ollama == "INACTIVE" and state.occupancy in ("FREE", "TRIAL"))
    instance = None
    if state.occupancy == "TRIAL":
        require(len(state.live) == 1 and state.live[0].namespace == "trial")
        live = state.live[0]
        require((live.profile_id, live.session_id, live.bundle_id) ==
                (state.trial.profile_id, state.trial.session_id, state.trial.bundle_id))
        instance = live.instance_id
    else:
        require(not state.live)
        _trial_guard.require_recovery(persist=False)
    listening = _environment(w, proof, instance, connected=action.get("connected", False))
    with inventory.state_read() as finish:
        require(finish() == state.trial)
        if action.get("slot"):
            slot = inventory.TrialSlot("local", inventory._AGENT / "config/heavy",
                                       agent_root=inventory._AGENT / "releases", profiles_root=inventory._PROFILES)
            require(asdict(slot.summary()) == action["slot"])
    return dict(instance=instance, listening=listening, trial=state.trial.model_dump(), predecessor=proof["predecessor"])


def _runtime(w, proof):
    while True:
        signal.alarm(3600)
        action = w.read()
        signal.alarm(240)
        op = action["op"]
        if op == "close":
            return
        with _exclusive(w) as outer:
            if op == "survey" and action.get("stopped"):
                until = time.monotonic() + 8
                while time.monotonic() < until and (record := _trial_guard.read()) and (
                        record.instance_id == action.get("stopped") and _trial_guard._alive(record)):
                    time.sleep(0.1)
            result = _survey(w, proof, action)
            if op in ("start", "stop"):
                require(action["slot"]["bundle"] == proof["trial"]["package"])
                if op == "start":
                    require(not result["instance"])
                    _v2(proof, action["expected"])
                    request = TrialStart.model_validate(action["body"])
                else:
                    request = TrialStop.model_validate(action["body"])
                    require(result["instance"] == request.expected_instance_id)
                token = _active.set((w, proof, action, outer))
                try:
                    mutate = resolver.start_trial if op == "start" else resolver.stop_trial
                    result = mutate(request).model_dump()
                finally:
                    _active.reset(token)
            else:
                require(op == "survey")
            w.send(result)


def serve(w):
    import pwd

    proof = w.read()
    mode = proof["mode"]
    require(pwd.getpwuid(os.geteuid()).pw_name == proof["account"]
            and inventory.DEVELOPMENT and os.environ["HOME"] == str(inventory._DEV_ROOT / "home")
            and os.environ["TMPDIR"] == str(inventory._DEV_ROOT / "tmp"))
    for directory in ("home", "tmp", "device-agent/config"):
        path = inventory._DEV_ROOT / directory
        require(path.resolve(strict=True) == path)
    os.chdir(w.DEV / "current")
    require(Path.cwd() == w.DEV / "releases" / proof["item"]["release"])
    if mode == "runtime":
        w.send(proof["predecessor"])
        _runtime(w, proof)
        return
    with _exclusive(w) as outer:
        _environment(w, proof)
        w.send(proof["predecessor"])
        if mode == "slot":
            result = _slot(w, proof, outer)
        else:
            require(mode in ("approve", "verify"))
            expected = w.document(_frame(32 << 20))
            signal.alarm(3600 if mode == "approve" else 120)
            _environment(w, proof)
            w.connected()
            result = _v2(proof, expected, approve=mode == "approve")
        _environment(w, proof)
        _send(_canonical(result))
