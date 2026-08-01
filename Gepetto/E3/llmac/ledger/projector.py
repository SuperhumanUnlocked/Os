# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Ledger Projector"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "Gepetto.E3.LLMAC.Ledger"
# FilePath: "Gepetto/E3/llmac/ledger/projector.py"
# Layer: "Domain"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-30"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The canonical event -> projection-row mapping, the closed projection-mode vocabulary that
#   makes an empty result legal or fatal, the row-level SQL for the authoritative tables, and
#   the two-database rebuild contract: replay a live ledger into a fresh scratch database and
#   prove parity there. Never rebuilds in place.
# Version: "0.1.0"
# DocID: "e3-llmac-ledger-projector-001"
# Visibility: "Visible"
# Calls: ["E3.Llmac.Identity", "E3.Llmac.Validity"]
# DependsOn: []
# ---

"""One projector version governs the whole database, so a projection row is only ever as
trustworthy as the version that wrote it. That version is stored in `ledger_meta`, checked
before any write, and bumping it is a migration plus a full rebuild -- never an edit to the
logic below with the old rows left in place.

Rebuild is a two-database operation on purpose. The live ledger opens read-only and stays the
event source; a fresh `.scratch.db` receives the replay; parity is proven there. A projector
that could write the database it is verifying could not verify it.

ROW SQL LIVES HERE, including the `events` row: an event row is the first projection of an
event, and splitting the INSERT statements across two modules would give the schema two owners.
`writer.append_event` remains the sole production append path -- it owns validation, the
transaction and duplicate detection, and calls into this module for the rows.

DISPATCH IS MODE-DRIVEN AND FAIL-CLOSED. Every admitted class declares one projection mode, and
the mode is the only thing that says whether producing no row is correct or catastrophic. An
empty result is legal for a catalog entry a view reads off the spine, and is an invisible event
for a sealed record -- so the class declares which it is instead of falling through.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from Gepetto.E3.llmac.identity import canonical_bytes, validate_run_event_id
from Gepetto.E3.llmac.ledger import connection as conn_mod
from Gepetto.E3.llmac.ledger import events as ev
from Gepetto.E3.llmac.validity import RUN_VALIDITY

PROJECTION_SCHEMA_VERSION = 4
META_KEY_PROJECTION_VERSION = "projection_schema_version"

PROJECTION_TABLES = conn_mod.PROJECTION_TABLES
AUTHORITATIVE_TABLES = conn_mod.AUTHORITATIVE_TABLES

# How many differing rows a parity report carries per table; the count is always exact.
DIFFERENCE_SAMPLE = 10


class ProjectorError(RuntimeError):
    """A projection could not be derived, written or verified.

    Raised bare, it means the EVENT is wrong: a payload the row builders refuse. That is a
    business refusal, and it will be refused identically on every retry.
    """


class ProjectorDefect(ProjectorError):
    """This code or this database is wrong, not the event.

    The separating question is whether the same call succeeds after a fix. A missing
    registration or a schema behind the code does; a malformed record does not. Callers that
    close work over a refusal must let a defect through instead -- closing a command over a
    defect records a business outcome that never happened.
    """


class ProjectionModeError(ProjectorDefect):
    """A class carries no projection mode, or does not satisfy the one it carries."""


# ==========================================================================
# Field readers
# ==========================================================================


def _fail(message: str) -> None:
    raise ProjectorError(message)


def _reject_unknown(block: dict, allowed: tuple[str, ...], label: str) -> None:
    """A misspelled key in a reserved block is a silently dropped fact otherwise."""
    unknown = sorted(set(block) - set(allowed))
    if unknown:
        _fail(f"{label} carries unknown key(s) {', '.join(unknown)}; allowed: {allowed}")


def _req_str(block: dict, key: str, label: str) -> str:
    value = block.get(key)
    if not isinstance(value, str) or not value:
        _fail(f"{label}.{key} must be a non-empty string, got {value!r}")
    return value  # type: ignore[return-value]


def _opt_str(block: dict, key: str, label: str) -> str | None:
    if key not in block:
        return None
    value = block[key]
    if not isinstance(value, str) or not value:
        _fail(f"{label}.{key} must be a non-empty string when present, got {value!r}")
    return value  # type: ignore[return-value]


def _req_digest(block: dict, key: str, label: str) -> str:
    return ev.validate_digest_ref(block.get(key), label=f"{label}.{key}")


def _opt_digest(block: dict, key: str, label: str) -> str | None:
    if key not in block:
        return None
    return ev.validate_digest_ref(block[key], label=f"{label}.{key}")


def _opt_int(block: dict, key: str, label: str, *, minimum: int | None = None) -> int | None:
    if key not in block:
        return None
    value = block[key]
    if not isinstance(value, int) or isinstance(value, bool):
        _fail(f"{label}.{key} must be an int when present, got {value!r}")
    if minimum is not None and value < minimum:  # type: ignore[operator]
        _fail(f"{label}.{key} must be >= {minimum}, got {value!r}")
    return value  # type: ignore[return-value]


def _req_bool(block: dict, key: str, label: str) -> bool:
    value = block.get(key)
    if not isinstance(value, bool):
        _fail(f"{label}.{key} must be a bool, got {value!r}")
    return value  # type: ignore[return-value]


def _req_choice(block: dict, key: str, label: str, allowed: tuple[str, ...]) -> str:
    value = _req_str(block, key, label)
    if value not in allowed:
        _fail(f"{label}.{key} must be one of {allowed}, got {value!r}")
    return value


def _opt_choice(
    block: dict, key: str, label: str, allowed: tuple[str, ...]
) -> str | None:
    if key not in block:
        return None
    return _req_choice(block, key, label, allowed)


def _canonical_json(value: object, label: str, *, allow_nulls: bool = False) -> str:
    """Every structured column holds the one canonical form, so byte comparison is meaningful.

    `allow_nulls` follows the payload's own class rule: a campaign record states absence with
    an explicit null, so rejecting it here would contradict the payload it came from.
    """
    if not allow_nulls:
        ev.reject_nulls(value, label)
    try:
        return canonical_bytes(value).decode("utf-8")
    except Exception as exc:  # noqa: BLE001 - canonicalization refusals are all fatal here
        raise ProjectorError(f"{label} is not canonicalizable: {exc}") from exc


def _req_mapping(block: dict, key: str, label: str) -> dict:
    value = block.get(key)
    if not isinstance(value, dict) or not value:
        _fail(f"{label}.{key} must be a non-empty mapping, got {value!r}")
    return value  # type: ignore[return-value]


# ==========================================================================
# Row builders
# ==========================================================================

# A descriptor that cannot be reconstructed is recorded as absent with a reason,
# never as a guess: a fabricated descriptor would contradict the id it is keyed on.
DESCRIPTOR_ABSENCE_REASONS = ("NOT_RECONSTRUCTABLE",)

_SUBJECT_KEYS = (
    "subject_id",
    "subject_descriptor",
    "descriptor_absence_reason",
    "device_id",
    "startup_profile_hash",
)
_SUBJECT_SNAPSHOT_KEYS = ("subject_id", "snapshot", "captured_at")
_CAMPAIGN_KEYS = (
    "campaign_id",
    "subject_id",
    "suite_version",
    "capability_pack",
    "sampling_regime",
    "campaign_descriptor",
)
_RUN_KEYS = (
    "run_event_id",
    "run_spec_id",
    "campaign_id",
    "subject_id",
    "device_id",
    "run_state",
    "run_validity",
    "invalid_reasons",
    "attempt",
    "started_at",
    "completed_at",
    "device_descriptor_digest",
    "device_observation_digest",
    "evidence_bundle_ref",
    "legacy_campaign_ref",
)
_OBSERVATION_KEYS = ("observation_key", "value", "unit", "observed_at")
_SOURCE_ARTIFACT_KEYS = (
    "artifact_ref",
    "artifact_kind",
    "content_digest",
    "aggregate_digest",
    "byte_size",
    "file_count",
    "provenance_status",
    "evidence_eligible",
    "ingest_disposition",
    "manifest_ref",
)
_DEVICE_KEYS = (
    "device_id",
    "device_class",
    "hardware_profile_hash",
    "device_descriptor_ref",
    "device_descriptor_digest",
    "device_observation_digest",
)
_OVERLAY_KEYS = (
    "overlay_kind",
    "target_kind",
    "target_ref",
    "prior_reading",
    "new_reading",
    "rationale",
)


def _subject_row(block: dict) -> dict:
    label = "payload.subject"
    _reject_unknown(block, _SUBJECT_KEYS, label)
    has_descriptor = "subject_descriptor" in block
    reason = _opt_choice(
        block, "descriptor_absence_reason", label, DESCRIPTOR_ABSENCE_REASONS
    )
    if has_descriptor == (reason is not None):
        _fail(
            f"{label} must carry either a subject_descriptor or a "
            f"descriptor_absence_reason, never both and never neither"
        )
    return {
        "subject_id": _req_digest(block, "subject_id", label),
        "subject_descriptor": (
            _canonical_json(
                _req_mapping(block, "subject_descriptor", label),
                f"{label}.subject_descriptor",
            )
            if has_descriptor
            else None
        ),
        "descriptor_absence_reason": reason,
        "device_id": _opt_str(block, "device_id", label),
        "startup_profile_hash": _opt_str(block, "startup_profile_hash", label),
    }


def _subject_snapshot_row(block: dict) -> dict:
    label = "payload.subject_snapshot"
    _reject_unknown(block, _SUBJECT_SNAPSHOT_KEYS, label)
    snapshot = _req_mapping(block, "snapshot", label)
    canonical = _canonical_json(snapshot, f"{label}.snapshot")
    return {
        "subject_id": _req_digest(block, "subject_id", label),
        # Derived, never supplied: a caller-stated snapshot digest could disagree
        # with the snapshot it names.
        "snapshot_digest": hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
        "snapshot": canonical,
        "captured_at": _opt_str(block, "captured_at", label),
    }


def _campaign_row(block: dict) -> dict:
    label = "payload.campaign"
    _reject_unknown(block, _CAMPAIGN_KEYS, label)
    return {
        "campaign_id": _req_digest(block, "campaign_id", label),
        "subject_id": _req_digest(block, "subject_id", label),
        "suite_version": _opt_str(block, "suite_version", label),
        "capability_pack": _opt_str(block, "capability_pack", label),
        "sampling_regime": _opt_str(block, "sampling_regime", label),
        "campaign_descriptor": _canonical_json(
            _req_mapping(block, "campaign_descriptor", label),
            f"{label}.campaign_descriptor",
        ),
    }


def _run_row(block: dict) -> dict:
    label = "payload.run"
    _reject_unknown(block, _RUN_KEYS, label)
    reasons = block.get("invalid_reasons")
    if reasons is not None and (
        not isinstance(reasons, list) or any(not isinstance(r, str) for r in reasons)
    ):
        _fail(f"{label}.invalid_reasons must be a list of strings, got {reasons!r}")
    return {
        "run_event_id": validate_run_event_id(_req_str(block, "run_event_id", label)),
        "run_spec_id": _opt_digest(block, "run_spec_id", label),
        "campaign_id": _opt_digest(block, "campaign_id", label),
        "subject_id": _opt_digest(block, "subject_id", label),
        "device_id": _opt_str(block, "device_id", label),
        "run_state": _req_choice(block, "run_state", label, ev.RUN_STATE_VOCABULARY),
        "run_validity": _opt_choice(block, "run_validity", label, RUN_VALIDITY),
        "invalid_reasons": (
            None if reasons is None else _canonical_json(reasons, f"{label}.invalid_reasons")
        ),
        "attempt": _opt_int(block, "attempt", label, minimum=1),
        "started_at": _opt_str(block, "started_at", label),
        "completed_at": _opt_str(block, "completed_at", label),
        "device_descriptor_digest": _opt_digest(block, "device_descriptor_digest", label),
        "device_observation_digest": _opt_digest(block, "device_observation_digest", label),
        "evidence_bundle_ref": _opt_str(block, "evidence_bundle_ref", label),
        # Provenance only: there is no campaigns row to reference and never will be.
        "legacy_campaign_ref": _opt_str(block, "legacy_campaign_ref", label),
    }


def _observation_value(value: object, label: str) -> tuple[str, str, float | None]:
    """Kind, comparable text and numeric projection -- derived from the value, never declared."""
    if isinstance(value, bool):
        return ev.VALUE_KIND_BOOLEAN, ("true" if value else "false"), float(value)
    if isinstance(value, int):
        return ev.VALUE_KIND_INTEGER, str(value), float(value)
    if isinstance(value, float):
        return ev.VALUE_KIND_REAL, _canonical_json(value, label), value
    if isinstance(value, str):
        return ev.VALUE_KIND_TEXT, value, None
    if isinstance(value, (dict, list)):
        return ev.VALUE_KIND_JSON, _canonical_json(value, label), None
    _fail(f"{label} has no ledger value kind: {type(value).__name__}")
    raise AssertionError  # unreachable; _fail always raises


def _observation_rows(entries: list, run_event_id: str | None) -> list[dict]:
    label = "payload.observations"
    if run_event_id is None:
        _fail(f"{label} needs a run to attach to; no run_event_id was available")
    rows: list[dict] = []
    seen: set[str] = set()
    for index, entry in enumerate(entries):
        entry_label = f"{label}[{index}]"
        _reject_unknown(entry, _OBSERVATION_KEYS, entry_label)
        key = _req_str(entry, "observation_key", entry_label)
        if key in seen:
            _fail(f"{entry_label} repeats observation_key {key!r} within one event")
        seen.add(key)
        if "value" not in entry:
            _fail(f"{entry_label} must carry a value")
        kind, text, number = _observation_value(entry["value"], f"{entry_label}.value")
        rows.append(
            {
                "run_event_id": run_event_id,
                "observation_key": key,
                "value_kind": kind,
                "value_text": text,
                "value_num": number,
                "unit": _opt_str(entry, "unit", entry_label),
                "observed_at": _opt_str(entry, "observed_at", entry_label),
            }
        )
    return rows


def _source_artifact_rows(entries: list) -> list[dict]:
    label = "payload.source_artifacts"
    rows: list[dict] = []
    seen: set[str] = set()
    for index, entry in enumerate(entries):
        entry_label = f"{label}[{index}]"
        _reject_unknown(entry, _SOURCE_ARTIFACT_KEYS, entry_label)
        ref = _req_str(entry, "artifact_ref", entry_label)
        if ref in seen:
            _fail(f"{entry_label} repeats artifact_ref {ref!r} within one event")
        seen.add(ref)
        disposition = _req_choice(
            entry, "ingest_disposition", entry_label, ev.INGEST_DISPOSITIONS
        )
        eligible = _req_bool(entry, "evidence_eligible", entry_label)
        if disposition == ev.DISPOSITION_REGISTER_ONLY and eligible:
            _fail(
                f"{entry_label} is {ev.DISPOSITION_REGISTER_ONLY} and evidence_eligible: "
                f"a registration is not evidence"
            )
        rows.append(
            {
                "artifact_ref": ref,
                "artifact_kind": _req_choice(
                    entry, "artifact_kind", entry_label, ev.ARTIFACT_KINDS
                ),
                "content_digest": _opt_digest(entry, "content_digest", entry_label),
                "aggregate_digest": _opt_digest(entry, "aggregate_digest", entry_label),
                "byte_size": _opt_int(entry, "byte_size", entry_label, minimum=0),
                "file_count": _opt_int(entry, "file_count", entry_label, minimum=0),
                "provenance_status": _req_choice(
                    entry, "provenance_status", entry_label, ev.PROVENANCE_STATUSES
                ),
                "evidence_eligible": 1 if eligible else 0,
                "ingest_disposition": disposition,
                "manifest_ref": _opt_str(entry, "manifest_ref", entry_label),
            }
        )
    return rows


def _device_row(block: dict) -> dict:
    label = "payload.device"
    _reject_unknown(block, _DEVICE_KEYS, label)
    return {
        "device_id": _req_str(block, "device_id", label),
        "device_class": _opt_str(block, "device_class", label),
        "hardware_profile_hash": _opt_str(block, "hardware_profile_hash", label),
        # Which descriptor was authorized, alongside what it froze to: the digest
        # cannot name its entry, and the entry cannot prove its content.
        "device_descriptor_ref": _opt_str(block, "device_descriptor_ref", label),
        "device_descriptor_digest": _opt_digest(block, "device_descriptor_digest", label),
        "device_observation_digest": _opt_digest(block, "device_observation_digest", label),
    }


def _overlay_row(block: dict, event_class: str) -> dict:
    label = "payload.overlay"
    _reject_unknown(block, _OVERLAY_KEYS, label)
    allowed = ev.OVERLAY_KINDS_BY_CLASS.get(event_class, ())
    if not allowed:
        _fail(f"{event_class} may not carry an overlay")
    kind = block.get("overlay_kind", allowed[0])
    if kind not in allowed:
        _fail(
            f"{label}.overlay_kind {kind!r} is not an overlay {event_class} may carry; "
            f"allowed: {allowed}"
        )
    if "new_reading" not in block:
        _fail(f"{label}.new_reading is what the overlay asserts and must be present")
    return {
        "overlay_kind": kind,
        "target_kind": _req_choice(block, "target_kind", label, ev.OVERLAY_TARGET_KINDS),
        "target_ref": _req_str(block, "target_ref", label),
        "prior_reading": (
            None
            if "prior_reading" not in block
            else _canonical_json(block["prior_reading"], f"{label}.prior_reading")
        ),
        "new_reading": _canonical_json(block["new_reading"], f"{label}.new_reading"),
        "rationale": _opt_str(block, "rationale", label),
    }


# ==========================================================================
# Campaign records
# ==========================================================================

# Each class names its owning contract module, the table it projects into, and the
# fields lifted onto the row. The record itself stays the truth; these are its handles.
_CAMPAIGN_SPEC: dict[str, tuple[str, str, tuple[str, ...]]] = {
    ev.CLASS_CAMPAIGN_COLUMN_SEALED: (
        "campaign_preparation_v1", "campaign_columns",
        ("column_id", "record_digest", "column_schema_version", "supersedes", "pass_kind",
         "parent_column_id", "platform_class", "runtime_family", "baseline_runtime_version",
         "baseline_image_digest", "column_verdict", "opened_at"),
    ),
    ev.CLASS_CANDIDATE_DECISION_SEALED: (
        "campaign_preparation_v1", "campaign_candidate_decisions",
        ("candidate_decision_id", "record_digest", "candidate_decision_schema_version",
         "supersedes", "column_id", "platform_class", "profile_variant", "decision"),
    ),
    ev.CLASS_CAMPAIGN_CELL_SEALED: (
        "campaign_cell_v1", "campaign_cells",
        ("cell_id", "record_digest", "cell_schema_version", "supersedes", "column_id",
         "candidate_decision_id", "runtime_target", "profile_variant", "verdict"),
    ),
    ev.CLASS_HYPOTHESIS_SEALED: (
        "hypothesis_v1", "campaign_hypotheses",
        ("hypothesis_id", "record_digest", "hypothesis_schema_version", "supersedes",
         "cell_id", "ordinal", "failure_class", "startup_profile_hash"),
    ),
    ev.CLASS_HYPOTHESIS_AUTHORIZATION_SEALED: (
        "hypothesis_v1", "campaign_hypothesis_authorizations",
        ("hypothesis_authorization_id", "record_digest", "authorization_schema_version",
         "supersedes",
         "hypothesis_id", "hypothesis_ref", "cell_id", "startup_profile_hash",
         "authorized_at"),
    ),
    ev.CLASS_HYPOTHESIS_ATTEMPT_SEALED: (
        "hypothesis_attempt_v1", "campaign_attempts",
        ("attempt_event_id", "record_digest", "attempt_event_schema_version", "cell_id",
         "run_event_id", "hypothesis_id", "profile_record_id", "startup_profile_hash",
         "ordinal", "disposition", "failure_class", "occurred_at"),
    ),
    ev.CLASS_LAUNCH_ADMISSION_SEALED: (
        "launch_admission_v1", "campaign_launch_admissions",
        ("window_handoff_record_digest", "record_digest", "admission_schema_version",
         "cell_id", "visit", "catalog_resolution_event_ref", "descriptor_event_ref",
         "observation_event_ref", "requested_by_authority_ref", "computed_by",
         "artifact_generation_admissible", "live_start_admissible", "refusal_reasons",
         "computed_at"),
    ),
    ev.CLASS_WINDOW_HANDOFF_SEALED: (
        "window_handoff_v1", "campaign_handoffs",
        ("record_digest", "handoff_id", "handoff_schema_version", "column_id", "cell_id",
         "candidate_decision_id", "active_hypothesis_id", "profile_record_id",
         "startup_profile_hash", "catalog_binding_ref", "device_descriptor_ref", "visit"),
    ),
}

# The record is the payload, so a payload that is not the record it claims to be must not
# reach a row. Imported lazily: contracts must not be a hard import of the ledger spine.
def _record_digest_of(module_name: str, record: dict) -> str:
    from importlib import import_module

    module = import_module(f"Gepetto.E3.llmac.contracts.{module_name}")
    return module.compute_record_digest(record)


_COMMAND_SPEC: dict[str, tuple[str, tuple[str, ...]]] = {
    ev.CLASS_CAMPAIGN_COMMAND_ACCEPTED: (
        "campaign_commands_accepted",
        ("command_id", "command_digest", "command_schema_version", "command_type",
         "target_kind", "target_id", "authority_ref", "preconditions", "accepted_at"),
    ),
    ev.CLASS_CAMPAIGN_COMMAND_TERMINATED: (
        "campaign_commands_terminated",
        ("command_id", "accepted_event_ref", "outcome", "refusal_reason", "produced",
         "terminated_at"),
    ),
}


def _command_row(event: ev.LedgerEvent) -> tuple[str, dict]:
    """The command payload is the event's own shape, so there is no record_digest to
    re-verify here -- `command_digest` is the identity the writer compares against."""
    table, fields = _COMMAND_SPEC[event.event_class]
    payload = event.payload
    row = {
        field: _canonical_json(
            payload[field], f"{event.event_class}.{field}", allow_nulls=True)
        if isinstance(payload.get(field), (dict, list)) else payload.get(field)
        for field in fields
    }
    missing = [f for f in ("command_id",) if not row.get(f)]
    if missing:
        raise ProjectorError(
            f"{event.event_class} payload carries no {', '.join(missing)}"
        )
    if row["command_id"] != event.operation_id:
        raise ProjectorError(
            f"{event.event_class} command_id {row['command_id']!r} does not match its "
            f"operation_id {event.operation_id!r}; the command id IS the operation id"
        )
    return table, row


def _campaign_record_row(event: ev.LedgerEvent) -> tuple[str, dict]:
    """Re-verify the contract's own record_digest, then lift the row's handles from it."""
    module_name, table, fields = _CAMPAIGN_SPEC[event.event_class]
    record = event.payload
    claimed = record.get("record_digest")
    if not isinstance(claimed, str) or not claimed:
        raise ProjectorError(
            f"{event.event_class} payload carries no record_digest; the payload must be the "
            f"sealed contract record verbatim"
        )
    try:
        computed = _record_digest_of(module_name, record)
    except Exception as exc:
        raise ProjectorError(
            f"{event.event_class} payload is not a readable {module_name} record: {exc}"
        ) from exc
    if computed != claimed:
        raise ProjectorError(
            f"{event.event_class} record_digest {claimed[:12]} does not reproduce from the "
            f"payload (computed {computed[:12]}); the record was edited after sealing"
        )
    # A structured field lands as the one canonical form, so byte comparison over a
    # projection means the same thing it means over an event.
    row = {
        field: _canonical_json(
            record[field], f"{event.event_class}.{field}", allow_nulls=True)
        if isinstance(record.get(field), (dict, list)) else record.get(field)
        for field in fields
    }
    if event.event_class == ev.CLASS_WINDOW_HANDOFF_SEALED:
        # `supersedes` is the lineage edge; the column says so in the projection's own words.
        row["predecessor_record_digest"] = record.get("supersedes")
    return table, row


def _bind_campaign_context(conn: sqlite3.Connection, rows: dict[str, list[dict]]) -> None:
    """The two rules a single record cannot answer alone, resolved against what is projected.

    Both refuse rather than guess: an out-of-order append is a defect, not a row to repair.
    """
    for row in rows.get("campaign_hypothesis_authorizations", ()):
        found = conn.execute(
            "SELECT cell_id, ordinal FROM campaign_hypotheses WHERE hypothesis_id = ?",
            (row["hypothesis_id"],),
        ).fetchone()
        if found is None:
            raise ProjectorError(
                f"authorization names hypothesis {str(row['hypothesis_id'])[:12]}, which this "
                f"ledger has not recorded; the hypothesis is sealed before its authorization"
            )
        if found["cell_id"] != row["cell_id"]:
            raise ProjectorError(
                f"authorization claims cell {str(row['cell_id'])[:12]} but its hypothesis "
                f"belongs to {str(found['cell_id'])[:12]}"
            )
        row["ordinal"] = found["ordinal"]

    for row in rows.get("campaign_commands_terminated", ()):
        found = conn.execute(
            "SELECT command_digest, origin_event_digest FROM campaign_commands_accepted "
            "WHERE command_id = ?",
            (row["command_id"],),
        ).fetchone()
        if found is None:
            raise ProjectorError(
                f"command {row['command_id']!r} is terminated but this ledger never accepted "
                f"it; the terminal event anchors an accepted command"
            )
        if row["accepted_event_ref"] != found["origin_event_digest"]:
            raise ProjectorError(
                f"command {row['command_id']!r} terminates accepted event "
                f"{str(row['accepted_event_ref'])[:12]}, but this ledger accepted it as "
                f"{str(found['origin_event_digest'])[:12]}"
            )

    for row in rows.get("campaign_handoffs", ()):
        previous = row.get("predecessor_record_digest")
        if previous is None:
            continue
        found = conn.execute(
            "SELECT cell_id, visit FROM campaign_handoffs WHERE record_digest = ?",
            (previous,),
        ).fetchone()
        if found is None:
            raise ProjectorError(
                f"handoff supersedes reading {str(previous)[:12]}, which this ledger does not "
                f"hold; a lineage edge points backwards only"
            )
        if (found["cell_id"], found["visit"]) != (row["cell_id"], row["visit"]):
            raise ProjectorError(
                f"handoff supersedes a reading of {str(found['cell_id'])[:12]}/{found['visit']}, "
                f"not of its own {str(row['cell_id'])[:12]}/{row['visit']} lineage"
            )


# ==========================================================================
# Projection modes
# ==========================================================================

# The closed vocabulary. A mode answers exactly one question -- when is producing no
# projection row correct -- and nothing else routes on it.
MODE_BLOCK_PROJECTION = "BLOCK_PROJECTION"
MODE_SEALED_RECORD = "SEALED_RECORD"
MODE_COMMAND = "COMMAND"
MODE_DIRECT_EVENT_VIEW = "DIRECT_EVENT_VIEW"
MODE_EVENT_ONLY = "EVENT_ONLY"

PROJECTION_MODES = (
    MODE_BLOCK_PROJECTION,
    MODE_SEALED_RECORD,
    MODE_COMMAND,
    MODE_DIRECT_EVENT_VIEW,
    MODE_EVENT_ONLY,
)

# These two carry their whole fact in the row. No row means the fact is unreachable.
ROW_BEARING_MODES = frozenset({MODE_SEALED_RECORD, MODE_COMMAND})

PROJECTION_MODE: dict[str, str] = {
    ev.CLASS_SPECIFICATION_AUTHORIZED: MODE_DIRECT_EVENT_VIEW,
    ev.CLASS_SOURCE_FACT_INGESTED: MODE_BLOCK_PROJECTION,
    ev.CLASS_RUN_RECORDED: MODE_BLOCK_PROJECTION,
    ev.CLASS_EXTRACTION_CORRECTED: MODE_BLOCK_PROJECTION,
    ev.CLASS_INTERPRETATION_ADDED: MODE_BLOCK_PROJECTION,
    ev.CLASS_RECLASSIFICATION_AUTHORIZED: MODE_BLOCK_PROJECTION,
    ev.CLASS_RETENTION_RECORDED: MODE_BLOCK_PROJECTION,
    **{cls: MODE_SEALED_RECORD for cls in ev.CAMPAIGN_RECORD_CLASSES},
    **{cls: MODE_COMMAND for cls in ev.CAMPAIGN_COMMAND_CLASSES},
}

# The spine-reading views a DIRECT_EVENT_VIEW class is read through. `catalog_entries` carries
# the class filter (migration 004); `catalog_entries_latest` derives from it, not from `events`.
DIRECT_EVENT_VIEWS: dict[str, tuple[str, ...]] = {
    ev.CLASS_SPECIFICATION_AUTHORIZED: ("catalog_entries",),
}

# Declaration, not inference: a class reaches EVENT_ONLY by being named here and nowhere else.
# Empty today -- no admitted class records a fact the spine alone carries.
EVENT_ONLY_CLASSES: frozenset[str] = frozenset()


def _require_mode(event_class: str) -> str:
    mode = PROJECTION_MODE.get(event_class)
    if mode is None:
        raise ProjectionModeError(
            f"{event_class} is an admitted event class with no projection mode; every class "
            f"declares exactly one of {PROJECTION_MODES}, so a new class cannot project by "
            f"falling through"
        )
    if mode not in PROJECTION_MODES:
        raise ProjectionModeError(
            f"{event_class} declares unknown projection mode {mode!r}; the vocabulary is "
            f"{PROJECTION_MODES}"
        )
    return mode


def _require_mode_obligation(
    event_class: str, mode: str, rows: dict[str, list[dict]]
) -> None:
    """What the mode promised, checked against what the class actually produced."""
    materialized = sum(len(table_rows) for table_rows in rows.values())
    if mode in ROW_BEARING_MODES and materialized == 0:
        raise ProjectionModeError(
            f"{event_class} is {mode} and produced no projection row; the event would commit "
            f"sealed, counted and chain-valid while being invisible to every normal read"
        )
    if mode == MODE_DIRECT_EVENT_VIEW and not DIRECT_EVENT_VIEWS.get(event_class):
        raise ProjectionModeError(
            f"{event_class} is {MODE_DIRECT_EVENT_VIEW} but names no spine-reading view; "
            f"the mode is what makes an empty projection readable"
        )
    if mode == MODE_EVENT_ONLY:
        if event_class not in EVENT_ONLY_CLASSES:
            raise ProjectionModeError(
                f"{event_class} carries {MODE_EVENT_ONLY} without appearing in "
                f"EVENT_ONLY_CLASSES; the mode is granted by declaration only"
            )
        if materialized:
            raise ProjectionModeError(
                f"{event_class} is {MODE_EVENT_ONLY} but produced {materialized} projection "
                f"row(s); the spine is the only record it has"
            )


def verify_direct_event_views(conn: sqlite3.Connection) -> None:
    """Every view a DIRECT_EVENT_VIEW class is read through exists in this database.

    A schema obligation, so it is checked once per session rather than per event:
    `project_event` stays deterministic in the event alone.
    """
    present = {
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_schema WHERE type = 'view'")
    }
    missing = sorted(
        f"{event_class} -> {view}"
        for event_class, views in DIRECT_EVENT_VIEWS.items()
        for view in views
        if view not in present
    )
    if missing:
        raise ProjectionModeError(
            f"the database carries no read view for {', '.join(missing)}; a "
            f"{MODE_DIRECT_EVENT_VIEW} class projects no row, so without its view the "
            f"event is unreachable"
        )


# ==========================================================================
# Projection
# ==========================================================================


def project_event(event: ev.LedgerEvent, ledger_seq: int) -> dict[str, list[dict]]:
    """Every projection row this event produces, keyed by table and bound to its origin.

    Deterministic in the event alone: the same event at the same seq always yields the same
    rows in the same order. Dispatch is on the declared mode, never on membership in a spec
    map, so a class whose dispatch entry is missing refuses instead of projecting nothing.
    """
    mode = _require_mode(event.event_class)
    if mode == MODE_SEALED_RECORD:
        rows = _sealed_record_rows(event)
    elif mode == MODE_COMMAND:
        rows = _command_rows(event)
    else:
        rows = _block_rows(event)
    _require_mode_obligation(event.event_class, mode, rows)
    origin = {"origin_event_digest": event.event_digest, "ledger_seq": ledger_seq}
    return {
        table: [{**origin, **row} for row in table_rows]
        for table, table_rows in rows.items()
    }


def _sealed_record_table(event_class: str) -> str:
    if event_class not in _CAMPAIGN_SPEC:
        raise ProjectionModeError(
            f"{event_class} is {MODE_SEALED_RECORD} but names no contract module, table "
            f"or lifted fields; register it in _CAMPAIGN_SPEC"
        )
    return _CAMPAIGN_SPEC[event_class][1]


def _command_table(event_class: str) -> str:
    if event_class not in _COMMAND_SPEC:
        raise ProjectionModeError(
            f"{event_class} is {MODE_COMMAND} but names no table or lifted fields; "
            f"register it in _COMMAND_SPEC"
        )
    return _COMMAND_SPEC[event_class][0]


def _sealed_record_rows(event: ev.LedgerEvent) -> dict[str, list[dict]]:
    _sealed_record_table(event.event_class)
    table, row = _campaign_record_row(event)
    return {table: [row]}


def _command_rows(event: ev.LedgerEvent) -> dict[str, list[dict]]:
    _command_table(event.event_class)
    table, row = _command_row(event)
    return {table: [row]}


def projected_tables(event: ev.LedgerEvent) -> frozenset[str]:
    """Which projection tables this event will write, derived without a ledger_seq.

    Lets a caller admit the write before opening it. The block path is answered by building
    the rows rather than by a second table list, so the two cannot drift apart.
    """
    mode = _require_mode(event.event_class)
    if mode == MODE_SEALED_RECORD:
        return frozenset({_sealed_record_table(event.event_class)})
    if mode == MODE_COMMAND:
        return frozenset({_command_table(event.event_class)})
    return frozenset(_block_rows(event))


# The vocabulary the DATABASE admits, which is not automatically the one this code declares:
# `EVENT_CLASSES` and the stored CHECK are two lists, and a migration can be behind the code.
_STORED_CLASS_CHECK_RE = re.compile(
    r"event_class\s+TEXT\s+NOT NULL\s+CHECK\s*\(\s*event_class\s+IN\s*\((?P<body>[^)]*)\)",
    re.IGNORECASE,
)


def admitted_event_classes(conn: sqlite3.Connection) -> frozenset[str]:
    """The class set this database will accept, read from its own stored CREATE statement."""
    row = conn.execute(
        "SELECT sql FROM sqlite_schema WHERE type = 'table' AND name = ?",
        (conn_mod.EVENTS_TABLE,),
    ).fetchone()
    if row is None or row["sql"] is None:
        raise ProjectorDefect(
            f"this database carries no {conn_mod.EVENTS_TABLE} table; run the migrations first"
        )
    match = _STORED_CLASS_CHECK_RE.search(row["sql"])
    if match is None:
        raise ProjectorDefect(
            f"the stored {conn_mod.EVENTS_TABLE} statement carries no enumerating event_class "
            f"CHECK, so what this database admits cannot be read"
        )
    return frozenset(re.findall(r"'([^']+)'", match.group("body")))


def _block_rows(event: ev.LedgerEvent) -> dict[str, list[dict]]:
    """The reserved-block path. Origin binding is the caller's."""
    rows: dict[str, list[dict]] = {}
    blocks = event.blocks()

    if ev.BLOCK_SUBJECT in blocks:
        rows["subjects"] = [_subject_row(blocks[ev.BLOCK_SUBJECT])]
    if ev.BLOCK_SUBJECT_SNAPSHOT in blocks:
        rows["subject_snapshots"] = [
            _subject_snapshot_row(blocks[ev.BLOCK_SUBJECT_SNAPSHOT])
        ]
    if ev.BLOCK_CAMPAIGN in blocks:
        rows["campaigns"] = [_campaign_row(blocks[ev.BLOCK_CAMPAIGN])]

    run_event_id: str | None = None
    if ev.BLOCK_RUN in blocks:
        run_row = _run_row(blocks[ev.BLOCK_RUN])
        run_event_id = run_row["run_event_id"]
        rows["runs"] = [run_row]
    if ev.BLOCK_OBSERVATIONS in blocks:
        # A correction carries no run block; it names the run it corrects instead.
        target = run_event_id or _observation_target(event)
        rows["run_observations"] = _observation_rows(
            blocks[ev.BLOCK_OBSERVATIONS], target
        )
    if ev.BLOCK_SOURCE_ARTIFACTS in blocks:
        rows["source_artifacts"] = _source_artifact_rows(
            blocks[ev.BLOCK_SOURCE_ARTIFACTS]
        )
    if ev.BLOCK_DEVICE in blocks:
        rows["devices"] = [_device_row(blocks[ev.BLOCK_DEVICE])]
    if ev.BLOCK_OVERLAY in blocks:
        rows["overlay_records"] = [
            _overlay_row(blocks[ev.BLOCK_OVERLAY], event.event_class)
        ]

    return rows


