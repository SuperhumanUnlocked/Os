from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from os_organism.MK.governance.authz_manifest import (
    DEFAULT_MANIFEST_PATH,
    ManifestError,
    apply_authz_manifest,
    load_and_apply,
    load_manifest,
)
from os_organism.MK.governance.store import MKStore
from os_organism.MK.governance.tooling import GovernanceTooling


@pytest.fixture
def db_path(tmp_path, governance_template):
    # bootstrap-only base (internal_0, the manifest's required
    # client) + internal_2 (its optional client) via create_client. The manifest
    # applier only touches these two; authz is granted by apply, not the seed.
    return governance_template(tmp_path, clients=["internal_2"])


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


_DEFAULT = {"file_access": {"read": "session", "write": "confirmation"}}
# internal_0's stored grants after apply: the manifest's R3 default plus the
# seed's Observer control entry (BL-192 AP-6b), inert history since BL-194 B0-1 --
# a system cluster the manifest never names, so apply (reset included) neither
# revokes nor rewrites it.
_INTERNAL_0 = {**_DEFAULT, "observer_control": {"configure_schedule": "auto", "request_scan": "auto"}}


def _grants(db_path: Path, client_id: str) -> dict:
    with closing(sqlite3.connect(str(db_path))) as conn:
        (text,) = conn.execute(
            "SELECT grants FROM clients WHERE client_id = ?",
            (client_id,),
        ).fetchone()
    return json.loads(text)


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

    @pytest.mark.tier_b
    def test_default_path_points_beside_module(self):
        assert DEFAULT_MANIFEST_PATH.name == "authz_manifest.json"
        assert DEFAULT_MANIFEST_PATH.exists()

    @pytest.mark.tier_b
    def test_missing_file_raises(self, tmp_path):
        with pytest.raises(ManifestError, match="cannot read"):
            load_manifest(tmp_path / "nope.json")

    @pytest.mark.tier_b
    def test_non_object_root_raises(self, tmp_path):
        with pytest.raises(ManifestError, match="root must be"):
            load_manifest(_write(tmp_path, [1, 2, 3]))

    @pytest.mark.tier_b
    def test_missing_version_raises(self, tmp_path):
        with pytest.raises(ManifestError, match="version"):
            load_manifest(_write(tmp_path, {"roles": {}}))

    @pytest.mark.tier_b
    def test_missing_roles_raises(self, tmp_path):
        with pytest.raises(ManifestError, match="roles"):
            load_manifest(_write(tmp_path, {"version": 1}))

    @pytest.mark.tier_b
    def test_role_missing_required_flag_raises(self, tmp_path):
        obj = {"version": 1, "roles": {"internal_0": {
            "worker": True, "governance": True, "registry": True}}}
        with pytest.raises(ManifestError, match="required"):
            load_manifest(_write(tmp_path, obj))

    @pytest.mark.tier_b
    def test_role_missing_bool_raises(self, tmp_path):
        obj = {"version": 1, "roles": {"internal_0": {
            "required": True, "worker": True, "governance": True}}}
        with pytest.raises(ManifestError, match="registry"):
            load_manifest(_write(tmp_path, obj))

    @pytest.mark.tier_b
    @pytest.mark.parametrize("grants,detail", [
        ({"file_access": "auto"}, "must be a JSON object"),
        ({"file_access": {"read": "workflow"}}, "invalid mode"),
        ({"": {"read": "auto"}}, "invalid cluster id"),
        ({"file_access": {"": "auto"}}, "invalid action kind"),
    ])
    def test_role_invalid_grants_raises(self, tmp_path, grants, detail):
        role = {"required": True, "worker": True, "governance": True,
                "registry": True, "grants": grants}
        obj = {"version": 1, "roles": {"internal_0": role}}
        with pytest.raises(ManifestError, match="invalid 'grants'") as exc:
            load_manifest(_write(tmp_path, obj))
        assert detail in str(exc.value)

    @pytest.mark.tier_b
    def test_retired_flag_keys_are_not_read(self):
        for role in load_manifest()["roles"].values():
            assert "read_auto_approve" not in role
            assert "write_auto_approve" not in role


