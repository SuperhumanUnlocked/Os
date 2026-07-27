# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Window Handoff v1 Test Support"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.WindowHandoffV1TestSupport"
# FilePath: "tests/e3/window_handoff_v1_test_support.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-27"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Window Handoff fixtures: the opening Visit A handoff of an untouched cell, the Visit B
#   sibling, the successor/fork/competing-root readings a lineage is proven against, and the
#   spent-budget handoff after three causal attempts. Not collected by pytest.
# Version: "0.1.0"
# DocID: "b4e07d1c8a35f962d0b7e1439ca62df85017b3e9c4a0d68f1b25c7e93a0468df"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.WindowHandoffV1", "E3.LlmacContracts.HypothesisV1", "E3.LlmacContracts.ProfileV1", "E3.LlmacContracts.ResolvedLaunchV1", "E3.LlmacContracts.HypothesisHistoryV1TestSupport", "E3.LlmacContracts.HypothesisV1TestSupport", "E3.LlmacContracts.CampaignCellV1TestSupport", "E3.LlmacContracts.HarvestPreparationV1TestSupport", "E3.LlmacContracts.ResolvedLaunchV1TestSupport"]
# DependsOn: []
# ---

"""Imported relatively so no test depends on sys.path shape; not named test_* so pytest
does not collect it as a module of its own.
"""

from Gepetto.E3.llmac.contracts import campaign_cell_v1 as cc
from Gepetto.E3.llmac.contracts import campaign_preparation_v1 as cprep
from Gepetto.E3.llmac.contracts import hypothesis_v1 as hy
from Gepetto.E3.llmac.contracts import profile_v1 as pf
from Gepetto.E3.llmac.contracts import resolved_launch_v1 as rl
from Gepetto.E3.llmac.contracts import window_handoff_v1 as wh

from .campaign_cell_v1_test_support import DEVICE_REF, cell_draft
from .campaign_cell_v1_test_support import dependencies as cell_dependencies
from .campaign_preparation_v1_test_support import candidate_draft, column, deviation
from .harvest_preparation_v1_test_support import MANIFEST_REF, completion, sweep
from .hypothesis_history_v1_test_support import (
    AUTH_1,
    AUTH_2,
    AUTH_3,
    FULL_HISTORY,
    H1,
    H2,
    H3,
    OPENING,
    PROFILE_1,
    PROFILE_2,
    PROFILE_3,
    dependencies as history_dependencies,
)
from .hypothesis_v1_test_support import CELL, authorization, hypothesis_draft, stamp
from .resolved_launch_v1_test_support import resolved_launch as render_launch

CATALOG_REF = "catalog:bl-052/w5/visit-a/base-suite-v1"
CATALOG_REF_B = "catalog:bl-052/w5/visit-b/survivor-suite-v1"
CATALOG_REF_ALT = "catalog:bl-052/w5/visit-a/base-suite-v1.1"
CATALOG_REF_FORK = "catalog:bl-052/w5/visit-a/base-suite-v1.2"

OBSERVATION_REFS = [
    "observation:fc/structured-tool-call",
    "observation:load/steady-state-throughput",
]
BLOCKER_REFS = ["blocker:storage/free-space-margin"]
MANIFEST_DIGESTS = [MANIFEST_REF]

OPENING_LAUNCH = render_launch(record=PROFILE_1)
RETRY_LAUNCH = render_launch(record=PROFILE_2)
SPENT_LAUNCH = render_launch(record=PROFILE_3)

# What FULL_HISTORY spends, in the order it was spent: the blocked run consumes nothing, so
# the three causal attempts are what the list carries.
CAUSAL_HASHES = [
    PROFILE_1[pf.STARTUP_HASH_FIELD],
    PROFILE_2[pf.STARTUP_HASH_FIELD],
    PROFILE_3[pf.STARTUP_HASH_FIELD],
]

# A second grant of the same reading, so the first is a replaced one a stale handoff may name.
REPLACEMENT_GRANT = authorization(
    record=H1,
    supersedes=AUTH_1[hy.RECORD_DIGEST_FIELD],
    authorized_at="2026-07-27T09:15:00Z",
)


