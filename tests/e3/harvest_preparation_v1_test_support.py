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
#   Shared Harvest Completion and Issue Sweep fixtures plus the Steps, Evidence Records
#   (including a Derived Assertion), SEALED manifests and Candidate they are certified
#   against. Not collected by pytest.
# Version: "0.1.0"
# DocID: "a3d1dd30ef30ced3ff4ea61756b501e5fe11d72a761d0f7715d2cd5fcc6b47d1"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.HarvestPreparationV1", "E3.LlmacContracts.IssueSweepV1", "E3.LlmacContracts.CampaignPreparationV1", "E3.LlmacContracts.ManifestV2", "E3.Llmac.Harvest", "E3.LlmacContracts.HarvestStepV1TestSupport", "E3.LlmacContracts.CampaignPreparationV1TestSupport", "E3.LlmacContracts.CorpusV2TestSupport"]
# DependsOn: []
# ---

"""Imported relatively so no test depends on sys.path shape; not named test_* so pytest
does not collect it as a module of its own.
"""

from Gepetto.E3.llmac.contracts import campaign_preparation_v1 as cprep
from Gepetto.E3.llmac.contracts import harvest_preparation_v1 as hp
from Gepetto.E3.llmac.contracts import issue_sweep_v1 as iss
from Gepetto.E3.llmac.contracts import manifest_v2 as mf
from Gepetto.E3.llmac.harvest import SOURCE_CLASSES

from .campaign_preparation_v1_test_support import AGENT, candidate_draft, column
from .corpus_v2_test_support import (
    GEMMA,
    NGC_2606,
    SEALED_AT,
    absent_record,
    applicability,
    coverage_record,
    derived_record,
    source_record,
)
from .harvest_step_v1_test_support import CLASS_TERMS, DEFAULT, class_step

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


def reaching(**overrides):
    """Applicability that actually reaches the bound Runtime Target, which COMPLETE demands."""
    return applicability(version={"scope": "EXACT", "exact": "26.06"}, **overrides)


# One record per source class, each in the shape its summary status claims.
EV_MODEL_CARD = source_record(source_class="model_card", applicability=reaching())
EV_CONTAINER_DOCS = source_record(
    source_class="container_docs",
    target_key="runtime.parser_activation",
    claim={"kind": "RECOMMENDATION", "value": "qwen3"},
    excerpt="--reasoning-parser qwen3",
    applicability=reaching(),
)
EV_KNOWN_ISSUES = absent_record(source_class="known_issues", applicability=reaching())
EV_VENDOR_PLAYBOOK = coverage_record(
    covered_by=[EV_MODEL_CARD["record_id"]],
    source_class="vendor_playbook",
    applicability=reaching(),
)
# Right source class, wrong kind for the admitted duty: the shape check must pass so the
# exact-subject check is what refuses it.
EV_KNOWN_ISSUES_COVERAGE = coverage_record(
    covered_by=[EV_MODEL_CARD["record_id"]],
    source_class="known_issues",
    applicability=reaching(),
)

# A derivation whose input is the model card, so a cell can bind a derived reading and the
# lineage closure has something real to follow.
EV_DERIVED = derived_record(
    inputs=[EV_MODEL_CARD["record_id"]], applicability=reaching()
)

