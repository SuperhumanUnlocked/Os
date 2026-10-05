import ast
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx2
import pytest

from Gepetto.EC.router.core import _observation
from Gepetto.EC.router.core._health import is_container_running
from Gepetto.EC.router.core._observation import (
    OBSERVATION_PATH,
    HostFact,
    HostFacts,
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

ART_A = "sha256:" + "a" * 64

# Distinguishes "the agent did not send this key" from "the agent sent null".
# Agent 1.0.8 omits artifact_id entirely, and that omission is the thing the
# Router must tolerate, so it is the DEFAULT here: every pre-existing test in
# this module therefore keeps exercising the older wire shape.
_OMIT = object()


def _payload(presence, instance_id=None, readiness="INDETERMINATE",
             workload_name=NAME, diagnostic=None, facts=None,
             artifact_id=_OMIT):
    payload = {
        "workload_name": workload_name,
        "presence": presence,
        "instance_id": instance_id,
        "readiness": readiness,
        "physical_evidence": {"facts": facts or {}, "diagnostic": diagnostic},
        "observed_at": "2026-09-04T12:00:00+00:00",
    }
    if artifact_id is not _OMIT:
        payload["artifact_id"] = artifact_id
    return payload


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


# === artifact identity across agent versions ===

@pytest.mark.asyncio
async def test_agent_1_0_9_payload_carries_the_artifact_identity():
    with _agent_returns(_payload("ALIVE", ID_A, artifact_id=ART_A)):
        obs = await observe_runtime(AGENT, NAME)

    assert obs.presence is PresenceState.ALIVE
    assert obs.instance_id == ID_A
    assert obs.artifact_id == ART_A


@pytest.mark.asyncio
async def test_agent_1_0_8_payload_still_observes_alive():
    """The compatibility guarantee, stated as a test.

    An agent that predates the field omits it. That omission is a fact about the
    AGENT, not about the workload: demoting for it would turn every healthy
    runtime behind an older agent INDETERMINATE, and acting on a wrong "not
    alive" is how a working runtime gets torn down. Presence must be untouched
    and the identity simply absent.
    """
    with _agent_returns(_payload("ALIVE", ID_A)):
        obs = await observe_runtime(AGENT, NAME)

    assert obs.presence is PresenceState.ALIVE
    assert obs.instance_id == ID_A
    assert obs.artifact_id is None


_HOST_FACTS = {
    "driver_version": {"value": "580.95.05", "source": "nvidia-smi", "unavailable_reason": None},
    "kernel": {"value": None, "source": "uname -r", "unavailable_reason": "uname failed"},
}


@pytest.mark.asyncio
async def test_agent_1_0_12_payload_carries_the_host_facts():
    payload = _payload("ALIVE", ID_A, artifact_id=ART_A) | {"host_facts": _HOST_FACTS}
    with _agent_returns(payload):
        obs = await observe_runtime(AGENT, NAME)

    assert (obs.presence, obs.instance_id, obs.artifact_id) == (PresenceState.ALIVE, ID_A, ART_A)
    assert obs.host_facts.model_dump() == _HOST_FACTS


@pytest.mark.asyncio
async def test_agent_1_0_11_payload_without_host_facts_still_observes_alive():
    """An older agent omits host_facts; both read as unavailable and nothing
    about the workload verdict moves."""
    with _agent_returns(_payload("ALIVE", ID_A, artifact_id=ART_A)):
        obs = await observe_runtime(AGENT, NAME)

    assert (obs.presence, obs.instance_id, obs.artifact_id) == (PresenceState.ALIVE, ID_A, ART_A)
    for fact in (obs.host_facts.driver_version, obs.host_facts.kernel):
        assert (fact.value, fact.unavailable_reason) == (None, "no value was reported")


@pytest.mark.asyncio
async def test_a_host_fact_value_without_its_source_is_not_observed():
    payload = _payload("ABSENT") | {"host_facts": {"kernel": {"value": "6.11"}}}
    with _agent_returns(payload):
        obs = await observe_runtime(AGENT, NAME)

    assert obs.presence is PresenceState.ABSENT
    assert obs.host_facts.kernel.value is None
    assert obs.host_facts.kernel.unavailable_reason == (
        "a value without its source is not an observation"
    )


@pytest.mark.asyncio
async def test_agent_sending_a_blank_artifact_identity_is_indeterminate():
    """Omitting the field is an older agent; sending it empty is a claim the
    agent cannot support, and that is not a legal observation."""
    with _agent_returns(_payload("ALIVE", ID_A, artifact_id="   ")):
        obs = await observe_runtime(AGENT, NAME)

    assert obs.presence is PresenceState.INDETERMINATE
    assert obs.artifact_id is None
    assert "artifact identity" in obs.physical_evidence.diagnostic


@pytest.mark.asyncio
async def test_agent_sending_a_null_artifact_identity_is_indeterminate():
    with _agent_returns(_payload("ALIVE", ID_A, artifact_id=None)):
        obs = await observe_runtime(AGENT, NAME)

    assert obs.presence is PresenceState.INDETERMINATE


@pytest.mark.asyncio
async def test_artifact_identity_is_dropped_when_not_alive_across_the_wire():
    with _agent_returns(_payload("ABSENT", artifact_id=ART_A)):
        obs = await observe_runtime(AGENT, NAME)

    assert obs.presence is PresenceState.ABSENT
    assert obs.artifact_id is None


@pytest.mark.asyncio
async def test_a_rebuild_is_visible_across_two_observations():
    with _agent_returns(_payload("ALIVE", ID_A, artifact_id=ART_A)):
        before = await observe_runtime(AGENT, NAME)
    with _agent_returns(_payload("ALIVE", ID_A, artifact_id="sha256:" + "b" * 64)):
        after = await observe_runtime(AGENT, NAME)

    assert before.instance_id == after.instance_id
    assert before.artifact_id != after.artifact_id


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
        "workload_name", "instance_id", "artifact_id", "presence", "readiness",
        "physical_evidence", "host_facts", "observed_at",
    }
    assert set(PhysicalEvidence.model_fields) == {"facts", "diagnostic"}
    assert set(HostFacts.model_fields) == {"driver_version", "kernel"}
    assert set(HostFact.model_fields) == {"value", "source", "unavailable_reason"}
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


