# ---
# Header_Standard: "V1.4"
# Title: "Campaign Runner"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "Gepetto.E3.LLMAC.Campaign"
# FilePath: "Gepetto/E3/llmac/campaign/runner.py"
# Layer: "Domain"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-31"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The stateless campaign runner: derives cell state, the I12 ordinal ladder and open
#   commands from projections alone, executes a command through the group writer, and
#   answers a replay from the terminal event instead of re-executing it.
# Version: "0.1.0"
# DocID: "e3-llmac-campaign-runner-001"
# Visibility: "Visible"
# Calls: ["E3.Llmac.Campaign", "E3.Llmac.Ledger", "E3.Llmac.Contracts"]
# DependsOn: []
# ---

"""Nothing here is remembered between invocations. Every answer -- which ordinal is open,
whether a hypothesis is authorized, whether a command already ran -- is derived from the
projections at the moment it is asked, because a runner holding its own state would be a
second truth that could disagree with the ledger.

Execution order is fixed and is the whole safety argument: preflight, then ACCEPTED (the
persisted intent, before any effect), then the domain event and TERMINATED together in one
group. A crash between the accept and the group leaves an open command a later invocation
resumes from; a crash inside the group leaves nothing.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from Gepetto.E3.llmac.campaign import command as cmd
from Gepetto.E3.llmac.contracts import campaign_cell_v1 as cc
from Gepetto.E3.llmac.contracts import campaign_preparation_v1 as cprep
from Gepetto.E3.llmac.contracts import hypothesis_attempt_v1 as ha
from Gepetto.E3.llmac.contracts import hypothesis_history_v1 as hh
from Gepetto.E3.llmac.contracts import hypothesis_v1 as hy
from Gepetto.E3.llmac.ledger import connection as conn_mod
from Gepetto.E3.llmac.ledger import events as ev
from Gepetto.E3.llmac.ledger import projector
from Gepetto.E3.llmac.ledger import writer

# The structural cap is the contract's, not a policy number: budget substance is W8's.
ORDINALS = hy.ORDINALS

# Which contract seals the record a command carries, and which class the seal becomes.
_SEALS = {
    cmd.SEAL_COLUMN: (cprep.seal_column_preparation, ev.CLASS_CAMPAIGN_COLUMN_SEALED),
    cmd.SEAL_CANDIDATE_DECISION: (cprep.seal_candidate_decision,
                                  ev.CLASS_CANDIDATE_DECISION_SEALED),
    cmd.SEAL_CELL: (cc.seal_campaign_cell, ev.CLASS_CAMPAIGN_CELL_SEALED),
    cmd.PROPOSE_HYPOTHESIS: (hy.seal_hypothesis, ev.CLASS_HYPOTHESIS_SEALED),
    cmd.AUTHORIZE_HYPOTHESIS: (hy.seal_hypothesis_authorization,
                               ev.CLASS_HYPOTHESIS_AUTHORIZATION_SEALED),
    cmd.RECORD_ATTEMPT: (ha.seal_hypothesis_attempt, ev.CLASS_HYPOTHESIS_ATTEMPT_SEALED),
}


class RunnerError(RuntimeError):
    """A command could not be executed. `code` names the refusal when there is one."""

    def __init__(self, message: str, code: str | None = None):
        super().__init__(message if code is None else f"{code}: {message}")
        self.code = code


@dataclass(frozen=True)
class Outcome:
    """What the command did. `replayed` says the ledger already held this decision."""

    command_id: str
    outcome: str
    produced: tuple[str, ...] = ()
    refusal_reason: str | None = None
    replayed: bool = False


@dataclass
class CellState:
    """Everything the ledger says about one cell, derived at read time."""

    cell_id: str
    sealed: bool = False
    verdict: str | None = None
    column_id: str | None = None
    hypotheses: list[dict] = field(default_factory=list)
    authorizations: list[dict] = field(default_factory=list)
    attempts: list[dict] = field(default_factory=list)

    def at_ordinal(self, ordinal: int) -> list[dict]:
        return [h for h in self.hypotheses if h["ordinal"] == ordinal]

    def authorized_ordinals(self) -> set[int]:
        return {a["ordinal"] for a in self.authorizations}

    def causal_ordinals(self) -> set[int]:
        """An ordinal is spent only by a causal attempt: a block terminates the run, not the
        hypothesis, so the same authorized reading is prepared again after correction."""
        spent = set()
        by_id = {h["hypothesis_id"]: h for h in self.hypotheses}
        for attempt in self.attempts:
            if attempt["disposition"] != ha.CAUSAL_ATTEMPT:
                continue
            hypothesis = by_id.get(attempt["hypothesis_id"])
            if hypothesis is not None:
                spent.add(hypothesis["ordinal"])
        return spent

    @property
    def next_ordinal(self) -> int | None:
        """The lowest ordinal not yet spent by a causal attempt, or None when the ladder is
        closed. The cap is the contract's ordinal tuple and nothing else."""
        spent = self.causal_ordinals()
        for ordinal in ORDINALS:
            if ordinal not in spent:
                return ordinal
        return None


