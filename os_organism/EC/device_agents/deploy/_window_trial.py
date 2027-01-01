"""Private PL adapter. Only an already active, pinned mixed window can enter."""

import asyncio
import os
import re
import shlex
import subprocess
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path

import httpx2

from . import _development, _trial, _trial_cli, _trial_ssh, _window, single_flight
from ._window import encode
from ._window_admission import _digest, _file, admit
from ._window_device import document, require

_AGENT = 18001
_MODEL = 18199


def inputs(auth):
    path = auth.home / ("v2-" + auth.approval["attempt"] + ".json")
    if not os.path.lexists(path):
        return None
    data = document(_file(path))
    require(set(data) == {"reservation", "manifest", "expected", "trial"}
            and data["reservation"] == _digest(encode(auth.approval)), "wrong V2 reservation")
    trial = data["trial"]
    require(set(trial) == {"port", "package", "launch"} and type(trial["port"]) is int
            and 1024 <= trial["port"] <= 65535 and trial["port"] not in (8000, 8001)
            and all(re.fullmatch("[0-9a-f]{64}", trial[k]) for k in ("package", "launch")),
            "wrong Trial pins")
    return data


def _selection(data):
    return _digest(encode({k: data[k] for k in ("manifest", "expected", "trial")}))


def local_registry():
    from os_organism.persistence import state_root

    from ._window_admission import _LANE

    path = state_root.registry_db_path()
    require(path.is_relative_to(_LANE) and path.resolve(strict=True) == path
            and not state_root.productive_marker(path) and path.stat().st_nlink == 1,
            "isolated Registry required")
    for suffix in ("-wal", "-shm", "-journal"):
        side = Path(str(path) + suffix)
        if os.path.lexists(side):
            require(side.resolve(strict=True) == side and side.stat().st_nlink == 1, "linked Registry state")
    return path


def check_host():
    from os_organism.persistence import state_root

    from ._window_admission import _LANE

    local_registry()
    for root in (state_root.resolve_state_root(), state_root.logs_dir(), state_root.store_dir("assessment")):
        require(root.is_relative_to(_LANE) and root.resolve() == root and not state_root.productive_marker(root),
                "Lane-local state required")


def mixed_release(auth, directory):
    data = inputs(auth)
    if not data:
        return {}
    from os_organism.EC.profiles.reconcile import _client_rows
    from os_organism.EC.registry.generator import generate_client_release
    from os_organism.EC.registry.store import RegistryStore
    path = local_registry()
    with RegistryStore(path) as store:
        rows = _client_rows(store, "internal_2")
    release = generate_client_release(rows, directory, client_id="internal_2", productive_composition=True,
                                      asset_manifests=tuple(data["manifest"]))
    expected = data["expected"]
    n = len(release.generated_profiles)
    guarded = sum(f.content.endswith("exit 126 # DEVICE_GUARD_REQUIRED\n") for f in release.files)
    require(not release.refusals and 0 < guarded < n and set(release.generated_profiles) == set(expected["expected_profiles"])
            and release.profile_bundle_id == expected["request"]["profile_bundle_id"], "unexpected mixed bundle")
    return dict(bundle=release.profile_bundle_id, count=n, port=data["trial"]["port"], v2=_selection(data))


