# ---
# Header_Standard: "V1.4"
# Title: "Campaign Command and Runner Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.CampaignRunnerTests"
# FilePath: "tests/e3/test_campaign_runner.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-31"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   CampaignCommandV1 identity and the closed per-type matrix, the stateless runner's
#   happy/stale/divergent/replay paths per command type, and the I12 ordinal ladder including
#   the rule that a blocked attempt does not consume an ordinal.
# Version: "0.1.0"
# DocID: "e3-llmac-campaign-runner-tests-001"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.LLMAC.Campaign"]
# DependsOn: ["pip:pytest"]
# ---

"""Replay is asserted by event count, not by the returned outcome alone: a runner that
re-executed and happened to produce the same digests would return the same object while
having appended a second decision.

The ladder tests build their attempts through the attempt contract's own builder, so a
disposition that stopped consuming an ordinal would have to pass the contract first.
"""

import pytest

from Gepetto.E3.llmac.campaign import command as cmd
from Gepetto.E3.llmac.campaign import runner
from Gepetto.E3.llmac.contracts import hypothesis_attempt_v1 as ha
from Gepetto.E3.llmac.contracts import hypothesis_v1 as hy
from Gepetto.E3.llmac.ledger import connection as cx
from Gepetto.E3.llmac.ledger import events as ev
from Gepetto.E3.llmac.ledger import writer

from . import campaign_cell_v1_test_support as cellsup
from . import campaign_preparation_v1_test_support as prepsup
from . import hypothesis_attempt_v1_test_support as attsup
from . import hypothesis_v1_test_support as hysup
from . import ledger_test_support as lts

RUN_A = "0197c4c0-5a00-7e5c-a143-bd8f601c3e01"
RUN_B = "0197c4c0-6b00-7f6d-b254-ce9f712d4f02"
RUN_C = "0197c4c0-7c00-7a7e-c365-df0f823e5003"


@pytest.fixture
def db(tmp_path):
    return lts.ledger_db(tmp_path)


def draft(command_type, target_id, *, command_id="cmd-1", preconditions=None,
          rationale=None):
    spec = cmd.COMMAND_MATRIX[command_type]
    if preconditions is None:
        preconditions = [
            {"name": name, "as_read": None, "input_event_digest": None}
            for name in spec.preconditions
        ]
    return {
        "command_schema_version": cmd.COMMAND_SCHEMA_VERSION,
        "command_id": command_id,
        "command_digest": None,
        "command_type": command_type,
        "target_kind": spec.target_kind,
        "target_id": target_id,
        "preconditions": preconditions,
        "authority_ref": {"kind": "OPERATOR", "id": "mirko"},
        "rationale": rationale,
    }


def propose_draft(cell_id, ordinal, *, command_id="cmd-h"):
    spec = cmd.COMMAND_MATRIX[cmd.PROPOSE_HYPOTHESIS]
    return draft(
        cmd.PROPOSE_HYPOTHESIS, cell_id, command_id=command_id,
        preconditions=[
            {"name": "CELL_SEALED", "as_read": None, "input_event_digest": None},
            {"name": "ORDINAL_OPEN", "as_read": ordinal, "input_event_digest": None},
        ],
    ) if spec.preconditions == ("CELL_SEALED", "ORDINAL_OPEN") else None


def seal(command_draft):
    return cmd.seal_command(command_draft)


def event_count(db):
    with cx.read_session(db) as conn:
        return conn.execute("SELECT COUNT(*) c FROM events").fetchone()["c"]


def append(db, event_class, payload, operation_id):
    return writer.append_event(
        db, event_class=event_class, authority_ref=ev.CAMPAIGN_SEAL_AUTHORITY,
        payload=payload, operation_id=operation_id,
    )