def _rows(conn, table: str, where: str = "", params: tuple = ()) -> list[dict]:
    sql = f"SELECT * FROM {table}"
    if where:
        sql += f" WHERE {where}"
    return [dict(r) for r in conn.execute(f"{sql} ORDER BY ledger_seq", params)]


def derive_cell_state(conn, cell_id: str) -> CellState:
    """The cell as the projections have it. Reads only; holds nothing."""
    state = CellState(cell_id=cell_id)
    cell = _rows(conn, "campaign_cells", "cell_id = ?", (cell_id,))
    if cell:
        state.sealed = True
        state.verdict = cell[0]["verdict"]
        state.column_id = cell[0]["column_id"]
    state.hypotheses = _rows(conn, "campaign_hypotheses", "cell_id = ?", (cell_id,))
    state.authorizations = _rows(
        conn, "campaign_hypothesis_authorizations", "cell_id = ?", (cell_id,)
    )
    state.attempts = _rows(conn, "campaign_attempts", "cell_id = ?", (cell_id,))
    return state


def open_commands(conn) -> list[dict]:
    """Accepted with no terminal event. Derived by anti-join, never stored."""
    return [dict(r) for r in conn.execute(
        "SELECT * FROM campaign_commands_open ORDER BY ledger_seq"
    )]


def next_reading(hypothesis, authorization, profile, **history):
    """The contract answers whether this authorized reading may run next; the runner only
    supplies what the ledger holds."""
    return hh.validate_next_hypothesis(hypothesis, authorization, profile, **history)


# ==========================================================================
# Ladder
# ==========================================================================


def check_ladder(state: CellState, ordinal: int) -> None:
    """The I12 gate. Refuses rather than reorders: a proposal at a spent or unreachable
    ordinal is a different decision, not a retry of this one."""
    if ordinal not in ORDINALS:
        raise RunnerError(
            f"ordinal {ordinal} is outside the contract ladder {ORDINALS}",
            cmd.REFUSAL_ORDINAL_UNAVAILABLE,
        )
    nxt = state.next_ordinal
    if nxt is None:
        raise RunnerError(
            f"cell {state.cell_id[:12]} has spent every ordinal in {ORDINALS}",
            cmd.REFUSAL_LADDER_CLOSED,
        )
    if ordinal != nxt:
        spent = sorted(state.causal_ordinals())
        raise RunnerError(
            f"ordinal {ordinal} is not next: {nxt} is, and {spent or 'nothing'} has a causal "
            f"attempt. A block does not consume an ordinal.",
            cmd.REFUSAL_ORDINAL_UNAVAILABLE,
        )


# ==========================================================================
# Execution
# ==========================================================================


def _accepted(conn, command_id: str) -> dict | None:
    rows = _rows(conn, "campaign_commands_accepted", "command_id = ?", (command_id,))
    return rows[0] if rows else None


def _terminated(conn, command_id: str) -> dict | None:
    rows = _rows(conn, "campaign_commands_terminated", "command_id = ?", (command_id,))
    return rows[0] if rows else None


