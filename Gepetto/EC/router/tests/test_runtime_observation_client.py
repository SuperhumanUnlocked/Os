"""
---
Header_Standard: "V1.4"
Title: "Router Runtime Observation Client Tests"
DocType: "Code"
CodeType: "Tests"
System: "Gepetto"
Component: "Gepetto.EC.Router.Tests"
FilePath: "Gepetto/EC/router/tests/test_runtime_observation_client.py"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: >
  BL-143 contract tests for core/_observation.observe_runtime: faithful
  passthrough of ALIVE/ABSENT/INDETERMINATE, and every client-side failure
  (transport, timeout, HTTP status, malformed payload) resolving to
  INDETERMINATE with a diagnostic and never to ABSENT. Also pins that the
  boolean alive-guard in _health.py keeps its exact three-valued semantics.
DocID: "router-test-observation-client-001"
Visibility: "Visible"
Calls: []
DependsOn:
  - "Gepetto.EC.Router.Core.Observation"
  - "pip:pytest"
  - "pip:pytest-asyncio"
  - "pip:httpx2"
---
"""

from unittest.mock import AsyncMock, patch

import httpx2
import pytest

from Gepetto.EC.router.core._health import is_container_running
from Gepetto.EC.router.core._observation import (
    OBSERVATION_PATH,
    PhysicalEvidence,
    PresenceState,
    ReadinessState,
    RuntimeObservation,
    observe_runtime,
)

AGENT = "http://spark-509a:8000"
NAME = "vllm-qwen"
ID_A = "3f2a" + "0" * 60
ID_B = "9c71" + "1" * 60

_TARGET = "Gepetto.EC.router.core._observation.agent_get"


def _payload(presence, instance_id=None, readiness="INDETERMINATE",
             workload_name=NAME, diagnostic=None, facts=None):
    return {
        "workload_name": workload_name,
        "presence": presence,
        "instance_id": instance_id,
        "readiness": readiness,
        "physical_evidence": {"facts": facts or {}, "diagnostic": diagnostic},
        "observed_at": "2026-09-04T12:00:00+00:00",
    }


def _agent_returns(payload):
    return patch(_TARGET, AsyncMock(return_value=payload))


def _agent_raises(exc):
    return patch(_TARGET, AsyncMock(side_effect=exc))


# === faithful passthrough ===

@pytest.mark.asyncio
async def test_alive_passthrough_preserves_identity():
    with _agent_returns(_payload("ALIVE", ID_A)):
        obs = await observe_runtime(AGENT, NAME)

    assert obs.presence is PresenceState.ALIVE
    assert obs.instance_id == ID_A
    assert obs.workload_name == NAME
    assert obs.observed_at == "2026-09-04T12:00:00+00:00"  # the AGENT's instant


@pytest.mark.asyncio
async def test_absent_passthrough():
    with _agent_returns(_payload("ABSENT", diagnostic="proved missing")):
        obs = await observe_runtime(AGENT, NAME)

    assert obs.presence is PresenceState.ABSENT
    assert obs.instance_id is None
    assert obs.physical_evidence.diagnostic == "proved missing"


@pytest.mark.asyncio
async def test_indeterminate_passthrough_keeps_the_agents_diagnostic():
    """The Router must not overwrite the Agent's account of why it was unsure."""
    with _agent_returns(_payload("INDETERMINATE", diagnostic="docker daemon down")):
        obs = await observe_runtime(AGENT, NAME)

    assert obs.presence is PresenceState.INDETERMINATE
    assert obs.physical_evidence.diagnostic == "docker daemon down"


@pytest.mark.asyncio
async def test_readiness_passthrough_is_independent_of_presence():
    with _agent_returns(_payload("ALIVE", ID_A, readiness="NOT_READY")):
        obs = await observe_runtime(AGENT, NAME)

    assert obs.presence is PresenceState.ALIVE
    assert obs.readiness is ReadinessState.NOT_READY


@pytest.mark.asyncio
async def test_evidence_facts_survive_the_wire():
    with _agent_returns(_payload("ALIVE", ID_A, facts={"probe_exit_code": "0"})):
        obs = await observe_runtime(AGENT, NAME)

    assert obs.physical_evidence.facts["probe_exit_code"] == "0"