def _observation_target(event: ev.LedgerEvent) -> str | None:
    """A correction states its subject run at the payload's top level."""
    value = event.payload.get("run_event_id")
    return value if isinstance(value, str) and value else None


# ==========================================================================
# Row SQL
# ==========================================================================

_EVENT_COLUMNS = (
    "event_digest",
    "payload_digest",
    "event_class",
    "event_schema_version",
    "authority_ref",
    "supersedes_event_ref",
    "operation_id",
    "payload",
    "recorded_at",
)


def _insert(conn: sqlite3.Connection, table: str, row: dict) -> sqlite3.Cursor:
    columns = sorted(row)
    placeholders = ", ".join("?" for _ in columns)
    return conn.execute(
        f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders})",
        [row[c] for c in columns],
    )


def insert_event(
    conn: sqlite3.Connection, event: ev.LedgerEvent, recorded_at: str
) -> int:
    """Insert the spine row and return the assigned ledger_seq."""
    row = {
        "event_digest": event.event_digest,
        "payload_digest": event.payload_digest,
        "event_class": event.event_class,
        "event_schema_version": event.event_schema_version,
        "authority_ref": event.authority_ref,
        "supersedes_event_ref": event.supersedes_event_ref,
        "operation_id": event.operation_id,
        "payload": event.canonical_payload.decode("utf-8"),
        "recorded_at": recorded_at,
    }
    cursor = _insert(conn, conn_mod.EVENTS_TABLE, row)
    seq = cursor.lastrowid
    if seq is None:
        raise ProjectorError("the ledger assigned no sequence to the inserted event")
    return int(seq)