class TestCommandContract:
    def test_the_matrix_is_closed_over_the_seven_types(self):
        assert set(cmd.COMMAND_TYPES) == {
            cmd.SEAL_COLUMN, cmd.SEAL_CANDIDATE_DECISION, cmd.SEAL_CELL,
            cmd.PROPOSE_HYPOTHESIS, cmd.AUTHORIZE_HYPOTHESIS, cmd.RECORD_ATTEMPT,
            cmd.OPEN_WINDOW,
        }

    def test_every_type_names_what_it_produces_and_how_it_may_refuse(self):
        for name, spec in cmd.COMMAND_MATRIX.items():
            assert spec.produces, name
            assert set(spec.produces) <= set(ev.EVENT_CLASSES), name
            assert set(spec.refusals) <= set(cmd.REFUSAL_REASONS), name
            assert spec.preconditions, name

    def test_the_digest_reproduces_from_the_command(self):
        sealed = seal(draft(cmd.SEAL_COLUMN, "c" * 64))
        assert sealed[cmd.COMMAND_DIGEST_FIELD] == cmd.compute_command_digest(sealed)
        assert cmd.validate_command(sealed) is not None

    def test_an_edited_command_is_refused(self):
        sealed = seal(draft(cmd.SEAL_COLUMN, "c" * 64))
        sealed["rationale"] = "changed after sealing"
        with pytest.raises(cmd.CampaignCommandError, match="does not reproduce"):
            cmd.validate_command(sealed)

    def test_lifecycle_fields_are_forbidden_on_the_intent(self):
        for name in ("outcome", "status", "produced", "terminated_at"):
            broken = dict(seal(draft(cmd.SEAL_COLUMN, "c" * 64)))
            broken[name] = "anything"
            with pytest.raises(cmd.CampaignCommandError):
                cmd.validate_command(broken)

    def test_the_preconditions_must_be_the_matrix_ones_in_order(self):
        body = draft(cmd.SEAL_CELL, "c" * 64)
        body["preconditions"] = list(reversed(body["preconditions"]))
        with pytest.raises(cmd.CampaignCommandError, match="must name exactly"):
            seal(body)

    def test_an_unknown_type_is_refused_by_code(self):
        body = draft(cmd.SEAL_COLUMN, "c" * 64)
        body["command_type"] = "SEAL_EVERYTHING"
        with pytest.raises(cmd.CampaignCommandError) as caught:
            seal(body)
        assert caught.value.code == cmd.COMMAND_TYPE_UNKNOWN

    def test_a_completed_termination_carries_no_refusal(self):
        sealed = seal(draft(cmd.SEAL_COLUMN, "c" * 64))
        with pytest.raises(cmd.CampaignCommandError, match="no refusal_reason"):
            cmd.terminated_payload(
                sealed, accepted_event_ref="a" * 64, outcome=cmd.OUTCOME_COMPLETED,
                refusal_reason=cmd.REFUSAL_RECORD_REFUSED,
            )

    def test_a_refusal_must_be_one_the_type_declares(self):
        sealed = seal(draft(cmd.SEAL_COLUMN, "c" * 64))
        with pytest.raises(cmd.CampaignCommandError, match="may refuse with"):
            cmd.terminated_payload(
                sealed, accepted_event_ref="a" * 64, outcome=cmd.OUTCOME_REFUSED,
                refusal_reason=cmd.REFUSAL_LADDER_CLOSED,
            )

    def test_diverging_fields_names_what_moved(self):
        first = seal(draft(cmd.SEAL_COLUMN, "c" * 64))
        second = seal(draft(cmd.SEAL_COLUMN, "d" * 64))
        assert cmd.diverging_fields(first, second) == ("target_id",)


