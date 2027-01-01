"""Router-side validation of Agent runtime evidence. No cached launch permissions."""

import asyncio
import hashlib
import json
import math
import re
from ipaddress import ip_address
from typing import Literal
from urllib.parse import urlsplit

import httpx2
from pydantic import BaseModel, ConfigDict, Field, PrivateAttr

from ._agent_helpers import agent_get

_ID = r"^[0-9a-f]{64}$"
_PROFILE = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,254}$"


class Refusal(ValueError):
    pass


def full_id(value):
    return isinstance(value, str) and re.fullmatch(_ID, value) is not None


def check_composed(row, profile, overrides):
    from os_organism.EC.registry.launch_schema import composition_for_row

    from ..config.runtimes_loader import served_model

    protected = composition_for_row(row) is not None
    if protected and (overrides or profile.model_name != served_model(row)):
        raise Refusal("Composed launch override or served model mismatch")
    return protected


def check_launch(runtime, effective, overrides):
    """Reject incomplete previews and unsupported input before sending a command."""
    required = {"max_context", "container_name", "dtype", "quantization", "parser", "kv_cache_budget"}
    required.add("kv_cache_dtype" if runtime == "vllm" else "batch_size")
    if not required <= effective.keys() or overrides.keys() - {"kv_cache_budget"}:
        raise Refusal("Incomplete effective launch or unsupported override")
    for value in (effective["kv_cache_budget"], *overrides.values()):
        if type(value) not in (int, float) or not math.isfinite(value):
            raise Refusal("Invalid kv_cache_budget")


class _Assignment(BaseModel):
    state: Literal["UNKNOWN", "EMPTY", "ASSIGNED"]
    session_id: str | None
    bundle_id: str | None
    profile_id: str | None
    profile_revision: str | None
    expected_launch: str | None

    def coherent(self):
        ids = self.session_id, self.bundle_id, self.profile_revision, self.expected_launch
        if self.state == "ASSIGNED":
            return all(map(full_id, ids)) and re.fullmatch(_PROFILE, self.profile_id or "")
        return all(value is None for value in (*ids, self.profile_id))


class _Live(BaseModel):
    namespace: Literal["productive", "trial"]
    container_name: str = Field(pattern=r"^(vllm|trt)_[A-Za-z0-9_.-]{1,250}$")
    profile_id: str = Field(pattern=_PROFILE)
    instance_id: str = Field(pattern=_ID)
    session_id: str | None
    bundle_id: str | None

    def coherent(self):
        if self.namespace == "productive":
            return self.session_id is self.bundle_id is None
        return full_id(self.session_id) and full_id(self.bundle_id)


class State(BaseModel):
    _startup: bool = PrivateAttr(default=False)
    _live_binding: str | None = PrivateAttr(default=None)

    version: int
    operations: dict[str, list[str]]
    occupancy: Literal["UNKNOWN", "FREE", "OLLAMA", "PRODUCTIVE", "TRIAL", "PENDING", "CONFLICT"]
    ollama: Literal["UNKNOWN", "ACTIVE", "PENDING", "INACTIVE", "ABSENT"]
    trial: _Assignment
    live: list[_Live]
    live_complete: bool

    def check(self):
        if (self.version != 2 or not self.trial.coherent()
                or not all(item.coherent() for item in self.live)
                or len({item.instance_id for item in self.live}) != len(self.live)
                or len({item.container_name for item in self.live}) != len(self.live)
                or not {"service", "productive", "trial", "workload"} <= self.operations.keys()
                or any(len(set(ops)) != len(ops) or any(not op.strip() for op in ops)
                       for ops in self.operations.values())):
            raise Refusal("Agent runtime evidence unknown")
        if self.occupancy in {"UNKNOWN", "PENDING", "CONFLICT"}:
            return
        expected = "FREE"
        if self.live:
            expected = self.live[0].namespace.upper()
        elif self.ollama == "ACTIVE":
            expected = "OLLAMA"
        if (not self.live_complete or len(self.live) + (self.ollama == "ACTIVE") > 1
                or self.ollama in {"UNKNOWN", "PENDING"} or self.occupancy != expected
                or (expected == "FREE" and self.trial.state == "UNKNOWN")):
            raise Refusal("Agent runtime evidence incoherent")

    def require(self, group, *operations):
        if not set(operations) <= set(self.operations[group]):
            raise Refusal("Required Agent operation unsupported")

    def require_free(self):
        if self.occupancy != "FREE" or self.trial.state != "EMPTY":
            raise Refusal(f"Device not free ({self.occupancy}, Trial {self.trial.state})")

    def matches_revision(self, info, profile, identity, revision):
        """Missing live evidence leaves physical identification and exact stop intact."""
        if (not self.live_complete or self.occupancy != "PRODUCTIVE" or len(self.live) != 1
                or not self.productive(profile, identity) or not full_id(revision)
                or not full_id(self._live_binding)):
            return False
        fields = [info["device_id"], info["client_id"], "productive", profile.id,
                  profile.container_name, identity, revision]
        return self._live_binding == hashlib.sha256(json.dumps(fields, separators=(",", ":")).encode()).hexdigest()

    def productive(self, profile, identity):
        return any(item.namespace == "productive" and item.profile_id == profile.id
                   and item.container_name == profile.container_name and item.instance_id == identity
                   for item in self.live)


class HeavyResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    outcome: Literal["STARTED", "OFF"]
    instance_id: str = Field(pattern=_ID)


def _host_key(host: str):
    """Compare configured names or literal addresses locally, without DNS or SSH."""
    try:
        return ip_address(host)
    except ValueError:
        return host.lower()


async def service_evidence(url: str):
    """The configured Agent host selects the binding before any identity reply."""
    from os_organism.EC.profiles.reconcile import load_bindings_or_empty

    host = urlsplit(url).hostname
    if not host:
        raise Refusal("Ollama target host missing")
    expected = _host_key(host)
    matches = [binding for binding in load_bindings_or_empty().values()
               if isinstance(binding.host, str) and _host_key(binding.host) == expected]
    if len(matches) != 1:
        raise Refusal("Ollama target needs exactly one deployment binding")
    binding = matches[0]
    return await _read_evidence(url, binding.client_id, binding.device_id)


async def evidence(url, client_id):
    from os_organism.EC.profiles.reconcile import load_bindings_or_empty

    try:
        binding = load_bindings_or_empty()[client_id]
    except Exception as exc:
        raise Refusal("Agent identity or runtime evidence unknown") from exc
    return await _read_evidence(url, client_id, binding.device_id)


async def _read_evidence(url, client_id, device_id):
    try:
        info = await agent_get(url, "/info")
        if (not isinstance(client_id, str) or not client_id.strip()
                or info["client_id"] != client_id or not isinstance(info["device_id"], str)
                or not info["device_id"].strip() or info["device_id"] != device_id):
            raise Refusal("Agent Device/client identity mismatch")
        try:
            data = await agent_get(url, "/runtime/v2/state", timeout=15.0)
        except httpx2.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                raise Refusal("Agent runtime v2 unsupported") from exc
            raise
        state = State.model_validate(data, strict=True)
        state._startup = data.get("_startup") is True
        state._live_binding = data.get("_live_binding")
        state.check()
        return info, state
    except Refusal:
        raise
    except Exception as exc:
        raise Refusal("Agent identity or runtime evidence unknown") from exc


async def _chat_survey(window, connected):
    # Drain exactly one frame with its original locks and model socket.
    # Reserve one second of the stop handoff for unwinding the slot.
    survey = asyncio.create_task(window.request("survey", connected=connected))
    try:
        return await asyncio.shield(survey)
    except asyncio.CancelledError:
        async with asyncio.timeout(4):
            await survey
        raise


async def window_evidence(window, physical, url, connected, *, chat=False):
    """A loopback forward never replaces the configured physical target."""
    if (physical != window.endpoint or url != window.url or url != "http://127.0.0.1:18001"
            or window.model != ("127.0.0.1", 18199)):
        raise Refusal("Changed Development transport")
    if chat:
        observation = await _chat_survey(window, connected)
    else:
        observation = await window.request("survey", connected=connected)
    info, state = await _read_evidence(url, **window.target)
    if (info["release_id"] != window.item["release"] or info["agent_version"] != window.item["version"]
            or info["profile_bundle_id"] != window.item["bundle"] or state.trial.model_dump() != observation["trial"]
            or not state.operations["service"] or not state.operations["productive"]
            or state.occupancy not in ("FREE", "TRIAL") or state.ollama != "INACTIVE"
            or [x.instance_id for x in state.live] != ([observation["instance"]] if observation["instance"] else [])):
        raise Refusal("Development generation or Trial changed")
    await window._channel_check()
    return info, state
