"""Move through the M² dispatch and persistence path.

The governance verdict, the fingerprints and the native primitive all belong
to WO-3-A and are tested there. What is asserted here is the part 3-B owns:
that a two-endpoint operation survives a routing layer built around one path,
that one approval row carries both endpoints, and that approving it runs the
same re-validation an immediate execution would.
"""

from __future__ import annotations

import os
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from os_organism.EC.file_service.access_service import AccessService
from os_organism.EC.file_service.test_support import apply_access_migrations
from os_organism.M2.flow.operation_params import (
    DeleteParams,
    MoveParams,
    ReadPreviewParams,
    WriteContentParams,
)
from os_organism.M2.flow.operation_router import OperationRouter
from os_organism.M2.flow.stores.pending_store import (
    PendingFingerprint,
    PendingMove,
    PendingWriteRequest,
)
from os_organism.M2.flow.stores.sqlite_pending_store import SQLitePendingStore
from os_organism.MK.governance.testing import (
    SlotActivation,
)
from os_organism.MK.governance.tooling import GovernanceTooling
from os_organism.persistence.runner import MigrationRunner

pytestmark = [
    pytest.mark.os_organism_proof("m2.confirmation_lifecycle.oracle"),
    pytest.mark.os_organism_proof("m2.routing.oracle"),
]

WINDOWS_ONLY = pytest.mark.skipif(
    os.name != "nt", reason="Move is implemented on the native Windows primitives"
)

MIGRATIONS_DIR = (
    Path(__file__).resolve().parents[3] / "EC" / "file_service" / "migrations"
)

AUTO_CLIENT = "internal_2"
CONFIRM_CLIENT = "internal_3"


# ============================================================================
# Fixtures
# ============================================================================


@pytest.fixture
def governed(tmp_path, access_db_template, governance_template):
    """Router + AccessService over a real governance db and a real access.db,
    composed exactly as the adapters compose it (BL-165: the capability gate
    over the service's stores, bound to the Hub).

    One auto-approving client and one that requires confirmation, both rooted
    at the same workspace — the two halves of the write gate, which Move is
    required to answer identically.
    """
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "data").mkdir()
    config_dir = workspace / "config"
    config_dir.mkdir()
    access_db_template(workspace / "data" / "access.db")

    governance_db = governance_template(
        tmp_path,
        workspace,
        activate=[
            SlotActivation(
                slot=AUTO_CLIENT,
                display_name="auto_client",
                grants={"file_access": {"read": "auto", "write": "auto"}},
            ),
            SlotActivation(
                slot=CONFIRM_CLIENT,
                display_name="confirm_client",
                grants={"file_access": {"read": "auto", "write": "confirmation"}},
            ),
        ],
    )
    service = AccessService(config_dir=str(config_dir), mk_db_path=governance_db, data_dir=workspace / "data")
    router = OperationRouter.compose(service, channel="mcp")
    return {
        "router": router,
        "service": service,
        "hub": service.confirmation_hub,
        "workspace": workspace,
        "governance_db": governance_db,
    }


def _move(router, client_id: str, source: str, destination: str, **kw):
    return router.route_write(
        client_id,
        "move",
        MoveParams(source_path=source, destination_path=destination, **kw),
    )


def _approve(governed, request_id: str, approver: str = AUTO_CLIENT):
    # The requester's current root reaches the Hub's drift-gate from the
    # capability gate's re-authorization (PendingRef), not from the caller.
    return governed["hub"].approve_request(request_id, approved_by=approver)


# ============================================================================
# The intercept (M1)
# ============================================================================


class TestRouterIntercept:
    @pytest.mark.tier_b
    def test_move_params_carry_no_path_at_all(self):
        """The reason the intercept has to exist. Not a detail of the current
        implementation: a two-endpoint operation has no single path, and a
        routing layer that asks for one is asking an unanswerable question."""
        params = MoveParams(source_path="a.txt", destination_path="b.txt")
        assert not hasattr(params, "path")

    def test_route_write_never_reaches_the_has_path_cast(self, governed, monkeypatch):
        """Pinned at the seam rather than inferred from the happy path.

        `cast` is a typing no-op, so reaching it would not raise there -- the
        AttributeError would surface one line later. This replaces the module's
        `cast` with one that fails loudly, so "Move was intercepted first" is
        asserted rather than assumed from a green result.
        """
        import os_organism.M2.flow.operation_router as router_module

        def _exploding_cast(_type, value):
            raise AssertionError(
                f"route_write reached the _HasPath cast with {type(value).__name__}"
            )

        monkeypatch.setattr(router_module, "cast", _exploding_cast)
        (governed["workspace"] / "a.txt").write_text("x")
        result = _move(governed["router"], AUTO_CLIENT, "a.txt", "b.txt")
        assert result.outcome == "success"

    @pytest.mark.tier_b
    def test_a_single_path_write_still_uses_the_cast(self, governed, monkeypatch):
        """The guard above must not pass by the intercept swallowing everything:
        the other write shapes still take the path that reads `params.path`."""
        import os_organism.M2.flow.operation_router as router_module

        seen = []
        real_cast = router_module.cast

        def _recording_cast(type_, value):
            seen.append(type(value).__name__)
            return real_cast(type_, value)

        monkeypatch.setattr(router_module, "cast", _recording_cast)
        (governed["workspace"] / "d.txt").write_text("x")
        governed["router"].route_write(AUTO_CLIENT, "delete", DeleteParams(path="d.txt"))
        assert "DeleteParams" in seen

    def test_a_mismatched_params_type_is_still_refused(self, governed):
        """The intercept sits after the REGISTRY type check, not instead of it."""
        result = governed["router"].route_write(
            AUTO_CLIENT, "move", DeleteParams(path="a.txt")
        )
        assert result.outcome == "error"
        assert result.failure_class == "action_param_mismatch"


