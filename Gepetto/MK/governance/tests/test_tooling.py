# ---
# Header_Standard: "V1.4"
# Title: "GovernanceTooling Unit Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.MK.Governance.Tests"
# FilePath: "Gepetto/MK/governance/tests/test_tooling.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Unit tests for GovernanceTooling write API (BL-046 Slice 1 A-4).
#   Covers init, the six setters, actor validation, provenance
#   write-through, structural preservation in clear_slot, and SQLite
#   rowcount semantics for idempotent updates. migrate_from_yaml tests
#   live in test_yaml_migration.py (A-6).
# DocID: "bca6510a090000000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.MK.Governance.Tooling"
#   - "Gepetto.MK.Governance.Slots"
#   - "Gepetto.Persistence"
# DependsOn:
#   - "pip:pytest@8.3.3"
# ---

"""Unit tests for ``Gepetto.MK.governance.tooling.GovernanceTooling``.

BL-046 Slice 1 AP A-4. Mirrors the fixture and class-grouping pattern
of ``test_store.py`` (A-3) so the two files can be read side-by-side.
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

import pytest

from Gepetto.MK.governance.tooling import GovernanceTooling, _AUTHZ_FLAGS, POLICY_ROLES
from Gepetto.persistence.cli import DEFAULT_DB_REGISTRY, expected_version
from Gepetto.persistence.runner import MigrationRunner
from Gepetto.persistence.seed import apply_seeds

# tests/ -> governance/
_GOVERNANCE_DIR = Path(__file__).resolve().parent.parent
_GOVERNANCE_SPEC = DEFAULT_DB_REGISTRY["governance"]


# ==========================================================================
# Fixtures
# ==========================================================================


@pytest.fixture
def seeded_db_path(tmp_path):
    """Tmp-path DB with migration 001 + seed 001 applied."""
    db_path = tmp_path / "governance.db"
    MigrationRunner(db_path, _GOVERNANCE_DIR / "migrations").migrate_up()
    apply_seeds(
        db_path,
        seeds_dir=_GOVERNANCE_DIR / "seeds",
        expected_version=expected_version(_GOVERNANCE_SPEC),
        force=False,
        db_name="governance",
    )
    return db_path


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


# ==========================================================================
# TestGovernanceToolingInit
# ==========================================================================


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

    @pytest.mark.parametrize("bad_name", ["", " ", "   ", "\t", "\n"])
    def test_empty_or_whitespace_name_rejected(self, tooling, bad_name):
        with pytest.raises(ValueError, match="display_name must be"):
            tooling.set_display_name("external_1", bad_name, actor="op")

    def test_invalid_slot_rejected(self, tooling):
        with pytest.raises(ValueError, match="unknown slot"):
            tooling.set_display_name("not_a_slot", "X", actor="op")


# ==========================================================================
# TestSetApproval
# ==========================================================================


class TestSetApproval:

    @pytest.mark.parametrize(
        "kwargs,expected_read,expected_write",
        [
            ({"read": True}, 1, 0),                 # partial: read only
            ({"write": True}, 0, 1),                # partial: write only
            ({"read": True, "write": True}, 1, 1),  # both on
            ({"read": False, "write": False}, 0, 0),  # both off (idempotent vs. seed)
        ],
        ids=["read-only", "write-only", "both-on", "both-off"],
    )
    def test_happy_path(
        self, tooling, read_row, kwargs, expected_read, expected_write
    ):
        tooling.set_approval("external_1", actor="operator", **kwargs)
        row = read_row("external_1")
        assert row["read_auto_approve"] == expected_read
        assert row["write_auto_approve"] == expected_write
        assert row["updated_by"] == "operator"

    def test_all_none_rejected(self, tooling):
        with pytest.raises(ValueError, match="at least one of read/write"):
            tooling.set_approval("external_1", actor="op")

    def test_invalid_slot_rejected(self, tooling):
        with pytest.raises(ValueError, match="unknown slot"):
            tooling.set_approval("not_a_slot", read=True, actor="op")

    def test_partial_update_preserves_other_field(self, tooling, read_row):
        # Set both to 1 first
        tooling.set_approval("external_1", read=True, write=True, actor="op")
        # Now only toggle write off — read must stay at 1
        tooling.set_approval("external_1", write=False, actor="op")
        row = read_row("external_1")
        assert row["read_auto_approve"] == 1
        assert row["write_auto_approve"] == 0


# ==========================================================================
# TestSetActiveProfile
# ==========================================================================


class TestSetActiveProfile:

    def test_sets_and_clears_profile(self, tooling, read_row):
        tooling.set_active_profile("external_1", "prof_alpha", actor="op")
        assert read_row("external_1")["active_profile_id"] == "prof_alpha"
        tooling.set_active_profile("external_1", None, actor="op")
        assert read_row("external_1")["active_profile_id"] is None

    @pytest.mark.parametrize("bad_id", ["", " ", "   ", "\t"])
    def test_empty_or_whitespace_profile_id_rejected(self, tooling, bad_id):
        with pytest.raises(ValueError, match="profile_id must be"):
            tooling.set_active_profile("external_1", bad_id, actor="op")

    def test_invalid_slot_rejected(self, tooling):
        with pytest.raises(ValueError, match="unknown slot"):
            tooling.set_active_profile("not_a_slot", "p1", actor="op")

    def test_no_cross_db_validation(self, tooling, read_row):
        """Slice 1 deliberately does not validate profile_id against
        EC/registry.db. Arbitrary strings must persist unchanged.
        """
        tooling.set_active_profile(
            "external_1", "profile_that_does_not_exist_anywhere", actor="op"
        )
        assert (
            read_row("external_1")["active_profile_id"]
            == "profile_that_does_not_exist_anywhere"
        )


# ==========================================================================
# TestSetWorkspaceRoot (BL-051 AP-1)
# ==========================================================================


class TestSetWorkspaceRoot:
    """`set_workspace_root` — per-client filesystem boundary write API.

    BL-051 AP-1 (Concept v0.8.3 §2.2 + AP-1). Mirrors `set_display_name`
    semantics: nullable TEXT, ``None`` clears, empty/whitespace rejected.
    Path-level validation (existence, canonicalisation, containment)
    deliberately lives in AP-6's ``check_access`` Step 0, not here —
    this setter persists the operator-supplied string unchanged.
    """

    def test_sets_root_and_provenance(self, tooling, read_row):
        tooling.set_workspace_root(
            "external_1", "D:\\Lab\\workspace", actor="operator"
        )
        row = read_row("external_1")
        assert row["workspace_root"] == "D:\\Lab\\workspace"
        assert row["updated_by"] == "operator"

    def test_none_clears_workspace_root(self, tooling, read_row):
        tooling.set_workspace_root("external_1", "D:\\Lab", actor="op")
        tooling.set_workspace_root("external_1", None, actor="op")
        row = read_row("external_1")
        assert row["workspace_root"] is None

    @pytest.mark.parametrize("bad_root", ["", " ", "   ", "\t", "\n"])
    def test_empty_or_whitespace_root_rejected(self, tooling, bad_root):
        with pytest.raises(ValueError, match="workspace_root must be"):
            tooling.set_workspace_root("external_1", bad_root, actor="op")

    def test_invalid_slot_rejected(self, tooling):
        with pytest.raises(ValueError, match="unknown slot"):
            tooling.set_workspace_root(
                "not_a_slot", "D:\\Lab", actor="op"
            )

    def test_post_migration_default_is_null(self, read_row):
        """Migration 003 is schema-only: every slot starts at NULL.

        Pre-fill happens via ``bootstrap.pre_fill_workspace_root_bl051``
        (operator-invoked CLI subcommand), not as part of the migration.
        """
        for slot in (
            "external_1", "external_2", "external_3",
            "internal_0", "internal_1", "internal_2", "internal_3",
        ):
            assert read_row(slot)["workspace_root"] is None, (
                f"{slot}.workspace_root expected NULL post-migration, "
                f"got {read_row(slot)['workspace_root']!r}"
            )

    def test_persists_arbitrary_string_unchanged(self, tooling, read_row):
        """No path-level validation in this layer (Concept v0.8.3 §4 AP-1).

        Path semantics live in AP-6's ``check_access`` Step 0. The setter
        accepts any non-empty string — absolute paths, relative paths,
        Linux paths on Windows, non-existent paths, and even semantically
        nonsensical strings. The boundary check happens at access time,
        not at write time.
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
        # Other slots remain at NULL.
        for slot in ("external_2", "internal_0"):
            assert read_row(slot)["workspace_root"] is None


