# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Hypothesis Attempt v1 Test Support"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.HypothesisAttemptV1TestSupport"
# FilePath: "tests/e3/hypothesis_attempt_v1_test_support.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-27"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Shared Attempt Event fixtures: the authorized H1 and H2 readings a terminal run names,
#   fixed UUIDv7 run ids, and the eleven dependency classes each event is certified against.
#   Not collected by pytest; no test classes or functions.
# Version: "0.1.0"
# DocID: "065d8b485310a6f15d67baceff82665489ea8079f6c368874ab1294ea198166b"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.HypothesisAttemptV1", "E3.LlmacContracts.HypothesisV1", "E3.LlmacContracts.HypothesisV1TestSupport"]
# DependsOn: []
# ---

"""Imported relatively so no test depends on sys.path shape; not named test_* so pytest
does not collect it as a module of its own.
"""

from Gepetto.E3.llmac.contracts import hypothesis_attempt_v1 as ha
from Gepetto.E3.llmac.contracts import hypothesis_v1 as hy

from .hypothesis_v1_test_support import (
    H1,
    H2,
    PREPARED_PROFILE,
    RETRY_PROFILE,
    authorization,
    dependencies as hypothesis_dependencies,
)

# `None` is a legal field value here, so it cannot double as "use the default".
DEFAULT = object()

# Literal UUIDv7 values: identity.run_event_id() is a clock read, and a fixture that moves
# between runs cannot state an expected attempt_event_id.
RUN_EVENT = "0197c4c0-1e00-7c3a-8f21-9b6d4e0a1c55"
OTHER_RUN_EVENT = "0197c4c0-2f00-7d4b-9032-ac7e5f1b2d66"

AUTH_H1 = authorization()
AUTH_H2 = authorization(record=H2, profile=RETRY_PROFILE)


def dependencies(*, record=None, **overrides):
    """The eleven record classes an attempt event is certified against."""
    subject = H1 if record is None else record
    first = subject["ordinal"] == hy.ORDINAL_FIRST
    block = dict(hypothesis_dependencies())
    block["hypothesis"] = subject
    block["authorization"] = AUTH_H1 if first else AUTH_H2
    block["profile"] = PREPARED_PROFILE if first else RETRY_PROFILE
    block.update(overrides)
    return block


def attempt_draft(
    *,
    record=None,
    ran=None,
    granted=None,
    disposition=ha.CAUSAL_ATTEMPT,
    failure_class=DEFAULT,
    run_event_id=RUN_EVENT,
    **overrides,
):
    """`ran` is the Profile Record the run started from, `granted` its Authorization."""
    subject = H1 if record is None else record
    first = subject["ordinal"] == hy.ORDINAL_FIRST
    ran = (PREPARED_PROFILE if first else RETRY_PROFILE) if ran is None else ran
    granted = (AUTH_H1 if first else AUTH_H2) if granted is None else granted
    draft = {
        "attempt_event_schema_version": ha.ATTEMPT_EVENT_SCHEMA_VERSION,
        "cell_id": subject["cell_id"],
        "run_event_id": run_event_id,
        "hypothesis_id": subject["hypothesis_id"],
        "hypothesis_ref": subject[ha.RECORD_DIGEST_FIELD],
        "hypothesis_authorization_ref": granted[ha.RECORD_DIGEST_FIELD],
        "profile_record_id": ran["profile_record_id"],
        "startup_profile_hash": ran["startup_profile_hash"],
        "ordinal": subject["ordinal"],
        "disposition": disposition,
        "failure_class": None if failure_class is DEFAULT else failure_class,
        "occurred_at": "2026-07-27T10:15:00Z",
    }
    draft.update(overrides)
    return draft


def stamp(draft):
    """Both stamps, no certification: a hand-built record must be able to be structurally
    perfect and still refused by the dependency binding."""
    sealed = dict(draft)
    sealed[ha.ATTEMPT_EVENT_ID_FIELD] = None
    sealed[ha.RECORD_DIGEST_FIELD] = None
    sealed[ha.ATTEMPT_EVENT_ID_FIELD] = ha.compute_attempt_event_id(sealed)
    sealed[ha.RECORD_DIGEST_FIELD] = ha.compute_record_digest(sealed)
    return sealed


def attempt(*, record=None, deps=None, **kwargs):
    """Draft fields go in as keywords; dependency overrides go in as `deps` — `profile` and
    `authorization` name both a draft field and a dependency class, so they cannot share a
    namespace here."""
    return ha.seal_hypothesis_attempt(
        attempt_draft(record=record, **kwargs), **dependencies(record=record, **(deps or {}))
    )


CAUSAL_H1 = attempt()
BLOCKED_H1 = attempt(
    disposition=ha.BLOCKED_ENVIRONMENT, run_event_id=OTHER_RUN_EVENT
)
