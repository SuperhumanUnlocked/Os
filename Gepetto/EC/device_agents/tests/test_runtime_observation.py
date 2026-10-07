"""
Tests for the BL-143 physical runtime observation contract (Agent side).

The whole point of the contract is that "I could not tell" is a distinct answer
from "it is not there", so most of these tests are about which failures are
allowed to produce ABSENT (almost none) and which must produce INDETERMINATE.
"""

import subprocess
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from Gepetto.EC.device_agents.app.core.models import (
    HostFact,
    HostFacts,
    PhysicalEvidence,
    PresenceState,
    ReadinessState,
    RuntimeObservation,
    new_observation,
)
from Gepetto.EC.device_agents.app.main import app
from Gepetto.EC.device_agents.app.platform.linux import host_facts
from Gepetto.EC.device_agents.app.platform.linux.container_inspector import (
    OBSERVE_FORMAT,
    observe_container,
)

client = TestClient(app)

DRIVER = "580.95.05"
KERNEL = "6.11.0-1016-nvidia"
OBSERVED_HOST = HostFacts(
    driver_version=HostFact(value=DRIVER, source="nvidia-smi"),
    kernel=HostFact(value=KERNEL, source="uname -r"),
)


@pytest.fixture(autouse=True)
def stub_host_facts(monkeypatch):
    """No test reads the real host: the endpoint gets a fixed reading."""
    monkeypatch.setattr(host_facts, "current_host_facts", lambda: OBSERVED_HOST)

# Full 64-hex container ids — the identity docker regenerates on every `run`.
ID_A = "3f2a" + "0" * 60
ID_B = "9c71" + "1" * 60

# Content-addressed artifact ids, as docker prints {{.Image}}. Two different
# incarnations of the SAME artifact share these; a rebuild changes them.
ART_A = "sha256:" + "a" * 64
ART_B = "sha256:" + "b" * 64


def _line(running="true", instance=ID_A, artifact=ART_A):
    """One probe line in the three-field OBSERVE_FORMAT shape."""
    return f"{running}|{instance}|{artifact}"


def _cp(returncode=0, stdout="", stderr=""):
    return subprocess.CompletedProcess(
        args=["docker"], returncode=returncode, stdout=stdout, stderr=stderr
    )


def _runner(returncode=0, stdout="", stderr=""):
    return MagicMock(return_value=_cp(returncode, stdout, stderr))


# === probe construction: liveness and identity from ONE observation ===

def test_probe_asks_for_running_id_and_artifact_in_one_call():
    """Liveness and both identities must come from the same inspect, or they can
    describe two different incarnations."""
    fake = _runner(0, _line(instance=ID_A))
    observe_container("vllm-qwen", runner=fake)

    assert fake.call_count == 1
    assert fake.call_args[0][0] == [
        "docker", "inspect", "--format", OBSERVE_FORMAT, "vllm-qwen",
    ]
    assert OBSERVE_FORMAT == "{{.State.Running}}|{{.Id}}|{{.Image}}"


# === docker outcome -> presence mapping ===

def test_running_with_identity_is_alive():
    obs = observe_container("vllm-qwen", runner=_runner(0, _line(instance=ID_A)))
    assert obs.presence is PresenceState.ALIVE
    assert obs.instance_id == ID_A
    assert obs.workload_name == "vllm-qwen"


def test_not_found_is_absent():
    """docker proving the workload does not exist is the one non-zero exit that
    may be read as ABSENT."""
    obs = observe_container(
        "nope", runner=_runner(1, stderr="Error: No such object: nope")
    )
    assert obs.presence is PresenceState.ABSENT
    assert obs.instance_id is None
    assert obs.physical_evidence.diagnostic


def test_not_found_daemon_phrasing_is_absent():
    """The daemon's alternative phrasing ("No such container") is the same proof."""
    obs = observe_container(
        "nope",
        runner=_runner(
            1, stderr="Error response from daemon: No such container: nope"
        ),
    )
    assert obs.presence is PresenceState.ABSENT


def test_not_running_is_absent():
    """A successful inspect reporting Running=false proves there is no live
    incarnation — this is what keeps the legacy boolean mapping exact."""
    obs = observe_container("stopped", runner=_runner(0, _line(running="false")))
    assert obs.presence is PresenceState.ABSENT
    assert obs.instance_id is None  # identity only accompanies ALIVE


