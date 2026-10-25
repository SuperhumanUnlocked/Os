"""Observation mapping, the three-valued artifact id, and what it lets through.

Tests marked `tier_b` protect shape/format only; the marker is inert until the gates declare it (then they run at integration only).
"""

from __future__ import annotations

import json

import pytest

from Gepetto.E3.assessment import observation as observation_module
from Gepetto.E3.assessment.contracts import AssessmentSubject
from Gepetto.E3.assessment.observation import (
    OBSERVATION_PATH,
    AssessmentObservationError,
    ContainerObservation,
    ProvenanceState,
    constitute_subject,
    evaluate_provenance,
    observe_container,
    observe_container_with_retry,
    read_observation_payload,
    run_binding_for,
    run_window,
    scratch_directory,
    validate_pre_observation,
)

AGENT = "http://spark-509a:9101"
WORKLOAD = "ocicek"
ENDPOINT = "http://spark-509a:8001/v1"
RUN = "run:" + "a1b2c3d4" * 4
OBSERVED_AT = "2026-09-12T10:00:00+00:00"
STARTED_AT = "2026-09-12T10:00:00+00:00"


def payload(**overrides):
    values = {
        "workload_name": WORKLOAD,
        "instance_id": "container-7f3a",
        "artifact_id": "sha256:the-image-actually-running",
        "presence": "ALIVE",
        "readiness": "READY",
        "physical_evidence": {"facts": {}, "diagnostic": None},
        "observed_at": OBSERVED_AT,
    }
    values.update(overrides)
    return values


def reader(*payloads, fail_first=False):
    """A payload reader standing in for the HTTP GET, with a call log."""
    calls = []
    queue = list(payloads) or [payload()]

    def read(*, agent_url, workload_name, timeout=None):
        calls.append(workload_name)
        if fail_first and len(calls) == 1:
            raise AssessmentObservationError("synthetic transport failure")
        item = queue[min(len(calls) - 1, len(queue) - 1)]
        url = agent_url.rstrip("/") + OBSERVATION_PATH.format(name=workload_name)
        return url, item

    read.calls = calls
    return read


def observe(*payloads, run_binding=RUN, endpoint=ENDPOINT, **kwargs):
    return observe_container(
        agent_url=AGENT,
        workload_name=WORKLOAD,
        target_endpoint=endpoint,
        run_binding=run_binding,
        payload_reader=reader(*payloads, **kwargs),
    )


def observation(**overrides) -> ContainerObservation:
    values = {
        "container_id": "container-7f3a",
        "image_id": "sha256:the-image-actually-running",
        "observed_at": OBSERVED_AT,
        "source_route": AGENT + OBSERVATION_PATH.format(name=WORKLOAD),
        "target_endpoint": ENDPOINT,
        "run_binding": RUN,
    }
    values.update(overrides)
    return ContainerObservation(**values)


def descriptor(**overrides):
    values = {
        "runtime_profile_id": "vllm-observed",
        "device": "spark-509a",
        "hardware_provenance": {"accelerator": "example-gpu"},
        "model_artifact": "vendor/model-32b",
        "model_revision": "sha256:model-artifact-revision",
        "quantization": "NVFP4",
        "runtime": "vllm",
        "runtime_version": "0.11.0",
        "tool_parser": {"name": "parser-a"},
        "reasoning_parser": None,
        "effective_launch_parameters": {"max_model_len": 32768},
        "sampling_parameters": {"temperature": 0.0},
    }
    values.update(overrides)
    return values


# --- the six mandatory fields and the rename boundary --------------------------


@pytest.mark.parametrize("field", ContainerObservation._FIELDS)
def test_every_field_is_mandatory_and_non_empty(field):
    with pytest.raises(AssessmentObservationError, match=field):
        observation(**{field: "   "})


def test_artifact_id_becomes_image_id_and_instance_id_becomes_container_id():
    """The device-neutral names are translated at exactly this boundary."""
    observed = observe()
    assert observed.image_id == "sha256:the-image-actually-running"
    assert observed.container_id == "container-7f3a"
    assert observed.source_route.endswith(f"/runtime/workload/{WORKLOAD}/observation")
    assert observed.target_endpoint == ENDPOINT
    assert observed.run_binding == RUN


