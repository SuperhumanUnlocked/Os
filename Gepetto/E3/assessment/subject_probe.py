"""Run-start probe of the Subject-side facts that are observable today.

Each fact of `provenance_snapshot.SUBJECT_FACTS` comes from an existing channel
or stays explicitly UNKNOWN with a concrete reason:

| Fact | Channel |
|---|---|
| `runtime_version` | The runtime server's own `GET <endpoint root>/version`, on the endpoint the run talks to anyway. |
| `container_image_id` | The Device Agent's `GET /runtime/workload/{name}/observation`, field `artifact_id`, through `observation.observe_container`. Only when the caller names the agent and the workload. |
| `driver_version`, `kernel` | None. No existing device-agent or router API returns them, and adding one is outside Assessment. |

**A probe never aborts or alters a run.** Every failure becomes UNKNOWN with the
failure as its reason.

**Declared beside observed.** An observed value carries the Subject's own
declaration next to it. A disagreement is recorded, not judged: what it means
for adoption is decided elsewhere.

**Determinism.** No observation timestamp enters the result, so identical
observations give identical facts.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Callable, Mapping
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request, urlopen

from .contracts import AssessmentSubject
from .observation import observe_container

_TIMEOUT_SECONDS = 5.0
_RESPONSE_LIMIT = 64 * 1024
NO_DEVICE_CHANNEL = (
    "no existing device-agent or router API reports it (agent /info, /health and "
    "the workload observation carry no such field)"
)


@dataclass(frozen=True, slots=True)
class DeviceAgentTarget:
    """Where the Subject's container can be observed: an agent and a workload name."""

    agent_url: str
    workload_name: str


def _get_json(url: str, *, api_key: str | None = None, timeout: float = _TIMEOUT_SECONDS) -> Any:
    headers = {"Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    with urlopen(Request(url, headers=headers, method="GET"), timeout=timeout) as response:
        body = response.read(_RESPONSE_LIMIT + 1)
    if len(body) > _RESPONSE_LIMIT:
        raise ValueError(f"response from {url} is too large")
    return json.loads(body.decode("utf-8"))


def version_url(endpoint: str) -> str:
    """`http://host:port/v1` -> `http://host:port/version` (the server root)."""
    parts = urlsplit(endpoint)
    if not parts.scheme or not parts.netloc:
        raise ValueError(f"endpoint {endpoint!r} names no server")
    return urlunsplit((parts.scheme, parts.netloc, "/version", "", ""))


def _failed(error: Exception) -> dict[str, str]:
    return {"reason": f"probe failed: {type(error).__name__}: {error}"}


def _runtime_version(endpoint: str, subject: AssessmentSubject, api_key: str | None,
                     get_json: Callable[..., Any]) -> dict[str, Any]:
    try:
        url = version_url(endpoint)
        payload = get_json(url, api_key=api_key)
    except Exception as error:
        return _failed(error)
    version = payload.get("version") if isinstance(payload, Mapping) else None
    if not isinstance(version, str) or not version.strip():
        return {"reason": f"GET {url} answered without a version string"}
    return {"value": version, "source": f"GET {url}", "declared": subject.runtime_version}


def _container_image(endpoint: str, subject: AssessmentSubject, run_id: str,
                     device_agent: DeviceAgentTarget | None, observation_reader: Any) -> dict[str, Any]:
    if device_agent is None:
        return {"reason": "no device agent and workload were named for this run"}
    try:
        seen = observe_container(
            agent_url=device_agent.agent_url, workload_name=device_agent.workload_name,
            target_endpoint=endpoint, run_binding=run_id, payload_reader=observation_reader,
        )
    except Exception as error:
        return _failed(error)
    if seen is None:
        return {"reason": f"the device agent reports no ALIVE image identity for workload "
                          f"{device_agent.workload_name!r}"}
    return {"value": seen.image_id, "source": f"GET {seen.source_route}",
            "declared": subject.container_identity}


def probe_subject_facts(
    *,
    endpoint: str,
    subject: AssessmentSubject,
    run_id: str,
    device_agent: DeviceAgentTarget | None = None,
    api_key: str | None = None,
    get_json: Callable[..., Any] | None = None,
    observation_reader: Any = None,
) -> dict[str, dict[str, Any]]:
    """One reading per fact, in `provenance_snapshot._subject_facts` shapes."""
    return {
        "runtime_version": _runtime_version(endpoint, subject, api_key, get_json or _get_json),
        "container_image_id": _container_image(endpoint, subject, run_id, device_agent, observation_reader),
        "driver_version": {"reason": NO_DEVICE_CHANNEL},
        "kernel": {"reason": NO_DEVICE_CHANNEL},
    }