# ===========================================================================
# The mirrored contract, compared rather than described
# ===========================================================================

def _type_name(annotation) -> str:
    """A comparable spelling of a field type across two deployables.

    The two sides declare their OWN `PresenceState`, `ReadinessState` and
    `PhysicalEvidence`, so the annotations are different objects by
    construction and identity would always differ. What must agree is the
    shape: the same names in the same optionality.
    """
    return (
        getattr(annotation, "__name__", None)
        or str(annotation).replace(
            "Gepetto.EC.device_agents.app.core.models.", ""
        ).replace("Gepetto.EC.router.core._observation.", "")
    )


def test_the_router_mirror_is_field_for_field_the_agent_contract():
    """The Router MIRRORS `RuntimeObservation` rather than importing it: the
    two are separate deployables and the Router must not depend on the Agent
    package. That is a deliberate duplication, and until now each side was
    pinned only against its own literal — so both could have been edited to
    agree with their own test and disagree with each other.

    This compares the two directly. It is the only test that fails when the
    contract drifts rather than when one side's pin is forgotten.
    """
    from Gepetto.EC.device_agents.app.core import models as agent

    agent_fields = agent.RuntimeObservation.model_fields
    router_fields = RuntimeObservation.model_fields

    missing = set(agent_fields) - set(router_fields)
    extra = set(router_fields) - set(agent_fields)
    assert not missing and not extra, (
        "RuntimeObservation drifted between the Agent and the Router mirror: "
        f"missing from the Router {sorted(missing)}, "
        f"absent from the Agent {sorted(extra)}"
    )

    for name in agent_fields:
        expected = _type_name(agent_fields[name].annotation)
        actual = _type_name(router_fields[name].annotation)
        assert expected == actual, (
            f"RuntimeObservation.{name} drifted: the Agent declares "
            f"{expected!r}, the Router mirror declares {actual!r}"
        )

    agent_evidence = set(agent.PhysicalEvidence.model_fields)
    router_evidence = set(PhysicalEvidence.model_fields)
    assert agent_evidence == router_evidence, (
        "PhysicalEvidence drifted: Agent "
        f"{sorted(agent_evidence)} vs Router {sorted(router_evidence)}"
    )

    for mirror in (HostFacts, HostFact):
        agent_model = getattr(agent, mirror.__name__)
        assert {
            name: _type_name(field.annotation)
            for name, field in agent_model.model_fields.items()
        } == {
            name: _type_name(field.annotation)
            for name, field in mirror.model_fields.items()
        }, f"{mirror.__name__} drifted between the Agent and the Router mirror"