def insert_stored_event(conn: sqlite3.Connection, stored: ev.StoredEvent) -> None:
    """Re-insert an event verbatim, ledger_seq included. Replay only."""
    row = {
        "ledger_seq": stored.ledger_seq,
        "event_digest": stored.event_digest,
        "payload_digest": stored.payload_digest,
        "event_class": stored.event_class,
        "event_schema_version": stored.event_schema_version,
        "authority_ref": stored.authority_ref,
        "supersedes_event_ref": stored.supersedes_event_ref,
        "operation_id": stored.operation_id,
        "payload": canonical_bytes(stored.payload).decode("utf-8"),
        "recorded_at": stored.recorded_at,
    }
    _insert(conn, conn_mod.EVENTS_TABLE, row)


def insert_projections(
    conn: sqlite3.Connection, rows: dict[str, list[dict]]
) -> dict[str, int]:
    """Write every projection row. Tables are written in declaration order for reproducible
    error reporting, not because the order carries meaning."""
    unknown = sorted(set(rows) - set(PROJECTION_TABLES))
    if unknown:
        raise ProjectorDefect(f"no such projection table(s): {', '.join(unknown)}")
    _bind_campaign_context(conn, rows)
    written: dict[str, int] = {}
    for table in PROJECTION_TABLES:
        for row in rows.get(table, ()):
            _insert(conn, table, row)
        if table in rows:
            written[table] = len(rows[table])
    return written


