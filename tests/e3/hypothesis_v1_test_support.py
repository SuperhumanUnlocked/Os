# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Hypothesis v1 Test Support"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.HypothesisV1TestSupport"
# FilePath: "tests/e3/hypothesis_v1_test_support.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-27"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Shared Hypothesis and Authorization fixtures: the prepared H1 Profile Record, the retry
#   profile an H2 moves to, and the derive-id then stamp then declare flow that lets a Cell
#   name the exact H1 reading. Not collected by pytest; no test classes or functions.
# Version: "0.2.0"
# DocID: "5ee797706541c5affb7a350920ee002f916375f68a8ea3dd0812b1218dad09df"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.HypothesisV1", "E3.LlmacContracts.CampaignCellV1", "E3.LlmacContracts.CampaignCellV1TestSupport", "E3.LlmacContracts.CorpusV2TestSupport", "E3.LlmacContracts.HarvestPreparationV1TestSupport", "E3.LlmacContracts.ProfileV1TestSupport"]
# DependsOn: []
# ---

"""Imported relatively so no test depends on sys.path shape; not named test_* so pytest
does not collect it as a module of its own.
"""

from Gepetto.E3.llmac.contracts import campaign_cell_v1 as cc
from Gepetto.E3.llmac.contracts import hypothesis_v1 as hy

from .campaign_cell_v1_test_support import (
    BASE_GMU,
    RETRY_GMU,
    RETRY_PATH,
    cell,
    cell_draft,
    dependencies as cell_dependencies,
)
from .corpus_v2_test_support import GEMMA as ARTIFACT
from .harvest_preparation_v1_test_support import EV_MODEL_CARD, blocked_completion
from .profile_v1_test_support import GMU, profile as ap3_profile
from .profile_v1_test_support import technical_config

# `None` is a legal field value here, so it cannot double as "use the default".
DEFAULT = object()

OPERATOR = {"kind": "OPERATOR", "id": "operator:mirko"}
AGENT = {"kind": "DERIVATION_RULE", "id": "rule:update-agent"}
OBSERVED_PROBLEM = "b" * 64

# hypothesis_refs sits in the cell's record_digest, not in its cell_id, so the business id
# is derivable from the identity inputs alone and an H1 can be stamped before the cell that
# declares it exists.
CELL_ID = cc.compute_cell_id(cell_draft())

# Same cell identity, blocked verdict. Its Harvest Completion is BLOCKED, so the manifest
# closure is not strict and a test may hand the cell an extra SEALED manifest.
BLOCKED_COMPLETION = blocked_completion()


def open_manifest_cell(*, hypothesis_refs=(), **deps):
    block = dict(cell_dependencies())
    block["completion"] = BLOCKED_COMPLETION
    block.update(deps)
    return cc.seal_campaign_cell(
        cell_draft(
            verdict="BLOCKED_DEVICE",
            blockers=["BLOCKED_DEVICE"],
            hypothesis_refs=hypothesis_refs,
            completion_ref=BLOCKED_COMPLETION["record_digest"],
        ),
        **block,
    )


def profile_at(value, *, config=None, **overrides):
    """The AP-3 Profile Record for one gpu-memory fraction on this cell's configuration."""
    parameters = {GMU: {"mode": "EXPLICIT", "value": value}}
    return ap3_profile(
        config=technical_config(parameters=parameters, **(config or {})), **overrides
    )


def moved_platform(record, platform_class="proart_p16"):
    """Same startup hash, another device class: the platform lives in the scope, not the
    technical config, so this moves nothing the hash would catch."""
    scope = dict(record["profile_scope"], platform_class=platform_class)
    return ap3_profile(config=record["technical_config"], profile_scope=scope)


def moved_quantization(value, build="NVFP8"):
    """AP-3 pins scope and model binding to the same build, so both move together."""
    binding = {
        "artifact_identity": ARTIFACT,
        "quantization_build": build,
        "binding_kind": "hf_snapshot",
        "logical_reference": "cache:gemma-4-31b-it-nvfp8",
    }
    return profile_at(
        value,
        config={"model_binding": binding},
        profile_scope={
            "artifact_identity": ARTIFACT,
            "quantization_build": build,
            "platform_class": "dgx_spark",
            "profile_variant": "text-only",
        },
    )


# H1 runs the cell exactly as prepared, so its record is the one the profile_input derives.
PREPARED_PROFILE = profile_at(BASE_GMU)
RETRY_PROFILE = profile_at(RETRY_GMU)
RETRY_CHANGE = {RETRY_PATH: {"mode": "EXPLICIT", "value": RETRY_GMU}}


