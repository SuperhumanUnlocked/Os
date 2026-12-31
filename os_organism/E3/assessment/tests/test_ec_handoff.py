"""BL-157 AP-3A: the governed handoff of an adoption ruling to the EC Registry.

Every Registry here is a temp database prepared by EC's own migrations, and every
write goes through EC's operator CLI. `--registry` has no default, so no test can
reach the productive Registry by leaving it out.
Tests marked `tier_b` protect shape/format only; T1/T2 plans deselect them, so they run only at T3 or in a manual run.
"""
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from os_organism.E3.assessment import assessment_db as db
from os_organism.E3.assessment import assessment_db_cli as cli
from os_organism.E3.assessment import ec_handoff, provenance_snapshot
from os_organism.E3.assessment import method_v2_summary as projection
from os_organism.E3.assessment.ec_handoff import (
    HandoffAction,
    HandoffError,
    HandoffFailure,
)
from os_organism.E3.assessment.method_v2 import plan_identity
from os_organism.E3.assessment.tests._contract_cache import (  # noqa: F401
    cached_method_contract,
    frozen_method_contract,
)
from os_organism.E3.assessment.tests.test_assessment_db import (
    _junction,
    _migrations_up_to,
    ruling,
    run,
)
from os_organism.E3.assessment.tests.test_ec_projection import K3, PLACEMENT, subject
from os_organism.EC.registry.test_support import apply_registry_migrations
from os_organism.MK.governance.testing import (
    SlotActivation,
    provision_test_governance_db,
)

NOW = "2026-10-04T15:00:00+00:00"


@pytest.fixture(scope="module")
def snapshot():
    return provenance_snapshot.capture_instrument_snapshot()


@pytest.fixture
def registry(tmp_path):
    path = tmp_path / "registry" / "registry.db"
    path.parent.mkdir()
    apply_registry_migrations(path)
    return path


@pytest.fixture
def governance(tmp_path):
    """A scratch MK governance DB built from MK's own migrations and seeds: EC
    checks the placement client against it. No live file is read or copied
    (BL-157 AP-4-pre F3; BL-162 WO-1a-B)."""
    directory = tmp_path / "governance"
    directory.mkdir()
    return provision_test_governance_db(
        directory,
        activate=[SlotActivation(slot=PLACEMENT["client_id"], display_name="handoff placement")],
    )


@pytest.fixture
def store(tmp_path):
    path = tmp_path / "assessment.db"
    db.migrate(path)
    return path


def ruled(store, snapshot, run_identity="method-v2-0001", **subject_changes):
    """Record one current, qualifying run of `subject(**subject_changes)` and rule on it."""
    db.record_run(store, run(snapshot, run_identity=run_identity, subject=subject(**subject_changes),
                             method_plan_identity=plan_identity()))
    ruling, _ = db.rule_on_run(store, run_identity, ruled_by="operator", rationale="pilot",
                               ruled_on="2026-10-04T14:00:00+00:00", method_plan_identity=plan_identity())
    return ruling.ruling_identity


def rows(registry):
    with sqlite3.connect(registry) as conn:
        return conn.execute("SELECT runtime_profile_id, created_via FROM runtime_instances").fetchall()


def handoffs(store):
    with sqlite3.connect(store) as conn:
        return conn.execute("SELECT * FROM ec_handoffs").fetchall()


# --- CREATE ---------------------------------------------------------------------------