# ==========================================================================
# TestSetLimits
# ==========================================================================


class TestSetLimits:

    def test_happy_path_all_three(self, tooling, read_row):
        tooling.set_limits(
            "external_1",
            max_lines=500,
            max_bytes=100_000,
            allow_full_file=True,
            actor="operator",
        )
        row = read_row("external_1")
        assert row["max_lines"] == 500
        assert row["max_bytes"] == 100_000
        assert row["allow_full_file"] == 1
        assert row["updated_by"] == "operator"

    def test_happy_path_partial(self, tooling, read_row):
        tooling.set_limits("external_1", max_lines=42, actor="op")
        row = read_row("external_1")
        assert row["max_lines"] == 42
        # max_bytes and allow_full_file must stay at seed defaults (0 / 0)
        assert row["max_bytes"] == 0
        assert row["allow_full_file"] == 0

    def test_all_none_rejected(self, tooling):
        with pytest.raises(ValueError, match="at least one of"):
            tooling.set_limits("external_1", actor="op")

    @pytest.mark.parametrize("bad_lines", [-1, -100])
    def test_negative_max_lines_rejected(self, tooling, bad_lines):
        with pytest.raises(ValueError, match="max_lines must be >= 0"):
            tooling.set_limits("external_1", max_lines=bad_lines, actor="op")

    @pytest.mark.parametrize("bad_bytes", [-1, -100_000])
    def test_negative_max_bytes_rejected(self, tooling, bad_bytes):
        with pytest.raises(ValueError, match="max_bytes must be >= 0"):
            tooling.set_limits("external_1", max_bytes=bad_bytes, actor="op")

    def test_zero_values_accepted(self, tooling, read_row):
        tooling.set_limits(
            "external_1", max_lines=0, max_bytes=0, allow_full_file=False, actor="op"
        )
        row = read_row("external_1")
        assert row["max_lines"] == 0
        assert row["max_bytes"] == 0
        assert row["allow_full_file"] == 0

    def test_invalid_slot_rejected(self, tooling):
        with pytest.raises(ValueError, match="unknown slot"):
            tooling.set_limits("not_a_slot", max_lines=10, actor="op")