class TestApplyManifest:
    def test_applies_flags_to_existing_clients(self, db_path, store, tooling):
        manifest = {
            "version": 1,
            "roles": {
                "internal_2": {
                    "required": False, "worker": True,
                    "governance": True, "registry": True,
                    "grants": {"file_access": {"read": "auto"},
                               "tests": {"run": "confirmation"}},
                },
            },
        }
        before = _authz(db_path, "internal_2")
        with pytest.raises(ManifestError, match="only internal_0"):
            apply_authz_manifest(manifest, store=store, tooling=tooling, grant_targets=frozenset())
        assert _authz(db_path, "internal_2") == before
        manifest["roles"]["internal_2"]["governance"] = False
        warnings = apply_authz_manifest(
            manifest, store=store, tooling=tooling,
            grant_targets=frozenset({"internal_2"}),
        )
        assert warnings == []
        assert _authz(db_path, "internal_2") == (1, 0, 1)
        # Capability grants applied entry by entry via set_grant: the named
        # kinds are re-moded, unnamed ones (write) keep their current mode.
        assert _grants(db_path, "internal_2") == {
            "file_access": {"read": "auto", "write": "confirmation"},
            "tests": {"run": "confirmation"},
        }

    def test_shipped_manifest_applies(self, db_path, store, tooling):
        # external_2 (optional) is absent in this fixture -> skipped with a warning.
        load_and_apply(store=store, tooling=tooling)
        # internal_0: worker stripped to 0, gov/reg preserved.
        assert _authz(db_path, "internal_0") == (0, 1, 1)
        # internal_2: worker on, gov/reg off.
        assert _authz(db_path, "internal_2") == (1, 0, 0)
        # F165-01: internal_0 is occupied (seeded display_name) and keeps its
        # grants; internal_2 is reserved here (no display_name) and receives the
        # manifest's R3 default.
        assert _grants(db_path, "internal_0") == _INTERNAL_0
        assert _grants(db_path, "internal_2") == _DEFAULT

    def test_grants_skip_non_targets_but_role_flags_still_apply(
        self, db_path, store, tooling
    ):
        tooling.set_grant("internal_2", "file_access", "read", "auto", actor="op")
        manifest = {"version": 1, "roles": {"internal_2": {
            "required": False, "worker": True, "governance": False,
            "registry": False, "grants": {"file_access": {"read": "session"}},
        }}}
        apply_authz_manifest(
            manifest, store=store, tooling=tooling, grant_targets=frozenset()
        )
        assert _authz(db_path, "internal_2") == (1, 0, 0)
        assert _grants(db_path, "internal_2")["file_access"]["read"] == "auto"

    def test_load_and_apply_reset_overwrites_occupied(self, db_path, store, tooling):
        tooling.set_grant("internal_0", "file_access", "write", "auto", actor="op")
        load_and_apply(store=store, tooling=tooling)
        assert _grants(db_path, "internal_0")["file_access"]["write"] == "auto"
        load_and_apply(store=store, tooling=tooling, reset_grants=True)
        assert _grants(db_path, "internal_0") == _INTERNAL_0

    def test_missing_required_client_is_fatal(self, store, tooling):
        manifest = {
            "version": 1,
            "roles": {
                "internal_9": {
                    "required": True, "worker": False,
                    "governance": False, "registry": True,
                },
            },
        }
        with pytest.raises(ManifestError, match="required client"):
            apply_authz_manifest(
                manifest, store=store, tooling=tooling, grant_targets=frozenset()
            )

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
            manifest, store=store, tooling=tooling, grant_targets=frozenset()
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
                    "grants": {"file_access": {"read": "auto"}},
                },
            },
        }
        warnings = apply_authz_manifest(
            manifest, store=store, tooling=tooling,
            grant_targets=frozenset({"internal_0"}),
        )
        # gov + reg preserved despite the manifest asking to strip them.
        assert _authz(db_path, "internal_0")[1:] == (1, 1)
        assert any("governance" in w for w in warnings)
        assert any("registry" in w for w in warnings)
