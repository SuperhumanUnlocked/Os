"""Tests marked `tier_b` protect shape/format only; T1/T2 plans deselect them, so they
run only at T3 or in a manual run.
"""

from __future__ import annotations

from typing import Optional

import pytest

from os_organism.EC.registry.models import RuntimeInstance
from os_organism.EC.router.core.deploy_state import (
    DeployReason,
    DeployState,
    DeployVerdict,
)
from os_organism.EC.router.dtos.ui import RuntimeProfileDTO
from os_organism.EC.router.dtos.ui.factory import (
    ACTIVE_RUNTIME_STATUSES,
    client_runtime_status_from_sources,
    runtime_instance_to_profile_dto,
)
from os_organism.MK.governance.models import DEFAULT_GRANTS, Client

pytestmark = [
    pytest.mark.tier_b,
    pytest.mark.os_organism_proof("ec_registry.instance_lifecycle_authority.wiring.router"),
]

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def _make_instance(**overrides) -> RuntimeInstance:
    """Defaults deliberately distinct (not all 0/empty) so missing-field bugs surface as obvious mismatches."""
    base = dict(
        runtime_profile_id="vllm-qwen3-8b-fp4",
        model_id="qwen3-8b",
        runtime="vllm",
        device="spark",
        last_updated="2026-05-03T12:14:08+00:00",
        registered_at="2026-05-01T09:00:00+00:00",
        client_id="internal_2",
        model_display_name="Qwen3 8B",

        container_image="nvcr.io/nvidia/vllm:26.07-py3",
        runtime_version="0.11.0",

        worker_capable=True,

        context_max_technical=32768,
        context_ui_max=32768,

        kv_cache_budget_max_technical=0.95,
        kv_cache_budget_ui_max=0.95,

        kv_cache_dtype="fp8_e4m3",
        kv_cache_dtype_allowed='["auto", "fp8_e4m3", "fp8_e5m2"]',

        worker_context_limit=16384,
        worker_context_ui_value=8192,

        runtime_status="RUNNING",
        runtime_status_since="2026-05-03T12:14:08+00:00",
    )
    base.update(overrides)
    return RuntimeInstance(**base)