def _recorded_outcome(terminated: dict, *, replayed: bool) -> Outcome:
    """The terminal row, read back as the outcome it states. `replayed` is the caller's: the
    row is the same either way, but who wrote it is not."""
    return Outcome(
        command_id=terminated["command_id"],
        outcome=terminated["outcome"],
        produced=tuple(json.loads(terminated["produced"] or "[]")),
        refusal_reason=terminated["refusal_reason"],
        replayed=replayed,
    )


def _replay(conn, command: dict) -> Outcome | None:
    """Same id: verify the digest binds the same intent, then answer from the ledger."""
    accepted = _accepted(conn, command[cmd.COMMAND_ID_FIELD])
    if accepted is None:
        return None
    if accepted["command_digest"] != command[cmd.COMMAND_DIGEST_FIELD]:
        raise RunnerError(
            f"command {command[cmd.COMMAND_ID_FIELD]!r} was accepted as "
            f"{accepted['command_digest'][:12]} and is now "
            f"{command[cmd.COMMAND_DIGEST_FIELD][:12]}; one id names one intent",
            cmd.COMMAND_ID_DIVERGENT,
        )
    terminated = _terminated(conn, command[cmd.COMMAND_ID_FIELD])
    if terminated is None:
        return None
    return _recorded_outcome(terminated, replayed=True)


# Each named precondition is a question the projections can answer. The matrix names them
# per type; this maps each name to the reading that decides it, so every type is checked the
# same way and a type cannot quietly ship without one.
def _absent(conn, table: str, column: str, value: str) -> bool:
    return not _rows(conn, table, f"{column} = ?", (value,))


def _present(conn, table: str, column: str, value: str) -> bool:
    return bool(_rows(conn, table, f"{column} = ?", (value,)))


def _as_read_id(entry) -> str | None:
    """A precondition states what it read; an id there is the subject of the check."""
    value = entry.get("as_read")
    return value if isinstance(value, str) and len(value) == 64 else None


def _check_column_absent(conn, command, state, entry):
    return _absent(conn, "campaign_columns", "column_id", command["target_id"])


def _check_column_sealed(conn, command, state, entry):
    """The column this command claims to have read, or the one its cell names."""
    named = _as_read_id(entry) or state.column_id or command["target_id"]
    return _present(conn, "campaign_columns", "column_id", named)


def _check_candidate_absent(conn, command, state, entry):
    return _absent(
        conn, "campaign_candidate_decisions", "candidate_decision_id", command["target_id"]
    )


def _check_candidate_sealed(conn, command, state, entry):
    """The candidate this command read, by id. There is no "any candidate exists" fallback:
    a permissive check is one that stops constraining the moment anything is sealed."""
    named = _as_read_id(entry)
    if named is None:
        return False
    return _present(conn, "campaign_candidate_decisions", "candidate_decision_id", named)


def _check_cell_absent(conn, command, state, entry):
    return not state.sealed


def _check_cell_sealed(conn, command, state, entry):
    return state.sealed


def _check_ordinal_open(conn, command, state, entry):
    check_ladder(state, _proposed_ordinal(command))
    return True


def _check_hypothesis_sealed(conn, command, state, entry):
    return _present(conn, "campaign_hypotheses", "hypothesis_id", command["target_id"])


def _check_ordinal_unauthorized(conn, command, state, entry):
    return _absent(
        conn, "campaign_hypothesis_authorizations", "hypothesis_id", command["target_id"]
    )


def _check_hypothesis_authorized(conn, command, state, entry):
    return _present(
        conn, "campaign_hypothesis_authorizations", "hypothesis_id", command["target_id"]
    )


def _check_run_unrecorded(conn, command, state, entry):
    return True  # the (cell_id, run_event_id) index decides it inside the transaction


def _check_cell_ready(conn, command, state, entry):
    """A window opens on a READY cell and on nothing else."""
    from Gepetto.E3.llmac.contracts import campaign_cell_v1 as cell_contract

    return state.sealed and state.verdict == cell_contract.CELL_READY