@pytest.mark.parametrize("enum_name", ["PresenceState", "ReadinessState"])
def test_the_two_sides_speak_the_same_vocabulary(enum_name):
    """Enum VALUES travel on the wire, so a rename on one side is a protocol
    break even though both sides still compile."""
    from Gepetto.EC.device_agents.app.core import models as agent
    from Gepetto.EC.router.core import _observation as router

    agent_values = {m.value for m in getattr(agent, enum_name)}
    router_values = {m.value for m in getattr(router, enum_name)}
    assert agent_values == router_values, (
        f"{enum_name} vocabulary drifted: the Agent emits "
        f"{sorted(agent_values)}, the Router accepts {sorted(router_values)}"
    )


# ===========================================================================
# The legacy boolean observer stays confined
# ===========================================================================

_ROUTER_ROOT = Path(_observation.__file__).resolve().parents[1]
_CORE = _ROUTER_ROOT / "core"
_LEGACY_PATH_FRAGMENT = "/runtime/container/"


def _addresses_legacy_endpoint(path: Path) -> bool:
    """True when the module BUILDS the legacy path, not merely mentions it.

    Comments never reach the AST and docstrings are skipped, so a module that
    names the endpoint to explain what it is NOT stays clean while one that
    formats a request to it does not.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings = {
        node.body[0].value
        for node in ast.walk(tree)
        if isinstance(node, (ast.Module, ast.ClassDef,
                             ast.FunctionDef, ast.AsyncFunctionDef))
        and node.body
        and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
        and isinstance(node.body[0].value.value, str)
    }
    return any(
        isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and _LEGACY_PATH_FRAGMENT in node.value
        and node not in docstrings
        for node in ast.walk(tree)
    )


def _product_modules():
    """Every Router product module — the tree minus its own test package."""
    return [
        path for path in _ROUTER_ROOT.rglob("*.py")
        if "tests" not in path.parts and "__pycache__" not in path.parts
    ]


class TestLegacyBooleanObserverIsConfined:
    """`is_container_running` is kept, not removed: `health_poll`'s alive-guard
    is a real contract and the Agent endpoint behind it stays.

    What must not happen is a SECOND caller. The probe answers True/False/None
    with no incarnation identity, so it cannot tell a container from its
    replacement — which is exactly why it is not a legal BL-143 reconciliation
    observer, and why anything that needs to know what is running must use
    `_observation.observe_runtime` instead. Its own docstring says so; these
    tests are what make that sentence enforceable.
    """

    def _references(self, path: Path, symbol: str) -> bool:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and node.id == symbol:
                return True
            if isinstance(node, ast.Attribute) and node.attr == symbol:
                return True
            if isinstance(node, ast.alias) and node.name == symbol:
                return True
        return False

    def test_only_health_declares_or_uses_the_boolean_probe(self):
        offenders = sorted(
            str(path.relative_to(_ROUTER_ROOT))
            for path in _product_modules()
            if path.name != "_health.py"
            and self._references(path, "is_container_running")
        )
        assert offenders == [], (
            "the legacy boolean observer gained a caller outside _health.py: "
            f"{offenders}. It carries no incarnation identity; use "
            "_observation.observe_runtime instead."
        )

    def test_health_poll_is_its_only_caller(self):
        source = (_CORE / "_health.py").read_text(encoding="utf-8")
        callers = sorted(
            node.name
            for node in ast.walk(ast.parse(source))
            if isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef))
            and any(
                isinstance(call, ast.Call)
                and getattr(call.func, "id", None) == "is_container_running"
                for call in ast.walk(node)
            )
        )
        assert callers == ["health_poll"], (
            f"the alive-guard gained callers inside _health.py: {callers}"
        )

    def test_no_other_core_module_addresses_the_boolean_endpoint(self):
        offenders = sorted(
            path.name for path in _CORE.glob("*.py")
            if path.name != "_health.py" and _addresses_legacy_endpoint(path)
        )
        assert offenders == [], (
            f"{offenders} address {_LEGACY_PATH_FRAGMENT!r} in code; the "
            "boolean endpoint has one client and it is the alive-guard."
        )

    def test_the_probe_is_still_there(self):
        """Confined, not deleted — the non-vacuity half.

        Also proves the detector above is not blind: it must find the ONE real
        client. `_observation.py` names the same path in a comment, to say that
        the boolean endpoint is explicitly not the reconciliation observer —
        prose the confinement wants to keep, so the check reads string literals
        in code rather than raw file text.
        """
        assert callable(is_container_running)
        assert _addresses_legacy_endpoint(_CORE / "_health.py")


# ===========================================================================
# F134-05 / AC13 — omission-vs-blank survives at every construction site
# ===========================================================================

def _observation_construction_sites():
    """Every production site that BUILDS a `RuntimeObservation`, by function.

    Two shapes count, and the difference between them is the whole point:
    `RuntimeObservation(...)` states each field, so pydantic records every
    field named as "set"; `RuntimeObservation.model_validate(payload)` records
    only the keys the payload actually carried. Only the second can tell an
    agent that never mentioned `artifact_id` from one that mentioned it as
    nothing.
    """
    sites = {}
    for path in _product_modules():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for call in ast.walk(node):
                if not isinstance(call, ast.Call):
                    continue
                func = call.func
                if isinstance(func, ast.Name) and func.id == "RuntimeObservation":
                    sites[node.name] = (
                        "kwargs",
                        sorted(kw.arg for kw in call.keywords if kw.arg),
                    )
                elif (
                    isinstance(func, ast.Attribute)
                    and func.attr == "model_validate"
                    and getattr(func.value, "id", None) == "RuntimeObservation"
                ):
                    sites[node.name] = ("model_validate", [])
    return sites


def test_the_two_construction_sites_keep_omission_distinguishable():
    """F134-05 / AC13: the structural guard for omission-vs-blank.

    `_enforce_identity_invariant` demotes an ALIVE observation whose
    `artifact_id` was SENT but blank, and leaves one that never mentioned the
    field alone. `model_fields_set` is the only thing that separates those two
    cases, and it survives exactly one way into the model: validation of the
    raw payload. Rebuild the same observation field by field — from
    `model_dump()`, from a helper that copies each attribute across, from a
    hand-written constructor call — and `artifact_id` becomes "set" whether or
    not the agent ever sent it. Every healthy runtime behind an agent older
    than 1.0.9 then demotes to INDETERMINATE, which is precisely the
    wrong-"absent" tear-down this contract exists to prevent.

    The Router has two production construction sites and this pins both:

    - `observe_runtime` is the one that meets the wire, and it must validate
      the payload rather than restate it.
    - `indeterminate` is the Router's own verdict, built from nothing the
      agent said; it must not name `artifact_id` at all, because naming it —
      even as None — would mark it set on an observation the Router itself
      authored.

    A third site, or either of these changing shape, fails here.
    """
    assert _observation_construction_sites() == {
        "observe_runtime": ("model_validate", []),
        "indeterminate": (
            "kwargs",
            [
                "observed_at",
                "physical_evidence",
                "presence",
                "readiness",
                "workload_name",
            ],
        ),
    }, (
        "a RuntimeObservation construction site changed shape. The payload "
        "site must stay `model_validate` and the Router's own verdict must "
        "keep its exact field list: anything else marks `artifact_id` as set "
        "and collapses omitted into blank."
    )


def test_field_by_field_reconstruction_really_does_lose_the_distinction():
    """The non-vacuity half: proof that the guard above forbids something
    real, not a style preference.

    Same observation, twice — once as validation records it, once rebuilt from
    its own fields. The rebuild is ALIVE turning INDETERMINATE for no reason
    but the shape of the construction call.
    """
    validated = RuntimeObservation.model_validate(_payload("ALIVE", ID_A))
    assert validated.presence is PresenceState.ALIVE
    assert "artifact_id" not in validated.model_fields_set

    blank = RuntimeObservation.model_validate(
        _payload("ALIVE", ID_A, artifact_id="")
    )
    assert blank.presence is PresenceState.INDETERMINATE
    assert "artifact_id" in blank.model_fields_set

    rebuilt = RuntimeObservation(**validated.model_dump())
    assert "artifact_id" in rebuilt.model_fields_set
    assert rebuilt.presence is PresenceState.INDETERMINATE, (
        "field-by-field reconstruction was expected to demote a healthy "
        "1.0.8 observation; if it no longer does, the invariant changed and "
        "the structural guard above is protecting the wrong thing"
    )
