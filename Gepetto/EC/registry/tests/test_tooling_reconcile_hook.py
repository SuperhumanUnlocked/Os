# ---
# Header_Standard: "V1.4"
# Title: "RegistryTooling Reconcile-Trigger Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry.Tests"
# FilePath: "Gepetto/EC/registry/tests/test_tooling_reconcile_hook.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Trigger-seam contract (BL-050 AP-3, R14/D5/D10): every generator-relevant
#   sanctioned write fires the reconcile hook exactly once and returns its
#   result; irrelevant and no-op writes fire nothing; a raising hook is
#   surfaced as REGISTRY_COMMITTED_PROFILE_SYNC_FAILED with the row committed.
# DocID: "3b1b4c5d6e7f890123456789012ab3b1"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry", "Gepetto.EC.Profiles"]
# DependsOn: ["pip:pytest", "Gepetto.EC.Registry", "Gepetto.EC.Profiles"]
# ---
"""Trigger-seam contract for the five sanctioned generator-relevant writers.

What is pinned here is the *seam*, not a reconciler: a spy hook records the
`ProfileChange` it was handed and returns a canned `ProfileSyncResult`. There
is no reconciler to run yet — it is WO-3-B2 — and the whole point of R14 is
that the Registry can announce a committed change without knowing who
converges it.

Four properties, each with a way to get it wrong that this file exists to
catch:

  fires once, for the right writes   -- a per-row loop in `import_instances`
                                        would rebuild one client's release N
                                        times and publish N-1 states nobody
                                        ever wanted.
  does not fire otherwise            -- `update_status` is runtime lifecycle,
                                        not launch truth; and an idempotent
                                        ingest re-writes NULL over NULL on
                                        every unevidenced fact, which moves no
                                        revision and owes no reconcile.
  the result reaches the caller      -- unlike the snapshot hook beside it,
                                        this one is *surfaced* (AC11). A
                                        swallowed sync failure is an operator
                                        who never learns the device is stale.
  a raise is not a failed write      -- the EC row is committed before the
                                        hook runs. An exception escaping here
                                        would report a successful write as a
                                        failure and invite a rollback that D10
                                        forbids.

Pure in-memory: a real RegistryStore on tmp_path, a spy for the hook, no MK
and no device.
"""
from __future__ import annotations

import pytest

from Gepetto.EC.profiles.contracts import (
    ClientSyncStatus,
    ProfileChange,
    ProfileSyncResult,
    ProfileSyncStatus,
    ProfileWriteOp,
    ReconcileHook,
)
from Gepetto.EC.registry.launch_schema import GENERATOR_RELEVANT_PROFILE_FIELDS
from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.EC.registry.store import RegistryStore
from Gepetto.EC.registry.test_support import apply_registry_migrations
from Gepetto.EC.registry.tooling import (
    RegistryTooling,
    _clients,
    _relevant_row_surface,
)

_SYNCED = ProfileSyncResult(
    status=ProfileSyncStatus.SYNCED,
    per_client={"internal_2": ClientSyncStatus.ACTIVATED},
)


class _Spy:
    """Records every change it is handed and answers SYNCED."""

    def __init__(self, result: ProfileSyncResult = _SYNCED) -> None:
        self.changes: list[ProfileChange] = []
        self._result = result

    def __call__(self, change: ProfileChange) -> ProfileSyncResult:
        self.changes.append(change)
        return self._result

    @property
    def only(self) -> ProfileChange:
        assert len(self.changes) == 1, (
            f"expected exactly one reconcile call, got {len(self.changes)}"
        )
        return self.changes[0]


def _inst(i: int, *, client_id: str = "internal_2", **over) -> RuntimeInstance:
    fields = dict(
        runtime_profile_id=f"vllm-test-{i}",
        model_id=f"model-{i}",
        runtime="vllm",
        device="spark",
        last_updated="2020-01-01T00:00:00+00:00",
        registered_at="2020-01-01T00:00:00+00:00",
        client_id=client_id,
        model_display_name=f"Display {i}",
        worker_status="supported",
    )
    fields.update(over)
    return RuntimeInstance(**fields)