class TestSubmit:
    def test_a_column_command_completes_and_produces_its_event(self, db):
        record = prepsup.column()
        command = seal(draft(cmd.SEAL_COLUMN, record["column_id"]))
        outcome = runner.submit(db, command, record=record)
        assert outcome.outcome == cmd.OUTCOME_COMPLETED
        assert outcome.replayed is False
        assert len(outcome.produced) == 1
        with cx.read_session(db) as conn:
            assert len(list(conn.execute("SELECT * FROM campaign_columns"))) == 1
            assert list(conn.execute("SELECT * FROM campaign_commands_open")) == []

    def test_the_accepted_event_precedes_the_domain_event(self, db):
        record = prepsup.column()
        runner.submit(db, seal(draft(cmd.SEAL_COLUMN, record["column_id"])), record=record)
        with cx.read_session(db) as conn:
            classes = [r["event_class"] for r in
                       conn.execute("SELECT event_class FROM events ORDER BY ledger_seq")]
        assert classes == [
            ev.CLASS_CAMPAIGN_COMMAND_ACCEPTED,
            ev.CLASS_CAMPAIGN_COLUMN_SEALED,
            ev.CLASS_CAMPAIGN_COMMAND_TERMINATED,
        ]

    def test_a_replay_returns_the_outcome_and_appends_nothing(self, db):
        record = prepsup.column()
        command = seal(draft(cmd.SEAL_COLUMN, record["column_id"]))
        first = runner.submit(db, command, record=record)
        before = event_count(db)
        again = runner.submit(db, command, record=record)
        assert again.replayed is True
        assert again.outcome == first.outcome
        assert again.produced == first.produced
        assert event_count(db) == before

    def test_the_same_id_with_different_content_is_divergent(self, db):
        record = prepsup.column()
        runner.submit(db, seal(draft(cmd.SEAL_COLUMN, record["column_id"])), record=record)
        moved = seal(draft(cmd.SEAL_COLUMN, record["column_id"], rationale="second thoughts"))
        with pytest.raises(runner.RunnerError) as caught:
            runner.submit(db, moved, record=record)
        assert caught.value.code == cmd.COMMAND_ID_DIVERGENT

    def test_a_second_seal_of_one_column_is_precondition_unmet_not_stale(self, db):
        # The preflight reads COLUMN_ABSENT and refuses early. PRECONDITION_UNMET means the
        # work was never admissible; COMMAND_STALE would mean the ledger moved under it.
        record = prepsup.column()
        runner.submit(db, seal(draft(cmd.SEAL_COLUMN, record["column_id"])), record=record)
        outcome = runner.submit(
            db, seal(draft(cmd.SEAL_COLUMN, record["column_id"], command_id="cmd-2")),
            record=prepsup.column(opened_at="2026-07-31T09:00:00Z"),
        )
        assert outcome.outcome == cmd.OUTCOME_REFUSED
        assert outcome.refusal_reason == cmd.REFUSAL_PRECONDITION_UNMET
        with cx.read_session(db) as conn:
            assert len(list(conn.execute("SELECT * FROM campaign_columns"))) == 1
            # Refused is closed, not open: nothing is left for a resume to finish.
            assert list(conn.execute("SELECT * FROM campaign_commands_open")) == []

    def test_a_record_that_does_not_reproduce_is_refused_not_raised(self, db):
        broken = dict(prepsup.column())
        broken["opened_at"] = "2026-01-01T00:00:00Z"
        command = seal(draft(cmd.SEAL_COLUMN, broken["column_id"], command_id="cmd-bad"))
        outcome = runner.submit(db, command, record=broken)
        assert outcome.outcome == cmd.OUTCOME_REFUSED
        assert outcome.refusal_reason == cmd.REFUSAL_RECORD_REFUSED
        with cx.read_session(db) as conn:
            assert list(conn.execute("SELECT * FROM campaign_columns")) == []
            # Closed, not left open: the record will not become valid on a retry.
            assert list(conn.execute("SELECT * FROM campaign_commands_open")) == []

    def test_a_refused_record_replays_to_its_refusal(self, db):
        broken = dict(prepsup.column())
        broken["opened_at"] = "2026-01-01T00:00:00Z"
        command = seal(draft(cmd.SEAL_COLUMN, broken["column_id"], command_id="cmd-bad"))
        runner.submit(db, command, record=broken)
        before = event_count(db)
        again = runner.submit(db, command, record=broken)
        assert again.replayed is True
        assert again.refusal_reason == cmd.REFUSAL_RECORD_REFUSED
        assert event_count(db) == before

    def test_each_seal_type_lands_its_own_projection(self, db):
        """The chain in the order the preconditions require: column, then candidate, then cell."""
        steps = (
            (cmd.SEAL_COLUMN, prepsup.column(), "campaign_columns", "column_id"),
            (cmd.SEAL_CANDIDATE_DECISION, prepsup.candidate(),
             "campaign_candidate_decisions", "candidate_decision_id"),
            (cmd.SEAL_CELL, cellsup.cell(), "campaign_cells", "cell_id"),
        )
        column_id = steps[0][1]["column_id"]
        candidate_id = steps[1][1]["candidate_decision_id"]
        # Each command states what it read: the column it was prepared against, and for a
        # cell, the candidate decision that admitted it.
        as_read = {
            "COLUMN_SEALED": column_id,
            "CANDIDATE_DECISION_SEALED": candidate_id,
        }
        for index, (command_type, record, table, key) in enumerate(steps):
            spec = cmd.COMMAND_MATRIX[command_type]
            body = draft(
                command_type, record[key], command_id=f"cmd-{index}",
                preconditions=[
                    {"name": name, "as_read": as_read.get(name),
                     "input_event_digest": None}
                    for name in spec.preconditions
                ],
            )
            outcome = runner.submit(db, seal(body), record=record)
            assert outcome.outcome == cmd.OUTCOME_COMPLETED, command_type
            with cx.read_session(db) as conn:
                assert len(list(conn.execute(f"SELECT * FROM {table}"))) == 1, command_type

    def test_a_cell_without_its_column_is_refused_before_anything_is_sealed(self, db):
        record = cellsup.cell()
        outcome = runner.submit(
            db, seal(draft(cmd.SEAL_CELL, record["cell_id"])), record=record
        )
        assert outcome.outcome == cmd.OUTCOME_REFUSED
        assert outcome.refusal_reason == cmd.REFUSAL_PRECONDITION_UNMET
        with cx.read_session(db) as conn:
            assert list(conn.execute("SELECT * FROM campaign_cells")) == []