@pytest.mark.tier_b
def test_a_reply_about_another_workload_is_refused(monkeypatch):
    """The agent's answer must name the workload asked about, or it is not ours."""
    answers = []

    class Response:
        def __init__(self, body):
            self._body = body

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self, limit=-1):
            return self._body

    def fake_urlopen(request, timeout=None):
        return Response(json.dumps(answers[-1]).encode("utf-8"))

    monkeypatch.setattr(observation_module, "urlopen", fake_urlopen)

    answers.append(payload())
    url, read = read_observation_payload(agent_url=AGENT, workload_name=WORKLOAD)
    assert read["workload_name"] == WORKLOAD
    assert url.endswith(f"/runtime/workload/{WORKLOAD}/observation")

    answers.append(payload(workload_name="another-workload"))
    with pytest.raises(AssessmentObservationError, match="different workload"):
        read_observation_payload(agent_url=AGENT, workload_name=WORKLOAD)


# --- the three-valued artifact id ----------------------------------------------


@pytest.mark.parametrize(
    "override",
    [
        {"artifact_id": None},          # an agent older than 1.0.9
        {"artifact_id": "   "},
        {"presence": "INDETERMINATE", "artifact_id": None, "instance_id": None},
        {"presence": "ABSENT", "artifact_id": None, "instance_id": None},
        {"instance_id": None},
    ],
)
def test_an_unknown_identity_maps_to_none_and_never_to_a_disagreement(override):
    """None means UNKNOWN. It is never reported as a mismatch."""
    assert observe(payload(**override)) is None


def test_an_unknown_pre_observation_means_there_is_no_run():
    with pytest.raises(AssessmentObservationError, match="cannot be constituted"):
        validate_pre_observation(
            None,
            endpoint=ENDPOINT,
            run_binding=RUN,
            window_start="2026-09-12T09:55:00+00:00",
            window_end="2026-09-12T10:05:00+00:00",
        )


def test_an_unknown_post_observation_is_unconfirmed_not_broken():
    verdict = evaluate_provenance(observation(), None)
    assert verdict.state is ProvenanceState.UNCONFIRMED
    assert verdict.qualifiable is False
    assert "unknown image id" in verdict.reason


@pytest.mark.parametrize(
    ("field", "value"),
    [
        pytest.param("container_id", "moved", id="container_id"),
        pytest.param("image_id", "moved", id="image_id"),
        # A new incarnation of the same image is a new run, and the pair says so.
        pytest.param(
            "container_id",
            "container-0000",
            id="restart_that_changed_the_container_is_broken_even_on_the_same_image",
        ),
    ],
)
def test_a_changed_identity_breaks_provenance(field, value):
    verdict = evaluate_provenance(observation(), observation(**{field: value}))
    assert verdict.state is ProvenanceState.PROVENANCE_BROKEN
    assert verdict.qualifiable is False
    assert field in verdict.reason


@pytest.mark.tier_b
def test_a_restart_on_the_same_image_with_the_same_container_is_confirmed():
    verdict = evaluate_provenance(observation(), observation(observed_at="2026-09-12T11:00:00+00:00"))
    assert verdict.state is ProvenanceState.CONFIRMED
    assert verdict.qualifiable is True


def test_qualifiable_is_the_only_accessor_and_is_false_for_both_blocked_states():
    """Blocked must never be readable as a weaker pass."""
    unconfirmed = evaluate_provenance(observation(), None)
    broken = evaluate_provenance(observation(), observation(image_id="moved"))
    assert unconfirmed.qualifiable is False
    assert broken.qualifiable is False
    assert evaluate_provenance(observation(), observation()).qualifiable is True
    assert [state.value for state in ProvenanceState] == [
        "confirmed",
        "unconfirmed",
        "provenance_broken",
    ]


def test_an_observation_pair_from_two_runs_is_refused():
    with pytest.raises(AssessmentObservationError, match="spans two runs"):
        evaluate_provenance(observation(), observation(run_binding="run:" + "f" * 32))


# --- the post-run retry ---------------------------------------------------------


@pytest.mark.tier_b
def test_the_post_run_read_retries_once_on_a_transport_failure():
    read = reader(payload(), fail_first=True)
    observed = observe_container_with_retry(
        agent_url=AGENT,
        workload_name=WORKLOAD,
        target_endpoint=ENDPOINT,
        run_binding=RUN,
        payload_reader=read,
    )
    assert observed is not None
    assert len(read.calls) == 2


