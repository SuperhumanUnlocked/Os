"""
Injection-contract tests for RegistryTooling's curation-snapshot hook (B3-3).

These assert only the *facade contract*: a durable-curated write fires the
injected hook exactly once, post-success, with the operation name; a no-op
write (missing profile) does not; a hook with no injection is a clean no-op;
and a failing hook never blocks the write (best-effort).

They use a spy hook, so they stay pure in-memory — no real snapshots, no
persistence spec resolution (the facade never resolves specs itself). The
producer + coalesce mechanics live in persistence/tests/test_snapshot.py.
"""
from __future__ import annotations

import pytest

from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.EC.registry.store import RegistryStore
from Gepetto.EC.registry.test_support import apply_registry_migrations
from Gepetto.EC.registry.tooling import RegistryTooling


def _inst(i: int) -> RuntimeInstance:
    return RuntimeInstance(
        runtime_profile_id=f"vllm-test-{i}",
        model_id=f"model-{i}",
        runtime="vllm",
        device="spark",
        last_updated="2020-01-01T00:00:00+00:00",
        registered_at="2020-01-01T00:00:00+00:00",
        client_id="internal",
        model_display_name=f"Display {i}",
        worker_status="supported",
    )


def _store(tmp_path):
    db = tmp_path / "registry.db"
    apply_registry_migrations(db)
    return RegistryStore(db)


class TestRegistryToolingSnapshotHook:
    """The hook is injected (never resolved by the facade) and fires
    best-effort, post-success, once per real durable-curated write.
    """

    @pytest.mark.parametrize(
        "operation", ["add_instance", "update_instance", "delete_instance", "import_instances"]
    )
    def test_a_real_write_fires_the_hook_once_and_a_no_op_does_not(self, tmp_path, operation):
        events: list[str] = []
        with _store(tmp_path) as store:
            t = RegistryTooling(store, snapshot_hook=events.append)
            if operation != "add_instance":
                t.add_instance(_inst(0))
                events.clear()
            # A missing profile is a no-op write -> no hook.
            no_op = {
                "update_instance": lambda: t.update_instance("does-not-exist", device="x"),
                "delete_instance": lambda: t.delete_instance("does-not-exist"),
            }.get(operation)
            if no_op is not None:
                no_op()
                assert events == []
            {
                "add_instance": lambda: t.add_instance(_inst(0)),
                "update_instance": lambda: t.update_instance("vllm-test-0", device="spark2"),
                "delete_instance": lambda: t.delete_instance("vllm-test-0"),
                "import_instances": lambda: t.import_instances([_inst(0), _inst(1)], clear_first=True),
            }[operation]()
        assert events == [operation]

    def test_no_hook_is_a_clean_noop(self, tmp_path):
        with _store(tmp_path) as store:
            RegistryTooling(store).add_instance(_inst(0))
            assert store.get_instance("vllm-test-0") is not None

    def test_hook_failure_does_not_block_write(self, tmp_path):
        def boom(operation: str) -> None:
            raise RuntimeError("snapshot blew up")

        with _store(tmp_path) as store:
            RegistryTooling(store, snapshot_hook=boom).add_instance(_inst(0))
            # The write committed despite the failing hook (best-effort).
            assert store.get_instance("vllm-test-0") is not None