def test_confirmed_composed_recovery(store, registry, governance, tmp_path, monkeypatch):
    """Only SSH and the active release are simulated. Use real EC generation, hooks and stores."""
    import hashlib
    from contextlib import asynccontextmanager, redirect_stdout
    from io import StringIO

    from os_organism.E3.assessment import candidates, observation, trial
    from os_organism.E3.assessment.tests.test_candidates import _saved_candidate
    from os_organism.EC.device_agents.deploy import _handoff as device
    from os_organism.EC.device_agents.deploy import _trial, _trial_prepare, binding
    from os_organism.EC.profiles import reconcile
    from os_organism.EC.registry import _handoff as ec
    from os_organism.EC.registry import cli as registry_cli
    from os_organism.EC.registry import store as registry_store
    from os_organism.EC.registry.tooling import RegistryTooling

    item, inputs, model = _saved_candidate("mia")
    image = item["expected_image_id"] = "sha256:" + "e" * 64
    selected, fields, _, payload, _ = candidates._candidate(db.canonical_json(item))
    actual = candidates.AssessmentSubject.create(**fields, container_identity=image)
    row = _trial_prepare.plan_intake(payload, created_via="assessment", now=NOW).candidate
    target = dict(device_id=fields["hardware_provenance"]["device_id"], client_id=row.client_id)
    approval = dict(**target, target="fixture", device=row.device, profile="mia", runtime=row.runtime,
                    revision=selected["profile_revision"], image=row.container_image, upstream=model,
                    budget=row.kv_cache_budget_default, inputs=inputs)
    _, manifests = _trial_prepare._assets(approval, payload["cli_flags"])
    approval["expected_launch"] = _trial_prepare._generate(row, manifests)[0]
    placement = dict(candidate=item, approval=approval)
    run_id = "method-v2-trial-fixture"
    b = dict(agent="http://127.0.0.1:8000", endpoint="http://127.0.0.1:8199/v1", instance_id="1"*64,
             session_id="2"*64, bundle_id="3"*64, expected_launch=approval["expected_launch"],
             subject_identity=actual.subject_identity, profile_revision=approval["revision"], port=row.port,
             container=row.container_name, client_id=row.client_id)
    route = b["agent"] + observation.OBSERVATION_PATH.format(name=b["container"])
    seen = dict(container_id=b["instance_id"], image_id=image, observed_at=NOW,
                source_route=route, target_endpoint=b["endpoint"], run_binding=run_id)

    def observed(value, source):
        return dict(status="OBSERVED", value=value, declared=value, equal_to_declared=True, source="GET " + source)

    snapshot = candidates.InstrumentSnapshot.from_payload(dict(
        schema=provenance_snapshot.SNAPSHOT_SCHEMA,
        repository=dict(revision=provenance_snapshot.observed("4"*40, source="release.json commit")),
        trial=dict(binding=b, pre=seen, post=seen, detail=trial.expected(b, actual)),
        subject=dict(container_image_id=observed(image, route),
                     runtime_version=observed(row.runtime_version, "http://127.0.0.1:8199/version")),
        run_conditions=dict(runner_mode="NORMAL", frozen_confirmation=True,
                            readiness_evidence=["fixture", "profile_revision:" + approval["revision"]])))
    facts = dict(method_plan_identity=plan_identity(), method_revision=candidates.METHOD_REVISION)
    db.record_run(store, run(snapshot, subject=actual, run_identity=run_id, assessment_intent="NEW", **facts))
    body = dict(**facts, subject_identity=actual.subject_identity, qualification_evidence_mode="DIRECT_NORMAL",
                evidence_as_of=NOW, gate=dict(workload="PASS", governance=dict(verdict="PASS")),
                role_qualification="QUALIFIED", origin=dict(kind="RUN", run_identity=run_id),
                source_digest="sha256:" + "a"*64)
    bench = "sha256:" + hashlib.sha256(b"assessment-benchmark-v1\0" + db.canonical_json(body)).hexdigest()
    db.record_benchmark(store, dict(body, benchmark_identity=bench), recorded_at=NOW)
    ruling, _ = db.rule_on_run(store, run_id, ruled_by="PL", rationale="integrate", ruled_on=NOW,
                               method_plan_identity=plan_identity())
    machine = binding.Binding("fixture", "dgx_spark", "127.0.0.1", "test", "test", "test",
                              row.client_id, "agent", target["device_id"], "test", "uv")
    auth = _trial._Authority(machine, b["agent"], "a"*64, "trust", tmp_path)
    monkeypatch.setattr(_trial, "_authority", lambda: auth)
    monkeypatch.setattr(_trial.single_flight, "_DEFAULT_LOCKS_DIR", tmp_path)
    monkeypatch.setattr(registry_store, "is_state_root_registry", lambda path: path == registry)
    monkeypatch.setattr(reconcile, "production_refusal", lambda *a: None)
    bindings = {row.client_id: machine}
    monkeypatch.setattr(reconcile, "load_bindings_or_empty", lambda: bindings)
    state = dict(approved=False, synced=False, covered=True, machine="original", invocation="running",
                 info=dict(profile_bundle_id="previous"), trial=dict(session_id="newer"))
    actions = []

    @asynccontextmanager
    async def channel(_):
        async def send(*frames):
            if len(frames) == 2:
                assert json.loads(frames[0])["expected"]["local_image"] == image
                return
            action = json.loads(frames[0])
            actions.append(action)
            if action == "approve":
                state.update(approved=True)
            if action == "sync":
                state.update(synced=True)
                raise EOFError("lost result")

        async def receive(**kwargs):
            return json.dumps(state).encode()
        yield SimpleNamespace(send=send, receive=receive)

    monkeypatch.setattr(device, "channel", channel)
    monkeypatch.setattr(ec, "DEFAULT_DB_REGISTRY", {k: SimpleNamespace(db_path=v) for k, v in
                        dict(registry=registry, assessment=store, governance=governance).items()})
    monkeypatch.setattr(ec, "is_state_root_registry", lambda path: Path(path) == registry)
    original = ec_handoff._ec

    def child(path, mk, *args, **kwargs):
        if "--confirmed-handoff" not in args:
            return original(path, mk, *args, **kwargs)
        with redirect_stdout(StringIO()) as output:
            code = registry_cli.main(["--db", str(path), "--governance-db", str(mk), *args])
        return SimpleNamespace(returncode=code, stdout=output.getvalue())

    monkeypatch.setattr(ec_handoff, "_ec", child)

    def invoke(confirm=None):
        return ec_handoff.handoff(store, ruling.ruling_identity, placement, registry=registry, governance=governance,
                                  source_root=LANE_ROOT, confirm=confirm, apply=confirm is not None, now=NOW)

    def preview():
        return invoke().productive["confirmation"]

    for choice in ("DEFER", "ADOPT"):
        db.set_disposition(store, run_id, disposition=choice, decided_by="PL", rationale="test", decided_at=NOW)
        if choice == "DEFER":
            with pytest.raises(HandoffError):
                invoke()
            assert not actions
    first = preview()
    state.update(invocation="restarted")
    with pytest.raises(HandoffError):
        invoke(first)
    assert not rows(registry) and "approve" not in actions
    with monkeypatch.context() as patch:
        def fail(*args):
            raise OSError("failed commit")
        patch.setattr(RegistryTooling, "add_instance", fail)
        with pytest.raises(OSError):
            invoke(preview())
    assert state["approved"] and not rows(registry) and not handoffs(store) and "sync" not in actions
    with monkeypatch.context() as patch:
        add = RegistryTooling.add_instance

        def substitute(tooling, instance):
            bindings[row.client_id] = None
            return add(tooling, instance)

        patch.setattr(RegistryTooling, "add_instance", substitute)
        patch.setattr(db, "record_handoff", lambda *a, **kw: fail())
        with pytest.raises(OSError):
            invoke(preview())
    assert rows(registry) and not handoffs(store) and "sync" not in actions
    bindings[row.client_id] = machine
    status = invoke(preview())
    assert not status.productive["state"]["synced"] and actions.count("sync") == 1
    assert len(handoffs(store)) == 1 and status.action is HandoffAction.UNCHANGED
    assert not invoke(preview()).applied and actions.count("sync") == actions.count("approve") == 1
    def standalone():
        with registry_store.RegistryStore(registry) as fresh:
            return reconcile.reconcile_all(store=fresh, bindings=bindings)

    assert standalone().ok
    path = device.receipt_path(auth, [row])
    original_receipt = path.read_bytes()
    with monkeypatch.context() as changed:
        changed.setattr(device, "generation_id", lambda: "other-generation")
        assert not standalone().ok and not invoke().productive["receipt"]
    assert standalone().ok and path.read_bytes() == original_receipt
    snapshot_rows = rows(registry)
    pinned = preview()
    path.unlink()
    assert not standalone().ok and not invoke().productive["receipt"]
    with pytest.raises(HandoffError):
        invoke(pinned)
    with monkeypatch.context() as patch:
        patch.setattr(device, "remember", fail)
        with pytest.raises(OSError):
            invoke(preview())
    assert not path.exists() and not standalone().ok
    outcome = invoke(preview())
    assert outcome.productive["receipt"] and outcome.productive["state"]["synced"]
    assert outcome.recorded is None and standalone().ok
    recovered = path.read_bytes()
    assert json.loads(recovered.split(b"\n", 1)[1])["trace"] is None
    assert not invoke(preview()).applied and path.read_bytes() == recovered
    stale = json.loads(original_receipt.split(b"\n", 1)[1])
    stale["plan"]["machine"] = "foreign"
    device.remember(auth, [row], stale)
    with pytest.raises(PermissionError):
        invoke()
    assert not standalone().ok
    path.write_bytes(original_receipt)
    assert standalone().ok and rows(registry) == snapshot_rows
    assert actions.count("sync") == actions.count("approve") == 1
    state.update(approved=False)
    with pytest.raises(HandoffError):
        invoke(first)
    assert invoke(preview()).applied and actions.count("approve") == 2 and actions.count("sync") == 1
    assert len(handoffs(store)) == 1


def test_a_plan_decides_create_and_writes_nothing(store, snapshot, registry, governance):
    ruling = ruled(store, snapshot)
    before = registry.read_bytes()
    result = ec_handoff.handoff(store, ruling, PLACEMENT, registry=registry, governance=governance)
    assert (result.action, result.applied, result.recorded) == (HandoffAction.CREATE, False, None)
    assert result.runtime_profile_id == "vllm-qwen38-k0" and len(result.profile_revision) == 64
    assert registry.read_bytes() == before and rows(registry) == [] and handoffs(store) == []


def test_apply_creates_through_ec_intake_and_records_the_revision(store, snapshot, registry, governance):
    ruling = ruled(store, snapshot)
    planned = ec_handoff.handoff(store, ruling, PLACEMENT, registry=registry, governance=governance)
    applied = ec_handoff.handoff(store, ruling, PLACEMENT, registry=registry, governance=governance, apply=True, now=NOW)
    assert (applied.action, applied.applied, applied.recorded) == (
        HandoffAction.CREATE, True, db.RecordOutcome.RECORDED)
    assert rows(registry) == [("vllm-qwen38-k0", "assessment")]
    # The recorded revision is EC's own for the row EC stored, and the plan predicted it.
    from os_organism.EC.registry.launch_schema import profile_revision
    from os_organism.EC.registry.store import RegistryStore
    with RegistryStore(registry) as ec_store:
        stored = ec_store.get_instance("vllm-qwen38-k0")
    assert applied.profile_revision == planned.profile_revision == profile_revision(stored)
    assert db.read_handoffs(store, ruling) == [{
        "ruling_identity": ruling, "runtime_profile_id": "vllm-qwen38-k0",
        "profile_revision": applied.profile_revision, "action": "CREATE", "handed_off_at": NOW}]


def test_k3_a_structured_launch_fact_is_handed_off(store, snapshot, registry, governance):
    ruling = ruled(store, snapshot, launch={"speculative_config": K3})
    applied = ec_handoff.handoff(store, ruling, PLACEMENT, registry=registry, governance=governance, apply=True, now=NOW)
    assert applied.action is HandoffAction.CREATE
    from os_organism.EC.registry.store import RegistryStore
    with RegistryStore(registry) as ec_store:
        flags = json.loads(ec_store.get_instance("vllm-qwen38-k0").cli_flags)
    assert json.loads(flags["runtime"]["speculative_config"]) == K3


