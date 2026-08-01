# ---
# Header_Standard: "V1.4"
# Title: "Window Consumer Saga"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "Gepetto.E3.LLMAC.Campaign"
# FilePath: "Gepetto/E3/llmac/campaign/window.py"
# Layer: "Domain"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-31"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The window consumer: assembles the sixteen dependency kinds, seals a handoff reading,
#   computes its admission, publishes launch artifacts atomically, and commits the truth in one
#   append group. Carries the orphan trichotomy for a window that crashed mid-saga.
# Version: "0.1.0"
# DocID: "e3-llmac-campaign-window-001"
# Visibility: "Visible"
# Calls: ["E3.Llmac.Campaign", "E3.Llmac.Ledger", "E3.Llmac.Contracts"]
# DependsOn: []
# ---

"""Publish BEFORE append, always, and never the other way round. An artifact on disk that no
event mentions is an orphan a later invocation can classify and clean up; an event claiming
artifacts that were never published is a lie the ledger cannot retract. So the ordering is:
stage, verify, publish atomically, then append the group that makes it true.

That ordering is exactly what creates orphans, which is why the trichotomy is part of the saga
and not an afterthought. A window found published with no terminal event is compared against
the precondition snapshot its ACCEPTED event froze:

  RESUMABLE  the snapshot still holds and the artifacts match their expected digests -- finish
             the append and complete.
  STALE      the snapshot no longer holds. The artifacts are moved OUT of `published/` into
             `quarantine/` and the command is terminated QUARANTINED. `published/` is the only
             start-eligible location, so a stale window has to leave it.
  DIVERGENT  the artifacts exist but do not match what was accepted. Nothing is adopted and
             nothing is deleted: the saga halts and an operator decides.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import dataclass
from pathlib import Path

from Gepetto.E3.llmac.campaign import artifacts as art
from Gepetto.E3.llmac.campaign import command as cmd
from Gepetto.E3.llmac.campaign import specifications as spec
from Gepetto.E3.llmac.contracts import launch_admission_v1 as la
from Gepetto.E3.llmac.contracts import window_handoff_v1 as wh
from Gepetto.E3.llmac.ledger import events as ev
from Gepetto.E3.llmac.ledger import writer

CONSUMER_NAME = "llmac-window-consumer"
ADMISSION_RULE_VERSION = "v1"

RESUMABLE = "RESUMABLE"
STALE = "STALE"
DIVERGENT = "DIVERGENT"
ORPHAN_CLASSES = (DIVERGENT, RESUMABLE, STALE)

# What a published window carries. The manifest is what a resume compares against.
PUBLISHED_MANIFEST = "window.json"


class WindowError(RuntimeError):
    """The saga refused. `code` names the refusal when there is one."""

    def __init__(self, message: str, code: str | None = None):
        super().__init__(message if code is None else f"{code}: {message}")
        self.code = code


# Of the writer's codes only a proven race is a business outcome; the other two are the
# ledger's own machinery, and a WriterError with no code at all is a caller fault.
WRITER_CODES = (
    writer.COMMAND_STALE,
    writer.EVENT_CLASS_NOT_ADMITTED,
    writer.LEDGER_INTEGRITY_ERROR,
)


def writer_code(exc: writer.WriterError) -> str | None:
    """The writer's own code prefix, or None where it raised without one."""
    head = str(exc).split(":", 1)[0].strip()
    return head if head in WRITER_CODES else None


@dataclass(frozen=True)
class Admission:
    """The computed finding plus the sealed record that states it."""

    record: dict
    artifact_generation_admissible: bool
    live_start_admissible: bool
    refusal_reasons: tuple[str, ...]


# ==========================================================================
# Dependency assembly
# ==========================================================================

# The three W6 inputs, by the precondition that names each one's content digest.
SPECIFICATION_PRECONDITIONS = {
    "PROFILE_REGISTERED": spec.PROFILE_ARTIFACT_KIND,
    "RESOLVED_LAUNCH_REGISTERED": spec.RESOLVED_LAUNCH_ARTIFACT_KIND,
}