# ============================================================================
# Dry run, AUTO (M1)
# ============================================================================


@WINDOWS_ONLY
class TestDryRunAndAuto:
    def test_dry_run_reports_the_classification_and_moves_nothing(self, governed):
        ws = governed["workspace"]
        (ws / "a.txt").write_text("payload")
        result = _move(governed["router"], AUTO_CLIENT, "a.txt", "b.txt", dry_run=True)
        assert result.outcome == "success"
        assert result.data == {
            "dry_run": True,
            "source": "a.txt",
            "destination": "b.txt",
            "replaced": False,
            "case_only": False,
        }
        assert (ws / "a.txt").exists() and not (ws / "b.txt").exists()

    def test_dry_run_stages_no_pending_request(self, governed):
        """A preview is not a request. Nothing to approve, nothing to expire."""
        (governed["workspace"] / "a.txt").write_text("x")
        _move(governed["router"], CONFIRM_CLIENT, "a.txt", "b.txt", dry_run=True)
        assert governed["hub"].get_pending_requests() == []

    def test_dry_run_surfaces_a_refusal_rather_than_a_rosy_preview(self, governed):
        ws = governed["workspace"]
        (ws / "a.txt").write_text("x")
        (ws / "b.txt").write_text("y")
        result = _move(governed["router"], AUTO_CLIENT, "a.txt", "b.txt", dry_run=True)
        assert result.outcome == "denied"
        assert result.reason == "destination_exists"

    def test_auto_move_executes_immediately(self, governed):
        ws = governed["workspace"]
        (ws / "a.txt").write_text("payload")
        result = _move(governed["router"], AUTO_CLIENT, "a.txt", "b.txt")
        assert result.outcome == "success"
        assert result.data == {
            "source": "a.txt",
            "destination": "b.txt",
            "replaced": False,
            "case_only": False,
        }
        assert (ws / "b.txt").read_text() == "payload"
        assert not (ws / "a.txt").exists()

    @pytest.mark.tier_b
    def test_auto_overwrite_reports_the_replacement(self, governed):
        ws = governed["workspace"]
        (ws / "a.txt").write_text("new")
        (ws / "b.txt").write_text("old")
        result = _move(governed["router"], AUTO_CLIENT, "a.txt", "b.txt", overwrite=True)
        assert result.data["replaced"] is True
        assert (ws / "b.txt").read_text() == "new"

    @pytest.mark.tier_b
    def test_the_success_body_is_exactly_the_canonical_four_keys(self, governed):
        """The executor's dict is not the wire contract. Naming the keys is
        what stopped an internal field becoming one by accident on the edit
        surface (AP-2), and Move is built the same way."""
        (governed["workspace"] / "a.txt").write_text("x")
        result = _move(governed["router"], AUTO_CLIENT, "a.txt", "b.txt")
        assert set(result.data) == {"source", "destination", "replaced", "case_only"}

    @pytest.mark.tier_b
    def test_a_typed_refusal_reaches_the_caller_unflattened(self, governed):
        """Move's refusals each carry their own remediation and issue code, so
        they travel as themselves -- never collapsed into operation_failed."""
        ws = governed["workspace"]
        (ws / "a.txt").write_text("x")
        os.link(ws / "a.txt", ws / "b.txt")
        result = _move(governed["router"], AUTO_CLIENT, "a.txt", "b.txt", overwrite=True)
        assert result.outcome == "denied"
        assert result.reason == "source_is_destination"

    @pytest.mark.tier_b
    def test_a_refusal_names_the_endpoint_that_caused_it(self, governed):
        (governed["workspace"] / "a.txt").write_text("x")
        result = _move(governed["router"], AUTO_CLIENT, "a.txt", "../escape.txt")
        assert result.outcome == "denied"
        assert result.diagnostics["endpoint"] == "destination"

    @pytest.mark.tier_b
    def test_diagnostics_carry_the_source_in_the_one_path_slot(self, governed):
        """The governance wrapper has one path field and six fixed keys. The
        source goes there; the destination is deliberately not added as a
        seventh, which would reach the model as an absolute path while its own
        counterpart is stripped as audit."""
        ws = governed["workspace"]
        (ws / "a.txt").write_text("x")
        result = _move(governed["router"], AUTO_CLIENT, "a.txt", "b.txt")
        assert result.diagnostics["resolved_path"] == str(ws / "a.txt")
        assert "resolved_destination" not in result.diagnostics


