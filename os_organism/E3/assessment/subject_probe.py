"""Run-start probe of the Subject-side facts that are observable today.

Each fact of `provenance_snapshot.SUBJECT_FACTS` comes from an existing channel
or stays explicitly UNKNOWN with a concrete reason:

| Fact | Channel |
|---|---|
| `runtime_version` | The runtime server's own `GET <endpoint root>/version`, on the endpoint the run talks to anyway. |
| `container_image_id` | The Device Agent's `GET /runtime/workload/{name}/observation`, field `artifact_id`, through `observation.observe_container`. Only when the caller names the agent and the workload. |
| `driver_version`, `kernel` | The same observation response, `host_facts.<fact>` (agent 1.0.12+). The agent's own unavailable reason becomes the UNKNOWN reason; an older agent sends no `host_facts` at all. |
| `checkpoint_sampling_defaults` | The checkpoint's own `generation_config.json` at the Subject's pinned `model_artifact@model_revision` on Hugging Face. vLLM's default `--generation-config auto` applies these keys as server-side defaults for every sampling parameter a request does not send (e.g. Scout `top_p` 0.9). A revision is a commit, so these are the bytes the runtime cached. Not a Subject key, never projected. |

The three device facts come from ONE observation read: what the image was and
what the host ran are then one instant's answer, not two.

Failures become UNKNOWN with a reason. Trial admission additionally requires
the pinned runtime and image before measurement.

**Declared beside observed.** An observed value carries the Subject's own
declaration next to it. A disagreement is recorded, not judged: what it means
for adoption is decided elsewhere.

**Determinism.** No observation timestamp enters the result, so identical
observations give identical facts.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Callable, Mapping
from urllib.error import HTTPError
from urllib.parse import quote, urlsplit, urlunsplit
from urllib.request import Request, urlopen

from . import observation
from .contracts import AssessmentSubject

_TIMEOUT_SECONDS = 5.0
_RESPONSE_LIMIT = 64 * 1024
HOST_FACTS = ("driver_version", "kernel")
NO_HOST_FACTS = (
    "the device agent's workload observation carries no host_facts "
    "(an agent older than 1.0.12)"
)
#: The `generation_config.json` keys vLLM (`ModelConfig.get_diff_sampling_param`,
#: v0.29) turns into server-side sampling defaults under `--generation-config auto`.
CHECKPOINT_SAMPLING_KEYS = ("max_new_tokens", "min_p", "repetition_penalty", "temperature", "top_k", "top_p")
CHECKPOINT_CONFIG_URL = "https://huggingface.co/{repo}/resolve/{revision}/generation_config.json"
_HF_REPO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$")
_PINNED_REVISION = re.compile(r"^[0-9a-f]{40}$")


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


def _checkpoint_sampling(subject: AssessmentSubject, get_json: Callable[..., Any]) -> dict[str, Any]:
    """The checkpoint's sampling defaults the runtime applies, read at the pinned revision."""
    configured = subject.effective_launch_parameters.get("generation_config", "auto")
    if configured != "auto":
        return {"reason": f"the Subject launches with generation_config={configured!r}, so the runtime "
                          "does not apply the checkpoint's defaults"}
    repo, revision = subject.model_artifact, subject.model_revision
    if not _HF_REPO.fullmatch(repo) or not _PINNED_REVISION.fullmatch(revision):
        return {"reason": f"{repo}@{revision} is not a pinned Hugging Face reference (repo id + 40-hex commit)"}
    url = CHECKPOINT_CONFIG_URL.format(repo=quote(repo), revision=revision)
    try:
        payload = get_json(url)
    except HTTPError as error:
        if error.code == 404:
            return {"value": {}, "source": f"GET {url} (404: the checkpoint has no generation_config.json)"}
        return _failed(error)
    except Exception as error:
        return _failed(error)
    if not isinstance(payload, Mapping):
        return {"reason": f"GET {url} answered with no JSON object"}
    return {"value": {key: payload[key] for key in CHECKPOINT_SAMPLING_KEYS if key in payload},
            "source": f"GET {url}"}


def _host_fact(name: str, url: str, host: Any) -> dict[str, Any]:
    """One `host_facts` entry: OBSERVED only with a value and no agent reason."""
    if not isinstance(host, Mapping):
        return {"reason": NO_HOST_FACTS}
    fact = host.get(name)
    if not isinstance(fact, Mapping):
        return {"reason": f"the device agent's host_facts carry no {name}"}
    value, reason = fact.get("value"), fact.get("unavailable_reason")
    if isinstance(reason, str) and reason.strip():
        return {"reason": f"the device agent could not read it: {reason}"}
    if not isinstance(value, str) or not value.strip():
        return {"reason": f"the device agent reported {name} without a value or a reason"}
    return {"value": value, "source": f"GET {url} host_facts.{name}"}


def _device_facts(endpoint: str, subject: AssessmentSubject, run_id: str,
                  device_agent: DeviceAgentTarget | None, observation_reader: Any) -> dict[str, dict[str, Any]]:
    names = ("container_image_id", *HOST_FACTS)
    if device_agent is None:
        return {name: {"reason": "no device agent and workload were named for this run"} for name in names}
    read: dict[str, Any] = {}

    def capture(**kwargs: Any) -> Any:
        reader = observation_reader or observation.read_observation_payload
        read["url"], read["payload"] = reader(**kwargs)
        return read["url"], read["payload"]

    try:
        seen = observation.observe_container(
            agent_url=device_agent.agent_url, workload_name=device_agent.workload_name,
            target_endpoint=endpoint, run_binding=run_id, payload_reader=capture,
        )
    except Exception as error:
        if "payload" not in read:
            return {name: _failed(error) for name in names}
        seen = error
    facts = {name: _host_fact(name, read["url"], read["payload"].get("host_facts")) for name in HOST_FACTS}
    if isinstance(seen, Exception):
        facts["container_image_id"] = _failed(seen)
    elif seen is None:
        facts["container_image_id"] = {
            "reason": f"the device agent reports no ALIVE image identity for workload "
                      f"{device_agent.workload_name!r}"}
    else:
        facts["container_image_id"] = {"value": seen.image_id, "source": f"GET {seen.source_route}",
                                       "declared": subject.container_identity}
    return facts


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
    get_json = get_json or _get_json
    return {
        "runtime_version": _runtime_version(endpoint, subject, api_key, get_json),
        "checkpoint_sampling_defaults": _checkpoint_sampling(subject, get_json),
        **_device_facts(endpoint, subject, run_id, device_agent, observation_reader),
    }