EVIDENCE = [
    EV_DERIVED,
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

# One class-bound step per query class; the artifact search is also the interaction step
# that emitted the known-issues absence.
CLASS_STEPS = {
    name: class_step(
        name,
        resulting_record_ids=(
            [EV_KNOWN_ISSUES["record_id"]] if name == "EXACT_ARTIFACT" else []
        ),
    )
    for name in CLASS_TERMS
}
INTERACTION_STEP = CLASS_STEPS["EXACT_ARTIFACT"]
STEPS = [CLASS_STEPS[name] for name in sorted(CLASS_STEPS)]
STEP_REFS = sorted(entry["record_digest"] for entry in STEPS)
STEP_REF = INTERACTION_STEP["record_digest"]


def query_class_result(status=iss.STATUS_SEARCHED, *, terms=None, step_refs=DEFAULT, reason=None, name=None):
    return {
        "status": status,
        "terms": sorted(terms if terms is not None else CLASS_TERMS[name]),
        "step_refs": (
            [CLASS_STEPS[name]["record_digest"]] if step_refs is DEFAULT else list(step_refs)
        ),
        "reason": reason,
    }


def query_class_results(**overrides):
    block = {name: query_class_result(name=name) for name in iss.QUERY_CLASSES}
    block.update(overrides)
    return block


def sweep_draft(*, verdict=iss.SWEEP_COMPLETE, results=DEFAULT, step_refs=DEFAULT, **overrides):
    draft = {
        "issue_sweep_schema_version": iss.ISSUE_SWEEP_SCHEMA_VERSION,
        "supersedes": None,
        "artifact_identity": GEMMA,
        "runtime_target": runtime_target(),
        "platform_class": "dgx_spark",
        "profile_variant": "text-only",
        "candidate_decision_id": CANDIDATE_ID,
        "candidate_decision_ref": CANDIDATE_REF,
        "runtime_tracker_ref": iss.RUNTIME_TRACKERS["vllm"],
        "artifact_tracker_refs": [],
        "state_scope": iss.STATE_SCOPE_OPEN_AND_CLOSED,
        "searched_fields": list(iss.SEARCHED_FIELDS),
        "query_class_results": query_class_results() if results is DEFAULT else results,
        "harvest_step_refs": list(STEP_REFS) if step_refs is DEFAULT else list(step_refs),
        "searched_at": "2026-07-26T11:30:00Z",
        "verdict": verdict,
        "terminal_blocker": None,
    }
    draft.update(overrides)
    return draft


def sweep(*, candidate=None, steps=DEFAULT, **kwargs):
    return iss.seal_issue_sweep(
        sweep_draft(**kwargs),
        candidate=CANDIDATE if candidate is None else candidate,
        steps=list(STEPS) if steps is DEFAULT else steps,
    )


SWEEP = sweep()
SWEEP_REF = SWEEP["record_digest"]


def blocked_sweep(blocker="BLOCKED_EVIDENCE", **kwargs):
    return sweep(verdict=iss.SWEEP_BLOCKED, terminal_blocker=blocker, **kwargs)


def sweep_for(*steps):
    """A sweep whose every class is backed by exactly these stage-2 step readings."""
    refs = sorted(entry["record_digest"] for entry in steps)
    queries = [query for entry in steps for query in entry["queries_or_argv"]]
    return sweep(
        step_refs=refs,
        results=query_class_results(
            **{
                name: query_class_result(
                    name=name,
                    step_refs=refs,
                    terms=[
                        term
                        for term in CLASS_TERMS[name]
                        if any(term in query for query in queries)
                    ]
                    or ["Gemma-4"],
                )
                for name in iss.QUERY_CLASSES
            }
        ),
        steps=list(steps),
    )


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


def bare_results(**overrides):
    block = {name: result(hp.STATUS_ASSERTED, []) for name in sorted(SOURCE_CLASSES)}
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
        "harvest_step_refs": list(STEP_REFS) if step_refs is DEFAULT else list(step_refs),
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


DEPENDENCY_KINDS = ("candidate", "evidence_records", "issue_sweep", "manifests", "steps")


def dependencies(**overrides):
    """The full dependency set a COMPLETE completion must be certified against."""
    block = {
        "steps": list(STEPS),
        "candidate": CANDIDATE,
        "evidence_records": list(EVIDENCE),
        "manifests": [MANIFEST],
        "issue_sweep": SWEEP,
    }
    block.update(overrides)
    return block


def completion(**kwargs):
    """Dependency kwargs go to the certifier; everything else shapes the draft."""
    deps = {name: kwargs.pop(name) for name in list(kwargs) if name in DEPENDENCY_KINDS}
    return hp.seal_harvest_completion(completion_draft(**kwargs), **dependencies(**deps))


def blocked_completion(**kwargs):
    """Bare by default: a blocked reading that claims nothing needs no dependency set."""
    deps = {name: kwargs.pop(name) for name in list(kwargs) if name in DEPENDENCY_KINDS}
    kwargs.setdefault("verdict", hp.COMPLETION_BLOCKED)
    kwargs.setdefault("terminal_blocker", "BLOCKED_EVIDENCE")
    kwargs.setdefault("step_refs", [])
    kwargs.setdefault("evidence_manifest_refs", [])
    kwargs.setdefault("results", bare_results())
    kwargs.setdefault("interaction", result(hp.STATUS_ASSERTED, []))
    kwargs.setdefault("issue_sweep_ref", None)
    return hp.seal_harvest_completion(completion_draft(**kwargs), **deps)


AGENT_AUTHORITY = AGENT
