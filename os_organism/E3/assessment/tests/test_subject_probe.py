"""BL-157 AP-1 WO-1-C: Subject facts observed at run start, or UNKNOWN with a reason.

Fake server and fake device agent only; a socket guard proves no test reaches the
network.
Tests marked `tier_b` protect shape/format only; T1/T2 plans deselect them, so they run only at T3 or in a manual run.
"""
import json
import socket
from urllib.error import URLError

import pytest

from os_organism.E3.assessment import assessment_db as db
from os_organism.E3.assessment import method_v2_publish as publish
from os_organism.E3.assessment import method_v2_runner as runner
from os_organism.E3.assessment import method_v2_summary as summary
from os_organism.E3.assessment import observation, subject_probe
from os_organism.E3.assessment import provenance_snapshot as provenance
from os_organism.E3.assessment.contracts import AssessmentSubject, ContractError
from os_organism.E3.assessment.tests._contract_cache import (  # noqa: F401
    cached_method_contract,
    frozen_method_contract,
)
from os_organism.E3.assessment.tests.test_assessment_db import (  # noqa: F401
    canonical_store_untouched,
)
from os_organism.E3.assessment.tests.test_method_v2_runner import Clock, Engine, ready
from os_organism.E3.assessment.tests.test_metrics import subject

ENDPOINT = "http://spark:8000/v1"
AGENT = subject_probe.DeviceAgentTarget("http://spark:8080", "vllm-qwen")
IMAGE = "sha256:" + "9" * 64
OBSERVATION_URL = "http://spark:8080/runtime/workload/vllm-qwen/observation"
DRIVER = "580.95.05"
KERNEL = "6.17.0-1014-nvidia"
HOST = {
    "driver_version": {"value": DRIVER, "source": "nvidia-smi", "unavailable_reason": None},
    "kernel": {"value": KERNEL, "source": "uname -r", "unavailable_reason": None},
}
OLD_AGENT = object()  # an agent older than 1.0.12 sends no host_facts key at all


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    # BL-168 WO-4-B: these runs observe the Subject; the oracle readiness gate finds it ready.
    monkeypatch.setattr(runner, "check_oracle_readiness", lambda runtime: None)


def server(version="0.11.0"):
    calls = []

    def get_json(url, **kwargs):
        calls.append(url)
        if isinstance(version, Exception):
            raise version
        return {"version": version} if version is not None else {"status": "ok"}
    get_json.calls = calls
    return get_json


def agent(presence="ALIVE", image=IMAGE, error=None, host=HOST, observed_at="2026-10-04T12:00:00+00:00"):
    calls = []

    def reader(*, agent_url, workload_name, timeout):
        calls.append(workload_name)
        if error is not None:
            raise error
        url = agent_url + observation.OBSERVATION_PATH.format(name=workload_name)
        payload = {"workload_name": workload_name, "presence": presence, "instance_id": "c-1",
                   "artifact_id": image, "observed_at": observed_at}
        if host is not OLD_AGENT:
            payload["host_facts"] = host
        return url, payload
    reader.calls = calls
    return reader


def probe(**kwargs):
    values = dict(endpoint=ENDPOINT, subject=subject(), run_id="method-v2-1", device_agent=AGENT,
                  get_json=server(), observation_reader=agent())
    return subject_probe.probe_subject_facts(**(values | kwargs))


@pytest.mark.tier_b
def test_the_version_endpoint_is_the_server_root():
    assert subject_probe.version_url("http://spark:8000/v1") == "http://spark:8000/version"
    assert subject_probe.version_url("https://h/x/v1/") == "https://h/version"
    with pytest.raises(ValueError):
        subject_probe.version_url("not a url")


@pytest.mark.tier_b
def test_observable_facts_are_observed_with_channel_and_declaration():
    facts = probe()
    declared = subject()
    assert facts["runtime_version"] == {"value": "0.11.0", "source": "GET http://spark:8000/version",
                                        "declared": declared.runtime_version}
    assert facts["container_image_id"] == {
        "value": IMAGE, "source": f"GET {OBSERVATION_URL}", "declared": declared.container_identity}
    assert facts["driver_version"] == {"value": DRIVER, "source": f"GET {OBSERVATION_URL} host_facts.driver_version"}
    assert facts["kernel"] == {"value": KERNEL, "source": f"GET {OBSERVATION_URL} host_facts.kernel"}


