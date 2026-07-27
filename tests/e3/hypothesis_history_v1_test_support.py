# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Hypothesis History v1 Test Support"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.HypothesisHistoryV1TestSupport"
# FilePath: "tests/e3/hypothesis_history_v1_test_support.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-27"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   One cell's whole campaign as fixtures: three profiles, the H1/H2/H3 chain each answering
#   the causal event before it, a four-reading ordinal-1 chain with its own grant lineage,
#   and a deps builder that supplies exactly the records named. Not collected by pytest.
# Version: "0.2.0"
# DocID: "c8f91207ffe1acda4139996ec342c71f3f2d0b02d4eaa03faf66efaa7c511eb8"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.HypothesisHistoryV1", "E3.LlmacContracts.HypothesisAttemptV1", "E3.LlmacContracts.HypothesisV1", "E3.LlmacContracts.HypothesisV1TestSupport", "E3.LlmacContracts.CampaignCellV1TestSupport", "E3.LlmacContracts.HarvestPreparationV1TestSupport"]
# DependsOn: []
# ---

"""Imported relatively so no test depends on sys.path shape; not named test_* so pytest
does not collect it as a module of its own.
"""

from Gepetto.E3.llmac.contracts import hypothesis_attempt_v1 as ha
from Gepetto.E3.llmac.contracts import hypothesis_v1 as hy
from Gepetto.E3.llmac.contracts import profile_v1 as pf

from .campaign_cell_v1_test_support import RETRY_GMU, RETRY_PATH, blocked_cell
from .harvest_preparation_v1_test_support import runtime_target
from .hypothesis_v1_test_support import (
    PREPARED_PROFILE,
    RETRY_PROFILE,
    authorization,
    cell,
    dependencies as hypothesis_dependencies,
    hypothesis,
    hypothesis_draft,
    profile_at,
    stamp,
)

# `None` is a legal field value here, so it cannot double as "use the default".
DEFAULT = object()

# Literal UUIDv7s: identity.run_event_id() reads the clock, and a fixture that moves between
# runs cannot state an expected attempt_event_id.
RUN_1 = "0197c4c0-1e00-7c3a-8f21-9b6d4e0a1c01"
RUN_2 = "0197c4c0-2e00-7c3a-8f21-9b6d4e0a1c02"
RUN_3 = "0197c4c0-3e00-7c3a-8f21-9b6d4e0a1c03"
RUN_4 = "0197c4c0-4e00-7c3a-8f21-9b6d4e0a1c04"
RUN_5 = "0197c4c0-5e00-7c3a-8f21-9b6d4e0a1c05"

THIRD_GMU = 0.75
OOM = "OOM"

PROFILE_1 = PREPARED_PROFILE
PROFILE_2 = RETRY_PROFILE
PROFILE_3 = profile_at(THIRD_GMU)

# A different cell identity: both halves of the variant axis move, or the cell refuses itself.
OTHER_CELL = blocked_cell(
    profile_variant="vision", runtime_target=runtime_target(variant="vision")
)


def cell_dependencies(**overrides):
    """The eight classes an attempt event needs beyond its own hypothesis/auth/profile."""
    block = {
        name: value for name, value in hypothesis_dependencies().items() if name != "profile"
    }
    block.update(overrides)
    return block


def event(
    *,
    record,
    ran,
    granted,
    run_event_id,
    occurred_at,
    disposition=ha.CAUSAL_ATTEMPT,
    failure_class=DEFAULT,
    deps=None,
    **overrides,
):
    draft = {
        "attempt_event_schema_version": ha.ATTEMPT_EVENT_SCHEMA_VERSION,
        "cell_id": record["cell_id"],
        "run_event_id": run_event_id,
        "hypothesis_id": record["hypothesis_id"],
        "hypothesis_ref": record[hy.RECORD_DIGEST_FIELD],
        "hypothesis_authorization_ref": granted[hy.RECORD_DIGEST_FIELD],
        "profile_record_id": ran[pf.PROFILE_RECORD_ID_FIELD],
        "startup_profile_hash": ran[pf.STARTUP_HASH_FIELD],
        "ordinal": record["ordinal"],
        "disposition": disposition,
        "failure_class": None if failure_class is DEFAULT else failure_class,
        "occurred_at": occurred_at,
    }
    draft.update(overrides)
    return ha.seal_hypothesis_attempt(
        draft,
        hypothesis=record,
        authorization=granted,
        profile=ran,
        **cell_dependencies(**(deps or {})),
    )


