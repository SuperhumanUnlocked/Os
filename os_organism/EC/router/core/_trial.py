"""RuntimeManager's Trial operations. No productive profile or Registry writes."""

import asyncio
import http.client
import json
import secrets
import socket
from http.client import IncompleteRead
from typing import Literal
from urllib.parse import urlsplit

import httpx2
from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..config.runtimes_schema import ControlState, HeavyState
from . import _cold, _long_chat, _startup
from . import _runtime_v2 as v2
from ._agent_helpers import agent_get, agent_post
from ._observation import ReadinessState


class Target(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    device_id: str = Field(min_length=1)
    client_id: str = Field(min_length=1)
    profile_id: str = Field(pattern=v2._PROFILE)
    candidate_session_id: str = Field(pattern=v2._ID)
    candidate_bundle_id: str = Field(pattern=v2._ID)


class Instance(Target):
    expected_instance_id: str = Field(pattern=v2._ID)

    def chat_target(self):
        return ("trial", self.device_id, self.client_id, self.profile_id,
                self.candidate_session_id, self.candidate_bundle_id, self.expected_instance_id)

    def stop(self):
        return dict(namespace="trial", **self.model_dump(exclude={"device_id", "client_id"}))


class Selection(Target):
    profile_revision: str = Field(pattern=v2._ID)
    expected_launch: str = Field(pattern=v2._ID)
    device: str = Field(min_length=1)
    runtime: str
    runtime_version: str

    def start(self):
        return dict(namespace="trial", **self.model_dump(exclude={"device", "runtime", "runtime_version"}))

    def matches(self, row):
        return (row["device"], row["runtime"], row["runtime_version"], row["runtime_profile_id"],
                row["profile_revision"]) == (self.device, self.runtime, self.runtime_version, self.profile_id,
                                              self.profile_revision)


class Turn(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=_long_chat.LIMIT)


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    instance: Instance
    model: str = Field(min_length=1)
    messages: list[Turn] = Field(min_length=1, max_length=50)
    max_tokens: int | None = Field(default=None, ge=1, le=16384)

    @model_validator(mode="after")
    def check_history(self):
        last = self.messages[-1]
        if last.role != "user" or not last.content.strip():
            raise ValueError("Invalid Trial conversation")
        return self


class ProbeFailure(v2.Refusal):
    """Fixed operator text only. Never include an upstream body."""


class _WarmupNotSent(Exception):
    """Transient setup failure before the request was handed to a thread."""


_RETRY_STATUS = (408, 429, 500, 502, 503, 504)


def _transient(error):
    # Only unwrap the v2 evidence reader. A direct httpx2 exception already
    # carries the transport classification, even when chained from httpcore2.
    if isinstance(error, v2.Refusal):
        error = error.__cause__
    if isinstance(error, httpx2.HTTPStatusError):
        return error.response.status_code in _RETRY_STATUS
    return isinstance(error, (OSError, IncompleteRead, httpx2.TimeoutException, httpx2.NetworkError,
                              httpx2.RemoteProtocolError))


def _request(connection, payload, *, tokenize=False):
    # Never reconnect on a reused port. Only send on the socket opened
    # before the final incarnation check. No redirects or request replay.
    connection.auto_open = False
    if payload is None:
        connection.request("GET", "/v1/models")
    else:
        connection.request("POST", "/tokenize" if tokenize else "/v1/chat/completions", _long_chat.encode(payload),
                           {"Content-Type": "application/json"})
    response = connection.getresponse()
    cap = _long_chat.LIMIT if tokenize else 1048576
    raw = response.read(cap + 1)
    if response.status in _RETRY_STATUS:
        raise OSError("Trial endpoint unavailable")
    if response.status != 200 or len(raw) > cap:
        raise v2.Refusal("Trial response refused")
    return json.loads(raw)


class TrialControl:
    def __init__(self, manager, projection, *, window=None):
        self.manager = manager
        self.projection = projection
        self.window = window
        self.url = manager._agent_url if window is None else window.url
        self.guard = None
        self.connected = False
        self.ready = None
        self.pending = self.progress = None
        self.warming = False
        self.cancelled = False
        self.problem = None
        self.task = None
        self.cancel_signal = asyncio.Event()
        self.verified = None

    async def observe(self):
        endpoint = self.manager.config.runtime_target.agent.endpoint
        if self.window is None:
            if self.url != endpoint:
                raise v2.Refusal("Target changed")
            info, state = await v2.service_evidence(self.url)
        else:
            episode = self.manager._chat
            chat = episode is not None and episode.task is asyncio.current_task()
            info, state = await v2.window_evidence(self.window, endpoint, self.url, self.connected, chat=chat)
        target = dict(device_id=info["device_id"], client_id=info["client_id"])
        live = [item for item in state.live if item.namespace == "trial"]
        instance = None
        if len(live) == 1:
            item = live[0]
            instance = Instance(**target, profile_id=item.profile_id, candidate_session_id=item.session_id,
                                candidate_bundle_id=item.bundle_id, expected_instance_id=item.instance_id)
        return target, state, instance

    async def describe(self, target, state):
        state.require("trial", "trial.describe", "heavy.stop.expected_instance")
        state.require("workload", "workload.observe")
        a = state.trial
        if a.state != "ASSIGNED":
            raise v2.Refusal("Trial unassigned")
        detail = await agent_get(self.url, "/runtime/v2/trial", timeout=15)
        selection = Selection(**target, profile_id=a.profile_id, candidate_session_id=a.session_id,
                              candidate_bundle_id=a.bundle_id, profile_revision=a.profile_revision,
                              expected_launch=a.expected_launch, device=detail["device"], runtime=detail["runtime"],
                              runtime_version=detail["runtime_version"])
        if (detail.get("_protection") not in ("plain", "d10") or detail["start"] != selection.start() or type(detail["port"]) is not int
                or not 1 <= detail["port"] <= 65535 or not isinstance(detail["model"], str)
                or not detail["model"] or selection.runtime not in {"vllm", "tensorrt"}):
            raise v2.Refusal("Trial assignment changed")
        if self.window is not None and detail["port"] != self.window.port:
            raise v2.Refusal("Development model port changed")
        return selection, detail

    async def verify(self, instance):
        target, state, actual = await self.observe()
        if state.occupancy == "FREE" and state.live_complete:
            raise _cold.Failure("Trial exited during readiness.")
        if state.occupancy != "TRIAL" or actual != instance:
            raise _cold.Failure("Trial instance drift.")
        selected, detail = await self.describe(target, state)
        if (instance != Instance(**selected.model_dump(include=set(Target.model_fields)),
                                 expected_instance_id=instance.expected_instance_id)
                or detail["container"] != state.live[0].container_name
                or detail.get("instance_id") != instance.expected_instance_id):
            raise v2.Refusal("Trial assignment no longer matches execution")
        if self.guard:
            if detail["_protection"] != "d10":
                raise _cold.Failure("Trial protection changed.")
            await self.guard.check()
        return detail

    def pending_status(self):
        return dict(pending=self.pending, activity=self.progress.text(self.warming) if self.progress else None,
                    client_id=self.selection.client_id, ready=False,
                    assignment="ASSIGNED", assignment_detail=self.selection)

    async def status(self):
        if self.pending:
            return self.pending_status()
        before = self.ready
        target, state, live = await self.observe()
        result = dict(**target, occupancy=state.occupancy, assignment=state.trial.state,
                      live=live, ready=False, problem=self.problem, selection=None,
                      can_stop="heavy.stop.expected_instance" in state.operations["trial"])
        if state.trial.state == "ASSIGNED":
            try:
                selection, detail = await self.describe(target, state)
                result["assignment_detail"] = selection
                if live and self.ready == live and state.occupancy == "TRIAL":
                    result["ready"] = self.verified == detail == await self.verify(live)
                    if result["ready"]:
                        result["model"] = detail["model"]
                if state.occupancy == "FREE" and not self.problem and self.manager.can_start():
                    state.require("trial", "heavy.start.bound")
                    if any(selection.matches(row) for row in self.projection()):
                        result["selection"] = selection
            except Exception:
                result["problem"] = self.problem or "Trial projection, binding or support unavailable"
        if self.pending:
            return self.pending_status()
        if before and before == self.ready and not result["ready"] and not self.manager.is_operation_in_progress():
            self.ready = None
            self.manager._unresolved("Trial evidence changed. Refresh required.")
        return result

    async def exchange(self, instance, *, message=None, warmup=False, deadline=None, expected=None, episode=None, tokenize=False):
        connection = connected = None
        dispatched = False
        try:
            detail = await self.verify(instance)
            if expected is not None and expected != detail:
                raise v2.Refusal("Trial evidence changed")
            payload = None
            if warmup:
                payload = dict(model=detail["model"], messages=[dict(role="user", content="Hello")],
                               max_tokens=1, temperature=0)
            elif message is not None:
                if message.model != detail["model"]:
                    raise v2.Refusal("Trial model changed")
                payload = dict(model=message.model, messages=[turn.model_dump() for turn in message.messages],
                               max_tokens=message.max_tokens or 512, temperature=0)

            if episode:
                if (detail["runtime"] != "vllm" or detail["_protection"] != "d10"
                        or detail.get("_context", 0) < 262144):
                    raise v2.Refusal("Long Trial unavailable")
                _long_chat.encode(payload)
                if tokenize:
                    payload = _long_chat.tokenizer(payload)

            def remaining():
                limit = 120 if payload else 10
                if deadline is None:
                    return limit
                left = deadline - asyncio.get_running_loop().time()
                if left <= 0:
                    raise TimeoutError
                return min(limit, left)

            if self.window is not None and not self.window.listening:
                raise ConnectionRefusedError("Model listener pending")
            host, port = ((urlsplit(self.url).hostname, detail["port"]) if self.window is None
                          else self.window.model)
            connection = http.client.HTTPConnection(host, port, timeout=remaining())
            async with asyncio.timeout(remaining()):
                await asyncio.to_thread(connection.connect)
            connected = connection.sock
            self.connected = True
            if self.window is not None:
                self.window.model_socket = connected
            if await self.verify(instance) != detail or self.cancelled or self.manager._host_exiting:
                raise v2.Refusal("Trial request abandoned")
            if message is not None and self.manager._chat and self.manager._chat.cancelled:
                raise asyncio.CancelledError
            if deadline is not None:
                connected.settimeout(remaining())
            # Once scheduled, even a failed write may have reached the server.
            dispatched = True
            if tokenize:
                async with asyncio.timeout(remaining()):
                    data = await asyncio.to_thread(_request, connection, payload, tokenize=True)
            elif episode:
                connected.settimeout(_long_chat.INFERENCE)
                async with asyncio.timeout(_long_chat.INFERENCE):
                    data = await asyncio.to_thread(_request, connection, payload)
            else:
                async with asyncio.timeout(remaining()):
                    data = await asyncio.to_thread(_request, connection, payload)
        except (asyncio.CancelledError, TimeoutError) as error:
            # Wake an outstanding thread read when the deadline or cancel wins.
            if connected is not None:
                try:
                    connected.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            if warmup and not dispatched and isinstance(error, TimeoutError):
                raise _WarmupNotSent from error
            raise
        except Exception as exc:
            if warmup and not dispatched and _transient(exc):
                raise _WarmupNotSent from exc
            raise
        finally:
            self.connected = False
            if self.window is not None:
                self.window.model_socket = None
            if connection is not None:
                connection.close()
        if await self.verify(instance) != detail:
            raise v2.Refusal("Trial changed during use")
        if payload is None:
            if not any(item["id"] == detail["model"] for item in data["data"]):
                raise v2.Refusal("Model identity mismatch")
            return detail
        if episode:
            return data
        if data.get("model", detail["model"]) != detail["model"]:
            raise v2.Refusal("Trial response model changed")
        reply = data["choices"][0]["message"]
        if not any(isinstance(reply.get(k), str) for k in ("content", "reasoning_content", "reasoning")):
            raise v2.Refusal("Trial response incomplete")
        return reply.get("content") or ""

    async def _check(self, instance, starting, deadline, expected):
        delays = self.manager.config.runtimes.heavy.health_defaults.backoff_sec
        attempt = 0
        while True:
            if asyncio.get_running_loop().time() >= deadline:
                raise TimeoutError
            try:
                self.warming = False
                expected = await self.exchange(instance, deadline=deadline, expected=expected)
            except _cold.Failure:
                raise
            except Exception as exc:
                if not _transient(exc):
                    raise ProbeFailure("Trial model or binding verification failed.") from exc
                if not starting:
                    raise ProbeFailure("Trial health probe exhausted.") from exc
            else:
                try:
                    self.warming = True
                    await self.exchange(instance, warmup=True, deadline=deadline, expected=expected)
                    return expected
                except _cold.Failure:
                    raise
                except _WarmupNotSent as exc:
                    if not starting:
                        raise ProbeFailure("Trial warmup failed.") from exc
                except Exception as exc:
                    raise ProbeFailure("Trial warmup failed.") from exc

            # Both retry paths repeat the model read. A successful read pins
            # the full description through later attempts, including warmup.
            await _cold.backoff(delays, attempt, deadline)
            attempt += 1

    async def probe(self, instance, *, starting, deadline=None, description=None):
        if self.cancelled or self.manager._host_exiting:
            return
        if deadline is None:
            budget = self.manager.config.runtimes.heavy.health_defaults.timeout_sec if starting else 30
            deadline = asyncio.get_running_loop().time() + budget
        self.guard = None
        if starting and (not description or description.get("_protection") not in ("plain", "d10")):
            raise ProbeFailure("Trial protection unknown.")
        expected = None if description is None else dict(description, instance_id=instance.expected_instance_id)
        if description and description["_protection"] == "d10":
            self.guard = _cold.Guard(self.url, instance.expected_instance_id,
                                     (instance.candidate_session_id, instance.candidate_bundle_id), self.window)

        async def confirm():
            if self.window is not None:
                # A telemetry timeout must never interrupt the framed bridge.
                # Use the bound Agent and account for both GETs on the forward.
                async with self.window.progress_request() as trace:
                    info = await agent_get(self.url, "/info", timeout=2, trace=trace)
                if (info["device_id"] != instance.device_id or info["client_id"] != instance.client_id
                        or info["release_id"] != self.window.item["release"]):
                    return None
                async with self.window.progress_request() as trace:
                    data = await agent_get(self.url, "/runtime/v2/state", timeout=2, trace=trace)
                state = v2.State.model_validate(data, strict=True)
                state.check()
                if state.live_complete and state.occupancy in ("FREE", "TRIAL"):
                    return not any(row.instance_id == instance.expected_instance_id for row in state.live)
                return None
            target, state, live = await self.observe()
            if (target == dict(device_id=instance.device_id, client_id=instance.client_id)
                    and state.live_complete):
                if state.occupancy == "FREE":
                    return True
                if state.occupancy == "TRIAL" and live:
                    return live.expected_instance_id != instance.expected_instance_id
            return None

        progress = self.progress.watch(instance.expected_instance_id, deadline, confirm) if (
            starting and self.progress) else None
        try:
            detail = await _cold.run(self._check(instance, starting, deadline, expected), deadline, self.cancel_signal,
                                     self.guard.check if self.guard else None, starting=starting, progress=progress)
            if self.cancelled or self.manager._host_exiting or detail is None:
                return
            _cold.remaining(deadline)
            self.verified = detail
            self.ready = instance
            self.manager._readiness = ReadinessState.READY
        except _cold.Failure as exc:
            raise ProbeFailure(str(exc)) from exc
        except TimeoutError as exc:
            raise ProbeFailure("Trial readiness deadline reached.") from exc

    def attach(self, instance):
        m = self.manager
        self.ready = None
        m._active_profile = None
        m._instance_id = instance.expected_instance_id
        m._control_state = ControlState.CONTROLLED
        m._control_diagnostic = None
        m._readiness = ReadinessState.INDETERMINATE
        m._set_state(HeavyState.RUNNING, "Trial attached")

    async def reconnect(self):
        self.ready = None
        self.cancel_signal.clear()
        self.problem = None
        target, state, live = await self.observe()
        if state.occupancy in {"UNKNOWN", "CONFLICT", "PENDING"}:
            return self.manager._unresolved("Device occupancy unresolved")
        if state.occupancy == "PRODUCTIVE":
            # A live productive container still needs a matching reconciled row.
            if not self.manager.get_profiles():
                return self.manager._unresolved("Unmatched productive workload")
        if state.occupancy != "TRIAL":
            return None
        self.attach(live)
        try:
            deadline = asyncio.get_running_loop().time() + 30
            self.guard = None
            async with asyncio.timeout_at(deadline):
                detail = await self.verify(live)
                await self.probe(live, starting=False, deadline=deadline, description=detail)
        except ProbeFailure as exc:
            self.problem = str(exc) + " Refresh required."
        except Exception:
            self.problem = "Trial attached. Readiness unverified."
        return self.manager._control_state

    def begin(self, selection):
        m = self.manager
        if self.pending or self.problem or not m.can_start() or m._host_exiting or m._operation_lock.locked():
            raise v2.Refusal("Refresh required or operation in progress")
        self.pending = secrets.token_hex(32)
        self.selection = selection
        self.cancel_signal = asyncio.Event()
        self.cancelled = False
        self.task = asyncio.create_task(self.load(selection))
        m._active_task = self.task
        return dict(pending=self.pending)

    async def _mutation(self, op, body):
        if self.window is not None:
            return await self.window.request(op, body=body)
        return await agent_post(self.url, "/runtime/v2/heavy/" + op, body, timeout=150)

    async def load(self, selection):
        m = self.manager
        instance = None
        try:
            async with m._operation_lock:
                if self.window is None and await m._start_checks(trial=True):
                    raise v2.Refusal("Heavy scope unavailable")
                target, state, _ = await self.observe()
                state.require("trial", "heavy.start.bound")
                selected, description = await self.describe(target, state)
                if state.occupancy != "FREE" or selected != selection:
                    raise v2.Refusal("Stale selection")
                if not any(selection.matches(row) for row in self.projection()):
                    raise v2.Refusal("Projection changed")
                if self.cancelled or m._host_exiting:
                    return
                m._unresolved("Trial launch awaiting exact receipt")
                if selection.runtime == "vllm":
                    self.progress = _startup.Progress(self.url, state, selection.device_id, selection.client_id,
                                                      selection.profile_id, selection.profile_revision,
                                                      selection, self.window)
                answer = await self._mutation("start", selection.start())
                receipt = v2.HeavyResult.model_validate(answer, strict=True)
                if receipt.outcome != "STARTED":
                    raise v2.Refusal("Missing launch receipt")
                deadline = asyncio.get_running_loop().time() + m.config.runtimes.heavy.health_defaults.timeout_sec
                instance = Instance(**selection.model_dump(include=set(Target.model_fields)),
                                    expected_instance_id=receipt.instance_id)
                self.attach(instance)
                if not self.cancelled:
                    await self.probe(instance, starting=True, deadline=deadline, description=description)
        except Exception as exc:
            self.ready = None
            cause = str(exc) if isinstance(exc, ProbeFailure) else "Trial start unverified."
            self.problem = cause + " Refresh before another action."
            m._unresolved(self.problem)
        finally:
            try:
                if self.cancelled and instance and not m._host_exiting:
                    await self.stop(instance)
            except Exception:
                self.problem = "Cancellation unverified. Refresh required."
                m._unresolved(self.problem)
            finally:
                self.pending = self.progress = None
                self.warming = self.cancelled = False
                m._active_task = None

    async def stop(self, instance, *, interrupted=False):
        target, state, live = await self.observe()
        state.require("trial", "heavy.stop.expected_instance")
        if live != instance or (interrupted and (not state.live_complete or state.occupancy != "TRIAL")):
            raise v2.Refusal("Stop target changed")
        self.ready = None
        self.manager._unresolved("Trial stop awaiting verification")
        answer = await self._mutation("stop", instance.stop())
        receipt = v2.HeavyResult.model_validate(answer, strict=True)
        if receipt.outcome != "OFF" or receipt.instance_id != instance.expected_instance_id:
            raise v2.Refusal("Stop unverified")
        current, after, _ = await self.observe()
        if current != target or any(item.instance_id == instance.expected_instance_id for item in after.live):
            raise v2.Refusal("Stop evidence changed")
        if interrupted and (not after.live_complete or after.live or after.occupancy != "FREE"):
            raise v2.Refusal("Trial vacancy unverified")
        # OFF applies solely to this receipt. A damaged assignment or another
        # occupant cannot turn that fact into permission for another start.
        if after.occupancy == "FREE":
            if self.window is None:
                await self.manager._refresh_locked()
            else:
                self.manager.reconcile_control([])
        self.problem = None
        return answer

    async def chat(self, message):
        if self.ready != message.instance or not self.verified or message.model != self.verified["model"]:
            raise v2.Refusal("Trial is not ready")
        try:
            instance = message.instance
            with _long_chat.track(self.manager, instance.chat_target()) as episode:
                episode.evidence["session"] = instance.candidate_session_id
                if self.window is not None:
                    episode.evidence["release"] = self.window.item["release"]
                args = dict(message=message, expected=self.verified)
                if _long_chat.extended([turn.model_dump() for turn in message.messages]):
                    counted = await self.exchange(instance, **args, episode=episode, tokenize=True)
                    episode.budget(counted, self.verified["_context"], message.max_tokens or 512)
                    data = await self.exchange(instance, **args, episode=episode)
                    if self.ready != instance or self.manager._host_exiting:
                        raise v2.Refusal("Trial changed during use")
                    content = episode.complete(data, message.model)
                else:
                    content = await self.exchange(instance, **args)
            if self.ready != message.instance or self.manager._host_exiting:
                raise v2.Refusal("Trial changed during use")
            return dict(instance=message.instance, model=message.model, content=content)
        except asyncio.CancelledError:
            self.ready = None
            self.problem = "Trial chat interrupted. Refresh required."
            self.manager._unresolved(self.problem)
            raise
        except Exception:
            self.ready = None
            self.problem = "Trial use unverified. Refresh required."
            self.manager._unresolved(self.problem)
            raise


async def development_control(config, projection, window):
    """PL uses only the Trial surface. No Router service bootstrap or shared stores."""
    from .runtime_manager import RuntimeManager

    if config.runtime_target.agent.endpoint != window.endpoint:
        raise v2.Refusal("Wrong physical binding")
    manager = RuntimeManager(config, window.url)
    manager.trial = control = TrialControl(manager, projection, window=window)
    _, state, _ = await control.observe()
    if state.occupancy == "FREE":
        manager.reconcile_control([])
    else:
        await control.reconnect()
    return control
