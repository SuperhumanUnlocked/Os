"""Contract tests pinning the public shape of S2 UI DTOs. Drift in field
presence, type stability, sub-DTO composition, or json_schema_extra examples
fails the test rather than silently breaking the UI contract.

Tests marked `tier_b` protect shape/format only; T1/T2 plans deselect them, so they
run only at T3 or in a manual run.
"""

from typing import Optional, get_type_hints

import pytest
from pydantic import ValidationError

from os_organism.EC.router.core.deploy_state import DeployReason, DeployState
from os_organism.EC.router.dtos.ui import (
    ActiveProfileDTO,
    ClientRuntimeStatusDTO,
    DeployReasonDTO,
    RuntimeProfileDTO,
    RuntimeStatusUiDTO,
)

pytestmark = [
    pytest.mark.tier_b,
    pytest.mark.os_organism_proof("cross.ui_dto_discipline.wiring.router"),
    pytest.mark.os_organism_proof("cross.ui_endpoint_dto_discipline.wiring.router"),
]

# Helpers

def _examples(dto_cls) -> list[dict]:
    schema_extra = dto_cls.model_config.get("json_schema_extra", {})
    return schema_extra.get("examples", [])


# ActiveProfileDTO

class TestActiveProfileDTO:
    """Sub-DTO carried inside ClientRuntimeStatusDTO.active_profiles."""

    @pytest.mark.parametrize(
        ("dto_cls", "expected", "count"),
        [
            (
                ActiveProfileDTO,
                {
                    "profile_id",
                    "runtime_status",
                    "runtime_status_since",
                },
                3,
            ),
            (
                RuntimeProfileDTO,
                {
                    "profile_id",
                    "client_id",
                    "runtime",
                    "model_id",
                    "model_display_name",
                    # BL-152 AP-7 (F152-21): which runtime build this profile is on.
                    "container_image",
                    "runtime_version",
                    # BL-157 AP-4-pre: the release, derived by EC from container_image.
                    "runtime_release",
                    "worker_capable",
                    "kv_cache_budget_ui_max",
                    "runtime_status",
                    "runtime_status_since",
                    # BL-152 AP-4 deploy axis.
                    "deploy_state",
                    "deploy_reason",
                },
                14,
            ),
            (DeployReasonDTO, {"code", "source_code", "field"}, 3),
            (
                ClientRuntimeStatusDTO,
                {
                    "client_id",
                    "display_name",
                    "active_profiles",
                },
                3,
            ),
            (
                RuntimeStatusUiDTO,
                # Lifecycle axis (BL-051) + control axis (BL-143 AP-3, extended
                # by AP-X with `control_diagnostic`). Fifteen names.
                {
                    "state",
                    "active_profile_id",
                    "active_runtime",
                    "since",
                    "last_error",
                    "activity",
                    "health_checks",
                    "warnings",
                    "control_state",
                    "readiness",
                    "instance_id",
                    "can_start",
                    "can_stop",
                    "can_refresh",
                    "control_diagnostic",
                },
                15,
            ),
        ],
        ids=[
            "input_fields_match_contract",
            "runtime_profile_input_fields_match_contract",
            "reason_input_fields_match_contract",
            "client_runtime_status_input_fields_match_contract",
            "runtime_status_ui_input_fields_match_contract",
        ],
    )
    def test_input_fields_match_contract(self, dto_cls, expected, count):
        assert set(dto_cls.model_fields.keys()) == expected
        assert len(expected) == count

    def test_runtime_status_accepts_canonical_uppercase_values(self):
        for value in ("OFF", "LOADING", "RUNNING", "ERROR"):
            dto = ActiveProfileDTO(
                profile_id="p",
                runtime_status=value,
                runtime_status_since="2026-05-03T12:00:00+00:00",
            )
            assert dto.runtime_status == value

    @pytest.mark.parametrize(
        "value",
        ["running", "STARTING"],
        ids=["runtime_status_rejects_lowercase", "runtime_status_rejects_unknown_state"],
    )
    def test_runtime_status_rejects_lowercase(self, value):
        """Migration 007 canonicalised states uppercase — lowercase must fail,
        and so must a state outside the canonical set."""
        with pytest.raises(ValidationError):
            ActiveProfileDTO(
                profile_id="p",
                runtime_status=value,
                runtime_status_since="2026-05-03T12:00:00+00:00",
            )

    @pytest.mark.parametrize(
        ("dto_cls", "min_examples"),
        [
            (ActiveProfileDTO, 1),
            (RuntimeProfileDTO, 1),
            (DeployReasonDTO, 1),
            (ClientRuntimeStatusDTO, 2),  # explicit: empty + populated
            (RuntimeStatusUiDTO, 1),
        ],
        ids=[
            "examples_round_trip",
            "runtime_profile_examples_round_trip",
            "reason_examples_round_trip",
            "client_runtime_status_examples_round_trip",
            "runtime_status_ui_examples_round_trip",
        ],
    )
    def test_examples_round_trip(self, dto_cls, min_examples):
        examples = _examples(dto_cls)
        assert len(examples) >= min_examples
        for example in examples:
            dto = dto_cls(**example)
            assert dto.model_dump() == example


