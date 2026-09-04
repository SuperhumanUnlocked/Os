# ---
# Header_Standard: "V1.4"
# Title: "Device Agent Runtime Observation Contract Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.DeviceAgents"
# FilePath: "Gepetto/EC/device_agents/tests/test_runtime_observation.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   BL-143 contract tests: the docker-outcome -> presence mapping of
#   container_inspector.observe_container, the RuntimeObservation identity
#   invariant, device-neutrality of the DTO surface, and the
#   /runtime/workload/{name}/observation endpoint. Injected runner only —
#   zero real docker invocation.
# DocID: "da-test-runtime-observation-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.DeviceAgents.App.API.Runtime"
#   - "Gepetto.EC.DeviceAgents.App.Platform.Linux.ContainerInspector"
# DependsOn:
#   - "pip:pytest"
#   - "pip:fastapi"
# ---
"""
Tests for the BL-143 physical runtime observation contract (Agent side).

The whole point of the contract is that "I could not tell" is a distinct answer
from "it is not there", so most of these tests are about which failures are
allowed to produce ABSENT (almost none) and which must produce INDETERMINATE.
"""

import subprocess
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from Gepetto.EC.device_agents.app.core.models import (
    PhysicalEvidence,
    PresenceState,
    ReadinessState,
    RuntimeObservation,
    new_observation,
)
from Gepetto.EC.device_agents.app.main import app
from Gepetto.EC.device_agents.app.platform.linux.container_inspector import (
    OBSERVE_FORMAT,
    observe_container,
)

client = TestClient(app)

# Full 64-hex container ids — the identity docker regenerates on every `run`.
ID_A = "3f2a" + "0" * 60
ID_B = "9c71" + "1" * 60


def _cp(returncode=0, stdout="", stderr=""):
    return subprocess.CompletedProcess(
        args=["docker"], returncode=returncode, stdout=stdout, stderr=stderr
    )


def _runner(returncode=0, stdout="", stderr=""):
    return MagicMock(return_value=_cp(returncode, stdout, stderr))


# === probe construction: liveness and identity from ONE observation ===

def test_probe_asks_for_running_and_full_id_in_one_call():
    """Liveness and identity must come from the same inspect, or the pair can
    describe two different incarnations."""
    fake = _runner(0, f"true|{ID_A}")
    observe_container("vllm-qwen", runner=fake)

    assert fake.call_count == 1
    assert fake.call_args[0][0] == [
        "docker", "inspect", "--format", OBSERVE_FORMAT, "vllm-qwen",
    ]
    assert OBSERVE_FORMAT == "{{.State.Running}}|{{.Id}}"


# === docker outcome -> presence mapping ===

def test_running_with_identity_is_alive():
    obs = observe_container("vllm-qwen", runner=_runner(0, f"true|{ID_A}"))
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
    obs = observe_container("stopped", runner=_runner(0, f"false|{ID_A}"))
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
    obs = observe_container("weird", runner=_runner(0, f"<no value>|{ID_A}"))
    assert obs.presence is PresenceState.INDETERMINATE
    assert "unreadable running state" in obs.physical_evidence.diagnostic


def test_running_without_identity_is_indeterminate():
    """M3: running but unidentified is NOT a weaker ALIVE. Without identity the
    observer cannot distinguish this incarnation from its replacement."""
    obs = observe_container("vllm-qwen", runner=_runner(0, "true|"))
    assert obs.presence is PresenceState.INDETERMINATE
    assert obs.instance_id is None
    assert "identity" in obs.physical_evidence.diagnostic


# === incarnation identity semantics ===

def test_recreate_yields_a_different_identity():
    """The property the whole contract rests on: same name, same port, new
    incarnation -> different instance_id."""
    before = observe_container("vllm-qwen", runner=_runner(0, f"true|{ID_A}"))
    after = observe_container("vllm-qwen", runner=_runner(0, f"true|{ID_B}"))

    assert before.presence is after.presence is PresenceState.ALIVE
    assert before.workload_name == after.workload_name  # name is NOT identity
    assert before.instance_id != after.instance_id


def test_same_incarnation_yields_a_stable_identity():
    obs1 = observe_container("vllm-qwen", runner=_runner(0, f"true|{ID_A}"))
    obs2 = observe_container("vllm-qwen", runner=_runner(0, f"true|{ID_A}"))
    assert obs1.instance_id == obs2.instance_id


def test_identity_is_the_full_id_not_the_short_form():
    """A truncated id is a weaker identity; the adapter must pass .Id through
    verbatim rather than shortening it."""
    obs = observe_container("vllm-qwen", runner=_runner(0, f"true|{ID_A}"))
    assert obs.instance_id == ID_A
    assert len(obs.instance_id) == 64


# === readiness is an independent axis ===

def test_readiness_is_never_derived_from_presence():
    """No readiness probe exists in this AP, so readiness is unknown for every
    presence value — including ALIVE, which must not imply READY."""
    alive = observe_container("a", runner=_runner(0, f"true|{ID_A}"))
    absent = observe_container("b", runner=_runner(0, f"false|{ID_A}"))
    unknown = observe_container("c", runner=_runner(1, stderr="daemon down"))

    for obs in (alive, absent, unknown):
        assert obs.readiness is ReadinessState.INDETERMINATE


# === evidence ===

def test_indeterminate_always_carries_a_diagnostic():
    """An uncertain observation that cannot say why is not actionable."""
    cases = [
        observe_container("a", runner=_runner(0, "true")),
        observe_container("b", runner=_runner(0, "true|")),
        observe_container("c", runner=_runner(1, stderr="daemon down")),
        observe_container("d", runner=_runner(0, f"maybe|{ID_A}")),
    ]
    for obs in cases:
        assert obs.presence is PresenceState.INDETERMINATE
        assert obs.physical_evidence.diagnostic


def test_evidence_carries_the_raw_physical_facts():
    obs = observe_container(
        "vllm-qwen", runner=_runner(0, f"true|{ID_A}", stderr="")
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
        obs = new_observation("w", presence, instance_id=ID_A)
        assert obs.instance_id is None


def test_alive_with_identity_is_preserved():
    obs = new_observation("w", PresenceState.ALIVE, instance_id=ID_A)
    assert obs.presence is PresenceState.ALIVE
    assert obs.instance_id == ID_A


# === device neutrality (M6) ===

def test_dto_field_names_carry_no_runtime_technology_vocabulary():
    """The DTO must survive a device backend that is not Docker."""
    banned = ("docker", "container", "spark", "systemd", "image", "ollama")
    names = set(RuntimeObservation.model_fields) | set(PhysicalEvidence.model_fields)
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
        lambda name: new_observation(name, PresenceState.ALIVE, instance_id=ID_A),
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
