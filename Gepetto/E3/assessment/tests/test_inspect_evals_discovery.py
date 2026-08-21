# ---
# Header_Standard: "V1.4"
# Title: "Inspect Extension Discovery Regression"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.E3.AssessmentInspectEvalsDiscoveryTests"
# FilePath: "Gepetto/E3/assessment/tests/test_inspect_evals_discovery.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Offline proof that Inspect discovers the installed base inspect-evals catalog."
# DocID: "bl132-ap5-inspect-evals-discovery-v1"
# Visibility: "Visible"
# Calls: []
# DependsOn: ["pip:pytest", "pip:inspect-ai", "pip:inspect-evals"]
# ---

"""Durable regression for the Inspect extension/discovery contract (BL-132 AP-5).

What this protects
------------------
Inspect activates an external eval catalog through a single mechanism: a
setuptools entry point in the ``inspect_ai`` group whose module populates
Inspect's registry on import. Base ``inspect-evals`` is the first such catalog
Gepetto ships. If that entry point disappears, is renamed, or stops registering
tasks, every downstream consumer of external evals breaks -- and it breaks
silently, because nothing else imports ``inspect_evals`` directly.

What this deliberately does NOT assert
--------------------------------------
The catalog *content*. The registered task count and the membership of the
catalog are upstream inventory that moves on every inspect-evals release; the
durable contract is "the extension activates and registers a non-empty catalog
of correctly namespaced tasks", not "there are exactly N tasks".

Offline by construction
-----------------------
Nothing here constructs a Task, fetches a dataset, calls a model or a scorer, or
touches the network. Task *definitions* resolve from the registry without
external data; task *construction* eagerly materialises its dataset, which is the
lazy boundary this module stays on the safe side of.
"""

from __future__ import annotations

import importlib.metadata as importlib_metadata

import pytest

ENTRY_POINT_GROUP = "inspect_ai"
ENTRY_POINT_NAME = "inspect_evals"
TASK_NAMESPACE = "inspect_evals/"


def _extension_entry_point():
    """The single entry point through which Inspect activates inspect-evals."""
    eps = importlib_metadata.entry_points().select(group=ENTRY_POINT_GROUP)
    for ep in eps:
        if ep.name == ENTRY_POINT_NAME:
            return ep
    return None


@pytest.fixture(scope="module")
def registered_tasks():
    """Task registry entries after activating the inspect-evals extension.

    Activation is exactly what Inspect does: load the entry point's module, whose
    import side effect registers the packaged tasks.
    """
    ep = _extension_entry_point()
    assert ep is not None, "inspect-evals entry point missing before activation"
    ep.load()

    from inspect_ai._util.registry import registry_find, registry_info

    tasks = registry_find(lambda info: info.type == "task")
    return {registry_info(task).name: task for task in tasks}


def test_inspect_evals_is_installed():
    """Base inspect-evals is present in the canonical environment."""
    version = importlib_metadata.version("inspect-evals")
    assert version, "inspect-evals reports an empty version"


def test_inspect_ai_entry_point_for_inspect_evals_exists():
    """The extension is published under the group Inspect reads."""
    ep = _extension_entry_point()
    assert ep is not None, (
        f"no '{ENTRY_POINT_NAME}' entry point in group '{ENTRY_POINT_GROUP}'; "
        "Inspect cannot activate the external eval catalog"
    )
    assert ep.value.startswith("inspect_evals"), (
        f"entry point resolves outside inspect_evals: {ep.value}"
    )
    dist = ep.dist.name if ep.dist else None
    assert dist and dist.replace("-", "_") == "inspect_evals", (
        f"entry point provided by unexpected distribution: {dist}"
    )


def test_extension_registers_a_non_empty_catalog(registered_tasks):
    """Activation populates Inspect's registry with inspect-evals tasks.

    Asserts non-emptiness, not a count: the catalog size is upstream inventory.
    """
    namespaced = [n for n in registered_tasks if n.startswith(TASK_NAMESPACE)]
    assert namespaced, (
        "the inspect-evals extension activated but registered no "
        f"'{TASK_NAMESPACE}' tasks"
    )


def test_registered_tasks_use_the_expected_namespace(registered_tasks):
    """Every registered inspect-evals task is namespaced, so it cannot collide
    with a Gepetto-defined task of the same bare name."""
    namespaced = [n for n in registered_tasks if n.startswith(TASK_NAMESPACE)]
    for name in namespaced:
        suffix = name[len(TASK_NAMESPACE):]
        assert suffix, f"task registered with an empty name: {name!r}"
        assert "/" not in suffix, f"unexpected nested namespace: {name!r}"


def test_a_known_task_resolves_to_a_callable_without_construction(registered_tasks):
    """A catalog entry resolves to a callable definition offline.

    Resolution only -- the task is never called, so no dataset is materialised.
    """
    namespaced = sorted(n for n in registered_tasks if n.startswith(TASK_NAMESPACE))
    assert namespaced, "no namespaced tasks to resolve"

    name = "inspect_evals/gsm8k" if "inspect_evals/gsm8k" in registered_tasks else namespaced[0]
    task = registered_tasks[name]

    assert callable(task), f"registry entry {name!r} is not callable"
    assert getattr(task, "__module__", "").startswith("inspect_evals"), (
        f"{name!r} resolves outside the inspect_evals package: "
        f"{getattr(task, '__module__', None)}"
    )
