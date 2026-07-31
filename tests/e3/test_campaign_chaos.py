# ---
# Header_Standard: "V1.4"
# Title: "Campaign Saga Chaos Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.CampaignChaosTests"
# FilePath: "tests/e3/test_campaign_chaos.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-31"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The kill matrix: every point the window saga can be interrupted, and the ruled terminal
#   state each one must reach. No case may end in a raw traceback, and no case may leave
#   artifacts in the start-eligible tree that no event claims.
# Version: "0.1.0"
# DocID: "e3-llmac-campaign-chaos-tests-001"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.LLMAC.Campaign"]
# DependsOn: ["pip:pytest"]
# ---

"""One invariant is re-asserted after almost every case, whatever the case was: `published/`
holds nothing that no event claims. The start-eligible tree and the ledger agree, or the
artifacts are in quarantine.

A chaos suite that only checked the happy path recovered would miss exactly the states this
system was built to survive.
"""

import hashlib

import pytest

from Gepetto.E3.llmac.campaign import artifacts as art
from Gepetto.E3.llmac.campaign import command as cmd
from Gepetto.E3.llmac.campaign import window as win
from Gepetto.E3.llmac.ledger import connection as cx
from Gepetto.E3.llmac.ledger import events as ev
from Gepetto.E3.llmac.ledger import writer

from . import ledger_test_support as lts
from . import window_handoff_v1_test_support as whsup

OPERATOR = {"kind": "OPERATOR", "id": "operator:mirko"}
FILES = {
    "start.sh": b"#!/bin/sh\necho window\n",
    "projection.json": b'{"state":"SCRIPT_READY"}\n',
}


@pytest.fixture
def db(tmp_path):
    return lts.ledger_db(tmp_path)


@pytest.fixture
def root(tmp_path):
    return art.ensure_layout(tmp_path / "artifacts")


def command(command_id):
    spec = cmd.COMMAND_MATRIX[cmd.OPEN_WINDOW]
    return cmd.seal_command({
        "command_schema_version": cmd.COMMAND_SCHEMA_VERSION,
        "command_id": command_id,
        "command_digest": None,
        "command_type": cmd.OPEN_WINDOW,
        "target_kind": spec.target_kind,
        "target_id": whsup.ROOT_A["cell_id"],
        "preconditions": [
            {"name": n, "as_read": None, "input_event_digest": None}
            for n in spec.preconditions
        ],
        "authority_ref": OPERATOR,
        "rationale": None,
    })


def accept(db, body):
    return writer.append_event(
        db, event_class=ev.CLASS_CAMPAIGN_COMMAND_ACCEPTED,
        authority_ref=ev.CAMPAIGN_SEAL_AUTHORITY,
        payload=cmd.accepted_payload(body), operation_id=body[cmd.COMMAND_ID_FIELD],
    )


def run(db, root, body, **kwargs):
    return win.open_window(
        db, body, handoff=whsup.ROOT_A, artifact_root=root, files=FILES,
        requested_by_authority_ref=OPERATOR, **kwargs,
    )


def rows(db, table):
    with cx.read_session(db) as conn:
        return [dict(r) for r in conn.execute(f"SELECT * FROM {table} ORDER BY ledger_seq")]


def assert_tree_agrees_with_ledger(db, root):
    """Nothing start-eligible that no event claims, and no staging left inside it."""
    published = root / art.PUBLISHED_DIR
    claimed = {r["record_digest"] for r in rows(db, "campaign_handoffs")}
    for window_dir in (p for p in published.iterdir() if p.is_dir()):
        assert not window_dir.name.startswith(art.STAGING_PREFIX), (
            f"a staging directory survived inside published/: {window_dir.name}"
        )
        manifest = win.published_manifest(root, window_dir.name)
        assert manifest is not None, window_dir.name
        assert manifest["handoff_record_digest"] in claimed, (
            f"{window_dir.name} is start-eligible but no event claims its reading"
        )