# --- UNCHANGED / UPDATE -----------------------------------------------------------------

@pytest.mark.tier_b
def test_the_same_ruling_and_placement_again_is_unchanged(store, snapshot, registry, governance):
    ruling = ruled(store, snapshot)
    created = ec_handoff.handoff(store, ruling, PLACEMENT, registry=registry, governance=governance, apply=True, now=NOW)
    before = registry.read_bytes()
    again = ec_handoff.handoff(store, ruling, PLACEMENT, registry=registry, governance=governance, apply=True,
                               now="2026-10-05T00:00:00+00:00")
    assert (again.action, again.applied, again.recorded) == (HandoffAction.UNCHANGED, False, None)
    assert again.profile_revision == created.profile_revision
    assert registry.read_bytes() == before and len(handoffs(store)) == 1


def ec_row(registry, profile_id="vllm-qwen38-k0"):
    from os_organism.EC.registry.store import RegistryStore

    with RegistryStore(registry) as ec_store:
        return ec_store.get_instance(profile_id)


def test_a_changed_qualified_fact_is_updated_through_ec(store, snapshot, registry, governance):
    """BL-157 AP-3B: UPDATE goes through EC's governed `intake-update`."""
    from os_organism.EC.registry.launch_schema import profile_revision

    created = ec_handoff.handoff(store, ruled(store, snapshot), PLACEMENT, registry=registry, governance=governance, apply=True, now=NOW)
    before = ec_row(registry)
    retuned = ruled(store, snapshot, run_identity="method-v2-0002",
                    sampling_parameters={"temperature": 0.2, "max_tokens": 4096},
                    launch={"max_num_seqs": None, "speculative_config": K3})
    planned = ec_handoff.plan_handoff(store, retuned, PLACEMENT, registry=registry, governance=governance)
    assert (planned.action, planned.differing_columns) == (HandoffAction.UPDATE, ("cli_flags", "default_temperature"))
    applied = ec_handoff.handoff(store, retuned, PLACEMENT, registry=registry, governance=governance, apply=True,
                                 now="2026-10-05T00:00:00+00:00")
    assert (applied.action, applied.applied, applied.recorded) == (
        HandoffAction.UPDATE, True, db.RecordOutcome.RECORDED)
    after = ec_row(registry)
    assert after.default_temperature == 0.2
    assert set(json.loads(after.cli_flags)["runtime"]) == {
        "enable_auto_tool_choice", "enable_chunked_prefill", "language_model_only",
        "max_num_batched_tokens", "speculative_config"}
    assert (after.created_via, after.created_at, after.registered_at) == (
        before.created_via, before.created_at, before.registered_at)
    assert applied.profile_revision == planned.profile_revision == profile_revision(after)
    assert applied.profile_revision != created.profile_revision
    assert db.read_handoffs(store, retuned) == [{
        "ruling_identity": retuned, "runtime_profile_id": "vllm-qwen38-k0",
        "profile_revision": applied.profile_revision, "action": "UPDATE",
        "handed_off_at": "2026-10-05T00:00:00+00:00"}]
    # And the same ruling again is UNCHANGED: no write, no row.
    again = ec_handoff.handoff(store, retuned, PLACEMENT, registry=registry, governance=governance, apply=True, now=NOW)
    assert (again.action, again.applied) == (HandoffAction.UNCHANGED, False)
    assert len(db.read_handoffs(store, retuned)) == 1


def test_an_identity_change_is_refused_by_ec(store, snapshot, registry, governance):
    ec_handoff.handoff(store, ruled(store, snapshot), PLACEMENT, registry=registry, governance=governance, apply=True, now=NOW)
    before = registry.read_bytes()
    other_model = ruled(store, snapshot, run_identity="method-v2-0002", model_artifact="Qwen/Other-Model")
    with pytest.raises(HandoffError) as caught:
        ec_handoff.handoff(store, other_model, PLACEMENT, registry=registry, governance=governance, apply=True, now=NOW)
    assert caught.value.kind is HandoffFailure.EC_REFUSED and "IDENTITY_CHANGE" in str(caught.value)
    assert registry.read_bytes() == before and db.read_handoffs(store, other_model) == []


def test_an_update_ec_refuses_writes_nothing(store, snapshot, registry, governance):
    ruling = ruled(store, snapshot)
    ec_handoff.handoff(store, ruling, PLACEMENT, registry=registry, governance=governance, apply=True, now=NOW)
    before = registry.read_bytes()
    renamed = PLACEMENT | {"container_name": "vllm_renamed"}  # start_script no longer matches
    with pytest.raises(HandoffError) as caught:
        ec_handoff.handoff(store, ruling, renamed, registry=registry, governance=governance, apply=True, now=NOW)
    assert caught.value.kind is HandoffFailure.EC_REFUSED and "SCRIPT_NAME_MISMATCH" in str(caught.value)
    assert registry.read_bytes() == before and len(handoffs(store)) == 1


def test_an_omitted_placement_column_keeps_the_rows_value(store, snapshot, registry, governance):
    ruling = ruled(store, snapshot)
    ec_handoff.handoff(store, ruling, PLACEMENT | {"endpoint": "http://spark:8199"}, registry=registry, governance=governance,
                       apply=True, now=NOW)
    again = ec_handoff.handoff(store, ruling, PLACEMENT, registry=registry, governance=governance, apply=True, now=NOW)
    assert again.action is HandoffAction.UNCHANGED
    assert ec_row(registry).endpoint == "http://spark:8199"


@pytest.mark.tier_b
def test_a_container_name_collision_is_refused_by_ec(store, snapshot, registry, governance):
    ec_handoff.handoff(store, ruled(store, snapshot), PLACEMENT, registry=registry, governance=governance, apply=True, now=NOW)
    second = ruled(store, snapshot, run_identity="method-v2-0002", runtime_profile_id="vllm-qwen38-k3",
                   model_artifact="Qwen/Other-Model")
    with pytest.raises(HandoffError) as caught:
        ec_handoff.handoff(store, second, PLACEMENT, registry=registry, governance=governance, apply=True, now=NOW)
    assert caught.value.kind is HandoffFailure.EC_REFUSED and "CONTAINER_NAME_COLLISION" in str(caught.value)


@pytest.mark.tier_b
def test_a_changed_placement_is_an_update_too(store, snapshot, registry, governance):
    ruling = ruled(store, snapshot)
    ec_handoff.handoff(store, ruling, PLACEMENT, registry=registry, governance=governance, apply=True, now=NOW)
    planned = ec_handoff.plan_handoff(store, ruling, PLACEMENT | {"port": 8200}, registry=registry, governance=governance)
    assert (planned.action, planned.differing_columns) == (HandoffAction.UPDATE, ("port",))


# --- refusals: nothing written, nothing recorded -----------------------------------------

@pytest.mark.tier_b
def test_an_unknown_ruling_is_refused(store, registry, governance):
    with pytest.raises(HandoffError) as caught:
        ec_handoff.handoff(store, "sha256:" + "0" * 64, PLACEMENT, registry=registry, governance=governance, apply=True)
    assert caught.value.kind is HandoffFailure.NO_RULING


