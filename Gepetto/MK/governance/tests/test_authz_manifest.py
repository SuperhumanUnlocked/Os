# ---
# Header_Standard: "V1.4"
# Title: "authz-Manifest Loader/Applier Unit Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.MK.Governance.Tests"
# FilePath: "Gepetto/MK/governance/tests/test_authz_manifest.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "1 - Draft"
# Status: "Active"
# Summary: >
#   Unit tests for the BL-062 AP-3.5 authz manifest loader/applier: schema
#   validation, apply-to-existing-clients, required-vs-optional missing-client
#   handling, internal_0 bootstrap-protection, and the shipped manifest's
#   validity.
# DocID: "bca6510a0d0000000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.MK.Governance.AuthzManifest"
#   - "Gepetto.MK.Governance.Tooling"
#   - "Gepetto.MK.Governance.Store"
# DependsOn:
#   - "pip:pytest@8.3.3"
# ---

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from Gepetto.MK.governance.authz_manifest import (
    DEFAULT_MANIFEST_PATH,
    ManifestError,
    apply_authz_manifest,
    load_and_apply,
    load_manifest,
)
from Gepetto.MK.governance.store import MKStore
from Gepetto.MK.governance.tooling import GovernanceTooling
from Gepetto.MK.governance.testing import provision_test_governance_db


@pytest.fixture
def db_path(tmp_path):
    # bootstrap-only base (internal_0, the manifest's required
    # client) + internal_2 (its optional client) via create_client. The manifest
    # applier only touches these two; authz is granted by apply, not the seed.
    return provision_test_governance_db(tmp_path, clients=["internal_2"])


@pytest.fixture
def store(db_path):
    return MKStore(db_path)


@pytest.fixture
def tooling(db_path):
    return GovernanceTooling(db_path)


def _authz(db_path: Path, client_id: str) -> tuple[int, int, int]:
    with closing(sqlite3.connect(str(db_path))) as conn:
        row = conn.execute(
            "SELECT worker_authorized, governance_authorized, "
            "registry_authorized FROM clients WHERE client_id = ?",
            (client_id,),
        ).fetchone()
    return row


def _approvals(db_path: Path, client_id: str) -> tuple[int, int]:
    with closing(sqlite3.connect(str(db_path))) as conn:
        return conn.execute(
            "SELECT read_auto_approve, write_auto_approve FROM clients "
            "WHERE client_id = ?",
            (client_id,),
        ).fetchone()


def _write(tmp_path: Path, obj) -> Path:
    p = tmp_path / "m.json"
    p.write_text(json.dumps(obj), encoding="utf-8")
    return p


class TestLoadManifest:
    def test_shipped_manifest_is_valid(self):
        m = load_manifest()
        assert m["version"] == 1
        assert "internal_0" in m["roles"]
        assert "internal_2" in m["roles"]

    def test_default_path_points_beside_module(self):
        assert DEFAULT_MANIFEST_PATH.name == "authz_manifest.json"
        assert DEFAULT_MANIFEST_PATH.exists()

    def test_missing_file_raises(self, tmp_path):
        with pytest.raises(ManifestError, match="cannot read"):
            load_manifest(tmp_path / "nope.json")

    def test_non_object_root_raises(self, tmp_path):
        with pytest.raises(ManifestError, match="root must be"):
            load_manifest(_write(tmp_path, [1, 2, 3]))

    def test_missing_version_raises(self, tmp_path):
        with pytest.raises(ManifestError, match="version"):
            load_manifest(_write(tmp_path, {"roles": {}}))

    def test_missing_roles_raises(self, tmp_path):
        with pytest.raises(ManifestError, match="roles"):
            load_manifest(_write(tmp_path, {"version": 1}))

    def test_role_missing_required_flag_raises(self, tmp_path):
        obj = {"version": 1, "roles": {"internal_0": {
            "worker": True, "governance": True, "registry": True}}}
        with pytest.raises(ManifestError, match="required"):
            load_manifest(_write(tmp_path, obj))

    def test_role_missing_bool_raises(self, tmp_path):
        obj = {"version": 1, "roles": {"internal_0": {
            "required": True, "worker": True, "governance": True}}}
        with pytest.raises(ManifestError, match="registry"):
            load_manifest(_write(tmp_path, obj))


class TestApplyManifest:
    def test_applies_flags_to_existing_clients(self, db_path, store, tooling):
        manifest = {
            "version": 1,
            "roles": {
                "internal_2": {
                    "required": False, "worker": True,
                    "governance": True, "registry": True,
                    "read_auto_approve": True, "write_auto_approve": False,
                },
            },
        }
        warnings = apply_authz_manifest(
            manifest, store=store, tooling=tooling
        )
        assert warnings == []
        assert _authz(db_path, "internal_2") == (1, 1, 1)
        # Approval grants applied via the dedicated setter (BL-079 AP-2).
        assert _approvals(db_path, "internal_2") == (1, 0)

    def test_shipped_manifest_applies(self, db_path, store, tooling):
        # external_2 (optional) is absent in this fixture -> skipped with a warning.
        load_and_apply(store=store, tooling=tooling)
        # internal_0: worker stripped to 0, gov/reg preserved.
        assert _authz(db_path, "internal_0") == (0, 1, 1)
        # internal_2: worker on, gov/reg off.
        assert _authz(db_path, "internal_2") == (1, 0, 0)
        # Revocation posture (BL-079 AP-3): reconstruction revokes approvals to
        # 0/0 for ALL clients, no exception -- rights are re-grantable via the UI.
        assert _approvals(db_path, "internal_0") == (0, 0)
        assert _approvals(db_path, "internal_2") == (0, 0)

    def test_missing_required_client_is_fatal(self, store, tooling):
        manifest = {
            "version": 1,
            "roles": {
                "internal_9": {
                    "required": True, "worker": False,
                    "governance": True, "registry": True,
                },
            },
        }
        with pytest.raises(ManifestError, match="required client"):
            apply_authz_manifest(manifest, store=store, tooling=tooling)

    def test_missing_optional_client_is_warning(self, store, tooling):
        manifest = {
            "version": 1,
            "roles": {
                "internal_9": {
                    "required": False, "worker": True,
                    "governance": False, "registry": False,
                },
            },
        }
        warnings = apply_authz_manifest(
            manifest, store=store, tooling=tooling
        )
        assert len(warnings) == 1
        assert "internal_9" in warnings[0]

    def test_internal_0_gov_reg_not_strippable(self, db_path, store, tooling):
        """Bootstrap-protection: a manifest cannot strip internal_0 gov/reg."""
        manifest = {
            "version": 1,
            "roles": {
                "internal_0": {
                    "required": True, "worker": False,
                    "governance": False, "registry": False,
                    "read_auto_approve": True, "write_auto_approve": False,
                },
            },
        }
        warnings = apply_authz_manifest(
            manifest, store=store, tooling=tooling
        )
        # gov + reg preserved despite the manifest asking to strip them.
        assert _authz(db_path, "internal_0")[1:] == (1, 1)
        assert any("governance" in w for w in warnings)
        assert any("registry" in w for w in warnings)
