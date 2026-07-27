# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Campaign Preparation v1 Test Support"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.CampaignPreparationV1TestSupport"
# FilePath: "tests/e3/campaign_preparation_v1_test_support.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-27"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Shared Runtime Column and Candidate Admission fixtures — selectors, image deviations,
#   authorities and sealed drafts. Not collected by pytest; no test classes or functions.
# Version: "0.1.0"
# DocID: "d875a3514a731739cd7658a6b3eb2cac8bda88162236582a27608480dfa1fc6e"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.CampaignPreparationV1", "E3.LlmacContracts.CorpusV2TestSupport"]
# DependsOn: []
# ---

"""Imported relatively so no test depends on sys.path shape; not named test_* so pytest
does not collect it as a module of its own.
"""

from Gepetto.E3.llmac.contracts import campaign_preparation_v1 as cp

from .corpus_v2_test_support import GEMMA, GEMMA4_CU130, NGC_2606

RECORD_A = "a" * 64
RECORD_B = "b" * 64
PARENT_COLUMN = "c" * 64
MANIFEST_REF = "d" * 64

NGC_TAG = "nvcr.io/nvidia/vllm:26.06-py3"
GEMMA4_TAG = "vllm/vllm-openai:gemma4-cu130"

OPERATOR = {"kind": "OPERATOR", "id": "operator:mirko"}
AGENT = {"kind": "DERIVATION_RULE", "id": "rule:update-agent"}
VENDOR = {"kind": "VENDOR", "id": "org:nvidia"}

ROLES = ["governed filesystem tool-calling worker for Gepetto S5"]


def exact(artifact=GEMMA):
    return {"scope": "EXACT", "artifact_identity": artifact}


def family(name="Gemma-4"):
    return {"scope": "FAMILY", "model_family": name}


def deviation(
    *,
    image_digest=GEMMA4_CU130,
    image_tag=GEMMA4_TAG,
    runtime_version="gemma4-cu130",
    classification=cp.VENDOR_REQUIRED,
    subject_selectors=None,
    rationale="the NGC build has no Gemma-4 kernel path; the vendor names this image",
    evidence_record_ids=(),
):
    return {
        "runtime_version": runtime_version,
        "image_tag": image_tag,
        "image_digest": image_digest,
        "classification": classification,
        "subject_selectors": [exact()] if subject_selectors is None else subject_selectors,
        "rationale": rationale,
        "evidence_record_ids": sorted(evidence_record_ids),
    }


def column_draft(*, pass_kind=cp.PASS_BASE, selectors=None, deviations=None, **overrides):
    """Ready to seal: identity and digest stamps are the caller's next step, not a fixture's."""
    draft = {
        "column_schema_version": cp.COLUMN_SCHEMA_VERSION,
        "supersedes": None,
        "pass_kind": pass_kind,
        "parent_column_id": PARENT_COLUMN if pass_kind == cp.PASS_SUPPLEMENTAL else None,
        "pass_scope": {"subject_selectors": [] if selectors is None else selectors},
        "platform_class": "dgx_spark",
        "runtime_family": "vllm",
        "baseline_runtime_version": "26.06",
        "baseline_image_tag": NGC_TAG,
        "baseline_image_digest": NGC_2606,
        "image_deviations": [] if deviations is None else deviations,
        "runtime_evidence_manifest_refs": [MANIFEST_REF],
        "device_descriptor_ref": "descriptor:spark-509a/2026-07-26",
        "storage_headroom_observation_ref": "observation:spark-509a-storage/2026-07-26",
        "parser_inventory": ["gemma4", "qwen3", "qwen3_coder"],
        "launch_mechanism_inventory": ["served", "vllm-plugin"],
        "runtime_issue_sweep_ref": "sweep:vllm-project/vllm/2026-07-26",
        "candidate_decision_refs": [RECORD_A],
        "opened_at": "2026-07-27T08:00:00Z",
        "authority_ref": dict(OPERATOR),
        "column_verdict": cp.COLUMN_READY,
        "blockers": [],
    }
    draft.update(overrides)
    return draft


def column(**kwargs):
    return cp.seal_column_preparation(column_draft(**kwargs))


def supplemental_draft(*, selectors=None, deviations=None, **overrides):
    return column_draft(
        pass_kind=cp.PASS_SUPPLEMENTAL,
        selectors=[exact()] if selectors is None else selectors,
        deviations=[deviation()] if deviations is None else deviations,
        **overrides,
    )


def candidate_draft(*, decision=cp.ADMITTED, authority=None, artifact=GEMMA, column_id=None, **overrides):
    draft = {
        "candidate_decision_schema_version": cp.CANDIDATE_DECISION_SCHEMA_VERSION,
        "supersedes": None,
        "artifact_identity": artifact,
        "platform_class": "dgx_spark",
        "column_id": column_id if column_id is not None else column()["column_id"],
        "profile_variant": "text-only",
        "operational_role_hypotheses": list(ROLES),
        "evidence_record_ids": [RECORD_A, RECORD_B],
        "decision": decision,
        "rationale": "text-only assessment slot; the vendor card covers the exact revision",
        "authority_ref": dict(OPERATOR) if authority is None else dict(authority),
    }
    draft.update(overrides)
    return draft


def candidate(**kwargs):
    return cp.seal_candidate_decision(candidate_draft(**kwargs))
