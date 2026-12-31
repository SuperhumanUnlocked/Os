"""A single monotonic budget spans model discovery, warmup and final evidence."""

import asyncio
import re

from ._agent_helpers import agent_get, cold_reads
from ._runtime_v2 import Refusal


class Failure(Refusal):
    """Only fixed diagnostics cross this boundary."""


class NotSent(Exception):
    """The transport proved it did not issue a warmup."""


def remaining(deadline):
    left = deadline - asyncio.get_running_loop().time()
    if left <= 0:
        raise TimeoutError
    return left


async def backoff(delays, index, deadline):
    delay = delays[min(index, len(delays) - 1)] if delays else 5
    await asyncio.sleep(min(max(1, delay), remaining(deadline)))
    remaining(deadline)


async def run(work, deadline, cancel, monitor=None, *, starting=True, progress=None):
    """Stop blocked probes on cancellation or independent supervision failure."""
    async def watch():
        while True:
            await monitor()
            await asyncio.sleep(1)

    with cold_reads.set(starting):
        tasks = [asyncio.create_task(work), asyncio.create_task(cancel.wait())]
        if monitor:
            tasks.append(asyncio.create_task(watch()))
        if progress is not None:
            tasks.append(asyncio.create_task(progress))
    try:
        async with asyncio.timeout_at(deadline):
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            if cancel.is_set():
                return None
            remaining(deadline)
            if monitor and tasks[2].done():
                tasks[2].result()
            if progress is not None and tasks[-1].done():
                tasks[-1].result()
                raise Failure("Started incarnation exited or changed")
            return tasks[0].result()
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


class Guard:
    def __init__(self, url, instance, key, window=None):
        self.window = window
        self.url, self.instance, self.key = url, instance, key
        self.lock = asyncio.Lock()
        self.operation = None
        self.last = (0, 0)
        self.progress_at = None

    async def check(self):
        async with self.lock:
            await self._read()

    async def _read(self):
        try:
            loop = asyncio.get_running_loop()
            requested = loop.time()
            async with asyncio.timeout(5):
                path = "/runtime/v2/trial/guard"
                if self.window is None:
                    proof = await agent_get(self.url, path, timeout=5)
                else:
                    async with self.window.guard_request() as trace:
                        proof = await agent_get(self.url, path, timeout=5, trace=trace)
            record = proof["guard"]
            if (record["instance_id"] != self.instance or
                    (record["candidate_session_id"], record["candidate_bundle_id"]) != self.key):
                raise Failure("Guard binding drift.")
            if record["trigger"] is not None or record["intervention"] != "none":
                raise Failure("Guard tripped or intervened.")
            operation = record["operation"]
            poll = record["poll_seconds"]
            samples, stamp = record["samples"], record["sampled_ms"]
            if (proof["fresh"] is not True or record["phase"] != "guarded"
                    or type(poll) is not int or not 1 <= poll <= 65536
                    or not re.fullmatch("[0-9a-f]{32}", operation)
                    or self.operation not in (None, operation)
                    or record["tripped_ms"] is not None or record["intervention_ms"] is not None
                    or any(type(n) is not int or not 0 <= n < 2**63
                           for n in (samples, stamp, record["started_ms"], record["updated_ms"]))
                    or not record["started_ms"] <= stamp <= record["updated_ms"]
                    or samples < max(2, self.last[0]) or stamp < self.last[1]):
                raise Failure("Guard progress lost.")
            if samples > self.last[0] and stamp > self.last[1]:
                self.progress_at = requested
            if self.progress_at is None or loop.time() - self.progress_at >= 2 * poll:
                raise Failure("Guard progress stalled.")
            self.operation = operation
            self.last = samples, stamp
        except Failure:
            raise
        except Exception as exc:
            raise Failure("Guard proof unavailable.") from exc