# ============================================================================
# PENDING: one row, both endpoints (M1, M2, M3)
# ============================================================================


@WINDOWS_ONLY
class TestPendingMove:
    def test_a_confirming_client_gets_one_pending_request(self, governed):
        (governed["workspace"] / "a.txt").write_text("x")
        result = _move(governed["router"], CONFIRM_CLIENT, "a.txt", "b.txt")
        assert result.outcome == "pending_confirmation"
        assert result.request_id
        assert len(governed["hub"].get_pending_requests()) == 1

    def test_nothing_moves_before_approval(self, governed):
        ws = governed["workspace"]
        (ws / "a.txt").write_text("x")
        _move(governed["router"], CONFIRM_CLIENT, "a.txt", "b.txt")
        assert (ws / "a.txt").exists() and not (ws / "b.txt").exists()

    @pytest.mark.tier_b
    def test_the_requester_is_told_what_is_awaiting_approval(self, governed):
        """`replaced` is intent here, not outcome: nothing has been replaced,
        and the operator may still refuse."""
        ws = governed["workspace"]
        (ws / "a.txt").write_text("x")
        (ws / "b.txt").write_text("y")
        result = _move(
            governed["router"], CONFIRM_CLIENT, "a.txt", "b.txt", overwrite=True
        )
        assert result.data == {
            "source": "a.txt",
            "destination": "b.txt",
            "replaced": True,
            "case_only": False,
        }

    @pytest.mark.tier_b
    def test_the_stored_row_carries_both_endpoints(self, governed):
        ws = governed["workspace"]
        (ws / "a.txt").write_text("payload")
        result = _move(governed["router"], CONFIRM_CLIENT, "a.txt", "b.txt")
        record = governed["hub"].store.get(result.request_id)
        assert record.action == "move"
        # Existing `path` keeps its meaning and holds the source, so every
        # consumer that reads a pending row's path keeps working.
        assert record.path == "a.txt"
        assert record.move.destination_path == "b.txt"
        assert record.move.overwrite is False
        assert record.move.destination_was_present is False

    @pytest.mark.tier_b
    def test_the_source_is_always_fingerprinted_and_the_destination_only_if_present(
        self, governed
    ):
        ws = governed["workspace"]
        (ws / "a.txt").write_text("payload")
        absent = _move(governed["router"], CONFIRM_CLIENT, "a.txt", "b.txt")
        record = governed["hub"].store.get(absent.request_id)
        assert record.move.source.size == len("payload")
        assert record.move.destination is None

        (ws / "c.txt").write_text("cc")
        present = _move(
            governed["router"], CONFIRM_CLIENT, "a.txt", "c.txt", overwrite=True
        )
        record = governed["hub"].store.get(present.request_id)
        assert record.move.destination.size == 2

    @pytest.mark.tier_b
    def test_a_move_stages_no_payload_and_no_content_hash(self, governed):
        """A Move moves bytes it never reads: nothing to stage, nothing to
        hash, and target_pre_hash stays NULL by design."""
        (governed["workspace"] / "a.txt").write_text("x")
        result = _move(governed["router"], CONFIRM_CLIENT, "a.txt", "b.txt")
        record = governed["hub"].store.get(result.request_id)
        assert record.payload_hash is None
        assert record.payload_bytes == 0
        assert record.target_pre_hash is None
        assert not list(governed["hub"].payload_dir.glob(f"{result.request_id}*"))

    def test_approval_executes_the_move(self, governed):
        ws = governed["workspace"]
        (ws / "a.txt").write_text("payload")
        pending = _move(governed["router"], CONFIRM_CLIENT, "a.txt", "b.txt")
        result = _approve(governed, pending.request_id)
        assert result.outcome == "executed"
        assert (ws / "b.txt").read_text() == "payload"
        assert not (ws / "a.txt").exists()

    @pytest.mark.tier_b
    def test_the_approval_audit_records_what_the_move_did(self, governed):
        """A Move writes no bytes, so the byte count says nothing about it."""
        ws = governed["workspace"]
        (ws / "a.txt").write_text("payload")
        (ws / "b.txt").write_text("old")
        pending = _move(
            governed["router"], CONFIRM_CLIENT, "a.txt", "b.txt", overwrite=True
        )
        result = _approve(governed, pending.request_id)
        assert result.details["source"] == "a.txt"
        assert result.details["destination"] == "b.txt"
        assert result.details["replaced"] is True

    def test_rejection_leaves_both_endpoints_untouched(self, governed):
        ws = governed["workspace"]
        (ws / "a.txt").write_text("payload")
        pending = _move(governed["router"], CONFIRM_CLIENT, "a.txt", "b.txt")
        result = governed["hub"].reject_request(
            pending.request_id, reason="operator_rejected", rejected_by=AUTO_CLIENT
        )
        assert result.outcome == "rejected"
        assert (ws / "a.txt").exists() and not (ws / "b.txt").exists()

    def test_expiry_leaves_both_endpoints_untouched(self, governed):
        ws = governed["workspace"]
        (ws / "a.txt").write_text("payload")
        pending = _move(governed["router"], CONFIRM_CLIENT, "a.txt", "b.txt")
        with closing(sqlite3.connect(governed["hub"].db_file)) as conn, conn:
            conn.execute(
                "UPDATE pending_writes SET expires_at='2000-01-01T00:00:00+00:00' "
                "WHERE request_id=?",
                (pending.request_id,),
            )
        assert governed["hub"].cleanup_expired_requests() == 1
        assert (ws / "a.txt").exists() and not (ws / "b.txt").exists()