def test_a_calibration_run_never_becomes_handoff_eligible(store, snapshot, registry, governance):
    """BL-158 AP-1 MUST 3: a CALIBRATION run ends INCOMPLETE / CALIBRATION_COMPLETE.
    Both ways to a ruling refuse it -- `rule_on_run` and, since WO-1-C1b
    (F158-17), the library write point `record_adoption_ruling` itself -- so no
    ruling exists that `handoff` could carry: nothing reaches EC or the store."""
    calibration = run(snapshot, subject=subject(), method_plan_identity=plan_identity(),
                      role_qualification="INCOMPLETE", termination_reason="CALIBRATION_COMPLETE")
    db.record_run(store, calibration)
    with pytest.raises(db.AssessmentStoreError, match="does not qualify"):
        db.record_adoption_ruling(store, ruling(calibration.subject.subject_identity),
                                  run_identity=calibration.run_identity,
                                  qualification_identity=calibration.qualification_identity)
    before = registry.read_bytes()
    with pytest.raises(db.AssessmentStoreError, match="does not qualify"):
        db.rule_on_run(store, "method-v2-0001", ruled_by="operator", rationale="calibration",
                       ruled_on="2026-10-08T12:00:00+00:00", method_plan_identity=plan_identity())
    with sqlite3.connect(store) as conn:
        assert conn.execute("SELECT COUNT(*) FROM adoption_rulings").fetchone()[0] == 0
    with pytest.raises(HandoffError) as caught:
        ec_handoff.handoff(store, "sha256:" + "0" * 64, PLACEMENT, registry=registry, governance=governance, apply=True)
    assert caught.value.kind is HandoffFailure.NO_RULING
    assert registry.read_bytes() == before and rows(registry) == [] and handoffs(store) == []


def test_a_run_with_calibration_overrides_is_refused_typed_before_ec(store, registry, governance):
    """BL-158 WO-4-B (DP28): even a ruling that somehow names a run carrying CALIBRATION_OVERRIDE is
    never handed off -- plan or apply, before EC is asked."""
    marked = provenance_snapshot.capture_instrument_snapshot(conditions={
        "runner_mode": "CALIBRATION", "readiness_evidence": ["readiness.json"], "frozen_confirmation": True,
        "calibration_completed": False, "calibration_evidence": [], "overrides": {"max_tokens": 16384}})
    ruling = ruled(store, marked)
    assert db.read_run_markers(store, "method-v2-0001") == ["CALIBRATION_OVERRIDE"]
    before = registry.read_bytes()
    for apply in (False, True):
        with pytest.raises(HandoffError) as caught:
            ec_handoff.handoff(store, ruling, PLACEMENT, registry=registry, governance=governance, apply=apply)
        assert caught.value.kind is HandoffFailure.CALIBRATION_OVERRIDE
    assert registry.read_bytes() == before and rows(registry) == [] and handoffs(store) == []


def test_a_projection_refusal_is_refused_before_ec(store, snapshot, registry, governance):
    ruling = ruled(store, snapshot, launch={"chat_template": "/custom.jinja"})
    with pytest.raises(HandoffError) as caught:
        ec_handoff.handoff(store, ruling, PLACEMENT, registry=registry, governance=governance, apply=True)
    assert caught.value.kind is HandoffFailure.PROJECTION_REFUSED and "CUSTOM_CHAT_TEMPLATE" in str(caught.value)
    assert rows(registry) == [] and handoffs(store) == []


@pytest.mark.parametrize("placement,code,kind", [
    # CREATE has nothing to inherit: a placement value the generator needs and the file
    # leaves out is the operator's gap, named as such (MUST 2).
    ({k: v for k, v in PLACEMENT.items() if k != "port"}, "REQUIRED_FIELD_NULL", "placement_incomplete"),
    ({k: v for k, v in PLACEMENT.items() if k not in ("start_script", "stop_script")}, "SCRIPT_NAME_NULL",
     "placement_incomplete"),
    (PLACEMENT | {"start_script": "wrong_start.sh"}, "SCRIPT_NAME_MISMATCH", "ec_refused"),
])
def test_an_ec_refusal_is_refused_and_nothing_is_recorded(store, snapshot, registry, governance, placement, code,
                                                          kind):
    ruling = ruled(store, snapshot)
    before = registry.read_bytes()
    with pytest.raises(HandoffError) as caught:
        ec_handoff.handoff(store, ruling, placement, registry=registry, governance=governance, apply=True)
    assert caught.value.kind.value == kind and code in str(caught.value)
    assert registry.read_bytes() == before and handoffs(store) == []


def test_a_missing_registry_is_refused(store, snapshot, tmp_path, governance):
    with pytest.raises(HandoffError) as caught:
        ec_handoff.handoff(store, ruled(store, snapshot), PLACEMENT, registry=tmp_path / "absent.db",
                           governance=governance)
    assert caught.value.kind is HandoffFailure.REGISTRY_MISSING
    assert not (tmp_path / "absent.db").exists()


@pytest.mark.tier_b
def test_a_handoff_row_needs_a_recorded_ruling(store):
    with pytest.raises(db.AssessmentStoreError, match="recorded ruling"):
        db.record_handoff(store, ruling_identity="sha256:" + "1" * 64, runtime_profile_id="p",
                          profile_revision="a" * 64, action="CREATE", handed_off_at=NOW)


# --- the operator command --------------------------------------------------------------

@pytest.mark.tier_b
def test_the_cli_plans_applies_and_is_idempotent(store, snapshot, registry, governance, tmp_path, capsys):
    ruling = ruled(store, snapshot)
    placement = tmp_path / "placement.json"
    placement.write_text(json.dumps(PLACEMENT), encoding="utf-8")
    command = ["handoff", "--ruling", ruling, "--placement", str(placement), "--registry", str(registry),
               "--governance", str(governance), "--db", str(store)]
    assert cli.main(command) == cli.EXIT_OK
    assert json.loads(capsys.readouterr().out)["action"] == "CREATE" and rows(registry) == []
    assert cli.main([*command, "--apply"]) == cli.EXIT_OK
    assert json.loads(capsys.readouterr().out)["applied"] is True and len(rows(registry)) == 1
    assert cli.main([*command, "--apply"]) == cli.EXIT_OK
    assert json.loads(capsys.readouterr().out)["action"] == "UNCHANGED" and len(handoffs(store)) == 1
    assert cli.main([*command[:3], "--placement", str(tmp_path / "absent.json"), *command[5:]]) == cli.EXIT_USAGE
    assert cli.main(["handoff", "--ruling", "sha256:" + "0" * 64, *command[3:]]) == cli.EXIT_REFUSED
    assert "no_ruling" in capsys.readouterr().err


def _store_behind(tmp_path, monkeypatch) -> Path:
    path = tmp_path / "behind" / "assessment.db"
    path.parent.mkdir()
    last = db.expected_version() - 1
    with monkeypatch.context() as patch:
        patch.setattr(db, "MIGRATIONS_DIR", _migrations_up_to(tmp_path, last))
        db.migrate(path)
    assert db.status(path).state is db.StoreState.NEEDS_MIGRATION
    return path


def _tree(directory: Path) -> dict[str, bytes]:
    return {str(entry.relative_to(directory)): entry.read_bytes() for entry in directory.rglob("*") if entry.is_file()}


def _handoff_command(path, registry, governance, tmp_path) -> list[str]:
    placement = tmp_path / "placement.json"
    placement.write_text(json.dumps(PLACEMENT), encoding="utf-8")
    return ["handoff", "--ruling", "sha256:" + "0" * 64, "--placement", str(placement), "--registry", str(registry),
            "--governance", str(governance), "--db", str(path)]


def test_a_handoff_plan_never_migrates_a_store_behind_the_code(tmp_path, monkeypatch, registry, governance, capsys):
    path = _store_behind(tmp_path, monkeypatch)
    before = _tree(path.parent)
    expected = db.expected_version()
    assert cli.main(_handoff_command(path, registry, governance, tmp_path)) == cli.EXIT_REFUSED
    err = capsys.readouterr().err
    assert f"NEEDS_MIGRATION: store {path} is at schema {expected - 1}, the code expects {expected}" in err
    assert "run `migrate` first" in err and "applied migrations" not in err
    assert _tree(path.parent) == before, "no migration, no snapshot, the store byte-identical"
    assert db.status(path).state is db.StoreState.NEEDS_MIGRATION and rows(registry) == []