@pytest.mark.tier_b
def test_image_and_host_facts_come_from_one_observation_read():
    reader = agent()
    probe(observation_reader=reader)
    assert reader.calls == ["vllm-qwen"]


@pytest.mark.tier_b
def test_host_facts_are_observed_whatever_the_workload_presence():
    facts = probe(observation_reader=agent(presence="ABSENT"))
    assert "no ALIVE image identity" in facts["container_image_id"]["reason"]
    assert facts["kernel"]["value"] == KERNEL


@pytest.mark.tier_b
def test_an_unusable_observation_still_yields_its_host_facts():
    facts = probe(observation_reader=agent(observed_at=""))
    assert facts["container_image_id"]["reason"].startswith("probe failed: AssessmentObservationError")
    assert facts["driver_version"]["value"] == DRIVER


@pytest.mark.parametrize("host,fact,reason", [
    (OLD_AGENT, "driver_version", subject_probe.NO_HOST_FACTS),
    (OLD_AGENT, "kernel", subject_probe.NO_HOST_FACTS),
    (HOST | {"driver_version": {"value": None, "source": "nvidia-smi",
                                "unavailable_reason": "nvidia-smi exited 9: NVIDIA-SMI has failed"}},
     "driver_version", "the device agent could not read it: nvidia-smi exited 9: NVIDIA-SMI has failed"),
    (HOST | {"kernel": {"value": KERNEL, "source": "uname -r", "unavailable_reason": "stale"}},
     "kernel", "the device agent could not read it: stale"),
    (HOST | {"kernel": {"value": " ", "source": "uname -r", "unavailable_reason": None}},
     "kernel", "reported kernel without a value or a reason"),
    ({"driver_version": HOST["driver_version"]}, "kernel", "host_facts carry no kernel"),
    ("garbage", "kernel", subject_probe.NO_HOST_FACTS),
])
@pytest.mark.tier_b
def test_an_unavailable_host_fact_is_unknown_with_the_agents_reason(host, fact, reason):
    result = probe(observation_reader=agent(host=host))[fact]
    assert result == {"reason": reason} or (set(result) == {"reason"} and reason in result["reason"])


@pytest.mark.parametrize("kwargs,fact,reason", [
    ({"get_json": server(URLError("refused"))}, "runtime_version", "probe failed: URLError"),
    ({"get_json": server(ValueError("bad json"))}, "runtime_version", "probe failed: ValueError: bad json"),
    ({"get_json": server(None)}, "runtime_version", "answered without a version string"),
    ({"device_agent": None}, "container_image_id", "no device agent and workload were named"),
    ({"device_agent": None}, "driver_version", "no device agent and workload were named"),
    ({"device_agent": None}, "kernel", "no device agent and workload were named"),
    ({"observation_reader": agent(presence="ABSENT")}, "container_image_id", "no ALIVE image identity"),
    ({"observation_reader": agent(error=observation.AssessmentObservationError("HTTP 503"))},
     "container_image_id", "probe failed: AssessmentObservationError: HTTP 503"),
    ({"observation_reader": agent(error=observation.AssessmentObservationError("HTTP 503"))},
     "driver_version", "probe failed: AssessmentObservationError: HTTP 503"),
    ({"observation_reader": agent(error=observation.AssessmentObservationError("HTTP 503"))},
     "kernel", "probe failed: AssessmentObservationError: HTTP 503"),
])
@pytest.mark.tier_b
def test_a_failed_probe_is_unknown_with_its_reason(kwargs, fact, reason):
    result = probe(**kwargs)[fact]
    assert set(result) == {"reason"} and reason in result["reason"]


