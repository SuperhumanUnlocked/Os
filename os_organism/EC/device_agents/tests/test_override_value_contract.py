"""F139-08: a malformed override is a validation failure, never a crash.

Measured on deployed Agent 1.0.5: `null`, `""` and `"0.8"` reached the numeric
range comparison and raised `TypeError`, which surfaced to the caller as HTTP 500
`Internal agent error`. The override *key* contract already failed by name
(UNSUPPORTED_OVERRIDE); the override *value* contract did not.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from os_organism.EC.device_agents.app.core.models import ResolveRequest
from os_organism.EC.device_agents.app.core.resolver import resolve


@pytest.fixture(autouse=True)
def _generated_specs(tmp_path_factory, monkeypatch):
    """Specs are generated since BL-050 AP-4; there are none in the tree to read."""
    from ._release_fixture import bind_generated_specs

    return bind_generated_specs(tmp_path_factory, monkeypatch)

PROFILE = "vllm-nemotron-nano30b"

# Every shape a client can put on the wire that is not a usable number.
MALFORMED = [
    pytest.param(None, id="null"),
    pytest.param("", id="empty-string"),
    pytest.param("0.8", id="numeric-looking-string"),
    pytest.param("abc", id="non-numeric-string"),
    pytest.param(True, id="bool-true"),
    pytest.param(False, id="bool-false"),
    pytest.param(float("nan"), id="nan"),
    pytest.param(float("inf"), id="inf"),
    pytest.param([0.8], id="list"),
    pytest.param({"value": 0.8}, id="object"),
]

# NaN/inf are excluded from the endpoint cases on purpose: strict JSON cannot
# carry them (the client encodes with allow_nan=False), so they are unreachable
# over the wire. They stay in the resolver cases because a lenient parser or an
# in-process caller can still produce them, and every comparison against NaN is
# False -- it would pass both the minimum abort and the maximum clamp untouched.
MALFORMED_JSON_WIRE = [
    case for case in MALFORMED
    if not (isinstance(case.values[0], float) and case.values[0] != case.values[0]
            or case.values[0] == float("inf"))
]


@pytest.fixture(autouse=True)
def _no_docker():
    with patch(
        "os_organism.EC.device_agents.app.core.resolver.DockerInspector.image_identity",
        return_value=None,
    ):
        yield


def _resolve(value):
    return resolve(ResolveRequest(profile_id=PROFILE, overrides={"kv_cache_budget": value}))


class TestMalformedOverrideIsNamed:

    @pytest.mark.parametrize("value", MALFORMED)
    def test_rejected_as_named_semantic_failure(self, value):
        """The defect was an escaping TypeError; a returned verdict proves both
        that nothing escapes and that the failure is named."""
        result = _resolve(value)

        assert result.validated is False
        assert result.effective_launch is None
        assert [(e.code, e.field) for e in result.errors] == [
            ("INVALID_NUMERIC_VALUE", "kv_cache_budget"),
        ]

    @pytest.mark.tier_b
    def test_message_does_not_echo_the_submitted_value(self):
        secret = "synthetic-secret-value"
        result = _resolve(secret)

        rendered = " ".join(e.message for e in result.errors)
        assert secret not in rendered
        assert "str" in rendered  # the type is diagnostic; the value is not

    @pytest.mark.parametrize("value", MALFORMED_JSON_WIRE)
    def test_endpoint_answers_200_with_a_verdict_not_500(self, value):
        """The wire symptom: HTTP 500 `Internal agent error`."""
        from os_organism.EC.device_agents.app.main import app

        with TestClient(app, raise_server_exceptions=False) as client:
            response = client.post(
                "/resolve",
                json={"profile_id": PROFILE, "overrides": {"kv_cache_budget": value}},
            )

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["validated"] is False
        assert body["errors"][0]["code"] == "INVALID_NUMERIC_VALUE"
        assert body["errors"][0]["field"] == "kv_cache_budget"


@pytest.mark.parametrize(
    ("profile_id", "crash", "status"),
    [
        pytest.param("no-such-profile", None, 404, id="unknown-profile"),
        pytest.param(PROFILE, RuntimeError("boom"), 500, id="resolver-crash"),
    ],
)
def test_endpoint_reserves_200_for_a_performed_validation(profile_id, crash, status):
    """A 200 tells the Router a verdict exists; an unknown profile or an agent
    crash has none, so it must not reach the caller as a non-validated 200."""
    from os_organism.EC.device_agents.app.main import app

    with patch(
        "os_organism.EC.device_agents.app.api.resolve.resolve",
        side_effect=crash or resolve,
    ), TestClient(app, raise_server_exceptions=False) as client:
        response = client.post(
            "/resolve", json={"profile_id": profile_id, "overrides": {}},
        )

    assert response.status_code == status, response.text


# The Spec is generated from the Registry, so its ceiling and default are
# Registry facts, not literals a test may restate: reading them back is what
# keeps this file about the OVERRIDE contract rather than about one profile's
# tuning.
def _spec_max() -> float:
    from os_organism.EC.device_agents.app.core.spec_loader import load_spec

    constraint = load_spec(PROFILE)["constraints"]["kv_cache_budget"]
    return float(constraint["base_range"]["max"])


def _spec_default() -> float:
    from os_organism.EC.device_agents.app.core.spec_loader import load_spec

    return float(load_spec(PROFILE)["defaults"]["kv_cache_budget"])


class TestValidValuesAreUnchanged:
    """Requirement 5: existing min/max/clamp/warning semantics untouched."""

    def test_float_within_range_passes_through(self):
        result = _resolve(0.7)

        assert result.validated is True
        assert result.effective_launch.preview.effective["kv_cache_budget"] == 0.7
        assert [w.code for w in result.warnings] == []

    def test_int_is_a_valid_budget_and_still_clamps(self):
        """int is numeric; 1 is above the spec ceiling, so it clamps to it."""
        ceiling = _spec_max()
        result = _resolve(1)

        assert result.validated is True
        assert result.effective_launch.preview.effective["kv_cache_budget"] == ceiling
        clamped = next(w for w in result.warnings if w.code == "CLAMPED")
        assert clamped.field == "kv_cache_budget"

    def test_below_min_still_aborts_by_its_own_name(self):
        """BELOW_MIN must not be swallowed by the new type check."""
        result = _resolve(0.1)

        assert result.validated is False
        assert [(e.code, e.field) for e in result.errors] == [
            ("BELOW_MIN", "kv_cache_budget"),
        ]

    def test_no_override_is_still_the_spec_default(self):
        result = resolve(ResolveRequest(profile_id=PROFILE, overrides={}))

        assert result.validated is True
        assert (
            result.effective_launch.preview.effective["kv_cache_budget"]
            == _spec_default()
        )