@pytest.mark.tier_b
def test_a_handoff_apply_still_migrates_on_first_use(tmp_path, monkeypatch, registry, governance, capsys):
    # The same store and command the plan refuses: --apply keeps migrating first, then
    # reaches the handler (here: an unknown ruling, so nothing reaches EC).
    path = _store_behind(tmp_path, monkeypatch)
    expected = db.expected_version()
    assert cli.main([*_handoff_command(path, registry, governance, tmp_path), "--apply"]) == cli.EXIT_REFUSED
    err = capsys.readouterr().err
    assert f"schema {expected - 1} -> {expected}, applied migrations [{expected}]" in err and "no_ruling" in err
    assert "NEEDS_MIGRATION" not in err and db.status(path).ok
    assert list((path.parent / "snapshots").glob("*.pre_migration.snapshot.db")) and rows(registry) == []


def test_the_registry_is_always_named():
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["handoff", "--ruling", "r", "--placement", "p.json"])
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["handoff", "--ruling", "r", "--placement", "p.json", "--registry", "r.db"])


# --- BL-157 AP-4-pre: ownership merge, CREATE explicitness, isolation ------------------

MOUNT = {"mounts": {"hf_cache": "/home/gepetto/trtllm/hf-cache:/root/.cache/huggingface"}}


def test_an_update_inherits_placement_and_container_and_drops_stale_runtime_flags(
        store, snapshot, registry, governance):
    """MUST 1: base = the row; `cli_flags.runtime` is the Subject's alone; the
    container section and every unstated placement column are inherited."""
    ec_handoff.handoff(store, ruled(store, snapshot), PLACEMENT | {"container": MOUNT}, registry=registry,
                       governance=governance, apply=True, now=NOW)
    before = ec_row(registry)
    assert json.loads(before.cli_flags)["container"] == MOUNT
    retuned = ruled(store, snapshot, run_identity="method-v2-0002", launch={"max_num_seqs": None})
    planned = ec_handoff.plan_handoff(store, retuned, {"client_id": "internal_2"}, registry=registry,
                                      governance=governance)
    assert (planned.action, planned.differing_columns) == (HandoffAction.UPDATE, ("cli_flags",))
    applied = ec_handoff.handoff(store, retuned, {"client_id": "internal_2"}, registry=registry,
                                 governance=governance, apply=True, now=NOW)
    assert applied.differing_columns == ("cli_flags",)
    after = ec_row(registry)
    flags = json.loads(after.cli_flags)
    assert flags["container"] == MOUNT and "max_num_seqs" not in flags["runtime"]
    assert (after.container_name, after.port, after.start_script, after.stop_script) == (
        before.container_name, before.port, before.start_script, before.stop_script)


def test_a_placement_container_replaces_the_rows_on_update(store, snapshot, registry, governance):
    ruling = ruled(store, snapshot)
    ec_handoff.handoff(store, ruling, PLACEMENT | {"container": MOUNT}, registry=registry,
                       governance=governance, apply=True, now=NOW)
    moved = {"mounts": {"hf_cache": "/data/hf:/root/.cache/huggingface"}}
    applied = ec_handoff.handoff(store, ruling, {"client_id": "internal_2", "container": moved},
                                 registry=registry, governance=governance, apply=True, now=NOW)
    assert (applied.action, applied.differing_columns) == (HandoffAction.UPDATE, ("cli_flags",))
    assert json.loads(ec_row(registry).cli_flags)["container"] == moved


@pytest.mark.tier_b
def test_a_create_carries_its_container_section(store, snapshot, registry, governance):
    """MUST 2: the generated start script needs the HF-cache mount; only placement can state it."""
    applied = ec_handoff.handoff(store, ruled(store, snapshot), PLACEMENT | {"container": MOUNT},
                                 registry=registry, governance=governance, apply=True, now=NOW)
    assert applied.action is HandoffAction.CREATE
    assert json.loads(ec_row(registry).cli_flags)["container"] == MOUNT


@pytest.mark.tier_b
def test_a_create_with_only_a_client_is_placement_incomplete(store, snapshot, registry, governance):
    with pytest.raises(HandoffError) as caught:
        ec_handoff.handoff(store, ruled(store, snapshot), {"client_id": "internal_2"}, registry=registry,
                           governance=governance)
    assert caught.value.kind is HandoffFailure.PLACEMENT_INCOMPLETE
    assert "container_name" in str(caught.value) and rows(registry) == []


def _digests(*paths):
    import hashlib

    return {str(path) + suffix: hashlib.sha256(path.with_name(path.name + suffix).read_bytes()).hexdigest()
            for path in paths for suffix in ("", "-wal", "-shm") if path.with_name(path.name + suffix).exists()}


def test_the_plan_opens_no_live_database(store, snapshot, registry, governance, monkeypatch):
    """MUST 4: the dry path reads byte copies only; every EC call names a scratch
    Registry and a scratch governance database, and the live files are unchanged."""
    ruling = ruled(store, snapshot)
    ec_handoff.handoff(store, ruling, PLACEMENT, registry=registry, governance=governance, apply=True, now=NOW)
    seen = []
    real = ec_handoff._ec

    def recording(registry_path, governance_path, *args, python, source_root=None):
        seen.append((registry_path, governance_path, args[0]))
        return real(registry_path, governance_path, *args, python=python, source_root=source_root)

    monkeypatch.setattr(ec_handoff, "_ec", recording)
    reads = []
    real_read = db.read_ruling
    monkeypatch.setattr(db, "read_ruling", lambda path, ruling_id: reads.append(path) or real_read(path, ruling_id))
    retuned = ruled(store, snapshot, run_identity="method-v2-0002", launch={"max_num_seqs": None})
    before = _digests(store, registry, governance)
    planned = ec_handoff.plan_handoff(store, retuned, PLACEMENT, registry=registry, governance=governance)
    assert planned.action is HandoffAction.UPDATE
    assert _digests(store, registry, governance) == before
    live = {registry.resolve(), governance.resolve(), store.resolve()}
    assert seen and all(Path(r).resolve() not in live and Path(g).resolve() not in live for r, g, _ in seen)
    assert {command for _, _, command in seen} == {"export", "intake-update"}
    assert reads and all(Path(path).resolve() != store.resolve() for path in reads)