def _payload_of(conn, origin_event_digest: str) -> dict:
    """The sealed record an event carries, verbatim. The projection is a handle; this is it."""
    row = conn.execute(
        "SELECT payload FROM events WHERE event_digest = ?", (origin_event_digest,)
    ).fetchone()
    if row is None:
        raise WindowError(
            f"event {origin_event_digest[:12]} is projected but absent from the spine"
        )
    return json.loads(row["payload"])


def _records(conn, table: str, where: str, params: tuple) -> list[dict]:
    rows = conn.execute(
        f"SELECT origin_event_digest FROM {table} WHERE {where} ORDER BY ledger_seq", params
    ).fetchall()
    return [_payload_of(conn, r["origin_event_digest"]) for r in rows]


def _one(records: list[dict], label: str) -> dict:
    if not records:
        raise WindowError(
            f"the ledger holds no {label}; a window is opened from records it can name",
            cmd.REFUSAL_PRECONDITION_UNMET,
        )
    return records[0]


def assemble_history(conn, artifact_root: Path, *, cell_id: str, hypothesis_id: str,
                     harvest_root: Path, refs: dict) -> dict:
    """The sixteen dependency kinds, from the sources the AP-6 matrix established.

    Eight come from the campaign projections via their events, five from the harvest root by
    the refs the cell names, and the three specifications through the digest-checked helper.
    """
    cell = _one(_records(conn, "campaign_cells", "cell_id = ?", (cell_id,)), "cell")
    column = _one(
        _records(conn, "campaign_columns", "column_id = ?", (cell["column_id"],)), "column"
    )
    candidate = _one(
        _records(conn, "campaign_candidate_decisions", "candidate_decision_id = ?",
                 (cell["candidate_decision_id"],)),
        "candidate decision",
    )
    hypotheses = _records(conn, "campaign_hypotheses", "cell_id = ?", (cell_id,))
    authorizations = _records(
        conn, "campaign_hypothesis_authorizations", "cell_id = ?", (cell_id,)
    )
    attempt_events = _records(conn, "campaign_attempts", "cell_id = ?", (cell_id,))
    hypothesis = next(
        (h for h in hypotheses if h["hypothesis_id"] == hypothesis_id), None
    )
    if hypothesis is None:
        raise WindowError(
            f"hypothesis {hypothesis_id[:12]} is not a reading of cell {cell_id[:12]}",
            cmd.REFUSAL_PRECONDITION_UNMET,
        )
    authorization = next(
        (a for a in authorizations if a["hypothesis_id"] == hypothesis_id), None
    )
    if authorization is None:
        raise WindowError(
            f"hypothesis {hypothesis_id[:12]} carries no authorization",
            cmd.REFUSAL_PRECONDITION_UNMET,
        )

    profile = spec.read_verified(
        conn, artifact_root, refs["profile"], spec.PROFILE_ARTIFACT_KIND
    )
    resolved_launch = spec.read_verified(
        conn, artifact_root, refs["resolved_launch"], spec.RESOLVED_LAUNCH_ARTIFACT_KIND
    )
    harvest = _harvest_side(harvest_root, cell)

    return {
        "attempt_events": attempt_events,
        "authorization": authorization,
        "authorizations": authorizations,
        "candidate": candidate,
        "cell": cell,
        "column": column,
        "hypotheses": hypotheses,
        "hypothesis": hypothesis,
        "profile": profile,
        "profiles": [profile],
        "resolved_launch": resolved_launch,
        **harvest,
    }


