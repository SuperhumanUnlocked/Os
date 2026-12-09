"""The ``observer_control`` executor: carries one governed Observer action from
the Access Service to the paired Observer's control pipe.

The catalog declares the cluster (two operator-route entries, on no channel);
only the S1 HTTP composition registers this executor and injects
``ACTION_KINDS``; the routes are ``adapters/http_endpoints_ops_observer``.

Two actions, both on the generic route (``auto`` mode only):
  ``request_scan``       payload ``{scope, mode[, guard]}``
  ``configure_schedule`` payload ``{scope, cadence[, guard]}``
``scope`` is ``production`` | ``lane_1`` | ``lane_2`` | ``development`` |
``all`` (every configured environment; the Observer resolves it); ``mode``
``normal`` | ``recovery``; ``cadence`` ``No`` | ``Daily`` | ``Weekly`` |
``Monthly``. Any other key (an instance id included) is refused in ``prepare``.
The scope is passed to the Observer unchanged, and so is ``guard``: on a scan
``dependency`` or ``database`` (BL-194), on a schedule a world or ``database``;
the Observer judges it (``UNKNOWN_GUARD``, ``FOREIGN_SCOPE``,
``GUARD_NOT_ENABLED`` come back as ``observer_refused``). A guard value adds no
action kind: the gate decides ``request_scan`` / ``configure_schedule`` as before.

Target binding, on every ``execute`` -- the caller never names an instance:
  1. Observer port = this instance's Caddy port (``services.caddy.port`` of the
     typed config, given at construction) + ``OS_PORT_OFFSET``;
  2. ``GET http://127.0.0.1:<port>/health`` with a fresh ``X-Epoptis-Nonce``;
     proceed only when the nonce is echoed and ``origin`` is exactly
     ``http://127.0.0.1:<caddy port>``; ``start_id`` and ``control`` (the pipe
     name) are taken from that answer only;
  3. one pipe request with a fresh ``action_id`` and the bound ``start_id``; the
     answer must carry both back unchanged.
The request is sent once; only opening a busy pipe is retried (nothing has
been sent then).

``execute`` blocks for at most about ``HEALTH_TIMEOUT_S + PIPE_OPEN_WAIT_S +
PIPE_ANSWER_TIMEOUT_S`` and holds no shared state: a caller on an event loop
runs it in a worker thread (``asyncio.to_thread``, as
``adapters/mcp_http_auth.py`` does for its blocking resolution).
"""

from __future__ import annotations

import ctypes
import json
import re
import secrets
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

import httpx2

from os_organism.EC.contracts.containment import (
    ContainmentEvidence,
    EndpointEvidence,
    EndpointRole,
    TargetKind,
)
from os_organism.EC.contracts.domains.fileops import FailureReason
from os_organism.EC.contracts.execution import (
    Confinement,
    ExecutionResult,
    ExecutionScope,
    PreparationRefusal,
    PreparationResult,
    PreparedExecution,
)

CLUSTER = "observer_control"
REQUEST_SCAN = "request_scan"
CONFIGURE_SCHEDULE = "configure_schedule"
ACTIONS = frozenset({REQUEST_SCAN, CONFIGURE_SCHEDULE})
#: The gate's kind map of this cluster: one grant kind per action,
#: injected by the HTTP composition only.
ACTION_KINDS = {CLUSTER: {REQUEST_SCAN: REQUEST_SCAN, CONFIGURE_SCHEDULE: CONFIGURE_SCHEDULE}}

#: Observer port = Os (Caddy) port + this offset. The Rust side's
#: ``OS_PORT_OFFSET`` (``Epoptis/observer/src/port_contract.rs``); a contract
#: test fails when the two differ.
OS_PORT_OFFSET = 820
LOOPBACK = "127.0.0.1"

#: ``GET /health`` connect + read limit.
HEALTH_TIMEOUT_S = 2.0
#: How long a busy pipe (every instance connected) is retried before giving up.
PIPE_OPEN_WAIT_S = 2.0
#: The Observer answers within 10 s (its NO_ANSWER bound) after a 2 s read
#: bound; this covers both with margin.
PIPE_ANSWER_TIMEOUT_S = 15.0
#: The pipe's request and answer line limit (bytes, ``\n`` included).
MAX_LINE = 4096

SCOPES = frozenset({"production", "lane_1", "lane_2", "development", "all"})
MODES = frozenset({"normal", "recovery"})
CADENCES = frozenset({"No", "Daily", "Weekly", "Monthly"})
_GUARD = re.compile(r"[!-~]{1,64}")

# --- results -----------------------------------------------------------------