def _check_next_reading_authorized(conn, command, state, entry):
    """The reading this window would open on must be the authorized one."""
    named = _as_read_id(entry)
    if named is None:
        return False
    return named in {a["hypothesis_id"] for a in state.authorizations}


def _registered(conn, entry, kind):
    """The precondition states the content digest it read; the fact must carry the same."""
    from Gepetto.E3.llmac.campaign import specifications as spec

    claimed = entry.get("as_read")
    if not isinstance(claimed, str) or len(claimed) != 64:
        return False
    row = conn.execute(
        "SELECT content_digest FROM source_artifacts WHERE artifact_kind = ? "
        "AND content_digest = ? LIMIT 1",
        (kind, claimed),
    ).fetchone()
    return row is not None


def _check_profile_registered(conn, command, state, entry):
    from Gepetto.E3.llmac.campaign import specifications as spec

    return _registered(conn, entry, spec.PROFILE_ARTIFACT_KIND)


def _check_resolved_launch_registered(conn, command, state, entry):
    from Gepetto.E3.llmac.campaign import specifications as spec

    return _registered(conn, entry, spec.RESOLVED_LAUNCH_ARTIFACT_KIND)


def _check_evidence_corpus_registered(conn, command, state, entry):
    """The third W6 input. Evidence records are already RECORD artifacts, so this reads the
    existing harvest registration rather than a specification one."""
    claimed = entry.get("as_read")
    if not isinstance(claimed, str) or len(claimed) != 64:
        return False
    row = conn.execute(
        "SELECT content_digest FROM source_artifacts WHERE content_digest = ? LIMIT 1",
        (claimed,),
    ).fetchone()
    return row is not None


# Every name any matrix row uses must appear here; the estate asserts that.
PRECONDITION_CHECKS = {
    "COLUMN_ABSENT": _check_column_absent,
    "COLUMN_SEALED": _check_column_sealed,
    "CANDIDATE_DECISION_ABSENT": _check_candidate_absent,
    "CANDIDATE_DECISION_SEALED": _check_candidate_sealed,
    "CELL_ABSENT": _check_cell_absent,
    "CELL_SEALED": _check_cell_sealed,
    "ORDINAL_OPEN": _check_ordinal_open,
    "HYPOTHESIS_SEALED": _check_hypothesis_sealed,
    "ORDINAL_UNAUTHORIZED": _check_ordinal_unauthorized,
    "HYPOTHESIS_AUTHORIZED": _check_hypothesis_authorized,
    "RUN_UNRECORDED": _check_run_unrecorded,
    "CELL_READY": _check_cell_ready,
    "NEXT_READING_AUTHORIZED": _check_next_reading_authorized,
    "PROFILE_REGISTERED": _check_profile_registered,
    "RESOLVED_LAUNCH_REGISTERED": _check_resolved_launch_registered,
    "EVIDENCE_CORPUS_REGISTERED": _check_evidence_corpus_registered,
}


def preflight(conn, command: dict, state: CellState | None = None) -> None:
    """Evaluate every named precondition of this command's type, uniformly.

    A precondition that reads false here is `PRECONDITION_UNMET` -- the work was never
    admissible. That is a different fact from `COMMAND_STALE`, which means the ledger moved
    between this check and the append; the transactional revalidation inside the group stays
    the guarantee, and this is only the early, well-named refusal.
    """
    spec = cmd.COMMAND_MATRIX[command["command_type"]]
    if state is None:
        state = derive_cell_state(conn, _cell_of(command))
    stated = {e["name"]: e for e in command["preconditions"]}
    for name in spec.preconditions:
        check = PRECONDITION_CHECKS.get(name)
        if check is None:
            raise RunnerError(
                f"{command['command_type']} names precondition {name!r}, which nothing "
                f"evaluates; a precondition without a reading is not a check",
                cmd.REFUSAL_PRECONDITION_UNMET,
            )
        if not check(conn, command, state, stated[name]):
            raise RunnerError(
                f"{command['command_type']} requires {name}, which does not hold for "
                f"{command['target_kind'].lower()} {command['target_id'][:12]}",
                cmd.REFUSAL_PRECONDITION_UNMET,
            )


