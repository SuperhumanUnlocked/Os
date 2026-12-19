"""Scratch-only display publication, refusal and exact evidence boundaries."""
import json

import pytest

from os_organism.E3.assessment import assessment_db as db
from os_organism.E3.assessment import assessment_db_cli as cli
from os_organism.E3.assessment import provenance_snapshot
from os_organism.E3.assessment.contracts import AssessmentSubject
from os_organism.E3.assessment.method_v2 import plan_identity
from os_organism.E3.assessment.method_v2_screen import METHOD_REVISION
from os_organism.E3.assessment.tests.test_assessment_db import run
from os_organism.E3.assessment.tests.test_ec_projection import PLACEMENT, _composed_case
from os_organism.E3.assessment.tests.test_method_v2_runner import offline_subject_probe  # noqa: F401
from os_organism.persistence import state_root


@pytest.fixture
def local(tmp_path, monkeypatch):
    monkeypatch.setitem(state_root._CACHE, None, tmp_path)
    folder, output = cli.candidate_paths(cli.canonical_db_path())
    folder.mkdir(parents=True)
    return folder, output


def _input(mia=False):
    subject, sources = _composed_case(mia)
    fields = subject.to_dict()
    del fields["subject_identity"], fields["schema_version"]
    fields["runtime_profile_id"] = "mia" if mia else "primitive"
    return {"descriptor": fields, "expected_image": fields.pop("container_identity"),
            "placement": PLACEMENT | {"mount_sources": sources}}


def _read(output):
    assert cli.main(["refresh-candidates"]) == 0
    return json.loads(output.read_bytes())


def test_local_list_before_pretest_and_upgrade(local, tmp_path, monkeypatch):
    folder, output = local
    first = _input()
    (folder / "a.json").write_text(json.dumps(first))
    (folder / "z.json").write_text(json.dumps(_input(True)))
    listing = _read(output)
    rows = listing["candidates"]
    assert [row["runtime_profile_id"] for row in rows] == ["mia", "primitive"]
    assert {row["status"] for row in rows} == {"unqualified"}
    assert not cli.canonical_db_path().exists()
    original = output.read_bytes()
    assert b"/fixture" not in original and b"start.sh" not in original
    _read(output)
    assert output.read_bytes() == original
    first["descriptor"]["runtime_version"] = "27.01"
    (folder / "a.json").write_text(json.dumps(first))
    updated = _read(output)["candidates"][1]
    assert updated["display_name"] == rows[1]["display_name"]
    assert updated["profile_revision"] != rows[1]["profile_revision"]
    monkeypatch.setitem(state_root._CACHE, None, tmp_path / "other")
    other = _read(cli.candidate_paths(cli.canonical_db_path())[1])
    assert other["instance"] != listing["instance"] and other["candidates"] == []
    assert cli.main(["--db", str(tmp_path / "x"), "refresh-candidates"]) == cli.EXIT_USAGE


def test_all_or_nothing(local, monkeypatch, capsys):
    folder, output = local
    good = _input()
    (folder / "one.json").write_text(json.dumps(good))
    bad = folder / "two.json"
    second = _input(True)
    repeated = json.dumps(second).replace('"device":', '"device": "other", "device":')
    secret = json.dumps(second).replace('"max_num_seqs":', '"api_key": "private", "max_num_seqs":')
    for data in (json.dumps(good), repeated, secret, "{" * 65537,
                 json.dumps(_input(True) | {"expected_image": "latest"})):
        _read(output)
        bad.write_text(data)
        assert cli.main(["refresh-candidates"]) == cli.EXIT_REFUSED
        assert not output.exists()
        bad.unlink()
    _read(output)

    def interrupted(*args):
        raise OSError("secret detail")

    monkeypatch.setattr("os.replace", interrupted)
    assert cli.main(["refresh-candidates"]) == cli.EXIT_REFUSED
    assert not output.exists() and "secret detail" not in capsys.readouterr().err
    assert not list(output.parent.glob("*.tmp"))


def test_input_escape_and_source_refusal(local, tmp_path, monkeypatch):
    folder, output = local
    path = folder / "one.json"
    outside = tmp_path / "external.json"
    outside.write_text(json.dumps(_input()))
    path.hardlink_to(outside)
    assert cli.main(["refresh-candidates"]) == cli.EXIT_REFUSED
    assert outside.exists() and not output.exists()
    path.unlink()
    path.write_bytes(outside.read_bytes())
    _read(output)
    before = output.read_bytes()
    seen = set()

    def guard(targets):
        seen.update(targets)
        if path in seen:
            raise db.SourceOriginError(provenance_snapshot.SourceRefusal.NOT_A_RELEASE, "scratch")

    monkeypatch.setattr(db, "require_release_source", guard)
    assert cli.main(["refresh-candidates"]) == cli.EXIT_REFUSED
    assert {path, folder, output, cli.canonical_db_path()} <= seen
    assert output.read_bytes() == before


def test_observed_outcomes_only(local):
    folder, output = local
    path = folder / "one.json"
    item = _input()
    fields = item["descriptor"]
    item["expected_image_id"] = "sha256:" + "e" * 64
    subject = AssessmentSubject.create(**fields, container_identity=item["expected_image_id"])
    store = cli.canonical_db_path()
    db.migrate(store)

    def record(index, image, **changes):
        facts = {key: {"value": value, "declared": value, "source": "fixture"}
                 for key, value in (("container_image_id", image), ("runtime_version", subject.runtime_version))}
        snapshot = provenance_snapshot.capture_instrument_snapshot(
            observed_subject_facts=facts, conditions={"runner_mode": "NORMAL", "readiness_evidence": [reference],
                                                     "calibration_completed": False, "calibration_evidence": [],
                                                     "frozen_confirmation": True})
        db.record_run(store, run(snapshot, subject=subject, run_identity=f"run-{index}", assessment_intent="NEW",
                                 method_plan_identity=plan_identity(), method_revision=METHOD_REVISION,
                                 recorded_at=f"2026-10-04T12:00:0{index}+00:00", **changes))

    def refresh():
        path.write_text(json.dumps(item))
        return _read(output)["candidates"][0]

    reference = "profile_revision:" + refresh()["profile_revision"]
    record(1, subject.container_identity)
    exact = refresh()
    assert exact["status"] == "qualified"
    for key in ("hardware_provenance", "sampling_parameters"):
        before = fields[key]
        fields[key] = before | ({"device_id": "other"} if key == "hardware_provenance" else {"temperature": 0.7})
        stale = refresh()
        assert stale["status"] == "unqualified" and stale["profile_revision"] == exact["profile_revision"]
        fields[key] = before
    item["placement"]["port"] += 1
    assert refresh()["status"] == "unqualified"
    item["placement"]["port"] -= 1
    record(2, "different")
    assert refresh()["status"] == "unqualified"
    record(3, subject.container_identity, role_qualification="NOT_QUALIFIED")
    assert refresh()["status"] == "failed"


def test_display_failure_does_not_lose_run(local, tmp_path):
    from os_organism.E3.assessment.tests.test_method_v2_publish import scope_of

    folder, output = local
    _read(output)
    (folder / "broken.json").write_text("{")
    store = cli.canonical_db_path()
    db.migrate(store)
    scope, summary = scope_of(tmp_path)
    assert cli.main(["publish", "--scope", str(scope)]) == 0
    assert db.read_run(store, summary["run_id"]) and not output.exists()