OBSERVER_REQUEST_INVALID = FailureReason(
    name="observer_request_invalid",
    data_fields=("detail",),
    summary="The payload is not a closed observer_control request; nothing was sent.",
)
OBSERVER_UNAVAILABLE = FailureReason(
    name="observer_unavailable",
    data_fields=("detail",),
    summary=(
        "The paired Observer did not answer: /health unreachable or timed out, the "
        "control pipe absent, or no complete answer in time. Nothing is known to "
        "have happened."
    ),
)
OBSERVER_WRONG_INSTANCE = FailureReason(
    name="observer_wrong_instance",
    data_fields=("detail",),
    summary=(
        "What answered is not this Os instance's Observer: the nonce was not echoed, "
        "the origin is another instance's, or the pipe answered for another start_id."
    ),
)
OBSERVER_BUSY = FailureReason(
    name="observer_busy",
    data_fields=("reason", "detail"),
    summary="The Observer answered BUSY (a batch is active, queued or waiting); nothing queued.",
)
OBSERVER_REFUSED = FailureReason(
    name="observer_refused",
    data_fields=("reason", "detail"),
    summary="The Observer refused the request with its own reason (e.g. PAUSED, NOT_PAUSED).",
)

#: Every refusal this executor returns, by name.
FAILURES: Mapping[str, FailureReason] = {
    reason.name: reason
    for reason in (
        OBSERVER_REQUEST_INVALID,
        OBSERVER_UNAVAILABLE,
        OBSERVER_WRONG_INSTANCE,
        OBSERVER_BUSY,
        OBSERVER_REFUSED,
    )
}
#: Observer outcomes that are a success of the action.
SUCCESS_OUTCOMES = frozenset({"QUEUED", "SCHEDULED", "RECOVERED"})


@dataclass(frozen=True)
class ObserverRequest:
    """The validated payload of one action."""

    action: str
    scope: str
    mode: str | None = None
    cadence: str | None = None
    guard: str | None = None

    def wire(self) -> dict[str, str]:
        """The request fields the pipe takes for this action."""
        fields = {"action": self.action, "scope": self.scope}
        for name in ("mode", "cadence", "guard"):
            value = getattr(self, name)
            if value is not None:
                fields[name] = value
        return fields


# --- seams (doubles in tests) -----------------------------------------------

#: ``(url, nonce, timeout_s) -> (status, json body)``; raises on transport errors.
HealthGet = Callable[[str, str, float], "tuple[int, Any]"]
#: ``(pipe name, request line, open wait, answer timeout) -> answer line``;
#: raises ``PipeAbsent`` / ``PipeTimeout`` / ``OSError``.
PipeCall = Callable[[str, bytes, float, float], bytes]


class PipeAbsent(Exception):
    """No pipe of that name (no Observer instance runs)."""


class PipeTimeout(Exception):
    """The pipe stayed busy, or no complete answer arrived in time."""


def http_health(url: str, nonce: str, timeout_s: float) -> tuple[int, Any]:
    """``GET /health`` as the executor's production seam."""
    with httpx2.Client(timeout=timeout_s) as client:
        response = client.get(url, headers={"X-Epoptis-Nonce": nonce})
    try:
        body = response.json()
    except ValueError:
        body = None
    return response.status_code, body


def pipe_call(name: str, line: bytes, open_wait_s: float, answer_timeout_s: float) -> bytes:
    """One request line on the named pipe, one answer line back.

    Opening is retried only while every pipe instance is busy (ERROR_PIPE_BUSY),
    before anything was written. The write and read run in a worker thread
    that is cancelled (``CancelSynchronousIo``) when no answer line arrives
    within ``answer_timeout_s``.
    """
    deadline = time.monotonic() + open_wait_s
    while True:
        try:
            handle = open(name, "r+b", buffering=0)  # noqa: SIM115 -- closed in the worker
            break
        except FileNotFoundError as error:
            raise PipeAbsent(name) from error
        except OSError as error:
            if getattr(error, "winerror", None) != 231:  # ERROR_PIPE_BUSY
                raise
            if time.monotonic() >= deadline:
                raise PipeTimeout("every control pipe instance stayed busy") from error
            time.sleep(0.02)
    box: dict[str, Any] = {}

    def work() -> None:
        box["thread"] = threading.get_native_id()
        try:
            with handle:
                handle.write(line)
                answer = b""
                while not answer.endswith(b"\n"):
                    chunk = handle.read(MAX_LINE)
                    if not chunk:
                        break
                    answer += chunk
                    if len(answer) > MAX_LINE:
                        break
                box["answer"] = answer
        except OSError as error:
            box["error"] = error

    worker = threading.Thread(target=work, name="observer-control-pipe", daemon=True)
    worker.start()
    worker.join(answer_timeout_s)
    if worker.is_alive():
        _cancel_io(box.get("thread"))
        worker.join(1.0)
        raise PipeTimeout(f"no answer within {answer_timeout_s:g} s")
    if "error" in box:
        raise box["error"]
    return box.get("answer", b"")


