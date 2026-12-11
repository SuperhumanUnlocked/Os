"""The ``observer_control`` executor against doubles at its two seams (the
``/health`` GET and the pipe call), the pipe call against a real named pipe,
and the port offset against the Observer's Rust constant. No Observer runs."""

from __future__ import annotations

import asyncio
import ctypes
import json
import re
import threading
import time
from ctypes import wintypes
from pathlib import Path

import httpx2
import pytest

from os_organism.EC.contracts.execution import (
    ExecutionScope,
    PreparationRefusal,
    PreparedExecution,
)
from os_organism.EC.file_service import observer_control_executor as oc

pytestmark = pytest.mark.os_organism_proof("epoptis.observer_control.oracle")

CADDY_PORT = 18080
ORIGIN = "http://127.0.0.1:18080"
START_ID = "1795000000000-4242"
PIPE = r"\\.\pipe\epoptis-observer-control-0123456789abcdef"
SCOPE = ExecutionScope(
    client_id="internal_0", workspace_root="D:\\ai", max_lines=0, max_bytes=0, channel="http"
)


class Health:
    """A /health double: a fixed answer (the nonce echoed unless told not to)
    or an exception; records the calls."""

    def __init__(self, *, raises=None, status=200, echo=True, **body):
        self.raises, self.status, self.echo = raises, status, echo
        self.body = {"origin": ORIGIN, "start_id": START_ID, "control": PIPE, **body}
        self.calls = []

    def __call__(self, url, nonce, timeout_s):
        self.calls.append((url, nonce, timeout_s))
        if self.raises is not None:
            raise self.raises
        body = dict(self.body)
        body["nonce"] = nonce if self.echo else "not-the-nonce"
        return self.status, body


class Pipe:
    """A pipe double: answers with ``answer(request)`` or raises; records the
    request lines."""

    def __init__(self, answer=None, *, raises=None):
        self.answer, self.raises = answer, raises
        self.lines = []

    def __call__(self, name, line, open_wait_s, answer_timeout_s):
        self.lines.append((name, line))
        if self.raises is not None:
            raise self.raises
        request = json.loads(line)
        reply = self.answer(request)
        return reply if isinstance(reply, bytes) else (json.dumps(reply) + "\n").encode()


def observer_answer(outcome, reason=None, detail=None, targets=(), **override):
    """An answer as the Observer builds it, for the request it got."""

    def build(request):
        answer = {
            "action_id": request["action_id"], "start_id": request["start_id"],
            "instance": "lane-1", "outcome": outcome, "reason": reason,
            "detail": detail, "targets": list(targets),
        }
        answer.update(override)
        return answer

    return build


def run(action, params, *, health=None, pipe=None):
    executor = oc.ObserverControlExecutor(
        CADDY_PORT, health_get=health or Health(), pipe=pipe or Pipe(observer_answer("QUEUED"))
    )
    prepared = executor.prepare(SCOPE, params, action=action)
    assert isinstance(prepared, PreparedExecution), prepared
    return executor.execute(prepared)