def _store(tmp_path):
    db = tmp_path / "registry.db"
    apply_registry_migrations(db)
    return RegistryStore(db)


class TestFiresForRelevantWrites:
    """Each of the five sanctioned writers announces its committed change."""

    def test_add_announces_the_new_client_only(self, tmp_path):
        spy = _Spy()
        with _store(tmp_path) as store:
            result = RegistryTooling(store, reconcile_hook=spy).add_instance(
                _inst(0)
            )
        change = spy.only
        assert change.op is ProfileWriteOp.ADD
        assert change.profile_ids == ("vllm-test-0",)
        # D5: ADD owes a release to the gaining client and to nobody else.
        assert change.old_clients == frozenset()
        assert change.new_clients == frozenset({"internal_2"})
        assert result.committed is True
        assert result.sync is _SYNCED

    def test_update_announces_only_the_fields_that_moved(self, tmp_path):
        spy = _Spy()
        with _store(tmp_path) as store:
            tooling = RegistryTooling(store, reconcile_hook=spy)
            tooling.add_instance(_inst(0))
            spy.changes.clear()
            tooling.update_instance("vllm-test-0", dtype="bfloat16")
        change = spy.only
        assert change.op is ProfileWriteOp.UPDATE
        assert change.written_fields == frozenset({"dtype"})
        assert change.old_clients == change.new_clients == frozenset({"internal_2"})

    def test_client_move_fires_on_placement_alone(self, tmp_path):
        """The losing client needs a release without the profile just as much
        as the gaining one needs a release with it (D5: UPDATE -> old u new).

        `client_id` is not a generator-relevant field -- it is a target
        dimension and must not move `profile_revision` (R21) -- so a
        content-only trigger fires nothing here while two clients sit on
        stale releases. This is the case that makes `old_clients` and
        `new_clients` two fields instead of one.
        """
        spy = _Spy()
        with _store(tmp_path) as store:
            tooling = RegistryTooling(store, reconcile_hook=spy)
            tooling.add_instance(_inst(0, client_id="internal_0"))
            spy.changes.clear()
            tooling.update_instance("vllm-test-0", client_id="internal_2")
        change = spy.only
        assert change.old_clients == frozenset({"internal_0"})
        assert change.new_clients == frozenset({"internal_2"})
        assert change.clients == frozenset({"internal_0", "internal_2"})
        # Content did not move; placement did, and that is the whole ground.
        assert change.written_fields == frozenset()
        assert change.moved_client is True
        assert change.owes_reconciliation is True

    def test_delete_announces_the_losing_client_and_the_whole_surface(
        self, tmp_path
    ):
        spy = _Spy()
        with _store(tmp_path) as store:
            tooling = RegistryTooling(store, reconcile_hook=spy)
            tooling.add_instance(_inst(0))
            spy.changes.clear()
            result = tooling.delete_instance("vllm-test-0")
        change = spy.only
        assert change.op is ProfileWriteOp.DELETE
        assert change.old_clients == frozenset({"internal_2"})
        assert change.new_clients == frozenset()
        assert change.written_fields == frozenset(GENERATOR_RELEVANT_PROFILE_FIELDS)
        assert result.committed is True

    def test_bounds_facade_fires_the_trigger(self, tmp_path):
        """M3's reason for existing: all five bounds columns are
        generator-relevant, and before the facade a bounds write moved a
        profile's revision with nothing downstream hearing about it."""
        spy = _Spy()
        with _store(tmp_path) as store:
            tooling = RegistryTooling(store, reconcile_hook=spy)
            tooling.add_instance(_inst(0))
            spy.changes.clear()
            result = tooling.update_runtime_bounds(
                "vllm-test-0", context_max_technical=40960, context_ui_max=32768
            )
        change = spy.only
        assert change.op is ProfileWriteOp.UPDATE
        assert change.written_fields == frozenset(
            {"context_max_technical", "context_ui_max"}
        )
        assert result.committed is True
        assert result.sync is _SYNCED

    def test_import_fires_exactly_once_for_the_whole_batch(self, tmp_path):
        spy = _Spy()
        with _store(tmp_path) as store:
            result = RegistryTooling(store, reconcile_hook=spy).import_instances(
                [_inst(0), _inst(1), _inst(2)]
            )
        change = spy.only  # one call, not three
        assert change.op is ProfileWriteOp.IMPORT
        assert change.profile_ids == ("vllm-test-0", "vllm-test-1", "vllm-test-2")
        assert result.profile_ids == change.profile_ids

    def test_import_announces_the_clients_it_cleared_away(self, tmp_path):
        """A row dropped by a clearing import owes its client a release
        without it, exactly as a delete does — and after the DELETE there is
        no way left to find out who that was."""
        spy = _Spy()
        with _store(tmp_path) as store:
            tooling = RegistryTooling(store, reconcile_hook=spy)
            tooling.add_instance(_inst(9, client_id="internal_0"))
            spy.changes.clear()
            result = tooling.import_instances([_inst(0, client_id="internal_2")])
        change = spy.only
        assert change.old_clients == frozenset({"internal_0"})
        assert change.new_clients == frozenset({"internal_2"})
        assert result.cleared == 1


