# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Corpus and Manifest Test Support"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.CorpusV2TestSupport"
# FilePath: "tests/e3/corpus_v2_test_support.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-26"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Shared corpus, relation and manifest fixtures for the Effective View, Manifest v2
#   and Profile v1 contract tests. Not collected by pytest; no test classes or functions.
# Version: "0.1.0"
# DocID: "111b7d5dd000ff191b420ca84e70d25af86c964ef573ec8d1f3264261a3a853c"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.EvidenceV2", "E3.LlmacContracts.ManifestV2", "E3.Llmac.Identity"]
# DependsOn: []
# ---

"""Imported relatively so no test depends on sys.path shape; not named test_* so pytest
does not collect it as a module of its own.
"""

import copy

from Gepetto.E3.llmac.contracts import evidence_v2 as ev
from Gepetto.E3.llmac.identity import sha256_id

GEMMA = "hf:nvidia/Gemma-4-31B-IT-NVFP4@b5f38c021d5e9ac761943255d7fc07c65adace8e"
NEMOTRON = "hf:nvidia/NVIDIA-Nemotron-3-Super-120B-A12B-NVFP4@0d6fa3ecad422a12f475b6896dd68e6bb79460b5"
REVISION = "b5f38c021d5e9ac761943255d7fc07c65adace8e"

NGC_2606 = "sha256:bebcf9576b1720214319ee5c7ee4f7661954cbbf59ed3fcd188cd79a67f1967e"
GEMMA4_CU130 = "sha256:0d152595cd940ea1e0890fa190a37b7a86e3f7f0f5048ac3e2e4c14529fea833"
BARE_SHA = "89ceef3163a0211db93141f77587ae1ac81e7091eaf1596286ecb4c63c90a72d"

CAPTURE = {
    "sha256": BARE_SHA,
    "byte_length": 7387,
    "media_type": "text/markdown",
    "captured_at": "2026-07-26T09:20:01Z",
    "raw_artifact_ref": "harvest/bl-052-w5/gemma-4-31b/card.md",
}
LOCATOR = {
    "locator_type": "hf_repo",
    "repo_id": "nvidia/Gemma-4-31B-IT-NVFP4",
    "revision": REVISION,
}
SEARCH = {
    "method": "ISSUE_SEARCH",
    "boundary": {"kind": "GITHUB_ISSUES", "value": "NVIDIA/TensorRT-LLM"},
    "queries": ['repo:NVIDIA/TensorRT-LLM "Gemma-4" in:title'],
    "searched_fields": ["title"],
    "candidate_hit_count": 10,
    "inspected_hit_count": 10,
    "searched_at": "2026-07-26T11:05:00Z",
}


def applicability(
    *,
    artifact=GEMMA,
    family="vllm",
    version=None,
    device_class="dgx_spark",
    image_digest=None,
    subject_scope="EXACT",
    model_family=None,
    hardware_profile_hash=None,
    device_descriptor_digest=None,
):
    if subject_scope == "EXACT":
        subject = {"scope": "EXACT", "artifact_identity": artifact}
    elif subject_scope == "FAMILY":
        subject = {"scope": "FAMILY", "model_family": model_family or "Gemma-4"}
    else:
        subject = {"scope": "ALL"}
    runtime = {"family": family, "version": version or {"scope": "EXACT", "exact": "0.22.1"}}
    if image_digest is not None:
        runtime["image_digest"] = image_digest
    platform = {"device_class": device_class}
    if hardware_profile_hash is not None:
        platform["hardware_profile_hash"] = hardware_profile_hash
    if device_descriptor_digest is not None:
        platform["device_descriptor_digest"] = device_descriptor_digest
    return {"subject": subject, "runtime": runtime, "platform": platform}


def seal(record):
    record["record_id"] = ev.compute_record_id(record)
    return record


def source_record(*, relations=None, excerpt="--gpu-memory-utilization 0.90", **overrides):
    record = {
        "record_schema_version": 2,
        "record_kind": "SOURCE_ASSERTION",
        "applicability": copy.deepcopy(overrides.pop("applicability", None) or applicability()),
        "source_class": overrides.pop("source_class", "model_card"),
        "source_locator": copy.deepcopy(LOCATOR),
        "source_capture": copy.deepcopy(CAPTURE),
        "authority": {"kind": "PUBLISHER", "id": "org:nvidia"},
        "status": "FOUND",
        "target_key": overrides.pop("target_key", "vllm.gpu_memory_utilization"),
        "claim": overrides.pop("claim", {"kind": "RECOMMENDATION", "value": 0.9}),
        "observation_kind": "GUIDANCE_FACT",
        "evidence_tier": "OFFICIAL_DOC",
        "confidence": "HIGH",
        "excerpt": excerpt,
        "relations": relations or [],
    }
    record.update(overrides)
    return seal(record)


