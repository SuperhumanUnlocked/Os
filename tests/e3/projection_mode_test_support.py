# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Projection Mode Test Support"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.ProjectionModeTestSupport"
# FilePath: "tests/e3/projection_mode_test_support.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-08-01"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   One valid event per admitted class, the append helper that gives each family its own
#   authority and operation-id rule, and the ordering a fixture needs. Not collected by
#   pytest; contains no test classes or functions.
# Version: "0.1.0"
# DocID: "e3-llmac-projection-mode-test-support-001"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.LLMAC.Ledger"]
# DependsOn: []
# ---

"""The mode estate and the taxonomy estate both need a valid event of every class, and a
collected module may not import another collected module -- so the fixtures live here.

Each entry pairs a payload with the projection tables that appending it must touch. The table
sets are read off the payloads rather than off the mode: a mode that silently changed what
projects would otherwise still pass.
"""

from Gepetto.E3.llmac.contracts import launch_admission_v1 as la
from Gepetto.E3.llmac.ledger import connection as cx
from Gepetto.E3.llmac.ledger import events as ev
from Gepetto.E3.llmac.ledger import writer

from . import campaign_cell_v1_test_support as cellsup
from . import campaign_preparation_v1_test_support as prepsup
from . import hypothesis_attempt_v1_test_support as attsup
from . import hypothesis_v1_test_support as hysup
from . import ledger_test_support as lts
from . import window_handoff_v1_test_support as whsup

# A command needs its operation_id to BE its command_id, which is what `_command_row` checks.
CAMPAIGN_COMMAND_ID = "cmd-modes-1"

RUN_ID = "0197c4c0-3a00-7e5c-a143-bd8f601c3e77"


def event_count(db):
    with cx.read_session(db) as conn:
        return conn.execute("SELECT COUNT(*) c FROM events").fetchone()["c"]


def accepted_payload():
    return {
        "command_id": CAMPAIGN_COMMAND_ID,
        "command_digest": "a" * 64,
        "command_schema_version": 1,
        "command_type": "SEAL_COLUMN",
        "target_kind": "COLUMN",
        "target_id": "c" * 64,
        "authority_ref": {"kind": "OPERATOR", "id": "mirko"},
        "preconditions": [
            {"name": "COLUMN_ABSENT", "as_read": None, "input_event_digest": None}
        ],
        "accepted_at": "2026-08-01T10:00:00Z",
    }


def terminated_payload(accepted_ref):
    return {
        "command_id": CAMPAIGN_COMMAND_ID,
        "accepted_event_ref": accepted_ref,
        "outcome": "COMPLETED",
        "refusal_reason": None,
        "produced": [],
        "terminated_at": "2026-08-01T10:00:05Z",
    }


def admission_record():
    return la.seal_admission(
        {
            "admission_schema_version": la.ADMISSION_SCHEMA_VERSION,
            la.HANDOFF_REF_FIELD: whsup.ROOT_A[la.RECORD_DIGEST_FIELD],
            la.RECORD_DIGEST_FIELD: None,
            "cell_id": whsup.ROOT_A["cell_id"],
            "visit": whsup.ROOT_A["visit"],
            "catalog_resolution_event_ref": "d" * 64,
            "descriptor_event_ref": "e" * 64,
            "observation_event_ref": "f" * 64,
            "requested_by_authority_ref": {"kind": "OPERATOR", "id": "operator:mirko"},
            "computed_by": {"consumer": "llmac-window-consumer", "rule_version": "v1"},
            "artifact_generation_admissible": True,
            "live_start_admissible": True,
            "refusal_reasons": [],
            "computed_at": "2026-08-01T12:00:00Z",
        }
    )