# RuntimeProfileDTO

class TestRuntimeProfileDTO:
    """Per-profile UI projection."""

    @pytest.mark.parametrize(
        ("dto_cls", "expected"),
        [
            (RuntimeProfileDTO, {"worker_capable": bool}),
            # A bare `str` here would let any spelling reach the UI, and the
            # UI keys the operator's next action on these values.
            (
                RuntimeProfileDTO,
                {
                    "deploy_state": Optional[DeployState],
                    "deploy_reason": Optional[DeployReasonDTO],
                },
            ),
            # State stays `str` (not Literal[...]) — see runtime.py docstring.
            (RuntimeStatusUiDTO, {"state": str}),
            (
                RuntimeStatusUiDTO,
                {"can_start": bool, "can_stop": bool, "can_refresh": bool},
            ),
            # Same reasoning as `state`: the vocabularies are documented on
            # the field descriptions; pinning them as enums here would tighten
            # the contract the UI consumes.
            (RuntimeStatusUiDTO, {"control_state": str, "readiness": str}),
        ],
        ids=[
            "worker_capable_is_bool",
            "the_state_is_the_closed_enum_not_a_string",
            "state_is_plain_str",
            "can_flags_are_strictly_bool",
            "control_state_and_readiness_are_plain_str",
        ],
    )
    def test_worker_capable_is_bool(self, dto_cls, expected):
        hints = get_type_hints(dto_cls)
        for name, hint in expected.items():
            assert hints[name] == hint, f"{name} should be {hint}"

    def test_runtime_status_uses_uppercase_literal(self):
        """Per-profile status uses the canonical uppercase set."""
        with pytest.raises(ValidationError):
            self._build(runtime_status="running")
        dto = self._build(runtime_status="RUNNING")
        assert dto.runtime_status == "RUNNING"

    def test_examples_cover_running_and_off(self):
        """The two examples should illustrate at least one RUNNING and one OFF
        state so consumers see both ends of the lifecycle in the schema."""
        statuses = {ex["runtime_status"] for ex in _examples(RuntimeProfileDTO)}
        assert "RUNNING" in statuses
        assert "OFF" in statuses

    # --- BL-152 AP-7: the never-completed row (F152-22) --------------------

    def test_null_ceiling_is_not_coalesced_to_zero(self):
        """`0.0` is a real ceiling — "no KV budget permitted". Substituting it
        for an absent one would put an Assessment ruling nobody made on the
        wire, which is the one thing this DTO must never do. The column is
        nullable and `add-instance` cannot set it, so `null` is accepted."""
        dto = self._build(kv_cache_budget_ui_max=None)
        assert dto.kv_cache_budget_ui_max is None
        assert dto.model_dump()["kv_cache_budget_ui_max"] is None

    def test_a_ceiling_that_is_present_is_still_a_float(self):
        """Nullable is not untyped: a non-numeric ceiling is still refused."""
        with pytest.raises(ValidationError):
            self._build(kv_cache_budget_ui_max="0.85 or so")

    def test_examples_include_a_never_completed_row(self):
        """Non-vacuity for the case above: the schema itself carries the shape
        that used to break the listing, so a reader sees it without having to
        find this suite."""
        nulls = [
            ex for ex in _examples(RuntimeProfileDTO)
            if ex["kv_cache_budget_ui_max"] is None
        ]
        assert len(nulls) == 1
        assert nulls[0]["deploy_state"] == DeployState.NOT_GENERATABLE.value
        assert nulls[0]["deploy_reason"]["source_code"] == "REQUIRED_FIELD_NULL"
        assert nulls[0]["deploy_reason"]["field"]

    # --- BL-152 AP-7: which runtime build (F152-21) ------------------------

    def test_runtime_build_fields_are_nullable_strings(self):
        """Both columns are nullable in the Registry, and a staged row carries
        neither. `null` means the column is empty, which is what the operator
        needs to see."""
        dto = self._build(container_image=None, runtime_version=None)
        assert dto.container_image is None
        assert dto.runtime_version is None

    def test_runtime_build_fields_are_carried_verbatim(self):
        """Raw Registry values. The DTO does not split an image into name and
        tag, and does not derive one field from the other — the operator's
        question is which build, and only the row can answer it."""
        dto = self._build(
            container_image="nvcr.io/nvidia/vllm:26.07-py3",
            runtime_version="0.11.0",
        )
        assert dto.container_image == "nvcr.io/nvidia/vllm:26.07-py3"
        assert dto.runtime_version == "0.11.0"

    def test_runtime_version_is_independent_of_container_image(self):
        """Either can be present without the other: `runtime_version` is Spec
        metadata a row may never have had, and an image is a launch input."""
        assert self._build(runtime_version=None).container_image is not None
        assert self._build(container_image=None).runtime_version is not None

    # ----- helpers -----

    def _build(self, **overrides):
        defaults = dict(
            profile_id="p",
            client_id="internal_2",
            runtime="vllm",
            model_id="qwen3-8b",
            model_display_name="Qwen3 8B",
            container_image="nvcr.io/nvidia/vllm:26.07-py3",
            runtime_version="0.11.0",
            runtime_release="vLLM 26.07-py3",
            worker_capable=True,
            kv_cache_budget_ui_max=0.85,
            runtime_status="RUNNING",
            runtime_status_since="2026-05-03T12:14:08+00:00",
            deploy_state=DeployState.DEPLOYED,
            deploy_reason=DeployReasonDTO(code=DeployReason.REVISION_MATCHES),
        )
        defaults.update(overrides)
        return RuntimeProfileDTO(**defaults)