@pytest.mark.tier_b
def test_declared_and_observed_are_both_recorded_and_compared_exactly():
    mismatch = provenance.capture_instrument_snapshot(observed_subject_facts=probe()).payload["subject"]
    image = mismatch["container_image_id"]
    assert (image["status"], image["value"], image["equal_to_declared"]) == ("OBSERVED", IMAGE, False)
    assert image["declared"] == subject().container_identity
    match = provenance.capture_instrument_snapshot(observed_subject_facts=probe(
        observation_reader=agent(image=subject().container_identity))).payload["subject"]
    assert match["container_image_id"]["equal_to_declared"] is True
    assert mismatch["driver_version"] == {
        "status": "OBSERVED", "value": DRIVER, "source": f"GET {OBSERVATION_URL} host_facts.driver_version"}
    old = provenance.capture_instrument_snapshot(observed_subject_facts=probe(
        observation_reader=agent(host=OLD_AGENT))).payload["subject"]
    assert old["kernel"] == {"status": "UNKNOWN", "reason": subject_probe.NO_HOST_FACTS}


SCOUT_REVISION = "be2c265beafff7c269c9f0e279272eb29ccdcf6a"
SCOUT_CONFIG_URL = ("https://huggingface.co/RedHatAI/Llama-4-Scout-17B-16E-Instruct-NVFP4/resolve/"
                    f"{SCOUT_REVISION}/generation_config.json")
SCOUT_GENERATION_CONFIG = {"bos_token_id": 200000, "do_sample": True, "eos_token_id": [200001, 200007, 200008],
                           "pad_token_id": 200018, "temperature": 0.6, "top_p": 0.9}


def pinned(**launch):
    return AssessmentSubject.create(
        runtime_profile_id="vllm-scout", device="spark", hardware_provenance={},
        model_artifact="RedHatAI/Llama-4-Scout-17B-16E-Instruct-NVFP4", model_revision=SCOUT_REVISION,
        quantization="compressed_tensors_nvfp4", runtime="vllm", runtime_version="0.29.0+5013de39.dev",
        container_identity="nvcr.io/nvidia/vllm@sha256:" + "5" * 64, tool_parser={"name": "llama4_pythonic"},
        reasoning_parser=None, effective_launch_parameters=launch,
        sampling_parameters={"temperature": 0.6, "max_tokens": 8192})


def checkpoint(answer):
    calls = []

    def get_json(url, **kwargs):
        calls.append(url)
        if url == SCOUT_CONFIG_URL:
            if isinstance(answer, Exception):
                raise answer
            return answer
        return {"version": "0.29.0+5013de39.dev"}
    get_json.calls = calls
    return get_json


@pytest.mark.tier_b
def test_checkpoint_sampling_defaults_are_observed_at_the_pinned_revision():
    """BL-157 AP-4-pre MUST 7: what vLLM applies for unsent sampling keys, with its source."""
    get_json = checkpoint(SCOUT_GENERATION_CONFIG)
    fact = probe(subject=pinned(), get_json=get_json)["checkpoint_sampling_defaults"]
    assert fact == {"value": {"temperature": 0.6, "top_p": 0.9}, "source": f"GET {SCOUT_CONFIG_URL}"}
    assert SCOUT_CONFIG_URL in get_json.calls
    snapshot = provenance.capture_instrument_snapshot(observed_subject_facts=probe(
        subject=pinned(), get_json=checkpoint(SCOUT_GENERATION_CONFIG))).payload["subject"]
    assert snapshot["checkpoint_sampling_defaults"] == {
        "status": "OBSERVED", "value": {"temperature": 0.6, "top_p": 0.9}, "source": f"GET {SCOUT_CONFIG_URL}"}


@pytest.mark.tier_b
def test_a_checkpoint_without_generation_config_is_an_empty_observation():
    from urllib.error import HTTPError

    missing = HTTPError(SCOUT_CONFIG_URL, 404, "Not Found", None, None)
    fact = probe(subject=pinned(), get_json=checkpoint(missing))["checkpoint_sampling_defaults"]
    assert fact["value"] == {} and "404" in fact["source"]


@pytest.mark.parametrize("kwargs,reason", [
    ({"subject": pinned(generation_config="vllm")}, "generation_config='vllm'"),
    ({}, "is not a pinned Hugging Face reference"),
    ({"subject": pinned(), "get_json": checkpoint(URLError("offline"))}, "probe failed: URLError"),
    ({"subject": pinned(), "get_json": checkpoint(["not", "an", "object"])}, "answered with no JSON object"),
])
@pytest.mark.tier_b
def test_unobservable_checkpoint_defaults_are_unknown_with_a_reason(kwargs, reason):
    fact = probe(**kwargs)["checkpoint_sampling_defaults"]
    assert set(fact) == {"reason"} and reason in fact["reason"]