class TestDerivedState:
    def seeded(self, db):
        append(db, ev.CLASS_CAMPAIGN_CELL_SEALED, cellsup.cell(), "seed-cell")
        append(db, ev.CLASS_HYPOTHESIS_SEALED, hysup.H1, "seed-h1")
        append(db, ev.CLASS_HYPOTHESIS_AUTHORIZATION_SEALED, attsup.AUTH_H1, "seed-a1")
        return hysup.H1["cell_id"]

    def test_state_is_derived_from_projections_only(self, db):
        cell_id = self.seeded(db)
        with cx.read_session(db) as conn:
            state = runner.derive_cell_state(conn, cell_id)
        assert state.sealed is True
        assert len(state.hypotheses) == 1
        assert state.authorized_ordinals() == {1}
        assert state.causal_ordinals() == set()
        assert state.next_ordinal == 1

    def test_an_open_command_is_derived_by_anti_join(self, db):
        record = prepsup.column()
        command = seal(draft(cmd.SEAL_COLUMN, record["column_id"]))
        append(db, ev.CLASS_CAMPAIGN_COMMAND_ACCEPTED,
               cmd.accepted_payload(command), command[cmd.COMMAND_ID_FIELD])
        with cx.read_session(db) as conn:
            assert [c["command_id"] for c in runner.open_commands(conn)] == ["cmd-1"]

    def test_an_unknown_cell_reads_as_unsealed(self, db):
        with cx.read_session(db) as conn:
            state = runner.derive_cell_state(conn, "f" * 64)
        assert state.sealed is False
        assert state.next_ordinal == 1


