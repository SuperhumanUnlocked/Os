# ---
# Header_Standard: "V1.4"
# Title: "GovernanceTooling.migrate_from_yaml Unit Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.MK.Governance.Tests"
# FilePath: "Gepetto/MK/governance/tests/test_yaml_migration.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Unit tests for GovernanceTooling.migrate_from_yaml (BL-046 Slice 1
#   A-6). Covers YAML/access.db validation (Q9), schema (Q12),
#   confirmation parser (Q3), display_name source (Option A + Q10),
#   access.db override precedence (Q4), idempotency guard (Q11),
#   internal_0 partial treatment (Q10), dry-run/real-run contract,
#   actor validation, and the result-dict shape.
# DocID: "bca6510a0d0000000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.MK.Governance.Tooling"
#   - "Gepetto.Persistence"
# DependsOn:
#   - "pip:pytest@8.3.3"
#   - "pip:pyyaml@6.0.1"
# ---

"""Unit tests for ``GovernanceTooling.migrate_from_yaml`` (BL-046 Slice 1 A-6).

Mirrors the fixture and class-grouping pattern of ``test_tooling.py`` (A-4)
and ``test_store.py`` (A-3) so all three files can be read side-by-side.

The design decisions exercised here are locked in the Slice 1 Progress
Tracker as Q1–Q13; each test class header names the Q-number(s) it covers.
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
import yaml as yaml_lib

from Gepetto.MK.governance.tooling import GovernanceTooling
from Gepetto.persistence.cli import DEFAULT_DB_REGISTRY, expected_version
from Gepetto.persistence.runner import MigrationRunner
from Gepetto.persistence.seed import apply_seeds

# tests/ -> governance/
_GOVERNANCE_DIR = Path(__file__).resolve().parent.parent
_GOVERNANCE_SPEC = DEFAULT_DB_REGISTRY["governance"]


# ==========================================================================
# Fixtures + helpers
# ==========================================================================


@pytest.fixture
def seeded_db_path(tmp_path):
    """Tmp-path governance.db with migration 001 + seed 001 applied."""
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
    """Return a helper that reads a client row as a dict, or None."""
    def _read(slot: str) -> dict | None:
        with closing(sqlite3.connect(seeded_db_path)) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT * FROM clients WHERE client_id = ?", (slot,)
            ).fetchone()
        return dict(row) if row is not None else None
    return _read


# --------------------------------------------------------------------------
# YAML builder
# --------------------------------------------------------------------------

# Realistic 4-client YAML matching the live clients.yaml shape after A-6
# (display_name present per client, max_lines/max_bytes=0, allow_full_file=true).
_VALID_YAML_CONTENT = {
    "clients": {
        "claude_desktop": {
            "type": "external",
            "display_name": "Claude",
            "description": "Claude via MCP (Anthropic)",
            "limits": {
                "max_lines": 0,
                "max_bytes": 0,
                "allow_full_file": True,
            },
            "confirmation": {"read": "auto", "write": "always"},
        },
        "chatgpt_desktop": {
            "type": "external",
            "display_name": "ChatGPT",
            "description": "ChatGPT via MCP (OpenAI)",
            "limits": {
                "max_lines": 0,
                "max_bytes": 0,
                "allow_full_file": True,
            },
            "confirmation": {"read": "auto", "write": "always"},
        },
        "spark_llm": {
            "type": "local_remote",
            "display_name": "Spark",
            "description": "Local LLMs on Spark via HTTP",
            "limits": {
                "max_lines": 0,
                "max_bytes": 0,
                "allow_full_file": True,
            },
            "confirmation": {"read": "auto", "write": "require"},
        },
        "gepetto_ui": {
            "type": "admin",
            "display_name": "Gepetto_UI",
            "description": "Gepetto Workbench UI (Admin)",
            "limits": {
                "max_lines": 0,
                "max_bytes": 0,
                "allow_full_file": True,
            },
            "confirmation": {"read": "auto", "write": "require"},
        },
    },
}


def _write_yaml(path: Path, data: dict) -> None:
    """Serialise a Python dict to a YAML file at ``path``."""
    path.write_text(yaml_lib.safe_dump(data), encoding="utf-8")


def _minimal_client(
    *,
    display_name="Claude",
    read="auto",
    write="always",
    extra=None,
    drop=(),
):
    """Build a minimal claude_desktop entry with optional field overrides.

    ``drop`` lists field names to omit (used to test required-field errors).
    ``extra`` merges additional top-level fields into the entry.
    """
    entry = {
        "type": "external",
        "display_name": display_name,
        "limits": {
            "max_lines": 0,
            "max_bytes": 0,
            "allow_full_file": True,
        },
        "confirmation": {"read": read, "write": write},
    }
    for k in drop:
        entry.pop(k, None)
    if extra:
        entry.update(extra)
    return entry


@pytest.fixture
def valid_yaml_path(tmp_path):
    """Full 4-client YAML fixture."""
    p = tmp_path / "clients.yaml"
    _write_yaml(p, _VALID_YAML_CONTENT)
    return p


# --------------------------------------------------------------------------
# access.db builder
# --------------------------------------------------------------------------


def _build_access_db(path: Path, rows=None) -> None:
    """Create an access.db with ``client_settings`` and optional seed rows.

    ``rows`` is an iterable of ``(client_id, read_auto_approve,
    write_auto_approve)`` tuples. None or empty means: create the table
    but insert no data.
    """
    with closing(sqlite3.connect(str(path))) as conn:
        conn.execute(
            "CREATE TABLE client_settings ("
            "  client_id TEXT PRIMARY KEY,"
            "  read_auto_approve INTEGER DEFAULT 0,"
            "  write_auto_approve INTEGER DEFAULT 0,"
            "  updated_at TEXT NOT NULL,"
            "  updated_by TEXT DEFAULT 'system'"
            ")"
        )
        if rows:
            conn.executemany(
                "INSERT INTO client_settings "
                "(client_id, read_auto_approve, write_auto_approve, "
                " updated_at, updated_by) "
                "VALUES (?, ?, ?, '2024-01-01T00:00:00', 'test')",
                rows,
            )
        conn.commit()


@pytest.fixture
def valid_access_db_path(tmp_path):
    """access.db with ``client_settings`` table present but no override rows."""
    p = tmp_path / "access.db"
    _build_access_db(p)
    return p


# ==========================================================================
# TestYamlPathValidation
# ==========================================================================


class TestYamlPathValidation:
    """``yaml_path`` existence is checked before anything else opens the file."""

    def test_missing_yaml_raises_filenotfound(self, tooling, tmp_path):
        missing = tmp_path / "nonexistent.yaml"
        with pytest.raises(FileNotFoundError, match="YAML file not found"):
            tooling.migrate_from_yaml(missing, actor="tester")

    def test_error_message_contains_path(self, tooling, tmp_path):
        missing = tmp_path / "nope.yaml"
        with pytest.raises(FileNotFoundError) as exc:
            tooling.migrate_from_yaml(missing, actor="tester")
        assert str(missing) in str(exc.value)


# ==========================================================================
# TestAccessDbValidation (Q9)
# ==========================================================================


class TestAccessDbValidation:
    """Q9: no silent fallback — access.db issues must abort the migration."""

    def test_missing_access_db_raises_filenotfound(
        self, tooling, valid_yaml_path, tmp_path
    ):
        missing = tmp_path / "no_access.db"
        with pytest.raises(FileNotFoundError, match="access.db not found"):
            tooling.migrate_from_yaml(
                valid_yaml_path, access_db=missing, actor="tester"
            )

    def test_missing_access_db_message_explains_risk(
        self, tooling, valid_yaml_path, tmp_path
    ):
        missing = tmp_path / "no_access.db"
        with pytest.raises(FileNotFoundError) as exc:
            tooling.migrate_from_yaml(
                valid_yaml_path, access_db=missing, actor="tester"
            )
        # Message should explain why we refuse (UI overrides would be lost).
        assert "UI-driven overrides" in str(exc.value)

    def test_access_db_without_client_settings_table_raises(
        self, tooling, valid_yaml_path, tmp_path
    ):
        # Sqlite file that exists but has a different table.
        access_db = tmp_path / "wrong_schema.db"
        with closing(sqlite3.connect(str(access_db))) as conn:
            conn.execute("CREATE TABLE sessions (id INTEGER PRIMARY KEY)")
            conn.commit()
        with pytest.raises(RuntimeError, match="client_settings"):
            tooling.migrate_from_yaml(
                valid_yaml_path, access_db=access_db, actor="tester"
            )

    def test_access_db_none_selects_yaml_only_path(
        self, tooling, valid_yaml_path, read_row
    ):
        """Library escape hatch — CLI never passes None."""
        result = tooling.migrate_from_yaml(
            valid_yaml_path, access_db=None, actor="tester"
        )
        assert result["dry_run"] is False
        assert result["access_db"] is None
        # Migration did happen; display_name was written.
        assert read_row("external_1")["display_name"] == "Claude"


# ==========================================================================
# TestYamlSchema (Q12)
# ==========================================================================


class TestYamlSchema:
    """YAML-level structural validation before any write."""

    def test_missing_clients_key_raises(
        self, tooling, tmp_path, valid_access_db_path
    ):
        bad = tmp_path / "no_clients.yaml"
        _write_yaml(bad, {"other_key": {}})
        with pytest.raises(ValueError, match="clients"):
            tooling.migrate_from_yaml(
                bad, access_db=valid_access_db_path, actor="tester"
            )

    def test_empty_yaml_raises(
        self, tooling, tmp_path, valid_access_db_path
    ):
        empty = tmp_path / "empty.yaml"
        empty.write_text("", encoding="utf-8")
        with pytest.raises(ValueError, match="clients"):
            tooling.migrate_from_yaml(
                empty, access_db=valid_access_db_path, actor="tester"
            )

    def test_clients_as_list_raises(
        self, tooling, tmp_path, valid_access_db_path
    ):
        bad = tmp_path / "list.yaml"
        _write_yaml(bad, {"clients": ["claude_desktop"]})
        with pytest.raises(ValueError, match="clients"):
            tooling.migrate_from_yaml(
                bad, access_db=valid_access_db_path, actor="tester"
            )

    def test_empty_clients_dict_produces_empty_plan(
        self, tooling, tmp_path, valid_access_db_path
    ):
        empty = tmp_path / "empty_clients.yaml"
        _write_yaml(empty, {"clients": {}})
        result = tooling.migrate_from_yaml(
            empty,
            access_db=valid_access_db_path,
            dry_run=True,
            actor="tester",
        )
        assert result["plan"] == {}

    def test_unknown_yaml_client_raises(
        self, tooling, tmp_path, valid_access_db_path
    ):
        bad = tmp_path / "unknown.yaml"
        _write_yaml(bad, {"clients": {
            "unknown_new_client": _minimal_client(),
        }})
        with pytest.raises(ValueError, match="Unknown YAML client"):
            tooling.migrate_from_yaml(
                bad, access_db=valid_access_db_path, actor="tester"
            )


# ==========================================================================
# TestConfirmationParser (Q3)
# ==========================================================================


class TestConfirmationParser:
    """Confirmation value validation: auto/always/require; anything else rejected."""

    def _yaml_with_claude(self, tmp_path, *, read, write):
        p = tmp_path / "c.yaml"
        _write_yaml(p, {"clients": {
            "claude_desktop": _minimal_client(read=read, write=write),
        }})
        return p

    @pytest.mark.parametrize("val,expected", [
        ("auto", 1),
        ("always", 0),
        ("require", 0),
    ])
    def test_read_confirmation_mapping(
        self, tooling, tmp_path, valid_access_db_path, read_row,
        val, expected,
    ):
        y = self._yaml_with_claude(tmp_path, read=val, write="always")
        tooling.migrate_from_yaml(
            y, access_db=valid_access_db_path, actor="tester"
        )
        assert read_row("external_1")["read_auto_approve"] == expected

    @pytest.mark.parametrize("val,expected", [
        ("auto", 1),
        ("always", 0),
        ("require", 0),
    ])
    def test_write_confirmation_mapping(
        self, tooling, tmp_path, valid_access_db_path, read_row,
        val, expected,
    ):
        y = self._yaml_with_claude(tmp_path, read="auto", write=val)
        tooling.migrate_from_yaml(
            y, access_db=valid_access_db_path, actor="tester"
        )
        assert read_row("external_1")["write_auto_approve"] == expected

    def test_unknown_read_confirmation_raises(
        self, tooling, tmp_path, valid_access_db_path
    ):
        y = self._yaml_with_claude(tmp_path, read="sometimes", write="auto")
        with pytest.raises(ValueError, match="confirmation.read"):
            tooling.migrate_from_yaml(
                y, access_db=valid_access_db_path, actor="tester"
            )

    def test_unknown_write_confirmation_raises(
        self, tooling, tmp_path, valid_access_db_path
    ):
        y = self._yaml_with_claude(tmp_path, read="auto", write="maybe")
        with pytest.raises(ValueError, match="confirmation.write"):
            tooling.migrate_from_yaml(
                y, access_db=valid_access_db_path, actor="tester"
            )


# ==========================================================================
# TestDisplayNameSource (Option A + Q10)
# ==========================================================================


class TestDisplayNameSource:
    """display_name from YAML; internal_0 exempt (seed wins)."""

    def test_display_name_from_yaml(
        self, tooling, valid_yaml_path, valid_access_db_path, read_row
    ):
        tooling.migrate_from_yaml(
            valid_yaml_path, access_db=valid_access_db_path, actor="tester"
        )
        assert read_row("external_1")["display_name"] == "Claude"
        assert read_row("external_2")["display_name"] == "ChatGPT"
        assert read_row("internal_2")["display_name"] == "Spark"

    def test_missing_display_name_for_migration_slot_raises(
        self, tooling, tmp_path, valid_access_db_path
    ):
        # claude_desktop without a display_name field
        bad = tmp_path / "no_name.yaml"
        _write_yaml(bad, {"clients": {
            "claude_desktop": _minimal_client(drop=("display_name",)),
        }})
        with pytest.raises(ValueError, match="display_name"):
            tooling.migrate_from_yaml(
                bad, access_db=valid_access_db_path, actor="tester"
            )

    def test_empty_display_name_raises(
        self, tooling, tmp_path, valid_access_db_path
    ):
        bad = tmp_path / "empty_name.yaml"
        _write_yaml(bad, {"clients": {
            "claude_desktop": _minimal_client(display_name=""),
        }})
        with pytest.raises(ValueError, match="display_name"):
            tooling.migrate_from_yaml(
                bad, access_db=valid_access_db_path, actor="tester"
            )

    def test_whitespace_display_name_raises(
        self, tooling, tmp_path, valid_access_db_path
    ):
        bad = tmp_path / "ws_name.yaml"
        _write_yaml(bad, {"clients": {
            "claude_desktop": _minimal_client(display_name="   "),
        }})
        with pytest.raises(ValueError, match="display_name"):
            tooling.migrate_from_yaml(
                bad, access_db=valid_access_db_path, actor="tester"
            )

    def test_non_string_display_name_raises(
        self, tooling, tmp_path, valid_access_db_path
    ):
        bad = tmp_path / "int_name.yaml"
        _write_yaml(bad, {"clients": {
            "claude_desktop": _minimal_client(display_name=42),
        }})
        with pytest.raises(ValueError, match="display_name"):
            tooling.migrate_from_yaml(
                bad, access_db=valid_access_db_path, actor="tester"
            )

    def test_internal_0_yaml_display_name_silently_ignored(
        self, tooling, tmp_path, valid_access_db_path, read_row
    ):
        """Q10: gepetto_ui.display_name in YAML must NOT overwrite seed."""
        p = tmp_path / "override.yaml"
        _write_yaml(p, {"clients": {
            "gepetto_ui": {
                "type": "admin",
                "display_name": "Something_Else",  # would-be override
                "limits": {
                    "max_lines": 0, "max_bytes": 0, "allow_full_file": True,
                },
                "confirmation": {"read": "auto", "write": "require"},
            },
        }})
        tooling.migrate_from_yaml(
            p, access_db=valid_access_db_path, actor="tester"
        )
        assert read_row("internal_0")["display_name"] == "Gepetto_UI"

    def test_internal_0_missing_display_name_does_not_raise(
        self, tooling, tmp_path, valid_access_db_path
    ):
        """Q10: internal_0 is excluded from the display_name required check."""
        p = tmp_path / "no_name_ui.yaml"
        _write_yaml(p, {"clients": {
            "gepetto_ui": {
                "type": "admin",
                # no display_name field
                "limits": {
                    "max_lines": 0, "max_bytes": 0, "allow_full_file": True,
                },
                "confirmation": {"read": "auto", "write": "require"},
            },
        }})
        # Must not raise.
        tooling.migrate_from_yaml(
            p, access_db=valid_access_db_path, actor="tester"
        )


# ==========================================================================
# TestPolicyRoleSource (A-8 / Concept v0.6.0 §3.7)
# ==========================================================================


class TestPolicyRoleSource:
    """YAML `type` field migrates to `policy_role` for the 3 populated slots.

    internal_0 is exempt (Migration 002's seed of 'admin' wins), same
    principle as display_name (Q10). Missing or invalid type raises.
    """

    def test_policy_role_from_yaml(
        self, tooling, valid_yaml_path, valid_access_db_path, read_row
    ):
        tooling.migrate_from_yaml(
            valid_yaml_path, access_db=valid_access_db_path, actor="tester"
        )
        assert read_row("external_1")["policy_role"] == "external"
        assert read_row("external_2")["policy_role"] == "external"
        assert read_row("internal_2")["policy_role"] == "local_remote"

    def test_internal_0_policy_role_remains_admin(
        self, tooling, valid_yaml_path, valid_access_db_path, read_row
    ):
        """internal_0.policy_role was seeded by Migration 002 to 'admin';
        YAML type=admin is the same value, but even if it differed the
        seed would win (same rule as display_name — Q10)."""
        assert read_row("internal_0")["policy_role"] == "admin"
        tooling.migrate_from_yaml(
            valid_yaml_path, access_db=valid_access_db_path, actor="tester"
        )
        assert read_row("internal_0")["policy_role"] == "admin"

    def test_internal_0_yaml_type_silently_ignored(
        self, tooling, tmp_path, valid_access_db_path, read_row
    ):
        """YAML `type` for gepetto_ui is ignored — seed/Migration 002 wins."""
        p = tmp_path / "override.yaml"
        _write_yaml(p, {"clients": {
            "gepetto_ui": {
                "type": "local_remote",  # would-be override
                "display_name": "Gepetto_UI",
                "limits": {"max_lines": 0, "max_bytes": 0, "allow_full_file": True},
                "confirmation": {"read": "auto", "write": "require"},
            },
        }})
        tooling.migrate_from_yaml(
            p, access_db=valid_access_db_path, actor="tester"
        )
        # Seed value 'admin' survived.
        assert read_row("internal_0")["policy_role"] == "admin"

    def test_missing_type_for_migration_slot_raises(
        self, tooling, tmp_path, valid_access_db_path
    ):
        bad = tmp_path / "no_type.yaml"
        _write_yaml(bad, {"clients": {
            "claude_desktop": _minimal_client(drop=("type",)),
        }})
        with pytest.raises(ValueError, match="type"):
            tooling.migrate_from_yaml(
                bad, access_db=valid_access_db_path, actor="tester"
            )

    @pytest.mark.parametrize(
        "bad_type",
        [
            "cloud",            # not in enum
            "EXTERNAL",         # case-sensitive
            "",                 # empty
            42,                 # wrong type
            None,               # None is treated as missing → ValueError
        ],
    )
    def test_invalid_type_raises(
        self, tooling, tmp_path, valid_access_db_path, bad_type
    ):
        bad = tmp_path / "bad_type.yaml"
        entry = _minimal_client()
        entry["type"] = bad_type
        _write_yaml(bad, {"clients": {"claude_desktop": entry}})
        with pytest.raises(ValueError):
            tooling.migrate_from_yaml(
                bad, access_db=valid_access_db_path, actor="tester"
            )

    def test_dry_run_plan_includes_policy_role(
        self, tooling, valid_yaml_path, valid_access_db_path
    ):
        r = tooling.migrate_from_yaml(
            valid_yaml_path,
            access_db=valid_access_db_path,
            dry_run=True,
            actor="tester",
        )
        assert r["plan"]["external_1"]["policy_role"] == "external"
        assert r["plan"]["external_2"]["policy_role"] == "external"
        assert r["plan"]["internal_2"]["policy_role"] == "local_remote"

    def test_dry_run_internal_0_has_no_policy_role_in_plan(
        self, tooling, valid_yaml_path, valid_access_db_path
    ):
        """internal_0 is excluded from policy_role migration (seed wins)."""
        r = tooling.migrate_from_yaml(
            valid_yaml_path,
            access_db=valid_access_db_path,
            dry_run=True,
            actor="tester",
        )
        assert "policy_role" not in r["plan"]["internal_0"]


# ==========================================================================
# TestAccessDbOverrides (Q4)
# ==========================================================================


class TestAccessDbOverrides:
    """access.db.client_settings overrides YAML for read/write flags."""

    def test_db_overrides_yaml_read_and_write(
        self, tooling, valid_yaml_path, tmp_path, read_row
    ):
        # YAML says claude: read=auto (→1), write=always (→0).
        # DB says: read=0, write=1. DB must win.
        access_db = tmp_path / "override.db"
        _build_access_db(access_db, rows=[("claude_desktop", 0, 1)])
        tooling.migrate_from_yaml(
            valid_yaml_path, access_db=access_db, actor="tester"
        )
        row = read_row("external_1")
        assert row["read_auto_approve"] == 0
        assert row["write_auto_approve"] == 1

    def test_db_partial_affects_only_listed_slots(
        self, tooling, valid_yaml_path, tmp_path, read_row
    ):
        access_db = tmp_path / "partial.db"
        _build_access_db(access_db, rows=[("claude_desktop", 0, 1)])
        tooling.migrate_from_yaml(
            valid_yaml_path, access_db=access_db, actor="tester"
        )
        # claude overridden
        assert read_row("external_1")["read_auto_approve"] == 0
        # chatgpt: YAML-derived (read=auto → 1)
        assert read_row("external_2")["read_auto_approve"] == 1
        assert read_row("external_2")["write_auto_approve"] == 0

    def test_stale_legacy_rows_silently_skipped(
        self, tooling, valid_yaml_path, tmp_path, read_row
    ):
        # Client IDs in access.db that have no YAML counterpart are ignored.
        access_db = tmp_path / "stale.db"
        _build_access_db(access_db, rows=[
            ("old_legacy_client", 1, 1),
            ("claude_desktop", 1, 1),
        ])
        # Must not raise.
        tooling.migrate_from_yaml(
            valid_yaml_path, access_db=access_db, actor="tester"
        )
        # claude_desktop override applied.
        assert read_row("external_1")["read_auto_approve"] == 1
        assert read_row("external_1")["write_auto_approve"] == 1

    def test_empty_client_settings_uses_yaml_values(
        self, tooling, valid_yaml_path, valid_access_db_path, read_row
    ):
        # Empty table → no overrides → YAML values win.
        tooling.migrate_from_yaml(
            valid_yaml_path,
            access_db=valid_access_db_path,
            actor="tester",
        )
        # external_2 YAML: read=auto → 1
        assert read_row("external_2")["read_auto_approve"] == 1
        # external_2 YAML: write=always → 0
        assert read_row("external_2")["write_auto_approve"] == 0


# ==========================================================================
# TestIdempotencyGuard (Q11)
# ==========================================================================


class TestIdempotencyGuard:
    """Occupied-slot guard on external_1/2 + internal_2; internal_0 exempt."""

    def test_fresh_seed_passes_guard(
        self, tooling, valid_yaml_path, valid_access_db_path
    ):
        result = tooling.migrate_from_yaml(
            valid_yaml_path,
            access_db=valid_access_db_path,
            actor="tester",
        )
        assert "applied" in result

    def test_second_run_refused(
        self, tooling, valid_yaml_path, valid_access_db_path
    ):
        tooling.migrate_from_yaml(
            valid_yaml_path,
            access_db=valid_access_db_path,
            actor="tester",
        )
        with pytest.raises(RuntimeError, match="guarded slots already populated"):
            tooling.migrate_from_yaml(
                valid_yaml_path,
                access_db=valid_access_db_path,
                actor="tester",
            )

    def test_guard_lists_occupied_slots(
        self, tooling, valid_yaml_path, valid_access_db_path
    ):
        tooling.migrate_from_yaml(
            valid_yaml_path,
            access_db=valid_access_db_path,
            actor="tester",
        )
        with pytest.raises(RuntimeError) as exc:
            tooling.migrate_from_yaml(
                valid_yaml_path,
                access_db=valid_access_db_path,
                actor="tester",
            )
        msg = str(exc.value)
        assert "external_1" in msg
        assert "external_2" in msg
        assert "internal_2" in msg

    def test_guard_message_hints_clear_command(
        self, tooling, valid_yaml_path, valid_access_db_path
    ):
        tooling.migrate_from_yaml(
            valid_yaml_path,
            access_db=valid_access_db_path,
            actor="tester",
        )
        with pytest.raises(RuntimeError) as exc:
            tooling.migrate_from_yaml(
                valid_yaml_path,
                access_db=valid_access_db_path,
                actor="tester",
            )
        assert "client clear" in str(exc.value)

    def test_internal_0_seed_does_not_trigger_guard(
        self, tooling, valid_yaml_path, valid_access_db_path, read_row
    ):
        # Seed has internal_0.display_name = "Gepetto_UI" already.
        # That must NOT be interpreted as "migration was already run".
        assert read_row("internal_0")["display_name"] == "Gepetto_UI"
        result = tooling.migrate_from_yaml(
            valid_yaml_path,
            access_db=valid_access_db_path,
            actor="tester",
        )
        assert "applied" in result

    def test_single_occupied_slot_triggers_guard(
        self, tooling, valid_yaml_path, valid_access_db_path
    ):
        # Populate external_1 manually; external_2 and internal_2 stay NULL.
        tooling.set_display_name("external_1", "Claude", actor="manual")
        with pytest.raises(RuntimeError, match="external_1"):
            tooling.migrate_from_yaml(
                valid_yaml_path,
                access_db=valid_access_db_path,
                actor="tester",
            )

    def test_clear_slot_allows_rerun(
        self, tooling, valid_yaml_path, valid_access_db_path, read_row
    ):
        tooling.migrate_from_yaml(
            valid_yaml_path,
            access_db=valid_access_db_path,
            actor="tester",
        )
        tooling.clear_slot("external_1", actor="operator")
        tooling.clear_slot("external_2", actor="operator")
        tooling.clear_slot("internal_2", actor="operator")
        # Now re-run is allowed and re-populates.
        tooling.migrate_from_yaml(
            valid_yaml_path,
            access_db=valid_access_db_path,
            actor="tester",
        )
        assert read_row("external_1")["display_name"] == "Claude"

    def test_dry_run_also_triggers_guard(
        self, tooling, valid_yaml_path, valid_access_db_path
    ):
        # After first real run, even a dry_run must refuse.
        tooling.migrate_from_yaml(
            valid_yaml_path,
            access_db=valid_access_db_path,
            actor="tester",
        )
        with pytest.raises(RuntimeError, match="guarded slots already populated"):
            tooling.migrate_from_yaml(
                valid_yaml_path,
                access_db=valid_access_db_path,
                dry_run=True,
                actor="tester",
            )


# ==========================================================================
# TestInternal0PartialTreatment (Q10 live)
# ==========================================================================


class TestInternal0PartialTreatment:
    """internal_0: display_name untouched; other fields migrated normally."""

    def test_display_name_unchanged(
        self, tooling, valid_yaml_path, valid_access_db_path, read_row
    ):
        assert read_row("internal_0")["display_name"] == "Gepetto_UI"
        tooling.migrate_from_yaml(
            valid_yaml_path,
            access_db=valid_access_db_path,
            actor="tester",
        )
        assert read_row("internal_0")["display_name"] == "Gepetto_UI"

    def test_description_migrated(
        self, tooling, valid_yaml_path, valid_access_db_path, read_row
    ):
        assert read_row("internal_0")["description"] is None
        tooling.migrate_from_yaml(
            valid_yaml_path,
            access_db=valid_access_db_path,
            actor="tester",
        )
        assert (
            read_row("internal_0")["description"]
            == "Gepetto Workbench UI (Admin)"
        )

    def test_allow_full_file_migrated(
        self, tooling, valid_yaml_path, valid_access_db_path, read_row
    ):
        tooling.migrate_from_yaml(
            valid_yaml_path,
            access_db=valid_access_db_path,
            actor="tester",
        )
        assert read_row("internal_0")["allow_full_file"] == 1

    def test_approvals_migrated(
        self, tooling, valid_yaml_path, valid_access_db_path, read_row
    ):
        tooling.migrate_from_yaml(
            valid_yaml_path,
            access_db=valid_access_db_path,
            actor="tester",
        )
        row = read_row("internal_0")
        # YAML: read=auto → 1, write=require → 0
        assert row["read_auto_approve"] == 1
        assert row["write_auto_approve"] == 0

    def test_updated_by_recorded_for_internal_0(
        self, tooling, valid_yaml_path, valid_access_db_path, read_row
    ):
        tooling.migrate_from_yaml(
            valid_yaml_path,
            access_db=valid_access_db_path,
            actor="migration_actor",
        )
        assert read_row("internal_0")["updated_by"] == "migration_actor"


# ==========================================================================
# TestDryRun
# ==========================================================================


class TestDryRun:

    def test_dry_run_writes_nothing(
        self, tooling, valid_yaml_path, valid_access_db_path, read_row
    ):
        before_ext1 = read_row("external_1")
        before_ext2 = read_row("external_2")
        before_i0 = read_row("internal_0")
        before_i2 = read_row("internal_2")
        tooling.migrate_from_yaml(
            valid_yaml_path,
            access_db=valid_access_db_path,
            dry_run=True,
            actor="tester",
        )
        assert read_row("external_1") == before_ext1
        assert read_row("external_2") == before_ext2
        assert read_row("internal_0") == before_i0
        assert read_row("internal_2") == before_i2

    def test_dry_run_returns_plan_not_applied(
        self, tooling, valid_yaml_path, valid_access_db_path
    ):
        r = tooling.migrate_from_yaml(
            valid_yaml_path,
            access_db=valid_access_db_path,
            dry_run=True,
            actor="tester",
        )
        assert r["dry_run"] is True
        assert "plan" in r
        assert "applied" not in r

    def test_dry_run_plan_covers_four_slots(
        self, tooling, valid_yaml_path, valid_access_db_path
    ):
        r = tooling.migrate_from_yaml(
            valid_yaml_path,
            access_db=valid_access_db_path,
            dry_run=True,
            actor="tester",
        )
        assert set(r["plan"].keys()) == {
            "external_1", "external_2", "internal_0", "internal_2",
        }

    def test_dry_run_internal_0_has_no_display_name(
        self, tooling, valid_yaml_path, valid_access_db_path
    ):
        r = tooling.migrate_from_yaml(
            valid_yaml_path,
            access_db=valid_access_db_path,
            dry_run=True,
            actor="tester",
        )
        assert "display_name" not in r["plan"]["internal_0"]

    def test_dry_run_plan_matches_real_applied(
        self, tooling, valid_yaml_path, valid_access_db_path
    ):
        # Dry-run plan and real-run applied must be value-equal: the plan
        # IS what gets applied.
        plan_result = tooling.migrate_from_yaml(
            valid_yaml_path,
            access_db=valid_access_db_path,
            dry_run=True,
            actor="tester",
        )
        applied_result = tooling.migrate_from_yaml(
            valid_yaml_path,
            access_db=valid_access_db_path,
            actor="tester",
        )
        assert plan_result["plan"] == applied_result["applied"]


# ==========================================================================
# TestRealRun
# ==========================================================================


class TestRealRun:

    def test_writes_all_four_slots(
        self, tooling, valid_yaml_path, valid_access_db_path, read_row
    ):
        tooling.migrate_from_yaml(
            valid_yaml_path,
            access_db=valid_access_db_path,
            actor="tester",
        )
        assert read_row("external_1")["display_name"] == "Claude"
        assert read_row("external_2")["display_name"] == "ChatGPT"
        assert read_row("internal_2")["display_name"] == "Spark"
        # internal_0 display_name untouched (Q10)
        assert read_row("internal_0")["display_name"] == "Gepetto_UI"

    def test_reserved_slots_untouched(
        self, tooling, valid_yaml_path, valid_access_db_path, read_row
    ):
        # external_3, internal_1, internal_3 are not in YAML → unchanged.
        tooling.migrate_from_yaml(
            valid_yaml_path,
            access_db=valid_access_db_path,
            actor="tester",
        )
        assert read_row("external_3")["display_name"] is None
        assert read_row("internal_1")["display_name"] is None
        assert read_row("internal_3")["display_name"] is None

    def test_returns_applied_not_plan(
        self, tooling, valid_yaml_path, valid_access_db_path
    ):
        r = tooling.migrate_from_yaml(
            valid_yaml_path,
            access_db=valid_access_db_path,
            actor="tester",
        )
        assert r["dry_run"] is False
        assert "applied" in r
        assert "plan" not in r

    def test_applied_covers_four_slots(
        self, tooling, valid_yaml_path, valid_access_db_path
    ):
        r = tooling.migrate_from_yaml(
            valid_yaml_path,
            access_db=valid_access_db_path,
            actor="tester",
        )
        assert set(r["applied"].keys()) == {
            "external_1", "external_2", "internal_0", "internal_2",
        }

    def test_updated_by_recorded_for_all_slots(
        self, tooling, valid_yaml_path, valid_access_db_path, read_row
    ):
        tooling.migrate_from_yaml(
            valid_yaml_path,
            access_db=valid_access_db_path,
            actor="test_actor",
        )
        for slot in ("external_1", "external_2", "internal_0", "internal_2"):
            assert read_row(slot)["updated_by"] == "test_actor", slot

    def test_updated_at_stays_iso_ish(
        self, tooling, valid_yaml_path, valid_access_db_path, read_row
    ):
        tooling.migrate_from_yaml(
            valid_yaml_path,
            access_db=valid_access_db_path,
            actor="tester",
        )
        ts = read_row("external_1")["updated_at"]
        assert isinstance(ts, str)
        # sqlite's datetime('now') produces 'YYYY-MM-DD HH:MM:SS'
        assert len(ts) >= 10


# ==========================================================================
# TestActorValidation
# ==========================================================================


class TestActorValidation:

    def test_empty_actor_raises(
        self, tooling, valid_yaml_path, valid_access_db_path
    ):
        with pytest.raises(ValueError, match="actor"):
            tooling.migrate_from_yaml(
                valid_yaml_path,
                access_db=valid_access_db_path,
                actor="",
            )

    def test_whitespace_actor_raises(
        self, tooling, valid_yaml_path, valid_access_db_path
    ):
        with pytest.raises(ValueError, match="actor"):
            tooling.migrate_from_yaml(
                valid_yaml_path,
                access_db=valid_access_db_path,
                actor="   ",
            )

    def test_actor_checked_before_yaml_io(self, tooling, tmp_path):
        """Actor validation happens first — even a missing YAML does not hide it."""
        missing = tmp_path / "nope.yaml"
        with pytest.raises(ValueError, match="actor"):
            tooling.migrate_from_yaml(missing, actor="")


# ==========================================================================
# TestResultDict
# ==========================================================================


class TestResultDict:

    def test_dry_run_result_keys(
        self, tooling, valid_yaml_path, valid_access_db_path
    ):
        r = tooling.migrate_from_yaml(
            valid_yaml_path,
            access_db=valid_access_db_path,
            dry_run=True,
            actor="tester",
        )
        assert set(r.keys()) == {"dry_run", "yaml_path", "access_db", "plan"}

    def test_real_run_result_keys(
        self, tooling, valid_yaml_path, valid_access_db_path
    ):
        r = tooling.migrate_from_yaml(
            valid_yaml_path,
            access_db=valid_access_db_path,
            actor="tester",
        )
        assert set(r.keys()) == {"dry_run", "yaml_path", "access_db", "applied"}

    def test_paths_rendered_as_strings(
        self, tooling, valid_yaml_path, valid_access_db_path
    ):
        r = tooling.migrate_from_yaml(
            valid_yaml_path,
            access_db=valid_access_db_path,
            dry_run=True,
            actor="tester",
        )
        assert r["yaml_path"] == str(valid_yaml_path)
        assert r["access_db"] == str(valid_access_db_path)

    def test_access_db_none_renders_as_none(self, tooling, valid_yaml_path):
        r = tooling.migrate_from_yaml(
            valid_yaml_path,
            access_db=None,
            dry_run=True,
            actor="tester",
        )
        assert r["access_db"] is None