# ==========================================================================
# Reading the spine
# ==========================================================================


def require_projection_version(conn: sqlite3.Connection) -> int:
    """The database's projector version must be the one this code is, and the read views a
    DIRECT_EVENT_VIEW class depends on must exist.

    Both are session-level schema facts. The version is checked first so a mixed-version
    database still reports that rather than a downstream symptom of it.
    """
    try:
        stored = conn_mod.read_meta(conn, META_KEY_PROJECTION_VERSION)
    except sqlite3.Error as exc:
        raise ProjectorDefect(
            f"the ledger database is not initialized ({exc}); run the migrations first"
        ) from exc
    if stored is None:
        raise ProjectorDefect(
            f"the ledger database carries no {META_KEY_PROJECTION_VERSION}"
        )
    version = int(stored)
    if version != PROJECTION_SCHEMA_VERSION:
        raise ProjectorDefect(
            f"projection_schema_version {version} in the database, "
            f"{PROJECTION_SCHEMA_VERSION} in this projector: a version change is a "
            f"migration plus a full rebuild, never a mixed-version database"
        )
    verify_direct_event_views(conn)
    return version


def iter_stored_events(conn: sqlite3.Connection) -> Iterator[ev.StoredEvent]:
    """Every event in ledger_seq order -- the one replay order there is."""
    cursor = conn.execute(
        f"SELECT ledger_seq, {', '.join(_EVENT_COLUMNS)} "
        f"FROM {conn_mod.EVENTS_TABLE} ORDER BY ledger_seq"
    )
    for row in cursor:
        yield ev.StoredEvent(
            ledger_seq=int(row["ledger_seq"]),
            event_digest=row["event_digest"],
            payload_digest=row["payload_digest"],
            event_class=row["event_class"],
            event_schema_version=int(row["event_schema_version"]),
            authority_ref=row["authority_ref"],
            supersedes_event_ref=row["supersedes_event_ref"],
            operation_id=row["operation_id"],
            payload=json.loads(row["payload"]),
            recorded_at=row["recorded_at"],
        )


