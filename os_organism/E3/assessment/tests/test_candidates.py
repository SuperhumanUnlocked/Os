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


def test_reference_without_execution_proof_never_projects(local):
    folder, output = local
    path = folder / "one.json"
    item = _input()
    fields = item["descriptor"]
    item["expected_image_id"] = "sha256:" + "e" * 64
    subject = AssessmentSubject.create(**fields, container_identity=item["expected_image_id"])
    store = cli.canonical_db_path()
    db.migrate(store)

    def record(index, **changes):
        facts = {key: {"value": value, "declared": value, "source": "fixture"}
                 for key, value in (("container_image_id", subject.container_identity), ("runtime_version", subject.runtime_version))}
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
    record(1)
    assert refresh()["status"] == "unqualified"
    record(2, role_qualification="NOT_QUALIFIED")
    assert refresh()["status"] == "unqualified"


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


def test_private_selection_refuses_ambiguity_source_and_drift(local, monkeypatch):
    from os_organism.E3.assessment import candidates

    folder, output = local
    path = folder / "one.json"
    path.write_text(json.dumps(_input()))
    duplicate = folder / "two.json"
    duplicate.write_bytes(path.read_bytes())
    output.write_bytes(b"stale")
    with pytest.raises(ValueError):
        cli._select_trial("primitive", folder.parent)
    duplicate.unlink()
    with monkeypatch.context() as patch:
        def guard(targets):
            if path in targets:
                raise db.SourceOriginError(provenance_snapshot.SourceRefusal.NOT_A_RELEASE, "scratch")

        patch.setattr(db, "require_release_source", guard)
        with pytest.raises(db.SourceOriginError):
            cli._select_trial("primitive", folder.parent)
    original = candidates._validated

    def drift(inputs):
        data = original(inputs)
        path.write_bytes(path.read_bytes() + b" ")
        return data

    monkeypatch.setattr(candidates, "_validated", drift)
    with pytest.raises(ValueError):
        cli._select_trial("primitive", folder.parent)
    assert output.read_bytes() == b"stale" and not cli.canonical_db_path().exists()


def _saved_candidate(shape):
    import hashlib

    from os_organism.E3.assessment.tests.test_ec_projection import SUBJECT
    from os_organism.EC.device_agents.deploy.manifests import canonical_asset_manifest

    item = _input(shape == "mia")
    if shape == "plain":
        fields = json.loads(json.dumps(SUBJECT))
        fields.pop("container_identity")
        fields["runtime_profile_id"] = shape
        item = dict(descriptor=fields, placement=PLACEMENT | {"image_tag": "26.09-py3"},
                    expected_image="nvcr.io/nvidia/vllm@sha256:" + "7" * 64)
    fields = item["descriptor"]
    model = [fields["model_artifact"], fields["model_revision"]]
    launch = fields["effective_launch_parameters"]
    inputs = {}
    for asset in launch.get("composition", {}).get("assets", []):
        key, kind = asset["mount_key"], asset["kind"]
        serving = key == ("model" if shape == "primitive" else "cache")
        sources = dict([model]) if serving else {"fixture/" + key: "a" * 40}
        recipe = ("verified " + key).encode()
        directory = kind != "overlay"
        name = "weights/part" if directory else key + ".py"
        if serving and kind == "cache":
            name = f"hub/models--{model[0].replace('/', '--')}/snapshots/{model[1]}/{name}"
        source = "/approved/" + (key if directory else name)
        manifest = dict(version=1, mount_key=key, kind=kind, sources=sources,
                        recipe_sha256="sha256:" + hashlib.sha256(recipe).hexdigest(),
                        members=[dict(path=name, length=3, sha256="sha256:" + "c" * 64)])
        asset["manifest_sha256"] = canonical_asset_manifest(manifest)[0]
        item["placement"]["mount_sources"][key] = source
        inputs[key] = dict(manifest=manifest, source=source, roots=["/approved"], sources=sources,
                           recipe_hex=recipe.hex(), directory=directory)
    return item, inputs, model