class TestKillMatrix:
    def test_kill_before_publish_leaves_nothing(self, db, root):
        body = command("k1")
        accept(db, body)

        def die(files, manifest):
            raise win.WindowError("killed during verification", cmd.REFUSAL_RECORD_REFUSED)

        with pytest.raises(win.WindowError):
            run(db, root, body, verify=die)
        assert not art.published_path(root, "k1").exists()
        assert rows(db, "campaign_handoffs") == []
        assert_tree_agrees_with_ledger(db, root)

    def test_kill_between_publish_and_append_resumes(self, db, root):
        body = command("k2")
        accept(db, body)
        assert run(db, root, body, crash_after_publish=True) is None
        # Published and unclaimed: the one state the trichotomy exists for.
        assert art.published_path(root, "k2").is_dir()
        assert rows(db, "campaign_handoffs") == []
        assert run(db, root, body).outcome == cmd.OUTCOME_COMPLETED
        assert_tree_agrees_with_ledger(db, root)

    def test_kill_during_append_quarantines_and_terminates(self, db, root, monkeypatch):
        body = command("k3")
        accept(db, body)

        def explode(*args, **kwargs):
            raise writer.WriterError(f"{writer.COMMAND_STALE}: killed mid-append")

        monkeypatch.setattr(writer, "append_event_group", explode)
        with pytest.raises(win.WindowError) as caught:
            run(db, root, body)
        monkeypatch.undo()
        assert caught.value.code == cmd.REFUSAL_PRECONDITION_UNMET
        assert rows(db, "campaign_handoffs") == []
        assert not art.published_path(root, "k3").exists()
        assert art.quarantine_path(root, "k3").is_dir()
        assert rows(db, "campaign_commands_terminated")[0]["outcome"] == cmd.OUTCOME_QUARANTINED
        assert_tree_agrees_with_ledger(db, root)

    def test_a_surviving_staging_directory_is_never_start_eligible(self, db, root):
        staging = art.staging_path(root, "k4")
        staging.mkdir(parents=True)
        (staging / "start.sh").write_bytes(b"half written")
        assert staging.name.startswith(art.STAGING_PREFIX)
        assert win.published_manifest(root, "k4") is None
        body = command("k4")
        accept(db, body)
        assert run(db, root, body).outcome == cmd.OUTCOME_COMPLETED
        assert not staging.exists()
        assert_tree_agrees_with_ledger(db, root)

    def test_a_tampered_published_artifact_halts(self, db, root):
        body = command("k5")
        accept(db, body)
        run(db, root, body, crash_after_publish=True)
        (art.published_path(root, "k5") / "start.sh").write_bytes(b"tampered")
        with pytest.raises(win.WindowError, match="nothing is adopted"):
            run(db, root, body)
        # Halted: neither adopted nor removed, and no terminal event invented.
        assert art.published_path(root, "k5").is_dir()
        assert not art.quarantine_path(root, "k5").exists()
        assert rows(db, "campaign_commands_terminated") == []

    def test_a_second_window_over_one_reading_quarantines(self, db, root):
        first = command("k6a")
        accept(db, first)
        run(db, root, first)
        second = command("k6b")
        accept(db, second)
        with pytest.raises(win.WindowError) as caught:
            run(db, root, second)
        assert caught.value.code == cmd.REFUSAL_PRECONDITION_UNMET
        assert not art.published_path(root, "k6b").exists()
        assert_tree_agrees_with_ledger(db, root)

    def test_every_refusal_this_saga_can_raise_is_in_the_closed_vocabulary(self):
        assert set(cmd.COMMAND_MATRIX[cmd.OPEN_WINDOW].refusals) <= set(cmd.REFUSAL_REASONS)
        assert set(win.ORPHAN_CLASSES) == {win.RESUMABLE, win.STALE, win.DIVERGENT}

    def test_the_published_manifest_binds_the_bytes_a_resume_checks(self, db, root):
        body = command("k7")
        accept(db, body)
        run(db, root, body, crash_after_publish=True)
        bound = win.published_manifest(root, "k7")["artifact_digests"]
        for name, payload in FILES.items():
            assert bound[name] == hashlib.sha256(payload).hexdigest()


class TestPendingSet:
    def test_the_pending_set_is_finalized_minus_ingested(self, tmp_path):
        from Gepetto.E3.llmac.ledger import bundles as bnd

        gate = lts.build_gate(tmp_path / "gate")
        db = lts.ledger_db(tmp_path)
        assert len(bnd.pending_bundles(db, gate["root"])) == 3
        bnd.ingest_pending(db, gate["root"])
        assert bnd.pending_bundles(db, gate["root"]) == []

    def test_re_running_ingest_is_a_no_op_by_digest(self, tmp_path):
        from Gepetto.E3.llmac.ledger import bundles as bnd

        gate = lts.build_gate(tmp_path / "gate")
        db = lts.ledger_db(tmp_path)
        first = bnd.ingest_pending(db, gate["root"])
        again = bnd.ingest_pending(db, gate["root"])
        assert first.appended > 0
        assert again.appended == 0
        assert again.no_ops == again.total

    def test_a_working_bundle_is_never_pending(self, tmp_path):
        from Gepetto.E3.llmac.ledger import bundles as bnd

        gate = lts.build_gate(tmp_path / "gate")
        lts.add_working_bundle(gate["root"])
        db = lts.ledger_db(tmp_path)
        bnd.ingest_pending(db, gate["root"])
        assert bnd.pending_bundles(db, gate["root"]) == []
