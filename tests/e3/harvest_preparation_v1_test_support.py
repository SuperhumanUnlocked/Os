# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Harvest Preparation v1 Test Support"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.HarvestPreparationV1TestSupport"
# FilePath: "tests/e3/harvest_preparation_v1_test_support.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-27"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Shared Harvest Step and Harvest Completion fixtures plus the Evidence Records, SEALED
#   manifests and Candidate they are proved against. Not collected by pytest.
# Version: "0.1.0"
# DocID: "a3d1dd30ef30ced3ff4ea61756b501e5fe11d72a761d0f7715d2cd5fcc6b47d1"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.HarvestPreparationV1", "E3.LlmacContracts.CampaignPreparationV1", "E3.LlmacContracts.ManifestV2", "E3.LlmacContracts.CampaignPreparationV1TestSupport", "E3.LlmacContracts.CorpusV2TestSupport"]
# DependsOn: []
# ---

"""Imported relatively so no test depends on sys.path shape; not named test_* so pytest
does not collect it as a module of its own.
"""

from Gepetto.E3.llmac.contracts import campaign_preparation_v1 as cprep
from Gepetto.E3.llmac.contracts import harvest_preparation_v1 as hp
from Gepetto.E3.llmac.contracts import manifest_v2 as mf
from Gepetto.E3.llmac.harvest import SOURCE_CLASSES

from .campaign_preparation_v1_test_support import AGENT, candidate_draft, column, exact
from .corpus_v2_test_support import (
    GEMMA,
    NGC_2606,
    SEALED_AT,
    absent_record,
    applicability,
    coverage_record,
    source_record,
)

# `None` is a legal field value here, so it cannot double as "use the default".
DEFAULT = object()

SWEEP_REF = "sweep:vllm-project/vllm/gemma-4-31b/2026-07-26"

COLUMN = column()
COLUMN_ID = COLUMN["column_id"]
COLUMN_REF = COLUMN["record_digest"]


def runtime_target(
    *, artifact=GEMMA, family="vllm", version="26.06", digest=NGC_2606, variant="text-only"
):
    return {
        "image_digest": digest,
        "profile_variant": variant,
        "runtime_family": family,
        "runtime_version": version,
        "subject_ref": {"artifact_identity": artifact, "model_family": "Gemma-4"},
    }


def candidate(*, decision=cprep.ADMITTED, authority=None, **overrides):
    return cprep.seal_candidate_decision(
        candidate_draft(decision=decision, authority=authority, column_id=COLUMN_ID, **overrides)
    )


CANDIDATE = candidate()
CANDIDATE_ID = CANDIDATE["candidate_decision_id"]
CANDIDATE_REF = CANDIDATE["record_digest"]

# One record per source class, each in the shape its summary status claims.
EV_MODEL_CARD = source_record(source_class="model_card")
EV_CONTAINER_DOCS = source_record(
    source_class="container_docs",
    target_key="runtime.parser_activation",
    claim={"kind": "RECOMMENDATION", "value": "qwen3"},
    excerpt="--reasoning-parser qwen3",
)
EV_KNOWN_ISSUES = absent_record(source_class="known_issues")
EV_VENDOR_PLAYBOOK = coverage_record(
    covered_by=[EV_MODEL_CARD["record_id"]], source_class="vendor_playbook"
)
# Right source class, wrong kind for the admitted duty: the shape check must pass so the
# exact-subject check is what refuses it.
EV_KNOWN_ISSUES_COVERAGE = coverage_record(
    covered_by=[EV_MODEL_CARD["record_id"]], source_class="known_issues"
)

EVIDENCE = [
    EV_MODEL_CARD,
    EV_CONTAINER_DOCS,
    EV_KNOWN_ISSUES,
    EV_VENDOR_PLAYBOOK,
    EV_KNOWN_ISSUES_COVERAGE,
]
EVIDENCE_IDS = sorted(record["record_id"] for record in EVIDENCE)


def sealed_manifest(record_ids=None, *, targets=None):
    """Stamped directly: the seal gate is Manifest v2's own test surface, not this one's."""
    body = {
        "manifest_schema_version": 2,
        "manifest_state": mf.STATE_SEALED,
        "scope": {
            "platform_class": "dgx_spark",
            "runtime_targets": [runtime_target() if targets is None else targets[0]],
            "source_classes": sorted(SOURCE_CLASSES),
        },
        "record_ids": sorted(EVIDENCE_IDS if record_ids is None else record_ids),
        "dependency_manifests": [],
        "sealed_at": SEALED_AT,
    }
    body[mf.DIGEST_FIELD] = mf.compute_manifest_digest(body)
    return body


MANIFEST = sealed_manifest()
MANIFEST_REF = MANIFEST[mf.DIGEST_FIELD]