def test_timeout_is_indeterminate_never_absent():
    def timeout_runner(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout"))

    obs = observe_container("hang", runner=timeout_runner)
    assert obs.presence is PresenceState.INDETERMINATE
    assert obs.presence is not PresenceState.ABSENT
    assert "timed out" in obs.physical_evidence.diagnostic


def test_docker_error_is_indeterminate_never_absent():
    """A dead daemon must never be mistaken for a dead workload."""
    obs = observe_container(
        "vllm-qwen",
        runner=_runner(
            1, stderr="Cannot connect to the Docker daemon at unix:///var/run/docker.sock"
        ),
    )
    assert obs.presence is PresenceState.INDETERMINATE
    assert "exit 1" in obs.physical_evidence.diagnostic


def test_permission_denied_is_indeterminate():
    obs = observe_container(
        "vllm-qwen", runner=_runner(1, stderr="permission denied while trying to connect")
    )
    assert obs.presence is PresenceState.INDETERMINATE


def test_runner_raising_oserror_is_indeterminate():
    """docker binary missing entirely — still uncertainty, still no exception."""

    def exploding_runner(cmd, **kwargs):
        raise OSError(2, "No such file or directory: 'docker'")

    obs = observe_container("vllm-qwen", runner=exploding_runner)
    assert obs.presence is PresenceState.INDETERMINATE
    # OSError(2, ...) is constructed as FileNotFoundError; the diagnostic names
    # the concrete type it actually caught.
    assert "FileNotFoundError" in obs.physical_evidence.diagnostic


def test_malformed_output_is_indeterminate():
    obs = observe_container("weird", runner=_runner(0, "true"))
    assert obs.presence is PresenceState.INDETERMINATE
    assert "unexpected inspect format" in obs.physical_evidence.diagnostic


def test_unreadable_running_state_is_indeterminate():
    obs = observe_container("weird", runner=_runner(0, _line(running="<no value>")))
    assert obs.presence is PresenceState.INDETERMINATE
    assert "unreadable running state" in obs.physical_evidence.diagnostic


def test_running_without_identity_is_indeterminate():
    """M3: running but unidentified is NOT a weaker ALIVE. Without identity the
    observer cannot distinguish this incarnation from its replacement."""
    obs = observe_container("vllm-qwen", runner=_runner(0, _line(instance="")))
    assert obs.presence is PresenceState.INDETERMINATE
    assert obs.instance_id is None
    assert "identity" in obs.physical_evidence.diagnostic


# === probe line shape: three fields, and what an older line means ===

def test_three_field_line_yields_both_identities():
    """The shape agent 1.0.9 actually asks docker for."""
    obs = observe_container("vllm-qwen", runner=_runner(0, _line()))
    assert obs.presence is PresenceState.ALIVE
    assert obs.instance_id == ID_A
    assert obs.artifact_id == ART_A


def test_two_field_line_is_indeterminate_never_absent():
    """An older probe's output proves nothing about the workload.

    It is tempting to read `true|<id>` as "alive, artifact unknown", but the
    parser cannot tell that line from a truncated one, and a wrong ABSENT is the
    failure this whole contract is built to prevent. Uncertainty is the honest
    answer, and it is explicitly NOT absence.
    """
    obs = observe_container("vllm-qwen", runner=_runner(0, f"true|{ID_A}"))
    assert obs.presence is PresenceState.INDETERMINATE
    assert obs.presence is not PresenceState.ABSENT
    assert "2 fields, expected 3" in obs.physical_evidence.diagnostic
    assert obs.instance_id is None
    assert obs.artifact_id is None


def test_running_without_artifact_identity_is_indeterminate():
    """Same rule as a missing incarnation identity, on the other axis."""
    obs = observe_container("vllm-qwen", runner=_runner(0, _line(artifact="")))
    assert obs.presence is PresenceState.INDETERMINATE
    assert obs.artifact_id is None
    assert "artifact identity" in obs.physical_evidence.diagnostic


# === artifact identity semantics ===

def test_recreate_keeps_the_artifact_while_changing_the_incarnation():
    """The property that makes artifact_id worth carrying: restarting a workload
    changes what is running but not what it was built from."""
    before = observe_container("w", runner=_runner(0, _line(instance=ID_A)))
    after = observe_container("w", runner=_runner(0, _line(instance=ID_B)))

    assert before.instance_id != after.instance_id
    assert before.artifact_id == after.artifact_id == ART_A


def test_rebuild_changes_the_artifact():
    before = observe_container("w", runner=_runner(0, _line(artifact=ART_A)))
    after = observe_container("w", runner=_runner(0, _line(artifact=ART_B)))
    assert before.artifact_id != after.artifact_id


def test_artifact_id_is_passed_through_verbatim():
    """No repo-digest lookup, no shortening: exactly what {{.Image}} printed."""
    obs = observe_container("w", runner=_runner(0, _line()))
    assert obs.artifact_id == ART_A
    assert obs.artifact_id.startswith("sha256:")


def test_artifact_identity_is_recorded_in_the_evidence():
    obs = observe_container("w", runner=_runner(0, _line()))
    assert obs.physical_evidence.facts["observed_artifact_id"] == ART_A


# === incarnation identity semantics ===

def test_recreate_yields_a_different_identity():
    """The property the whole contract rests on: same name, same port, new
    incarnation -> different instance_id."""
    before = observe_container("vllm-qwen", runner=_runner(0, _line(instance=ID_A)))
    after = observe_container("vllm-qwen", runner=_runner(0, _line(instance=ID_B)))

    assert before.presence is after.presence is PresenceState.ALIVE
    assert before.workload_name == after.workload_name  # name is NOT identity
    assert before.instance_id != after.instance_id


def test_same_incarnation_yields_a_stable_identity():
    obs1 = observe_container("vllm-qwen", runner=_runner(0, _line(instance=ID_A)))
    obs2 = observe_container("vllm-qwen", runner=_runner(0, _line(instance=ID_A)))
    assert obs1.instance_id == obs2.instance_id


def test_identity_is_the_full_id_not_the_short_form():
    """A truncated id is a weaker identity; the adapter must pass .Id through
    verbatim rather than shortening it."""
    obs = observe_container("vllm-qwen", runner=_runner(0, _line(instance=ID_A)))
    assert obs.instance_id == ID_A
    assert len(obs.instance_id) == 64


# === readiness is an independent axis ===

def test_readiness_is_never_derived_from_presence():
    """No readiness probe exists in this AP, so readiness is unknown for every
    presence value — including ALIVE, which must not imply READY."""
    alive = observe_container("a", runner=_runner(0, _line(instance=ID_A)))
    absent = observe_container("b", runner=_runner(0, _line(running="false")))
    unknown = observe_container("c", runner=_runner(1, stderr="daemon down"))

    for obs in (alive, absent, unknown):
        assert obs.readiness is ReadinessState.INDETERMINATE


# === evidence ===

def test_indeterminate_always_carries_a_diagnostic():
    """An uncertain observation that cannot say why is not actionable."""
    cases = [
        observe_container("a", runner=_runner(0, "true")),
        observe_container("b", runner=_runner(0, _line(instance=""))),
        observe_container("c", runner=_runner(1, stderr="daemon down")),
        observe_container("d", runner=_runner(0, f"maybe|{ID_A}")),
    ]
    for obs in cases:
        assert obs.presence is PresenceState.INDETERMINATE
        assert obs.physical_evidence.diagnostic


def test_evidence_carries_the_raw_physical_facts():
    obs = observe_container(
        "vllm-qwen", runner=_runner(0, _line(instance=ID_A), stderr="")
    )
    facts = obs.physical_evidence.facts
    assert facts["probe_exit_code"] == "0"
    assert facts["observed_running"] == "true"
    assert facts["observed_instance_id"] == ID_A
    assert "docker inspect" in facts["probe_command"]


# === DTO invariant: identity present IFF ALIVE ===

def test_alive_without_identity_is_demoted_by_the_model():
    """Enforced structurally, so no producer can emit a nonsense observation."""
    obs = new_observation("w", PresenceState.ALIVE, instance_id=None)
    assert obs.presence is PresenceState.INDETERMINATE
    assert obs.instance_id is None
    assert "not a legal observation" in obs.physical_evidence.diagnostic


def test_alive_with_blank_identity_is_demoted():
    obs = new_observation("w", PresenceState.ALIVE, instance_id="   ")
    assert obs.presence is PresenceState.INDETERMINATE


def test_demotion_preserves_an_existing_diagnostic():
    obs = new_observation(
        "w", PresenceState.ALIVE, instance_id=None, diagnostic="probe was flaky"
    )
    assert "probe was flaky" in obs.physical_evidence.diagnostic
    assert "not a legal observation" in obs.physical_evidence.diagnostic


def test_identity_is_dropped_when_not_alive():
    for presence in (PresenceState.ABSENT, PresenceState.INDETERMINATE):
        obs = new_observation(
            "w", presence, instance_id=ID_A, artifact_id=ART_A
        )
        assert obs.instance_id is None


def test_alive_with_identity_is_preserved():
    obs = new_observation("w", PresenceState.ALIVE, instance_id=ID_A, artifact_id=ART_A)
    assert obs.presence is PresenceState.ALIVE
    assert obs.instance_id == ID_A


def test_alive_without_artifact_identity_is_demoted_by_the_model():
    """Absent artifact identity, ALIVE claimed."""
    obs = new_observation("w", PresenceState.ALIVE, instance_id=ID_A)
    assert obs.presence is PresenceState.INDETERMINATE
    assert obs.artifact_id is None
    assert "artifact identity" in obs.physical_evidence.diagnostic


def test_alive_with_blank_artifact_identity_is_demoted():
    """Blank artifact identity, ALIVE claimed."""
    obs = new_observation(
        "w", PresenceState.ALIVE, instance_id=ID_A, artifact_id="   "
    )
    assert obs.presence is PresenceState.INDETERMINATE
    assert obs.artifact_id is None


def test_both_identities_missing_are_named_in_one_reason():
    """The diagnostic says what is actually wrong, not just the first failure."""
    obs = new_observation("w", PresenceState.ALIVE)
    assert obs.presence is PresenceState.INDETERMINATE
    assert "incarnation identity and artifact identity" in (
        obs.physical_evidence.diagnostic
    )


def test_artifact_identity_is_dropped_when_not_alive():
    """Present artifact identity, non-ALIVE presence."""
    for presence in (PresenceState.ABSENT, PresenceState.INDETERMINATE):
        obs = new_observation("w", presence, instance_id=ID_A, artifact_id=ART_A)
        assert obs.artifact_id is None
        assert obs.presence is presence


def test_alive_with_both_identities_is_preserved():
    obs = new_observation(
        "w", PresenceState.ALIVE, instance_id=ID_A, artifact_id=ART_A
    )
    assert obs.presence is PresenceState.ALIVE
    assert obs.instance_id == ID_A
    assert obs.artifact_id == ART_A


def test_identity_left_at_its_default_is_never_observed():
    """F157-01: an identity counts only when it was supplied, so a producer
    that never names one cannot claim ALIVE through the field default."""
    obs = RuntimeObservation(
        workload_name="w", presence=PresenceState.ALIVE, observed_at="2026-10-04T12:00:00+00:00"
    )
    assert obs.presence is PresenceState.INDETERMINATE
    assert "incarnation identity and artifact identity" in obs.physical_evidence.diagnostic


# === host facts: observed or unavailable with a reason (F157-01 guard) ===

def test_host_facts_left_at_their_default_are_unavailable_never_observed():
    obs = new_observation("w", PresenceState.ABSENT)
    for fact in (obs.host_facts.driver_version, obs.host_facts.kernel):
        assert fact.value is None
        assert fact.unavailable_reason == "no value was reported"


@pytest.mark.parametrize("kwargs,reason", [
    ({}, "no value was reported"),
    ({"source": "nvidia-smi"}, "no value was reported"),
    ({"value": "   ", "source": "nvidia-smi"}, "no value was reported"),
    ({"value": DRIVER}, "a value without its source is not an observation"),
    ({"value": DRIVER, "source": "nvidia-smi", "unavailable_reason": "stale"}, "stale"),
])
def test_a_host_fact_without_a_supplied_value_and_source_is_unavailable(kwargs, reason):
    fact = HostFact(**kwargs)
    assert fact.value is None
    assert fact.unavailable_reason == reason


def test_a_host_fact_with_value_and_source_is_observed():
    fact = HostFact(value=DRIVER, source="nvidia-smi")
    assert (fact.value, fact.source, fact.unavailable_reason) == (DRIVER, "nvidia-smi", None)


def test_host_facts_survive_revalidation_unchanged():
    """The response model re-validates what the route returns; the guard must
    be idempotent so an observed fact does not demote on the way out."""
    unavailable = HostFacts(kernel=HostFact(source="uname -r", unavailable_reason="no uname"))
    for facts in (OBSERVED_HOST, unavailable):
        assert HostFacts.model_validate(facts.model_dump()) == facts


# === host facts: device read ===

def test_driver_version_is_read_from_one_nvidia_smi_query():
    fake = _runner(0, f"{DRIVER}\n{DRIVER}\n")
    fact = host_facts.read_driver_version(runner=fake)
    assert fake.call_args[0][0] == list(host_facts.DRIVER_ARGV)
    assert (fact.value, fact.source) == (DRIVER, " ".join(host_facts.DRIVER_ARGV))


@pytest.mark.parametrize("runner,reason", [
    (MagicMock(side_effect=subprocess.TimeoutExpired("nvidia-smi", 5)), "timed out"),
    (MagicMock(side_effect=FileNotFoundError("nvidia-smi")), "could not be executed: FileNotFoundError"),
    (_runner(9, "", "NVIDIA-SMI has failed"), "exited 9: NVIDIA-SMI has failed"),
    (_runner(0, "\n"), "reported no driver version"),
    (_runner(0, "580.95.05\n570.10\n"), "more than one driver version"),
])
def test_a_failed_driver_read_is_unavailable_with_its_reason(runner, reason):
    fact = host_facts.read_driver_version(runner=runner)
    assert fact.value is None
    assert reason in fact.unavailable_reason


def test_kernel_is_the_running_release():
    fact = host_facts.read_kernel(uname=lambda: MagicMock(release=f"{KERNEL}\n"))
    assert (fact.value, fact.source) == (KERNEL, host_facts.KERNEL_SOURCE)


@pytest.mark.parametrize("uname,reason", [
    (MagicMock(side_effect=OSError("denied")), "uname failed: OSError"),
    (lambda: MagicMock(release="  "), "no kernel release"),
])
def test_a_failed_kernel_read_is_unavailable_with_its_reason(uname, reason):
    fact = host_facts.read_kernel(uname=uname)
    assert fact.value is None
    assert reason in fact.unavailable_reason


def test_host_facts_are_read_once_in_the_background_and_then_only_reported(monkeypatch):
    monkeypatch.undo()  # drop the autouse stub: this test is about the real reporter
    monkeypatch.setattr(host_facts, "_read", None)
    current = host_facts.current_host_facts
    for fact in (current().driver_version, current().kernel):
        assert (fact.value, fact.unavailable_reason) == (None, host_facts.NOT_YET_READ)

    calls = []
    host_facts.start_reading(reader=lambda: calls.append("read") or OBSERVED_HOST).join(5)
    assert current() is OBSERVED_HOST
    assert current() is OBSERVED_HOST
    assert calls == ["read"]


def test_a_crashing_host_read_is_remembered_as_unavailable(monkeypatch):
    monkeypatch.undo()
    monkeypatch.setattr(host_facts, "_read", None)

    def crash():
        raise RuntimeError("boom")

    host_facts.start_reading(reader=crash).join(5)
    for fact in (host_facts.current_host_facts().driver_version, host_facts.current_host_facts().kernel):
        assert fact.value is None
        assert fact.unavailable_reason == "host fact read failed: RuntimeError: boom"


def test_the_agent_starts_the_host_read_once_at_startup(monkeypatch):
    started = []
    monkeypatch.setattr(host_facts, "start_reading", lambda: started.append(True))
    with TestClient(app):
        pass
    assert started == [True]


# === device neutrality (M6) ===

def test_dto_field_names_carry_no_runtime_technology_vocabulary():
    """The DTO must survive a device backend that is not Docker."""
    banned = ("docker", "container", "spark", "systemd", "image", "ollama")
    names = (
        set(RuntimeObservation.model_fields)
        | set(PhysicalEvidence.model_fields)
        | set(HostFacts.model_fields)
        | set(HostFact.model_fields)
    )
    for name in names:
        assert not any(word in name.lower() for word in banned), name


def test_presence_and_readiness_values_are_technology_neutral():
    assert {s.value for s in PresenceState} == {"ALIVE", "ABSENT", "INDETERMINATE"}
    assert {s.value for s in ReadinessState} == {"READY", "NOT_READY", "INDETERMINATE"}


# === endpoint ===

def _get(name="vllm-qwen"):
    return client.get(f"/runtime/workload/{name}/observation")


def test_endpoint_returns_alive_observation(monkeypatch):
    monkeypatch.setattr(
        "Gepetto.EC.device_agents.app.platform.linux.container_inspector.observe_container",
        lambda name: new_observation(
            name, PresenceState.ALIVE, instance_id=ID_A, artifact_id=ART_A
        ),
    )
    resp = _get()
    assert resp.status_code == 200
    body = resp.json()
    assert body["workload_name"] == "vllm-qwen"
    assert body["presence"] == "ALIVE"
    assert body["instance_id"] == ID_A
    assert body["readiness"] == "INDETERMINATE"
    assert body["observed_at"]


def test_endpoint_returns_absent_observation(monkeypatch):
    monkeypatch.setattr(
        "Gepetto.EC.device_agents.app.platform.linux.container_inspector.observe_container",
        lambda name: new_observation(
            name, PresenceState.ABSENT, diagnostic="proved missing"
        ),
    )
    body = _get().json()
    assert body["presence"] == "ABSENT"
    assert body["instance_id"] is None
    assert body["physical_evidence"]["diagnostic"] == "proved missing"


def test_endpoint_reports_uncertainty_as_http_200_not_an_error(monkeypatch):
    """Uncertainty travels inside the contract, so the Router parses one shape."""
    monkeypatch.setattr(
        "Gepetto.EC.device_agents.app.platform.linux.container_inspector.observe_container",
        lambda name: new_observation(
            name, PresenceState.INDETERMINATE, diagnostic="daemon unreachable"
        ),
    )
    resp = _get()
    assert resp.status_code == 200
    assert resp.json()["presence"] == "INDETERMINATE"


def test_endpoint_delegates_to_the_seam_with_the_requested_name(monkeypatch):
    seen = {}

    def fake(name):
        seen["name"] = name
        return new_observation(name, PresenceState.ABSENT)

    monkeypatch.setattr(
        "Gepetto.EC.device_agents.app.platform.linux.container_inspector.observe_container",
        fake,
    )
    _get("some-other-workload")
    assert seen["name"] == "some-other-workload"


def test_legacy_boolean_endpoint_is_unchanged(monkeypatch):
    """M5: the compatibility endpoint keeps its exact shape alongside the new one."""
    monkeypatch.setattr(
        "Gepetto.EC.device_agents.app.platform.linux.container_inspector.container_running",
        lambda name: True,
    )
    body = client.get("/runtime/container/vllm-qwen/running").json()
    assert body == {"name": "vllm-qwen", "running": True}


def test_endpoint_carries_the_host_facts_whatever_the_presence(monkeypatch):
    monkeypatch.setattr(
        "Gepetto.EC.device_agents.app.platform.linux.container_inspector.observe_container",
        lambda name: new_observation(name, PresenceState.ABSENT, diagnostic="proved missing"),
    )
    body = _get().json()
    assert body["presence"] == "ABSENT"
    assert body["host_facts"] == {
        "driver_version": {"value": DRIVER, "source": "nvidia-smi", "unavailable_reason": None},
        "kernel": {"value": KERNEL, "source": "uname -r", "unavailable_reason": None},
    }


def test_a_failed_host_read_never_fails_the_observation(monkeypatch):
    """The read failure travels inside the contract; the observation itself
    still answers 200 with its own verdict intact."""
    monkeypatch.setattr(
        "Gepetto.EC.device_agents.app.platform.linux.container_inspector.observe_container",
        lambda name: new_observation(name, PresenceState.ALIVE, instance_id=ID_A, artifact_id=ART_A),
    )
    monkeypatch.setattr(host_facts, "current_host_facts", lambda: HostFacts(
        driver_version=host_facts.read_driver_version(
            runner=MagicMock(side_effect=FileNotFoundError("nvidia-smi"))),
        kernel=host_facts.read_kernel(uname=MagicMock(side_effect=OSError("denied"))),
    ))
    resp = _get()
    assert resp.status_code == 200
    body = resp.json()
    assert (body["presence"], body["instance_id"]) == ("ALIVE", ID_A)
    for name in ("driver_version", "kernel"):
        assert body["host_facts"][name]["value"] is None
        assert body["host_facts"][name]["unavailable_reason"]