@pytest.mark.os_organism_proof("cross.governance_library_surface.wiring")
class TestFullMapping:
    """Only productive profile/status facts cross the Router API boundary."""

    def test_maps_full_runtime_instance_to_dto(self):
        inst = _make_instance()
        dto = runtime_instance_to_profile_dto(inst)

        assert isinstance(dto, RuntimeProfileDTO)
        assert dto.model_dump() == {
            "profile_id": "vllm-qwen3-8b-fp4",
            "client_id": "internal_2",
            "runtime": "vllm",
            "model_id": "qwen3-8b",
            "model_display_name": "Qwen3 8B",
            "container_image": "nvcr.io/nvidia/vllm:26.07-py3",
            "runtime_version": "0.11.0",
            "runtime_release": "vLLM 26.07-py3",
            "worker_capable": True,
            "kv_cache_budget_ui_max": 0.95,
            "runtime_status": "RUNNING",
            "runtime_status_since": "2026-05-03T12:14:08+00:00",
            # No verdict was supplied, so the deploy axis is absent — the
            # mapper never invents one, because inventing one would mean
            # answering a question about a device it has not consulted.
            "deploy_state": None,
            "deploy_reason": None,
        }

    def test_legacy_launch_fields_are_neither_parsed_nor_projected(self):
        """Migration 012 dropped three of the columns this used to set to
        None; setting them was never what the test proved. What it proves is
        the projection's shape — a row full of legacy launch truth yields
        exactly the thirteen DTO keys below and nothing else — and the unparsed
        kv_cache_dtype_allowed is the part that would raise if the factory
        reached for a field it has no business reading."""
        inst = _make_instance(
            kv_cache_dtype_allowed="not-json",
            worker_context_ui_value=None,
        )
        assert set(runtime_instance_to_profile_dto(inst).model_dump()) == {
            "profile_id", "client_id", "runtime", "model_id",
            "model_display_name", "container_image", "runtime_version",
            "runtime_release", "worker_capable", "kv_cache_budget_ui_max", "runtime_status",
            "runtime_status_since", "deploy_state", "deploy_reason",
        }

    def test_projects_assessment_owned_kv_operator_ceiling_read_only(self):
        inst = _make_instance(kv_cache_budget_ui_max=0.85)
        assert runtime_instance_to_profile_dto(inst).kv_cache_budget_ui_max == 0.85

    # --- BL-152 AP-7 ------------------------------------------------------

    def test_a_null_ceiling_is_not_replaced_with_a_number(self):
        """Not `0.0`, not the technical ceiling, not anything. `0.0` is a real
        ruling ("no KV budget permitted") and the mapper does not make one.
        The null row maps rather than raises, so the listing stays up."""
        inst = _make_instance(
            kv_cache_budget_ui_max=None, kv_cache_budget_max_technical=0.95,
        )
        dto = runtime_instance_to_profile_dto(inst)
        assert dto.kv_cache_budget_ui_max is None
        assert dto.model_dump()["kv_cache_budget_ui_max"] is None

    def test_runtime_build_columns_are_carried_verbatim(self):
        """F152-21. Both raw, neither parsed, neither derived from the other."""
        inst = _make_instance(
            container_image="nvcr.io/nvidia/tensorrt-llm/release:1.3.0rc25",
            runtime_version="1.3.0rc25.dev2026081200",
        )
        dto = runtime_instance_to_profile_dto(inst)
        assert dto.container_image == (
            "nvcr.io/nvidia/tensorrt-llm/release:1.3.0rc25"
        )
        assert dto.runtime_version == "1.3.0rc25.dev2026081200"

    def test_absent_runtime_build_columns_project_as_null(self):
        """A staged row carries neither; `null` says the column is empty."""
        inst = _make_instance(container_image=None, runtime_version=None)
        dto = runtime_instance_to_profile_dto(inst)
        assert dto.container_image is None
        assert dto.runtime_version is None

    def test_the_whole_staged_row_projects(self):
        """The shape `cli.cmd_add_instance` writes, end to end through the
        mapper: an id, a client, a runtime and nothing else. Every optional
        column is null and the DTO still builds."""
        inst = RuntimeInstance(
            runtime_profile_id="vllm-staged-probe",
            model_id="probe/model",
            runtime="vllm",
            device="spark",
            last_updated="2026-09-21T14:00:00+00:00",
            registered_at="2026-09-21T14:00:00+00:00",
            client_id="internal_2",
            created_via="admin_bootstrap",
        )
        dto = runtime_instance_to_profile_dto(inst)
        assert dto.profile_id == "vllm-staged-probe"
        assert dto.kv_cache_budget_ui_max is None
        assert dto.container_image is None
        assert dto.runtime_version is None
        assert dto.model_display_name is None
        # Migration 007 left the column nullable; the wire says "".
        assert dto.runtime_status_since == ""