class TestDoesNotFire:
    """Writes that owe no reconciliation announce nothing, and say so."""

    def test_no_hook_wired_is_a_clean_none(self, tmp_path):
        with _store(tmp_path) as store:
            result = RegistryTooling(store).add_instance(_inst(0))
        # None, not UNCHANGED: nobody was asked, so nothing may be claimed.
        assert result.sync is None
        assert result.committed is True

    def test_update_status_is_not_a_trigger(self, tmp_path):
        """Runtime lifecycle is not launch truth: `update_status` writes no
        generator-relevant column, and it is not a tooling writer at all."""
        spy = _Spy()
        with _store(tmp_path) as store:
            RegistryTooling(store, reconcile_hook=spy).add_instance(
                _inst(0, endpoint="http://spark:8001/v1")
            )
            spy.changes.clear()
            # OFF -> LOADING is the legal first transition; the point is that
            # a lifecycle write of any kind is not a launch-truth write.
            store.update_status("vllm-test-0", "LOADING")
        assert spy.changes == []

    def test_irrelevant_only_patch_does_not_fire(self, tmp_path):
        """`model_display_name` is sedcard prose. It moves no revision, so a
        release built before it and after it would be byte-identical."""
        spy = _Spy()
        with _store(tmp_path) as store:
            tooling = RegistryTooling(store, reconcile_hook=spy)
            tooling.add_instance(_inst(0))
            spy.changes.clear()
            result = tooling.update_instance("vllm-test-0", model_display_name="New")
        assert spy.changes == []
        assert result.committed is True
        assert result.sync is None

    def test_relevant_null_to_null_no_op_does_not_fire(self, tmp_path):
        """The case an idempotent ingest produces on every unevidenced fact:
        a generator-relevant column re-written with the NULL it already holds.
        Patch keys alone would fire here; only a diff gets it right."""
        spy = _Spy()
        with _store(tmp_path) as store:
            tooling = RegistryTooling(store, reconcile_hook=spy)
            tooling.add_instance(_inst(0, chat_template=None))
            spy.changes.clear()
            result = tooling.update_instance("vllm-test-0", chat_template=None)
        assert spy.changes == []
        assert result.committed is True
        assert result.sync is None

    def test_relevant_same_value_rewrite_does_not_fire(self, tmp_path):
        spy = _Spy()
        with _store(tmp_path) as store:
            tooling = RegistryTooling(store, reconcile_hook=spy)
            tooling.add_instance(_inst(0, dtype="bfloat16"))
            spy.changes.clear()
            tooling.update_instance("vllm-test-0", dtype="bfloat16")
        assert spy.changes == []

    def test_bounds_no_op_does_not_fire(self, tmp_path):
        spy = _Spy()
        with _store(tmp_path) as store:
            tooling = RegistryTooling(store, reconcile_hook=spy)
            tooling.add_instance(_inst(0, context_ui_max=32768))
            spy.changes.clear()
            result = tooling.update_runtime_bounds(
                "vllm-test-0", context_ui_max=32768
            )
        assert spy.changes == []
        assert result.committed is True

    def test_missing_row_fires_nothing_and_commits_nothing(self, tmp_path):
        spy = _Spy()
        with _store(tmp_path) as store:
            tooling = RegistryTooling(store, reconcile_hook=spy)
            assert tooling.update_instance("nope", dtype="bfloat16").committed is False
            assert tooling.delete_instance("nope").committed is False
            assert tooling.update_runtime_bounds("nope", context_ui_max=8).committed is False
        assert spy.changes == []

    def test_empty_import_fires_nothing(self, tmp_path):
        spy = _Spy()
        with _store(tmp_path) as store:
            result = RegistryTooling(store, reconcile_hook=spy).import_instances([])
        assert spy.changes == []
        assert result.committed is True
        assert result.profile_ids == ()