def _stored_as_event(stored: ev.StoredEvent) -> ev.LedgerEvent:
    return ev.LedgerEvent(
        event_class=stored.event_class,
        event_schema_version=stored.event_schema_version,
        authority_ref=stored.authority_ref,
        payload=stored.payload,
        payload_digest=stored.payload_digest,
        event_digest=stored.event_digest,
        supersedes_event_ref=stored.supersedes_event_ref,
        operation_id=stored.operation_id,
    )


# ==========================================================================
# Parity
# ==========================================================================


@dataclass(frozen=True)
class TableDifference:
    table: str
    only_in_source: tuple[tuple, ...]
    only_in_target: tuple[tuple, ...]
    source_count: int
    target_count: int


@dataclass(frozen=True)
class RebuildReport:
    scratch_path: Path
    event_count: int
    projection_schema_version: int
    parity_ok: bool
    differences: tuple[TableDifference, ...]
    source_file_digest_before: str
    source_file_digest_after: str

    @property
    def source_untouched(self) -> bool:
        return self.source_file_digest_before == self.source_file_digest_after


def _row_sort_key(row: tuple) -> str:
    """Total and type-stable: None next to a string is a TypeError under plain sorting."""
    return json.dumps(list(row), sort_keys=True, default=str)


def _table_rows(conn: sqlite3.Connection, table: str) -> list[tuple]:
    cursor = conn.execute(f"SELECT * FROM {table}")
    columns = [d[0] for d in cursor.description]
    ordered = sorted(range(len(columns)), key=lambda i: columns[i])
    rows = [tuple(row[i] for i in ordered) for row in cursor.fetchall()]
    return sorted(rows, key=_row_sort_key)