# ==========================================================================
# TestSetAuthzFlag
# ==========================================================================


class TestSetAuthzFlag:

    @pytest.mark.parametrize("flag", sorted(_AUTHZ_FLAGS))
    def test_each_flag_can_be_set_true(self, tooling, read_row, flag):
        tooling.set_authz_flag("external_1", flag, True, actor="operator")
        row = read_row("external_1")
        assert row[flag] == 1
        assert row["updated_by"] == "operator"

    @pytest.mark.parametrize("flag", sorted(_AUTHZ_FLAGS))
    def test_each_flag_can_be_set_false(self, tooling, read_row, flag):
        # Start with 1 to prove toggle
        tooling.set_authz_flag("external_1", flag, True, actor="op")
        tooling.set_authz_flag("external_1", flag, False, actor="op")
        assert read_row("external_1")[flag] == 0

    @pytest.mark.parametrize(
        "bad_flag",
        [
            "admin_god_mode",
            "client_type",               # real column, not in whitelist
            "display_name",              # real column, not in whitelist
            "",
            "ollama_authorized; DROP TABLE clients",  # injection attempt
        ],
    )
    def test_unknown_flag_rejected(self, tooling, bad_flag):
        with pytest.raises(ValueError, match="unknown authz flag"):
            tooling.set_authz_flag("external_1", bad_flag, True, actor="op")

    def test_invalid_slot_rejected(self, tooling):
        with pytest.raises(ValueError, match="unknown slot"):
            tooling.set_authz_flag(
                "not_a_slot", "worker_authorized", True, actor="op"
            )


# ==========================================================================
# TestClearSlot
# ==========================================================================