def dependencies(**overrides):
    """The nine record classes a hypothesis is certified against."""
    block = dict(cell_dependencies())
    block["cell"] = CELL
    block["profile"] = PREPARED_PROFILE
    block.update(overrides)
    return block


def stamp(draft):
    """Both stamps, no certification. An H1 must exist as an exact reading before the cell
    that declares it can name it, so the two are authored in that order and the final
    validator — never a bypass — is what certifies the pair."""
    sealed = dict(draft)
    sealed[hy.HYPOTHESIS_ID_FIELD] = None
    sealed[hy.RECORD_DIGEST_FIELD] = None
    sealed[hy.HYPOTHESIS_ID_FIELD] = hy.compute_hypothesis_id(sealed)
    sealed[hy.RECORD_DIGEST_FIELD] = hy.compute_record_digest(sealed)
    return sealed


def declaring_cell(record, **kwargs):
    """The cell that declares this exact H1 reading."""
    return cell(hypothesis_refs=[record[hy.RECORD_DIGEST_FIELD]], **kwargs)


def hypothesis_draft(
    *,
    ordinal=1,
    startup_profile_hash=DEFAULT,
    observed_problem_ref=DEFAULT,
    failure_class=DEFAULT,
    load_bearing_change=DEFAULT,
    evidence_record_ids=None,
    **overrides,
):
    first = ordinal == hy.ORDINAL_FIRST
    profile = PREPARED_PROFILE if first else RETRY_PROFILE
    draft = {
        "hypothesis_schema_version": hy.HYPOTHESIS_SCHEMA_VERSION,
        "supersedes": None,
        "cell_id": CELL_ID,
        "ordinal": ordinal,
        "observed_problem_ref": (
            (None if first else OBSERVED_PROBLEM)
            if observed_problem_ref is DEFAULT
            else observed_problem_ref
        ),
        "failure_class": (
            (None if first else "OOM") if failure_class is DEFAULT else failure_class
        ),
        "falsifiable_hypothesis": (
            "the served model answers a tool-calling turn at the prepared fraction"
            if first
            else "the loader survives at a lower gpu-memory fraction"
        ),
        "load_bearing_change": (
            ({} if first else dict(RETRY_CHANGE))
            if load_bearing_change is DEFAULT
            else load_bearing_change
        ),
        "expected_counter_observation": (
            "a structured tool_call with finish_reason tool_calls"
            if first
            else "the same OOM at the lower fraction"
        ),
        "startup_profile_hash": (
            profile["startup_profile_hash"]
            if startup_profile_hash is DEFAULT
            else startup_profile_hash
        ),
        "evidence_record_ids": (
            [EV_MODEL_CARD["record_id"]]
            if evidence_record_ids is None
            else sorted(evidence_record_ids)
        ),
    }
    draft.update(overrides)
    return draft


def hypothesis(*, ordinal=1, **kwargs):
    deps = {name: kwargs.pop(name) for name in list(kwargs) if name in hy.HYPOTHESIS_DEPENDENCY_KINDS}
    record = stamp(hypothesis_draft(ordinal=ordinal, **kwargs))
    if ordinal == hy.ORDINAL_FIRST:
        deps.setdefault("cell", declaring_cell(record))
    else:
        deps.setdefault("profile", RETRY_PROFILE)
    return hy.validate_hypothesis(record, **dependencies(**deps))


H1 = stamp(hypothesis_draft())
CELL = declaring_cell(H1)
hy.validate_hypothesis(H1, **dependencies())
H2 = hypothesis(ordinal=2)


def authorization_draft(*, record=None, authority=None, **overrides):
    subject = H1 if record is None else record
    draft = {
        "authorization_schema_version": hy.AUTHORIZATION_SCHEMA_VERSION,
        "supersedes": None,
        "hypothesis_id": subject["hypothesis_id"],
        "hypothesis_ref": subject["record_digest"],
        "cell_id": subject["cell_id"],
        "startup_profile_hash": subject["startup_profile_hash"],
        "authority_ref": dict(OPERATOR) if authority is None else dict(authority),
        "authorized_at": "2026-07-27T09:00:00Z",
    }
    draft.update(overrides)
    return draft


def authorization(*, record=None, **kwargs):
    subject = H1 if record is None else record
    deps = {name: kwargs.pop(name) for name in list(kwargs) if name in hy.HYPOTHESIS_DEPENDENCY_KINDS}
    if subject["ordinal"] != hy.ORDINAL_FIRST:
        deps.setdefault("profile", RETRY_PROFILE)
    return hy.seal_hypothesis_authorization(
        authorization_draft(record=subject, **kwargs),
        hypothesis=subject,
        **dependencies(**deps),
    )
