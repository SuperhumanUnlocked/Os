"""BL-157 AP-3A: the governed handoff of an adoption ruling to the EC Registry.

Every Registry here is a temp database prepared by EC's own migrations, and every
write goes through EC's operator CLI. `--registry` has no default, so no test can
reach the productive Registry by leaving it out.
"""
import json
import sqlite3

import pytest

from Gepetto.E3.assessment import assessment_db as db
from Gepetto.E3.assessment import assessment_db_cli as cli
from Gepetto.E3.assessment import ec_handoff, provenance_snapshot
from Gepetto.E3.assessment import method_v2_summary as projection
from Gepetto.E3.assessment.ec_handoff import HandoffAction, HandoffError, HandoffFailure
from Gepetto.E3.assessment.method_v2 import plan_identity
from Gepetto.E3.assessment.tests.test_assessment_db import run
from Gepetto.E3.assessment.tests.test_ec_projection import K3, PLACEMENT, subject
from Gepetto.EC.registry.test_support import apply_registry_migrations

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

def test_a_plan_decides_create_and_writes_nothing(store, snapshot, registry):
    ruling = ruled(store, snapshot)
    before = registry.read_bytes()
    result = ec_handoff.handoff(store, ruling, PLACEMENT, registry=registry)
    assert (result.action, result.applied, result.recorded) == (HandoffAction.CREATE, False, None)
    assert result.runtime_profile_id == "vllm-qwen38-k0" and len(result.profile_revision) == 64
    assert registry.read_bytes() == before and rows(registry) == [] and handoffs(store) == []


def test_apply_creates_through_ec_intake_and_records_the_revision(store, snapshot, registry):
    ruling = ruled(store, snapshot)
    planned = ec_handoff.handoff(store, ruling, PLACEMENT, registry=registry)
    applied = ec_handoff.handoff(store, ruling, PLACEMENT, registry=registry, apply=True, now=NOW)
    assert (applied.action, applied.applied, applied.recorded) == (
        HandoffAction.CREATE, True, db.RecordOutcome.RECORDED)
    assert rows(registry) == [("vllm-qwen38-k0", "assessment")]
    # The recorded revision is EC's own for the row EC stored, and the plan predicted it.
    from Gepetto.EC.registry.launch_schema import profile_revision
    from Gepetto.EC.registry.store import RegistryStore
    with RegistryStore(registry) as ec_store:
        stored = ec_store.get_instance("vllm-qwen38-k0")
    assert applied.profile_revision == planned.profile_revision == profile_revision(stored)
    assert db.read_handoffs(store, ruling) == [{
        "ruling_identity": ruling, "runtime_profile_id": "vllm-qwen38-k0",
        "profile_revision": applied.profile_revision, "action": "CREATE", "handed_off_at": NOW}]


def test_k3_a_structured_launch_fact_is_handed_off(store, snapshot, registry):
    ruling = ruled(store, snapshot, launch={"speculative_config": K3})
    applied = ec_handoff.handoff(store, ruling, PLACEMENT, registry=registry, apply=True, now=NOW)
    assert applied.action is HandoffAction.CREATE
    from Gepetto.EC.registry.store import RegistryStore
    with RegistryStore(registry) as ec_store:
        flags = json.loads(ec_store.get_instance("vllm-qwen38-k0").cli_flags)
    assert json.loads(flags["runtime"]["speculative_config"]) == K3


# --- UNCHANGED / UPDATE -----------------------------------------------------------------

def test_the_same_ruling_and_placement_again_is_unchanged(store, snapshot, registry):
    ruling = ruled(store, snapshot)
    created = ec_handoff.handoff(store, ruling, PLACEMENT, registry=registry, apply=True, now=NOW)
    before = registry.read_bytes()
    again = ec_handoff.handoff(store, ruling, PLACEMENT, registry=registry, apply=True,
                               now="2026-10-05T00:00:00+00:00")
    assert (again.action, again.applied, again.recorded) == (HandoffAction.UNCHANGED, False, None)
    assert again.profile_revision == created.profile_revision
    assert registry.read_bytes() == before and len(handoffs(store)) == 1


def ec_row(registry, profile_id="vllm-qwen38-k0"):
    from Gepetto.EC.registry.store import RegistryStore

    with RegistryStore(registry) as ec_store:
        return ec_store.get_instance(profile_id)