@pytest.mark.parametrize("fact", [{"reason": ""}, {"value": 1}, {"value": 1, "source": "x", "extra": 2}])
@pytest.mark.tier_b
def test_the_snapshot_refuses_any_other_fact_shape(fact):
    with pytest.raises(ContractError):
        provenance.capture_instrument_snapshot(observed_subject_facts={"kernel": fact})


def _run(tmp_path, monkeypatch, name, *, image=IMAGE, get_json=None, behavior=None):
    monkeypatch.setattr(subject_probe, "_get_json", get_json or server())
    monkeypatch.setattr(observation, "read_observation_payload", agent(image=image))
    clock = Clock()
    root = tmp_path / name
    result = runner.run_method_v2(subject=ready(), endpoint=ENDPOINT, evidence_scope=root, assessment_intent="NEW",
                                  engine=Engine(clock, behavior), clock=clock, device_agent=AGENT)
    return result, json.loads((root / summary.SNAPSHOT_NAME).read_text())


def _outcomes(result):
    return (result["workload_suitability"], result["role_qualification"], result["termination"],
            [(row["instrument"], row["outcome"], row["disposition"]) for row in result["instruments"]])


@pytest.mark.tier_b
def test_the_run_binds_observed_facts_once_at_start(tmp_path, monkeypatch):
    get_json = server()
    result, snapshot = _run(tmp_path, monkeypatch, "a", get_json=get_json)
    assert get_json.calls == ["http://spark:8000/version"]
    assert snapshot["subject"]["runtime_version"]["status"] == "OBSERVED"
    assert snapshot["subject"]["container_image_id"]["value"] == IMAGE
    assert (snapshot["subject"]["driver_version"]["value"], snapshot["subject"]["kernel"]["value"]) == (
        DRIVER, KERNEL)
    _, again = _run(tmp_path, monkeypatch, "b")
    assert again == snapshot, "identical observations give an identical snapshot"
    assert "2026-10-04T12:00:00" not in json.dumps(snapshot)


def test_probe_results_never_change_the_qualification(tmp_path, monkeypatch):
    observed, _ = _run(tmp_path, monkeypatch, "observed")
    failed, facts = _run(tmp_path, monkeypatch, "failed", get_json=server(URLError("down")))
    mismatched, _ = _run(tmp_path, monkeypatch, "mismatch", image="sha256:" + "0" * 64)
    assert facts["subject"]["runtime_version"]["status"] == "UNKNOWN"
    assert _outcomes(observed) == _outcomes(failed) == _outcomes(mismatched)
    assert observed["method_plan_identity"] == failed["method_plan_identity"]


@pytest.mark.tier_b
def test_an_unexpected_probe_crash_is_a_reason_not_an_abort(tmp_path, monkeypatch):
    def crash(**kwargs):
        raise RuntimeError("probe bug")

    monkeypatch.setattr(runner, "probe_subject_facts", crash)
    clock = Clock()
    result = runner.run_method_v2(subject=ready(), endpoint=ENDPOINT, evidence_scope=tmp_path, assessment_intent="NEW",
                                  engine=Engine(clock), clock=clock)
    assert result["termination"]["reason"] == "COMPLETE"
    facts = json.loads((tmp_path / summary.SNAPSHOT_NAME).read_text())["subject"]
    assert {fact["reason"] for fact in facts.values()} == {"probe failed: RuntimeError: probe bug"}


@pytest.mark.tier_b
def test_observed_facts_publish_once_and_retry_is_already_recorded(tmp_path, monkeypatch):
    result, snapshot = _run(tmp_path, monkeypatch, "scope")
    store = tmp_path / "assessment.db"
    db.migrate(store)
    first = publish.publish_method_v2_run(evidence_scope=tmp_path / "scope", db_path=store)
    again = publish.publish_method_v2_run(evidence_scope=tmp_path / "scope", db_path=store)
    assert (first.outcome, again.outcome) == (db.RecordOutcome.RECORDED, db.RecordOutcome.ALREADY_RECORDED)
    assert db.read_run(store, result["run_id"])["snapshot_id"] ==         provenance.InstrumentSnapshot.from_payload(snapshot).snapshot_id