def test_the_payload_is_closed_and_refused_before_anything_is_sent():
    scan, schedule = oc.REQUEST_SCAN, oc.CONFIGURE_SCHEDULE
    # (case, action, params, accepted)
    table = [
        ("scan", scan, {"scope": "lane_1", "mode": "normal"}, True),
        ("recovery", scan, {"scope": "production", "mode": "recovery"}, True),
        ("development", scan, {"scope": "development", "mode": "normal"}, True),
        ("all", scan, {"scope": "all", "mode": "normal"}, True),
        ("recovery of all", scan, {"scope": "all", "mode": "recovery"}, True),
        ("schedule of all", schedule, {"scope": "all", "cadence": "Daily"}, True),
        ("schedule", schedule, {"scope": "lane_2", "cadence": "Weekly"}, True),
        ("schedule with guard", schedule,
         {"scope": "development", "cadence": "No", "guard": "uv-world-root"}, True),
        ("an instance id", scan, {"scope": "lane_1", "mode": "normal", "instance": "lane-2"}, False),
        ("a start_id", scan, {"scope": "lane_1", "mode": "normal", "start_id": "1-1"}, False),
        ("an action_id", schedule, {"scope": "lane_1", "cadence": "No", "action_id": "x"}, False),
        ("unknown scope", scan, {"scope": "staging", "mode": "normal"}, False),
        ("scope not text", scan, {"scope": ["lane_1"], "mode": "normal"}, False),
        ("mode missing", scan, {"scope": "lane_1"}, False),
        ("unknown mode", scan, {"scope": "lane_1", "mode": "force"}, False),
        ("cadence on a scan", scan, {"scope": "lane_1", "mode": "normal", "cadence": "No"}, False),
        ("a Dependency scan", scan, {"scope": "lane_1", "mode": "normal", "guard": "dependency"}, True),
        ("a database scan", scan, {"scope": "all", "mode": "normal", "guard": "database"}, True),
        ("an empty guard on a scan", scan, {"scope": "lane_1", "mode": "normal", "guard": ""}, True),
        ("guard too long on a scan", scan, {"scope": "lane_1", "mode": "normal", "guard": "g" * 65}, False),
        ("guard not text on a scan", scan, {"scope": "lane_1", "mode": "normal", "guard": 1}, False),
        ("mode on a schedule", schedule, {"scope": "lane_1", "cadence": "No", "mode": "normal"}, False),
        ("unknown cadence", schedule, {"scope": "lane_1", "cadence": "Hourly"}, False),
        ("guard too long", schedule, {"scope": "lane_1", "cadence": "No", "guard": "g" * 65}, False),
        ("guard with a space", schedule, {"scope": "lane_1", "cadence": "No", "guard": "a b"}, False),
        ("not an object", scan, ["lane_1"], False),
    ]
    health, pipe = Health(), Pipe(observer_answer("QUEUED"))
    executor = oc.ObserverControlExecutor(CADDY_PORT, health_get=health, pipe=pipe)
    for case, action, params, accepted in table:
        prepared = executor.prepare(SCOPE, params, action=action)
        if accepted:
            assert isinstance(prepared, PreparedExecution), case
            assert prepared.cluster == oc.CLUSTER and prepared.containment.contained, case
        else:
            assert isinstance(prepared, PreparationRefusal), case
            assert prepared.failure is oc.OBSERVER_REQUEST_INVALID, case
            assert set(prepared.payload) == {"detail"}, case
    assert health.calls == [] and pipe.lines == [], "prepare never reaches the Observer"


def test_the_target_is_bound_by_nonce_and_origin_before_the_pipe():
    scan = {"scope": "lane_2", "mode": "normal"}
    # (case, health double, failure)
    table = [
        ("connection refused", Health(raises=httpx2.ConnectError("refused")), oc.OBSERVER_UNAVAILABLE),
        ("health timeout", Health(raises=httpx2.ReadTimeout("slow")), oc.OBSERVER_UNAVAILABLE),
        ("nonce not echoed", Health(echo=False), oc.OBSERVER_WRONG_INSTANCE),
        ("another instance's origin", Health(origin="http://127.0.0.1:28080"), oc.OBSERVER_WRONG_INSTANCE),
        ("localhost origin", Health(origin="http://localhost:18080"), oc.OBSERVER_WRONG_INSTANCE),
        ("not the Observer", Health(status=404), oc.OBSERVER_WRONG_INSTANCE),
        ("no control pipe named", Health(control=None), oc.OBSERVER_WRONG_INSTANCE),
    ]
    for case, health, failure in table:
        pipe = Pipe(observer_answer("QUEUED"))
        result = run(oc.REQUEST_SCAN, scan, health=health, pipe=pipe)
        assert (result.outcome, result.failure) == ("refused", failure), case
        assert pipe.lines == [], f"{case}: nothing sent"
        url, nonce, timeout_s = health.calls[0]
        assert url == "http://127.0.0.1:18900/health", case
        assert re.fullmatch(r"[0-9a-f]{32}", nonce) and timeout_s == oc.HEALTH_TIMEOUT_S, case