def test_a_changed_qualified_fact_is_updated_through_ec(store, snapshot, registry):
    """BL-157 AP-3B: UPDATE goes through EC's governed `intake-update`."""
    from Gepetto.EC.registry.launch_schema import profile_revision

    created = ec_handoff.handoff(store, ruled(store, snapshot), PLACEMENT, registry=registry, apply=True, now=NOW)
    before = ec_row(registry)
    retuned = ruled(store, snapshot, run_identity="method-v2-0002",
                    sampling_parameters={"temperature": 0.2, "max_tokens": 4096},
                    launch={"max_num_seqs": None, "speculative_config": K3})
    planned = ec_handoff.plan_handoff(store, retuned, PLACEMENT, registry=registry)
    assert (planned.action, planned.differing_columns) == (HandoffAction.UPDATE, ("cli_flags", "default_temperature"))
    applied = ec_handoff.handoff(store, retuned, PLACEMENT, registry=registry, apply=True,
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
    again = ec_handoff.handoff(store, retuned, PLACEMENT, registry=registry, apply=True, now=NOW)
    assert (again.action, again.applied) == (HandoffAction.UNCHANGED, False)
    assert len(db.read_handoffs(store, retuned)) == 1


def test_an_identity_change_is_refused_by_ec(store, snapshot, registry):
    ec_handoff.handoff(store, ruled(store, snapshot), PLACEMENT, registry=registry, apply=True, now=NOW)
    before = registry.read_bytes()
    other_model = ruled(store, snapshot, run_identity="method-v2-0002", model_artifact="Qwen/Other-Model")
    with pytest.raises(HandoffError) as caught:
        ec_handoff.handoff(store, other_model, PLACEMENT, registry=registry, apply=True, now=NOW)
    assert caught.value.kind is HandoffFailure.EC_REFUSED and "IDENTITY_CHANGE" in str(caught.value)
    assert registry.read_bytes() == before and db.read_handoffs(store, other_model) == []


def test_an_update_ec_refuses_writes_nothing(store, snapshot, registry):
    ruling = ruled(store, snapshot)
    ec_handoff.handoff(store, ruling, PLACEMENT, registry=registry, apply=True, now=NOW)
    before = registry.read_bytes()
    renamed = PLACEMENT | {"container_name": "vllm_renamed"}  # start_script no longer matches
    with pytest.raises(HandoffError) as caught:
        ec_handoff.handoff(store, ruling, renamed, registry=registry, apply=True, now=NOW)
    assert caught.value.kind is HandoffFailure.EC_REFUSED and "SCRIPT_NAME_MISMATCH" in str(caught.value)
    assert registry.read_bytes() == before and len(handoffs(store)) == 1


def test_an_omitted_placement_column_keeps_the_rows_value(store, snapshot, registry):
    ruling = ruled(store, snapshot)
    ec_handoff.handoff(store, ruling, PLACEMENT | {"endpoint": "http://spark:8199"}, registry=registry,
                       apply=True, now=NOW)
    again = ec_handoff.handoff(store, ruling, PLACEMENT, registry=registry, apply=True, now=NOW)
    assert again.action is HandoffAction.UNCHANGED
    assert ec_row(registry).endpoint == "http://spark:8199"


def test_a_container_name_collision_is_refused_by_ec(store, snapshot, registry):
    ec_handoff.handoff(store, ruled(store, snapshot), PLACEMENT, registry=registry, apply=True, now=NOW)
    second = ruled(store, snapshot, run_identity="method-v2-0002", runtime_profile_id="vllm-qwen38-k3",
                   model_artifact="Qwen/Other-Model")
    with pytest.raises(HandoffError) as caught:
        ec_handoff.handoff(store, second, PLACEMENT, registry=registry, apply=True, now=NOW)
    assert caught.value.kind is HandoffFailure.EC_REFUSED and "CONTAINER_NAME_COLLISION" in str(caught.value)


def test_a_changed_placement_is_an_update_too(store, snapshot, registry):
    ruling = ruled(store, snapshot)
    ec_handoff.handoff(store, ruling, PLACEMENT, registry=registry, apply=True, now=NOW)
    planned = ec_handoff.plan_handoff(store, ruling, PLACEMENT | {"port": 8200}, registry=registry)
    assert (planned.action, planned.differing_columns) == (HandoffAction.UPDATE, ("port",))


# --- refusals: nothing written, nothing recorded -----------------------------------------

def test_an_unknown_ruling_is_refused(store, registry):
    with pytest.raises(HandoffError) as caught:
        ec_handoff.handoff(store, "sha256:" + "0" * 64, PLACEMENT, registry=registry, apply=True)
    assert caught.value.kind is HandoffFailure.NO_RULING


def test_a_projection_refusal_is_refused_before_ec(store, snapshot, registry):
    ruling = ruled(store, snapshot, launch={"chat_template": "/custom.jinja"})
    with pytest.raises(HandoffError) as caught:
        ec_handoff.handoff(store, ruling, PLACEMENT, registry=registry, apply=True)
    assert caught.value.kind is HandoffFailure.PROJECTION_REFUSED and "CUSTOM_CHAT_TEMPLATE" in str(caught.value)
    assert rows(registry) == [] and handoffs(store) == []


@pytest.mark.parametrize("placement,code", [
    ({k: v for k, v in PLACEMENT.items() if k != "port"}, "REQUIRED_FIELD_NULL"),
    (PLACEMENT | {"start_script": "wrong_start.sh"}, "SCRIPT_NAME_MISMATCH"),
])
def test_an_ec_refusal_is_refused_and_nothing_is_recorded(store, snapshot, registry, placement, code):
    ruling = ruled(store, snapshot)
    before = registry.read_bytes()
    with pytest.raises(HandoffError) as caught:
        ec_handoff.handoff(store, ruling, placement, registry=registry, apply=True)
    assert caught.value.kind is HandoffFailure.EC_REFUSED and code in str(caught.value)
    assert registry.read_bytes() == before and handoffs(store) == []


def test_a_missing_registry_is_refused(store, snapshot, tmp_path):
    with pytest.raises(HandoffError) as caught:
        ec_handoff.handoff(store, ruled(store, snapshot), PLACEMENT, registry=tmp_path / "absent.db")
    assert caught.value.kind is HandoffFailure.REGISTRY_MISSING
    assert not (tmp_path / "absent.db").exists()


def test_a_handoff_row_needs_a_recorded_ruling(store):
    with pytest.raises(db.AssessmentStoreError, match="recorded ruling"):
        db.record_handoff(store, ruling_identity="sha256:" + "1" * 64, runtime_profile_id="p",
                          profile_revision="a" * 64, action="CREATE", handed_off_at=NOW)


# --- the operator command --------------------------------------------------------------

def test_the_cli_plans_applies_and_is_idempotent(store, snapshot, registry, tmp_path, capsys):
    ruling = ruled(store, snapshot)
    placement = tmp_path / "placement.json"
    placement.write_text(json.dumps(PLACEMENT), encoding="utf-8")
    command = ["handoff", "--ruling", ruling, "--placement", str(placement), "--registry", str(registry),
               "--db", str(store)]
    assert cli.main(command) == cli.EXIT_OK
    assert json.loads(capsys.readouterr().out)["action"] == "CREATE" and rows(registry) == []
    assert cli.main([*command, "--apply"]) == cli.EXIT_OK
    assert json.loads(capsys.readouterr().out)["applied"] is True and len(rows(registry)) == 1
    assert cli.main([*command, "--apply"]) == cli.EXIT_OK
    assert json.loads(capsys.readouterr().out)["action"] == "UNCHANGED" and len(handoffs(store)) == 1
    assert cli.main([*command[:3], "--placement", str(tmp_path / "absent.json"), *command[5:]]) == cli.EXIT_USAGE
    assert cli.main(["handoff", "--ruling", "sha256:" + "0" * 64, *command[3:]]) == cli.EXIT_REFUSED
    assert "no_ruling" in capsys.readouterr().err


def test_the_registry_is_always_named():
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["handoff", "--ruling", "r", "--placement", "p.json"])


def test_assessment_reaches_ec_only_through_its_cli():
    """The handoff module names EC's CLI and imports nothing from EC."""
    import ast
    import inspect

    tree = ast.parse(inspect.getsource(ec_handoff))
    imported = {node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    imported |= {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    assert not any(name.split(".")[:2] == ["Gepetto", "EC"] for name in imported)
    assert ec_handoff.EC_REGISTRY_CLI.split(".") == ["Gepetto", "EC", "registry", "cli"]
    assert projection.PROJECTED_COLUMNS >= projection.PLACEMENT_KEYS
