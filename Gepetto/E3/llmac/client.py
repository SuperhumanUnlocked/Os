"""Client for issuing load against the subject under measurement (concept §3.5).

Readiness is polled in short requests on a cadence, never one long blocking call,
so a hung runtime is distinguishable from a slow one. Clock and transport are
injectable: cadence logic is testable without sockets or real time.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from Gepetto.E3.llmac.ports.runtime_evidence import LOOPBACK_HOSTS

READINESS_FAST_INTERVAL_S = 2.0
READINESS_SLOW_INTERVAL_S = 10.0
READINESS_FAST_WINDOW_S = 60.0
READINESS_REQUEST_TIMEOUT_S = 5.0

PROBE_REQUEST_TIMEOUT_S = 300.0

CARRIED_BY_CONTENT = "content"
CARRIED_BY_REASONING = "reasoning"
CARRIED_BY_BOTH = "both"
CARRIED_BY_NEITHER = "neither"


class ClientContractError(ValueError):
    """Endpoint or payload violates the client contract."""


@dataclass(frozen=True)
class ReadinessResult:
    ready: bool
    ready_time: float | None
    polls: int
    elapsed_s: float
    last_status: int | None = None


@dataclass(frozen=True)
class ProbeResult:
    status: int | None
    latency_s: float
    ttft_s: float | None
    body: str
    content: str = ""
    reasoning: str = ""
    tool_calls: tuple = ()
    finish_reason: str | None = None
    carried_by: str = CARRIED_BY_NEITHER
    error: str = ""


def require_loopback(url: str) -> str:
    """S1 measures a locally hosted subject; anything else is out of scope by construction."""
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https"):
        raise ClientContractError(f"endpoint must be http(s), got {url!r}")
    if (parsed.hostname or "") not in LOOPBACK_HOSTS:
        raise ClientContractError(f"endpoint must be loopback, got {url!r}")
    return url


def _default_transport(method: str, url: str, body: bytes | None, timeout: float):
    request = urllib.request.Request(url, data=body, method=method)
    if body is not None:
        request.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", errors="replace")


def _no_progress(_message: str) -> None:
    pass


@dataclass
class LlmacClient:
    transport: object = _default_transport
    clock: object = time.monotonic
    sleeper: object = time.sleep
    fast_interval_s: float = READINESS_FAST_INTERVAL_S
    slow_interval_s: float = READINESS_SLOW_INTERVAL_S
    fast_window_s: float = READINESS_FAST_WINDOW_S
    probe_payload_version: str = ""
    progress: object = _no_progress
    _unused: tuple = field(default=(), repr=False)

    def poll_readiness(self, url: str, budget_s: float) -> ReadinessResult:
        require_loopback(url)
        start = self.clock()
        deadline = start + budget_s
        polls = 0
        last_status: int | None = None

        while True:
            now = self.clock()
            if now >= deadline:
                return ReadinessResult(False, None, polls, now - start, last_status)

            polls += 1
            status = self._try_once(url)
            last_status = status if status is not None else last_status
            self.progress(f"readiness poll #{polls} t={now - start:.0f}s status={status}")
            if status is not None and 200 <= status < 300:
                ready_time = self.clock()
                return ReadinessResult(True, ready_time, polls, ready_time - start, status)

            now = self.clock()
            interval = (
                self.fast_interval_s
                if (now - start) < self.fast_window_s
                else self.slow_interval_s
            )
            remaining = deadline - now
            if remaining <= 0:
                return ReadinessResult(False, None, polls, now - start, last_status)
            self.sleeper(min(interval, remaining))

    def _try_once(self, url: str) -> int | None:
        try:
            status, _ = self.transport("GET", url, None, READINESS_REQUEST_TIMEOUT_S)
            return status
        except Exception:
            # A refused connection during startup is expected, not a defect.
            return None

    def advertised_models(self, url: str) -> tuple[str, ...]:
        """The ids the runtime says it serves. An unreachable or malformed listing returns
        None so the caller records a gap rather than reading silence as an empty catalog."""
        require_loopback(url)
        try:
            status, text = self.transport("GET", url, None, READINESS_REQUEST_TIMEOUT_S)
        except Exception:
            return None
        if status is None or not (200 <= status < 300):
            return None
        try:
            payload = json.loads(text)
        except ValueError:
            return None
        entries = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(entries, list):
            return None
        return tuple(
            entry["id"] for entry in entries if isinstance(entry, dict) and isinstance(entry.get("id"), str)
        )

    def probe(self, url: str, payload: dict) -> ProbeResult:
        require_loopback(url)
        body = json.dumps(payload).encode("utf-8")
        started = self.clock()
        try:
            status, text = self.transport("POST", url, body, PROBE_REQUEST_TIMEOUT_S)
        except Exception as exc:
            return ProbeResult(
                status=None,
                latency_s=self.clock() - started,
                ttft_s=None,
                body="",
                error=f"{type(exc).__name__}: {exc}",
            )
        latency = self.clock() - started
        return _extract(status, text, latency)


def _extract(status: int, text: str, latency: float) -> ProbeResult:
    try:
        payload = json.loads(text)
    except ValueError:
        return ProbeResult(status, latency, None, text, error="response body is not JSON")

    choice = ((payload.get("choices") or [{}])[0]) or {}
    message = choice.get("message") or choice.get("delta") or {}
    content = _text(message.get("content"))
    reasoning = _text(message.get("reasoning") or message.get("reasoning_content"))
    tool_calls = tuple(message.get("tool_calls") or ())
    finish_reason = choice.get("finish_reason")

    return ProbeResult(
        status=status,
        latency_s=latency,
        ttft_s=None,
        body=text,
        content=content,
        reasoning=reasoning,
        tool_calls=tool_calls,
        finish_reason=finish_reason,
        carried_by=carried_by(content, reasoning),
    )


def carried_by(content: str, reasoning: str) -> str:
    """Which channel actually carried the answer — a reasoning-only reply is not empty."""
    has_content = bool((content or "").strip())
    has_reasoning = bool((reasoning or "").strip())
    if has_content and has_reasoning:
        return CARRIED_BY_BOTH
    if has_content:
        return CARRIED_BY_CONTENT
    if has_reasoning:
        return CARRIED_BY_REASONING
    return CARRIED_BY_NEITHER


def _text(value: object) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "".join(part.get("text", "") for part in value if isinstance(part, dict))
    return ""