# ============================================================================
# Approval after drift (M3, M6)
# ============================================================================


@WINDOWS_ONLY
class TestApprovalAfterDrift:
    """The load-bearing property of storing fingerprints at all: approval can
    happen an hour after authorization, and what is on disk by then is not
    what the operator was shown."""

    def _pending(self, governed, source="a.txt", destination="b.txt", **kw):
        return _move(governed["router"], CONFIRM_CLIENT, source, destination, **kw)

    def test_source_drift_refuses_typed_and_moves_nothing(self, governed):
        ws = governed["workspace"]
        (ws / "a.txt").write_text("v1")
        pending = self._pending(governed)
        (ws / "a.txt").write_text("v1 but rather longer now")
        result = _approve(governed, pending.request_id)
        assert result.outcome == "failed"
        assert result.reason == "source_changed"
        assert result.failure_class == "integrity"
        assert (ws / "a.txt").exists() and not (ws / "b.txt").exists()

    def test_a_vanished_source_refuses(self, governed):
        ws = governed["workspace"]
        (ws / "a.txt").write_text("v1")
        pending = self._pending(governed)
        (ws / "a.txt").unlink()
        result = _approve(governed, pending.request_id)
        assert result.outcome == "failed"
        assert result.reason == "source_changed"

    def test_a_destination_appearing_refuses_and_destroys_nothing(self, governed):
        ws = governed["workspace"]
        (ws / "a.txt").write_text("v1")
        pending = self._pending(governed)
        (ws / "b.txt").write_text("arrived while awaiting approval")
        result = _approve(governed, pending.request_id)
        assert result.outcome == "failed"
        assert result.reason == "destination_appeared"
        assert (ws / "b.txt").read_text() == "arrived while awaiting approval"

    def test_an_approved_replacement_that_changed_refuses(self, governed):
        ws = governed["workspace"]
        (ws / "a.txt").write_text("v1")
        (ws / "b.txt").write_text("the file the operator saw")
        pending = self._pending(governed, overwrite=True)
        (ws / "b.txt").write_text("something else entirely")
        result = _approve(governed, pending.request_id)
        assert result.outcome == "failed"
        assert result.reason == "destination_changed"
        assert (ws / "b.txt").read_text() == "something else entirely"

    def test_a_failed_approval_is_terminal(self, governed):
        ws = governed["workspace"]
        (ws / "a.txt").write_text("v1")
        pending = self._pending(governed)
        (ws / "a.txt").write_text("drifted")
        _approve(governed, pending.request_id)
        assert governed["hub"].store.get(pending.request_id).status == "failed"

    def test_a_workspace_root_change_still_rejects_before_any_of_this(self, governed):
        """The Hub's own drift-gate is unchanged and runs first: a Move whose
        client root moved is rejected, not executed against a new workspace.
        The moved root is the one the gate reads fresh at approval."""
        ws = governed["workspace"]
        (ws / "a.txt").write_text("v1")
        pending = self._pending(governed)
        (ws / "elsewhere").mkdir()
        GovernanceTooling(governed["governance_db"]).set_workspace_root(
            CONFIRM_CLIENT, str(ws / "elsewhere"), actor="test",
        )
        result = _approve(governed, pending.request_id)
        assert result.outcome == "rejected"
        assert (ws / "a.txt").exists()

    def test_a_revoked_write_grant_rejects_the_approval(self, governed):
        """BL-165 D1: a pending request is approval of intent, not a durable
        authorization -- approval re-enters the gate for the requester, and a
        grant revoked meanwhile closes the request, nothing moves."""
        ws = governed["workspace"]
        (ws / "a.txt").write_text("v1")
        pending = self._pending(governed)
        GovernanceTooling(governed["governance_db"]).revoke_grant(
            CONFIRM_CLIENT, "file_access", "write", actor="test",
        )
        result = _approve(governed, pending.request_id)
        assert result.outcome == "rejected"
        assert result.reason == "cluster_not_granted"
        assert (ws / "a.txt").exists() and not (ws / "b.txt").exists()


# ============================================================================
# Store round-trip and the partial-row guard (M2)
# ============================================================================


