"""RuntimeManager's Trial operations. No productive profile or Registry writes."""

import asyncio
import http.client
import json
import secrets
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field

from ..config.runtimes_schema import ControlState, HeavyState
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


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    instance: Instance
    prompt: str = Field(min_length=1, max_length=32768)


def _request(connection, payload):
    # Never reconnect on a reused port. Only send on the socket opened
    # before the final incarnation check. No redirects or request replay.
    connection.auto_open = False
    if payload is None:
        connection.request("GET", "/v1/models")
    else:
        connection.request("POST", "/v1/chat/completions", json.dumps(payload).encode(),
                           {"Content-Type": "application/json"})
    response = connection.getresponse()
    raw = response.read(1048577)
    if response.status != 200 or len(raw) > 1048576:
        raise OSError("Trial endpoint unavailable")
    return json.loads(raw)


class TrialControl:
    def __init__(self, manager, projection):
        self.manager = manager
        self.projection = projection
        self.url = manager._agent_url
        self.ready = None
        self.pending = None
        self.cancelled = False
        self.problem = None
        self.task = None

    async def observe(self):
        if self.url != self.manager.config.runtime_target.agent.endpoint:
            raise v2.Refusal("Target changed")
        info, state = await v2.service_evidence(self.url)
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
        if (detail["start"] != selection.start() or type(detail["port"]) is not int
                or not 1 <= detail["port"] <= 65535 or not isinstance(detail["model"], str)
                or not detail["model"] or selection.runtime not in {"vllm", "tensorrt"}):
            raise v2.Refusal("Trial assignment changed")
        return selection, detail

    async def verify(self, instance):
        target, state, actual = await self.observe()
        if state.occupancy != "TRIAL" or actual != instance:
            raise v2.Refusal("Trial instance changed")
        selected, detail = await self.describe(target, state)
        if (instance != Instance(**selected.model_dump(include=set(Target.model_fields)),
                                 expected_instance_id=instance.expected_instance_id)
                or detail["container"] != state.live[0].container_name
                or detail.get("instance_id") != instance.expected_instance_id):
            raise v2.Refusal("Trial assignment no longer matches execution")
        return detail

    async def status(self):
        if self.pending:
            return dict(pending=self.pending, client_id=self.pending_client, ready=False)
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
                    result["ready"] = (await self.verify(live)) == detail
                if state.occupancy == "FREE" and not self.problem and self.manager.can_start():
                    state.require("trial", "heavy.start.bound")
                    if any(selection.matches(row) for row in self.projection()):
                        result["selection"] = selection
            except Exception:
                result["problem"] = "Trial projection, binding or support unavailable"
        if self.pending:
            return dict(pending=self.pending, client_id=self.pending_client, ready=False)
        if before and before == self.ready and not result["ready"] and not self.manager.is_operation_in_progress():
            self.ready = None
            self.manager._unresolved("Trial evidence changed. Refresh required.")
        return result

    async def exchange(self, instance, prompt=None, *, warmup=False):
        detail = await self.verify(instance)
        host = urlsplit(self.url).hostname
        connection = http.client.HTTPConnection(host, detail["port"], timeout=10 if prompt is None else 120)
        try:
            await asyncio.to_thread(connection.connect)
            if await self.verify(instance) != detail or self.cancelled or self.manager._host_exiting:
                raise v2.Refusal("Trial request abandoned")
            payload = None if prompt is None else dict(
                model=detail["model"], messages=[dict(role="user", content=prompt)],
                max_tokens=1 if warmup else 512, temperature=0)
            data = await asyncio.to_thread(_request, connection, payload)
        finally:
            connection.close()
        if await self.verify(instance) != detail:
            raise v2.Refusal("Trial changed during use")
        if prompt is None:
            if not any(item["id"] == detail["model"] for item in data["data"]):
                raise v2.Refusal("Model identity mismatch")
            return
        message = data["choices"][0]["message"]
        if not any(isinstance(message.get(k), str) for k in ("content", "reasoning_content", "reasoning")):
            raise v2.Refusal("Trial response incomplete")
        return message.get("content") or ""

    async def probe(self, instance, *, starting):
        config = self.manager.config.runtimes.heavy.health_defaults
        async with asyncio.timeout(config.timeout_sec if starting else 30):
            for delay in ([0, *config.backoff_sec] if starting else [0]):
                if delay:
                    try:
                        await asyncio.wait_for(self.cancel_signal.wait(), delay)
                    except TimeoutError:
                        pass
                if self.cancelled or self.manager._host_exiting:
                    return
                try:
                    await self.exchange(instance)
                    break
                except OSError:
                    continue
            else:
                raise v2.Refusal("Trial health unconfirmed")
            await self.exchange(instance, "Hello", warmup=True)
            if not self.cancelled and not self.manager._host_exiting:
                self.ready = instance
                self.manager._readiness = ReadinessState.READY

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
            await self.probe(live, starting=False)
        except Exception:
            self.problem = "Trial attached. Readiness unverified."
        return self.manager._control_state

    def begin(self, selection):
        m = self.manager
        if self.pending or self.problem or not m.can_start() or m._host_exiting or m._operation_lock.locked():
            raise v2.Refusal("Refresh required or operation in progress")
        self.pending = secrets.token_hex(32)
        self.pending_client = selection.client_id
        self.cancel_signal = asyncio.Event()
        self.cancelled = False
        self.task = asyncio.create_task(self.load(selection))
        m._active_task = self.task
        return dict(pending=self.pending)

    async def load(self, selection):
        m = self.manager
        instance = None
        try:
            async with m._operation_lock:
                if await m._start_checks(trial=True):
                    raise v2.Refusal("Heavy scope unavailable")
                target, state, _ = await self.observe()
                state.require("trial", "heavy.start.bound")
                if state.occupancy != "FREE" or (await self.describe(target, state))[0] != selection:
                    raise v2.Refusal("Stale selection")
                if not any(selection.matches(row) for row in self.projection()):
                    raise v2.Refusal("Projection changed")
                if self.cancelled or m._host_exiting:
                    return
                m._unresolved("Trial launch awaiting exact receipt")
                answer = await agent_post(self.url, "/runtime/v2/heavy/start", selection.start(), timeout=150)
                receipt = v2.HeavyResult.model_validate(answer, strict=True)
                if receipt.outcome != "STARTED":
                    raise v2.Refusal("Missing launch receipt")
                instance = Instance(**selection.model_dump(include=set(Target.model_fields)),
                                    expected_instance_id=receipt.instance_id)
                self.attach(instance)
                if not self.cancelled:
                    await self.probe(instance, starting=True)
        except Exception:
            self.ready = None
            self.problem = "Trial start or readiness unverified. Refresh before another action."
            m._unresolved(self.problem)
        finally:
            try:
                if self.cancelled and instance and not m._host_exiting:
                    await self.stop(instance)
            except Exception:
                self.problem = "Cancellation unverified. Refresh required."
                m._unresolved(self.problem)
            finally:
                self.pending = None
                self.cancelled = False
                m._active_task = None

    async def stop(self, instance):
        target, state, live = await self.observe()
        state.require("trial", "heavy.stop.expected_instance")
        if live != instance:
            raise v2.Refusal("Stop target changed")
        self.ready = None
        self.manager._unresolved("Trial stop awaiting verification")
        answer = await agent_post(self.url, "/runtime/v2/heavy/stop", instance.stop(), timeout=150)
        receipt = v2.HeavyResult.model_validate(answer, strict=True)
        if receipt.outcome != "OFF" or receipt.instance_id != instance.expected_instance_id:
            raise v2.Refusal("Stop unverified")
        current, after, _ = await self.observe()
        if current != target or any(item.instance_id == instance.expected_instance_id for item in after.live):
            raise v2.Refusal("Stop evidence changed")
        # OFF applies solely to this receipt. A damaged assignment or another
        # occupant cannot turn that fact into permission for another start.
        if after.occupancy == "FREE":
            await self.manager._refresh_locked()
        self.problem = None
        return answer

    async def chat(self, message):
        if self.ready != message.instance:
            raise v2.Refusal("Trial is not ready")
        try:
            return dict(instance=message.instance, content=await self.exchange(message.instance, message.prompt))
        except Exception:
            self.ready = None
            self.problem = "Trial use unverified. Refresh required."
            self.manager._unresolved(self.problem)
            raise
