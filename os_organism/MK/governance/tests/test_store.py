from __future__ import annotations

import logging
import sqlite3
from contextlib import closing
from dataclasses import FrozenInstanceError, fields, is_dataclass
from pathlib import Path

import pytest

from os_organism.MK.governance import store as store_mod
from os_organism.MK.governance.models import DEFAULT_GRANTS, Client
from os_organism.MK.governance.store import MKStore
from os_organism.MK.governance.system_permissions import SYSTEM_PERMISSIONS
from os_organism.MK.governance.testing import make_test_governance_db
from os_organism.persistence import state_root
from os_organism.persistence.tests.test_state_root import (
    active_release,
    mark_state_root,
)

# the seed now creates ONLY the internal_0 bootstrap singleton. The
# former 7-slot roster is reconstructed via create_client on the apply-topology
# path, not from the seed.
_SEED_SLOTS = frozenset({"internal_0"})

@pytest.fixture
def seeded_db_path(tmp_path, governance_template):
    """Tmp-path DB with every migration (schema 7, BL-165 R2) + seed 001."""
    return governance_template(tmp_path)


@pytest.fixture
def mkstore(seeded_db_path):
    return MKStore(seeded_db_path)


@pytest.fixture(scope="module")
def read_store(tmp_path_factory, governance_template):
    """One store shared by the tests that only read."""
    return MKStore(governance_template(tmp_path_factory.mktemp("read")))