class TestPendingStoreMoveColumns:
    @pytest.fixture
    def store(self, tmp_path, access_db_template):
        db = access_db_template(tmp_path / "access.db")
        return SQLitePendingStore(db)

    @staticmethod
    def _request(request_id="req_move", move=None, preview_truncated=None):
        return PendingWriteRequest(
            request_id=request_id,
            client_id="internal_3",
            action="move" if move else "write",
            path="a.txt",
            payload_hash=None,
            payload_bytes=0,
            preview=None,
            target_pre_hash=None,
            created_at="2026-09-15T12:00:00+00:00",
            expires_at="2026-09-15T13:00:00+00:00",
            client_root_at_request="D:/ws",
            move=move,
            preview_truncated=preview_truncated,
        )

    @staticmethod
    def _move(destination_present=False):
        return PendingMove(
            destination_path="b.txt",
            overwrite=destination_present,
            destination_was_present=destination_present,
            source=PendingFingerprint(
                dev="17729686738252587219", ino="3940649674175173",
                size=7, mtime_ns=1789514930624048700,
            ),
            destination=(
                PendingFingerprint(dev="1", ino="2", size=3, mtime_ns=4)
                if destination_present else None
            ),
        )

    @pytest.mark.tier_b
    def test_a_move_round_trips_whole(self, store):
        store.create(self._request(move=self._move(destination_present=True)))
        record = store.get("req_move")
        assert record.move == self._move(destination_present=True)

    def test_identity_survives_a_value_above_int64(self, store):
        """The reason dev/ino are TEXT. An INTEGER column would round-trip a
        Windows volume serial as a different number."""
        store.create(self._request(move=self._move()))
        assert store.get("req_move").move.source.dev == "17729686738252587219"

    @pytest.mark.tier_b
    def test_a_single_path_row_has_no_move_at_all(self, store):
        store.create(self._request(request_id="req_write"))
        record = store.get("req_write")
        assert record.move is None
        assert record.preview_truncated is None

    @pytest.mark.tier_b
    def test_preview_truncation_is_stored_not_inferred(self, store):
        store.create(self._request(request_id="req_cut", preview_truncated=True))
        assert store.get("req_cut").preview_truncated is True
        store.create(self._request(request_id="req_whole", preview_truncated=False))
        assert store.get("req_whole").preview_truncated is False

    @pytest.mark.tier_b
    def test_an_absent_destination_is_recorded_as_absent(self, store):
        store.create(self._request(move=self._move()))
        record = store.get("req_move")
        assert record.move.destination_was_present is False
        assert record.move.destination is None

    def test_a_half_stated_destination_is_refused_at_construction(self):
        """Present-with-no-fingerprint and absent-with-one are both shapes a
        producer could reach by accident; neither is a state to store."""
        with pytest.raises(ValueError):
            PendingMove(
                destination_path="b.txt",
                overwrite=True,
                destination_was_present=True,
                source=PendingFingerprint(dev="1", ino="2", size=3, mtime_ns=4),
            )

    def test_a_partial_fingerprint_on_disk_is_a_corrupt_row_not_a_value(self, store):
        """A row someone patched by hand must not read back as a half-known
        identity that an approval could then compare against."""
        store.create(self._request(move=self._move()))
        with closing(sqlite3.connect(store.db_file)) as conn, conn:
            conn.execute(
                "UPDATE pending_writes SET source_ino=NULL WHERE request_id=?",
                ("req_move",),
            )
        with pytest.raises(ValueError, match="partial"):
            store.get("req_move")


# ============================================================================
# Migration 006 (M2)
# ============================================================================


def _insert_pre_006_row(
    db,
    *,
    request_id: str,
    action: str,
    path: str,
    payload_hash,
    payload_bytes: int,
    preview,
    target_pre_hash,
    expires_at: str,
) -> None:
    """Write a row the way a PRE-006 build wrote it: raw SQL, old column list.

    Deliberately NOT through SQLitePendingStore. The store is the CURRENT
    writer and now names the 006 columns, so using it here would either fail
    against the old schema or -- worse, if it were made tolerant -- produce a
    row no released build ever wrote, and the test would be asserting
    compatibility with itself.
    """
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute(
            "INSERT INTO pending_writes ("
            "request_id, client_id, action, path, payload_hash, payload_bytes, "
            "preview, target_pre_hash, status, created_at, expires_at, "
            "client_root_at_request"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?)",
            (
                request_id, "internal_3", action, path, payload_hash,
                payload_bytes, preview, target_pre_hash,
                "2026-09-01T10:00:00+00:00", expires_at, "D:/ws",
            ),
        )