@pytest.mark.asyncio
async def test_recreate_is_visible_across_two_observations():
    with _agent_returns(_payload("ALIVE", ID_A)):
        before = await observe_runtime(AGENT, NAME)
    with _agent_returns(_payload("ALIVE", ID_B)):
        after = await observe_runtime(AGENT, NAME)

    assert before.instance_id != after.instance_id


# === the client asks the right question ===

@pytest.mark.asyncio
async def test_client_calls_the_observation_endpoint():
    mock = AsyncMock(return_value=_payload("ABSENT"))
    with patch(_TARGET, mock):
        await observe_runtime(AGENT, NAME, timeout=3.0)

    assert mock.await_args[0][0] == AGENT
    assert mock.await_args[0][1] == f"/runtime/workload/{NAME}/observation"
    assert mock.await_args.kwargs["timeout"] == 3.0
    assert OBSERVATION_PATH.format(name=NAME) == f"/runtime/workload/{NAME}/observation"


# === failures: INDETERMINATE, with a diagnostic, never ABSENT ===

@pytest.mark.parametrize(
    "exc",
    [
        httpx2.TimeoutException("timed out"),
        httpx2.ConnectError("connection refused"),
        httpx2.ReadError("read failed"),
        httpx2.HTTPError("generic http error"),
        ValueError("Agent2 response not JSON (HTTP 200): <html>"),
        RuntimeError("something nobody predicted"),
    ],
    ids=["timeout", "connect", "read", "http", "not-json", "unforeseen"],
)
@pytest.mark.asyncio
async def test_every_client_failure_is_indeterminate(exc):
    with _agent_raises(exc):
        obs = await observe_runtime(AGENT, NAME)

    assert obs.presence is PresenceState.INDETERMINATE
    assert obs.presence is not PresenceState.ABSENT
    assert obs.instance_id is None
    assert obs.physical_evidence.diagnostic
    assert obs.workload_name == NAME


@pytest.mark.asyncio
async def test_http_status_error_is_indeterminate():
    """agent_get raise_for_status turns 500 into an HTTPStatusError; a broken
    Agent is not evidence that the workload is gone."""
    request = httpx2.Request("GET", f"{AGENT}/runtime/workload/{NAME}/observation")
    response = httpx2.Response(500, request=request)
    with _agent_raises(httpx2.HTTPStatusError("500", request=request, response=response)):
        obs = await observe_runtime(AGENT, NAME)

    assert obs.presence is PresenceState.INDETERMINATE
    assert "500" in obs.physical_evidence.diagnostic


@pytest.mark.asyncio
async def test_timeout_diagnostic_names_the_timeout():
    with _agent_raises(httpx2.TimeoutException("timed out")):
        obs = await observe_runtime(AGENT, NAME, timeout=7.5)

    assert "timed out" in obs.physical_evidence.diagnostic
    assert "7.5" in obs.physical_evidence.diagnostic


@pytest.mark.asyncio
async def test_no_exception_escapes_the_client():
    """Pinned separately from the verdict: a raising observer forces the caller
    to invent a verdict, and the invented verdict is usually 'absent'."""
    with _agent_raises(httpx2.ConnectError("refused")):
        await observe_runtime(AGENT, NAME)  # must simply not raise


# === malformed payloads ===

@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"workload_name": NAME},
        {"presence": "MAYBE", "workload_name": NAME, "observed_at": "x"},
        {"workload_name": NAME, "presence": "ABSENT"},  # observed_at missing
        _payload("ABSENT") | {"presence": None},
        "not-a-dict",
        ["also", "not", "a", "dict"],
        None,
    ],
    ids=["empty", "name-only", "bad-enum", "no-timestamp", "null-presence",
         "string", "list", "null"],
)
@pytest.mark.asyncio
async def test_malformed_payload_is_indeterminate(payload):
    with _agent_returns(payload):
        obs = await observe_runtime(AGENT, NAME)

    assert obs.presence is PresenceState.INDETERMINATE
    assert obs.physical_evidence.diagnostic
    assert obs.workload_name == NAME  # the name we asked about, not one we parsed


