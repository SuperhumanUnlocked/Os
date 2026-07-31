# ---
# Header_Standard: "V1.4"
# Title: "Campaign Specification Registration Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.CampaignSpecificationTests"
# FilePath: "tests/e3/test_campaign_specifications.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-31"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The two specification artifact kinds: registered REGISTER_ONLY and never evidence-eligible,
#   claimed by neither reconciliation sweep, and read back with the content digest re-checked
#   against the fact on every read.
# Version: "0.1.0"
# DocID: "e3-llmac-campaign-specification-tests-001"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.LLMAC.Campaign"]
# DependsOn: ["pip:pytest"]
# ---

"""The eligibility assertions are the point of this file. A profile and a resolved launch are
specifications -- what was asked for -- so registering them must buy provenance and a tamper
anchor and nothing else. A test that only checked the row existed would not notice the day one
of them became admissible as evidence.

The read helper is asserted against a file edited AFTER registration, because verifying once
at registration proves only what the file was then.
"""

import json

import pytest

from Gepetto.E3.llmac.campaign import specifications as spec
from Gepetto.E3.llmac.ledger import connection as cx
from Gepetto.E3.llmac.ledger import events as ev
from Gepetto.E3.llmac.ledger import reconcile as rec

from . import ledger_test_support as lts

PROFILE_REF = "specifications/profile-1.json"
LAUNCH_REF = "specifications/resolved-launch-1.json"


@pytest.fixture
def db(tmp_path):
    return lts.ledger_db(tmp_path)


@pytest.fixture
def root(tmp_path):
    directory = tmp_path / "artifacts"
    (directory / "specifications").mkdir(parents=True)
    return directory


def write(root, ref, body):
    path = root / ref
    path.write_text(json.dumps(body, indent=2), encoding="utf-8")
    return path


def register(db, root, ref, kind, body):
    return spec.register(db, artifact_ref=ref, artifact_kind=kind, path=write(root, ref, body))


def artifact_row(db, ref):
    with cx.read_session(db) as conn:
        return dict(conn.execute(
            "SELECT * FROM source_artifacts WHERE artifact_ref = ?", (ref,)
        ).fetchone())


class TestKindRegistration:
    def test_both_kinds_are_declared(self):
        assert spec.PROFILE_ARTIFACT_KIND in ev.ARTIFACT_KINDS
        assert spec.RESOLVED_LAUNCH_ARTIFACT_KIND in ev.ARTIFACT_KINDS
        assert spec.SPECIFICATION_KINDS == ("PROFILE_RECORD", "RESOLVED_LAUNCH")

    def test_neither_is_claimed_by_a_reconciliation_sweep(self):
        # They live in the artifact root, which is neither transport root; a sweep that
        # claimed them would report every window as an unaccounted harvest or gate file.
        for kind in spec.SPECIFICATION_KINDS:
            assert kind not in rec.HARVEST_ARTIFACT_KINDS
            assert kind not in rec.GATE_ARTIFACT_KINDS

    def test_an_unknown_kind_is_refused(self, db, root):
        with pytest.raises(spec.SpecificationError, match="not a specification kind"):
            register(db, root, PROFILE_REF, "RECORD", {"a": 1})


class TestEligibility:
    def test_a_profile_registers_as_register_only_and_never_as_evidence(self, db, root):
        register(db, root, PROFILE_REF, spec.PROFILE_ARTIFACT_KIND, {"profile": 1})
        row = artifact_row(db, PROFILE_REF)
        assert row["ingest_disposition"] == ev.DISPOSITION_REGISTER_ONLY
        assert row["evidence_eligible"] == 0
        assert row["artifact_kind"] == spec.PROFILE_ARTIFACT_KIND

    def test_a_resolved_launch_registers_the_same_way(self, db, root):
        register(db, root, LAUNCH_REF, spec.RESOLVED_LAUNCH_ARTIFACT_KIND, {"launch": 1})
        row = artifact_row(db, LAUNCH_REF)
        assert row["ingest_disposition"] == ev.DISPOSITION_REGISTER_ONLY
        assert row["evidence_eligible"] == 0

    def test_the_fact_carries_the_content_digest_and_size(self, db, root):
        path = write(root, PROFILE_REF, {"profile": 1})
        spec.register(db, artifact_ref=PROFILE_REF,
                      artifact_kind=spec.PROFILE_ARTIFACT_KIND, path=path)
        row = artifact_row(db, PROFILE_REF)
        assert row["content_digest"] == spec.content_digest(path)
        assert row["byte_size"] == path.stat().st_size

    def test_the_registration_is_idempotent(self, db, root):
        body = {"profile": 1}
        first = register(db, root, PROFILE_REF, spec.PROFILE_ARTIFACT_KIND, body)
        again = register(db, root, PROFILE_REF, spec.PROFILE_ARTIFACT_KIND, body)
        assert first.inserted is True
        assert again.inserted is False
        assert again.event_digest == first.event_digest

    def test_registering_an_absent_file_is_refused(self, db, root):
        with pytest.raises(spec.SpecificationError, match="not found"):
            spec.register(db, artifact_ref=PROFILE_REF,
                          artifact_kind=spec.PROFILE_ARTIFACT_KIND,
                          path=root / "nothing.json")


class TestVerifiedRead:
    def test_a_registered_specification_reads_back(self, db, root):
        body = {"profile": 1, "startup_profile_hash": "a" * 64}
        register(db, root, PROFILE_REF, spec.PROFILE_ARTIFACT_KIND, body)
        with cx.read_session(db) as conn:
            assert spec.read_verified(
                conn, root, PROFILE_REF, spec.PROFILE_ARTIFACT_KIND
            ) == body

    def test_a_file_edited_after_registration_is_refused(self, db, root):
        register(db, root, PROFILE_REF, spec.PROFILE_ARTIFACT_KIND, {"profile": 1})
        write(root, PROFILE_REF, {"profile": 2})  # same path, different content
        with cx.read_session(db) as conn:
            with pytest.raises(spec.SpecificationError, match="changed after registration"):
                spec.read_verified(conn, root, PROFILE_REF, spec.PROFILE_ARTIFACT_KIND)

    def test_an_unregistered_specification_is_refused(self, db, root):
        write(root, PROFILE_REF, {"profile": 1})
        with cx.read_session(db) as conn:
            with pytest.raises(spec.SpecificationError, match="not registered"):
                spec.read_verified(conn, root, PROFILE_REF, spec.PROFILE_ARTIFACT_KIND)

    def test_a_registered_but_absent_file_is_refused(self, db, root):
        path = write(root, PROFILE_REF, {"profile": 1})
        spec.register(db, artifact_ref=PROFILE_REF,
                      artifact_kind=spec.PROFILE_ARTIFACT_KIND, path=path)
        path.unlink()
        with cx.read_session(db) as conn:
            with pytest.raises(spec.SpecificationError, match="registered but absent"):
                spec.read_verified(conn, root, PROFILE_REF, spec.PROFILE_ARTIFACT_KIND)

    def test_the_digest_is_re_checked_on_every_read_not_cached(self, db, root):
        body = {"profile": 1}
        register(db, root, PROFILE_REF, spec.PROFILE_ARTIFACT_KIND, body)
        with cx.read_session(db) as conn:
            assert spec.read_verified(
                conn, root, PROFILE_REF, spec.PROFILE_ARTIFACT_KIND) == body
            write(root, PROFILE_REF, {"profile": 99})
            with pytest.raises(spec.SpecificationError, match="changed after registration"):
                spec.read_verified(conn, root, PROFILE_REF, spec.PROFILE_ARTIFACT_KIND)
