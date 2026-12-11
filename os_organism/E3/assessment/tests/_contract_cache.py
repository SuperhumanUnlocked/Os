"""One Method-v2 contract per test module.

`method_v2.execution_contract()` takes no arguments and rebuilds the whole task
catalog on every call (eight times per `run_method_v2`, plus every
`plan_identity()`). A module that only *uses* the contract imports both
fixtures below; its calls then get a deep copy of one contract built by the real
function, and `context_tasks()` the one frozen tuple.

Not for a module that changes a contract input or proves a refusal: those stay
on the real path. Two guards keep that rule honest, each rebuilding the contract
with the real functions and failing on any difference:

* after each test that was served the cached contract or context, while its
  monkeypatches are still in place, if it rebound anything in a module the
  contract reads (a test that rebinds an input but never asks for the contract
  is not hidden by the cache);
* at module teardown, always, for a change that outlived its test.

Imported for its fixtures, not a conftest: a conftest change plans GLOBAL.
"""

from __future__ import annotations

import copy
import sys

import pytest

from os_organism.E3.assessment import method_v2, method_v2_runner

_BINDING_SITES = (method_v2, method_v2_runner)
_REAL_CONTRACT = method_v2.execution_contract
_REAL_CONTEXT = method_v2.context_tasks
_OWN = {(method_v2.__name__, "execution_contract"), (method_v2.__name__, "context_tasks")}

# The modules `execution_contract()` reads, directly or through the task builders.
_WATCHED = frozenset(f"os_organism.E3.assessment.{name}" for name in (
    "method_v2", "method_v2_screen", "inventory", "contracts", "catalog_engine"))
_WATCHED_PREFIX = "os_organism.E3.assessment.instruments."


def _bindings() -> dict[tuple[str, str], object]:
    return {(name, attr): value
            for name, module in list(sys.modules.items())
            if module is not None and (name in _WATCHED or name.startswith(_WATCHED_PREFIX))
            for attr, value in list(vars(module).items())}


def _fresh_contract() -> dict:
    """The real contract from the real catalog, whatever this module has patched."""
    patched = method_v2.context_tasks
    method_v2.context_tasks = _REAL_CONTEXT
    try:
        return _REAL_CONTRACT()
    finally:
        method_v2.context_tasks = patched


@pytest.fixture(scope="module")
def frozen_method_contract():
    """(contract, context tasks, bindings) from the real functions; checked again at teardown."""
    contract = _REAL_CONTRACT()
    context = _REAL_CONTEXT()
    yield contract, context, _bindings()
    assert _fresh_contract() == contract, (
        "a test in this module changed a Method-v2 contract input; "
        "move it to a module on the real path"
    )


@pytest.fixture(autouse=True)
def cached_method_contract(frozen_method_contract, monkeypatch):
    contract, context, baseline = frozen_method_contract
    served = []

    def execution_contract() -> dict:
        served.append("execution_contract")
        return copy.deepcopy(contract)

    def context_tasks():
        served.append("context_tasks")
        return context

    for module in _BINDING_SITES:
        monkeypatch.setattr(module, "execution_contract", execution_contract)
        monkeypatch.setattr(module, "context_tasks", context_tasks)
    yield
    if not served:
        return
    rebound = sorted(f"{name}.{attr}" for (name, attr), value in _bindings().items()
                     if (name, attr) in baseline and baseline[name, attr] is not value
                     and (name, attr) not in _OWN)
    if rebound:
        assert _fresh_contract() == contract, (
            f"this test rebound {rebound} and the Method-v2 contract moved; "
            "the cached contract would hide that, so the test belongs on the real path"
        )