@pytest.mark.asyncio
async def test_alive_without_identity_from_the_wire_is_indeterminate():
    """M3 holds across the wire: an Agent claiming ALIVE with no identity has
    reported something unusable, and unusable is INDETERMINATE."""
    with _agent_returns(_payload("ALIVE", instance_id=None)):
        obs = await observe_runtime(AGENT, NAME)

    assert obs.presence is PresenceState.INDETERMINATE
    assert obs.instance_id is None
    assert "not a legal observation" in obs.physical_evidence.diagnostic


@pytest.mark.asyncio
async def test_observation_about_a_different_workload_is_rejected():
    with _agent_returns(_payload("ALIVE", ID_A, workload_name="some-other-workload")):
        obs = await observe_runtime(AGENT, NAME)

    assert obs.presence is PresenceState.INDETERMINATE
    assert "different workload" in obs.physical_evidence.diagnostic


@pytest.mark.asyncio
async def test_unknown_extra_fields_do_not_break_parsing():
    """Forward compatibility: a newer Agent may add fields."""
    payload = _payload("ALIVE", ID_A) | {"future_field": {"nested": 1}}
    with _agent_returns(payload):
        obs = await observe_runtime(AGENT, NAME)

    assert obs.presence is PresenceState.ALIVE
    assert obs.instance_id == ID_A


# === mirrored DTO invariants (Router side) ===

def test_identity_is_dropped_when_not_alive():
    for presence in (PresenceState.ABSENT, PresenceState.INDETERMINATE):
        obs = RuntimeObservation(
            workload_name=NAME, presence=presence,
            instance_id=ID_A, observed_at="2026-09-04T12:00:00+00:00",
        )
        assert obs.instance_id is None


def test_demotion_preserves_an_existing_diagnostic():
    obs = RuntimeObservation(
        workload_name=NAME, presence=PresenceState.ALIVE, instance_id="  ",
        physical_evidence=PhysicalEvidence(diagnostic="agent was unsure"),
        observed_at="2026-09-04T12:00:00+00:00",
    )
    assert obs.presence is PresenceState.INDETERMINATE
    assert "agent was unsure" in obs.physical_evidence.diagnostic


def test_router_mirror_matches_the_agent_contract_shape():
    """The two deployables duplicate this contract on purpose; the field names
    and enum values must not drift apart."""
    assert set(RuntimeObservation.model_fields) == {
        "workload_name", "instance_id", "presence", "readiness",
        "physical_evidence", "observed_at",
    }
    assert set(PhysicalEvidence.model_fields) == {"facts", "diagnostic"}
    assert {s.value for s in PresenceState} == {"ALIVE", "ABSENT", "INDETERMINATE"}
    assert {s.value for s in ReadinessState} == {"READY", "NOT_READY", "INDETERMINATE"}


# === M5: the legacy alive-guard keeps its exact semantics ===

@pytest.mark.parametrize(
    "running,expected", [(True, True), (False, False), (None, None), ("yes", None)],
    ids=["running", "exited", "missing-key", "unexpected-value"],
)
@pytest.mark.asyncio
async def test_alive_guard_boolean_semantics_unchanged(running, expected):
    with patch(
        "Gepetto.EC.router.core._health.agent_get",
        AsyncMock(return_value={"name": NAME, "running": running}),
    ):
        assert await is_container_running(AGENT, NAME) is expected


@pytest.mark.asyncio
async def test_alive_guard_still_uses_the_boolean_endpoint():
    """M7: the compatibility path must NOT be rewired onto the new observer."""
    mock = AsyncMock(return_value={"name": NAME, "running": True})
    with patch("Gepetto.EC.router.core._health.agent_get", mock):
        await is_container_running(AGENT, NAME)

    assert mock.await_args[0][1] == f"/runtime/container/{NAME}/running"


@pytest.mark.parametrize(
    "exc", [httpx2.ConnectError("refused"), httpx2.TimeoutException("t"), RuntimeError("x")],
    ids=["connect", "timeout", "unforeseen"],
)
@pytest.mark.asyncio
async def test_alive_guard_still_returns_none_on_error(exc):
    with patch("Gepetto.EC.router.core._health.agent_get", AsyncMock(side_effect=exc)):
        assert await is_container_running(AGENT, NAME) is None