class TestDeployAxisProjection:
    """BL-152 AP-4. The mapper carries a verdict; it never derives one."""

    def test_a_verdict_becomes_state_plus_reason(self):
        dto = runtime_instance_to_profile_dto(
            _make_instance(),
            DeployVerdict(DeployState.DEPLOYED, DeployReason.REVISION_MATCHES),
        )
        assert dto.deploy_state is DeployState.DEPLOYED
        assert dto.deploy_reason.code is DeployReason.REVISION_MATCHES

    def test_the_naming_fields_travel_when_there_are_any(self):
        dto = runtime_instance_to_profile_dto(
            _make_instance(),
            DeployVerdict(
                DeployState.NOT_GENERATABLE,
                DeployReason.REGISTRY_ROW_NOT_GENERATABLE,
                source_code="REQUIRED_FIELD_NULL",
                field="dtype",
            ),
        )
        assert dto.deploy_reason.source_code == "REQUIRED_FIELD_NULL"
        assert dto.deploy_reason.field == "dtype"

    def test_the_verdicts_empty_strings_become_null_on_the_wire(self):
        """`DeployVerdict` spells "no such fact" as `""` for a fixed shape;
        the wire spells it `null`, so a UI has one absence test, not two."""
        dto = runtime_instance_to_profile_dto(
            _make_instance(),
            DeployVerdict(DeployState.STALE, DeployReason.REVISION_MISMATCH),
        )
        assert dto.deploy_reason.source_code is None
        assert dto.deploy_reason.field is None

    def test_no_verdict_nulls_both_fields_together(self):
        dto = runtime_instance_to_profile_dto(_make_instance(), None)
        assert dto.deploy_state is None
        assert dto.deploy_reason is None

    def test_the_mapper_reads_no_registry_and_asks_no_device(self):
        """It is handed the verdict precisely so it stays a pure projection:
        a mapper that derived would be a second place deriving."""
        import inspect

        source = inspect.getsource(runtime_instance_to_profile_dto)
        assert "derive_deploy_state" not in source
        assert "get_profile_deploy_states" not in source


class TestStatusSince:
    """runtime_status_since defaults to empty string when DB row is NULL."""

    def test_null_runtime_status_since_becomes_empty_string(self):
        inst = _make_instance(runtime_status_since=None)
        dto = runtime_instance_to_profile_dto(inst)

        assert dto.runtime_status_since == ""


# ---------------------------------------------------------------------------
# 6. Per-client status mapper
# ---------------------------------------------------------------------------

def _make_client(
    client_id: str = "internal_2",
    display_name: Optional[str] = "Spark",
) -> Client:
    return Client(
        client_id=client_id,
        display_name=display_name,
        client_type="internal",
        client_kind="internal",
        visible_in_ui=True,
        max_lines=None,
        max_bytes=None,
        grants=DEFAULT_GRANTS,
        worker_authorized=False,
        governance_authorized=False,
        registry_authorized=False,
        status="active",
        description=None,
        workspace_root=None,
    )


class TestActiveStatusesConstant:

    def test_active_set_includes_loading_running_error(self):
        assert ACTIVE_RUNTIME_STATUSES == frozenset({"LOADING", "RUNNING", "ERROR"})
        assert "OFF" not in ACTIVE_RUNTIME_STATUSES


