"""ExecutorRegistry: an in-memory action -> executor map, and nothing else.

A dumb container (PL R1-R3, BL-165 AP-2). No catalog lookup, no defaults, no
auto-population, no policy: whoever composes the system registers executors
explicitly (AP-3). An executor is registered and unregistered as a unit --
all of its actions together -- so the map can never hold half an executor.
"""

from __future__ import annotations

from os_organism.EC.contracts.execution import Executor


class ExecutorRegistrationError(ValueError):
    """A register() call that would leave the map inconsistent."""


class UnknownActionError(LookupError):
    """get()/unregister() for an action no executor serves."""


class ExecutorRegistry:
    """Maps each action to the one executor that serves it."""

    def __init__(self) -> None:
        self._by_action: dict[str, Executor] = {}
        self._executors: list[Executor] = []

    def register(self, executor: Executor) -> None:
        """Register ``executor`` for every action it declares.

        Refused (map unchanged) when it is not an ``Executor``, its cluster is
        blank, its ``actions`` is not a non-empty frozenset of non-blank
        strings, or any of its actions is already served.
        """
        if not isinstance(executor, Executor):
            raise ExecutorRegistrationError(f"{executor!r} does not satisfy the Executor protocol")
        if not isinstance(executor.cluster, str) or not executor.cluster.strip():
            raise ExecutorRegistrationError(f"{executor!r}: cluster must be a non-empty string")
        actions = executor.actions
        if not isinstance(actions, frozenset) or not actions:
            raise ExecutorRegistrationError(f"{executor!r}: actions must be a non-empty frozenset")
        for action in actions:
            if not isinstance(action, str) or not action.strip():
                raise ExecutorRegistrationError(f"{executor!r}: blank or non-string action {action!r}")
        taken = sorted(a for a in actions if a in self._by_action)
        if taken:
            raise ExecutorRegistrationError(f"{executor!r}: action(s) already served: {taken}")
        for action in actions:
            self._by_action[action] = executor
        self._executors.append(executor)

    def get(self, action: str) -> Executor:
        """The executor serving ``action``."""
        try:
            return self._by_action[action]
        except KeyError:
            raise UnknownActionError(f"no executor serves action {action!r}") from None

    def unregister(self, action: str) -> Executor:
        """Remove the executor serving ``action`` -- with all of its actions --
        and return it."""
        executor = self.get(action)
        # Every binding to this executor, as registered -- not its current
        # `actions` attribute, which the object could have rebound since.
        # By identity throughout: two executors may compare equal.
        self._by_action = {a: e for a, e in self._by_action.items() if e is not executor}
        self._executors = [e for e in self._executors if e is not executor]
        return executor

    def actions(self) -> frozenset[str]:
        """Every action currently served."""
        return frozenset(self._by_action)

    def executors(self) -> tuple[Executor, ...]:
        """The registered executors, in registration order."""
        return tuple(self._executors)