# DeployReasonDTO + the deploy axis on RuntimeProfileDTO

class TestDeployAxis:
    """BL-152 AP-4. Closed on the wire, and required of every producer."""

    def test_an_unknown_state_is_refused(self):
        with pytest.raises(ValidationError):
            TestRuntimeProfileDTO()._build(deploy_state="PROBABLY_FINE")

    def test_an_unknown_reason_code_is_refused(self):
        with pytest.raises(ValidationError):
            DeployReasonDTO(code="SEEMS_OK")

    def test_the_reason_refuses_an_unknown_key(self):
        """`extra="forbid"`: a field the UI would silently ignore is a
        contract change nobody would notice."""
        with pytest.raises(ValidationError):
            DeployReasonDTO(
                code=DeployReason.REVISION_MATCHES, explanation="because",
            )

    def test_both_deploy_fields_are_required_of_the_producer(self):
        """No defaults, for the reason the control axis has none: a producer
        that forgot to derive must fail here, not reach the UI as a plausible
        `DEPLOYED`."""
        complete = dict(
            profile_id="p",
            client_id="internal_2",
            runtime="vllm",
            model_id="qwen3-8b",
            model_display_name="Qwen3 8B",
            container_image="nvcr.io/nvidia/vllm:26.07-py3",
            runtime_version="0.11.0",
            runtime_release="vLLM 26.07-py3",
            worker_capable=True,
            kv_cache_budget_ui_max=0.85,
            runtime_status="RUNNING",
            runtime_status_since="2026-05-03T12:14:08+00:00",
            deploy_state=DeployState.DEPLOYED,
            deploy_reason=DeployReasonDTO(code=DeployReason.REVISION_MATCHES),
        )
        RuntimeProfileDTO(**complete)
        for missing in ("deploy_state", "deploy_reason"):
            payload = dict(complete)
            payload.pop(missing)
            with pytest.raises(ValidationError) as raised:
                RuntimeProfileDTO(**payload)
            assert [
                (error["loc"], error["type"]) for error in raised.value.errors()
            ] == [((missing,), "missing")]

    def test_null_is_accepted_for_a_row_with_no_deploy_axis(self):
        dto = TestRuntimeProfileDTO()._build(
            deploy_state=None, deploy_reason=None,
        )
        assert dto.deploy_state is None
        assert dto.deploy_reason is None

    def test_the_examples_show_both_a_deployed_and_a_refusing_row(self):
        """The schema examples are the shape contract the UI reads, so they
        have to cover the case the UI has to render an action for."""
        states = {ex["deploy_state"] for ex in _examples(RuntimeProfileDTO)}
        assert DeployState.DEPLOYED.value in states
        assert DeployState.NOT_GENERATABLE.value in states
        naming = [
            ex["deploy_reason"] for ex in _examples(RuntimeProfileDTO)
            if ex["deploy_state"] == DeployState.NOT_GENERATABLE.value
        ]
        assert naming and naming[0]["field"]