def compare_tables(
    source: sqlite3.Connection,
    target: sqlite3.Connection,
    tables: tuple[str, ...] = AUTHORITATIVE_TABLES,
) -> tuple[TableDifference, ...]:
    """Multiset comparison per table: a duplicated row is a difference, not a match."""
    differences: list[TableDifference] = []
    for table in tables:
        left = _table_rows(source, table)
        right = _table_rows(target, table)
        if left == right:
            continue
        remaining = list(right)
        only_left: list[tuple] = []
        for row in left:
            if row in remaining:
                remaining.remove(row)
            else:
                only_left.append(row)
        differences.append(
            TableDifference(
                table=table,
                only_in_source=tuple(only_left[:DIFFERENCE_SAMPLE]),
                only_in_target=tuple(remaining[:DIFFERENCE_SAMPLE]),
                source_count=len(left),
                target_count=len(right),
            )
        )
    return tuple(differences)


def _file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def replay_into(
    scratch_path: Path, stored_events: list[ev.StoredEvent]
) -> dict[str, int]:
    """Replay events into an already-migrated scratch database, in one transaction."""
    written: dict[str, int] = {}
    with conn_mod.rebuild_session(scratch_path) as conn:
        require_projection_version(conn)
        conn.execute("BEGIN")
        try:
            for stored in stored_events:
                # Replay is also verification: a row whose identity does not reproduce
                # would otherwise be copied forward as though it were sound.
                ev.verify_stored_identity(stored)
                insert_stored_event(conn, stored)
                rows = project_event(_stored_as_event(stored), stored.ledger_seq)
                for table, count in insert_projections(conn, rows).items():
                    written[table] = written.get(table, 0) + count
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
    return written


