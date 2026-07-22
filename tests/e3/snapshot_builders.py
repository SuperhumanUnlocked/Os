"""Shared snapshot builders, imported relatively so no test depends on sys.path shape."""

from Gepetto.E3.gate.subjects import (
    SNAPSHOT_SCHEMA_VERSION,
    derived_api_identity,
    startup_profile_hash,
)

MARLIN_REVISION = "8fb2682f136cf94d932a498f18cb1e428832a912"


def as_migrated(snapshot):
    """The AP-12b form of a committed v1 document, in memory only — the execution door
    refuses v1, so a test that drives a real snapshot must migrate it first."""
    migrated = {**snapshot, "snapshot_schema_version": SNAPSHOT_SCHEMA_VERSION}
    return rederive(migrated)


def rederive(snapshot):
    """A test that moves an identity axis must move the API projection with it — the
    derived-field validator rejects a snapshot whose name no longer reproduces."""
    snapshot["api_identity"] = derived_api_identity(snapshot)
    return snapshot


def build_launch_descriptor():
    return {
        "runtime_image_tag": "vllm:26.06",
        "runtime_image_digest": "sha256:aaaa",
        "launch_params": {"tensor_parallel_size": 1},
        "environment_names": ["CUDA_VISIBLE_DEVICES", "HF_HOME"],
        "mounts": ["/root/.cache/huggingface"],
        "model_path": "nvidia/Qwen3-32B-NVFP4",
        "model_revision": "abc123",
        "parser": "qwen3_coder",
        "backend": "flashinfer",
        "context_cap": 32768,
        "endpoint_reference": "endpoint:local-8001",
        "device_id": "spark-node",
    }


def build_snapshot(**overrides):
    base = {
        "snapshot_schema_version": SNAPSHOT_SCHEMA_VERSION,
        "snapshot_origin": "MANUAL_PRP",
        "subject_descriptor": {
            "runtime_family": "vllm",
            "model_repo": "nvidia/Qwen3-32B-NVFP4",
            "model_revision": "abc123",
            "artifact_identity": "artifact:qwen3-32b-nvfp4",
            "local_artifact_reference": "local:qwen3-32b",
            "quantization_build": "NVFP4",
            "runtime_image_tag": "vllm:26.06",
            "runtime_image_digest": "sha256:aaaa",
            "execution_mode": "served",
            "expected_backend": "flashinfer",
            "expected_parser": "qwen3_coder",
        },
        "device_id": "spark-node",
        "profile_reference": "profile:prp-001",
        "startup_profile_hash": startup_profile_hash(build_launch_descriptor()),
        "profile_hash_authority": "MANUAL_PRP",
        "launch_reference": "PRP-2026-07-20-b4",
        "endpoint_reference": "endpoint:local-8001",
        "readiness_budget": 600,
        "context_cap": 32768,
        "sampling_regime_defaults": {"temperature": 0.0},
        "evidence_provenance": {
            "parameters": {
                "kv_budget": {
                    "value": {
                        "floor_declared": 0.1,
                        "ceiling_tested": {"value": 0.85, "evidence_run_ref": "run:001"},
                        "chosen": 0.7,
                    },
                    "source": "ec_reference",
                    "note": "legacy EC registry value",
                }
            },
            "deliberately_unset": [{"name": "max_num_seqs", "reason": "runtime default accepted"}],
        },
        "qualification_eligible": False,
    }
    base.update(overrides)
    # Derived last: an override that moves an identity axis must move the projection with it.
    base.setdefault("api_identity", derived_api_identity(base))
    return base