def _cell_of(command: dict) -> str:
    """The cell whose state answers this command's preconditions."""
    if command["target_kind"] == "CELL":
        return command["target_id"]
    return command.get("cell_id") or command["target_id"]


def _proposed_ordinal(command: dict) -> int:
    for entry in command["preconditions"]:
        if entry["name"] == "ORDINAL_OPEN" and isinstance(entry["as_read"], int):
            return entry["as_read"]
    raise RunnerError(
        "a PROPOSE_HYPOTHESIS command states its ordinal in the ORDINAL_OPEN precondition",
        cmd.REFUSAL_PRECONDITION_UNMET,
    )


def submit(
    db_path: str | Path,
    command: dict,
    *,
    record: dict | None = None,
    window: dict | None = None,
    recorded_at: str | None = None,
) -> Outcome:
    """Execute one command: preflight, accept, then the produced events + terminal in one group.

    `record` is the already-sealed contract record a single-record command carries; sealing
    happens in the caller so a refusal names the contract error, not a runner wrapper of it.
    `window` carries the saga's inputs for OPEN_WINDOW, which produces two records and has an
    external effect between accept and terminal -- so its steps live in `campaign.window`.
    """
    command = cmd.validate_command(command)
    command_id = command[cmd.COMMAND_ID_FIELD]
    spec = cmd.COMMAND_MATRIX[command["command_type"]]
    is_window = command["command_type"] == cmd.OPEN_WINDOW
    if is_window:
        if window is None:
            raise RunnerError(
                f"{cmd.OPEN_WINDOW} needs its saga inputs; pass window=",
                cmd.REFUSAL_PRECONDITION_UNMET,
            )
    else:
        if record is None:
            raise RunnerError(
                f"{command['command_type']} carries one sealed record; pass record=",
                cmd.REFUSAL_RECORD_REFUSED,
            )
        _, event_class = _SEALS[command["command_type"]]
        if event_class not in spec.produces:
            raise RunnerError(
                f"{command['command_type']} may not produce {event_class}", cmd.COMMAND_STALE
            )

    db_path = Path(db_path)
    with conn_mod.read_session(db_path) as conn:
        replayed = _replay(conn, command)
        if replayed is not None:
            return replayed
        accepted_row = _accepted(conn, command_id)
        state = derive_cell_state(conn, command["target_id"])

    if accepted_row is None:
        try:
            with conn_mod.read_session(db_path) as conn:
                preflight(conn, command, state)
        except RunnerError as exc:
            return _refuse(db_path, command, exc, recorded_at)
        accepted = writer.append_event(
            db_path,
            event_class=ev.CLASS_CAMPAIGN_COMMAND_ACCEPTED,
            authority_ref=ev.CAMPAIGN_SEAL_AUTHORITY,
            payload=cmd.accepted_payload(command, accepted_at=recorded_at),
            operation_id=command_id,
            recorded_at=recorded_at,
        )
        accepted_ref = accepted.event_digest
    else:
        # Resume: the intent is already persisted, so continue from verified state.
        accepted_ref = accepted_row["origin_event_digest"]

    if is_window:
        from Gepetto.E3.llmac.campaign import window as window_mod

        try:
            return window_mod.open_window(
                db_path, command, recorded_at=recorded_at, **window
            )
        except window_mod.WindowError as exc:
            if exc.code not in spec.refusals:
                raise
            # The terminal row is the only truth about whether a command is closed, and the
            # saga closes it itself wherever it had to quarantine artifacts. So ask, never assume.
            with conn_mod.read_session(db_path) as conn:
                already = _terminated(conn, command_id)
            if already is not None:
                return _recorded_outcome(already, replayed=False)
            return _terminate_refused(
                db_path, command, accepted_ref, exc.code, str(exc), recorded_at
            )

    domain = {
        "event_class": event_class,
        "authority_ref": ev.CAMPAIGN_SEAL_AUTHORITY,
        "payload": record,
        "operation_id": command_id,
    }
    # The terminal event BINDS what the command produced, so the domain digest is computed
    # before the group is written. Identity is deterministic, so this is the same digest the
    # writer will insert -- not a prediction of one.
    produced = (ev.build_event(**domain).event_digest,)
    try:
        writer.append_event_group(
            db_path,
            [
                domain,
                {
                    "event_class": ev.CLASS_CAMPAIGN_COMMAND_TERMINATED,
                    "authority_ref": ev.CAMPAIGN_SEAL_AUTHORITY,
                    "payload": cmd.terminated_payload(
                        command,
                        accepted_event_ref=accepted_ref,
                        outcome=cmd.OUTCOME_COMPLETED,
                        produced=produced,
                        terminated_at=recorded_at,
                    ),
                    "operation_id": command_id,
                },
            ],
            recorded_at=recorded_at,
        )
    except projector.ProjectorDefect:
        # Not the record: a registration or a schema behind the code. The next invocation after
        # the fix succeeds, so the command stays open and the operator sees the defect unmasked.
        raise
    except projector.ProjectorError as exc:
        # The record itself is bad, and it will still be bad on the next invocation, so the
        # command is closed rather than left open for a resume that cannot succeed.
        return _terminate_refused(
            db_path, command, accepted_ref, cmd.REFUSAL_RECORD_REFUSED, str(exc), recorded_at
        )
    return Outcome(command_id=command_id, outcome=cmd.OUTCOME_COMPLETED, produced=produced)


