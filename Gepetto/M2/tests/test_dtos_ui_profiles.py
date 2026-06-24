# ---
# Header_Standard: "V1.4"
# Title: "M2 UI DTO Tests — Profiles + WorkerModel"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.M2.Tests.DtosUiProfiles"
# FilePath: "Gepetto/M2/tests/test_dtos_ui_profiles.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Unit tests for M2 UI DTOs. Validates field discipline of
#   UnifiedProfileDTO and WorkerModelDTO: required vs optional, type
#   coercion, JSON Schema availability, importability through the
#   public re-export at Gepetto.M2.dtos.ui.
# DocID: "bl061-test-dtos-ui-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Dtos.Ui.Profiles.UnifiedProfileDTO"
#   - "Gepetto.M2.Dtos.Ui.Profiles.WorkerModelDTO"
# DependsOn:
#   - "pip:pytest@8.0.0"
#   - "pip:pydantic@>=2.0,<3.0"
# ---

"""Tests for the M2 UI DTO layer."""

import pytest
from pydantic import ValidationError


# ============================================================================
# Public-import surface
# ============================================================================


class TestPublicImports:

    def test_unified_profile_imports_from_ui(self):
        """UnifiedProfileDTO is reachable through Gepetto.M2.dtos.ui."""
        from Gepetto.M2.dtos.ui import UnifiedProfileDTO  # noqa: F401

    def test_worker_model_imports_from_ui(self):
        """WorkerModelDTO is reachable through Gepetto.M2.dtos.ui."""
        from Gepetto.M2.dtos.ui import WorkerModelDTO  # noqa: F401

    def test_all_exports_set(self):
        """__all__ on the ui sub-package lists the profile + /execute DTOs."""
        from Gepetto.M2.dtos import ui as ui_pkg

        assert set(ui_pkg.__all__) == {
            "UnifiedProfileDTO",
            "WorkerModelDTO",
            "ExecuteResponse",
            "ExecuteWorkerResultDTO",
            "ExecuteChatResultDTO",
            "ExecuteErrorDTO",
            "WorkerDiagnosticsDTO",
        }


# ============================================================================
# UnifiedProfileDTO — field discipline
# ============================================================================


class TestUnifiedProfileDTOConstruction:

    def _all_fields(self) -> dict:
        """Helper: minimal but complete payload for UnifiedProfileDTO."""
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

    def test_construction_with_all_fields_succeeds(self):
        from Gepetto.M2.dtos.ui import UnifiedProfileDTO

        dto = UnifiedProfileDTO(**self._all_fields())
        assert dto.model_id == "nvidia/Qwen3-8B-NVFP4"
        assert dto.capabilities == ["chat", "worker"]
        assert dto.worker_ready is True

    def test_optional_fields_accept_none(self):
        """Ollama-shape: most fields are None except identity + worker_ready."""
        from Gepetto.M2.dtos.ui import UnifiedProfileDTO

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

    def test_missing_required_field_raises(self):
        from Gepetto.M2.dtos.ui import UnifiedProfileDTO

        payload = self._all_fields()
        del payload["model_id"]

        with pytest.raises(ValidationError):
            UnifiedProfileDTO(**payload)

    def test_model_dump_contains_all_keys(self):
        """Serialization preserves the full 12-field surface."""
        from Gepetto.M2.dtos.ui import UnifiedProfileDTO

        dto = UnifiedProfileDTO(**self._all_fields())
        dumped = dto.model_dump()

        expected = {
            "model_id", "display_name", "runtime", "device",
            "runtime_profile_id", "runtime_status", "max_seq_len",
            "capabilities", "governance_status", "context_limit",
            "max_tokens", "worker_ready",
        }
        assert set(dumped.keys()) == expected

    def test_json_schema_includes_examples(self):
        """OpenAPI schema generation finds the curated examples."""
        from Gepetto.M2.dtos.ui import UnifiedProfileDTO

        schema = UnifiedProfileDTO.model_json_schema()
        assert "examples" in schema
        # Two examples curated: vLLM Heavy + Ollama
        assert len(schema["examples"]) == 2


# ============================================================================
# WorkerModelDTO — field discipline
# ============================================================================


class TestWorkerModelDTOConstruction:

    def _all_fields(self) -> dict:
        """Helper: minimal but complete payload for WorkerModelDTO."""
        return {
            "model_id": "nvidia/Qwen3-8B-NVFP4",
            "status": "recommended",
            "max_tokens": 4096,
            "temperature": 0.0,
            "context_limit": 32768,
            "worker_ready": True,
        }

    def test_construction_with_all_fields_succeeds(self):
        from Gepetto.M2.dtos.ui import WorkerModelDTO

        dto = WorkerModelDTO(**self._all_fields())
        assert dto.model_id == "nvidia/Qwen3-8B-NVFP4"
        assert dto.status == "recommended"
        assert dto.worker_ready is True

    def test_context_limit_optional(self):
        """context_limit may be None; everything else is required non-None."""
        from Gepetto.M2.dtos.ui import WorkerModelDTO

        payload = self._all_fields()
        payload["context_limit"] = None
        dto = WorkerModelDTO(**payload)
        assert dto.context_limit is None

    def test_missing_required_field_raises(self):
        from Gepetto.M2.dtos.ui import WorkerModelDTO

        payload = self._all_fields()
        del payload["status"]

        with pytest.raises(ValidationError):
            WorkerModelDTO(**payload)

    def test_model_dump_contains_all_keys(self):
        """Serialization preserves the full 6-field surface."""
        from Gepetto.M2.dtos.ui import WorkerModelDTO

        dto = WorkerModelDTO(**self._all_fields())
        dumped = dto.model_dump()

        expected = {
            "model_id", "status", "max_tokens", "temperature",
            "context_limit", "worker_ready",
        }
        assert set(dumped.keys()) == expected

    def test_json_schema_includes_examples(self):
        from Gepetto.M2.dtos.ui import WorkerModelDTO

        schema = WorkerModelDTO.model_json_schema()
        assert "examples" in schema
        assert len(schema["examples"]) == 2