CLASS_FIXTURES = (
    (ev.CLASS_SPECIFICATION_AUTHORIZED, lts.specification_payload, {"devices"}),
    (ev.CLASS_SOURCE_FACT_INGESTED, lts.source_fact_payload, {"source_artifacts"}),
    (
        ev.CLASS_RUN_RECORDED,
        lambda: lts.run_payload(RUN_ID),
        {"runs", "subjects", "campaigns", "run_observations", "devices"},
    ),
    (
        ev.CLASS_EXTRACTION_CORRECTED,
        lambda: lts.correction_payload(RUN_ID),
        {"run_observations"},
    ),
    (
        ev.CLASS_INTERPRETATION_ADDED,
        lambda: lts.overlay_payload(RUN_ID, overlay_kind=ev.OVERLAY_IDENTITY_MIGRATION),
        {"overlay_records"},
    ),
    (
        ev.CLASS_RECLASSIFICATION_AUTHORIZED,
        lambda: lts.overlay_payload(RUN_ID),
        {"overlay_records"},
    ),
    (ev.CLASS_RETENTION_RECORDED, lts.retention_payload, {"overlay_records"}),
    (ev.CLASS_CAMPAIGN_COLUMN_SEALED, prepsup.column, {"campaign_columns"}),
    (
        ev.CLASS_CANDIDATE_DECISION_SEALED,
        prepsup.candidate,
        {"campaign_candidate_decisions"},
    ),
    (ev.CLASS_CAMPAIGN_CELL_SEALED, cellsup.cell, {"campaign_cells"}),
    (ev.CLASS_HYPOTHESIS_SEALED, lambda: hysup.H1, {"campaign_hypotheses"}),
    (
        ev.CLASS_HYPOTHESIS_AUTHORIZATION_SEALED,
        lambda: attsup.AUTH_H1,
        {"campaign_hypothesis_authorizations"},
    ),
    (ev.CLASS_HYPOTHESIS_ATTEMPT_SEALED, attsup.attempt, {"campaign_attempts"}),
    (ev.CLASS_WINDOW_HANDOFF_SEALED, lambda: whsup.ROOT_A, {"campaign_handoffs"}),
    (ev.CLASS_LAUNCH_ADMISSION_SEALED, admission_record, {"campaign_launch_admissions"}),
    (
        ev.CLASS_CAMPAIGN_COMMAND_ACCEPTED,
        accepted_payload,
        {"campaign_commands_accepted"},
    ),
)

FIXTURED_CLASSES = {cls for cls, _p, _t in CLASS_FIXTURES} | {
    ev.CLASS_CAMPAIGN_COMMAND_TERMINATED
}

# An authorization resolves its ordinal from the hypothesis row inside the same transaction, so
# it cannot be the first event in a ledger. The only ordering the fixtures need.
PREREQUISITES = {
    ev.CLASS_HYPOTHESIS_AUTHORIZATION_SEALED: (
        (ev.CLASS_HYPOTHESIS_SEALED, lambda: hysup.H1),
    ),
}


def authority_of(event_class):
    if event_class in ev.CAMPAIGN_CLASSES:
        return ev.CAMPAIGN_SEAL_AUTHORITY
    return lts.AUTHORITY_BY_CLASS[event_class]


def operation_id_of(event_class):
    """None where the class forbids one, so a caller can splat this without branching."""
    if event_class in ev.CAMPAIGN_COMMAND_CLASSES:
        return CAMPAIGN_COMMAND_ID
    if event_class not in ev.OPERATION_ID_MANDATORY:
        return None
    if event_class in ev.CAMPAIGN_CLASSES:
        return f"op-{event_class.lower()}"
    return "op-1"


def build(event_class, payload):
    operation_id = operation_id_of(event_class)
    return ev.build_event(
        event_class=event_class,
        authority_ref=authority_of(event_class),
        payload=payload,
        **({} if operation_id is None else {"operation_id": operation_id}),
    )


def append(db, event_class, payload):
    """One append with the class's own authority and operation-id rule."""
    if event_class in ev.CAMPAIGN_CLASSES:
        return writer.append_event(
            db,
            event_class=event_class,
            authority_ref=ev.CAMPAIGN_SEAL_AUTHORITY,
            payload=payload,
            operation_id=operation_id_of(event_class),
            recorded_at="2026-08-01T10:00:00+00:00",
        )
    return lts.append(db, event_class, payload)
