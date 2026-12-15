"""Unit tests for ``os_organism.MK.governance.tooling.GovernanceTooling``.

Mirrors the fixture and class-grouping pattern of ``test_store.py`` so the
two files can be read side-by-side.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

import pytest

from os_organism.MK.governance import store as store_mod
from os_organism.MK.governance import tooling as tooling_mod
from os_organism.MK.governance.authz_manifest import apply_authz_manifest
from os_organism.MK.governance.identity import (
    BindingKind,
    BindingSpec,
    ClientKind,
    IdentityFailure,
)
from os_organism.MK.governance.models import GrantMode
from os_organism.MK.governance.store import MKStore
from os_organism.MK.governance.system_permissions import (
    SYSTEM_PERMISSIONS,
    SystemPermission,
    is_system_cluster,
)
from os_organism.MK.governance.tests.test_store import (
    entries,
    marked_governance,
    run_as_production,
    set_schema_version,
)
from os_organism.MK.governance.tooling import (
    _AUTHZ_FLAGS,
    SYSTEM_MANAGED,
    ClientCreationRefused,
    GovernanceTooling,
    NewClient,
    SystemClusterRefused,
    TopologyError,
)
from os_organism.MK.governance.topology_apply import apply_topology
from os_organism.MK.governance.topology_local import ClientTopology
from os_organism.persistence import state_root
from os_organism.persistence.tests.test_state_root import mark_state_root

# ==========================================================================
# Fixtures
# ==========================================================================


@pytest.fixture
def seeded_db_path(tmp_path, governance_template):
    """Bootstrap-only DB (internal_0) + external_1 / internal_2 provisioned via
    create_client. These tooling tests exercise setter/lifecycle
    BEHAVIOUR on existing clients, not seed shape, so they route through the
    seed-independent helper (the 7-slot seed is gone)."""
    return governance_template(
        tmp_path, clients=["external_1", "internal_2"]
    )


@pytest.fixture
def tooling(seeded_db_path):
    return GovernanceTooling(seeded_db_path)


@pytest.fixture
def read_row(seeded_db_path):
    """Return a helper that reads a client row as a dict."""
    def _read(slot: str) -> dict | None:
        with closing(sqlite3.connect(seeded_db_path)) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT * FROM clients WHERE client_id = ?", (slot,)
            ).fetchone()
        return dict(row) if row is not None else None
    return _read


# The R3 default (the retired flags at 0/0), as stored text and parsed.
DEFAULT = {"file_access": {"read": "session", "write": "confirmation"}}
DEFAULT_TEXT = '{"file_access":{"read":"session","write":"confirmation"}}'
# The Observer control entry the seed gives internal_0 (BL-192 AP-6b): a system
# cluster since BL-194 B0-1, kept as inert history.
SEEDED_OBSERVER = {"configure_schedule": "auto", "request_scan": "auto"}


def _grants(row: dict) -> dict:
    return json.loads(row["grants"])


# ==========================================================================
# TestGovernanceToolingInit
# ==========================================================================


@pytest.mark.tier_b
class TestGovernanceToolingInit:
    """Constructor behaviour — fail-fast on missing DB."""

    def test_raises_filenotfound_on_missing_db(self, tmp_path):
        missing = tmp_path / "does_not_exist.db"
        with pytest.raises(FileNotFoundError, match="MK governance DB not found"):
            GovernanceTooling(missing)

    def test_raises_with_bootstrap_hint(self, tmp_path):
        missing = tmp_path / "nope.db"
        with pytest.raises(FileNotFoundError) as exc:
            GovernanceTooling(missing)
        assert "migrate up --db governance" in str(exc.value)
        assert "seed --db governance" in str(exc.value)

    def test_accepts_seeded_db(self, seeded_db_path):
        gt = GovernanceTooling(seeded_db_path)
        assert gt.db_path == seeded_db_path


# ==========================================================================
# TestSetDisplayName
# ==========================================================================


@pytest.mark.tier_b
class TestSetDisplayName:

    def test_sets_name_and_provenance(self, tooling, read_row):
        tooling.set_display_name("external_1", "Claude", actor="operator")
        row = read_row("external_1")
        assert row["display_name"] == "Claude"
        assert row["updated_by"] == "operator"

    def test_none_clears_display_name(self, tooling, read_row):
        tooling.set_display_name("external_1", "Claude", actor="op")
        tooling.set_display_name("external_1", None, actor="op")
        row = read_row("external_1")
        assert row["display_name"] is None

    @pytest.mark.parametrize("bad_name", ["", "\t"])
    def test_empty_or_whitespace_name_rejected(self, tooling, bad_name):
        with pytest.raises(ValueError, match="display_name must be"):
            tooling.set_display_name("external_1", bad_name, actor="op")

    def test_invalid_slot_rejected(self, tooling):
        with pytest.raises(ValueError, match="invalid client_id format"):
            tooling.set_display_name("not_a_slot", "X", actor="op")


# ==========================================================================
# TestSetApproval
# ==========================================================================


class TestSetGrant:

    def test_remodes_one_kind_and_keeps_the_rest(self, tooling, read_row):
        tooling.set_grant("external_1", "file_access", "read", "auto", actor="operator")
        row = read_row("external_1")
        assert _grants(row) == {"file_access": {"read": "auto", "write": "confirmation"}}
        assert row["updated_by"] == "operator"

    def test_accepts_enum_member(self, tooling, read_row):
        tooling.set_grant(
            "external_1", "file_access", "write", GrantMode.AUTO, actor="op"
        )
        assert _grants(read_row("external_1"))["file_access"]["write"] == "auto"

    def test_adds_new_cluster_and_kind(self, tooling, read_row):
        tooling.set_grant("external_1", "tests", "run", "confirmation", actor="op")
        assert _grants(read_row("external_1")) == {
            **DEFAULT, "tests": {"run": "confirmation"},
        }

    def test_stored_text_is_canonical(self, tooling, read_row):
        tooling.set_grant("external_1", "file_access", "read", "session", actor="op")
        assert read_row("external_1")["grants"] == DEFAULT_TEXT

    @pytest.mark.parametrize("mode", ["workflow", "AUTO", ""], ids=["unknown", "case", "empty"])
    def test_invalid_mode_rejected_before_write(self, tooling, read_row, mode):
        before = read_row("external_1")
        with pytest.raises(ValueError):
            tooling.set_grant("external_1", "file_access", "read", mode, actor="op")
        assert read_row("external_1") == before

    @pytest.mark.parametrize("cluster,kind", [
        ("", "read"), (" ", "read"), ("file_access", "read "), (None, "read"),
    ], ids=["empty", "blank", "padded", "none"])
    def test_blank_or_padded_ids_rejected(self, tooling, cluster, kind):
        with pytest.raises(ValueError, match="must be a non-empty, unpadded"):
            tooling.set_grant("external_1", cluster, kind, "auto", actor="op")

    def test_invalid_slot_rejected(self, tooling):
        with pytest.raises(ValueError, match="invalid client_id format"):
            tooling.set_grant("not_a_slot", "file_access", "read", "auto", actor="op")

    def test_unknown_slot_rejected(self, tooling):
        with pytest.raises(TopologyError) as exc:
            tooling.set_grant("external_9", "file_access", "read", "auto", actor="op")
        assert exc.value.failure is IdentityFailure.UNKNOWN_CLIENT

    def test_internal_0_may_be_remoded(self, tooling, read_row):
        tooling.set_grant("internal_0", "file_access", "write", "auto", actor="op")
        grants = _grants(read_row("internal_0"))
        assert grants["file_access"]["write"] == "auto"
        # The seed's system-cluster entry is inert history: kept as stored.
        assert grants["observer_control"] == SEEDED_OBSERVER

    def test_unreadable_stored_grants_are_replaced(self, tooling, read_row, seeded_db_path):
        with closing(sqlite3.connect(seeded_db_path)) as conn:
            conn.execute("UPDATE clients SET grants = 'not json' WHERE client_id = 'external_1'")
            conn.commit()
        tooling.set_grant("external_1", "file_access", "read", "auto", actor="op")
        assert _grants(read_row("external_1")) == {"file_access": {"read": "auto"}}


class TestRevokeGrant:

    def test_revokes_one_kind(self, tooling, read_row):
        assert tooling.revoke_grant("external_1", "file_access", "write", actor="op") is True
        row = read_row("external_1")
        assert _grants(row) == {"file_access": {"read": "session"}}
        assert row["updated_by"] == "op"

    def test_last_kind_drops_the_cluster(self, tooling, read_row):
        tooling.revoke_grant("external_1", "file_access", "read", actor="op")
        tooling.revoke_grant("external_1", "file_access", "write", actor="op")
        assert read_row("external_1")["grants"] == "{}"

    def test_absent_grant_is_a_noop_without_write(self, tooling, read_row):
        before = read_row("external_1")
        assert tooling.revoke_grant("external_1", "tests", "run", actor="other") is False
        assert tooling.revoke_grant("external_1", "file_access", "delete", actor="other") is False
        assert read_row("external_1") == before

    def test_internal_0_grants_are_revocable(self, tooling, read_row):
        """BL-165 v1.2 (PL R5): no blanket grant protection for the bootstrap
        slot. Its self-lockout protection is its authority flags, which a
        grant revoke never touches."""
        before = read_row("internal_0")
        assert "read" in _grants(before).get("file_access", {})
        assert tooling.revoke_grant("internal_0", "file_access", "read", actor="op") is True
        after = read_row("internal_0")
        assert "read" not in _grants(after).get("file_access", {})
        assert _grants(after)["observer_control"] == SEEDED_OBSERVER
        assert after["governance_authorized"] == before["governance_authorized"] == 1
        assert after["registry_authorized"] == before["registry_authorized"]

    def test_blank_ids_rejected(self, tooling):
        with pytest.raises(ValueError, match="must be a non-empty, unpadded"):
            tooling.revoke_grant("external_1", "file_access", "", actor="op")

    def test_unknown_slot_rejected(self, tooling):
        with pytest.raises(TopologyError):
            tooling.revoke_grant("external_9", "file_access", "read", actor="op")


# ==========================================================================
# System permissions (BL-194 B0-1)
# ==========================================================================

# A role that grants nothing but the system cluster; its flags differ from the
# fixture's internal_2 so a write before the refusal would show.
_SYSTEM_ROLE = {"required": False, "worker": False, "governance": False, "registry": True,
                "grants": {"observer_control": {"request_scan": "auto"}}}
_SYSTEM_MANIFEST = {"version": 1, "roles": {"internal_2": _SYSTEM_ROLE}}


def _store_rows(db) -> list[list[tuple]]:
    with closing(sqlite3.connect(db)) as conn:
        return [
            conn.execute("SELECT * FROM clients ORDER BY client_id").fetchall(),
            conn.execute("SELECT * FROM client_bindings ORDER BY client_id, binding_kind, "
                         "binding_value").fetchall(),
        ]


def _create_new_client(db) -> None:
    client = NewClient("external_9", ClientKind.EXTERNAL,
                       (BindingSpec(BindingKind.PROCESS_ANCHOR, "a-e9"),),
                       registry_authorized=True)
    GovernanceTooling(db).create_new_client(client, _SYSTEM_ROLE, actor="op")


class TestSystemPermissions:

    def test_observer_control_is_the_one_system_permission(self):
        assert SYSTEM_PERMISSIONS == (SystemPermission(
            cluster="observer_control", holder="internal_0",
            kinds={"configure_schedule": "auto", "request_scan": "auto"}, channel="http",
        ),)
        assert is_system_cluster("observer_control")
        assert not is_system_cluster("file_access")

    @pytest.mark.parametrize("write,refusal", [
        (lambda db: GovernanceTooling(db).set_grant(
            "internal_2", "observer_control", "request_scan", "auto", actor="op"),
         SystemClusterRefused),
        (lambda db: GovernanceTooling(db).revoke_grant(
            "internal_0", "observer_control", "request_scan", actor="op"),
         SystemClusterRefused),
        (_create_new_client, ClientCreationRefused),
        (lambda db: apply_authz_manifest(
            _SYSTEM_MANIFEST, store=MKStore(db), tooling=GovernanceTooling(db),
            grant_targets=frozenset({"internal_2"})),
         SystemClusterRefused),
        (lambda db: apply_topology(
            ClientTopology(1, (), False, Path("client_topology.local.json")),
            store=MKStore(db), tooling=GovernanceTooling(db), manifest=_SYSTEM_MANIFEST,
            reset_grants=True),
         SystemClusterRefused),
    ], ids=["set_grant", "revoke_grant", "create_new_client", "apply_authz_manifest",
            "apply_topology"])
    def test_every_ordinary_writer_refuses_and_writes_nothing(
            self, seeded_db_path, write, refusal):
        before = _store_rows(seeded_db_path)
        with pytest.raises(refusal) as exc:
            write(seeded_db_path)
        assert "observer_control" in str(exc.value) and SYSTEM_MANAGED in str(exc.value)
        assert _store_rows(seeded_db_path) == before


# ==========================================================================
# TestSetVisible
# ==========================================================================


class TestSetVisible:
    """`set_visible` — flips ``visible_in_ui`` (Governance-tab surfacing)."""

    @pytest.mark.tier_b
    def test_flips_on_and_off(self, tooling, read_row):
        tooling.set_visible("external_1", False, actor="op")
        assert read_row("external_1")["visible_in_ui"] == 0
        tooling.set_visible("external_1", True, actor="op")
        assert read_row("external_1")["visible_in_ui"] == 1

    def test_internal_0_rejected(self, tooling):
        with pytest.raises(ValueError, match="internal_0"):
            tooling.set_visible("internal_0", True, actor="op")

    @pytest.mark.tier_b
    def test_invalid_slot_rejected(self, tooling):
        with pytest.raises(ValueError, match="invalid client_id format"):
            tooling.set_visible("not_a_slot", True, actor="op")


# ==========================================================================
# TestSetWorkspaceRoot
# ==========================================================================


class TestSetWorkspaceRoot:
    """`set_workspace_root` — per-client filesystem boundary write API.

    Mirrors `set_display_name` semantics: nullable TEXT, ``None`` clears,
    empty/whitespace rejected. Path-level validation (existence,
    canonicalisation, containment)
    deliberately lives in S1's ``check_access`` Step 0, not here —
    this setter persists the operator-supplied string unchanged.
    """

    @pytest.mark.tier_b
    def test_sets_root_and_provenance(self, tooling, read_row):
        tooling.set_workspace_root(
            "external_1", "D:\\Lab\\workspace", actor="operator"
        )
        row = read_row("external_1")
        assert row["workspace_root"] == "D:\\Lab\\workspace"
        assert row["updated_by"] == "operator"

    @pytest.mark.tier_b
    def test_none_clears_workspace_root(self, tooling, read_row):
        tooling.set_workspace_root("external_1", "D:\\Lab", actor="op")
        tooling.set_workspace_root("external_1", None, actor="op")
        row = read_row("external_1")
        assert row["workspace_root"] is None

    @pytest.mark.tier_b
    @pytest.mark.parametrize("bad_root", ["", "\t"])
    def test_empty_or_whitespace_root_rejected(self, tooling, bad_root):
        with pytest.raises(ValueError, match="workspace_root must be"):
            tooling.set_workspace_root("external_1", bad_root, actor="op")

    @pytest.mark.tier_b
    def test_invalid_slot_rejected(self, tooling):
        with pytest.raises(ValueError, match="invalid client_id format"):
            tooling.set_workspace_root(
                "not_a_slot", "D:\\Lab", actor="op"
            )

    @pytest.mark.tier_b
    def test_post_migration_default_is_null(self, read_row):
        """Migration 003 is schema-only + create_client sets no workspace_root:
        every provisioned client starts at NULL. Pre-fill happens via
        ``bootstrap.pre_fill_workspace_root_bl051`` (operator CLI), not here.
        (the provisioned roster is internal_0 + external_1 + internal_2.)
        """
        for slot in ("internal_0", "external_1", "internal_2"):
            assert read_row(slot)["workspace_root"] is None, (
                f"{slot}.workspace_root expected NULL post-provision, "
                f"got {read_row(slot)['workspace_root']!r}"
            )

    @pytest.mark.tier_b
    def test_persists_arbitrary_string_unchanged(self, tooling, read_row):
        """No path validation here — path semantics live in S1's
        ``check_access`` Step 0; this setter persists any non-empty string
        verbatim, boundary check happens at access time, not write time.
        """
        # Mix of formats the setter must accept verbatim.
        cases = [
            "D:\\Lab\\workspace",
            "/home/user/project",
            "\\\\server\\share\\path",
            "relative/path",
            "/does/not/exist/anywhere",
        ]
        for value in cases:
            tooling.set_workspace_root("external_1", value, actor="op")
            assert read_row("external_1")["workspace_root"] == value

    @pytest.mark.tier_b
    def test_idempotent_same_value(self, tooling, read_row):
        """Setting the same value twice succeeds (rowcount==1 both times).

        SQLite ``rowcount`` reflects matched rows, not changed rows, so
        the zero-rowcount guard in ``_execute_update`` does not fire on
        no-op writes. Provenance still updates on each call.
        """
        tooling.set_workspace_root(
            "external_1", "D:\\Lab", actor="op1"
        )
        tooling.set_workspace_root(
            "external_1", "D:\\Lab", actor="op2"
        )
        row = read_row("external_1")
        assert row["workspace_root"] == "D:\\Lab"
        assert row["updated_by"] == "op2"

    def test_per_client_independence(self, tooling, read_row):
        """Setting one client's root must not affect another's."""
        tooling.set_workspace_root(
            "external_1", "D:\\Lab\\external_1_root", actor="op"
        )
        tooling.set_workspace_root(
            "internal_2", "D:\\Lab\\internal_2_root", actor="op"
        )
        assert (
            read_row("external_1")["workspace_root"]
            == "D:\\Lab\\external_1_root"
        )
        assert (
            read_row("internal_2")["workspace_root"]
            == "D:\\Lab\\internal_2_root"
        )
        # Other provisioned slots remain at NULL (roster is
        # internal_0 + external_1 + internal_2).
        for slot in ("internal_0",):
            assert read_row(slot)["workspace_root"] is None


# ==========================================================================
# TestSetLimits
# ==========================================================================


@pytest.mark.tier_b
class TestSetLimits:

    def test_happy_path_both(self, tooling, read_row):
        tooling.set_limits(
            "external_1",
            max_lines=500,
            max_bytes=100_000,
            actor="operator",
        )
        row = read_row("external_1")
        assert row["max_lines"] == 500
        assert row["max_bytes"] == 100_000
        assert row["updated_by"] == "operator"

    def test_happy_path_partial(self, tooling, read_row):
        tooling.set_limits("external_1", max_lines=42, actor="op")
        row = read_row("external_1")
        assert row["max_lines"] == 42
        # max_bytes must stay at seed default (0)
        assert row["max_bytes"] == 0

    def test_all_none_rejected(self, tooling):
        with pytest.raises(ValueError, match="at least one of"):
            tooling.set_limits("external_1", actor="op")

    @pytest.mark.parametrize("limit", ["max_lines", "max_bytes"])
    def test_negative_limit_rejected(self, tooling, limit):
        with pytest.raises(ValueError, match=f"{limit} must be >= 0"):
            tooling.set_limits("external_1", **{limit: -1}, actor="op")

    def test_zero_values_accepted(self, tooling, read_row):
        tooling.set_limits(
            "external_1", max_lines=0, max_bytes=0, actor="op"
        )
        row = read_row("external_1")
        assert row["max_lines"] == 0
        assert row["max_bytes"] == 0

    def test_invalid_slot_rejected(self, tooling):
        with pytest.raises(ValueError, match="invalid client_id format"):
            tooling.set_limits("not_a_slot", max_lines=10, actor="op")


# ==========================================================================
# TestSetAuthzFlag
# ==========================================================================


class TestSetAuthzFlag:

    @pytest.mark.parametrize("slot,flag,value", [
        ("internal_0", "governance_authorized", False),
        ("internal_0", "registry_authorized", False),
        ("internal_2", "governance_authorized", True),
        ("external_1", "governance_authorized", True),
    ])
    def test_bootstrap_authority_is_protected(self, tooling, read_row, slot, flag, value):
        before = dict(read_row(slot))
        with pytest.raises(TopologyError, match="bootstrap-protected"):
            tooling.set_authz_flag(slot, flag, value, actor="operator")
        assert dict(read_row(slot)) == before

    @pytest.mark.tier_b
    @pytest.mark.parametrize("flag", sorted(_AUTHZ_FLAGS))
    def test_each_flag_can_be_set_true(self, tooling, read_row, flag):
        slot = "internal_0" if flag == "governance_authorized" else "external_1"
        tooling.set_authz_flag(slot, flag, True, actor="operator")
        row = read_row(slot)
        assert row[flag] == 1
        assert row["updated_by"] == "operator"

    @pytest.mark.tier_b
    @pytest.mark.parametrize("flag", sorted(_AUTHZ_FLAGS - {"governance_authorized"}))
    def test_each_flag_can_be_set_false(self, tooling, read_row, flag):
        # Start with 1 to prove toggle
        tooling.set_authz_flag("external_1", flag, True, actor="op")
        tooling.set_authz_flag("external_1", flag, False, actor="op")
        assert read_row("external_1")[flag] == 0

    @pytest.mark.parametrize(
        "bad_flag",
        [
            "client_type",               # real column, not in whitelist
            "",
            "ollama_authorized; DROP TABLE clients",  # injection attempt
        ],
    )
    def test_unknown_flag_rejected(self, tooling, bad_flag):
        with pytest.raises(ValueError, match="unknown authz flag"):
            tooling.set_authz_flag("external_1", bad_flag, True, actor="op")

    @pytest.mark.tier_b
    def test_invalid_slot_rejected(self, tooling):
        with pytest.raises(ValueError, match="invalid client_id format"):
            tooling.set_authz_flag(
                "not_a_slot", "worker_authorized", True, actor="op"
            )


# ==========================================================================
# TestClearSlot
# ==========================================================================


class TestClearSlot:

    def test_resets_all_occupant_columns(self, tooling, read_row):
        tooling.set_display_name("external_1", "Claude", actor="op")
        tooling.set_grant("external_1", "file_access", "read", "auto", actor="op")
        tooling.set_grant("external_1", "tests", "run", "auto", actor="op")
        tooling.set_limits(
            "external_1",
            max_lines=500,
            max_bytes=100_000,
            actor="op",
        )
        tooling.set_workspace_root(
            "external_1", "D:\\Lab\\workspace", actor="op"
        )
        tooling.clear_slot("external_1", actor="clearer")
        row = read_row("external_1")
        # Occupant columns reset to seed defaults
        assert row["display_name"] is None
        # (b) cleared slot: the R3 default, written explicitly -- not {}
        assert row["grants"] == DEFAULT_TEXT
        assert row["max_lines"] == 0
        assert row["max_bytes"] == 0
        assert row["description"] is None
        assert row["workspace_root"] is None
        # Provenance
        assert row["updated_by"] == "clearer"

    def test_preserves_structural_columns(self, tooling, read_row):
        before = read_row("external_1")
        tooling.set_display_name("external_1", "Claude", actor="op")
        tooling.clear_slot("external_1", actor="op")
        after = read_row("external_1")
        # Structural columns unchanged
        assert after["client_type"] == before["client_type"]
        assert after["visible_in_ui"] == before["visible_in_ui"]
        assert after["client_kind"] == before["client_kind"]
        assert after["worker_authorized"] == before["worker_authorized"]
        assert after["governance_authorized"] == before["governance_authorized"]
        assert after["registry_authorized"] == before["registry_authorized"]

    def test_internal_0_rejected(self, tooling, read_row):
        with pytest.raises(ValueError, match="internal_0.*cannot be cleared"):
            tooling.clear_slot("internal_0", actor="op")
        # And verify internal_0 state is truly untouched
        row = read_row("internal_0")
        assert row["display_name"] == "Gepetto_UI"
        assert row["governance_authorized"] == 1
        assert row["registry_authorized"] == 1
        assert row["worker_authorized"] == 0

    @pytest.mark.tier_b
    def test_invalid_slot_rejected(self, tooling):
        with pytest.raises(ValueError, match="invalid client_id format"):
            tooling.clear_slot("not_a_slot", actor="op")

    def test_resets_workspace_root(self, tooling, read_row):
        """Regression guard: clear_slot resets workspace_root.

        ``workspace_root`` is occupant-boundary state, not structural.
        It must not survive a slot clear, otherwise a re-populated slot
        would silently inherit the previous occupant's filesystem root
        — a privilege-leak risk. NULL is the safe default; S1's
        ``check_access`` Step 0 rejects access for slots without a
        boundary, so a cleared slot is correctly inaccessible until
        re-configured.
        """
        tooling.set_workspace_root(
            "external_1", "D:\\Lab\\workspace", actor="op"
        )
        tooling.set_display_name("external_1", "Claude", actor="op")
        tooling.clear_slot("external_1", actor="clearer")
        row = read_row("external_1")
        # Sanity check: occupant columns were reset.
        assert row["display_name"] is None
        # The invariant: workspace_root cleared to NULL.
        assert row["workspace_root"] is None

    def test_clear_then_repopulate_does_not_inherit_old_root(
        self, tooling, read_row
    ):
        """re-populated slot must not inherit prior root.

        Sequence: occupant A sets root → slot cleared → occupant B
        re-populates display_name only. ``workspace_root`` MUST be
        NULL after the clear; occupant B's slot is correctly
        inaccessible until ``set_workspace_root`` is called explicitly.
        """
        tooling.set_workspace_root(
            "external_1", "D:\\Lab\\occupant_A_root", actor="op"
        )
        tooling.set_display_name("external_1", "Occupant_A", actor="op")
        tooling.clear_slot("external_1", actor="op")
        tooling.set_display_name("external_1", "Occupant_B", actor="op")
        row = read_row("external_1")
        # Occupant B's slot has no inherited boundary.
        assert row["display_name"] == "Occupant_B"
        assert row["workspace_root"] is None


# ==========================================================================
# TestActorValidation
# ==========================================================================


@pytest.mark.tier_b
class TestActorValidation:
    """``actor`` must be non-empty/non-whitespace across every setter."""

    _SETTERS = [
        pytest.param(
            lambda t, a: t.set_display_name("external_1", "X", actor=a),
            id="set_display_name",
        ),
        pytest.param(
            lambda t, a: t.set_grant(
                "external_1", "file_access", "read", "auto", actor=a
            ),
            id="set_grant",
        ),
        pytest.param(
            lambda t, a: t.revoke_grant(
                "external_1", "file_access", "read", actor=a
            ),
            id="revoke_grant",
        ),
        pytest.param(
            lambda t, a: t.set_limits("external_1", max_lines=100, actor=a),
            id="set_limits",
        ),
        pytest.param(
            lambda t, a: t.set_authz_flag(
                "external_1", "worker_authorized", True, actor=a
            ),
            id="set_authz_flag",
        ),
        pytest.param(
            lambda t, a: t.set_workspace_root(
                "external_1", "D:\\Lab", actor=a
            ),
            id="set_workspace_root",
        ),
        pytest.param(
            lambda t, a: t.clear_slot("external_1", actor=a),
            id="clear_slot",
        ),
    ]

    @pytest.mark.parametrize("invoke", _SETTERS)
    def test_every_setter_rejects_an_empty_actor(self, tooling, invoke):
        with pytest.raises(ValueError, match="actor must be"):
            invoke(tooling, "")

    @pytest.mark.parametrize("bad_actor", [" ", "   ", "\t", "\n"])
    def test_whitespace_actor_rejected(self, tooling, bad_actor):
        with pytest.raises(ValueError, match="actor must be"):
            tooling.set_display_name("external_1", "X", actor=bad_actor)


# ==========================================================================
# TestProvenance
# ==========================================================================


@pytest.mark.tier_b
class TestProvenance:
    """``updated_at`` and ``updated_by`` are written on every successful setter."""

    def test_updated_at_is_valid_timestamp(self, tooling, read_row):
        tooling.set_display_name("external_1", "Claude", actor="op")
        row = read_row("external_1")
        # SQLite datetime('now') format: "YYYY-MM-DD HH:MM:SS"
        parsed = datetime.fromisoformat(row["updated_at"])
        assert parsed.year >= 2026

    def test_updated_by_reflects_most_recent_actor(self, tooling, read_row):
        tooling.set_display_name("external_1", "Claude", actor="alice")
        assert read_row("external_1")["updated_by"] == "alice"
        tooling.set_grant("external_1", "file_access", "read", "auto", actor="bob")
        assert read_row("external_1")["updated_by"] == "bob"
        tooling.clear_slot("external_1", actor="clearer")
        assert read_row("external_1")["updated_by"] == "clearer"


# ==========================================================================
# TestRowcountIdempotent
# ==========================================================================


@pytest.mark.tier_b
class TestRowcountIdempotent:
    """SQLite rowcount reflects *matched* rows, not *changed* rows.

    Setting a column to its current value must still return
    ``rowcount == 1`` and therefore must not trigger the
    zero-rowcount guard in ``_execute_update``.
    """

    def test_same_value_update_does_not_raise(self, tooling, read_row):
        # external_1 starts at the R3 default (read = session)
        tooling.set_grant("external_1", "file_access", "read", "session", actor="op1")
        # Second call with the same value — must succeed, provenance updates
        tooling.set_grant("external_1", "file_access", "read", "session", actor="op2")
        row = read_row("external_1")
        assert row["grants"] == DEFAULT_TEXT
        assert row["updated_by"] == "op2"

    def test_same_authz_flag_set_twice(self, tooling, read_row):
        tooling.set_authz_flag("external_1", "worker_authorized", True, actor="op1")
        # Same value again — rowcount guard must not fire
        tooling.set_authz_flag("external_1", "worker_authorized", True, actor="op2")
        row = read_row("external_1")
        assert row["worker_authorized"] == 1
        assert row["updated_by"] == "op2"


# ==========================================================================
# TestGovernanceToolingSnapshotHook
# ==========================================================================


class TestGovernanceToolingSnapshotHook:
    """Injection contract for the curation-snapshot hook: the policy setters
    fire the injected hook post-success (a no-op revoke does not); cosmetic (set_display_name)
    and clear_slot do not; a failing hook never blocks the governance write.
    """

    def test_policy_setters_fire_hook(self, seeded_db_path):
        events: list[str] = []
        t = GovernanceTooling(seeded_db_path, snapshot_hook=events.append)
        t.set_grant("external_1", "file_access", "write", "auto", actor="op")
        t.revoke_grant("external_1", "file_access", "read", actor="op")
        t.revoke_grant("external_1", "file_access", "read", actor="op")  # no-op
        t.set_limits("external_1", max_lines=100, actor="op")
        t.set_authz_flag("external_1", "worker_authorized", True, actor="op")
        t.set_workspace_root("external_1", "/tmp/ws", actor="op")
        assert events == [
            "set_grant",
            "revoke_grant",
            "set_limits",
            "set_authz_flag",
            "set_workspace_root",
        ]

    @pytest.mark.tier_b
    def test_display_name_and_clear_do_not_fire(self, seeded_db_path):
        events: list[str] = []
        t = GovernanceTooling(seeded_db_path, snapshot_hook=events.append)
        t.set_display_name("external_1", "Claude", actor="op")
        t.clear_slot("external_1", actor="op")
        assert events == []

    def test_hook_failure_does_not_block_write(self, seeded_db_path, read_row):
        def boom(operation: str) -> None:
            raise RuntimeError("snapshot blew up")

        t = GovernanceTooling(seeded_db_path, snapshot_hook=boom)
        t.set_grant("external_1", "file_access", "write", "auto", actor="op")
        # The write committed despite the failing hook (best-effort).
        assert _grants(read_row("external_1"))["file_access"]["write"] == "auto"

    @pytest.mark.tier_b
    def test_no_hook_is_a_clean_noop(self, seeded_db_path, read_row):
        GovernanceTooling(seeded_db_path).set_grant(
            "external_1", "file_access", "write", "auto", actor="op"
        )
        assert _grants(read_row("external_1"))["file_access"]["write"] == "auto"


# ==========================================================================
# TestCreateClient
# ==========================================================================


def _bindings_of(db_path, client_id):
    with closing(sqlite3.connect(db_path)) as conn:
        return {
            (r[0], r[1])
            for r in conn.execute(
                "SELECT binding_kind, binding_value FROM client_bindings "
                "WHERE client_id = ?",
                (client_id,),
            )
        }


class TestCreateClient:

    def test_create_internal_accept(self, tooling, read_row, seeded_db_path):
        tooling.create_client(
            "internal_4",
            ClientKind.INTERNAL,
            [BindingSpec(BindingKind.IP_ALLOWLIST, "127.0.0.1")],
            display_name="New Local",
            actor="op",
        )
        row = read_row("internal_4")
        assert row is not None
        assert row["client_kind"] == "internal"
        assert row["client_type"] == "internal"
        assert row["status"] == "active"
        assert row["display_name"] == "New Local"
        assert row["updated_by"] == "op"
        # (a) created slot: the R3 default, written explicitly -- not {}
        assert row["grants"] == DEFAULT_TEXT
        assert _bindings_of(seeded_db_path, "internal_4") == {
            ("ip_allowlist", "127.0.0.1")
        }

    @pytest.mark.tier_b
    def test_create_external_multi_binding(self, tooling, seeded_db_path):
        tooling.create_client(
            "external_4",
            ClientKind.EXTERNAL,
            [
                BindingSpec(BindingKind.PROCESS_ANCHOR, "anchor_a"),
                BindingSpec(BindingKind.PROCESS_ANCHOR, "anchor_b"),
            ],
            actor="op",
        )
        assert _bindings_of(seeded_db_path, "external_4") == {
            ("process_anchor", "anchor_a"),
            ("process_anchor", "anchor_b"),
        }

    def test_reject_no_bindings(self, tooling):
        with pytest.raises(TopologyError) as e:
            tooling.create_client("internal_4", ClientKind.INTERNAL, [], actor="op")
        assert e.value.failure is IdentityFailure.MISSING_BINDING

    def test_reject_kind_mismatch(self, tooling):
        with pytest.raises(TopologyError) as e:
            tooling.create_client(
                "internal_4",
                ClientKind.INTERNAL,
                [BindingSpec(BindingKind.PROCESS_ANCHOR, "a")],
                actor="op",
            )
        assert e.value.failure is IdentityFailure.KIND_MISMATCH

    @pytest.mark.tier_b
    def test_reject_bad_format(self, tooling):
        with pytest.raises(TopologyError) as e:
            tooling.create_client(
                "bad-id",
                ClientKind.INTERNAL,
                [BindingSpec(BindingKind.IP_ALLOWLIST, "127.0.0.1")],
                actor="op",
            )
        assert e.value.failure is IdentityFailure.INVALID_CLIENT_ID_FORMAT

    def test_reject_prefix_kind_mismatch(self, tooling):
        with pytest.raises(TopologyError) as e:
            tooling.create_client(
                "internal_4",
                ClientKind.EXTERNAL,
                [BindingSpec(BindingKind.PROCESS_ANCHOR, "a")],
                actor="op",
            )
        assert e.value.failure is IdentityFailure.INVALID_CLIENT_ID_FORMAT

    @pytest.mark.tier_b
    def test_reject_malformed_binding_value_is_own_error(self, tooling):
        # deliverable 4: malformed value -> its OWN error, NOT MISSING_BINDING.
        with pytest.raises(TopologyError, match="invalid binding_value") as e:
            tooling.create_client(
                "internal_4",
                ClientKind.INTERNAL,
                [BindingSpec(BindingKind.IP_ALLOWLIST, "not-an-ip")],
                actor="op",
            )
        assert e.value.failure is None

    def test_reject_host_bit_cidr(self, tooling):
        # strict=True: a CIDR with host bits set is malformed.
        with pytest.raises(TopologyError, match="invalid binding_value"):
            tooling.create_client(
                "internal_4",
                ClientKind.INTERNAL,
                [BindingSpec(BindingKind.IP_ALLOWLIST, "192.168.50.197/24")],
                actor="op",
            )

    def test_reject_duplicate(self, tooling):
        with pytest.raises(TopologyError, match="already exists") as e:
            tooling.create_client(
                "internal_2",
                ClientKind.INTERNAL,
                [BindingSpec(BindingKind.IP_ALLOWLIST, "127.0.0.1")],
                actor="op",
            )
        assert e.value.failure is None

    def test_rejected_create_writes_nothing(self, tooling, read_row, seeded_db_path):
        with pytest.raises(TopologyError):
            tooling.create_client("internal_4", ClientKind.INTERNAL, [], actor="op")
        assert read_row("internal_4") is None
        assert _bindings_of(seeded_db_path, "internal_4") == set()


# ==========================================================================
# TestDeactivateClient + existence gate + status filter
# ==========================================================================


class TestDeactivateClient:

    def test_deactivate_soft_deletes(self, tooling, read_row):
        tooling.deactivate_client("internal_2", actor="op")
        row = read_row("internal_2")
        assert row is not None  # row preserved
        assert row["status"] == "inactive"
        assert row["updated_by"] == "op"

    def test_internal_0_protected(self, tooling):
        with pytest.raises(TopologyError) as e:
            tooling.deactivate_client("internal_0", actor="op")
        assert e.value.failure is IdentityFailure.BOOTSTRAP_PROTECTED

    @pytest.mark.tier_b
    def test_unknown_client_valid_format(self, tooling):
        with pytest.raises(TopologyError) as e:
            tooling.deactivate_client("internal_9", actor="op")
        assert e.value.failure is IdentityFailure.UNKNOWN_CLIENT

    @pytest.mark.tier_b
    def test_bad_format(self, tooling):
        with pytest.raises(TopologyError) as e:
            tooling.deactivate_client("bad-id", actor="op")
        assert e.value.failure is IdentityFailure.INVALID_CLIENT_ID_FORMAT


class TestExistenceGate:
    """Setters now gate on format + DB existence (retired 7-slot whitelist)."""

    def test_valid_format_nonexistent_is_unknown_client(self, tooling):
        with pytest.raises(TopologyError) as e:
            tooling.set_display_name("internal_9", "X", actor="op")
        assert e.value.failure is IdentityFailure.UNKNOWN_CLIENT


@pytest.mark.tier_b
class TestStatusFilter:

    def test_list_clients_active_inactive_filter(self, tooling, seeded_db_path):
        tooling.deactivate_client("internal_2", actor="op")
        store = MKStore(seeded_db_path)
        active = {c.client_id for c in store.list_clients(status="active")}
        inactive = {c.client_id for c in store.list_clients(status="inactive")}
        assert "internal_2" in inactive
        assert "internal_2" not in active
        # provisioned roster = internal_0 + external_1 + internal_2;
        # deactivating internal_2 leaves 2 active, 1 inactive.
        assert active == {"internal_0", "external_1"}
        assert inactive == {"internal_2"}


# --- every write is admitted and schema-checked inside its own transaction -----------


class TestGuardedWrites:

    def test_a_foreign_marked_root_is_refused_before_any_write(self, tmp_path, monkeypatch):
        own = tmp_path / "own-state"
        own.mkdir()
        db = marked_governance(tmp_path / "rehearsal-state")
        run_as_production(tmp_path, monkeypatch, own)
        before = entries(tmp_path / "rehearsal-state")
        with pytest.raises(state_root.MarkedStateRefused):
            GovernanceTooling(db)
        assert entries(tmp_path / "rehearsal-state") == before

    def test_no_store_is_created_on_a_marked_root(self, tmp_path, monkeypatch):
        state = tmp_path / "own-state"
        mark_state_root(state)
        run_as_production(tmp_path, monkeypatch, state)
        before = entries(state)
        with pytest.raises(state_root.MarkedStoreMissing):
            GovernanceTooling(state / "governance" / "governance.db")
        assert entries(state) == before

    @pytest.mark.parametrize("write", [
        lambda t: t.set_visible("external_1", False, actor="op"),
        lambda t: t.set_grant("external_1", "file_access", "read", GrantMode.AUTO, actor="op"),
        lambda t: t.replace_active_client_bindings(
            "external_1", [BindingSpec(BindingKind.PROCESS_ANCHOR, "anchor_a")], actor="op"),
    ], ids=["single-update", "grants-rmw", "bindings-replace"])
    def test_each_write_checks_the_schema_inside_its_immediate_transaction(
        self, tooling, monkeypatch, write
    ):
        seen = []
        real = store_mod.require_governance_schema

        def recording(conn, db_path):
            seen.append(conn.in_transaction)
            return real(conn, db_path)

        monkeypatch.setattr(tooling_mod, "require_governance_schema", recording)
        write(tooling)
        assert seen and all(seen)

    def test_a_newer_schema_refuses_the_write_and_writes_nothing(self, tooling, seeded_db_path):
        set_schema_version(seeded_db_path, store_mod._expected() + 1)
        before = seeded_db_path.read_bytes()
        with pytest.raises(store_mod.GovernanceSchemaMismatch):
            tooling.set_visible("external_1", False, actor="op")
        assert seeded_db_path.read_bytes() == before