# ClientRuntimeStatusDTO

class TestClientRuntimeStatusDTO:
    """Per-client read-only view."""

    def test_no_governance_fields_on_dto(self):
        """DTO carries no governance fields."""
        forbidden = {
            "worker_authorized",
            "can_start_runtime",
            "grants",
            "governance_authorized",
            "approve_client_ids",
        }
        assert ClientRuntimeStatusDTO.model_fields.keys().isdisjoint(forbidden)

    @pytest.mark.parametrize(
        ("dto_cls", "fields", "member"),
        [
            (ClientRuntimeStatusDTO, ("display_name",), None),
            (RuntimeStatusUiDTO, ("instance_id",), None),
            (
                RuntimeStatusUiDTO,
                ("active_profile_id", "active_runtime", "last_error", "activity"),
                None,
            ),
            (RuntimeStatusUiDTO, ("health_checks",), None),
            (RuntimeStatusUiDTO, ("control_diagnostic",), str),
        ],
        ids=[
            "display_name_is_optional",
            "instance_id_is_optional",
            "optional_string_fields",
            "health_checks_is_optional_dict",
            "control_diagnostic_is_optional_str",
        ],
    )
    def test_display_name_is_optional(self, dto_cls, fields, member):
        hints = get_type_hints(dto_cls)
        for field in fields:
            assert type(None) in hints[field].__args__, f"{field} should accept None"
            if member is not None:
                assert member in hints[field].__args__

    def test_constructs_with_empty_active_profiles(self):
        dto = ClientRuntimeStatusDTO(
            client_id="internal_2",
            display_name="Spark",
            active_profiles=[],
        )
        assert dto.active_profiles == []

    def test_active_profiles_compose_active_profile_dto(self):
        dto = ClientRuntimeStatusDTO(
            client_id="internal_2",
            display_name="Spark",
            active_profiles=[
                {
                    "profile_id": "p1",
                    "runtime_status": "RUNNING",
                    "runtime_status_since": "2026-05-03T12:00:00+00:00",
                }
            ],
        )
        assert isinstance(dto.active_profiles[0], ActiveProfileDTO)
        assert dto.active_profiles[0].profile_id == "p1"

    def test_supports_multiple_active_profiles(self):
        """Backend has no single-active enforcement."""
        dto = ClientRuntimeStatusDTO(
            client_id="internal_2",
            display_name="Spark",
            active_profiles=[
                {
                    "profile_id": "p1",
                    "runtime_status": "RUNNING",
                    "runtime_status_since": "2026-05-03T12:00:00+00:00",
                },
                {
                    "profile_id": "p2",
                    "runtime_status": "LOADING",
                    "runtime_status_since": "2026-05-03T12:05:00+00:00",
                },
            ],
        )
        assert len(dto.active_profiles) == 2

    def test_examples_cover_empty_and_populated(self):
        examples = _examples(ClientRuntimeStatusDTO)
        sizes = {len(ex["active_profiles"]) for ex in examples}
        assert 0 in sizes, "Expected at least one example with empty active_profiles"
        assert any(s > 0 for s in sizes), "Expected at least one populated example"