@pytest.mark.tier_b
class TestMKStoreInit:
    """Constructor behaviour — fail-fast on missing DB."""

    def test_raises_filenotfound_on_missing_db(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            MKStore(tmp_path / "does_not_exist.db")

    def test_accepts_seeded_db(self, seeded_db_path):
        store = MKStore(seeded_db_path)
        assert store.db_path == seeded_db_path

    def test_error_message_suggests_persistence_cli_bootstrap(self, tmp_path):
        """The error guides the operator to the recovery command."""
        with pytest.raises(FileNotFoundError, match="migrate up"):
            MKStore(tmp_path / "missing.db")


class TestGetClient:
    """``get_client`` — single-row lookup semantics."""

    @pytest.mark.tier_b
    def test_returns_client_for_valid_slot(self, read_store):
        client = read_store.get_client("internal_0")
        assert isinstance(client, Client)
        assert client.client_id == "internal_0"

    @pytest.mark.tier_b
    def test_returns_none_for_unknown_slot(self, read_store):
        assert read_store.get_client("external_99") is None

    @pytest.mark.tier_b
    def test_returns_none_for_legacy_client_id(self, read_store):
        """Legacy IDs replaced by Slice 1 return None (no DB row)."""
        for legacy in (
            "spark_llm", "claude_desktop", "chatgpt_desktop", "gepetto_ui",
        ):
            assert read_store.get_client(legacy) is None, (
                f"{legacy} should not be findable"
            )

    @pytest.mark.tier_b
    def test_returns_none_for_empty_string(self, read_store):
        assert read_store.get_client("") is None

    def test_sql_injection_attempt_returns_none(self, read_store):
        """Parameterised query — injection string is a literal lookup miss."""
        assert read_store.get_client("'; DROP TABLE clients; --") is None
        assert len(read_store.list_clients()) == 1

    @pytest.mark.tier_b
    def test_internal_0_carries_bootstrap_admin_identity(self, read_store):
        """Post-seed, internal_0 is the Gepetto_UI admin: gov+registry set,
        worker revoked (BL-079: admin interface, not a worker target)."""
        client = read_store.get_client("internal_0")
        assert client is not None
        assert client.display_name == "Gepetto_UI"
        assert client.client_type == "internal"
        assert client.visible_in_ui is False
        assert client.governance_authorized is True
        assert client.registry_authorized is True
        assert client.worker_authorized is False

    @pytest.mark.tier_b
    def test_workspace_root_is_null_post_seed(self, read_store):
        """Migration 003 is schema-only, no pre-fill. The seeded
        internal_0 row starts at NULL workspace_root; MKStore projects it as
        Python ``None`` (only internal_0 is seeded)."""
        client = read_store.get_client("internal_0")
        assert client is not None
        assert client.workspace_root is None

    @pytest.mark.tier_b
    def test_boolean_fields_are_python_bools(self, read_store):
        """SQLite INTEGER 0/1 is cast to Python bool for type fidelity."""
        client = read_store.get_client("internal_0")
        assert client is not None
        assert isinstance(client.governance_authorized, bool)
        assert isinstance(client.visible_in_ui, bool)
        # Identity checks — not just truthy
        assert client.governance_authorized is True
        assert client.visible_in_ui is False


@pytest.mark.tier_b
class TestListClients:
    """``list_clients`` — bulk read with optional visibility filter."""

    def test_returns_bootstrap_singleton(self, read_store):
        assert len(read_store.list_clients()) == 1

    def test_slot_ids_equal_seed_slots(self, read_store):
        clients = read_store.list_clients()
        assert {c.client_id for c in clients} == _SEED_SLOTS

    def test_ordered_by_client_id_ascending(self, read_store):
        ids = [c.client_id for c in read_store.list_clients()]
        assert ids == sorted(ids)

    def test_returns_list_not_generator(self, read_store):
        result = read_store.list_clients()
        assert isinstance(result, list)

    def test_visible_only_filters_correctly(self, read_store):
        """All returned clients have visible_in_ui=True."""
        visible = read_store.list_clients(visible_only=True)
        for c in visible:
            assert c.visible_in_ui is True

    def test_visible_only_matches_spec(self, read_store):
        """only internal_0 is seeded and it is hidden (visible_in_ui=0),
        so the visible-only view is empty until the roster is reconstructed."""
        visible = read_store.list_clients(visible_only=True)
        assert {c.client_id for c in visible} == set()

    def test_visible_only_false_returns_all(self, read_store):
        assert len(read_store.list_clients(visible_only=False)) == 1
        # Default kwarg = False
        assert len(read_store.list_clients()) == 1


@pytest.mark.tier_b
class TestClientProjection:
    """Row-to-Client projection completeness."""

    def test_returned_client_is_frozen_dataclass(self, read_store):
        client = read_store.get_client("internal_0")
        assert is_dataclass(client)
        with pytest.raises(FrozenInstanceError):
            client.client_id = "mutated"  # type: ignore[misc]

    def test_projection_populates_every_dataclass_field(self, read_store):
        """No Client field is silently missing from the SQL projection."""
        client = read_store.get_client("internal_0")
        assert client is not None
        expected = {f.name for f in fields(Client)}
        actual = set(vars(client).keys())
        assert actual == expected

    def test_list_and_get_return_same_type(self, read_store):
        single = read_store.get_client("internal_0")
        listed = read_store.list_clients()
        assert isinstance(single, Client)
        assert all(isinstance(c, Client) for c in listed)


# ==========================================================================
# Grants (BL-165 D2): strict parse, fail closed to "nothing granted"
# ==========================================================================


def _set_raw_grants(db_path: Path, client_id: str, value) -> None:
    with closing(sqlite3.connect(db_path)) as conn:
        conn.execute(
            "UPDATE clients SET grants = ? WHERE client_id = ?", (value, client_id)
        )
        conn.commit()


def _unreadable_events(caplog) -> list:
    return [
        r for r in caplog.records
        if getattr(r, "event", None) == "mk_grants_unreadable"
    ]


class TestGrants:

    def test_seeded_row_carries_the_r3_default(self, mkstore):
        # The R3 default plus, for internal_0 only (BL-192 AP-6b), the Observer
        # control grants; DEFAULT_GRANTS itself is unchanged.
        client = mkstore.get_client("internal_0")
        assert {k: dict(v) for k, v in client.grants.items()} == {
            **{k: dict(v) for k, v in DEFAULT_GRANTS.items()},
            "observer_control": {"configure_schedule": "auto", "request_scan": "auto"},
        }
        assert dict(client.grants["file_access"]) == {
            "read": "session", "write": "confirmation",
        }

    def test_grants_view_is_read_only(self, mkstore):
        grants = mkstore.get_client("internal_0").grants
        with pytest.raises(TypeError):
            grants["tests"] = {}  # type: ignore[index]
        with pytest.raises(TypeError):
            grants["file_access"]["read"] = "auto"  # type: ignore[index]

    def test_the_system_permissions_are_the_code_declaration(self, seeded_db_path):
        """BL-194 B0-2a: the store hands out the code declaration itself, never
        stored data (no DB read: the file is gone), deeply immutable."""
        store = MKStore(seeded_db_path)
        seeded_db_path.unlink()
        declared = store.code_declared_system_permissions()
        assert declared is SYSTEM_PERMISSIONS
        assert isinstance(declared, tuple)
        [observer] = declared
        with pytest.raises(FrozenInstanceError):
            observer.holder = "external_1"  # type: ignore[misc]
        with pytest.raises(TypeError):
            observer.kinds["request_scan"] = "session"  # type: ignore[index]
        assert all(isinstance(v, str) for v in observer.kinds.values())

    def test_client_stays_hashable(self, mkstore):
        client = mkstore.get_client("internal_0")
        assert hash(client) == hash(mkstore.get_client("internal_0"))

    def test_raw_inserted_row_is_not_granted(self, seeded_db_path, caplog):
        """(c) a row written without the tooling keeps the column default
        '{}' = nothing granted -- and that is valid, not a warning."""
        with closing(sqlite3.connect(seeded_db_path)) as conn:
            conn.execute(
                "INSERT INTO clients (client_id, client_type, client_kind, "
                "created_at, updated_at) VALUES ('external_5', 'external', "
                "'external', datetime('now'), datetime('now'))"
            )
            conn.commit()
        with caplog.at_level(logging.WARNING, logger="os_organism.MK.governance.store"):
            client = MKStore(seeded_db_path).get_client("external_5")
        assert dict(client.grants) == {}
        assert _unreadable_events(caplog) == []

    @pytest.mark.parametrize("raw,reason", [
        ("not json", "invalid_json"),
        ("[]", "not_object"),
        ('{"file_access": "auto"}', "kinds_not_object"),
        ('{"": {"read": "auto"}}', "invalid_cluster"),
        ('{"file_access": {" read": "auto"}}', "invalid_kind"),
        ('{"file_access": {"read": "workflow"}}', "invalid_mode"),
        (b"{}", "not_text"),  # a BLOB keeps its type under TEXT affinity
    ])
    def test_malformed_grants_fail_closed_with_one_warning(
        self, seeded_db_path, caplog, raw, reason
    ):
        """(d) unreadable grants -> {} plus one structured warning; never raises."""
        _set_raw_grants(seeded_db_path, "internal_0", raw)
        with caplog.at_level(logging.WARNING, logger="os_organism.MK.governance.store"):
            client = MKStore(seeded_db_path).get_client("internal_0")
        assert client is not None and client.display_name == "Gepetto_UI"
        assert dict(client.grants) == {}
        events = _unreadable_events(caplog)
        assert len(events) == 1
        assert events[0].client_id == "internal_0"
        assert events[0].reason == reason

    def test_list_clients_survives_a_malformed_row(self, seeded_db_path):
        _set_raw_grants(seeded_db_path, "internal_0", "{")
        assert [dict(c.grants) for c in MKStore(seeded_db_path).list_clients()] == [{}]


# --- the guarded governance open ------------------------------------------------------


def entries(root: Path) -> list:
    """Every file (with its bytes) and directory under ``root``."""
    return sorted((p.relative_to(root).as_posix(), p.read_bytes() if p.is_file() else None)
                  for p in root.rglob("*"))


def marked_governance(root: Path) -> Path:
    """A current governance.db on ``root``, then the marker: stores are built
    before the operator marks the root."""
    (root / "governance").mkdir(parents=True)
    db = make_test_governance_db(root / "governance")
    mark_state_root(root)
    return db


def run_as_production(tmp_path: Path, monkeypatch, state: Path) -> None:
    """This code as the active release of a scratch ProdRoot, configured for ``state``."""
    prod = tmp_path / "prod"
    active_release(prod)
    monkeypatch.setattr(state_root, "_code_root", lambda: prod / "current")
    monkeypatch.setattr(state_root, "resolve_state_root", lambda **_: state)
    assert state_root.is_production_root()


def set_schema_version(db: Path, version: int) -> None:
    with closing(sqlite3.connect(db)) as conn:
        conn.execute("DELETE FROM _schema_version WHERE version > ?", (version,))
        conn.execute("INSERT OR IGNORE INTO _schema_version VALUES (?, 'x', 'test')", (version,))
        conn.commit()


class TestGuardedOpen:

    def test_a_foreign_marked_root_is_refused_before_any_read(self, tmp_path, monkeypatch):
        own = tmp_path / "own-state"
        own.mkdir()
        db = marked_governance(tmp_path / "rehearsal-state")
        run_as_production(tmp_path, monkeypatch, own)
        before = entries(tmp_path / "rehearsal-state")
        with pytest.raises(state_root.MarkedStateRefused) as exc:
            MKStore(db)
        assert exc.value.code == "NOT_PRODUCTION_ROOT"
        assert "configured state root" in exc.value.detail
        assert entries(tmp_path / "rehearsal-state") == before

    def test_production_code_reads_its_own_marked_root(self, tmp_path, monkeypatch):
        state = tmp_path / "own-state"
        db = marked_governance(state)
        run_as_production(tmp_path, monkeypatch, state)
        assert MKStore(db).get_client("internal_0") is not None

    def test_an_absent_productive_store_is_store_missing_and_never_created(
        self, tmp_path, monkeypatch
    ):
        state = tmp_path / "own-state"
        mark_state_root(state)
        run_as_production(tmp_path, monkeypatch, state)
        before = entries(state)
        target = state / "governance" / "governance.db"
        with pytest.raises(state_root.MarkedStoreMissing) as exc:
            MKStore(target)
        assert "recover --db governance" in exc.value.detail
        assert "migrate up" not in exc.value.detail
        with pytest.raises(state_root.MarkedStoreMissing):
            store_mod.open_governance(target)
        assert entries(state) == before

    def test_an_unmarked_absent_store_keeps_the_bootstrap_hint(self, tmp_path):
        with pytest.raises(FileNotFoundError, match="migrate up --db governance"):
            MKStore(tmp_path / "governance.db")

    @pytest.mark.parametrize("offset", [-1, 1], ids=["older", "newer"])
    def test_a_foreign_schema_is_refused_on_every_read(self, seeded_db_path, offset):
        expected = store_mod._expected()
        set_schema_version(seeded_db_path, expected + offset)
        store = MKStore(seeded_db_path)
        with pytest.raises(store_mod.GovernanceSchemaMismatch) as exc:
            store.list_clients()
        assert exc.value.code == "SCHEMA_VERSION_MISMATCH"
        assert exc.value.applied == expected + offset
