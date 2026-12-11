"""Tests marked `tier_b` protect shape/format only; T1/T2 plans deselect them, so they
run only at T3 or in a manual run."""

import pytest
from pydantic import ValidationError

from os_organism.M2.dtos.ui import UnifiedProfileDTO, WorkerModelDTO

pytestmark = [
    pytest.mark.tier_b,
    pytest.mark.os_organism_proof("m2.profile_dto.oracle"),
]


def _unified_fields() -> dict:
    return {
        "model_id": "nvidia/Qwen3-8B-NVFP4",
        "display_name": "Qwen3-8B-NVFP4",
        "runtime": "vllm",
        "device": "spark",
        "runtime_profile_id": "vllm-qwen8b-nvfp4",
        "runtime_status": "running",
        "max_seq_len": 32768,
        "capabilities": ["chat", "worker"],
        "governance_status": "recommended",
        "context_limit": 32768,
        "max_tokens": 4096,
        "worker_ready": True,
    }


def _worker_fields() -> dict:
    return {
        "model_id": "nvidia/Qwen3-8B-NVFP4",
        "status": "recommended",
        "max_tokens": 4096,
        "temperature": 0.0,
        "context_limit": 32768,
        "worker_ready": True,
    }


class TestUnifiedProfileDTOConstruction:

    @pytest.mark.parametrize(
        "dto_cls, fields, expected",
        [
            (UnifiedProfileDTO, _unified_fields, {
                "model_id": "nvidia/Qwen3-8B-NVFP4",
                "capabilities": ["chat", "worker"],
                "worker_ready": True,
            }),
            (WorkerModelDTO, _worker_fields, {
                "model_id": "nvidia/Qwen3-8B-NVFP4",
                "status": "recommended",
                "worker_ready": True,
            }),
        ],
        ids=["construction_with_all_fields_succeeds",
             "worker_model_construction_with_all_fields_succeeds"],
    )
    @pytest.mark.os_organism_proof("m2.package_surface.oracle")
    @pytest.mark.os_organism_proof("cross.ui_dto_discipline.oracle")
    def test_construction_with_all_fields_succeeds(self, dto_cls, fields, expected):
        dto = dto_cls(**fields())
        for name, value in expected.items():
            assert getattr(dto, name) == value

    @pytest.mark.os_organism_proof("cross.ui_dto_discipline.oracle")
    def test_optional_fields_accept_none(self):
        """Ollama-shape: most fields are None except identity + worker_ready."""
        payload = {
            "model_id": "qwen2.5:32b",
            "display_name": "qwen2.5:32b",
            "runtime": "ollama",
            "device": "spark",
            "runtime_profile_id": None,
            "runtime_status": "available",
            "max_seq_len": None,
            "capabilities": ["chat"],
            "governance_status": None,
            "context_limit": None,
            "max_tokens": None,
            "worker_ready": False,
        }
        dto = UnifiedProfileDTO(**payload)
        assert dto.runtime_profile_id is None
        assert dto.context_limit is None
        assert dto.worker_ready is False

    @pytest.mark.parametrize(
        "dto_cls, fields, missing",
        [
            (UnifiedProfileDTO, _unified_fields, "model_id"),
            (WorkerModelDTO, _worker_fields, "status"),
        ],
        ids=["missing_required_field_raises",
             "worker_model_missing_required_field_raises"],
    )
    @pytest.mark.os_organism_proof("cross.ui_dto_discipline.non_vacuity")
    def test_missing_required_field_raises(self, dto_cls, fields, missing):
        payload = fields()
        del payload[missing]

        with pytest.raises(ValidationError):
            dto_cls(**payload)

    @pytest.mark.parametrize(
        "dto_cls, fields, expected",
        [
            # The full 12-field surface.
            (UnifiedProfileDTO, _unified_fields, {
                "model_id", "display_name", "runtime", "device",
                "runtime_profile_id", "runtime_status", "max_seq_len",
                "capabilities", "governance_status", "context_limit",
                "max_tokens", "worker_ready",
            }),
            # The full 6-field surface.
            (WorkerModelDTO, _worker_fields, {
                "model_id", "status", "max_tokens", "temperature",
                "context_limit", "worker_ready",
            }),
        ],
        ids=["model_dump_contains_all_keys",
             "worker_model_model_dump_contains_all_keys"],
    )
    @pytest.mark.os_organism_proof("cross.ui_dto_discipline.oracle")
    def test_model_dump_contains_all_keys(self, dto_cls, fields, expected):
        """Serialization preserves the full field surface."""
        dumped = dto_cls(**fields()).model_dump()
        assert set(dumped.keys()) == expected


@pytest.mark.os_organism_proof("cross.ui_dto_discipline.oracle")
class TestWorkerModelDTOConstruction:

    def test_context_limit_optional(self):
        """context_limit may be None; everything else is required non-None."""
        payload = _worker_fields()
        payload["context_limit"] = None
        dto = WorkerModelDTO(**payload)
        assert dto.context_limit is None