def dependencies(events=(), *, readings=(H1,), **overrides):
    """The sixteen classes a handoff is certified against: the eleven a cell's attempt history
    needs, the history itself, the trio the window would run, and the launch it resolves to."""
    block = history_dependencies(events, readings=readings)
    block.update(
        attempt_events=list(events),
        hypothesis=H1,
        authorization=AUTH_1,
        profile=PROFILE_1,
        resolved_launch=OPENING_LAUNCH,
    )
    block.update(overrides)
    return block


def retry_dependencies(**overrides):
    """One causal H1 failure later: H2 is the reading the cell may run, on its own profile,
    grant and launch, against a history that already spent one configuration."""
    return dependencies(
        OPENING,
        readings=(H2,),
        hypothesis=H2,
        authorization=AUTH_2,
        profile=PROFILE_2,
        resolved_launch=RETRY_LAUNCH,
        **overrides,
    )


def spent_dependencies(**overrides):
    """After three causal attempts: H3 is still the terminal reading of its ordinal, so it
    remains the reading the cell may run, and the budget is fully spent."""
    return dependencies(
        FULL_HISTORY,
        readings=(),
        hypothesis=H3,
        authorization=AUTH_3,
        profile=PROFILE_3,
        resolved_launch=SPENT_LAUNCH,
        **overrides,
    )


OPENING_DEPS = dependencies()


def handoff_draft(
    *,
    visit=wh.VISIT_A,
    active=None,
    ran=None,
    granted=None,
    launch=None,
    causal_attempt_hashes=(),
    **overrides,
):
    record = H1 if active is None else active
    ran = PROFILE_1 if ran is None else ran
    granted = AUTH_1 if granted is None else granted
    launch = OPENING_LAUNCH if launch is None else launch
    draft = {
        "handoff_schema_version": wh.HANDOFF_SCHEMA_VERSION,
        "supersedes": None,
        "column_id": CELL["column_id"],
        "cell_id": record["cell_id"],
        "candidate_decision_id": CELL["candidate_decision_id"],
        "active_hypothesis_id": record[hy.HYPOTHESIS_ID_FIELD],
        "hypothesis_authorization_ref": granted[hy.RECORD_DIGEST_FIELD],
        "profile_record_id": ran[pf.PROFILE_RECORD_ID_FIELD],
        "startup_profile_hash": ran[pf.STARTUP_HASH_FIELD],
        "resolved_launch_ref": launch[rl.RESOLVED_LAUNCH_HASH_FIELD],
        "evidence_manifest_digests": list(MANIFEST_DIGESTS),
        "catalog_binding_ref": CATALOG_REF,
        "device_descriptor_ref": DEVICE_REF,
        "visit": visit,
        "expected_observations": list(OBSERVATION_REFS),
        "known_blockers": [],
        "causal_attempt_hashes": list(causal_attempt_hashes),
    }
    draft.update(overrides)
    return draft


def digest(record):
    return record[wh.RECORD_DIGEST_FIELD]


# Each sealed reading remembers the dependency set it was certified against, so a history
# test never has to restate which records a historical handoff answered to.
BUNDLE_DEPS: dict = {}


def handoff(*, deps=None, **kwargs):
    block = OPENING_DEPS if deps is None else deps
    record = wh.seal_window_handoff(handoff_draft(**kwargs), **block)
    BUNDLE_DEPS[digest(record)] = block
    return record


def bundle(record, deps=None):
    reading = digest(record)
    return dict(BUNDLE_DEPS[reading] if deps is None else deps, handoff_ref=reading)


def bundles_for(records):
    """One bundle per distinct reading, resolved by the digest each record states."""
    resolved = {}
    for record in records:
        reading = record[wh.RECORD_DIGEST_FIELD]
        if reading in BUNDLE_DEPS and reading not in resolved:
            resolved[reading] = bundle(record)
    return list(resolved.values())


# --------------------------------------------------------------- the lineages
ROOT_A = handoff()
SUCCESSOR_A = handoff(supersedes=digest(ROOT_A), known_blockers=list(BLOCKER_REFS))
# Supersedes the root the successor already replaced: a fork, not a replacement.
FORK_A = handoff(supersedes=digest(ROOT_A), catalog_binding_ref=CATALOG_REF_FORK)
# Names no predecessor at all, so the same handoff id would carry two live readings.
COMPETING_A = handoff(catalog_binding_ref=CATALOG_REF_ALT)
ORPHAN_A = handoff(supersedes="a" * 64)