@pytest.mark.tier_b
def test_an_honest_unknown_is_not_retried():
    """Asking the same question again cannot change an honest answer."""
    read = reader(payload(artifact_id=None))
    assert (
        observe_container_with_retry(
            agent_url=AGENT,
            workload_name=WORKLOAD,
            target_endpoint=ENDPOINT,
            run_binding=RUN,
            payload_reader=read,
        )
        is None
    )
    assert len(read.calls) == 1


@pytest.mark.tier_b
def test_the_retry_happens_exactly_once():
    read = reader(payload(), fail_first=True)

    def always_fail(**kwargs):
        read(**kwargs)
        raise AssessmentObservationError("still failing")

    with pytest.raises(AssessmentObservationError):
        observe_container_with_retry(
            agent_url=AGENT,
            workload_name=WORKLOAD,
            target_endpoint=ENDPOINT,
            run_binding=RUN,
            payload_reader=always_fail,
        )
    assert len(read.calls) == 2


# --- validation of the pre-run observation --------------------------------------


def test_an_observation_outside_the_run_window_is_refused():
    start, end = run_window(started_at=STARTED_AT, tolerance_seconds=60)
    with pytest.raises(AssessmentObservationError, match="outside the run window"):
        validate_pre_observation(
            observation(observed_at="2026-09-12T12:00:00+00:00"),
            endpoint=ENDPOINT,
            run_binding=RUN,
            window_start=start,
            window_end=end,
        )


@pytest.mark.tier_b
def test_an_observation_inside_the_run_window_is_accepted():
    start, end = run_window(started_at=STARTED_AT, tolerance_seconds=300)
    assert validate_pre_observation(
        observation(),
        endpoint=ENDPOINT,
        run_binding=RUN,
        window_start=start,
        window_end=end,
    ) == observation()


def test_an_endpoint_from_another_host_is_refused():
    start, end = run_window(started_at=STARTED_AT)
    with pytest.raises(AssessmentObservationError, match="does not belong"):
        validate_pre_observation(
            observation(),
            endpoint="http://another-host:8001/v1",
            run_binding=RUN,
            window_start=start,
            window_end=end,
        )


def test_an_observation_bound_to_another_run_is_refused():
    start, end = run_window(started_at=STARTED_AT)
    with pytest.raises(AssessmentObservationError, match="bound to run"):
        validate_pre_observation(
            observation(run_binding="run:" + "b" * 32),
            endpoint=ENDPOINT,
            run_binding=RUN,
            window_start=start,
            window_end=end,
        )


# --- subject constitution -------------------------------------------------------


def test_the_subject_is_constituted_from_the_observed_image():
    subject = constitute_subject(descriptor(), observation())
    assert isinstance(subject, AssessmentSubject)
    assert subject.container_identity == observation().image_id


def test_a_descriptor_may_not_declare_the_container_identity():
    """Intention never overwrites observation, and never silently loses either."""
    with pytest.raises(AssessmentObservationError, match="may not declare"):
        constitute_subject(
            descriptor(container_identity="registry/what-i-hoped@sha256:abc"),
            observation(),
        )


@pytest.mark.tier_b
def test_two_observations_of_the_same_image_constitute_the_same_subject():
    first = constitute_subject(descriptor(), observation())
    second = constitute_subject(
        descriptor(), observation(observed_at="2026-09-12T11:00:00+00:00")
    )
    assert first.subject_identity == second.subject_identity


def test_a_different_observed_image_is_a_different_subject():
    first = constitute_subject(descriptor(), observation())
    second = constitute_subject(descriptor(), observation(image_id="sha256:other"))
    assert first.subject_identity != second.subject_identity


# --- scratch directory ----------------------------------------------------------


@pytest.mark.tier_b
def test_the_scratch_directory_is_named_by_the_hex_part(tmp_path):
    run_id = run_binding_for(subject_or_descriptor=descriptor(), started_at=STARTED_AT)
    assert run_id.startswith("run:")
    directory = scratch_directory(tmp_path, run_id)
    assert directory.is_dir()
    assert directory.name == run_id.removeprefix("run:")
    assert ":" not in directory.name
    assert directory.parent == tmp_path


@pytest.mark.tier_b
def test_a_relative_scratch_root_is_refused():
    with pytest.raises(AssessmentObservationError, match="absolute path"):
        scratch_directory("scratch", "run:" + "a" * 32)


@pytest.mark.tier_b
def test_a_run_id_that_yields_no_directory_name_is_refused(tmp_path):
    with pytest.raises(AssessmentObservationError, match="yields no scratch"):
        scratch_directory(tmp_path, "operator-entry")