@pytest.mark.tier_b
def test_assessment_reaches_ec_only_through_its_cli():
    """The handoff module names EC's CLI and imports nothing from EC."""
    import ast
    import inspect

    tree = ast.parse(inspect.getsource(ec_handoff))
    imported = {node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    imported |= {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    assert not any(name.split(".")[:2] == ["os_organism", "EC"] for name in imported)
    assert ec_handoff.EC_REGISTRY_CLI.split(".") == ["os_organism", "EC", "registry", "cli"]
    assert projection.PROJECTED_COLUMNS >= projection.PLACEMENT_KEYS


# --- F157-12: derived display name ---------------------------------------------------

@pytest.mark.tier_b
def test_create_and_update_always_write_the_derived_display_name(store, snapshot, registry, governance):
    """PL 2026-10-06: always derived; an UPDATE re-derives and overwrites."""
    ec_handoff.handoff(store, ruled(store, snapshot), PLACEMENT | {"display_name_suffix": "K0"},
                       registry=registry, governance=governance, apply=True, now=NOW)
    assert ec_row(registry).model_display_name == "Qwen3.8-35B-NVFP4 K0 (Qwen)"
    retuned = ruled(store, snapshot, run_identity="method-v2-0002", launch={"max_num_seqs": None})
    applied = ec_handoff.handoff(store, retuned, {"client_id": "internal_2"}, registry=registry,
                                 governance=governance, apply=True, now=NOW)
    assert applied.action is HandoffAction.UPDATE and "model_display_name" in applied.differing_columns
    assert ec_row(registry).model_display_name == "Qwen3.8-35B-NVFP4 (Qwen)"


def test_the_worker_badge_follows_the_ruled_run_on_create_and_update(store, snapshot, registry, governance):
    """PL 2026-10-06: a ruling exists only for a QUALIFIED run (`rule_on_run`),
    so the handoff sets `worker_capable` true on CREATE, and an UPDATE restores
    it over a row that says otherwise -- there is no manual override path.
    The restore returns to the CREATE's revision and is its own handoff row
    (F158-12: the key carries the action)."""
    ruling = ruled(store, snapshot)
    created = ec_handoff.handoff(store, ruling, PLACEMENT, registry=registry, governance=governance, apply=True,
                                 now=NOW)
    assert ec_row(registry).worker_capable is True
    with sqlite3.connect(registry) as conn:  # an operator's hand edit of the temp Registry
        conn.execute("UPDATE runtime_instances SET worker_capable = 0 WHERE runtime_profile_id = 'vllm-qwen38-k0'")
    assert ec_row(registry).worker_capable is False
    planned = ec_handoff.plan_handoff(store, ruling, PLACEMENT, registry=registry, governance=governance)
    assert (planned.action, planned.differing_columns) == (HandoffAction.UPDATE, ("worker_capable",))
    restored = ec_handoff.handoff(store, ruling, PLACEMENT, registry=registry, governance=governance, apply=True,
                                  now=NOW)
    assert ec_row(registry).worker_capable is True
    assert (restored.recorded, restored.profile_revision) == (db.RecordOutcome.RECORDED, created.profile_revision)
    assert [(row["action"], row["profile_revision"]) for row in db.read_handoffs(store, ruling)] == [
        ("CREATE", created.profile_revision), ("UPDATE", created.profile_revision)]


def test_a_conflicting_recorded_handoff_refuses_before_ec_writes(store, snapshot, registry, governance):
    """F158-12: the store is asked with the record rule before any EC write."""
    ruling = ruled(store, snapshot)
    planned = ec_handoff.plan_handoff(store, ruling, PLACEMENT, registry=registry, governance=governance)
    db.record_handoff(store, ruling_identity=ruling, runtime_profile_id="vllm-qwen38-k0",
                      profile_revision=planned.profile_revision, action="CREATE",
                      handed_off_at="2026-10-05T00:00:00+00:00")
    before, recorded = registry.read_bytes(), handoffs(store)
    with pytest.raises(db.HandoffConflict, match="recorded at 2026-10-05"):
        ec_handoff.handoff(store, ruling, PLACEMENT, registry=registry, governance=governance, apply=True, now=NOW)
    assert registry.read_bytes() == before and rows(registry) == [] and handoffs(store) == recorded


@pytest.mark.tier_b
def test_a_colliding_derived_name_is_refused_before_any_write(store, snapshot, registry, governance):
    ec_handoff.handoff(store, ruled(store, snapshot), PLACEMENT, registry=registry, governance=governance,
                       apply=True, now=NOW)
    before = registry.read_bytes()
    other = PLACEMENT | {"container_name": "vllm_qwen38_k3", "start_script": "vllm_qwen38_k3_start.sh"}
    k3 = ruled(store, snapshot, run_identity="method-v2-0002", runtime_profile_id="vllm-qwen38-k3")
    with pytest.raises(HandoffError) as caught:
        ec_handoff.handoff(store, k3, other, registry=registry, governance=governance, apply=True, now=NOW)
    assert caught.value.kind is HandoffFailure.DISPLAY_NAME_COLLISION and "vllm-qwen38-k0" in str(caught.value)
    assert registry.read_bytes() == before and len(handoffs(store)) == 1
    created = ec_handoff.handoff(store, k3, other | {"display_name_suffix": "K3"}, registry=registry,
                                 governance=governance, apply=True, now=NOW)
    assert created.action is HandoffAction.CREATE
    assert ec_row(registry, "vllm-qwen38-k3").model_display_name == "Qwen3.8-35B-NVFP4 K3 (Qwen)"


@pytest.mark.tier_b
def test_equal_names_are_accepted_across_runtime_families(store, snapshot, registry, governance):
    """R3 (PL 2026-10-06): the collision is judged within one runtime family. The
    UI groups by runtime and shows the release, so a tensorrt row of the same
    model may carry the same derived name."""
    ec_handoff.handoff(store, ruled(store, snapshot), PLACEMENT, registry=registry, governance=governance,
                       apply=True, now=NOW)
    with sqlite3.connect(registry) as conn:  # the same-named row becomes another runtime family
        conn.execute("UPDATE runtime_instances SET runtime = 'tensorrt' WHERE runtime_profile_id = 'vllm-qwen38-k0'")
    other = PLACEMENT | {"container_name": "vllm_qwen38_k3", "start_script": "vllm_qwen38_k3_start.sh"}
    k3 = ruled(store, snapshot, run_identity="method-v2-0002", runtime_profile_id="vllm-qwen38-k3")
    created = ec_handoff.handoff(store, k3, other, registry=registry, governance=governance, apply=True, now=NOW)
    assert created.action is HandoffAction.CREATE
    assert ec_row(registry, "vllm-qwen38-k3").model_display_name == ec_row(registry).model_display_name


# --- integration notes (BL-158 AP-2 WO-2-G) ----------------------------------------------

def ruled_as(store, snapshot, role_suitability_class):
    """A current, qualifying run of one role class, ruled on."""
    db.record_run(store, run(snapshot, subject=subject(), method_plan_identity=plan_identity(),
                             assessment_intent="NEW", role_suitability_class=role_suitability_class))
    ruling, _ = db.rule_on_run(store, "method-v2-0001", ruled_by="operator", rationale="pilot",
                               ruled_on="2026-10-04T14:00:00+00:00", method_plan_identity=plan_identity())
    return ruling.ruling_identity


WORKSPACE_NOTE = {"kind": "DEPLOYMENT_CONTRACT_MISMATCH", "contract": "workspace-path",
                  "findings": ["F158-49", "F158-50"], "owner": "BL-169"}


@pytest.mark.parametrize("role_class", ["APPROVAL_GATED_WORKER", "AUTONOMOUS_WORKER"])
@pytest.mark.tier_b
def test_a_worker_handoff_warns_of_the_workspace_contract_and_proceeds(store, snapshot, registry, governance,
                                                                       tmp_path, capsys, role_class):
    ruling = ruled_as(store, snapshot, role_class)
    planned = ec_handoff.handoff(store, ruling, PLACEMENT, registry=registry, governance=governance)
    assert planned.integration_notes == (db.WORKSPACE_PATH_MISMATCH,)
    assert planned.to_dict()["integration_notes"] == [WORKSPACE_NOTE]
    placement = tmp_path / "placement.json"
    placement.write_text(json.dumps(PLACEMENT), encoding="utf-8")
    assert cli.main(["handoff", "--ruling", ruling, "--placement", str(placement), "--registry", str(registry),
                     "--governance", str(governance), "--db", str(store), "--apply"]) == cli.EXIT_OK
    out, err = capsys.readouterr()
    assert err.splitlines() == ["warning: integration note DEPLOYMENT_CONTRACT_MISMATCH contract=workspace-path "
                                "findings=F158-49,F158-50 owner=BL-169"]
    applied = json.loads(out)
    assert (applied["action"], applied["applied"], applied["integration_notes"]) == ("CREATE", True, [WORKSPACE_NOTE])
    assert rows(registry) == [("vllm-qwen38-k0", "assessment")] and len(handoffs(store)) == 1


@pytest.mark.tier_b
def test_a_chat_handoff_carries_no_note(store, snapshot, registry, governance, tmp_path, capsys):
    ruling = ruled_as(store, snapshot, "CHAT")
    assert ec_handoff.handoff(store, ruling, PLACEMENT, registry=registry, governance=governance).integration_notes == ()
    placement = tmp_path / "placement.json"
    placement.write_text(json.dumps(PLACEMENT), encoding="utf-8")
    assert cli.main(["handoff", "--ruling", ruling, "--placement", str(placement), "--registry", str(registry),
                     "--governance", str(governance), "--db", str(store)]) == cli.EXIT_OK
    out, err = capsys.readouterr()
    assert err == "" and json.loads(out)["integration_notes"] == []


@pytest.mark.tier_b
def test_the_release_constant_alone_removes_the_note(store, snapshot, registry, governance, monkeypatch):
    ruling = ruled_as(store, snapshot, "APPROVAL_GATED_WORKER")
    monkeypatch.setattr(db, "BL169_WORKSPACE_PATH_CONTRACT_RELEASED", True)
    assert ec_handoff.handoff(store, ruling, PLACEMENT, registry=registry, governance=governance).integration_notes == ()


# --- a ruling on a benchmark (BL-158 AP-7 WO-7-B, PL DP58) -------------------------------------

REVISION = "v2.1"


def benchmarked(store, snapshot, *, qualification="QUALIFIED", revision=REVISION, kind="DERIVATION",
                predecessor=None, evidence_as_of="2026-10-12T00:00:00+00:00", sources=()):
    """Record a run (for its Subject) and one benchmark of that Subject; return the benchmark identity."""
    import hashlib

    db.record_run(store, run(snapshot, run_identity="method-v2-0001", subject=subject(),
                             method_plan_identity=plan_identity()))
    body = {"schema": "assessment-benchmark-v1", "subject_identity": subject().subject_identity,
            "method_revision": revision, "method_plan_identity": plan_identity(),
            "qualification_evidence_mode": "DERIVED_COMPATIBLE_EVIDENCE", "evidence_as_of": evidence_as_of,
            "gate": {"workload": "PASS", "governance": {"verdict": "PASS"}},
            "role_suitability_class": "APPROVAL_GATED_WORKER", "role_qualification": qualification,
            "origin": {"kind": kind} | ({"run_identity": "method-v2-0001"} if kind == "RUN" else {}),
            "predecessor": predecessor, "sources": list(sources), "source_digest": "sha256:" + "c" * 64}
    payload = body | {"benchmark_identity": "sha256:" + hashlib.sha256(
        b"assessment-benchmark-v1\0" + db.canonical_json(body)).hexdigest()}
    db.record_benchmark(store, payload, recorded_at=NOW)
    return payload["benchmark_identity"]


def rule_benchmark(store, identity):
    ruling, outcome = db.rule_on_benchmark(store, identity, ruled_by="PL", rationale="DP58",
                                           ruled_on="2026-10-12T14:00:00+00:00", method_revision=REVISION)
    assert outcome is db.RecordOutcome.RECORDED
    return ruling.ruling_identity


def test_a_benchmark_ruling_hands_off_the_benchmarks_subject(store, snapshot, registry, governance):
    benchmark = benchmarked(store, snapshot)
    ruling = rule_benchmark(store, benchmark)
    stored = db.read_ruling(store, ruling)
    assert (stored["benchmark_identity"], stored["run_identity"], stored["qualification_identity"]) == (
        benchmark, None, None)
    with pytest.raises(HandoffError) as caught:            # the caller's revision is required
        ec_handoff.handoff(store, ruling, PLACEMENT, registry=registry, governance=governance)
    assert caught.value.kind is HandoffFailure.BENCHMARK_NOT_CURRENT
    applied = ec_handoff.handoff(store, ruling, PLACEMENT, registry=registry, governance=governance, apply=True,
                                 now=NOW, method_revision=REVISION)
    assert (applied.action, applied.run_identity, applied.benchmark_identity) == (
        HandoffAction.CREATE, None, benchmark)
    assert applied.integration_notes == (db.WORKSPACE_PATH_MISMATCH,)          # from the benchmark's class
    assert rows(registry) == [("vllm-qwen38-k0", "assessment")] and handoffs(store) == []
    assert [row["action"] for row in db.read_handoffs(store, ruling)] == ["CREATE"]   # benchmark_handoffs
    from os_organism.EC.registry.store import RegistryStore
    with RegistryStore(registry) as ec_store:
        assert ec_store.get_instance("vllm-qwen38-k0").worker_capable           # QUALIFIED benchmark


@pytest.mark.parametrize("changes,reason", [
    ({"qualification": "INCOMPLETE"}, "not QUALIFIED"),
    ({"revision": "v2.0"}, "not the current v2.1"),
    ({"kind": "RUN"}, "CANDIDATE, not CURRENT"),          # a run's benchmark before its run is ADOPTed
])
def test_only_a_current_qualified_benchmark_of_this_revision_is_ruled(store, snapshot, changes, reason):
    benchmark = benchmarked(store, snapshot, **changes)
    with pytest.raises(db.AssessmentStoreError, match=reason):
        rule_benchmark(store, benchmark)


def test_a_benchmark_superseded_after_its_ruling_is_no_longer_handed_off(store, snapshot, registry, governance):
    benchmark = benchmarked(store, snapshot)
    ruling = rule_benchmark(store, benchmark)
    benchmarked_again = benchmarked(store, snapshot, predecessor=benchmark, evidence_as_of="2026-10-13T00:00:00+00:00")
    assert [row["state"] for row in db.list_benchmarks(store)] == ["SUPERSEDED", "CURRENT"]
    with pytest.raises(HandoffError) as caught:
        ec_handoff.handoff(store, ruling, PLACEMENT, registry=registry, governance=governance, method_revision=REVISION)
    assert caught.value.kind is HandoffFailure.BENCHMARK_NOT_CURRENT and benchmarked_again


def test_a_benchmark_backed_by_an_overridden_run_is_refused(store, snapshot, registry, governance, monkeypatch):
    benchmark = benchmarked(store, snapshot, sources=[{"task_id": "t", "run_identity": "method-v2-0001",
                                                       "scope": "s", "evidence_ref": None}])
    ruling = rule_benchmark(store, benchmark)
    monkeypatch.setattr(db, "read_run_markers", lambda path, run_identity: [db.CALIBRATION_OVERRIDE])
    with pytest.raises(HandoffError) as caught:
        ec_handoff.handoff(store, ruling, PLACEMENT, registry=registry, governance=governance, method_revision=REVISION)
    assert caught.value.kind is HandoffFailure.CALIBRATION_OVERRIDE


@pytest.mark.tier_b
def test_the_cli_rules_on_a_benchmark_or_a_run_never_both(store, snapshot, capsys):
    benchmark = benchmarked(store, snapshot)
    assert cli.main(["rule", "--benchmark", benchmark, "--by", "PL", "--rationale", "DP58", "--db", str(store)]) == \
        cli.EXIT_OK
    out = json.loads(capsys.readouterr().out)
    assert (out["outcome"], out["benchmark_identity"], "run_identity" in out) == ("recorded", benchmark, False)
    with pytest.raises(SystemExit):
        cli.main(["rule", "--benchmark", benchmark, "--run", "method-v2-0001", "--by", "PL", "--rationale", "x",
                  "--db", str(store)])


@pytest.mark.tier_b
def test_an_update_writes_the_sampling_note_only_when_stated():
    existing = {"notes": "operator note", "cli_flags": None}
    assert "notes" not in ec_handoff.update_payload({"runtime_profile_id": "p"}, existing)
    stated = {"runtime_profile_id": "p", "notes": projection.SAMPLING_NOTE}
    assert ec_handoff.update_payload(stated, existing)["notes"] == projection.SAMPLING_NOTE


# --- BL-168 AP-4: a productive handoff (bound EC children, consistent copies) -------------------
#
# `source_root` is what the CLI passes once a productive run is proven. Here it is this lane's
# root, so the children run real EC code against scratch Registries; the proof of the source
# itself is `test_assessment_db.py`. Every database below is a scratch fixture.

LANE_ROOT = Path(ec_handoff.__file__).resolve().parents[3]


#: What a stale checkout or a foreign environment on PYTHONPATH could shadow: the package
#: itself and the third-party packages the EC CLI imports.
_DECOYS = ("os_organism", "pydantic", "yaml")


def _decoy(tmp_path: Path) -> Path:
    """A directory holding decoy packages of those names, each refusing to be imported."""
    for name in _DECOYS:
        package = tmp_path / "decoy" / name
        package.mkdir(parents=True)
        (package / "__init__.py").write_text(f"raise SystemExit('decoy {name} imported')\n", encoding="utf-8")
    return tmp_path / "decoy"


def _sidecars(*paths):
    return {str(path) + suffix for path in paths for suffix in ("-wal", "-shm")
            if path.with_name(path.name + suffix).exists()}


def test_a_bound_ec_child_runs_the_release_whatever_its_environment_says(registry, governance, tmp_path,
                                                                        monkeypatch):
    decoy = _decoy(tmp_path)
    monkeypatch.setenv("PYTHONPATH", str(decoy))
    # Non-vacuity: an unbound interpreter with this environment and cwd imports every decoy.
    for name in _DECOYS:
        plain = subprocess.run([sys.executable, "-c", f"import {name}"], capture_output=True, text=True,
                               env=dict(os.environ), cwd=decoy)
        assert f"decoy {name} imported" in plain.stderr
    monkeypatch.chdir(decoy)
    done = ec_handoff._ec(registry, governance, "export", python=sys.executable, source_root=LANE_ROOT)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["instances"] == []


@pytest.mark.parametrize("layout", ["no-package", "package-elsewhere"])
def test_a_child_that_would_not_run_from_its_release_is_refused_typed(registry, governance, tmp_path, layout):
    root = tmp_path / "release"
    root.mkdir()
    link = root / "os_organism"
    if layout == "package-elsewhere":
        _junction(link, LANE_ROOT / "os_organism")
    try:
        before = _digests(registry, governance)
        with pytest.raises(db.SourceOriginError) as refused:
            ec_handoff._ec(registry, governance, "export", python=sys.executable, source_root=root)
        assert refused.value.kind is db.SourceRefusal.UNBOUND_CHILD
        assert "would not run from" in str(refused.value)
        assert _digests(registry, governance) == before
    finally:
        if layout == "package-elsewhere":
            os.rmdir(link)  # Remove only the junction, never recurse into the lane package.


def test_a_live_wal_database_is_copied_consistently_and_left_unchanged(tmp_path):
    """MUST 4: the copy holds what only the -wal holds, and the read-only reader cannot
    checkpoint, so the database and its -wal stay byte-identical."""
    source = tmp_path / "live" / "x.db"
    source.parent.mkdir()
    writer = sqlite3.connect(source)
    try:
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute("CREATE TABLE t(a)")
        writer.execute("INSERT INTO t VALUES (1)")
        writer.commit()
        before = {suffix: source.with_name(source.name + suffix).read_bytes() for suffix in ("", "-wal")}
        copy = ec_handoff._copy_db(source, tmp_path / "copy", consistent=True)
        assert {suffix: source.with_name(source.name + suffix).read_bytes() for suffix in ("", "-wal")} == before
    finally:
        writer.close()
    with sqlite3.connect(copy) as conn:
        assert conn.execute("SELECT a FROM t").fetchall() == [(1,)]
    # Non-vacuity: the main file alone does not hold the row yet; it lives in the -wal.
    alone = tmp_path / "alone.db"
    alone.write_bytes(before[""])
    with sqlite3.connect(alone) as conn, pytest.raises(sqlite3.OperationalError, match="no such table"):
        conn.execute("SELECT a FROM t")


def test_a_quiescent_database_is_copied_without_creating_a_sidecar(registry, tmp_path):
    assert _sidecars(registry) == set()
    before = _digests(registry)
    copy = ec_handoff._copy_db(registry, tmp_path / "copy", consistent=True)
    assert _digests(registry) == before and _sidecars(registry) == set()
    with sqlite3.connect(copy) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        tables = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name").fetchall()
    with sqlite3.connect(f"{registry.as_uri()}?mode=ro&immutable=1", uri=True) as conn:
        assert tables == conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name").fetchall()


@pytest.mark.tier_b
def test_a_database_with_one_sidecar_of_two_is_refused(registry, tmp_path):
    registry.with_name(registry.name + "-wal").write_bytes(b"")
    with pytest.raises(HandoffError) as refused:
        ec_handoff._copy_db(registry, tmp_path / "copy", consistent=True)
    assert refused.value.kind is HandoffFailure.COPY_FAILED


@pytest.mark.tier_b
def test_a_database_that_changes_while_it_is_copied_is_refused(registry, tmp_path, monkeypatch):
    real = os.stat
    calls = []

    def moving(path, *args, **kwargs):
        calls.append(path)
        found = real(path, *args, **kwargs)
        return SimpleNamespace(st_size=found.st_size, st_mtime_ns=found.st_mtime_ns + len(calls))

    monkeypatch.setattr(ec_handoff, "os", SimpleNamespace(stat=moving))
    with pytest.raises(HandoffError, match="changed while it was copied") as refused:
        ec_handoff._copy_db(registry, tmp_path / "copy", consistent=True)
    assert refused.value.kind is HandoffFailure.COPY_FAILED
    assert len(calls) == 4 and not (tmp_path / "copy" / registry.name).exists()


def test_a_productive_plan_writes_nothing_and_its_apply_runs_bound_children(store, snapshot, registry,
                                                                            governance, monkeypatch):
    """MUST 2/4/5 on scratch fixtures: the plan reads consistent copies of all three
    databases and writes nothing; the apply goes through bound EC children only."""
    ruling = ruled(store, snapshot)
    roots, copied = [], []
    real_ec, real_copy = ec_handoff._ec, ec_handoff._consistent_copy

    def recording(*args, **kwargs):
        roots.append(kwargs.get("source_root"))
        return real_ec(*args, **kwargs)

    monkeypatch.setattr(ec_handoff, "_ec", recording)
    monkeypatch.setattr(ec_handoff, "_consistent_copy",
                        lambda source, copy: copied.append(Path(source).resolve()) or real_copy(source, copy))
    before, sidecars = _digests(store, registry, governance), _sidecars(store, registry, governance)
    planned = ec_handoff.handoff(store, ruling, PLACEMENT, registry=registry, governance=governance,
                                 source_root=LANE_ROOT)
    assert planned.action is HandoffAction.CREATE and not planned.applied
    assert _digests(store, registry, governance) == before
    assert _sidecars(store, registry, governance) == sidecars
    assert sorted(copied) == sorted(path.resolve() for path in (store, registry, governance))
    applied = ec_handoff.handoff(store, ruling, PLACEMENT, registry=registry, governance=governance, apply=True,
                                 now=NOW, source_root=LANE_ROOT)
    assert applied.applied and applied.action is HandoffAction.CREATE
    assert rows(registry) == [(applied.runtime_profile_id, "assessment")] and len(handoffs(store)) == 1
    assert roots and set(roots) == {LANE_ROOT}


@pytest.mark.tier_b
def test_a_development_handoff_keeps_its_byte_copies_and_unbound_children(store, snapshot, registry, governance,
                                                                          monkeypatch):
    roots = []
    real_ec = ec_handoff._ec
    monkeypatch.setattr(ec_handoff, "_ec", lambda *args, **kwargs: roots.append(kwargs.get("source_root"))
                        or real_ec(*args, **kwargs))
    monkeypatch.setattr(ec_handoff, "_consistent_copy",
                        lambda *args: pytest.fail("a development plan copied consistently"))
    assert ec_handoff.handoff(store, ruled(store, snapshot), PLACEMENT, registry=registry,
                              governance=governance).action is HandoffAction.CREATE
    assert roots and set(roots) == {None}