def test_the_pipe_answer_must_belong_to_the_request():
    scan = {"scope": "lane_2", "mode": "normal"}
    # (case, pipe double, failure)
    table = [
        ("pipe absent", Pipe(raises=oc.PipeAbsent(PIPE)), oc.OBSERVER_UNAVAILABLE),
        ("no answer in time", Pipe(raises=oc.PipeTimeout("no answer")), oc.OBSERVER_UNAVAILABLE),
        ("broken pipe", Pipe(raises=OSError(232, "broken")), oc.OBSERVER_UNAVAILABLE),
        ("incomplete answer", Pipe(lambda r: b'{"action_id": '), oc.OBSERVER_UNAVAILABLE),
        ("wrong action_id", Pipe(observer_answer("QUEUED", action_id="s1-other")), oc.OBSERVER_UNAVAILABLE),
        ("wrong start_id", Pipe(observer_answer("QUEUED", start_id="1-1")), oc.OBSERVER_WRONG_INSTANCE),
        ("unexpected outcome", Pipe(observer_answer("OK")), oc.OBSERVER_UNAVAILABLE),
    ]
    for case, pipe, failure in table:
        result = run(oc.REQUEST_SCAN, scan, pipe=pipe)
        assert (result.outcome, result.failure) == ("refused", failure), case
        assert set(result.payload) == set(failure.data_fields), case
        assert len(pipe.lines) == 1, f"{case}: sent exactly once"


def test_busy_and_every_refusal_pass_through_with_reason_and_detail():
    reasons = [
        "PAUSED", "NOT_PAUSED", "NOT_CONFIGURED", "UNKNOWN_GUARD", "STORE_FAILED",
        "SHUTTING_DOWN", "OVERLOADED", "NO_ANSWER", "INVALID_VALUE", "UNKNOWN_FIELD",
        "MISSING_FIELD", "UNEXPECTED_FIELD", "MALFORMED", "FOREIGN_SCOPE", "GUARD_NOT_ENABLED",
    ]
    table = [("BUSY", "BATCH_ACTIVE", oc.OBSERVER_BUSY)] + [
        ("REFUSED", reason, oc.OBSERVER_REFUSED) for reason in reasons
    ]
    for outcome, reason, failure in table:
        detail = f"the Observer says {reason}"
        result = run(
            oc.CONFIGURE_SCHEDULE, {"scope": "lane_1", "cadence": "Daily"},
            pipe=Pipe(observer_answer(outcome, reason, detail)),
        )
        assert (result.outcome, result.failure) == ("refused", failure), reason
        assert dict(result.payload) == {"reason": reason, "detail": detail}, reason


def test_queued_scheduled_and_recovered_are_successes_with_their_targets():
    # (action, params, outcome, targets, request fields sent)
    table = [
        (oc.REQUEST_SCAN, {"scope": "development", "mode": "normal"}, "QUEUED",
         [{"target": "lane_1"}, {"target": "lane_2"}],
         {"action": "request_scan", "scope": "development", "mode": "normal"}),
        (oc.REQUEST_SCAN, {"scope": "production", "mode": "recovery"}, "RECOVERED",
         [{"target": "production"}, {"target": "lane_1"}, {"target": "lane_2"}],
         {"action": "request_scan", "scope": "production", "mode": "recovery"}),
        (oc.CONFIGURE_SCHEDULE, {"scope": "lane_1", "cadence": "Daily", "guard": "uv-world-root"},
         "SCHEDULED", [{"target": "lane_1", "next_due": "2026-11-23T09:00:00.000Z"}],
         {"action": "configure_schedule", "scope": "lane_1", "cadence": "Daily",
          "guard": "uv-world-root"}),
        (oc.REQUEST_SCAN, {"scope": "all", "mode": "normal"}, "QUEUED",
         [{"target": "production"}, {"target": "lane_1"}, {"target": "lane_2"}],
         {"action": "request_scan", "scope": "all", "mode": "normal"}),
        # The guard is carried unchanged (an empty one is none, as on a schedule).
        (oc.REQUEST_SCAN, {"scope": "all", "mode": "normal", "guard": "database"}, "QUEUED",
         [{"target": "lane_1"}],
         {"action": "request_scan", "scope": "all", "mode": "normal", "guard": "database"}),
        (oc.REQUEST_SCAN, {"scope": "lane_2", "mode": "normal", "guard": ""}, "QUEUED",
         [{"target": "lane_2"}],
         {"action": "request_scan", "scope": "lane_2", "mode": "normal"}),
        (oc.CONFIGURE_SCHEDULE, {"scope": "all", "cadence": "Daily"}, "SCHEDULED",
         [{"target": t, "next_due": "2026-11-24T09:00:00.000Z"}
          for t in ("production", "lane_1", "lane_2")],
         {"action": "configure_schedule", "scope": "all", "cadence": "Daily"}),
    ]
    for action, params, outcome, targets, fields in table:
        pipe = Pipe(observer_answer(outcome, targets=targets))
        result = run(action, params, pipe=pipe)
        assert result.ok, outcome
        name, line = pipe.lines[0]
        sent = json.loads(line)
        assert name == PIPE and line.endswith(b"\n") and len(line) <= oc.MAX_LINE
        assert re.fullmatch(r"s1-[0-9a-f]{24}", sent.pop("action_id")), outcome
        assert sent == {"start_id": START_ID, **fields}, outcome
        assert dict(result.payload) == {
            "outcome": outcome, "instance": "lane-1", "start_id": START_ID,
            "action_id": json.loads(line)["action_id"], "targets": targets,
        }