class TestClearSlot:

    def test_resets_all_occupant_columns(self, tooling, read_row):
        # Populate external_1 fully first
        tooling.set_display_name("external_1", "Claude", actor="op")
        tooling.set_approval(
            "external_1", read=True, write=True, actor="op"
        )
        tooling.set_limits(
            "external_1",
            max_lines=500,
            max_bytes=100_000,
            allow_full_file=True,
            actor="op",
        )
        tooling.set_active_profile("external_1", "prof_alpha", actor="op")
        tooling.set_workspace_root(
            "external_1", "D:\\Lab\\workspace", actor="op"
        )
        # Clear
        tooling.clear_slot("external_1", actor="clearer")
        row = read_row("external_1")
        # Occupant columns reset to seed defaults
        assert row["display_name"] is None
        assert row["active_profile_id"] is None
        assert row["read_auto_approve"] == 0
        assert row["write_auto_approve"] == 0
        assert row["max_lines"] == 0
        assert row["max_bytes"] == 0
        assert row["allow_full_file"] == 0
        assert row["description"] is None
        assert row["workspace_root"] is None
        # Provenance
        assert row["updated_by"] == "clearer"

    def test_preserves_structural_columns(self, tooling, read_row):
        # Capture structural state before doing anything
        before = read_row("external_1")
        # Populate, then clear
        tooling.set_display_name("external_1", "Claude", actor="op")
        tooling.clear_slot("external_1", actor="op")
        after = read_row("external_1")
        # Structural columns unchanged
        assert after["client_type"] == before["client_type"]
        assert after["visible_in_ui"] == before["visible_in_ui"]
        assert after["ollama_authorized"] == before["ollama_authorized"]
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
        assert row["worker_authorized"] == 1

    def test_invalid_slot_rejected(self, tooling):
        with pytest.raises(ValueError, match="unknown slot"):
            tooling.clear_slot("not_a_slot", actor="op")

    def test_preserves_policy_role(self, tooling, read_row):
        """policy_role is structural slot truth — clear_slot must NOT reset it.

        Per Concept v0.6.0 §3.9 and Charter v0.7.1 §3.3, policy_role belongs
        to the same structural-column category as client_type and the authz
        flags, not to occupant data. A cleared slot keeps its zone-policy
        classification; re-population via migrate-from-yaml then confirms
        (or overwrites via set_policy_role) rather than restores it.
        """
        # Set policy_role explicitly, then populate occupant data, then clear.
        tooling.set_policy_role("external_1", "external", actor="op")
        tooling.set_display_name("external_1", "Claude", actor="op")
        tooling.set_approval("external_1", read=True, write=True, actor="op")
        tooling.clear_slot("external_1", actor="clearer")
        row = read_row("external_1")
        # Occupant columns reset (sanity check that clear_slot ran).
        assert row["display_name"] is None
        assert row["read_auto_approve"] == 0
        # The invariant: policy_role survives clear.
        assert row["policy_role"] == "external"

    def test_resets_workspace_root(self, tooling, read_row):
        """BL-051 AP-1 regression guard: clear_slot resets workspace_root.

        ``workspace_root`` is occupant-boundary state, not structural.
        It must not survive a slot clear, otherwise a re-populated slot
        would silently inherit the previous occupant's filesystem root
        — a privilege-leak risk. NULL is the safe default; AP-6's
        ``check_access`` Step 0 rejects access for slots without a
        boundary, so a cleared slot is correctly inaccessible until
        re-configured.
        """
        # Set workspace_root explicitly, then populate other occupant data,
        # then clear.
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
        """BL-051 AP-1: re-populated slot must not inherit prior root.

        Sequence: occupant A sets root → slot cleared → occupant B
        re-populates display_name only. ``workspace_root`` MUST be
        NULL after the clear; occupant B's slot is correctly
        inaccessible until ``set_workspace_root`` is called explicitly.
        """
        # Occupant A.
        tooling.set_workspace_root(
            "external_1", "D:\\Lab\\occupant_A_root", actor="op"
        )
        tooling.set_display_name("external_1", "Occupant_A", actor="op")
        # Slot cleared.
        tooling.clear_slot("external_1", actor="op")
        # Occupant B re-populates only display_name.
        tooling.set_display_name("external_1", "Occupant_B", actor="op")
        row = read_row("external_1")
        # Occupant B's slot has no inherited boundary.
        assert row["display_name"] == "Occupant_B"
        assert row["workspace_root"] is None


# ==========================================================================
# TestSetPolicyRole
# ==========================================================================