def step_draft(
    *,
    sequence=1,
    knowledge_domain=hp.DOMAIN_INTERACTION,
    acquisition_surface="OFFICIAL_ISSUE_OR_PR",
    source_class="known_issues",
    outcome="HIT",
    blocker=None,
    resulting_record_ids=DEFAULT,
    started_at="2026-07-26T11:00:00Z",
    completed_at="2026-07-26T11:05:00Z",
    **overrides,
):
    draft = {
        "harvest_step_schema_version": hp.HARVEST_STEP_SCHEMA_VERSION,
        "supersedes": None,
        "sequence": sequence,
        "knowledge_domain": knowledge_domain,
        "acquisition_surface": acquisition_surface,
        "source_class": source_class,
        "targets_sought": ["runtime.known_issue"],
        "selector": [exact()],
        "queries_or_argv": ["Gemma-4-31B-IT-NVFP4 sm_121"],
        "outcome": outcome,
        # Copied, not sorted — order is a contract the tests must be able to break.
        "resulting_record_ids": (
            [EV_KNOWN_ISSUES["record_id"]]
            if resulting_record_ids is DEFAULT
            else list(resulting_record_ids)
        ),
        "blocker": blocker,
        "started_at": started_at,
        "completed_at": completed_at,
    }
    draft.update(overrides)
    return draft


def step(**kwargs):
    return hp.seal_harvest_step(step_draft(**kwargs))


def lead_step(**kwargs):
    return step(acquisition_surface="FORUM_OR_SOCIAL_LEAD", sequence=9, **kwargs)


INTERACTION_STEP = step()
STEP_REF = INTERACTION_STEP["record_digest"]


def result(status=hp.STATUS_ASSERTED, record_ids=()):
    return {"status": status, "record_ids": list(record_ids)}


def source_class_results(**overrides):
    block = {
        "container_docs": result(hp.STATUS_ASSERTED, [EV_CONTAINER_DOCS["record_id"]]),
        "known_issues": result(hp.STATUS_ABSENT_VERIFIED, [EV_KNOWN_ISSUES["record_id"]]),
        "model_card": result(hp.STATUS_ASSERTED, [EV_MODEL_CARD["record_id"]]),
        "vendor_playbook": result(hp.STATUS_COVERAGE_ONLY, [EV_VENDOR_PLAYBOOK["record_id"]]),
    }
    block.update(overrides)
    return block


def interaction_result(**kwargs):
    if not kwargs:
        return result(hp.STATUS_ABSENT_VERIFIED, [EV_KNOWN_ISSUES["record_id"]])
    return result(**kwargs)


def completion_draft(
    *,
    verdict=hp.COMPLETION_COMPLETE,
    step_refs=DEFAULT,
    results=DEFAULT,
    interaction=DEFAULT,
    terminal_blocker=None,
    **overrides,
):
    draft = {
        "harvest_completion_schema_version": hp.HARVEST_COMPLETION_SCHEMA_VERSION,
        "supersedes": None,
        "artifact_identity": GEMMA,
        "runtime_target": runtime_target(),
        "platform_class": "dgx_spark",
        "profile_variant": "text-only",
        "candidate_decision_id": CANDIDATE_ID,
        "candidate_decision_ref": CANDIDATE_REF,
        "harvest_step_refs": [STEP_REF] if step_refs is DEFAULT else list(step_refs),
        "evidence_manifest_refs": [MANIFEST_REF],
        "source_class_results": source_class_results() if results is DEFAULT else results,
        "issue_sweep_ref": SWEEP_REF,
        "runtime_model_interaction_result": (
            interaction_result() if interaction is DEFAULT else interaction
        ),
        "conflict_refs": [],
        "unresolved_profile_questions": [],
        "terminal_blocker": terminal_blocker,
        "verdict": verdict,
    }
    draft.update(overrides)
    return draft


def dependencies(**overrides):
    """The full dependency set a COMPLETE completion must be certified against."""
    block = {
        "steps": [INTERACTION_STEP],
        "candidate": CANDIDATE,
        "evidence_records": list(EVIDENCE),
        "manifests": [MANIFEST],
    }
    block.update(overrides)
    return block


DEPENDENCY_KINDS = ("candidate", "evidence_records", "manifests", "steps")


def completion(**kwargs):
    """Dependency kwargs go to the certifier; everything else shapes the draft."""
    deps = {name: kwargs.pop(name) for name in list(kwargs) if name in DEPENDENCY_KINDS}
    return hp.seal_harvest_completion(completion_draft(**kwargs), **dependencies(**deps))


def blocked_completion(**kwargs):
    kwargs.setdefault("verdict", hp.COMPLETION_BLOCKED)
    kwargs.setdefault("terminal_blocker", "BLOCKED_EVIDENCE")
    return hp.seal_harvest_completion(completion_draft(**kwargs))


AGENT_AUTHORITY = AGENT
EXACT_APPLICABILITY = applicability