ROOT_B = handoff(visit=wh.VISIT_B, catalog_binding_ref=CATALOG_REF_B)
SUCCESSOR_B = handoff(
    visit=wh.VISIT_B, catalog_binding_ref=CATALOG_REF_B, supersedes=digest(ROOT_B)
)
# A real digest of this cell, in the wrong visit lineage.
CROSS_LINEAGE = handoff(
    visit=wh.VISIT_B, catalog_binding_ref=CATALOG_REF_B, supersedes=digest(ROOT_A)
)

SPENT_DEPS = spent_dependencies()
SPENT = handoff(
    deps=SPENT_DEPS,
    active=H3,
    ran=PROFILE_3,
    granted=AUTH_3,
    launch=SPENT_LAUNCH,
    causal_attempt_hashes=CAUSAL_HASHES,
)

# --------------------------------------------------------------- real succession
# The window reopens after H1 failed causally: same cell, same visit, so the same handoff id,
# but every record the reading answers to has moved on.
RETRY_DEPS = retry_dependencies()
SUCCESSOR_H2 = handoff(
    deps=RETRY_DEPS,
    supersedes=digest(ROOT_A),
    active=H2,
    ran=PROFILE_2,
    granted=AUTH_2,
    launch=RETRY_LAUNCH,
    causal_attempt_hashes=[PROFILE_1[pf.STARTUP_HASH_FIELD]],
)


# --------------------------------------------------------------- a second cell
# Same baseline, a frozen deviation the first column does not carry: the column identity
# moves, so the cell identity moves with it, and the two cells are genuinely different.
COLUMN_2 = column(deviations=[deviation()])
CANDIDATE_2 = cprep.seal_candidate_decision(candidate_draft(column_id=COLUMN_2["column_id"]))
SWEEP_2 = sweep(
    candidate=CANDIDATE_2,
    candidate_decision_id=CANDIDATE_2["candidate_decision_id"],
    candidate_decision_ref=CANDIDATE_2["record_digest"],
)
COMPLETION_2 = completion(
    candidate=CANDIDATE_2,
    issue_sweep=SWEEP_2,
    candidate_decision_id=CANDIDATE_2["candidate_decision_id"],
    candidate_decision_ref=CANDIDATE_2["record_digest"],
    issue_sweep_ref=SWEEP_2["record_digest"],
)

CELL_2_DEPS = dict(
    cell_dependencies(),
    column=COLUMN_2,
    candidate=CANDIDATE_2,
    completion=COMPLETION_2,
    issue_sweep=SWEEP_2,
)


def _second_cell_draft(**overrides):
    return cell_draft(
        column_id=COLUMN_2["column_id"],
        column_ref=COLUMN_2["record_digest"],
        candidate_decision_id=CANDIDATE_2["candidate_decision_id"],
        candidate_decision_ref=CANDIDATE_2["record_digest"],
        completion_ref=COMPLETION_2["record_digest"],
        **overrides,
    )


CELL_2_ID = cc.compute_cell_id(_second_cell_draft())
H1_CELL_2 = stamp(hypothesis_draft(cell_id=CELL_2_ID))
CELL_2 = cc.seal_campaign_cell(
    _second_cell_draft(hypothesis_refs=[H1_CELL_2[hy.RECORD_DIGEST_FIELD]]), **CELL_2_DEPS
)
AUTH_CELL_2 = authorization(record=H1_CELL_2, cell=CELL_2, **CELL_2_DEPS)


def second_cell_dependencies(**overrides):
    """The same prepared configuration in another cell: only the preparation records move."""
    return dependencies(
        cell=CELL_2,
        hypothesis=H1_CELL_2,
        authorization=AUTH_CELL_2,
        hypotheses=[H1_CELL_2],
        authorizations=[AUTH_CELL_2],
        **dict(CELL_2_DEPS, **overrides),
    )


CELL_2_HANDOFF_DEPS = second_cell_dependencies()
CELL_2_HANDOFF = handoff(
    deps=CELL_2_HANDOFF_DEPS,
    active=H1_CELL_2,
    granted=AUTH_CELL_2,
    column_id=COLUMN_2["column_id"],
    candidate_decision_id=CANDIDATE_2["candidate_decision_id"],
)
