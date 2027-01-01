"""One leased local log stream plus independent exact lifecycle observations."""
import asyncio
import copy
import json
import logging
import re
import struct
import sys
import time
from datetime import datetime

import httpx2

_LIMIT = 2 << 20
_INTERVAL = 1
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
        if (re.search(r"cache|flashinfer|triton|torchinductor", line, re.I)
                and re.search(r"corrupt|failed to write|permission denied|no space left|read.only file", line, re.I)):
            if not self.warning:
                logging.getLogger(__name__).warning("Suspected runtime cache corruption or write failure")
            self.warning = True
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


class Changed(ValueError):
    """Retire this lease's feed. Only an independent Router check can prove exit."""


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise Changed
    return result


async def inspect(client, owner):
    from ...core import agent_info, profile_inventory

    identity = await asyncio.to_thread(agent_info._identity_fields)
    if (identity["device_id"], identity["client_id"]) != (owner.device, owner.client):
        raise Changed
    async with client.stream("GET", owner.instance + "/json") as response:
        if response.status_code == 404:
            return None
        response.raise_for_status()
        raw = bytearray()
        async for part in response.aiter_raw():
            if len(raw) + len(part) > 256 * 1024:
                raise Changed
            raw.extend(part)
    doc = json.loads(raw, object_pairs_hook=_unique)
    config, state = doc["Config"], doc["State"]
    labels = config["Labels"]
    if (labels.get("gepetto.installation") == "development") != profile_inventory.DEVELOPMENT:
        raise Changed
    values = (owner.profile, owner.revision, owner.session, owner.bundle)
    names = ("profile_id", "profile_revision", "candidate_session_id", "candidate_bundle_id")
    for name, value in zip(names, values):
        key = "gepetto." + name
        if (key in labels) != (value is not None) or labels.get(key) != value:
            raise Changed
    if (doc["Id"] != owner.instance or not doc["Name"].startswith("/vllm_")
            or type(doc["RestartCount"]) is not int or doc["RestartCount"] != 0
            or state["Restarting"] is not False or config["Tty"] is not False):
        raise Changed
    exited = state["Status"] in ("exited", "dead")
    if not exited and (state["Status"] != "running" or state["Running"] is not True):
        raise Changed
    stamp = state["StartedAt"]
    if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,9})?Z", stamp):
        raise Changed
    return stamp, doc["Name"], exited


class Feed:
    """Keep unverified output private. Never join lines across streams or gaps."""
    def __init__(self):
        self.draft = Journal()
        self.lines = {}

    def reset(self, source):
        self.lines.clear()
        self.draft = None if source is None else copy.deepcopy(source)

    def accept(self, stream, body):
        j = self.draft
        if j is None:
            return
        j.partial, j.skip, j.continuation = self.lines.get(stream, (b"", False, ""))
        j.feed(body)
        self.lines[stream] = j.partial, j.skip, j.continuation


async def follow(client, owner, stamp, feed):
    # Non-TTY Docker Engine log records have an eight-byte stdcopy header.
    seconds, _, fraction = stamp.removesuffix("Z").partition(".")
    epoch = int(datetime.fromisoformat(seconds + "+00:00").timestamp())
    params = dict(stdout=1, stderr=1, follow=1, tail=2048, since=f"{epoch}.{fraction or '0'}")
    async with client.stream("GET", owner.instance + "/logs", params=params, timeout=None) as response:
        response.raise_for_status()
        remaining = _LIMIT
        buffer = bytearray()
        draft = feed.draft
        async for part in response.aiter_raw():
            batch = feed.draft
            if not buffer:
                draft = batch
            buffer.extend(part[:remaining])
            remaining -= len(part)
            offset = 0
            while len(buffer) - offset >= 8:
                stream, size = struct.unpack_from(">B3xI", buffer, offset)
                if stream not in (1, 2) or not 0 < size <= 65536 or any(buffer[offset + 1:offset + 4]):
                    return
                end = offset + 8 + size
                if end > len(buffer):
                    break
                for start in range(offset + 8, end, 4096):
                    if draft is not batch or batch is not feed.draft:
                        break
                    feed.accept(stream, bytes(buffer[start:min(start + 4096, end)]))
                    await asyncio.sleep(0)
                offset = end
                draft = batch
            del buffer[:offset]
            if remaining <= 0:
                return


async def _watch(client, owner, journal):
    feed = Feed()
    reader = None
    try:
        while True:
            # Capture before issuing the probe. Bytes arriving during the probe
            # belong to the next interval, even if the response is delayed.
            pending = copy.deepcopy(feed.draft)
            try:
                async with asyncio.timeout(2):
                    result = await inspect(client, owner)
            except (TimeoutError, httpx2.TransportError, httpx2.HTTPStatusError, OSError):
                feed.reset(None)
                journal.lost = True
                await asyncio.sleep(_INTERVAL)
                continue
            if result is None:
                journal.exited = reader is not None
                return
            stamp, name, exited = result
            if reader is None:
                if not -2 <= time.time() - datetime.fromisoformat(stamp).timestamp() <= 180:
                    return
                journal.stamp = stamp
                original_name = name
            if stamp != journal.stamp or name != original_name:
                raise Changed
            if exited:
                journal.exited = True
                return
            if reader is None:
                reader = asyncio.create_task(follow(client, owner, stamp, feed))
            elif pending is not None:
                journal.events = pending.events
                journal.activity = pending.activity
                journal.warning = pending.warning
                journal.fatal = pending.fatal
            else:
                feed.reset(journal)
            journal.lost = reader.done()
            await asyncio.sleep(_INTERVAL)
    finally:
        journal.lost = True
        feed.reset(None)
        if reader:
            reader.cancel()
            await asyncio.gather(reader, return_exceptions=True)


async def observe(owner, journal):
    try:
        if sys.platform != "linux":
            return
        # A Docker CLI child would invalidate both Development process fences.
        # Dedicated transports bypass proxies, redirects and caller Docker contexts.
        transport = httpx2.AsyncHTTPTransport(uds="/var/run/docker.sock", trust_env=False)
        async with httpx2.AsyncClient(transport=transport, trust_env=False, follow_redirects=False,
                                     headers={"Accept-Encoding": "identity"},
                                     base_url="http://localhost/v1.45/containers/") as client:
            await _watch(client, owner, journal)
    except Exception:
        # No upstream body, local environment or command detail crosses this seam.
        pass
    finally:
        journal.lost = True
