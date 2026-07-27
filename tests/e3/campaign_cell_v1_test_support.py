# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Campaign Cell v1 Test Support"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.CampaignCellV1TestSupport"
# FilePath: "tests/e3/campaign_cell_v1_test_support.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-27"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Shared Campaign Cell fixtures, including the six-component Profile Input and the
#   evidence-bound retry option, plus the seven dependency record classes a CELL_READY cell
#   is certified against. Not collected by pytest; no test classes or functions.
# Version: "0.1.0"
# DocID: "3109676a1df64dffd6bbcb286bc43c76cc9fb82ec8a0842b4a928a3731ccdc8a"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.CampaignCellV1", "E3.LlmacContracts.CampaignCellContentV1", "E3.LlmacContracts.HarvestPreparationV1TestSupport", "E3.LlmacContracts.ProfileV1TestSupport", "E3.LlmacContracts.CorpusV2TestSupport"]
# DependsOn: []
# ---

"""Imported relatively so no test depends on sys.path shape; not named test_* so pytest
does not collect it as a module of its own.
"""

from Gepetto.E3.llmac.contracts import campaign_cell_content_v1 as content
from Gepetto.E3.llmac.contracts import campaign_cell_v1 as cc

from .corpus_v2_test_support import GEMMA
from .harvest_preparation_v1_test_support import (
    CANDIDATE,
    CANDIDATE_ID,
    CANDIDATE_REF,
    COLUMN,
    COLUMN_ID,
    COLUMN_REF,
    DEFAULT,
    EV_KNOWN_ISSUES,
    EV_MODEL_CARD,
    EVIDENCE,
    MANIFEST,
    STEPS,
    SWEEP,
    completion,
    runtime_target,
)
from .profile_v1_test_support import GMU, profile as ap3_profile
from .profile_v1_test_support import technical_config

HYPOTHESIS_REF = "f" * 64
VIEW_REF = "view:effective/gemma-4-31b/vllm-26.06"
DEVICE_REF = "descriptor:spark-509a/2026-07-26"
STORAGE_REF = "observation:spark-509a-storage/2026-07-26"

COMPLETION = completion()
COMPLETION_REF = COMPLETION["record_digest"]


def confounder(description="ThinkingCap lineage is a two-hop fine-tune, not a requant"):
    return {
        "description": description,
        "evidence_record_ids": sorted(
            [EV_MODEL_CARD["record_id"], EV_KNOWN_ISSUES["record_id"]]
        ),
    }


RETRY_PATH = f"parameters.{GMU}"


BASE_GMU = 0.85
RETRY_GMU = 0.80
ELEVATED_GMU = 0.92


def profile_input(**overrides):
    """The six AP-3 components, taken from a valid Profile Record with its identity dropped.

    The base sits at the blanket ceiling; the retry option walks it back down.
    """
    record = ap3_profile(
        config=technical_config(parameters={GMU: {"mode": "EXPLICIT", "value": BASE_GMU}})
    )
    block = {name: record[name] for name in content.PROFILE_INPUT_FIELDS}
    block.update(overrides)
    return block


def retry_option(
    change=None,
    rationale="the vendor recipe names a lower fraction on this silicon",
    evidence_record_ids=None,
):
    return {
        "load_bearing_change": (
            {RETRY_PATH: {"mode": "EXPLICIT", "value": RETRY_GMU}} if change is None else change
        ),
        "evidence_record_ids": (
            [EV_MODEL_CARD["record_id"]]
            if evidence_record_ids is None
            else sorted(evidence_record_ids)
        ),
        "rationale": rationale,
    }


def cell_draft(
    *,
    verdict=cc.CELL_READY,
    blockers=(),
    completion_ref=DEFAULT,
    profile_input=DEFAULT,
    hypothesis_refs=(HYPOTHESIS_REF,),
    **overrides,
):
    draft = {
        "cell_schema_version": cc.CELL_SCHEMA_VERSION,
        "supersedes": None,
        "column_id": COLUMN_ID,
        "column_ref": COLUMN_REF,
        "candidate_decision_id": CANDIDATE_ID,
        "candidate_decision_ref": CANDIDATE_REF,
        "artifact_identity": GEMMA,
        "runtime_target": runtime_target(),
        "profile_variant": "text-only",
        "effective_evidence_view_ref": VIEW_REF,
        "harvest_completion_ref": COMPLETION_REF if completion_ref is DEFAULT else completion_ref,
        "conflict_refs": [],
        "known_confounders": [confounder()],
        "hypothesis_refs": list(hypothesis_refs),
        "profile_input": globals()["profile_input"]() if profile_input is DEFAULT else profile_input,
        "retry_option_set": [retry_option()],
        "device_descriptor_ref": DEVICE_REF,
        "storage_observation_ref": STORAGE_REF,
        "verdict": verdict,
        "blockers": list(blockers),
    }
    draft.update(overrides)
    return draft


def dependencies(**overrides):
    """The seven record classes a CELL_READY cell must be certified against."""
    block = {
        "column": COLUMN,
        "candidate": CANDIDATE,
        "completion": COMPLETION,
        "steps": list(STEPS),
        "evidence_records": list(EVIDENCE),
        "manifests": [MANIFEST],
        "issue_sweep": SWEEP,
    }
    block.update(overrides)
    return block


def cell(**kwargs):
    deps = {name: kwargs.pop(name) for name in list(kwargs) if name in cc.CELL_DEPENDENCY_KINDS}
    return cc.seal_campaign_cell(cell_draft(**kwargs), **dependencies(**deps))


def blocked_cell(**kwargs):
    """Bare by default: a blocked cell that binds no evidence needs no evidence corpus."""
    deps = {name: kwargs.pop(name) for name in list(kwargs) if name in cc.CELL_DEPENDENCY_KINDS}
    kwargs.setdefault("verdict", "BLOCKED_EVIDENCE")
    kwargs.setdefault("blockers", ["BLOCKED_EVIDENCE"])
    kwargs.setdefault("profile_input", None)
    kwargs.setdefault("known_confounders", [])
    kwargs.setdefault("retry_option_set", [])
    kwargs.setdefault("hypothesis_refs", ())
    return cc.seal_campaign_cell(cell_draft(**kwargs), **deps)