# --------------------------------------------------------------- the campaign
H1 = hypothesis()
AUTH_1 = authorization(record=H1, authorized_at="2026-07-27T09:00:00Z")

E1_BLOCKED = event(
    record=H1,
    ran=PROFILE_1,
    granted=AUTH_1,
    run_event_id=RUN_1,
    occurred_at="2026-07-27T09:30:00Z",
    disposition=ha.BLOCKED_ENVIRONMENT,
)
E1_CAUSAL = event(
    record=H1,
    ran=PROFILE_1,
    granted=AUTH_1,
    run_event_id=RUN_2,
    occurred_at="2026-07-27T10:00:00Z",
    failure_class=OOM,
)


def retry(*, ordinal, answering, ran, value, **overrides):
    """A retry names the exact causal event it answers and the one path it moves."""
    block = {
        "ordinal": ordinal,
        "profile": ran,
        "startup_profile_hash": ran[pf.STARTUP_HASH_FIELD],
        "observed_problem_ref": answering[ha.RECORD_DIGEST_FIELD],
        "failure_class": answering["failure_class"],
        "load_bearing_change": {RETRY_PATH: {"mode": "EXPLICIT", "value": value}},
    }
    block.update(overrides)
    return hypothesis(**block)


H2 = retry(ordinal=2, answering=E1_CAUSAL, ran=PROFILE_2, value=RETRY_GMU)
AUTH_2 = authorization(
    record=H2, profile=PROFILE_2, authorized_at="2026-07-27T10:30:00Z"
)
E2_CAUSAL = event(
    record=H2,
    ran=PROFILE_2,
    granted=AUTH_2,
    run_event_id=RUN_3,
    occurred_at="2026-07-27T11:00:00Z",
    failure_class=OOM,
)

# The cell carries no option at this value, so H3 is eligible only through its evidence.
H3 = retry(ordinal=3, answering=E2_CAUSAL, ran=PROFILE_3, value=THIRD_GMU)
AUTH_3 = authorization(
    record=H3, profile=PROFILE_3, authorized_at="2026-07-27T11:30:00Z"
)
E3_CAUSAL = event(
    record=H3,
    ran=PROFILE_3,
    granted=AUTH_3,
    run_event_id=RUN_4,
    occurred_at="2026-07-27T12:00:00Z",
    failure_class="TIMEOUT",
)

# One catalog per class. A history is a set of readings, so the collections are derived from
# the readings a test names — the events only decide which readings are implied.
HYPOTHESES: dict = {}
GRANTS: dict = {}
PROFILES: dict = {}


def register(record, ran, granted):
    """Every reading history may see is exactly one hypothesis, its profile and its grant."""
    HYPOTHESES[record[hy.RECORD_DIGEST_FIELD]] = record
    PROFILES[ran[pf.STARTUP_HASH_FIELD]] = ran
    GRANTS[record[hy.RECORD_DIGEST_FIELD]] = granted
    return granted


register(H1, PROFILE_1, AUTH_1)
register(H2, PROFILE_2, AUTH_2)
register(H3, PROFILE_3, AUTH_3)


def _dedupe(records):
    seen = []
    for record in records:
        if record not in seen:
            seen.append(record)
    return seen


def dependencies(events=(), *, readings=(), **overrides):
    """The readings these events name, plus any authorized-but-unattempted reading, and
    exactly the grants and profiles those readings need. Anything else is an extra."""
    named = _dedupe(
        [HYPOTHESES[entry["hypothesis_ref"]] for entry in events] + list(readings)
    )
    block = cell_dependencies()
    block["hypotheses"] = named
    block["authorizations"] = [GRANTS[record[hy.RECORD_DIGEST_FIELD]] for record in named]
    block["profiles"] = _dedupe(
        PROFILES[record["startup_profile_hash"]] for record in named
    )
    block.update(overrides)
    return block


FULL_HISTORY = [E1_BLOCKED, E1_CAUSAL, E2_CAUSAL, E3_CAUSAL]
OPENING = [E1_BLOCKED, E1_CAUSAL]