class TestClientRuntimeStatusMapping:

    def test_filters_by_client_id(self):
        inst_a = _make_instance(
            runtime_profile_id="vllm-a", client_id="internal_2",
            runtime_status="RUNNING",
        )
        inst_b = _make_instance(
            runtime_profile_id="trt-b", client_id="internal_3",
            runtime_status="RUNNING",
        )
        client = _make_client(client_id="internal_2")

        dto = client_runtime_status_from_sources(
            "internal_2", [inst_a, inst_b], client,
        )

        assert dto.client_id == "internal_2"
        assert dto.display_name == "Spark"
        assert [p.profile_id for p in dto.active_profiles] == ["vllm-a"]

    def test_excludes_off_profiles(self):
        inst_running = _make_instance(
            runtime_profile_id="vllm-a", runtime_status="RUNNING",
        )
        inst_off = _make_instance(
            runtime_profile_id="vllm-b", runtime_status="OFF",
        )
        client = _make_client()

        dto = client_runtime_status_from_sources(
            "internal_2", [inst_running, inst_off], client,
        )

        ids = [p.profile_id for p in dto.active_profiles]
        assert ids == ["vllm-a"]
        assert "vllm-b" not in ids

    def test_includes_loading_running_error(self):
        inst_loading = _make_instance(
            runtime_profile_id="vllm-loading", runtime_status="LOADING",
        )
        inst_running = _make_instance(
            runtime_profile_id="vllm-running", runtime_status="RUNNING",
        )
        inst_error = _make_instance(
            runtime_profile_id="vllm-error", runtime_status="ERROR",
        )
        client = _make_client()

        dto = client_runtime_status_from_sources(
            "internal_2", [inst_loading, inst_running, inst_error], client,
        )

        statuses = {p.runtime_status for p in dto.active_profiles}
        assert statuses == {"LOADING", "RUNNING", "ERROR"}

    def test_active_profiles_sorted_by_profile_id(self):
        inst_z = _make_instance(
            runtime_profile_id="z-profile", runtime_status="RUNNING",
        )
        inst_a = _make_instance(
            runtime_profile_id="a-profile", runtime_status="RUNNING",
        )
        inst_m = _make_instance(
            runtime_profile_id="m-profile", runtime_status="RUNNING",
        )
        client = _make_client()

        dto = client_runtime_status_from_sources(
            "internal_2", [inst_z, inst_a, inst_m], client,
        )

        assert [p.profile_id for p in dto.active_profiles] == [
            "a-profile", "m-profile", "z-profile",
        ]

    def test_unknown_slot_returns_dto_with_none_display_name(self):
        # MK doesn't know the slot → caller passes client=None.
        # Mapper must still return a valid DTO with empty active_profiles.
        dto = client_runtime_status_from_sources(
            "internal_2", [], None,
        )

        assert dto.client_id == "internal_2"
        assert dto.display_name is None
        assert dto.active_profiles == []

    def test_null_runtime_status_since_becomes_empty_string_in_active_profile(self):
        inst = _make_instance(
            runtime_profile_id="vllm-a",
            runtime_status="RUNNING",
            runtime_status_since=None,
        )
        client = _make_client()

        dto = client_runtime_status_from_sources(
            "internal_2", [inst], client,
        )

        assert dto.active_profiles[0].runtime_status_since == ""

    def test_multi_active_profiles_supported(self):
        # Backend allows multi-active per device; single-active is a UI
        # state-machine concern, not a backend invariant.
        inst_a = _make_instance(
            runtime_profile_id="vllm-a", runtime_status="RUNNING",
        )
        inst_b = _make_instance(
            runtime_profile_id="trt-b", runtime_status="RUNNING",
        )
        client = _make_client()

        dto = client_runtime_status_from_sources(
            "internal_2", [inst_a, inst_b], client,
        )

        assert len(dto.active_profiles) == 2


class TestRuntimeRelease:
    """BL-157 AP-4-pre: the release per profile, derived by EC from the stored
    image reference alone; a digest without a tag is stated as unknown."""

    CASES = [
        ("nvcr.io/nvidia/vllm:26.07-py3", "vLLM 26.07-py3"),
        ("nvcr.io/nvidia/tensorrt-llm/release:1.3.0rc25.dev2026081200", "TRT-LLM 1.3.0rc25.dev2026081200"),
        ("bl052/vllm:26.07-xgrammar0.2.1", "bl052/vllm 26.07-xgrammar0.2.1"),
        ("nvcr.io/nvidia/vllm:26.09-py3@sha256:" + "5" * 64, "vLLM 26.09-py3"),
        ("nvcr.io/nvidia/vllm@sha256:" + "5" * 64, "release unknown (nvcr.io/nvidia/vllm@sha256:555555555555)"),
        ("registry.local:5000/vllm", "release unknown (registry.local:5000/vllm, no tag)"),
        (None, "release unknown"),
    ]

    def test_the_listing_carries_the_derived_release(self):
        for image, release in self.CASES:
            dto = runtime_instance_to_profile_dto(_make_instance(container_image=image))
            assert dto.runtime_release == release, image
            assert dto.container_image == image, "the stored reference stays verbatim"
