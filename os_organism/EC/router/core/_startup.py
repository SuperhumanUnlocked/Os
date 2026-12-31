"""Advisory startup telemetry, owned by the cold attempt, never a UI request."""
import asyncio
import hashlib
import json
import secrets
from contextlib import nullcontext
from typing import Literal

import httpx2
from pydantic import BaseModel, ConfigDict, Field


class Event(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    phase: Literal["PLE", "Draft", "KV", "Tuning", "Graphs", "Server", "Weights"]
    worker: str = Field(pattern=r"^(?:(?:Worker|EngineCore|APIServer)(?:_(?:DP|PP|TP|EP)\d{1,3}){0,4}(?:#\d{1,9})?)?$")
    run: int = Field(ge=1, le=1000000)
    count: list[int] | None

    def display(self):
        prefix = f"{self.worker} {self.phase}".strip()
        if self.count is None:
            return prefix
        n, total = self.count
        if not 0 <= n <= total <= 999999 or not total:
            raise ValueError
        return f"{prefix} {n}/{total}" + (f" pass {self.run}" if self.run > 1 else "")


class Snapshot(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    binding: str
    started: str | None = Field(pattern=r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,9})?Z$")
    sequence: int = Field(gt=0)
    age: int | None = Field(ge=0, le=3600)
    events: list[Event] = Field(max_length=8)
    warning: bool
    exited: bool
    fatal: bool
    lost: bool


async def pull(url, raw, window):
    channel = window.progress_request() if window else nullcontext(None)
    async with channel as trace, httpx2.AsyncClient(timeout=2, trust_env=False) as client:
        options = {"extensions": {"trace": trace}} if trace else {}
        headers = {"X-Os-Startup": raw, "Accept-Encoding": "identity", "Cache-Control": "no-store"}
        async with client.stream("GET", url + "/runtime/v2/startup", headers=headers, **options) as response:
            if response.status_code != 200:
                raise ValueError
            data = bytearray()
            async for chunk in response.aiter_raw(chunk_size=4096):
                if len(data) + len(chunk) > 4096:
                    raise ValueError
                data.extend(chunk)
            return Snapshot.model_validate_json(data)


class Progress:
    def __init__(self, url, state, device, client, profile, revision, selection=None, window=None):
        self.url, self.window = url, window
        self.enabled = getattr(state, "_startup", False) is True
        self.owner = dict(attempt=secrets.token_hex(32), device=device, client=client, profile=profile,
                          revision=revision, namespace="trial" if selection else "productive",
                          session=selection.candidate_session_id if selection else None,
                          bundle=selection.candidate_bundle_id if selection else None)
        self.clock = asyncio.get_running_loop().time
        self.begin = self.clock()
        self.received = self.begin
        self.deadline = None
        self.sequence = 0
        self.stamp = self.latest = None
        self.missed = False
        self.seen = set()

    def text(self, warming=False):
        now = self.clock()
        if self.deadline is None:
            return f"Dispatch pending / {int(now - self.begin)}s elapsed"
        phase = "Warmup" if warming else "Verifying"
        parts = [phase, f"{int(now - self.begin)}s elapsed", f"{max(0, int(self.deadline - now))}s left"]
        if self.missed or (self.enabled and now - self.received > 5):
            parts.append("progress stale")
        if self.latest:
            item = self.latest
            if item.lost:
                parts.append("observer interrupted")
            if item.warning:
                parts.append("warning observed")
            if item.exited or item.fatal:
                parts.append("exit signal" if item.exited else "fatal signal")
            if item.age is not None:
                parts.append(f"activity {item.age + int(now - self.received)}s ago")
            parts.extend(e.display() for e in item.events[-4:])
        elif not self.enabled:
            parts.append("progress unavailable")
        return " / ".join(parts)

    async def watch(self, instance, deadline, confirm):
        self.deadline = deadline
        self.received = self.clock()
        resume = False
        if not self.enabled:
            await asyncio.Future()
        while True:
            try:
                query = dict(owner=dict(self.owner, instance=instance), nonce=secrets.token_hex(32), resume=resume)
                raw = json.dumps(query, separators=(",", ":"))
                binding = hashlib.sha256(raw.encode()).hexdigest()
                sent = self.clock()
                async with asyncio.timeout(2):
                    item = await pull(self.url, raw, self.window)
                if (self.clock() - sent >= 2 or item.binding != binding or item.sequence <= self.sequence
                        or self.stamp not in (None, item.started)):
                    raise ValueError
                resume = True
                if item.started:
                    for event in item.events:
                        event.display()
                    self.sequence, self.stamp = item.sequence, item.started
                    self.latest, self.received, self.missed = item, self.clock(), False
                elif item.lost:
                    self.missed = True
                signals = {key for key in ("fatal", "exited") if item.started and getattr(item, key)}
                if signals - self.seen:
                    async with asyncio.timeout(5):
                        gone = await confirm()
                    if gone is True:
                        return
                    if gone is False:
                        self.seen.update(signals)
            except Exception:
                self.missed = True
            await asyncio.sleep(2)