# --------------------------------------------------------------- successor chain
# Two readings of ordinal 1, nothing attempted yet. Both must be declared by the cell they
# are certified against, so the chain gets its own cell — same identity, other content.
# Distinct prose keeps this out of H1's identity as a reading: an identical draft would be
# the same record, and the two chains would then share a grant.
H1_FIRST = stamp(hypothesis_draft(falsifiable_hypothesis="the opening claim a chain replaces"))
H1_SECOND = stamp(
    hypothesis_draft(
        supersedes=H1_FIRST[hy.RECORD_DIGEST_FIELD],
        falsifiable_hypothesis="a sharper reading of the same opening test",
    )
)
H1_UNLINKED = stamp(
    hypothesis_draft(falsifiable_hypothesis="an opening claim that names no predecessor")
)
# Supersedes the root rather than the terminal reading: a fork, not a replacement.
H1_FORK = stamp(
    hypothesis_draft(
        supersedes=H1_FIRST[hy.RECORD_DIGEST_FIELD],
        falsifiable_hypothesis="an opening claim that replaces an already-replaced reading",
    )
)
CHAIN_READINGS = (H1_FIRST, H1_SECOND, H1_UNLINKED, H1_FORK)
CHAIN_CELL = cell(
    hypothesis_refs=sorted(record[hy.RECORD_DIGEST_FIELD] for record in CHAIN_READINGS)
)

# Every reading of one ordinal shares a hypothesis_id, so all their grants share one
# authorization identity and must form one lineage. The root grants the root reading; each
# later grant supersedes the one before it and is stamped after it.
CHAIN_ROOT_GRANT = register(
    H1_FIRST,
    PROFILE_1,
    authorization(record=H1_FIRST, cell=CHAIN_CELL, authorized_at="2026-07-27T08:00:00Z"),
)


def chain_grant(record, *, at, supersedes=None):
    return register(
        record,
        PROFILE_1,
        authorization(
            record=record,
            cell=CHAIN_CELL,
            authorized_at=at,
            supersedes=CHAIN_ROOT_GRANT[hy.RECORD_DIGEST_FIELD]
            if supersedes is None
            else supersedes,
        ),
    )


CHAIN_AUTH = {
    H1_FIRST[hy.RECORD_DIGEST_FIELD]: CHAIN_ROOT_GRANT,
    H1_SECOND[hy.RECORD_DIGEST_FIELD]: chain_grant(
        H1_SECOND, at="2026-07-27T08:20:00Z"
    ),
    H1_UNLINKED[hy.RECORD_DIGEST_FIELD]: chain_grant(
        H1_UNLINKED, at="2026-07-27T08:00:00Z"
    ),
    H1_FORK[hy.RECORD_DIGEST_FIELD]: chain_grant(H1_FORK, at="2026-07-27T08:00:00Z"),
}


def chain_event(record, *, run_event_id, occurred_at, **overrides):
    return event(
        record=record,
        ran=PROFILE_1,
        granted=CHAIN_AUTH[record[hy.RECORD_DIGEST_FIELD]],
        run_event_id=run_event_id,
        occurred_at=occurred_at,
        deps={"cell": CHAIN_CELL},
        **overrides,
    )


def chain_dependencies(events, **overrides):
    return dependencies(events, cell=CHAIN_CELL, **overrides)


# A retry reading whose supersedes points at an ordinal-1 reading: a real digest, in the same
# cell, in the wrong lineage.
CROSS_ORDINAL = retry(
    ordinal=2,
    answering=E1_CAUSAL,
    ran=PROFILE_2,
    value=RETRY_GMU,
    supersedes=H1_FIRST[hy.RECORD_DIGEST_FIELD],
    cell=CHAIN_CELL,
)
register(
    CROSS_ORDINAL,
    PROFILE_2,
    authorization(
        record=CROSS_ORDINAL,
        profile=PROFILE_2,
        cell=CHAIN_CELL,
        authorized_at="2026-07-27T10:30:00Z",
    ),
)


# --------------------------------------------------------------- retry variants
def authorized_retry(record, *, ran, at="2026-07-27T10:30:00Z"):
    """A retry and its operator grant, both resolvable from the reading."""
    return register(record, ran, authorization(record=record, profile=ran, authorized_at=at))


def retry_event(record, granted, ran, *, run_event_id=RUN_3, occurred_at="2026-07-27T11:00:00Z"):
    return event(
        record=record,
        ran=ran,
        granted=granted,
        run_event_id=run_event_id,
        occurred_at=occurred_at,
        failure_class=OOM,
    )


# Two paths move at once: the parameter this retry claims, and the cache the binding points
# at. Neither is a frozen identity axis, so only the history diff can catch the second.
TWO_PATH_PROFILE = profile_at(
    RETRY_GMU,
    config={
        "model_binding": {
            "artifact_identity": PROFILE_1["profile_scope"]["artifact_identity"],
            "quantization_build": "NVFP4",
            "binding_kind": "hf_snapshot",
            "logical_reference": "cache:gemma-4-31b-it-nvfp4-relocated",
        }
    },
)