def _cancel_io(native_thread_id: int | None) -> None:
    """Cancel the blocked synchronous pipe I/O of a worker thread."""
    if native_thread_id is None:
        return
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    THREAD_TERMINATE = 0x0001
    handle = kernel32.OpenThread(THREAD_TERMINATE, False, native_thread_id)
    if handle:
        kernel32.CancelSynchronousIo(handle)
        kernel32.CloseHandle(handle)


# --- the executor -------------------------------------------------------------


class ObserverControlExecutor:
    """``Executor`` for the ``observer_control`` cluster."""

    cluster = CLUSTER
    actions = ACTIONS
    confinement = Confinement(
        workspace_bound=False,
        timeout_s=HEALTH_TIMEOUT_S + PIPE_OPEN_WAIT_S + PIPE_ANSWER_TIMEOUT_S,
        kills_tree=False,
    )

    def __init__(
        self,
        caddy_port: int,
        *,
        health_get: HealthGet = http_health,
        pipe: PipeCall = pipe_call,
    ) -> None:
        if isinstance(caddy_port, bool) or not isinstance(caddy_port, int) or not (
            1 <= caddy_port <= 65535 - OS_PORT_OFFSET
        ):
            raise ValueError(f"caddy_port must leave a valid Observer port, got {caddy_port!r}")
        self.caddy_port = caddy_port
        self.observer_port = caddy_port + OS_PORT_OFFSET
        self.origin = f"http://{LOOPBACK}:{caddy_port}"
        self._health_get = health_get
        self._pipe = pipe

    def __repr__(self) -> str:
        return f"ObserverControlExecutor(caddy_port={self.caddy_port})"

    # -- prepare: facts only ---------------------------------------------------

    def prepare(
        self, scope: ExecutionScope, params: object, *, action: str
    ) -> PreparationResult:
        if action not in ACTIONS:
            raise ValueError(f"ObserverControlExecutor does not serve action {action!r}")
        evidence = self._evidence(scope, params)
        request, problem = validate(action, params)
        if request is None:
            return PreparationRefusal(
                evidence=evidence,
                failure=OBSERVER_REQUEST_INVALID,
                payload={"detail": problem},
            )
        return PreparedExecution(
            client_id=scope.client_id,
            action=action,
            cluster=CLUSTER,
            params=request,
            containment=evidence,
            scope=scope,
        )

    def _evidence(self, scope: ExecutionScope, params: object) -> ContainmentEvidence:
        """The one target this action addresses: the paired Observer endpoint
        (no filesystem path is involved)."""
        requested = params.get("scope") if isinstance(params, Mapping) else None
        target = EndpointEvidence(
            role=EndpointRole.TARGET,
            requested_path=str(requested) if isinstance(requested, str) else "",
            resolved_path=f"{LOOPBACK}:{self.observer_port}",
            relative_path=str(requested) if isinstance(requested, str) else "",
            target_kind=TargetKind.OTHER,
        )
        return ContainmentEvidence(client_root=scope.workspace_root, endpoints=(target,))

    # -- execute -----------------------------------------------------------------

    def execute(self, prepared: PreparedExecution) -> ExecutionResult:
        request = prepared.params
        if not isinstance(request, ObserverRequest):
            raise ValueError("prepared params are not an ObserverRequest")
        bound = self._bind()
        if isinstance(bound, ExecutionResult):
            return bound
        start_id, pipe_name = bound
        action_id = f"s1-{secrets.token_hex(12)}"
        line = json.dumps(
            {"action_id": action_id, "start_id": start_id, **request.wire()},
            separators=(",", ":"),
        ).encode("utf-8") + b"\n"
        try:
            raw = self._pipe(pipe_name, line, PIPE_OPEN_WAIT_S, PIPE_ANSWER_TIMEOUT_S)
        except PipeAbsent:
            return _refused(OBSERVER_UNAVAILABLE, detail=f"no control pipe {pipe_name}")
        except (PipeTimeout, OSError) as error:
            return _refused(OBSERVER_UNAVAILABLE, detail=f"control pipe: {error}")
        try:
            answer = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return _refused(OBSERVER_UNAVAILABLE, detail="the control pipe gave no complete answer")
        if not isinstance(answer, dict):
            return _refused(OBSERVER_UNAVAILABLE, detail="the control pipe answer is not an object")
        if answer.get("start_id") != start_id:
            return _refused(
                OBSERVER_WRONG_INSTANCE,
                detail=f"the pipe answered for start_id {answer.get('start_id')!r}, bound {start_id!r}",
            )
        if answer.get("action_id") != action_id:
            return _refused(
                OBSERVER_UNAVAILABLE,
                detail=f"the pipe answered action_id {answer.get('action_id')!r}, sent {action_id!r}",
            )
        outcome = answer.get("outcome")
        if outcome in SUCCESS_OUTCOMES:
            return ExecutionResult(
                outcome="success",
                payload={
                    "outcome": outcome,
                    "instance": answer.get("instance"),
                    "start_id": start_id,
                    "action_id": action_id,
                    "targets": answer.get("targets") or [],
                },
            )
        if outcome == "BUSY":
            return _refused(OBSERVER_BUSY, reason=answer.get("reason"), detail=answer.get("detail"))
        if outcome == "REFUSED":
            return _refused(
                OBSERVER_REFUSED, reason=answer.get("reason"), detail=answer.get("detail")
            )
        return _refused(OBSERVER_UNAVAILABLE, detail=f"unexpected outcome {outcome!r}")

    def _bind(self) -> tuple[str, str] | ExecutionResult:
        """``(start_id, pipe name)`` of this instance's Observer, or the refusal."""
        url = f"http://{LOOPBACK}:{self.observer_port}/health"
        nonce = secrets.token_hex(16)
        try:
            status, body = self._health_get(url, nonce, HEALTH_TIMEOUT_S)
        except httpx2.TimeoutException:
            return _refused(OBSERVER_UNAVAILABLE, detail=f"{url}: no answer within {HEALTH_TIMEOUT_S:g} s")
        except httpx2.TransportError as error:
            return _refused(OBSERVER_UNAVAILABLE, detail=f"{url}: {type(error).__name__}")
        except OSError as error:
            return _refused(OBSERVER_UNAVAILABLE, detail=f"{url}: {error}")
        if status != 200 or not isinstance(body, dict):
            return _refused(OBSERVER_WRONG_INSTANCE, detail=f"{url}: HTTP {status}, not the Observer's health")
        if body.get("nonce") != nonce:
            return _refused(OBSERVER_WRONG_INSTANCE, detail=f"{url}: the nonce was not echoed")
        if body.get("origin") != self.origin:
            return _refused(
                OBSERVER_WRONG_INSTANCE,
                detail=f"{url}: paired with {body.get('origin')!r}, this instance is {self.origin}",
            )
        start_id, pipe_name = body.get("start_id"), body.get("control")
        if not isinstance(start_id, str) or not start_id or not isinstance(pipe_name, str) or (
            not pipe_name.startswith("\\\\.\\pipe\\")
        ):
            return _refused(OBSERVER_WRONG_INSTANCE, detail=f"{url}: no start_id or control pipe")
        return start_id, pipe_name