def rebuild(
    live_db_path: str | Path,
    scratch_dir: str | Path,
    *,
    migrations_dir: str | Path | None = None,
    target_version: int | None = None,
) -> RebuildReport:
    """Replay the live ledger into a fresh scratch database and prove parity there.

    The live database is opened read-only and its file digest is taken before and after, so
    "no cutover happened" is a measured fact rather than a claim. No caller can turn this
    into an in-place rebuild.
    """
    live = Path(live_db_path)
    if not live.is_file():
        raise ProjectorError(f"ledger database not found: {live}")
    digest_before = _file_digest(live)

    scratch = conn_mod.scratch_db_path(scratch_dir)
    if scratch.exists():
        raise ProjectorError(
            f"scratch database already exists: {scratch}; a rebuild starts empty"
        )
    scratch.parent.mkdir(parents=True, exist_ok=True)

    with conn_mod.read_session(live) as source:
        require_projection_version(source)
        stored_events = list(iter_stored_events(source))

    conn_mod.apply_migrations(
        scratch, migrations_dir=migrations_dir, target=target_version
    )
    replay_into(scratch, stored_events)

    with conn_mod.read_session(live) as source, conn_mod.read_session(scratch) as target:
        differences = compare_tables(source, target)
        version = require_projection_version(target)

    return RebuildReport(
        scratch_path=scratch,
        event_count=len(stored_events),
        projection_schema_version=version,
        parity_ok=not differences,
        differences=differences,
        source_file_digest_before=digest_before,
        source_file_digest_after=_file_digest(live),
    )