@pytest.mark.parametrize("shape", ["primitive", "mia", "plain"])
def test_saved_trial_command(local, tmp_path, monkeypatch, shape):
    """Cross the actual Assessment child boundary without touching a Device."""
    import hashlib
    from dataclasses import asdict
    from types import SimpleNamespace

    import yaml

    from os_organism.EC.device_agents.app.core import profile_inventory as inv
    from os_organism.EC.device_agents.app.core import resolver
    from os_organism.EC.device_agents.deploy import __main__ as deploy
    from os_organism.EC.device_agents.deploy import _trial as client
    from os_organism.EC.device_agents.deploy import _trial_prepare as preparation

    folder, output = local
    item, inputs, model = _saved_candidate(shape)
    fields = item["descriptor"]
    launch = fields["effective_launch_parameters"]

    (folder / "one.json").write_text(json.dumps(item))
    output.write_bytes(b"ignore this display")
    selected = json.loads(cli._select_trial(shape, folder.parent))
    target = dict(device_id=fields["hardware_provenance"]["device_id"], client_id=PLACEMENT["client_id"])
    auth = SimpleNamespace(machine=SimpleNamespace(name="fixture", ssh_user="test", host="fixture"),
                           target=target, release="d" * 64,
                           check=lambda: None, unresolved=lambda: False)
    approval = dict(**target, target="fixture", device=fields["device"], profile=shape, runtime=fields["runtime"],
                    revision=selected["revision"], image=selected["payload"]["container_image"], upstream=model,
                    budget=launch["gpu_memory_utilization"], inputs=inputs)
    path = tmp_path / "approval.json"
    (tmp_path / "runtime.local.json").write_text(json.dumps({"paths": {"data_dir": str(tmp_path)}}))
    monkeypatch.setenv("OS_ORGANISM_INSTANCE_DIR", str(tmp_path))
    monkeypatch.setattr(deploy, "production_refusal", lambda: None)
    monkeypatch.setattr(client, "_authority", lambda: auth)
    empty = asdict(inv.TrialSummary("local", "trial", "e" * 64, "EMPTY", None, None))
    monkeypatch.setattr(client.single_flight, "_DEFAULT_LOCKS_DIR", tmp_path / "locks")

    async def read(_):
        return empty

    monkeypatch.setattr(client, "_readback", read)
    captured = []

    def capture(order, package=None):
        cmd = client._intent(auth, order, package)
        captured.append(cmd)
        approved = cmd["launch"]
        assert approved["device"] == fields["device"]
        data = inv._trial_package(package, cmd["bundle"])
        spec = yaml.safe_load(data["files"][data["entry"]["spec"]])
        script = data["entry"]["start_script"]
        intent = resolver.Intent("trial", shape, selected["revision"], cmd["bundle"], script,
                                 tuple(approved["argv"]), "f" * 64, approved["budget"])
        resolver._check_command(intent, spec, script)
        assert cmd["previous"] == empty and cmd["changed"] == ["/approved/changed"]
        assert approved["expected_launch"] == data["expected_launch"]
        assert approved["image"] == data["image"] == approval["image"]
        if inputs:
            assert approved["assets"]["upstream"] == model
            assert approved["assets"]["container"]["mounts"] == selected["payload"]["cli_flags"]["container"]["mounts"]
            assert "COMPOSITION_PREVIEW.txt" in data["files"]
            assert "COMPOSED_LAUNCH_NOT_ADMITTED" in data["files"][script]
        else:
            assert approved["assets"] is None
        return asdict(inv.TrialSummary("local", "trial", "a" * 64, "ASSIGNED", "f" * 64, cmd["bundle"],
                                       shape, data["expected_launch"], data["revision"], data["image"]))

    monkeypatch.setattr(client, "transition", capture)

    def invoke():
        path.write_text(json.dumps(approval))
        return deploy.main(["trial", "assign", "--target", "fixture", "--profile", shape,
                            "--approval", str(path), "--sha256", hashlib.sha256(path.read_bytes()).hexdigest(),
                            "--generation", empty["generation"], "--changed", "/approved/changed"])

    if inputs:
        assert invoke() == 1  # old approval predates the listener binding
        approval["expected_launch"] = "0" * 64
        assert invoke() == 1
        row = preparation.plan_intake(selected["payload"], created_via="assessment", now="1970-01-01T00:00:00+00:00")
        _, manifests = preparation._assets(approval, selected["payload"]["cli_flags"])
        approval["expected_launch"] = preparation._generate(row.candidate, manifests)[0]
    else:
        # A matching candidate in both locations cannot authorize a different parent root.
        other = tmp_path / "other" / "assessment"
        (other / "candidates").mkdir(parents=True)
        (other / "candidates" / "one.json").write_bytes((folder / "one.json").read_bytes())
        with monkeypatch.context() as patch:
            patch.setattr(preparation, "store_dir", lambda name: other)
            assert invoke() == 1 and not captured
    assert invoke() == 0
    assert len(captured) == 1 and output.read_bytes() == b"ignore this display"
    assert not cli.canonical_db_path().exists()

    async def cached(_):
        return selected

    monkeypatch.setattr(preparation, "_project", cached)
    if inputs:
        key = "cache" if shape == "mia" else "model"
        for field, wrong in (("roots", ["/elsewhere"]), ("recipe_hex", "00"), ("source", "/approved/swap"),
                             ("sources", {model[0]: "b" * 40})):
            with monkeypatch.context() as patch:
                patch.setitem(inputs[key], field, wrong)
                assert invoke() == 1
    else:
        for field, wrong in (("device_id", "other"), ("runtime", "other"), ("budget", 0.5),
                             ("revision", "1" * 64), ("image", "wrong")):
            with monkeypatch.context() as patch:
                patch.setitem(approval, field, wrong)
                assert invoke() == 1
        async def change(_):
            path.write_bytes(b"changed")
            return empty

        monkeypatch.setattr(client, "_readback", change)
        assert invoke() == 1
    assert len(captured) == 1