class TestMigration006:
    COLUMNS = {
        "destination_path", "overwrite", "destination_was_present",
        "source_dev", "source_ino", "source_size", "source_mtime_ns",
        "destination_dev", "destination_ino", "destination_size",
        "destination_mtime_ns", "preview_truncated",
    }

    @staticmethod
    def _columns(db) -> set[str]:
        with closing(sqlite3.connect(db)) as conn, conn:
            return {row[1] for row in conn.execute("PRAGMA table_info(pending_writes)")}

    def test_it_applies_to_an_empty_database(self, tmp_path):
        db = tmp_path / "empty.db"
        apply_access_migrations(db)
        assert self.COLUMNS <= self._columns(db)

    @pytest.mark.tier_b
    def test_it_is_the_head_migration(self, tmp_path):
        db = tmp_path / "head.db"
        runner = MigrationRunner(db, MIGRATIONS_DIR)
        runner.migrate_up()
        assert runner.current_version() == 6

    def test_a_pre_006_row_survives_and_reads_unchanged(self, tmp_path):
        """The additive half of the contract, asserted on a real pre-006 row
        rather than on a fresh table with NULLs -- backfill damage is only
        visible on data that existed before."""
        db = tmp_path / "legacy.db"
        MigrationRunner(db, MIGRATIONS_DIR).migrate_up(target=5)
        assert self.COLUMNS.isdisjoint(self._columns(db))

        _insert_pre_006_row(
            db,
            request_id="req_legacy",
            action="write",
            path="notes.md",
            payload_hash="a" * 64,
            payload_bytes=11,
            preview="hello world",
            target_pre_hash="b" * 64,
            expires_at="2026-09-01T11:00:00+00:00",
        )

        MigrationRunner(db, MIGRATIONS_DIR).migrate_up()
        record = SQLitePendingStore(db).get("req_legacy")
        assert record.path == "notes.md"
        assert record.preview == "hello world"
        assert record.payload_hash == "a" * 64
        assert record.target_pre_hash == "b" * 64
        assert record.status == "pending"
        assert record.move is None
        # Never recorded, which is NOT the same as "not truncated".
        assert record.preview_truncated is None

    def test_a_pre_006_row_still_transitions(self, tmp_path):
        """Reading is not enough: the row has to stay operable."""
        db = tmp_path / "legacy_ops.db"
        MigrationRunner(db, MIGRATIONS_DIR).migrate_up(target=5)
        _insert_pre_006_row(
            db,
            request_id="req_legacy",
            action="delete",
            path="obsolete.txt",
            payload_hash=None,
            payload_bytes=0,
            preview=None,
            target_pre_hash=None,
            expires_at="2099-01-01T00:00:00+00:00",
        )
        MigrationRunner(db, MIGRATIONS_DIR).migrate_up()
        store = SQLitePendingStore(db)
        assert store.approve("req_legacy", resolved_by="internal_0").value == "success"
        assert store.get("req_legacy").status == "approved"

    @pytest.mark.tier_b
    def test_the_migration_declares_no_backfill(self):
        """A default or an UPDATE would give a non-Move row a Move-shaped
        value, and `destination_path` is the discriminator the store reads."""
        sql = (MIGRATIONS_DIR / "006_pending_move.sql").read_text(encoding="utf-8")
        statements = [
            line for line in sql.splitlines()
            if line.strip() and not line.strip().startswith("--")
        ]
        assert statements, "migration has no statements"
        for statement in statements:
            assert statement.strip().startswith("ALTER TABLE pending_writes ADD COLUMN")
            assert "DEFAULT" not in statement.upper()
            assert "NOT NULL" not in statement.upper()


# ============================================================================
# The list projection every consumer already reads (M3)
# ============================================================================


@pytest.mark.tier_b
@WINDOWS_ONLY
class TestPendingProjection:
    def test_a_move_row_projects_both_endpoints(self, governed):
        ws = governed["workspace"]
        (ws / "a.txt").write_text("x")
        (ws / "b.txt").write_text("y")
        _move(governed["router"], CONFIRM_CLIENT, "a.txt", "b.txt", overwrite=True)
        row = governed["hub"].get_pending_requests()[0]
        assert row["action"] == "move"
        assert row["path"] == "a.txt"
        assert row["destination_path"] == "b.txt"
        assert row["overwrite"] is True
        assert row["destination_was_present"] is True

    def test_a_write_row_carries_the_same_keys_set_to_none(self, governed):
        """One shape, so a consumer asks whether destination_path is set
        instead of whether a key exists."""
        from os_organism.M2.flow.operation_params import WriteContentParams

        governed["router"].route_write(
            CONFIRM_CLIENT, "write",
            WriteContentParams(path="w.txt", content="hello"),
        )
        row = governed["hub"].get_pending_requests()[0]
        assert row["destination_path"] is None
        assert row["overwrite"] is None
        assert row["destination_was_present"] is None

    def test_a_staged_write_now_says_whether_its_preview_was_cut(self, governed):
        """AP-2 computed this and told only the requester, so the operator --
        the one deciding on the preview -- could be shown a cut projection with
        nothing saying so."""
        from os_organism.M2.flow.operation_params import WriteContentParams

        governed["router"].route_write(
            CONFIRM_CLIENT, "write",
            WriteContentParams(path="w.txt", content="hello"),
        )
        assert governed["hub"].get_pending_requests()[0]["preview_truncated"] is False

    def test_the_detail_projection_carries_the_preview_and_both_endpoints(
        self, governed
    ):
        ws = governed["workspace"]
        (ws / "a.txt").write_text("x")
        pending = _move(governed["router"], CONFIRM_CLIENT, "a.txt", "b.txt")
        details = governed["hub"].get_request(pending.request_id).details
        assert details["destination_path"] == "b.txt"
        assert details["destination_was_present"] is False
        assert "preview" in details and "preview_truncated" in details


# ============================================================================
# BL-165 AP-3: time-of-check / time-of-use (AC1 "authorize revalidates",
# AC2a revocation after the request, AC8 no record on a refused call)
# ============================================================================