class TestFailureIsSurfacedNotRaised:
    """AC11 / D10: the EC commit stands, and the operator hears both halves."""

    def test_raising_hook_leaves_the_row_committed(self, tmp_path):
        def boom(change: ProfileChange) -> ProfileSyncResult:
            raise RuntimeError("agent unreachable")

        with _store(tmp_path) as store:
            tooling = RegistryTooling(store, reconcile_hook=boom)
            result = tooling.add_instance(_inst(0))
            # The write survived the sync failure -- that is the whole rule.
            assert store.get_instance("vllm-test-0") is not None

        assert result.committed is True
        assert result.sync is not None
        assert (
            result.sync.status
            is ProfileSyncStatus.REGISTRY_COMMITTED_PROFILE_SYNC_FAILED
        )
        assert result.sync.per_client == {"internal_2": ClientSyncStatus.FAILED}
        assert "committed" in result.sync.message
        assert "agent unreachable" in result.sync.message
        assert result.sync.ok is False

    def test_raising_hook_does_not_disturb_the_snapshot_hook(self, tmp_path):
        """The two hooks have different failure contracts and must not be able
        to break each other. Snapshot runs first and is already done."""
        events: list[str] = []

        def boom(change: ProfileChange) -> ProfileSyncResult:
            raise RuntimeError("agent unreachable")

        with _store(tmp_path) as store:
            RegistryTooling(
                store, snapshot_hook=events.append, reconcile_hook=boom
            ).add_instance(_inst(0))
        assert events == ["add_instance"]

    def test_failing_snapshot_hook_does_not_stop_the_trigger(self, tmp_path):
        """And the other direction: a swallowed snapshot failure must not eat
        the reconcile call that follows it."""
        spy = _Spy()

        def boom(_operation: str) -> None:
            raise RuntimeError("snapshot disk full")

        with _store(tmp_path) as store:
            result = RegistryTooling(
                store, snapshot_hook=boom, reconcile_hook=spy
            ).add_instance(_inst(0))
        assert spy.only.op is ProfileWriteOp.ADD
        assert result.sync is _SYNCED

    def test_a_reported_sync_failure_is_returned_verbatim(self, tmp_path):
        """A hook that answers FAILED (rather than raising) is the normal
        path, and its answer must reach the caller unchanged."""
        answer = ProfileSyncResult(
            status=ProfileSyncStatus.DEGRADED,
            per_client={"internal_2": ClientSyncStatus.ACTIVATION_UNVERIFIED},
            message="ssh timed out after activate.sh started",
        )
        with _store(tmp_path) as store:
            result = RegistryTooling(
                store, reconcile_hook=_Spy(answer)
            ).add_instance(_inst(0))
        assert result.sync is answer
        assert result.sync.ok is False
        assert result.committed is True


