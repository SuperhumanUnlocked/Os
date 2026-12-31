"""Transient receipt-bound observation. The lease never owns a launch lock."""
import asyncio
import hashlib
import time
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from ..platform.linux._startup import Journal, observe

Hex = Annotated[str, Field(pattern="^[0-9a-f]{64}$")]
Name = Annotated[str, Field(min_length=1, max_length=256)]


class Owner(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)
    attempt: Hex
    instance: Hex
    namespace: Literal["trial", "productive"]
    device: Name
    client: Name
    profile: Name
    revision: Hex
    session: Hex | None
    bundle: Hex | None


class Read(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    owner: Owner
    nonce: Hex
    resume: bool


class Lease:
    def __init__(self, state, owner):
        self.owner = owner
        self.journal = Journal()
        self.until = time.monotonic() + 8
        self.task = asyncio.create_task(self.run(state))

    async def run(self, state):
        reader = asyncio.create_task(observe(self.owner, self.journal))
        try:
            limit = time.monotonic() + 3600
            while (delay := min(limit, self.until) - time.monotonic()) > 0:
                await asyncio.sleep(delay)
        finally:
            reader.cancel()
            await asyncio.gather(reader, return_exceptions=True)
            if state.startup is self:
                state.startup = None


async def close(state):
    lease = getattr(state, "startup", None)
    if lease:
        lease.task.cancel()
        await asyncio.gather(lease.task, return_exceptions=True)
        if state.startup is lease:
            state.startup = None


async def snapshot(state, raw):
    if len(raw) > 2048:
        raise ValueError
    query = Read.model_validate_json(raw)
    owner = query.owner
    trial = owner.namespace == "trial"
    if trial != bool(owner.session) or trial != bool(owner.bundle):
        raise ValueError
    lease = getattr(state, "startup", None)
    if lease is None:
        if query.resume:
            raise ValueError
        state.startup = lease = Lease(state, owner)
    if owner != lease.owner:
        raise ValueError
    lease.until = time.monotonic() + 8
    return lease.journal.snapshot(hashlib.sha256(raw.encode()).hexdigest())