class TestLadder:
    def seed_cell(self, db):
        append(db, ev.CLASS_CAMPAIGN_CELL_SEALED, cellsup.cell(), "seed-cell")
        append(db, ev.CLASS_HYPOTHESIS_SEALED, hysup.H1, "seed-h1")
        append(db, ev.CLASS_HYPOTHESIS_AUTHORIZATION_SEALED, attsup.AUTH_H1, "seed-a1")
        return hysup.H1["cell_id"]

    def state(self, db, cell_id):
        with cx.read_session(db) as conn:
            return runner.derive_cell_state(conn, cell_id)

    def test_the_cap_is_the_contract_ordinals(self):
        assert runner.ORDINALS == hy.ORDINALS

    def test_h2_is_refused_while_h1_lacks_a_causal_attempt(self, db):
        cell_id = self.seed_cell(db)
        with pytest.raises(runner.RunnerError) as caught:
            runner.check_ladder(self.state(db, cell_id), 2)
        assert caught.value.code == cmd.REFUSAL_ORDINAL_UNAVAILABLE
        assert "1 is" in str(caught.value)

    def test_a_causal_attempt_opens_the_next_ordinal(self, db):
        cell_id = self.seed_cell(db)
        append(db, ev.CLASS_HYPOTHESIS_ATTEMPT_SEALED,
               attsup.attempt(run_event_id=RUN_A), "seed-att")
        state = self.state(db, cell_id)
        assert state.causal_ordinals() == {1}
        assert state.next_ordinal == 2
        runner.check_ladder(state, 2)

    def test_a_blocked_attempt_does_not_consume_the_ordinal(self, db):
        cell_id = self.seed_cell(db)
        append(db, ev.CLASS_HYPOTHESIS_ATTEMPT_SEALED,
               attsup.attempt(disposition=ha.BLOCKED_INFRASTRUCTURE, run_event_id=RUN_B),
               "seed-block")
        state = self.state(db, cell_id)
        assert state.causal_ordinals() == set()
        assert state.next_ordinal == 1
        with pytest.raises(runner.RunnerError):
            runner.check_ladder(state, 2)

    def test_an_ordinal_outside_the_contract_is_refused(self, db):
        cell_id = self.seed_cell(db)
        with pytest.raises(runner.RunnerError) as caught:
            runner.check_ladder(self.state(db, cell_id), 4)
        assert caught.value.code == cmd.REFUSAL_ORDINAL_UNAVAILABLE

    def test_a_propose_command_on_a_spent_ordinal_is_refused_and_recorded(self, db):
        cell_id = self.seed_cell(db)
        command = seal(propose_draft(cell_id, 2, command_id="cmd-ladder"))
        outcome = runner.submit(db, command, record=hysup.H2)
        assert outcome.outcome == cmd.OUTCOME_REFUSED
        assert outcome.refusal_reason == cmd.REFUSAL_ORDINAL_UNAVAILABLE
        with cx.read_session(db) as conn:
            # The refusal is a decision: accepted and terminated, no domain event.
            assert len(list(conn.execute(
                "SELECT * FROM campaign_commands_terminated WHERE outcome = 'REFUSED'"))) == 1
            assert len(list(conn.execute("SELECT * FROM campaign_commands_open"))) == 0
            assert len(list(conn.execute("SELECT * FROM campaign_hypotheses"))) == 1

    def test_a_refused_command_replays_to_its_refusal(self, db):
        cell_id = self.seed_cell(db)
        command = seal(propose_draft(cell_id, 2, command_id="cmd-ladder"))
        runner.submit(db, command, record=hysup.H2)
        before = event_count(db)
        again = runner.submit(db, command, record=hysup.H2)
        assert again.replayed is True
        assert again.outcome == cmd.OUTCOME_REFUSED
        assert event_count(db) == before