# RuntimeStatusUiDTO

class TestRuntimeStatusUiDTO:
    """Response model for /router/api/heavy/status."""

    CONTROL_FIELDS = {
        "control_state",
        "readiness",
        "instance_id",
        "can_start",
        "can_stop",
        "can_refresh",
        "control_diagnostic",
    }

    def test_control_axis_is_required_with_no_defaults(self):
        """A control fact the producer forgot must fail loudly, not default.

        BL-143 AP-3: these six are the backend truth the UI renders instead of
        deriving. A default here would let a stale or missing value reach the
        operator looking exactly like a real one.
        """
        for name in self.CONTROL_FIELDS:
            assert RuntimeStatusUiDTO.model_fields[name].is_required(), (
                f"{name} must be required"
            )

    def test_control_axis_omission_is_a_validation_error(self):
        """Constructing without the control axis must raise, not silently pass."""
        with pytest.raises(ValidationError):
            RuntimeStatusUiDTO(
                state="STOPPED",
                active_profile_id=None,
                active_runtime=None,
                since="2026-05-03T09:00:00+00:00",
                last_error=None,
                activity=None,
                health_checks=None,
                warnings=[],
            )

    def test_warnings_default_is_constructible_as_list(self):
        dto = RuntimeStatusUiDTO(
            state="STOPPED",
            active_profile_id=None,
            active_runtime=None,
            since="2026-05-03T09:00:00+00:00",
            last_error=None,
            activity=None,
            health_checks=None,
            warnings=[],
            control_state="CONTROLLED",
            readiness="NOT_READY",
            instance_id=None,
            can_start=True,
            can_stop=False,
            can_refresh=True,
            control_diagnostic=None,
        )
        assert dto.warnings == []

    def test_only_the_unresolved_example_carries_a_diagnostic(self):
        """BL-143 AP-X. The field answers "why is the scope unresolved", so it
        is text in exactly the example that is UNRESOLVED and None in the rest.
        A reason sitting beside CONTROLLED would be a stale claim, which is
        worse than no claim at all."""
        for example in _examples(RuntimeStatusUiDTO):
            if example["control_state"] == "UNRESOLVED":
                assert example["control_diagnostic"], example
                assert isinstance(example["control_diagnostic"], str)
            else:
                assert example["control_diagnostic"] is None, example

    def test_examples_use_the_uppercase_heavy_state_vocabulary(self):
        """The examples ARE the shape contract the UI reads (see dtos/ui docstring).

        They carried lowercase `running` / `idle` while `get_status()` has always
        emitted `HeavyState` values, which are uppercase. BL-143 AP-3 corrected
        them; this pins the correction so the drift cannot return.
        """
        allowed = {
            "STOPPED", "STARTING", "CHECKING", "WARMING",
            "READY", "RUNNING", "STOPPING", "ERROR",
        }
        for example in _examples(RuntimeStatusUiDTO):
            assert example["state"] in allowed, example["state"]

    def test_examples_carry_the_control_axis(self):
        allowed_control = {"RECONCILING", "CONTROLLED", "UNRESOLVED"}
        allowed_readiness = {"READY", "NOT_READY", "INDETERMINATE"}
        for example in _examples(RuntimeStatusUiDTO):
            assert self.CONTROL_FIELDS <= set(example)
            assert example["control_state"] in allowed_control
            assert example["readiness"] in allowed_readiness

    def test_examples_cover_the_re_acquired_runtime(self):
        """The case AP-3 exists for: RUNNING under an UNRESOLVED scope.

        Start refused, stop offered — the combination a UI deriving control
        truth from `state` alone would get wrong.
        """
        examples = _examples(RuntimeStatusUiDTO)
        reacquired = [ex for ex in examples if ex["state"] == "RUNNING"]
        assert reacquired, "expected an example for the re-acquisition case"
        for example in reacquired:
            assert example["control_state"] == "UNRESOLVED"
            assert example["can_start"] is False
            assert example["can_stop"] is True