def _refused(failure: FailureReason, **payload: Any) -> ExecutionResult:
    return ExecutionResult(outcome="refused", failure=failure, payload=payload)


def validate(action: str, params: object) -> tuple[ObserverRequest | None, str]:
    """The closed payload of ``action``, or ``(None, why)``. An empty ``guard``
    is the same as none (a scan: Dependency; a schedule: every world of the
    scope)."""
    if not isinstance(params, Mapping):
        return None, "the payload must be an object"
    allowed = {"scope", "mode", "guard"} if action == REQUEST_SCAN else {"scope", "cadence", "guard"}
    required = {"scope", "mode"} if action == REQUEST_SCAN else {"scope", "cadence"}
    unknown = sorted(str(key) for key in params if key not in allowed)
    if unknown:
        return None, f"{action} takes no {', '.join(unknown)}"
    missing = sorted(required - set(params))
    if missing:
        return None, f"{action} needs {', '.join(missing)}"
    scope = params["scope"]
    if not isinstance(scope, str) or scope not in SCOPES:
        return None, f"scope {scope!r} is not one of {sorted(SCOPES)}"
    guard = params.get("guard") or None
    if guard is not None and (not isinstance(guard, str) or not _GUARD.fullmatch(guard)):
        return None, "guard must be 1..64 printable ASCII characters"
    if action == REQUEST_SCAN:
        mode = params["mode"]
        if not isinstance(mode, str) or mode not in MODES:
            return None, f"mode {mode!r} is not one of {sorted(MODES)}"
        return ObserverRequest(action=action, scope=scope, mode=mode, guard=guard), ""
    cadence = params["cadence"]
    if not isinstance(cadence, str) or cadence not in CADENCES:
        return None, f"cadence {cadence!r} is not one of {sorted(CADENCES)}"
    return ObserverRequest(action=action, scope=scope, cadence=cadence, guard=guard), ""