def _ports(pid=None, *, model=None, guard=None, progress=None, effect=None):
    expected = []
    for sock, destination in ((model, _MODEL), (guard, _AGENT), (progress, _AGENT), (effect, _AGENT)):
        if sock is None:
            continue
        host, source = sock.getsockname()
        require(pid and host == "127.0.0.1" and 0 < source <= 65535 and source not in (_MODEL, _AGENT)
                and sock.getpeername() == (host, destination), "wrong forward socket")
        require((source, destination) not in expected, "duplicate forward socket")
        expected.append((source, destination))
    # The process handle remains open. Do not accept an unrelated loopback proxy.
    cmd = ("$ErrorActionPreference='Stop'; @(Get-NetTCPConnection | Where-Object "
           "{($_.LocalPort -in 18001,18199 -or ($_.RemoteAddress -eq '127.0.0.1' -and "
           "$_.RemotePort -in 18001,18199)) -and $_.State -ne 'TimeWait'} | "
           "ForEach-Object { @($_.LocalAddress,$_.LocalPort,$_.OwningProcess,$_.State.ToString(),"
           "$_.RemotePort,$_.RemoteAddress) -join ',' })")
    rows = subprocess.check_output(
        [str(Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"),
         "-NoProfile", "-NonInteractive", "-Command", cmd], text=True, timeout=10).splitlines()
    listeners = []
    local = []
    remote = []
    for row in rows:
        address, port, owner, state, peer, remote_host = row.split(",")
        port, peer = int(port), int(peer)
        require(pid and address == "127.0.0.1", "foreign forward")
        if state != "Listen":
            require(remote_host == "127.0.0.1", "foreign channel peer")
        if peer in (_AGENT, _MODEL):
            require(int(owner) == os.getpid() and state == "Established", "direct forward client")
            local.append((port, peer))
            continue
        require(int(owner) == pid, "foreign listener")
        if state == "Listen":
            require(peer == 0, "unexpected listener peer")
            listeners.append(port)
        else:
            require(state == "Established", "unexpected channel")
            remote.append((peer, port))
    require(sorted(local) == sorted(remote) == sorted(expected), "unexpected forward client")
    require(sorted(listeners) == ([_AGENT, _MODEL] if pid else []), "missing or competing forward")


def drained(auth):
    require(not any(os.path.lexists(auth.home / k) for k in ("trial.pending", "channel.pending")),
            "Development writer, tunnel or dispatch unresolved")
    _ports()


def _argv(machine, port):
    argv = _trial_ssh._argv(machine)
    env = ("exec /usr/bin/env -i HOME=/opt/os_organism-dev/home TMPDIR=/opt/os_organism-dev/tmp "
           "XDG_CACHE_HOME=/opt/os_organism-dev/home/.cache PATH=/usr/local/bin:/usr/bin:/bin "
           "OS_ORGANISM_IDENTITY_FILE=/opt/os_organism-dev/device-agent/config/identity.json "
           "OS_ORGANISM_SPECS_DIR=/opt/os_organism-dev/profiles/current/specs "
           "OS_ORGANISM_SCRIPTS_DIR=/opt/os_organism-dev/profiles/current/scripts "
           "/opt/os_organism-dev/device-agent/current/venv/bin/python -I -B -c ")
    prefix = _trial_ssh._BRIDGE.replace("/opt/os_organism/", "/opt/os_organism-dev/")
    argv[-1] = env + shlex.quote(prefix + _window.bridge(trial=True))
    if port:
        index = argv.index("-oClearAllForwardings=yes")
        argv[index:index+1] = ["-oExitOnForwardFailure=yes", "-L", "127.0.0.1:18001:127.0.0.1:8001",
                               "-L", f"127.0.0.1:18199:127.0.0.1:{port}"]
    require(len(subprocess.list2cmdline(argv)) < 32000, "oversized window bridge")
    return argv


class Window:
    url = "http://127.0.0.1:18001"
    model = ("127.0.0.1", _MODEL)

    def __init__(self, attempt):
        self.auth = auth = admit(attempt)
        self.machine = m = auth.machine
        self.target = dict(device_id=m.device_id, client_id=m.client_id)
        self.endpoint = auth.approval["endpoint"]
        self.pending = auth.home / "trial.pending"
        self.marker = auth.home / "channel.pending"
        self.path = auth.home / (_window._KEY + ".json")
        self.record = old = _window.journal(self.path, auth.approval)
        require(old and old["phase"] == "DEVELOPMENT" and old["owner"] == auth.approval
                and old["result"]["state"] == "DEVELOPMENT" and old["original"] == old["result"]["original"]
                and old["boot"] == old["result"]["boot"], "inactive window")
        _window.verify(old["result"], auth.approval)
        self.item = item = _development.selected(old["store"], "current")
        self.data = data = inputs(auth)
        require(data and item.get("v2") == _selection(data) and item["payload"] == _trial._payload()
                and old["candidate"]["source"] == auth.approval["source"]
                and _development.equivalent(item, old["candidate"])
                and item["unit"] == _development.unit_hash(m), "unbound generation")
        self.release = item["payload"]
        self.trust = _digest(encode(old))
        self.port = data["trial"]["port"]
        self.proof = dict(account=m.ssh_user, group=m.service_group, original=old["original"],
                          identity={k: getattr(m, k) for k in ("client_id", "device_id", "agent_id", "device_name")},
                          boot=old["boot"], process=old["result"]["process"], item=item,
                          payload=auth.approval["payload"], target=self.target, trial=data["trial"],
                          attempt=attempt, source=auth.approval["source"], predecessor=self.trust)
        self.wire = None
        self.slot = None
        self.failed = False
        self.listening = False
        self.stopped = None
        self.busy = asyncio.Lock()
        self.model_socket = self.guard_socket = None
        self.guard_connecting = None

    def check(self):
        _window.check(self.auth)
        require(not self.failed and _window.journal(self.path, self.auth.approval) == self.record
                and inputs(self.auth) == self.data, "lost window")

    @contextmanager
    def hold(self):
        with single_flight._hold(_window._KEY, self.auth.home), single_flight.single_flight(
                self.machine, locks_dir_override=self.auth.locks):
            self.check()
            yield

    @asynccontextmanager
    async def connection(self, mode):
        forward = mode == "runtime"
        async with _trial_ssh._transport(_argv(self.machine, self.port if forward else None)) as wire:
            await wire.send(encode(dict(self.proof, mode=mode)))
            require(document(await wire.receive()) == self.trust, "wrong channel")
            self.check()
            yield wire

    def open(self):
        return self.connection("slot")

    async def assignment(self, operation, previous=None, *, launch=None, package=None, changed=()):
        with self.hold():
            require(not os.path.lexists(self.marker), "channel not drained")
            _ports()
            if operation == "recover":
                return await _trial._recover(self)
            drained(self.auth)
            if operation == "read":
                return await _trial._readback(self)
            if operation == "assign":
                pins = self.data["trial"]
                require(_digest(package) == pins["package"] and _digest(encode(launch)) == pins["launch"],
                        "wrong approved Trial")
            order = _trial_cli._order(self, operation, previous, list(changed), launch, package)
            return await _trial._transition(self, order, package)

    async def v2(self, *, approve=False):
        with self.hold():
            drained(self.auth)
            async with self.connection("approve" if approve else "verify") as wire:
                await wire.send(encode(self.data["expected"]))
                result = document(await wire.receive(3630 if approve else 120))
                require(result == self.data["expected"]["binding"], "wrong V2 result")
            self.check()
            return result

    progress_socket = progress_connecting = None
    effect_socket = effect_connecting = None

    def guard_request(self):
        return self._agent_request("guard")

    def progress_request(self):
        return self._agent_request("progress")

    @asynccontextmanager
    async def _agent_request(self, kind):
        """Attribute the independent GET only for the lifetime of its own transport."""
        require(getattr(self, kind + '_connecting') is None, "overlapping Agent reads")
        connected = asyncio.Event()
        setattr(self, kind + '_connecting', connected)

        async def trace(event, info):
            if event == "connection.connect_tcp.complete":
                require(not connected.is_set(), "duplicate Agent socket")
                sock = info["return_value"].get_extra_info("socket")
                require(sock is not None and sock.getpeername() == ("127.0.0.1", _AGENT), "wrong Agent peer")
                setattr(self, kind + '_socket', sock)
                connected.set()

        try:
            yield trace
            require(connected.is_set(), "unattributed Agent read")
        finally:
            setattr(self, kind + '_socket', None)
            setattr(self, kind + '_connecting', None)
            connected.set()

    async def _channel_check(self):
        # The kernel can see a new connection before the transport callback runs.
        while pending := [e for e in (self.guard_connecting, self.progress_connecting, self.effect_connecting)
                          if e is not None and not e.is_set()]:
            await pending[0].wait()
        self.check()
        require(self.wire and self.wire.process.returncode is None and not os.path.lexists(self.pending)
                and _file(self.marker) == encode(self.decision), "interrupted window")
        _ports(self.wire.process.pid, model=self.model_socket, guard=self.guard_socket,
               progress=self.progress_socket, **({"effect": self.effect_socket} if self.effect_socket else {}))

    async def _dispatch(self, action):
        action["key"] = os.urandom(16).hex()
        async with self._agent_request("effect") as trace, httpx2.AsyncClient(
                timeout=180, trust_env=False) as client:
            request = client.build_request("POST", self.url + action["path"],
                                           json=action["body"], extensions={"trace": trace},
                                           headers={"X-Os-Window": action["key"]})
            await self.wire.send(encode(action))
            sending = asyncio.create_task(client.send(request))
            try:
                seen = set()
                while True:
                    result = document(await self.wire.receive(180))
                    if result == {"done": True}:
                        break
                    await self._channel_check()
                    require(self.effect_socket and not sending.done() and set(result) == {"confirm"}
                            and re.fullmatch("[a-f0-9]{32}", result["confirm"])
                            and result["confirm"] not in seen and len(seen) < 2, "unbound confirmation")
                    seen.add(result["confirm"])
                    self.decision.update(effect=action["op"])
                    _window.save(self.marker, self.decision)
                    await self._channel_check()
                    await self.wire.send(encode(result["confirm"]))
                response = await sending
                require(seen and response.status_code == 200, "unverified Agent effect")
                return document(response.content)
            finally:
                sending.cancel()
                await asyncio.gather(sending, return_exceptions=True)


    async def request(self, op, *, recovery=None, **extra):
        async with self.busy:
            with self.hold():
                try:
                    await self._channel_check()
                    action = dict(op=op, slot=self.slot, stopped=self.stopped, **extra)
                    if op == "effect":
                        require(self.slot["state"] == "EMPTY" and self.decision["effect"] is None
                                and extra["path"] in ("/runtime/v2/ollama/start", "/runtime/ollama/stop",
                                                      "/report-failure"), "wrong window action")
                        action["instance"] = self.decision["instance"]
                        result = await self._dispatch(action)
                        await self._channel_check()
                        require(result.get("ok") is True or result.get("success") is True, "effect unverified")
                        self.decision.update(effect=None)
                        _window.save(self.marker, self.decision)
                    elif op in ("start", "stop"):
                        action.update(path="/runtime/v2/heavy/" + op, instance=self.decision["instance"])
                        require(self.decision["effect"] is None, "pending dispatch")
                        if op == "start":
                            action["expected"] = {k: v for k, v in self.data["expected"].items() if k != "assets"}
                        require((op == "start" and self.decision["instance"] is None)
                                or (op == "stop" and self.decision["instance"] == extra["body"]["expected_instance_id"]),
                                "wrong dispatch predecessor")
                        result = await self._dispatch(action)
                        await self._channel_check()
                        require(result["outcome"] == ("STARTED" if op == "start" else "OFF")
                                and re.fullmatch("[0-9a-f]{64}", result["instance_id"])
                                and (op != "stop" or result["instance_id"] == self.decision["instance"]),
                                "lost dispatch receipt")
                        self.stopped = result["instance_id"] if op == "stop" else None
                        self.decision.update(effect=None, instance=result["instance_id"] if op == "start" else None)
                        _window.save(self.marker, self.decision)
                    else:
                        await self.wire.send(encode(action))
                        result = document(await self.wire.receive(180))
                        await self._channel_check()
                        expected = self.decision if recovery is None else recovery
                        require(result["predecessor"] == self.trust and result["instance"] == expected["instance"],
                                "changed Trial instance")
                        self.listening = result["listening"]
                        if recovery is not None:
                            self.decision = recovery
                            _window.save(self.marker, self.decision)
                    return result
                except BaseException:
                    self.failed = True
                    raise

    @asynccontextmanager
    async def runtime(self, slot, *, instance=None, recover=False):
        """Explicit PL re-entry needs exact live evidence. Never retry an uncertain mutation."""
        require(self.slot is None, "discard old channel before re-entry")
        slot = _trial._summary(slot)
        require(slot["state"] == "EMPTY" or slot["bundle"] == self.data["trial"]["package"], "wrong Trial slot")
        self.slot = slot
        self.decision = dict(binding=self.trust, slot=slot, instance=instance, effect=None)
        expected = self.decision
        with self.hold():
            _ports()
            require(not os.path.lexists(self.pending), "pending Trial decision")
            if recover:
                prior = document(_file(self.marker))
                require(prior["binding"] == self.trust and prior["slot"] == slot and (
                    (prior["effect"] == "start" and instance)
                    or (prior["effect"] == "stop" and not instance)
                    or (prior["effect"] is None and prior["instance"] == instance)), "unresolved dispatch")
                self.decision = prior
            else:
                drained(self.auth)
                _window.save(self.marker, self.decision)
        async with self.connection("runtime") as wire:
            self.wire = wire
            await self.request("survey", recovery=expected if recover else None)
            yield self
            await self.request("survey")
            await wire.send(encode(dict(op="close")))
        self.wire = None
        with self.hold():
            _ports()
            require(_file(self.marker) == encode(self.decision) and self.decision["effect"] is None,
                    "unresolved channel")
            self.marker.unlink()
