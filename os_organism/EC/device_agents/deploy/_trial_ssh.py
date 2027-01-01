"""Fixed installed Trial bridge. Only framed stdin carries deployment data."""

import asyncio
import os
import shlex
import subprocess
from contextlib import asynccontextmanager
from pathlib import Path

# Executed by the installed interpreter, never written to the Device. Keep
# stdin open through the result. A lost channel interrupts even long intake.
_BRIDGE = r"""
import json, os, pwd, select, signal, sys, threading
from contextlib import closing
from pathlib import Path

def disconnected():
    poll = select.poll()
    poll.register(0, select.POLLHUP | select.POLLERR | select.POLLRDHUP)
    poll.poll()
    os.kill(os.getpid(), signal.SIGHUP)

def abort(*args):
    raise EOFError("EC disconnected")

signal.signal(signal.SIGHUP, abort)
signal.signal(signal.SIGALRM, abort)
signal.alarm(90)
threading.Thread(target=disconnected, daemon=True).start()
base = Path("/opt/os_organism/device-agent")
active = (base / "current").resolve(strict=True)
if Path(sys.prefix).resolve() != active / "venv":
    raise PermissionError("inactive interpreter")
sys.path.insert(0, str(active))
"""

_EXCHANGE = r"""
from app.core._trial_deploy import _readback, _receive

def read(limit):
    header = sys.stdin.buffer.read(4)
    size = int.from_bytes(header, "big")
    if len(header) != 4 or size > limit:
        raise ValueError("bad frame")
    data = sys.stdin.buffer.read(size)
    if len(data) != size:
        raise EOFError()
    return data

def send(data):
    if not 0 < len(data) <= 65536:
        raise ValueError("bad response")
    sys.stdout.buffer.write(len(data).to_bytes(4, "big") + data)
    sys.stdout.buffer.flush()

binding = read(4096)
release = read(64).decode("ascii")
account = read(128).decode("ascii")
if pwd.getpwuid(os.geteuid()).pw_name != account:
    raise PermissionError("wrong SSH account")
# Corroboration only. Never select a target from reporting identity.
with (base / "config/identity.json").open("rb") as source:
    data = source.read(4097)
    if len(data) > 4096:
        raise ValueError("oversized identity report")
    report = json.loads(data)
if any(report[k] != v for k, v in json.loads(binding).items()):
    raise PermissionError("contradictory inventory")
order = read(32 << 20)
if not order:
    send(_readback(binding, release))
else:
    package = read(32 << 20)
    if json.loads(order)["release"] != release:
        raise PermissionError("wrong payload")
    with closing(_receive(binding, order, package or None)) as exchange:
        frame = next(exchange)
        for phase in ("prepare", "commit"):
            signal.alarm(30)
            send(frame)
            reply = read(65536)
            signal.alarm(3600 if phase == "prepare" else 30)
            try:
                frame = exchange.send(reply)
            except StopIteration as done:
                if phase != "commit":
                    raise
                send(done.value)
                break
        else:
            raise ValueError("missing terminal result")
"""

_COMMAND = (
    'exec /usr/bin/env -i HOME="$HOME" PATH=/usr/local/bin:/usr/bin:/bin '
    'OS_ORGANISM_SPECS_DIR=/opt/os_organism/profiles/current/specs '
    'OS_ORGANISM_SCRIPTS_DIR=/opt/os_organism/profiles/current/scripts '
    '/opt/os_organism/device-agent/current/venv/bin/python -I -B -c '
    + shlex.quote(_BRIDGE + _EXCHANGE)
)


def _argv(target):
    ssh = Path(os.environ["SystemRoot"]) / "System32/OpenSSH/ssh.exe"
    return [
        str(ssh), "-F", "none", "-T", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes",
        "-oUpdateHostKeys=no", "-oGlobalKnownHostsFile=none", "-oUserKnownHostsFile=~/.ssh/known_hosts",
        "-oConnectTimeout=10", "-oServerAliveInterval=10", "-oServerAliveCountMax=2",
        "-oClearAllForwardings=yes", "-l", target.ssh_user, "--", target.host, _COMMAND,
    ]


class _Channel:
    def __init__(self, process):
        self.process = process

    async def send(self, *frames):
        async with asyncio.timeout(60):
            for frame in frames:
                self.process.stdin.write(len(frame).to_bytes(4, "big") + frame)
                await self.process.stdin.drain()

    async def receive(self, timeout=45):
        async with asyncio.timeout(timeout):
            stream = self.process.stdout
            size = int.from_bytes(await stream.readexactly(4), "big")
            if not 0 < size <= 65536:
                raise ValueError("invalid Trial output length")
            return await stream.readexactly(size)


def channel(target):
    return _transport(_argv(target))


@asynccontextmanager
async def _transport(argv):
    # CreateProcess counts UTF-16 units after quoting. The remote shell
    # receives one argument, including any embedded Python source.
    if len(subprocess.list2cmdline(argv).encode("utf-16-le")) >= 64000 or len(argv[-1].encode()) >= 131072:
        raise ValueError("oversized SSH command")
    async with asyncio.timeout(20):
        process = await asyncio.create_subprocess_exec(
            *argv, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL, limit=65536)
    try:
        yield _Channel(process)
        async with asyncio.timeout(10):
            if await process.stdout.read(1) or await process.wait():
                raise OSError("invalid Trial termination")
    finally:
        process.stdin.close()
        if process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            async with asyncio.timeout(5):
                # Drain the bounded reader after kill so pipe flow control
                # cannot prevent the subprocess transport from completing.
                while await process.stdout.read(65536):
                    pass
                await process.wait()