def _harvest_side(harvest_root: Path, cell: dict) -> dict:
    """The five kinds the cell names by ref, read from the harvest root."""
    def load(ref, label):
        if not ref:
            return None
        path = Path(harvest_root) / ref
        if not path.is_file():
            raise WindowError(
                f"{label} {ref!r} is named by the cell but absent at {path}",
                cmd.REFUSAL_PRECONDITION_UNMET,
            )
        return json.loads(path.read_text(encoding="utf-8"))

    side = {
        "completion": load(cell.get("harvest_completion_ref"), "harvest completion"),
        "evidence_records": load(cell.get("effective_evidence_view_ref"), "evidence view"),
        "issue_sweep": load(cell.get("runtime_issue_sweep_ref"), "issue sweep"),
        "manifests": load(cell.get("evidence_manifest_ref"), "manifests"),
        "steps": load(cell.get("harvest_step_ref"), "harvest steps"),
    }
    # `validate_next_hypothesis` refuses an absent dependency class BY NAME, and an absent
    # history is a different claim from an empty one -- so a ref the cell does not carry is
    # reported here rather than passed on as None for the contract to trip over later.
    absent = sorted(name for name, value in side.items() if value is None)
    if absent:
        raise WindowError(
            f"the cell names no {', '.join(absent)}; the history cannot be certified without "
            f"every dependency class",
            cmd.REFUSAL_PRECONDITION_UNMET,
        )
    return side


def check_next_reading(history: dict) -> dict:
    """The contract decides whether this authorized reading may run next."""
    from Gepetto.E3.llmac.contracts import hypothesis_history_v1 as hh

    supplied = {k: v for k, v in history.items()
                if k not in ("hypothesis", "authorization", "profile")}
    try:
        return hh.validate_next_hypothesis(
            history["hypothesis"], history["authorization"], history["profile"], **supplied
        )
    except Exception as exc:
        raise WindowError(str(exc), cmd.REFUSAL_NEXT_READING_REFUSED) from exc


# ==========================================================================
# Admission
# ==========================================================================


def compute_admission(
    conn,
    *,
    handoff: dict,
    requested_by_authority_ref: dict,
    catalog_resolution_event_ref: str | None = None,
    descriptor_event_ref: str | None = None,
    observation_event_ref: str | None = None,
    descriptor_authority_is_interim: bool = True,
    computed_at: str | None = None,
) -> Admission:
    """A point-in-time finding about ONE handoff reading, never a standing permission.

    An interim-authority descriptor is the case the concept names: the artifacts may be
    rendered, and the live start may not proceed on that basis.
    """
    reasons: list[str] = []
    if descriptor_authority_is_interim:
        reasons.append(la.DESCRIPTOR_AUTHORITY_INTERIM)
    live_ok = not reasons
    artifact_ok = not (set(reasons) & set(la.ARTIFACT_BLOCKING_REASONS))
    record = la.seal_admission({
        "admission_schema_version": la.ADMISSION_SCHEMA_VERSION,
        la.HANDOFF_REF_FIELD: handoff[wh.RECORD_DIGEST_FIELD],
        la.RECORD_DIGEST_FIELD: None,
        "cell_id": handoff["cell_id"],
        "visit": handoff["visit"],
        "catalog_resolution_event_ref": catalog_resolution_event_ref,
        "descriptor_event_ref": descriptor_event_ref,
        "observation_event_ref": observation_event_ref,
        "requested_by_authority_ref": requested_by_authority_ref,
        "computed_by": {"consumer": CONSUMER_NAME, "rule_version": ADMISSION_RULE_VERSION},
        "artifact_generation_admissible": artifact_ok,
        "live_start_admissible": live_ok,
        "refusal_reasons": sorted(set(reasons)),
        "computed_at": computed_at,
    })
    return Admission(
        record=record,
        artifact_generation_admissible=artifact_ok,
        live_start_admissible=live_ok,
        refusal_reasons=tuple(sorted(set(reasons))),
    )


# ==========================================================================
# Publish
# ==========================================================================


def publish(root: Path, command_id: str, files: dict[str, bytes], manifest: dict) -> Path:
    """Stage a sibling, then one atomic rename. Never a partial directory under `published/`.

    A staging directory that survives a crash is inert: it is named `.staging-<id>`, which is
    not a published window, so nothing walking the start-eligible tree can reach it.
    """
    root = art.ensure_layout(Path(root))
    staging = art.staging_path(root, command_id)
    target = art.published_path(root, command_id)
    if target.exists():
        return target
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    for name, payload in files.items():
        (staging / name).write_bytes(payload)
    bound = dict(manifest)
    bound["artifact_digests"] = {
        name: hashlib.sha256(payload).hexdigest() for name, payload in files.items()
    }
    (staging / PUBLISHED_MANIFEST).write_text(
        json.dumps(bound, indent=2, sort_keys=True), encoding="utf-8"
    )
    staging.replace(target)
    return target