class TestSetPolicyRole:
    """`set_policy_role` — sole API for writing policy_role post-seed."""

    @pytest.mark.parametrize("role", sorted(POLICY_ROLES))
    def test_each_valid_role_accepted(self, tooling, read_row, role):
        tooling.set_policy_role("external_1", role, actor="operator")
        row = read_row("external_1")
        assert row["policy_role"] == role
        assert row["updated_by"] == "operator"

    def test_none_clears_policy_role(self, tooling, read_row):
        """Explicit None clears the column to NULL."""
        tooling.set_policy_role("external_1", "external", actor="op")
        tooling.set_policy_role("external_1", None, actor="op")
        assert read_row("external_1")["policy_role"] is None

    def test_internal_0_seeded_admin_is_overwritable(self, tooling, read_row):
        """Unlike set_display_name / clear_slot, set_policy_role does NOT
        protect internal_0. Admin-level reconfiguration is a legitimate act."""
        assert read_row("internal_0")["policy_role"] == "admin"
        tooling.set_policy_role("internal_0", "local_remote", actor="op")
        assert read_row("internal_0")["policy_role"] == "local_remote"

    @pytest.mark.parametrize(
        "bad_role",
        [
            "EXTERNAL",               # case-sensitive
            "foo",                    # not in enum
            "external; DROP TABLE",   # injection attempt
            "",                       # empty
            "   ",                    # whitespace
            "\t",                     # tab
        ],
    )
    def test_invalid_role_rejected(self, tooling, bad_role):
        with pytest.raises(ValueError):
            tooling.set_policy_role("external_1", bad_role, actor="op")

    def test_non_string_role_rejected(self, tooling):
        with pytest.raises(ValueError):
            tooling.set_policy_role("external_1", 42, actor="op")  # type: ignore[arg-type]

    def test_invalid_slot_rejected(self, tooling):
        with pytest.raises(ValueError, match="unknown slot"):
            tooling.set_policy_role("not_a_slot", "external", actor="op")

    def test_empty_actor_rejected(self, tooling):
        with pytest.raises(ValueError, match="actor must be"):
            tooling.set_policy_role("external_1", "external", actor="")


# ==========================================================================
# TestActorValidation
# ==========================================================================


class TestActorValidation:
    """``actor`` must be non-empty/non-whitespace across every setter."""

    _SETTERS = [
        pytest.param(
            lambda t, a: t.set_display_name("external_1", "X", actor=a),
            id="set_display_name",
        ),
        pytest.param(
            lambda t, a: t.set_approval("external_1", read=True, actor=a),
            id="set_approval",
        ),
        pytest.param(
            lambda t, a: t.set_active_profile("external_1", "p1", actor=a),
            id="set_active_profile",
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
    @pytest.mark.parametrize("bad_actor", ["", " ", "   ", "\t", "\n"])
    def test_empty_or_whitespace_actor_rejected(self, tooling, invoke, bad_actor):
        with pytest.raises(ValueError, match="actor must be"):
            invoke(tooling, bad_actor)


# ==========================================================================
# TestProvenance
# ==========================================================================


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
        tooling.set_approval("external_1", read=True, actor="bob")
        assert read_row("external_1")["updated_by"] == "bob"
        tooling.clear_slot("external_1", actor="clearer")
        assert read_row("external_1")["updated_by"] == "clearer"


# ==========================================================================
# TestRowcountIdempotent
# ==========================================================================


class TestRowcountIdempotent:
    """SQLite rowcount reflects *matched* rows, not *changed* rows.

    Setting a column to its current value must still return
    ``rowcount == 1`` and therefore must not trigger the
    zero-rowcount guard in ``_execute_update``.
    """

    def test_same_value_update_does_not_raise(self, tooling, read_row):
        # external_1 starts with read_auto_approve = 0 per seed
        tooling.set_approval("external_1", read=False, actor="op1")
        # Second call with the same value — must succeed, provenance updates
        tooling.set_approval("external_1", read=False, actor="op2")
        row = read_row("external_1")
        assert row["read_auto_approve"] == 0
        assert row["updated_by"] == "op2"

    def test_same_authz_flag_set_twice(self, tooling, read_row):
        tooling.set_authz_flag("external_1", "worker_authorized", True, actor="op1")
        # Same value again — rowcount guard must not fire
        tooling.set_authz_flag("external_1", "worker_authorized", True, actor="op2")
        row = read_row("external_1")
        assert row["worker_authorized"] == 1
        assert row["updated_by"] == "op2"