def _terminate_refused(
    db_path, command: dict, accepted_ref: str, reason: str, detail: str,
    recorded_at: str | None,
) -> Outcome:
    """Close an already-accepted command as refused. The detail travels in the exception the
    caller sees; the ledger records the closed reason vocabulary."""
    command_id = command[cmd.COMMAND_ID_FIELD]
    writer.append_event(
        db_path,
        event_class=ev.CLASS_CAMPAIGN_COMMAND_TERMINATED,
        authority_ref=ev.CAMPAIGN_SEAL_AUTHORITY,
        payload=cmd.terminated_payload(
            command,
            accepted_event_ref=accepted_ref,
            outcome=cmd.OUTCOME_REFUSED,
            refusal_reason=reason,
            terminated_at=recorded_at,
        ),
        operation_id=command_id,
        recorded_at=recorded_at,
    )
    return Outcome(
        command_id=command_id, outcome=cmd.OUTCOME_REFUSED, refusal_reason=reason
    )


def _refuse(db_path, command: dict, exc: RunnerError, recorded_at: str | None) -> Outcome:
    """A refusal is still a decision: it is accepted and terminated so the ledger records
    that the work was asked for and declined."""
    command_id = command[cmd.COMMAND_ID_FIELD]
    accepted = writer.append_event(
        db_path,
        event_class=ev.CLASS_CAMPAIGN_COMMAND_ACCEPTED,
        authority_ref=ev.CAMPAIGN_SEAL_AUTHORITY,
        payload=cmd.accepted_payload(command, accepted_at=recorded_at),
        operation_id=command_id,
        recorded_at=recorded_at,
    )
    writer.append_event(
        db_path,
        event_class=ev.CLASS_CAMPAIGN_COMMAND_TERMINATED,
        authority_ref=ev.CAMPAIGN_SEAL_AUTHORITY,
        payload=cmd.terminated_payload(
            command,
            accepted_event_ref=accepted.event_digest,
            outcome=cmd.OUTCOME_REFUSED,
            refusal_reason=exc.code or cmd.REFUSAL_PRECONDITION_UNMET,
            terminated_at=recorded_at,
        ),
        operation_id=command_id,
        recorded_at=recorded_at,
    )
    return Outcome(
        command_id=command_id,
        outcome=cmd.OUTCOME_REFUSED,
        refusal_reason=exc.code or cmd.REFUSAL_PRECONDITION_UNMET,
    )
