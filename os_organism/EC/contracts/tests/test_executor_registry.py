"""ExecutorRegistry: an in-memory action -> executor map with dummy executors.
Covers registration, lookup, removal and every refusal path."""

from __future__ import annotations

import pytest

from os_organism.EC.contracts.execution import (
    Confinement,
    ExecutionResult,
    PreparedExecution,
)
from os_organism.EC.contracts.executor_registry import (
    ExecutorRegistrationError,
    ExecutorRegistry,
    UnknownActionError,
)


class _Dummy:
    confinement = Confinement(workspace_bound=True, timeout_s=None, kills_tree=False)

    def __init__(self, actions, cluster: str = "file_access") -> None:
        self.cluster = cluster
        self.actions = actions

    def prepare(self, scope, params, *, action):  # pragma: no cover - shape only
        raise NotImplementedError

    def execute(self, prepared: PreparedExecution) -> ExecutionResult:
        return ExecutionResult(outcome="success")

    def __repr__(self) -> str:
        return f"_Dummy({self.actions!r})"


class _EqualDummy(_Dummy):
    """Every instance compares equal to every other -- an `==`-based removal
    would drop the wrong executor; the registry must remove by identity."""

    def __eq__(self, other: object) -> bool:
        return True

    __hash__ = object.__hash__


def test_register_maps_every_declared_action() -> None:
    reg = ExecutorRegistry()
    reads, writes = _Dummy(frozenset({"read", "stat"})), _Dummy(frozenset({"write"}))
    reg.register(reads)
    reg.register(writes)
    assert reg.get("read") is reads and reg.get("stat") is reads and reg.get("write") is writes
    assert reg.actions() == {"read", "stat", "write"}
    assert reg.executors() == (reads, writes)


def test_duplicate_action_is_refused_and_leaves_the_map_unchanged() -> None:
    reg = ExecutorRegistry()
    first = _Dummy(frozenset({"read"}))
    reg.register(first)
    with pytest.raises(ExecutorRegistrationError, match="already served"):
        reg.register(_Dummy(frozenset({"stat", "read"})))
    assert reg.actions() == {"read"} and reg.executors() == (first,)


def test_registering_the_same_executor_twice_is_refused() -> None:
    reg = ExecutorRegistry()
    one = _Dummy(frozenset({"read"}))
    reg.register(one)
    with pytest.raises(ExecutorRegistrationError):
        reg.register(one)


class _NoExecute:
    cluster = "file_access"
    actions = frozenset({"read"})


# Registration refusals: one malformed executor per row.
_REGISTRATION_REFUSALS = [
    pytest.param(lambda: _Dummy(frozenset()), "actions", id="actions-empty"),
    pytest.param(lambda: _Dummy({"read"}), "actions", id="actions-set"),
    pytest.param(lambda: _Dummy(("read",)), "actions", id="actions-tuple"),
    pytest.param(lambda: _Dummy(None), "actions", id="actions-none"),
    pytest.param(lambda: _Dummy(frozenset({"read", ""})), "action", id="action-empty"),
    pytest.param(lambda: _Dummy(frozenset({"read", "   "})), "action", id="action-blank"),
    pytest.param(lambda: _Dummy(frozenset({"read", 3})), "action", id="action-non-string"),
    pytest.param(lambda: _Dummy(frozenset({"read"}), cluster=""), "cluster", id="cluster-empty"),
    pytest.param(lambda: _Dummy(frozenset({"read"}), cluster="  "), "cluster", id="cluster-blank"),
    pytest.param(lambda: _Dummy(frozenset({"read"}), cluster=None), "cluster", id="cluster-none"),
    pytest.param(_NoExecute, "protocol", id="not-an-executor"),
]


@pytest.mark.tier_b
@pytest.mark.parametrize(("build", "refusal"), _REGISTRATION_REFUSALS)
def test_malformed_executor_is_refused(build, refusal) -> None:
    with pytest.raises(ExecutorRegistrationError, match=refusal):
        ExecutorRegistry().register(build())


def test_get_missing_action_raises() -> None:
    with pytest.raises(UnknownActionError, match="nope"):
        ExecutorRegistry().get("nope")


def test_unregister_removes_the_whole_executor() -> None:
    reg = ExecutorRegistry()
    reads, writes = _Dummy(frozenset({"read", "stat"})), _Dummy(frozenset({"write"}))
    reg.register(reads)
    reg.register(writes)
    assert reg.unregister("stat") is reads
    assert reg.actions() == {"write"} and reg.executors() == (writes,)
    with pytest.raises(UnknownActionError):
        reg.get("read")


def test_unregister_missing_action_raises() -> None:
    with pytest.raises(UnknownActionError):
        ExecutorRegistry().unregister("nope")


def test_unregister_uses_registered_bindings_not_a_rebound_attribute() -> None:
    reg = ExecutorRegistry()
    dummy = _Dummy(frozenset({"read", "stat"}))
    reg.register(dummy)
    dummy.actions = frozenset({"read"})  # rebound after registration
    reg.unregister("read")
    assert reg.actions() == frozenset()


def test_unregister_is_by_identity_for_equal_executors() -> None:
    reg = ExecutorRegistry()
    a = _EqualDummy(frozenset({"read"}))
    b = _EqualDummy(frozenset({"stat"}))
    reg.register(a)
    reg.register(b)
    reg.unregister("stat")
    assert reg.executors() == (a,) and reg.executors()[0] is a


def test_registry_is_not_auto_populated() -> None:
    """No catalog lookup, no defaults: a fresh registry serves nothing."""
    reg = ExecutorRegistry()
    for action in ("read", "write", "move", "edit"):
        with pytest.raises(UnknownActionError):
            reg.get(action)
