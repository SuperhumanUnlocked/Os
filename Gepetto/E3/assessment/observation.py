# ---
# Header_Standard: "V1.4"
# Title: "E3 Assessment Container Observation"
# DocType: "Code"
# CodeType: "Contract"
# System: "Gepetto"
# Component: "Gepetto.E3.AssessmentContainerObservation"
# FilePath: "Gepetto/E3/assessment/observation.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Assessment-side container observation, read over HTTP, and the provenance it proves."
# DocID: "bl134-assessment-container-observation-v1"
# Visibility: "Visible"
# Calls: ["Device Agent HTTP API (/runtime/workload/*/observation)"]
# DependsOn: []
# ---

"""What was actually running, read from the Device Agent over HTTP and nothing else.

A Subject claims which container and which image produced a measurement. This
module is where that claim stops being a descriptor's intention and becomes an
observation: the Assessment asks the Device Agent what is running, and the
Subject is constituted from the answer.

ASSESSMENT READS HTTP AND ONLY HTTP. No SSH, no Docker socket, no registry
write. The device-neutral `RuntimeObservation` contract is MIRRORED here rather
than imported from `Gepetto/EC/router/`, for the same reason the Router mirrors
it from the Device Agent: they are separate deployables, and an import would
drag the Router's HTTP client and its dependencies into E3. The field names and
the three-valued semantics below must move in lockstep with
`Gepetto/EC/router/core/_observation.py`.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Any, Mapping
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from .contracts import AssessmentSubject, ContractError, canonical_json

OBSERVATION_PATH = "/runtime/workload/{name}/observation"
_OBSERVATION_TIMEOUT_SECONDS = 10.0
_OBSERVATION_LIMIT = 256 * 1024

# The agent's own vocabulary, mirrored. Only ALIVE carries identities; the DTO
# nulls both on anything else, which is why a non-ALIVE observation reaches this
# module as an UNKNOWN image rather than as a disagreement.
PRESENCE_ALIVE = "ALIVE"


class AssessmentObservationError(RuntimeError):
    """A container observation could not be read, or is not usable as evidence."""


class ProvenanceState(StrEnum):
    """What the pre/post observation pair proves about a completed run.

    `CONFIRMED` is the only state whose results may be qualified. The other two
    are NOT degraded passes and must never read as "usable with a caveat":

    `UNCONFIRMED` -- the run happened and its logs exist, but the post-run
    observation could not say what produced them. Blocked, not failed. Nothing
    from such a run enters a qualification, because a measurement whose
    provenance nobody can state is a number without a subject.

    `PROVENANCE_BROKEN` -- the container or the image changed under the run. The
    results describe two different things and belong to neither.
    """

    CONFIRMED = "confirmed"
    UNCONFIRMED = "unconfirmed"
    PROVENANCE_BROKEN = "provenance_broken"


def _text(value: Any, *, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise AssessmentObservationError(f"{field} must be a non-empty string")
    return value


def _iso_utc(value: Any, *, field: str) -> datetime:
    text = _text(value, field=field)
    try:
        moment = datetime.fromisoformat(text)
    except ValueError as error:
        raise AssessmentObservationError(
            f"{field} must be an ISO-8601 timestamp"
        ) from error
    if moment.tzinfo is None:
        raise AssessmentObservationError(
            f"{field} must carry an explicit UTC offset"
        )
    return moment


@dataclass(frozen=True, slots=True)
class ContainerObservation:
    """One Assessment-side observation of the container behind one endpoint.

    Six mandatory facts, and the names are deliberately Docker-specific on this
    side of the boundary. The device-neutral contract calls them `instance_id`
    and `artifact_id`; the Assessment measures a container running an image and
    says so. THE RENAME HAPPENS EXACTLY HERE and nowhere else -- a second
    translation further in is how two vocabularies end up disagreeing about
    which field was authoritative.

    `run_binding` is the run this observation is evidence for. Without it a pair
    of observations is just two timestamps, and nothing stops the post-run one
    belonging to a different run entirely.
    """

    container_id: str
    image_id: str
    observed_at: str
    source_route: str
    target_endpoint: str
    run_binding: str

    _FIELDS = (
        "container_id",
        "image_id",
        "observed_at",
        "source_route",
        "target_endpoint",
        "run_binding",
    )

    def __post_init__(self) -> None:
        for field in self._FIELDS:
            _text(getattr(self, field), field=f"observation.{field}")
        _iso_utc(self.observed_at, field="observation.observed_at")

    @property
    def moment(self) -> datetime:
        return _iso_utc(self.observed_at, field="observation.observed_at")

    def to_dict(self) -> dict[str, Any]:
        return {field: getattr(self, field) for field in self._FIELDS}

    @classmethod
    def from_dict(cls, value: Any) -> "ContainerObservation":
        if not isinstance(value, Mapping) or set(value) != set(cls._FIELDS):
            missing = sorted(set(cls._FIELDS) - set(value or ()))
            unknown = sorted(set(value or ()) - set(cls._FIELDS))
            raise AssessmentObservationError(
                f"ContainerObservation fields do not match V1; "
                f"missing={missing}, unknown={unknown}"
            )
        return cls(**dict(value))


def _observation_url(agent_url: str, workload_name: str) -> str:
    base = _text(agent_url, field="agent_url").rstrip("/")
    return base + OBSERVATION_PATH.format(name=_text(workload_name, field="workload_name"))


def read_observation_payload(
    *,
    agent_url: str,
    workload_name: str,
    timeout: float = _OBSERVATION_TIMEOUT_SECONDS,
) -> tuple[str, Mapping[str, Any]]:
    """GET one observation from the Device Agent. HTTP only, stdlib only.

    Unlike the Router's client this one RAISES. The Router's job is to keep
    serving in the face of an unreachable agent, so it demotes to INDETERMINATE;
    the Assessment's job is to refuse to measure something it cannot identify,
    and a transport failure that quietly became "unknown" here would be
    indistinguishable from an agent that answered honestly.
    """
    url = _observation_url(agent_url, workload_name)
    request = Request(url, headers={"Accept": "application/json"}, method="GET")
    try:
        with urlopen(request, timeout=timeout) as response:
            body = response.read(_OBSERVATION_LIMIT + 1)
    except HTTPError as error:
        raise AssessmentObservationError(
            f"observation request returned HTTP {error.code}: {url}"
        ) from error
    except (URLError, OSError, TimeoutError) as error:
        raise AssessmentObservationError(
            f"observation request could not reach the device agent: {error}"
        ) from error
    if len(body) > _OBSERVATION_LIMIT:
        raise AssessmentObservationError("observation response is too large")
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError) as error:
        raise AssessmentObservationError(
            f"observation response is not valid JSON: {error}"
        ) from error
    if not isinstance(payload, Mapping):
        raise AssessmentObservationError(
            f"observation response is not an object: {type(payload).__name__}"
        )
    if payload.get("workload_name") != workload_name:
        raise AssessmentObservationError(
            f"observation identifies a different workload: asked for "
            f"{workload_name!r}, received {payload.get('workload_name')!r}"
        )
    return url, payload


def observe_container(
    *,
    agent_url: str,
    workload_name: str,
    target_endpoint: str,
    run_binding: str,
    timeout: float = _OBSERVATION_TIMEOUT_SECONDS,
    payload_reader: Any = None,
) -> ContainerObservation | None:
    """Read one observation and map it, or return None for an UNKNOWN image.

    `None` is the third value and it means UNKNOWN, never disagreement. An agent
    older than 1.0.9 omits `artifact_id` entirely, and an observation that is not
    ALIVE carries no identities at all. Neither is a claim that something is
    wrong with the workload, so neither may be reported as one -- what the
    caller does with an unknown depends on whether it is the pre-run or the
    post-run reading, and that decision belongs to the caller, not here.
    """
    reader = payload_reader or read_observation_payload
    url, payload = reader(
        agent_url=agent_url, workload_name=workload_name, timeout=timeout
    )
    artifact_id = payload.get("artifact_id")
    instance_id = payload.get("instance_id")
    if payload.get("presence") != PRESENCE_ALIVE:
        return None
    if not isinstance(artifact_id, str) or not artifact_id.strip():
        return None
    if not isinstance(instance_id, str) or not instance_id.strip():
        return None
    return ContainerObservation(
        # The one and only rename boundary: the device-neutral `instance_id` and
        # `artifact_id` become the Docker-specific names the Assessment uses.
        container_id=instance_id,
        image_id=artifact_id,
        observed_at=_text(payload.get("observed_at"), field="observation.observed_at"),
        source_route=url,
        target_endpoint=target_endpoint,
        run_binding=run_binding,
    )


def observe_container_with_retry(
    *,
    agent_url: str,
    workload_name: str,
    target_endpoint: str,
    run_binding: str,
    timeout: float = _OBSERVATION_TIMEOUT_SECONDS,
    payload_reader: Any = None,
) -> ContainerObservation | None:
    """The post-run reading: ONE automatic retry, and only for transport failure.

    The retry exists because a dropped connection after a completed run would
    otherwise cost the whole run's provenance, and the run is the expensive
    part. It retries exactly once and only on a transport failure -- an agent
    that answered and said UNKNOWN is not retried, because asking the same
    question again cannot change an honest answer.
    """
    try:
        return observe_container(
            agent_url=agent_url,
            workload_name=workload_name,
            target_endpoint=target_endpoint,
            run_binding=run_binding,
            timeout=timeout,
            payload_reader=payload_reader,
        )
    except AssessmentObservationError:
        return observe_container(
            agent_url=agent_url,
            workload_name=workload_name,
            target_endpoint=target_endpoint,
            run_binding=run_binding,
            timeout=timeout,
            payload_reader=payload_reader,
        )


def _endpoint_host(endpoint: str) -> str:
    parsed = urlsplit(_text(endpoint, field="endpoint"))
    host = parsed.hostname
    if not host:
        raise AssessmentObservationError(
            f"endpoint names no host and cannot be bound to a workload: {endpoint}"
        )
    return host.lower()


def validate_pre_observation(
    observation: ContainerObservation | None,
    *,
    endpoint: str,
    run_binding: str,
    window_start: str,
    window_end: str,
) -> ContainerObservation:
    """The gate before a Subject exists at all.

    An unknown image here is not a degraded run -- there is no run. The Subject's
    `container_identity` IS the observed image, so without it the Subject cannot
    be constituted and there is nothing to measure against.
    """
    if observation is None:
        raise AssessmentObservationError(
            "pre-run observation reports an unknown image id; the subject "
            "cannot be constituted and no run may start"
        )
    if observation.run_binding != run_binding:
        raise AssessmentObservationError(
            f"pre-run observation is bound to run {observation.run_binding!r}, "
            f"not {run_binding!r}"
        )
    start = _iso_utc(window_start, field="window_start")
    end = _iso_utc(window_end, field="window_end")
    if end < start:
        raise AssessmentObservationError("run window ends before it starts")
    if not start <= observation.moment <= end:
        raise AssessmentObservationError(
            f"observation was taken at {observation.observed_at}, outside the "
            f"run window {window_start} .. {window_end}"
        )
    if _endpoint_host(endpoint) != _endpoint_host(observation.target_endpoint):
        raise AssessmentObservationError(
            f"endpoint {endpoint!r} does not belong to the observed workload at "
            f"{observation.target_endpoint!r}"
        )
    return observation


def constitute_subject(
    descriptor: Mapping[str, Any],
    observation: ContainerObservation,
) -> AssessmentSubject:
    """Build the Subject FROM the observation. The descriptor is only intention.

    `container_identity` comes from what was observed running, never from what
    the descriptor said should be running. A descriptor that names a container
    identity at all is refused rather than overridden: silently winning here
    would leave the operator believing a value they supplied was honoured, and
    the disagreement would only surface as an unexplainable subject identity.
    """
    if not isinstance(descriptor, Mapping):
        raise AssessmentObservationError("descriptor must be a mapping")
    if not isinstance(observation, ContainerObservation):
        raise AssessmentObservationError(
            "a subject is constituted from a ContainerObservation"
        )
    values = dict(descriptor)
    if "container_identity" in values:
        raise AssessmentObservationError(
            "the descriptor may not declare container_identity; it is observed, "
            "not intended"
        )
    try:
        return AssessmentSubject.create(
            **values, container_identity=observation.image_id
        )
    except ContractError as error:
        raise AssessmentObservationError(
            f"subject could not be constituted from the observation: {error}"
        ) from error


@dataclass(frozen=True, slots=True)
class ProvenanceVerdict:
    """What the observation pair says, and whether anything may be qualified."""

    state: ProvenanceState
    reason: str
    pre: ContainerObservation
    post: ContainerObservation | None

    @property
    def qualifiable(self) -> bool:
        """The ONLY place that decides whether results may be qualified.

        One property, one caller-visible answer. `UNCONFIRMED` and
        `PROVENANCE_BROKEN` both return False, and they return it through the
        same accessor as `CONFIRMED` so that a caller cannot accidentally treat
        "blocked" as a weaker kind of pass by reading a different field.
        """
        return self.state is ProvenanceState.CONFIRMED

    def to_dict(self) -> dict[str, Any]:
        return {
            "post": self.post.to_dict() if self.post is not None else None,
            "pre": self.pre.to_dict(),
            "reason": self.reason,
            "state": self.state.value,
        }


def evaluate_provenance(
    pre: ContainerObservation,
    post: ContainerObservation | None,
) -> ProvenanceVerdict:
    """Compare the pair. Three outcomes, and two of them exclude the run.

    A restart on the SAME image is the same Subject and simply a new run, so it
    is the container id changing that breaks provenance -- not the fact that a
    restart happened. Both ids are compared because either one moving means the
    measurement no longer describes one thing.
    """
    if not isinstance(pre, ContainerObservation):
        raise AssessmentObservationError("provenance needs a pre-run observation")
    if post is None:
        return ProvenanceVerdict(
            ProvenanceState.UNCONFIRMED,
            "post-run observation reports an unknown image id; the run completed "
            "but nothing can state what produced it",
            pre,
            None,
        )
    if post.run_binding != pre.run_binding:
        raise AssessmentObservationError(
            f"observation pair spans two runs: {pre.run_binding!r} and "
            f"{post.run_binding!r}"
        )
    changed = [
        field
        for field in ("container_id", "image_id")
        if getattr(pre, field) != getattr(post, field)
    ]
    if changed:
        return ProvenanceVerdict(
            ProvenanceState.PROVENANCE_BROKEN,
            f"{', '.join(changed)} changed under the run; its results describe "
            "two different things and belong to neither",
            pre,
            post,
        )
    return ProvenanceVerdict(
        ProvenanceState.CONFIRMED,
        "container id and image id are unchanged across the run",
        pre,
        post,
    )


def run_binding_for(*, subject_or_descriptor: Any, started_at: str) -> str:
    """A stable run binding derived from what the run is about and when it began."""
    payload = {
        "descriptor": json.loads(canonical_json(subject_or_descriptor)),
        "started_at": _text(started_at, field="started_at"),
    }
    digest = hashlib.sha256(
        b"assessment-run-binding-v1\0" + canonical_json(payload)
    ).hexdigest()
    return f"run:{digest[:32]}"


def run_window(*, started_at: str, tolerance_seconds: float = 300.0) -> tuple[str, str]:
    """The window a pre-run observation has to fall inside, around one instant."""
    moment = _iso_utc(started_at, field="started_at")
    delta = timedelta(seconds=abs(float(tolerance_seconds)))
    return (moment - delta).isoformat(), (moment + delta).isoformat()


def scratch_directory(scratch_root: str | Path, run_id: str) -> Path:
    """Create and return `<scratch_root>/<hex>` -- never `<scratch_root>/run:<hex>`.

    A colon in a path segment addresses an alternate data stream on Windows
    rather than a directory, so `run:abc` would silently create a stream on a
    file called `run`. The run id keeps its `run:` prefix in the record; the
    directory is named by the hex part alone, and both facts are written down.
    """
    from .records import scratch_dir_name_for

    name = scratch_dir_name_for(run_id)
    if name is None:
        raise AssessmentObservationError(
            f"run_id {run_id!r} yields no scratch directory name"
        )
    root = Path(scratch_root)
    if not root.is_absolute():
        raise AssessmentObservationError(
            f"scratch_root must be an absolute path, not {root}"
        )
    directory = root / name
    directory.mkdir(parents=True, exist_ok=True)
    return directory
