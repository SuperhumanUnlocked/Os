# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Evidence v2 Test Support"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.EvidenceV2TestSupport"
# FilePath: "tests/e3/evidence_v2_test_support.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-26"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Shared Evidence Record v2 fixtures and factories for the contract test modules.
#   Not collected by pytest; contains no test classes or functions.
# Version: "0.1.0"
# DocID: "04b95a1af04739986f5691d3430d28ceec8aab0e61cc1bb5013da30d2aad25d9"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.EvidenceV2"]
# DependsOn: []
# ---

"""Imported relatively so no test depends on sys.path shape; not named test_* so pytest
does not collect it as a module of its own.
"""

import copy

from Gepetto.E3.llmac.contracts import evidence_v2 as ev

DROP = object()

ARTIFACT = "hf:nvidia/Gemma-4-31B-IT-NVFP4@b5f38c021d5e9ac761943255d7fc07c65adace8e"
REVISION = "b5f38c021d5e9ac761943255d7fc07c65adace8e"
IMAGE_DIGEST = "sha256:bebcf9576b1720214319ee5c7ee4f7661954cbbf59ed3fcd188cd79a67f1967e"
BARE_SHA = "89ceef3163a0211db93141f77587ae1ac81e7091eaf1596286ecb4c63c90a72d"
RECORD_A = "a" * 64
RECORD_B = "b" * 64
RECORD_C = "c" * 64

APPLICABILITY = {
    "subject": {"scope": "EXACT", "artifact_identity": ARTIFACT},
    "runtime": {"family": "vllm", "version": {"scope": "EXACT", "exact": "0.22.1"}},
    "platform": {"device_class": "dgx_spark"},
}

HF_LOCATOR = {"locator_type": "hf_repo", "repo_id": "nvidia/Gemma-4-31B-IT-NVFP4", "revision": REVISION}
IMAGE_LOCATOR = {"locator_type": "container_image", "image_digest": IMAGE_DIGEST}
URL_LOCATOR = {
    "locator_type": "url_capture",
    "url": "https://github.com/vllm-project/vllm/issues/39914",
    "source_version": {"kind": "ISSUE_UPDATED_AT", "value": "2026-07-25T00:27:06Z"},
}
GENERATED_LOCATOR = {
    "locator_type": "generated_output",
    "producer_image_digest": IMAGE_DIGEST,
    "argv": ["trtllm-serve", "serve", "--help"],
    "stream": "stdout",
}

CAPTURE = {
    "sha256": BARE_SHA,
    "byte_length": 7387,
    "media_type": "text/markdown",
    "captured_at": "2026-07-26T09:20:01Z",
    "raw_artifact_ref": "harvest/bl-052-w5/_device-capture/trtllm-rc22/help.txt",
}

SEARCH = {
    "method": "ISSUE_SEARCH",
    "boundary": {"kind": "GITHUB_ISSUES", "value": "NVIDIA/TensorRT-LLM"},
    "queries": ['repo:NVIDIA/TensorRT-LLM "Qwen3.6" in:title'],
    "searched_fields": ["title"],
    "candidate_hit_count": 6,
    "inspected_hit_count": 6,
    "searched_at": "2026-07-26T11:05:00Z",
}


def seal(record):
    record = {k: v for k, v in record.items() if v is not DROP}
    record["record_id"] = ev.compute_record_id(record)
    return record


def source(**overrides):
    base = {
        "record_schema_version": 2,
        "record_kind": "SOURCE_ASSERTION",
        "applicability": copy.deepcopy(APPLICABILITY),
        "source_class": "model_card",
        "source_locator": copy.deepcopy(HF_LOCATOR),
        "source_capture": copy.deepcopy(CAPTURE),
        "authority": {"kind": "PUBLISHER", "id": "org:nvidia"},
        "status": "FOUND",
        "target_key": "vllm.gpu_memory_utilization",
        "claim": {"kind": "RECOMMENDATION", "value": 0.9},
        "observation_kind": "GUIDANCE_FACT",
        "evidence_tier": "OFFICIAL_DOC",
        "confidence": "HIGH",
        "excerpt": "--gpu-memory-utilization 0.90",
        "relations": [],
    }
    base.update(overrides)
    return seal(base)


def absent(**overrides):
    return source(**{
        "status": "ABSENT_VERIFIED",
        "claim": DROP,
        "excerpt": DROP,
        "search_scope": copy.deepcopy(SEARCH),
        **overrides,
    })


def not_applicable(**overrides):
    return source(**{
        "status": "SOURCE_NOT_APPLICABLE",
        "claim": DROP,
        "excerpt": DROP,
        "reason": "this source class has no applicable surface for the subject",
        **overrides,
    })


def derived(**overrides):
    base = {
        "record_schema_version": 2,
        "record_kind": "DERIVED_ASSERTION",
        "applicability": copy.deepcopy(APPLICABILITY),
        "target_key": "vllm.max_model_len",
        "claim": {"kind": "FACT", "value": 262144},
        "derivation_rule": "rule:context-cap-from-native@v1",
        "rule_version": "v1",
        "input_record_ids": [RECORD_A, RECORD_B],
        "confidence": "MEDIUM",
        "relations": [],
    }
    base.update(overrides)
    return seal(base)


def coverage(**overrides):
    base = {
        "record_schema_version": 2,
        "record_kind": "COVERAGE_REFERENCE",
        "applicability": copy.deepcopy(APPLICABILITY),
        "source_class": "model_card",
        "covered_by_record_ids": [RECORD_A, RECORD_C],
        "rationale": "architecture guidance harvested once against the base repo",
        "transfer_claim": False,
        "relations": [],
    }
    base.update(overrides)
    return seal(base)


PINNED_REPO = "NVIDIA/TensorRT-LLM@" + "a" * 40
BOUNDARY_VALUES = {
    "HF_REPO": "nvidia/Gemma-4-31B-IT-NVFP4@" + REVISION,
    "GITHUB_REPOSITORY": PINNED_REPO,
    "GITHUB_ISSUES": "NVIDIA/TensorRT-LLM",
    "CONTAINER_IMAGE": IMAGE_DIGEST,
    "DOC_TREE": "_device-capture/trtllm-rc22/docs",
    "INDEX": "indexes/hash_index.json",
}


def scope_for(method, kind, value=None):
    return {
        **SEARCH,
        "method": method,
        "boundary": {"kind": kind, "value": value or BOUNDARY_VALUES[kind]},
    }