class TestWrittenFields:
    """`written_fields` is the trigger predicate; if it drifts, so does every
    decision made from it."""

    def test_row_surface_is_exactly_the_generator_relevant_set(self):
        """`_relevant_row_surface` filters by `hasattr`, so a generator-relevant
        field that is not a RuntimeInstance attribute would be silently
        dropped from every ADD and DELETE announcement. Nothing else in the
        system would notice; this does."""
        assert _relevant_row_surface(_inst(0)) == frozenset(
            GENERATOR_RELEVANT_PROFILE_FIELDS
        )

    def test_a_fired_change_never_carries_an_empty_field_set(self, tmp_path):
        spy = _Spy()
        with _store(tmp_path) as store:
            tooling = RegistryTooling(store, reconcile_hook=spy)
            tooling.add_instance(_inst(0))
            tooling.update_instance("vllm-test-0", dtype="bfloat16")
            tooling.update_runtime_bounds("vllm-test-0", context_ui_max=4096)
            tooling.delete_instance("vllm-test-0")
            tooling.import_instances([_inst(1)])
        assert len(spy.changes) == 5
        assert all(change.written_fields for change in spy.changes)

    def test_mixed_patch_reports_only_the_relevant_half(self, tmp_path):
        spy = _Spy()
        with _store(tmp_path) as store:
            tooling = RegistryTooling(store, reconcile_hook=spy)
            tooling.add_instance(_inst(0))
            spy.changes.clear()
            tooling.update_instance(
                "vllm-test-0", dtype="float16", model_display_name="New", notes="n"
            )
        assert spy.only.written_fields == frozenset({"dtype"})


class TestContractsVocabulary:
    """The seam's own types, exercised through the shapes the writers build."""

    def test_spy_satisfies_the_protocol(self):
        assert isinstance(_Spy(), ReconcileHook)

    @pytest.mark.parametrize(
        "status, ok",
        [
            (ProfileSyncStatus.SYNCED, True),
            (ProfileSyncStatus.UNCHANGED, True),
            # Not converged: a mutation may have happened and could not be
            # confirmed. Counting it as success is how an unverified
            # activation becomes an unnoticed one (R25).
            (ProfileSyncStatus.ACTIVATION_UNVERIFIED, False),
            (ProfileSyncStatus.DEGRADED, False),
            (ProfileSyncStatus.FAILED, False),
            (ProfileSyncStatus.REGISTRY_COMMITTED_PROFILE_SYNC_FAILED, False),
        ],
    )
    def test_ok_is_true_only_for_converged_statuses(self, status, ok):
        assert ProfileSyncResult(status).ok is ok

    def test_per_client_cannot_be_edited_after_the_fact(self):
        result = ProfileSyncResult(
            ProfileSyncStatus.SYNCED, {"internal_2": ClientSyncStatus.UNCHANGED}
        )
        with pytest.raises(TypeError):
            result.per_client["internal_0"] = ClientSyncStatus.FAILED

    def test_per_client_defaults_to_an_empty_mapping(self):
        assert dict(ProfileSyncResult(ProfileSyncStatus.SYNCED).per_client) == {}

    def test_null_client_id_is_on_neither_side_of_a_change(self):
        """A row with no client has no deployment target, so it must not land
        in `clients` — a reconciler iterating that set would go looking for a
        binding that cannot exist.

        Exercised as a unit rather than through a write: `client_id` is NOT
        NULL in the schema, so the guard covers the dataclass's `Optional`
        typing and `_validate_client_fk`'s own None branch, not a row the DB
        would accept.
        """
        assert _clients(None, "internal_2", None) == frozenset({"internal_2"})
        assert _clients() == frozenset()

    def test_a_change_that_alters_nothing_owes_nothing(self):
        unchanged = ProfileChange(
            op=ProfileWriteOp.UPDATE,
            profile_ids=("p",),
            old_clients=frozenset({"internal_2"}),
            new_clients=frozenset({"internal_2"}),
            written_fields=frozenset(),
        )
        assert unchanged.owes_reconciliation is False
        assert unchanged.moved_client is False