def published_manifest(root: Path, command_id: str) -> dict | None:
    path = art.published_path(Path(root), command_id) / PUBLISHED_MANIFEST
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def quarantine(root: Path, command_id: str) -> Path:
    """Move a stale window OUT of the start-eligible tree. Never delete: it is evidence of
    what was published, and an operator may want it."""
    root = art.ensure_layout(Path(root))
    source = art.published_path(root, command_id)
    target = art.quarantine_path(root, command_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        shutil.rmtree(target)
    source.replace(target)
    return target


# ==========================================================================
# Orphan trichotomy
# ==========================================================================


def classify_orphan(root: Path, command_id: str, accepted: dict, expected: dict) -> str:
    """A published window with no terminal event, judged against the ACCEPTED snapshot.

    `expected` is what the current invocation would produce; `accepted` is what the ledger
    froze when it accepted the command.
    """
    manifest = published_manifest(root, command_id)
    if manifest is None:
        # Nothing published: there is nothing to adopt and nothing to quarantine.
        return RESUMABLE
    if manifest.get("command_digest") != accepted.get("command_digest"):
        return DIVERGENT
    if manifest.get("handoff_record_digest") != expected.get("handoff_record_digest"):
        return DIVERGENT
    if manifest.get("preconditions") != accepted.get("preconditions"):
        return STALE
    # The manifest says what SHOULD be there; the bytes say what IS. A tampered artifact under
    # an intact manifest is the case a manifest-only comparison would wave through.
    for name, expected in (manifest.get("artifact_digests") or {}).items():
        path = art.published_path(Path(root), command_id) / name
        if not path.is_file() or _file_digest(path) != expected:
            return DIVERGENT
    return RESUMABLE


def _file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


# ==========================================================================
# The saga
# ==========================================================================


def open_window(
    db_path,
    command: dict,
    *,
    handoff: dict,
    artifact_root: Path,
    files: dict[str, bytes],
    requested_by_authority_ref: dict,
    verify=None,
    descriptor_authority_is_interim: bool = True,
    recorded_at: str | None = None,
    crash_after_publish: bool = False,
):
    """Steps 3-8 of the saga. The caller has already preflighted and accepted the command.

    `verify` is the artifact check that must pass before anything is published -- the caller
    supplies it so the saga does not decide what "verified" means. `crash_after_publish` exists
    for the resume test: it returns after the publish and before the append, which is the exact
    window the trichotomy is for.
    """
    from Gepetto.E3.llmac.campaign import runner as runner_mod
    from Gepetto.E3.llmac.ledger import connection as conn_mod

    command_id = command[cmd.COMMAND_ID_FIELD]
    artifact_root = Path(artifact_root)

    with conn_mod.read_session(db_path) as conn:
        accepted = conn.execute(
            "SELECT * FROM campaign_commands_accepted WHERE command_id = ?", (command_id,)
        ).fetchone()
        if accepted is None:
            raise WindowError(
                f"command {command_id!r} was not accepted; the intent is persisted first",
                cmd.COMMAND_STALE,
            )
        accepted = dict(accepted)
        admission = compute_admission(
            conn,
            handoff=handoff,
            requested_by_authority_ref=requested_by_authority_ref,
            descriptor_authority_is_interim=descriptor_authority_is_interim,
            computed_at=recorded_at,
        )

    manifest = {
        "command_id": command_id,
        "command_digest": accepted["command_digest"],
        "preconditions": accepted["preconditions"],
        "handoff_record_digest": handoff[wh.RECORD_DIGEST_FIELD],
        "admission_record_digest": admission.record[la.RECORD_DIGEST_FIELD],
        "live_start_admissible": admission.live_start_admissible,
    }

    # A published window with no terminal event is an orphan; classify before touching it.
    if published_manifest(artifact_root, command_id) is not None:
        verdict = classify_orphan(artifact_root, command_id, accepted, manifest)
        if verdict == DIVERGENT:
            raise WindowError(
                f"published window {command_id!r} does not match what was accepted; nothing "
                f"is adopted and nothing is deleted",
                DIVERGENT,
            )
        if verdict == STALE:
            quarantine(artifact_root, command_id)
            writer.append_event(
                db_path,
                event_class=ev.CLASS_CAMPAIGN_COMMAND_TERMINATED,
                authority_ref=ev.CAMPAIGN_SEAL_AUTHORITY,
                payload=cmd.terminated_payload(
                    command,
                    accepted_event_ref=accepted["origin_event_digest"],
                    outcome=cmd.OUTCOME_QUARANTINED,
                    refusal_reason=cmd.REFUSAL_PRECONDITION_UNMET,
                    terminated_at=recorded_at,
                ),
                operation_id=command_id,
                recorded_at=recorded_at,
            )
            return runner_mod.Outcome(
                command_id=command_id, outcome=cmd.OUTCOME_QUARANTINED,
                refusal_reason=cmd.REFUSAL_PRECONDITION_UNMET,
            )
        # RESUMABLE falls through to the append that was never made.
    else:
        if not admission.artifact_generation_admissible:
            raise WindowError(
                f"admission refuses artifact generation: {admission.refusal_reasons}",
                cmd.REFUSAL_PRECONDITION_UNMET,
            )
        if verify is not None:
            verify(files, manifest)
        publish(artifact_root, command_id, files, manifest)
        if crash_after_publish:
            return None

    handoff_event = {
        "event_class": ev.CLASS_WINDOW_HANDOFF_SEALED,
        "authority_ref": ev.CAMPAIGN_SEAL_AUTHORITY,
        "payload": handoff,
        "operation_id": command_id,
    }
    admission_event = {
        "event_class": ev.CLASS_LAUNCH_ADMISSION_SEALED,
        "authority_ref": ev.CAMPAIGN_SEAL_AUTHORITY,
        "payload": admission.record,
        "operation_id": command_id,
    }
    produced = (
        ev.build_event(**handoff_event).event_digest,
        ev.build_event(**admission_event).event_digest,
    )
    try:
        writer.append_event_group(
            db_path,
            [
                    handoff_event,
                admission_event,
                {
                    "event_class": ev.CLASS_CAMPAIGN_COMMAND_TERMINATED,
                    "authority_ref": ev.CAMPAIGN_SEAL_AUTHORITY,
                    "payload": cmd.terminated_payload(
                        command,
                        accepted_event_ref=accepted["origin_event_digest"],
                        outcome=cmd.OUTCOME_COMPLETED,
                        produced=produced,
                        terminated_at=recorded_at,
                    ),
                    "operation_id": command_id,
                },
            ],
            recorded_at=recorded_at,
        )
    except writer.WriterError as exc:
        # Whatever refused the group, it rolled back whole, so no event claims the window that
        # was published. It leaves the start-eligible tree first; only the label differs below.
        quarantine(artifact_root, command_id)
        if writer_code(exc) != writer.COMMAND_STALE:
            # Not an outcome this campaign had: recorded as an unmet precondition it would send
            # an operator to the campaign state instead of to the deployment.
            raise
        writer.append_event(
            db_path,
            event_class=ev.CLASS_CAMPAIGN_COMMAND_TERMINATED,
            authority_ref=ev.CAMPAIGN_SEAL_AUTHORITY,
            payload=cmd.terminated_payload(
                command,
                accepted_event_ref=accepted["origin_event_digest"],
                outcome=cmd.OUTCOME_QUARANTINED,
                refusal_reason=cmd.REFUSAL_PRECONDITION_UNMET,
                terminated_at=recorded_at,
            ),
            operation_id=command_id,
            recorded_at=recorded_at,
        )
        raise WindowError(str(exc), cmd.REFUSAL_PRECONDITION_UNMET) from exc
    return runner_mod.Outcome(
        command_id=command_id, outcome=cmd.OUTCOME_COMPLETED, produced=produced
    )