def absent_record(*, relations=None, **overrides):
    record = {
        "record_schema_version": 2,
        "record_kind": "SOURCE_ASSERTION",
        "applicability": copy.deepcopy(overrides.pop("applicability", None) or applicability()),
        "source_class": overrides.pop("source_class", "known_issues"),
        "source_locator": copy.deepcopy(LOCATOR),
        "source_capture": copy.deepcopy(CAPTURE),
        "authority": {"kind": "PUBLISHER", "id": "org:nvidia"},
        "status": "ABSENT_VERIFIED",
        "target_key": overrides.pop("target_key", "runtime.known_issue"),
        "observation_kind": "GUIDANCE_FACT",
        "evidence_tier": "OFFICIAL_DOC",
        "confidence": "HIGH",
        "search_scope": copy.deepcopy(SEARCH),
        "relations": relations or [],
    }
    record.update(overrides)
    return seal(record)


def coverage_record(*, covered_by, relations=None, **overrides):
    record = {
        "record_schema_version": 2,
        "record_kind": "COVERAGE_REFERENCE",
        "applicability": copy.deepcopy(overrides.pop("applicability", None) or applicability()),
        "source_class": overrides.pop("source_class", "vendor_playbook"),
        "covered_by_record_ids": sorted(covered_by),
        "rationale": "harvested once against the base repo",
        "transfer_claim": False,
        "relations": relations or [],
    }
    record.update(overrides)
    return seal(record)


def derived_record(*, inputs, relations=None, **overrides):
    record = {
        "record_schema_version": 2,
        "record_kind": "DERIVED_ASSERTION",
        "applicability": copy.deepcopy(overrides.pop("applicability", None) or applicability()),
        "target_key": overrides.pop("target_key", "vllm.max_model_len"),
        "claim": overrides.pop("claim", {"kind": "FACT", "value": 262144}),
        "derivation_rule": "rule:context-cap-from-native@v1",
        "rule_version": "v1",
        "input_record_ids": sorted(inputs),
        "confidence": "MEDIUM",
        "relations": relations or [],
    }
    record.update(overrides)
    return seal(record)


def relation(kind, target):
    return {"kind": kind, "target_record_id": target}


def relations(*pairs):
    """Relations must be sorted by (kind, target); the helper keeps callers honest."""
    return sorted(
        ({"kind": kind, "target_record_id": target} for kind, target in pairs),
        key=lambda entry: (entry["kind"], entry["target_record_id"]),
    )


def dependency(*, record_ids, effective_record_ids=None, depends_on=(), digest=None):
    body = {
        "manifest_schema_version": 2,
        "manifest_state": "SEALED",
        "record_ids": sorted(record_ids),
        "effective_record_ids": sorted(
            effective_record_ids if effective_record_ids is not None else record_ids
        ),
        "dependency_manifest_digests": sorted(depends_on),
    }
    body["manifest_digest"] = digest or sha256_id(body)
    return body


def runtime_target(
    *,
    artifact=GEMMA,
    model_family="Gemma-4",
    runtime_family="vllm",
    runtime_version="0.22.1",
    image_digest=NGC_2606,
    profile_variant="stock",
):
    return {
        "subject_ref": {"artifact_identity": artifact, "model_family": model_family},
        "runtime_family": runtime_family,
        "runtime_version": runtime_version,
        "image_digest": image_digest,
        "profile_variant": profile_variant,
    }


def open_manifest(*, targets=None, source_classes=("model_card",), record_ids=(), dependencies=()):
    from Gepetto.E3.llmac.contracts import manifest_v2 as mf

    scope_targets = list(targets if targets is not None else [runtime_target()])
    scope_targets.sort(key=mf._target_order)
    return {
        "manifest_schema_version": 2,
        "manifest_state": "OPEN",
        "scope": {
            "platform_class": "dgx_spark",
            "runtime_targets": scope_targets,
            "source_classes": sorted(source_classes),
        },
        "record_ids": sorted(record_ids),
        "dependency_manifests": sorted(dependencies),
        "sealed_at": None,
        "manifest_digest": None,
    }


SEALED_AT = "2026-07-26T12:00:00Z"
