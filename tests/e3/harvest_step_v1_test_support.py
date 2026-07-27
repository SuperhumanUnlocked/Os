# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Harvest Step v1 Test Support"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.HarvestStepV1TestSupport"
# FilePath: "tests/e3/harvest_step_v1_test_support.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-27"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Shared Harvest Step fixtures, including the five class-bound issue-tracker steps whose
#   captured queries carry the Issue Sweep term sets. Not collected by pytest.
# Version: "0.1.0"
# DocID: "cfe068fc5bc9554249fbf8487bc0c2d44906bb486014a00451b6e0e1e3440e73"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.HarvestStepV1", "E3.LlmacContracts.CampaignPreparationV1TestSupport"]
# DependsOn: []
# ---

"""Imported relatively so no test depends on sys.path shape; not named test_* so pytest
does not collect it as a module of its own.
"""

from Gepetto.E3.llmac.contracts import harvest_step_v1 as hs

from .campaign_preparation_v1_test_support import exact

# `None` is a legal field value here, so it cannot double as "use the default".
DEFAULT = object()

TRACKER = "repo:vllm-project/vllm"

# Each class's declared terms and a captured query that literally contains all of them.
CLASS_TERMS = {
    "EXACT_ARTIFACT": ["Gemma-4-31B-IT-NVFP4", "nvidia/Gemma-4-31B-IT-NVFP4"],
    "MODEL_FAMILY_ARCHITECTURE": ["Gemma-4", "Gemma4ForConditionalGeneration"],
    "QUANTIZATION_BUILD": ["NVFP4", "nvfp4"],
    "PLATFORM_SILICON": ["DGX Spark", "GB10", "SM121", "sm_121", "sm_121a"],
    "RUNTIME_VERSION_IMAGE": ["26.06", "vllm:26.06-py3"],
}
CLASS_QUERIES = {
    name: [f"{TRACKER} " + " ".join(sorted(terms))] for name, terms in CLASS_TERMS.items()
}
CLASS_SEQUENCE = {name: index for index, name in enumerate(sorted(CLASS_TERMS), start=1)}


def step_draft(
    *,
    sequence=1,
    knowledge_domain=hs.DOMAIN_INTERACTION,
    acquisition_surface="OFFICIAL_ISSUE_OR_PR",
    search_stage=DEFAULT,
    source_class="known_issues",
    outcome="HIT",
    blocker=None,
    resulting_record_ids=(),
    queries_or_argv=None,
    started_at="2026-07-26T11:00:00Z",
    completed_at="2026-07-26T11:05:00Z",
    **overrides,
):
    draft = {
        "harvest_step_schema_version": hs.HARVEST_STEP_SCHEMA_VERSION,
        "supersedes": None,
        "sequence": sequence,
        "knowledge_domain": knowledge_domain,
        "acquisition_surface": acquisition_surface,
        "search_stage": (
            hs.search_stage_for_surface(acquisition_surface)
            if search_stage is DEFAULT
            else search_stage
        ),
        "source_class": source_class,
        "targets_sought": ["runtime.known_issue"],
        "selector": [exact()],
        "queries_or_argv": (
            [f"{TRACKER} Gemma-4-31B-IT-NVFP4 sm_121"]
            if queries_or_argv is None
            else list(queries_or_argv)
        ),
        "outcome": outcome,
        # Copied, not sorted — order is a contract the tests must be able to break.
        "resulting_record_ids": list(resulting_record_ids),
        "blocker": blocker,
        "started_at": started_at,
        "completed_at": completed_at,
    }
    draft.update(overrides)
    return draft


def step(**kwargs):
    return hs.seal_harvest_step(step_draft(**kwargs))


def lead_step(**kwargs):
    return step(acquisition_surface="FORUM_OR_SOCIAL_LEAD", sequence=9, **kwargs)


def class_step(query_class, *, resulting_record_ids=(), sequence=None, queries_or_argv=None, **overrides):
    """A stage-2 issue search whose captured query carries that class's whole term set."""
    return step(
        sequence=CLASS_SEQUENCE[query_class] if sequence is None else sequence,
        queries_or_argv=CLASS_QUERIES[query_class] if queries_or_argv is None else queries_or_argv,
        resulting_record_ids=resulting_record_ids,
        **overrides,
    )