class TestWindowTerminationHasOneOwner:
    """The saga closes the command itself where it had to quarantine artifacts. The runner used
    to close it a second time, which the uniqueness index correctly refused -- so the caller got
    a raw WriterError instead of the outcome already recorded."""

    OPERATOR = {"kind": "OPERATOR", "id": "operator:mirko"}
    FILES = {"start.sh": b"#!/bin/sh\necho window\n",
             "projection.json": b'{"state":"SCRIPT_READY"}\n'}

    @pytest.fixture
    def artifacts(self, tmp_path):
        from Gepetto.E3.llmac.campaign import artifacts as art

        return art.ensure_layout(tmp_path / "artifacts")

    def window_command(self, command_id):
        from . import window_handoff_v1_test_support as whsup

        spec = cmd.COMMAND_MATRIX[cmd.OPEN_WINDOW]
        return seal({
            "command_schema_version": cmd.COMMAND_SCHEMA_VERSION,
            "command_id": command_id,
            "command_digest": None,
            "command_type": cmd.OPEN_WINDOW,
            "target_kind": spec.target_kind,
            "target_id": whsup.ROOT_A["cell_id"],
            "preconditions": [
                {"name": name, "as_read": None, "input_event_digest": None}
                for name in spec.preconditions
            ],
            "authority_ref": self.OPERATOR,
            "rationale": None,
        })

    def window_kwargs(self, artifacts):
        from . import window_handoff_v1_test_support as whsup

        return {
            "handoff": whsup.ROOT_A,
            "artifact_root": artifacts,
            "files": self.FILES,
            "requested_by_authority_ref": self.OPERATOR,
        }

    def accept_window(self, db, command):
        # Pre-persisting the intent is what a resume looks like, and it lets the saga run
        # without the six-precondition preflight this test is not about.
        return append(db, ev.CLASS_CAMPAIGN_COMMAND_ACCEPTED,
                      cmd.accepted_payload(command), command[cmd.COMMAND_ID_FIELD])

    def terminations(self, db, command_id):
        with cx.read_session(db) as conn:
            return [dict(r) for r in conn.execute(
                "SELECT command_id, outcome, refusal_reason FROM "
                "campaign_commands_terminated WHERE command_id = ?", (command_id,))]

    def seed_race(self, db, artifacts):
        """One window sealed for the cell/visit, and a second command aimed at the same one."""
        first = self.window_command("win-a")
        self.accept_window(db, first)
        runner.submit(db, first, window=self.window_kwargs(artifacts))
        second = self.window_command("win-b")
        self.accept_window(db, second)
        return second

    def test_a_proven_race_returns_the_recorded_outcome(self, db, artifacts):
        second = self.seed_race(db, artifacts)
        outcome = runner.submit(db, second, window=self.window_kwargs(artifacts))
        assert outcome.command_id == "win-b"
        assert outcome.outcome == cmd.OUTCOME_QUARANTINED
        assert outcome.refusal_reason == cmd.REFUSAL_PRECONDITION_UNMET
        # Not a replay: this invocation published, quarantined and closed the command.
        assert outcome.replayed is False

    def test_a_proven_race_writes_exactly_one_termination(self, db, artifacts):
        second = self.seed_race(db, artifacts)
        runner.submit(db, second, window=self.window_kwargs(artifacts))
        assert len(self.terminations(db, "win-b")) == 1

    def test_a_proven_race_still_quarantines_the_artifacts(self, db, artifacts):
        from Gepetto.E3.llmac.campaign import artifacts as art

        second = self.seed_race(db, artifacts)
        runner.submit(db, second, window=self.window_kwargs(artifacts))
        assert not art.published_path(artifacts, "win-b").exists()
        assert art.quarantine_path(artifacts, "win-b").is_dir()

    def test_no_writer_error_escapes_the_race_path(self, db, artifacts):
        second = self.seed_race(db, artifacts)
        # The defect this closes: the second termination collided with the uniqueness index.
        outcome = runner.submit(db, second, window=self.window_kwargs(artifacts))
        assert isinstance(outcome, runner.Outcome)

    def test_the_runner_still_terminates_what_the_saga_left_open(
        self, db, artifacts, monkeypatch
    ):
        from Gepetto.E3.llmac.campaign import window as window_mod

        command = self.window_command("win-open")
        self.accept_window(db, command)

        def refuse(*args, **kwargs):
            # A refusal the saga raises WITHOUT closing the command -- the common case, and
            # the one the runner owns.
            raise window_mod.WindowError("no next reading", cmd.REFUSAL_NEXT_READING_REFUSED)

        monkeypatch.setattr(window_mod, "open_window", refuse)
        outcome = runner.submit(db, command, window=self.window_kwargs(artifacts))
        assert outcome.outcome == cmd.OUTCOME_REFUSED
        assert outcome.refusal_reason == cmd.REFUSAL_NEXT_READING_REFUSED
        assert len(self.terminations(db, "win-open")) == 1

    def test_a_code_outside_the_refusal_matrix_still_surfaces(
        self, db, artifacts, monkeypatch
    ):
        from Gepetto.E3.llmac.campaign import window as window_mod

        command = self.window_command("win-raise")
        self.accept_window(db, command)

        def halt(*args, **kwargs):
            raise window_mod.WindowError("divergent", window_mod.DIVERGENT)

        monkeypatch.setattr(window_mod, "open_window", halt)
        with pytest.raises(window_mod.WindowError):
            runner.submit(db, command, window=self.window_kwargs(artifacts))
        assert self.terminations(db, "win-raise") == []

    def test_a_recorded_outcome_reads_the_row_it_was_given(self):
        row = {
            "command_id": "cmd-x",
            "outcome": cmd.OUTCOME_QUARANTINED,
            "produced": '["' + "a" * 64 + '"]',
            "refusal_reason": cmd.REFUSAL_PRECONDITION_UNMET,
        }
        outcome = runner._recorded_outcome(row, replayed=False)
        assert outcome.outcome == cmd.OUTCOME_QUARANTINED
        assert outcome.produced == ("a" * 64,)
        assert outcome.refusal_reason == cmd.REFUSAL_PRECONDITION_UNMET
        assert outcome.replayed is False

    def test_a_replay_of_a_closed_window_still_reads_as_replayed(self, db, artifacts):
        second = self.seed_race(db, artifacts)
        runner.submit(db, second, window=self.window_kwargs(artifacts))
        again = runner.submit(db, second, window=self.window_kwargs(artifacts))
        assert again.replayed is True
        assert again.outcome == cmd.OUTCOME_QUARANTINED
        assert len(self.terminations(db, "win-b")) == 1
