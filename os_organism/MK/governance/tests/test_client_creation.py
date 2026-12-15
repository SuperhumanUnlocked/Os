"""One-client creation and client verdicts (``tooling.create_new_client``,
``validate_new_client``, ``judge_client``; ``consistency_checks.client_findings``).

Failure mechanisms protected (Critical: unauthorized access, persistent wrong
governance data, false compatibility verdict):
- a partial create leaves a client row without its bindings, flags or grants
  -- a safe-deny half client that a rerun cannot complete -- or writes over
  another client;
- an invalid input (identity, binding, text, flag vs role) reaches the store;
- a stored client with a deviating authz flag or an invalid binding is judged
  COMPATIBLE, so a release would accept it as the introduced client;
- the per-client C2-C4 view leaks other clients' faults or hides its own.

Stores are byte copies of the MK test templates under ``tmp_path``; the C2-C4
case builds two scratch reconstructions from a test topology and manifest.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from os_organism.MK.governance.authz_manifest import DEFAULT_MANIFEST_PATH
from os_organism.MK.governance.consistency_checks import (
    _CLASSIFICATION_MANIFEST,
    _PROJECTION_CLASSES,
    client_findings,
)
from os_organism.MK.governance.identity import (
    BindingKind,
    BindingSpec,
    ClientKind,
    LifecycleStatus,
)
from os_organism.MK.governance.reconstruction_oracle import build_reconstruction_oracle
from os_organism.MK.governance.store import MKStore
from os_organism.MK.governance.tests.test_consistency_checks import _TOPOLOGY
from os_organism.MK.governance.tooling import (
    ClientCreationRefused,
    ClientVerdictKind,
    GovernanceTooling,
    NewClient,
    judge_client,
    validate_new_client,
)
from os_organism.persistence.baseline import project_curated
from os_organism.persistence.classification import load_manifest
from os_organism.persistence.seed_validation import (
    SemanticOperation,
    SemanticValidationContext,
)

_ROLE = {"required": False, "worker": True, "governance": False, "registry": False,
         "grants": {"tests": {"run": "auto"}}}
_NEW = NewClient(
    client_id="external_9",
    client_kind=ClientKind.EXTERNAL,
    bindings=(BindingSpec(BindingKind.PROCESS_ANCHOR, "a-e9"),),
    display_name="Probe",
    description="probe client",
    workspace_root="D:/ws/probe",
    visible_in_ui=True,
    worker_authorized=True,
)


def _rows(db: Path) -> dict[str, list[tuple]]:
    with closing(sqlite3.connect(db)) as conn:
        return {
            "clients": conn.execute("SELECT * FROM clients ORDER BY client_id").fetchall(),
            "bindings": conn.execute(
                "SELECT * FROM client_bindings ORDER BY client_id, binding_kind, binding_value"
            ).fetchall(),
        }


def _client_rows(db: Path, client_id: str) -> dict[str, list[tuple]]:
    return {table: [r for r in rows if r[0] == client_id] for table, rows in _rows(db).items()}


@pytest.fixture
def gov(tmp_path: Path, governance_template) -> Path:
    return governance_template(tmp_path, clients=["external_1", "internal_2"])


@pytest.fixture
def hook_calls() -> list[str]:
    return []


@pytest.fixture
def tooling(gov: Path, hook_calls: list[str]) -> GovernanceTooling:
    return GovernanceTooling(gov, snapshot_hook=hook_calls.append)


def test_create_writes_every_field_and_touches_no_other_client(gov, tooling, hook_calls):
    before = _rows(gov)

    tooling.create_new_client(_NEW, _ROLE, actor="release")

    client = MKStore(gov).get_client("external_9")
    assert (client.display_name, client.description, client.workspace_root) == (
        "Probe", "probe client", "D:/ws/probe")
    assert (client.client_kind, client.client_type, client.status, client.visible_in_ui) == (
        "external", "external", "active", True)
    assert (client.worker_authorized, client.governance_authorized,
            client.registry_authorized) == (True, False, False)
    # The R3 default with the role's grant written over it (create_client + set_grant).
    assert {c: dict(k) for c, k in client.grants.items()} == {
        "file_access": {"read": "session", "write": "confirmation"}, "tests": {"run": "auto"}}
    assert [(b.binding_kind, b.binding_value, b.status)
            for b in MKStore(gov).list_bindings("external_9")] == [
        ("process_anchor", "a-e9", "active")]
    after = _rows(gov)
    for table in ("clients", "bindings"):
        assert [r for r in after[table] if r[0] != "external_9"] == before[table]
    assert hook_calls == ["create_new_client"]
    assert judge_client(MKStore(gov), "external_9", _ROLE).verdict is ClientVerdictKind.COMPATIBLE


_INVALID: list[tuple[str, NewClient, Any, str]] = [
    ("id_format", replace(_NEW, client_id="External-9"), _ROLE, "client_id"),
    ("prefix_not_kind", replace(_NEW, client_id="internal_9"), _ROLE, "client_id"),
    ("bootstrap_slot", replace(_NEW, client_id="internal_0", client_kind=ClientKind.INTERNAL,
                               bindings=(BindingSpec(BindingKind.IP_ALLOWLIST, "127.0.0.1"),)),
     _ROLE, "client_id"),
    ("no_active_binding", replace(_NEW, bindings=(
        BindingSpec(BindingKind.PROCESS_ANCHOR, "a-e9", LifecycleStatus.INACTIVE),)),
     _ROLE, "bindings"),
    ("binding_kind_mismatch", replace(_NEW, bindings=(
        BindingSpec(BindingKind.IP_ALLOWLIST, "127.0.0.1"),)), _ROLE, "bindings"),
    ("binding_value_invalid", replace(_NEW, bindings=(
        BindingSpec(BindingKind.PROCESS_ANCHOR, "has space"),)), _ROLE, "bindings[0].binding_value"),
    ("blank_display_name", replace(_NEW, display_name="  "), _ROLE, "display_name"),
    ("visible_not_bool", replace(_NEW, visible_in_ui=1), _ROLE, "visible_in_ui"),
    ("flag_differs_from_role", replace(_NEW, registry_authorized=True), _ROLE,
     "registry_authorized"),
    ("unauthorized_holder", replace(_NEW, governance_authorized=True),
     {**_ROLE, "governance": True}, "role"),
    ("role_malformed", _NEW, {k: v for k, v in _ROLE.items() if k != "registry"}, "role"),
    ("role_grants_malformed", _NEW, {**_ROLE, "grants": {"tests": {"run": "sometimes"}}}, "role"),
]


@pytest.mark.parametrize(("client", "role", "field"), [c[1:] for c in _INVALID],
                         ids=[c[0] for c in _INVALID])
def test_invalid_input_refuses_with_nothing_written(gov, tooling, hook_calls, client, role, field):
    verdict = validate_new_client(client, role)
    assert verdict.verdict is ClientVerdictKind.CREATE_INVALID
    assert field in {f.field for f in verdict.findings}, verdict.describe()
    before = gov.read_bytes()

    with pytest.raises(ClientCreationRefused) as refused:
        tooling.create_new_client(client, role, actor="release")

    assert field in {f.field for f in refused.value.verdict.findings}
    assert gov.read_bytes() == before
    assert hook_calls == []


def test_failure_inside_the_transaction_leaves_nothing_and_rerun_completes(gov, tooling, hook_calls):
    # A real failure after the client row is inserted: the binding INSERT aborts.
    with closing(sqlite3.connect(gov)) as conn:
        conn.execute("CREATE TRIGGER inject AFTER INSERT ON client_bindings "
                     "BEGIN SELECT RAISE(ABORT, 'injected'); END")
        conn.commit()
    before = _rows(gov)

    with pytest.raises(sqlite3.IntegrityError, match="injected"):
        tooling.create_new_client(_NEW, _ROLE, actor="release")

    assert _rows(gov) == before
    assert _client_rows(gov, "external_9") == {"clients": [], "bindings": []}
    assert hook_calls == []
    with closing(sqlite3.connect(gov)) as conn:
        conn.execute("DROP TRIGGER inject")
        conn.commit()
    tooling.create_new_client(_NEW, _ROLE, actor="release")
    assert len(_client_rows(gov, "external_9")["bindings"]) == 1


@pytest.mark.parametrize("client", [_NEW, replace(_NEW, client_id="external_1")],
                         ids=["created_twice", "existing_client"])
def test_duplicate_id_refused(gov, tooling, client):
    if client.client_id == "external_9":
        tooling.create_new_client(client, _ROLE, actor="release")
    before = _rows(gov)

    with pytest.raises(ClientCreationRefused) as refused:
        tooling.create_new_client(client, _ROLE, actor="release")

    assert [(f.field, f.reason) for f in refused.value.verdict.findings] == [
        ("client_id", "already exists")]
    assert _rows(gov) == before


def _legacy_governance_flag(db: Path) -> None:
    # Only an incompatible pre-existing row can carry this flag now.
    with closing(sqlite3.connect(db)) as conn:
        conn.execute("UPDATE clients SET governance_authorized = 1 WHERE client_id = 'external_9'")
        conn.commit()


def _break_binding(db: Path) -> None:
    with closing(sqlite3.connect(db)) as conn:
        conn.execute("UPDATE client_bindings SET binding_value = 'not an anchor' "
                     "WHERE client_id = 'external_9'")
        conn.commit()


_JUDGED: list[tuple[str, Any, Any, tuple[str, ...]]] = [
    ("sound", lambda db, t: None, _ROLE, ()),
    ("flag_deviates", lambda db, t: _legacy_governance_flag(db), _ROLE, ("governance_authorized",)),
    ("role_deviates", lambda db, t: None, {**_ROLE, "worker": False}, ("worker_authorized",)),
    # Its only active binding is invalid: the value, and the create invariant.
    ("binding_invalid", lambda db, t: _break_binding(db), _ROLE,
     ("bindings[0].binding_value", "bindings")),
    ("grants_content_not_compared", lambda db, t: t.revoke_grant(
        "external_9", "tests", "run", actor="op"), _ROLE, ()),
    ("unknown_client", lambda db, t: None, _ROLE, ("client_id",)),
]


@pytest.mark.parametrize(("mutate", "role", "fields"), [c[1:] for c in _JUDGED],
                         ids=[c[0] for c in _JUDGED])
def test_judge_client(gov, tooling, mutate, role, fields):
    tooling.create_new_client(_NEW, _ROLE, actor="release")
    mutate(gov, tooling)
    client_id = "external_8" if fields == ("client_id",) else "external_9"
    before = gov.read_bytes()

    verdict = judge_client(MKStore(gov), client_id, role)

    assert tuple(f.field for f in verdict.findings) == fields, verdict.describe()
    assert verdict.verdict is (
        ClientVerdictKind.INCOMPATIBLE if fields else ClientVerdictKind.COMPATIBLE)
    assert "not an anchor" not in verdict.describe()
    assert gov.read_bytes() == before


# ---------------------------------------------------------------------------
# C2-C4 per client
# ---------------------------------------------------------------------------

_E9_TOPOLOGY = {"client_id": "external_9", "client_kind": "external",
                "workspace_root": None, "visible_in_ui": True, "display_name": "Probe",
                "bindings": [{"binding_kind": "process_anchor", "binding_value": "a-e9",
                              "status": "active"}]}


def _reconstruct(root: Path, clients: list[dict], manifest: Path) -> Path:
    root.mkdir()
    topology = root / "topology.json"
    topology.write_text(json.dumps({**_TOPOLOGY, "clients": clients}), encoding="utf-8")
    return build_reconstruction_oracle(root, topology_path=topology, manifest_path=manifest)


@pytest.fixture
def per_client(tmp_path: Path):
    manifest = tmp_path / "authz_manifest.json"
    data = json.loads(DEFAULT_MANIFEST_PATH.read_text(encoding="utf-8"))
    data["roles"]["external_9"] = _ROLE
    manifest.write_text(json.dumps(data), encoding="utf-8")
    live = _reconstruct(tmp_path / "live", list(_TOPOLOGY["clients"]), manifest).db_path
    oracle = _reconstruct(tmp_path / "oracle", [*_TOPOLOGY["clients"], _E9_TOPOLOGY], manifest)
    GovernanceTooling(live).create_new_client(
        replace(_NEW, description=None, workspace_root=None), _ROLE, actor="release")

    def ctx() -> SemanticValidationContext:
        subject = project_curated(live, load_manifest(_CLASSIFICATION_MANIFEST),
                                  classes=_PROJECTION_CLASSES)
        return SemanticValidationContext(
            operation=SemanticOperation.STARTUP, target_db="governance",
            subject={"tables": subject}, oracle=oracle, counterparts={"governance": live})
    return live, ctx


def test_created_client_has_no_c2_c4_finding(per_client):
    _, ctx = per_client
    assert client_findings("external_9", ctx()) == []


def test_per_client_findings_hold_only_that_id(per_client):
    live, ctx = per_client
    tooling = GovernanceTooling(live)
    tooling.set_display_name("external_9", "Other", actor="op")
    tooling.set_visible("internal_2", False, actor="op")

    findings = client_findings("external_9", ctx())

    assert [(f.structured.check, f.structured.row_id, f.structured.field)
            for f in findings] == [("C3", "external_9", "display_name")]
    assert {f.structured.row_id for f in client_findings("internal_2", ctx())} == {"internal_2"}
