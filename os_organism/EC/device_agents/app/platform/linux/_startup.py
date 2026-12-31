"""One leased local log stream plus independent exact lifecycle observations."""
import asyncio
import json
import re
import sys
import time
from datetime import datetime

from . import container_inspector as docker

_LIMIT = 2 << 20
_PHASES = {
    "PLE": r"\bPLE\b|per.layer.embedding",
    "Draft": r"\bdraft\b|speculative model",
    "KV": r"\bKV[ _-](?:cache|sizing)\b",
    "Tuning": r"auto.?tun|tuning kernels|kernel tuning",
    "Graphs": r"cuda.?graph|capturing graphs",
    "Server": r"application startup complete|starting .*server|uvicorn running",
    "Weights": r"loading .{0,100}?(?:shard|weight|model)|safetensors|model loading took",
}
_WORKER = re.compile(r"\b(EngineCore|Worker|APIServer)((?:_(?:DP|PP|TP|EP)\d{1,3}){0,4})(?: pid=(\d{1,9}))?\b")
_COUNTER = re.compile(r"(?<![\d./])(\d{1,6})\s*/\s*(\d{1,6})(?![\d./])")
_FORMAT = docker._STATE_FORMAT + "|{{.State.StartedAt}}|{{.RestartCount}}"


class Journal:
    def __init__(self):
        self.partial = b""
        self.skip = False
        self.continuation = ""
        self.events = {}
        self.activity = None
        self.warning = self.fatal = self.exited = self.lost = False
        self.stamp = None
        self.sequence = 0

    def feed(self, chunk):
        lines = re.split(rb"([\r\n])", self.partial + chunk)
        self.partial = lines.pop()
        for line, end in zip(lines[::2], lines[1::2]):
            if not self.skip and len(line) <= 2048:
                self.parse(re.sub(rb"\x1b\[[0-9;]*[a-zA-Z]", b"", line).decode("ascii", "replace"))
            if end != b"\r" or self.skip or len(line) > 2048:
                self.continuation = ""
            self.skip = False
        if len(self.partial) > 2048:
            self.partial = b""
            self.skip = True

    def parse(self, line):
        if re.search(r"\b(?:WARN(?:ING)?|ERROR)\b", line):
            self.warning = True
        if re.search(r"CUDA out of memory|Engine core initialization failed|^FATAL\b", line, re.I):
            self.fatal = True
        if re.search(r"\b(?:WARN(?:ING)?|ERROR|FATAL)\b", line):
            return
        phases = [name for name, pattern in _PHASES.items() if re.search(pattern, line, re.I)]
        if len(phases) > 1 and "Weights" in phases:
            phases.remove("Weights")
        workers = _WORKER.findall(line)
        worker = self.continuation
        if workers:
            name, rank, pid = workers[0]
            worker = name + rank + ("#" + pid if pid else "")
        self.continuation = worker if len(workers) <= 1 else ""
        if len(phases) != 1 or len(workers) > 1:
            return
        key = phases[0], worker
        old = self.events.get(key)
        if old is None and len(self.events) >= 32:
            return
        counts = _COUNTER.findall(line)
        pair = None
        if len(counts) == 1 and re.search(r"shard|it/s|s/it|\d%|graph", line, re.I):
            n, total = map(int, counts[0])
            if 0 <= n <= total and total:
                pair = [n, total]
        turn = 1
        if old:
            previous, turn = old
            if pair is None or pair == previous:
                return
            if previous and (previous[1] != pair[1] or previous[0] > pair[0]):
                turn += 1
            del self.events[key]
        self.events[key] = (pair, turn)
        self.activity = time.monotonic()

    def snapshot(self, binding):
        self.sequence += 1
        return dict(binding=binding, started=self.stamp, sequence=self.sequence,
                    age=int(time.monotonic() - self.activity) if self.activity is not None else None,
                    events=[dict(phase=p, worker=w, count=n, run=r)
                            for (p, w), (n, r) in list(self.events.items())[-8:]],
                    warning=self.warning, fatal=self.fatal, exited=self.exited, lost=self.lost)


def inspect(owner):
    from ...core import agent_info

    identity = agent_info._identity_fields()
    if (identity["device_id"], identity["client_id"]) != (owner.device, owner.client):
        raise ValueError
    fields = docker._local("inspect", "--type", "container", "--format", _FORMAT,
                           owner.instance, timeout=2).rstrip("\n").split("|")
    labels = [json.dumps(v) if v else "" for v in (owner.profile, owner.revision, owner.session, owner.bundle)]
    if (len(fields) != 19 or fields[0] != owner.instance or fields[13:17] != labels
            or fields[11] != "labels" + "+" * sum(map(bool, labels))
            or not fields[12].startswith("/vllm_") or fields[18] != "0"):
        raise ValueError
    return fields[17], fields[1] in ("exited", "dead")


def absent(instance):
    return docker._local("ps", "-a", "--no-trunc", "--filter", "id=" + instance,
                         "--format", "{{.ID}}", timeout=2) == ""


async def follow(owner, journal):
    try:
        child = await asyncio.create_subprocess_exec(
            *docker._LOCAL_DOCKER, "logs", "--since", journal.stamp, "--tail", "2048", "--follow", owner.instance,
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            limit=8192, env={"PATH": "/usr/local/bin:/usr/bin:/bin", "LC_ALL": "C"})
        try:
            remaining = _LIMIT
            while remaining and (chunk := await child.stdout.read(min(4096, remaining))):
                remaining -= len(chunk)
                journal.feed(chunk)
                await asyncio.sleep(0)
        finally:
            if child.returncode is None:
                try:
                    child.kill()
                except ProcessLookupError:
                    pass
            await child.communicate()
    except Exception:
        pass
    journal.lost = True


async def observe(owner, journal):
    if sys.platform != "linux":
        journal.lost = True
        return
    reader = None
    try:
        while True:
            try:
                stamp, exited = await asyncio.to_thread(inspect, owner)
            except Exception:
                journal.lost = True
                if reader:
                    try:
                        if await asyncio.to_thread(absent, owner.instance):
                            journal.exited = True
                            return
                    except Exception:
                        pass
                await asyncio.sleep(1)
                continue
            if reader is None:
                if not -2 <= time.time() - datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp() <= 180:
                    return
                journal.stamp = stamp
            if stamp != journal.stamp:
                journal.exited = True
                return
            if exited:
                journal.exited = True
                return
            if reader is None:
                reader = asyncio.create_task(follow(owner, journal))
            await asyncio.sleep(1)
    finally:
        journal.lost = True
        if reader:
            reader.cancel()
            await asyncio.gather(reader, return_exceptions=True)