def test_the_port_offset_is_the_observer_s():
    rust = (
        Path(__file__).resolve().parents[3] / "Epoptis" / "observer" / "src" / "port_contract.rs"
    ).read_text(encoding="utf-8")
    declared = re.findall(r"pub const OS_PORT_OFFSET: u16 = (\d+);", rust)
    assert declared == [str(oc.OS_PORT_OFFSET)]


def test_execute_off_the_event_loop_does_not_stall_it():
    def slow(request):
        time.sleep(1.0)
        return observer_answer("QUEUED")(request)

    executor = oc.ObserverControlExecutor(CADDY_PORT, health_get=Health(), pipe=Pipe(slow))
    prepared = executor.prepare(SCOPE, {"scope": "lane_1", "mode": "normal"}, action=oc.REQUEST_SCAN)

    async def scenario():
        ticks = 0

        async def tick():
            nonlocal ticks
            while True:
                await asyncio.sleep(0.05)
                ticks += 1

        ticker = asyncio.create_task(tick())
        result = await asyncio.to_thread(executor.execute, prepared)
        ticker.cancel()
        return result, ticks

    result, ticks = asyncio.run(scenario())
    assert result.ok and ticks >= 10, ticks


# --- the real pipe call, against a named pipe this test serves ------------------

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.CreateNamedPipeW.restype = wintypes.HANDLE
_INVALID = wintypes.HANDLE(-1).value


def _serve_once(name, behaviour):
    """One pipe instance on a thread: read a line, then answer it, stay
    silent, or close."""

    def serve():
        pipe = _k32.CreateNamedPipeW(name, 3, 0, 1, 4096, 4096, 0, None)  # DUPLEX, byte mode
        assert pipe != _INVALID
        ready.set()
        _k32.ConnectNamedPipe(pipe, None)
        buf, got = ctypes.create_string_buffer(4096), wintypes.DWORD()
        _k32.ReadFile(pipe, buf, 4096, ctypes.byref(got), None)
        if behaviour == "answer":
            reply = b'{"echo": ' + json.dumps(buf.raw[: got.value].decode().strip()).encode() + b"}\n"
            done = wintypes.DWORD()
            _k32.WriteFile(pipe, reply, len(reply), ctypes.byref(done), None)
            time.sleep(0.5)
        elif behaviour == "silent":
            time.sleep(3.0)
        _k32.CloseHandle(pipe)

    ready = threading.Event()
    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    assert ready.wait(5)
    return thread


def test_the_pipe_call_answers_times_out_or_finds_no_pipe():
    base = rf"\\.\pipe\epoptis-test-oc-{threading.get_native_id()}"
    _serve_once(base + "-a", "answer")
    assert oc.pipe_call(base + "-a", b"ping\n", 1.0, 5.0) == b'{"echo": "ping"}\n'

    _serve_once(base + "-s", "silent")
    started = time.monotonic()
    with pytest.raises(oc.PipeTimeout):
        oc.pipe_call(base + "-s", b"ping\n", 1.0, 1.0)
    assert time.monotonic() - started < 2.5, "the blocked read is cancelled"

    with pytest.raises(oc.PipeAbsent):
        oc.pipe_call(base + "-none", b"ping\n", 1.0, 1.0)