# perturbation -> the token the call answers when it lands between the
# precheck and the authorize (the gate's fresh re-read decides).
_BETWEEN_PHASES = {
    "deactivate": "unknown_client",
    "revoke": "cluster_not_granted",
    "vacate": "unoccupied_slot",
    "move_root": "rejected_workspace_change",
}

# perturbation -> the token an operator approval answers when it lands
# between the request and the approval (the Hub's re-authorization; identity
# loss is the drift-gate's "root unverifiable", a moved root its "changed").
_BEFORE_APPROVAL = {
    "deactivate": "client_root_unverifiable",
    "revoke": "cluster_not_granted",
    "vacate": "client_root_unverifiable",
    "move_root": "client_root_changed",
}


@WINDOWS_ONLY
class TestCapabilityTOCTOU:
    """Each decision is re-made against MK at the moment it is used: a grant
    revoked, a slot vacated or a root moved between precheck and authorize,
    between request and approval, or between request and poll is a denial
    with today's token -- nothing executes and no record is created."""

    def _perturb(self, governed, kind: str, perturbation: str) -> None:
        tooling = GovernanceTooling(governed["governance_db"])
        if perturbation == "revoke":
            tooling.revoke_grant(CONFIRM_CLIENT, "file_access", kind, actor="test")
        elif perturbation == "deactivate":
            tooling.deactivate_client(CONFIRM_CLIENT, actor="test")
        elif perturbation == "vacate":
            tooling.set_display_name(CONFIRM_CLIENT, None, actor="test")
        else:
            other = governed["workspace"] / "elsewhere"
            other.mkdir(exist_ok=True)
            tooling.set_workspace_root(CONFIRM_CLIENT, str(other), actor="test")

    def _between_phases(self, governed, monkeypatch, kind: str, perturbation: str):
        """Run the perturbation after `prepare` (contained against the
        precheck's root) and before `authorize`."""
        executor = governed["service"].executor_registry.get("write")
        original = executor.prepare

        def prepare_then_perturb(*args, **kwargs):
            prepared = original(*args, **kwargs)
            self._perturb(governed, kind, perturbation)
            return prepared

        monkeypatch.setattr(executor, "prepare", prepare_then_perturb)

    def _records(self, governed):
        return (
            len(governed["hub"].get_pending_requests(client_id=CONFIRM_CLIENT)),
            governed["service"].session_request_store.get(CONFIRM_CLIENT),
        )

    # -- precheck -> authorize ---------------------------------------------

    @pytest.mark.parametrize("perturbation", sorted(_BETWEEN_PHASES))
    def test_session_read_between_precheck_and_authorize(
        self, governed, monkeypatch, perturbation
    ):
        GovernanceTooling(governed["governance_db"]).set_grant(
            CONFIRM_CLIENT, "file_access", "read", "session", actor="test",
        )
        (governed["workspace"] / "a.txt").write_text("v1")
        self._between_phases(governed, monkeypatch, "read", perturbation)
        result = governed["router"].route_read(
            CONFIRM_CLIENT, "read_preview", ReadPreviewParams(path="a.txt", lines=5),
        )
        assert (result.outcome, result.reason) == ("denied", _BETWEEN_PHASES[perturbation])
        assert self._records(governed) == (0, None)  # no session request

    @pytest.mark.parametrize("perturbation", sorted(_BETWEEN_PHASES))
    def test_confirmation_write_between_precheck_and_authorize(
        self, governed, monkeypatch, perturbation
    ):
        ws = governed["workspace"]
        (ws / "a.txt").write_text("v1")
        self._between_phases(governed, monkeypatch, "write", perturbation)
        result = governed["router"].route_write(
            CONFIRM_CLIENT, "write", WriteContentParams(path="a.txt", content="v2"),
        )
        assert (result.outcome, result.reason) == ("denied", _BETWEEN_PHASES[perturbation])
        assert self._records(governed) == (0, None)  # no pending record
        assert (ws / "a.txt").read_text() == "v1"

    @pytest.mark.parametrize("perturbation", sorted(_BETWEEN_PHASES))
    def test_move_between_precheck_and_authorize(self, governed, monkeypatch, perturbation):
        ws = governed["workspace"]
        (ws / "a.txt").write_text("v1")
        self._between_phases(governed, monkeypatch, "write", perturbation)
        result = _move(governed["router"], CONFIRM_CLIENT, "a.txt", "b.txt")
        assert (result.outcome, result.reason) == ("denied", _BETWEEN_PHASES[perturbation])
        assert self._records(governed) == (0, None)
        assert (ws / "a.txt").exists() and not (ws / "b.txt").exists()

    # -- request -> approval -------------------------------------------------

    @pytest.mark.parametrize("perturbation", sorted(_BEFORE_APPROVAL))
    def test_pending_write_is_not_executed_after_perturbation(self, governed, perturbation):
        ws = governed["workspace"]
        (ws / "a.txt").write_text("v1")
        pending = governed["router"].route_write(
            CONFIRM_CLIENT, "write", WriteContentParams(path="a.txt", content="v2"),
        )
        assert pending.outcome == "pending_confirmation"
        self._perturb(governed, "write", perturbation)
        result = _approve(governed, pending.request_id)
        assert (result.outcome, result.reason) == ("rejected", _BEFORE_APPROVAL[perturbation])
        assert (ws / "a.txt").read_text() == "v1"
        assert governed["hub"].get_request(pending.request_id).current_status == "rejected"

    @pytest.mark.parametrize("perturbation", sorted(_BEFORE_APPROVAL))
    def test_pending_move_is_not_executed_after_perturbation(self, governed, perturbation):
        ws = governed["workspace"]
        (ws / "a.txt").write_text("v1")
        pending = _move(governed["router"], CONFIRM_CLIENT, "a.txt", "b.txt")
        assert pending.outcome == "pending_confirmation"
        self._perturb(governed, "write", perturbation)
        result = _approve(governed, pending.request_id)
        assert (result.outcome, result.reason) == ("rejected", _BEFORE_APPROVAL[perturbation])
        assert (ws / "a.txt").exists() and not (ws / "b.txt").exists()

    def test_pending_write_whose_target_changed_is_refused(self, governed):
        """Race between request and approval on the target itself: the
        pre-hash taken at the request no longer matches -> integrity
        failure, the external content survives, nothing is written."""
        ws = governed["workspace"]
        (ws / "a.txt").write_text("v1")
        pending = governed["router"].route_write(
            CONFIRM_CLIENT, "write", WriteContentParams(path="a.txt", content="v2"),
        )
        (ws / "a.txt").write_text("changed by someone else")
        result = _approve(governed, pending.request_id)
        assert (result.outcome, result.failure_class) == ("failed", "integrity")
        assert "target file changed" in (result.reason or "").lower()
        assert (ws / "a.txt").read_text() == "changed by someone else"

    # -- request -> poll -----------------------------------------------------

    @pytest.mark.parametrize("perturbation", ["revoke", "vacate", "deactivate"])
    def test_poll_of_a_pending_write_after_perturbation(self, governed, perturbation):
        (governed["workspace"] / "a.txt").write_text("v1")
        pending = governed["router"].route_write(
            CONFIRM_CLIENT, "write", WriteContentParams(path="a.txt", content="v2"),
        )
        self._perturb(governed, "write", perturbation)
        poll = governed["router"].route_poll(CONFIRM_CLIENT, pending.request_id)
        assert (poll.outcome, poll.reason) == ("denied", _BETWEEN_PHASES[perturbation])

    def test_poll_of_a_pending_write_after_a_root_change(self, governed):
        """A root change applied the operator's way rejects the client's
        pending writes; the poll reports that terminal answer."""
        ws = governed["workspace"]
        (ws / "a.txt").write_text("v1")
        pending = governed["router"].route_write(
            CONFIRM_CLIENT, "write", WriteContentParams(path="a.txt", content="v2"),
        )
        (ws / "elsewhere").mkdir()
        service = governed["service"]
        service.apply_workspace_root_change_for_client(
            service.mk_store.get_client(CONFIRM_CLIENT), str(ws / "elsewhere"),
            actor="test", correlation_id=None,
        )
        poll = governed["router"].route_poll(CONFIRM_CLIENT, pending.request_id)
        assert (poll.outcome, poll.reason) == ("rejected", "rejected_workspace_change")
        assert (ws / "a.txt").read_text() == "v1"

    @pytest.mark.parametrize("perturbation", ["revoke", "vacate", "deactivate"])
    def test_poll_of_a_session_request_after_perturbation(self, governed, perturbation):
        GovernanceTooling(governed["governance_db"]).set_grant(
            CONFIRM_CLIENT, "file_access", "read", "session", actor="test",
        )
        (governed["workspace"] / "a.txt").write_text("v1")
        first = governed["router"].route_read(
            CONFIRM_CLIENT, "read_preview", ReadPreviewParams(path="a.txt", lines=5),
        )
        assert first.outcome == "session_required"
        self._perturb(governed, "read", perturbation)
        poll = governed["router"].route_poll(CONFIRM_CLIENT, f"session:{CONFIRM_CLIENT}")
        assert (poll.outcome, poll.reason) == ("denied", _BETWEEN_PHASES[perturbation])

    # -- AC8: refused calls create no record ---------------------------------

    @pytest.mark.parametrize(
        "path, token",
        [("missing.txt", "file_not_found"), ("../outside.txt", "workspace_boundary_violation")],
    )
    def test_containment_refusal_creates_no_record(self, governed, path, token):
        GovernanceTooling(governed["governance_db"]).set_grant(
            CONFIRM_CLIENT, "file_access", "read", "session", actor="test",
        )
        read = governed["router"].route_read(
            CONFIRM_CLIENT, "read_preview", ReadPreviewParams(path=path, lines=5),
        )
        delete = governed["router"].route_write(CONFIRM_CLIENT, "delete", DeleteParams(path=path))
        for result in (read, delete):
            assert result.outcome == "denied"
            assert (result.reason or "").startswith(token)
        assert self._records(governed) == (0, None)
