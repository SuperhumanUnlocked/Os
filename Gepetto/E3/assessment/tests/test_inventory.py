"""Task inventory identity, tool projection and the frozen catalog portfolio.

Tests marked `tier_b` protect shape/format only; the marker is inert until the gates declare it (then they run at integration only).
"""
from __future__ import annotations

import json
from dataclasses import replace

import pytest
from inspect_ai._util.registry import registry_params
from inspect_ai.util import registry_info

from Gepetto.E3.assessment import (
    INVENTORY_VERSION,
    AssessmentTask,
    ContractError,
    OutputMode,
    V1TaskInventory,
    canonical_json,
    catalog_portfolio_entries,
    private_task_entries,
    v2_task_inventory,
)
from Gepetto.E3.assessment.catalog_engine import (
    SPEC_FINGERPRINT_KEY,
    CatalogTaskSpec,
    catalog_assessment_task,
)
from Gepetto.E3.assessment.execution import AssessmentExecutionError
from Gepetto.E3.assessment.inspect_adapter import _project_tools, _task_solver
from Gepetto.E3.assessment.inventory import _FROZEN_CATALOG_PORTFOLIO


def private_inventory():
    """The private-only inventory, built locally from the real six entries.

    AP-8/1 retired `private_inventory()`. Nothing hands a private-only
    `V1TaskInventory` out any more, so a test that needs one assembles it from
    `private_task_entries()` -- still the actual entry definitions, never a
    fixture invented for the test.
    """
    return V1TaskInventory.create(
        version=INVENTORY_VERSION, entries=private_task_entries()
    )


def entry(task_id: str):
    return next(
        item for item in private_task_entries() if item.task.task_id == task_id
    )


def test_task_and_inventory_versions_change_identity():
    inventory = private_inventory()
    original = inventory.entries[0].task
    changed = AssessmentTask.create(
        task_id=original.task_id,
        task_version="1.0.1",
        dimension=original.dimension,
        inputs=dict(original.inputs),
        assets=dict(original.assets),
        expected=json.loads(canonical_json(original.expected)),
    )

    assert changed.task_identity != original.task_identity
    assert (
        V1TaskInventory.create(
            version="1.0.1", entries=inventory.entries
        ).inventory_identity
        != inventory.inventory_identity
    )


def test_context_prompt_specifies_stop_after_representation_and_binds_identity():
    assessed_task = entry("v1-context-distributed-facts").task
    prompt = assessed_task.inputs["prompt"]

    assert "release|cache_fraction|stop-after-N" in prompt
    assert assessed_task.expected == "RAVEN-17|0.72|stop-after-2"

    changed_prompt_task = AssessmentTask.create(
        task_id=assessed_task.task_id,
        task_version=assessed_task.task_version,
        dimension=assessed_task.dimension,
        inputs={
            **dict(assessed_task.inputs),
            "prompt": prompt.replace("stop-after-N", "stop_rule"),
        },
        assets=dict(assessed_task.assets),
        expected=assessed_task.expected,
    )
    assert changed_prompt_task.task_identity != assessed_task.task_identity


@pytest.mark.tier_b
def test_inventory_rejects_duplicate_tasks_and_incomplete_dimension_coverage():
    inventory = private_inventory()
    with pytest.raises(ContractError, match="task_id values must be unique"):
        V1TaskInventory.create(
            version="bad", entries=inventory.entries + (inventory.entries[0],)
        )
    with pytest.raises(ContractError, match="five V1 dimensions"):
        V1TaskInventory.create(version="bad", entries=inventory.entries[:-1])


@pytest.mark.tier_b
def test_tool_projection_uses_current_gepetto_schema_and_single_call_solver():
    assessed_task = entry("v1-tool-read-range-wire").task
    tools = _project_tools(assessed_task)

    assert [tool.name for tool in tools] == ["access_read", "access_read_range"]
    range_tool = tools[1]
    parameters = range_tool.parameters.model_dump(mode="json")
    assert parameters["required"] == ["path", "start", "end"]
    assert parameters["properties"]["start"]["type"] == "integer"
    # Exactly one tool-offering step, then a generation that may make a single call.
    solver = _task_solver(assessed_task)
    assert [registry_info(step).name for step in solver] == [
        "inspect_ai/use_tools",
        "inspect_ai/generate",
    ]
    assert registry_params(solver[0])["tool_choice"] == "auto"
    assert registry_params(solver[1]) == {"tool_calls": "single"}


@pytest.mark.tier_b
def test_unknown_or_executable_tool_mode_is_rejected_without_fallback():
    for assets, message in (
        (
            {"gepetto_tools": ["not_a_gepetto_tool"], "tool_mode": "single_call"},
            "unknown Gepetto tool",
        ),
        (
            {"gepetto_tools": ["access_read"], "tool_mode": "execute"},
            "single_call",
        ),
    ):
        assessed_task = AssessmentTask.create(
            task_id="invalid-tool-projection",
            task_version="1.0.0",
            dimension="tool_agent_capability",
            inputs={"prompt": "Use the supplied tool."},
            assets=assets,
            expected=None,
        )
        with pytest.raises(AssessmentExecutionError, match=message):
            _project_tools(assessed_task)


# --------------------------------------------------------------------------
# V2: output mode, the frozen catalog portfolio, and the version boundary
#
# Offline throughout. Building an entry is `CatalogTaskSpec` plus
# `catalog_assessment_task`, neither of which touches a dataset; only
# `construct()` does, and that is proven out-of-tree (see the WO-5-C report).
# --------------------------------------------------------------------------


# The identity the six-entry V1 inventory carried, and the identity every record
# in the committed active baseline is bound to. Recorded here as the version
# boundary: V2 moved it, so no V1 record binds to a V2 inventory.
V1_INVENTORY_IDENTITY = (
    "sha256:5f635ac3c73238c8f0944e787fbc7c21eddee7d7e0986b8d142ee954da23b9b6"
)


@pytest.mark.tier_b
def test_the_v2_inventory_no_longer_carries_the_v1_identity():
    """`output_mode` is identity-bearing, so V1 records cannot bind to V2."""
    assert INVENTORY_VERSION == "2.0.0"
    assert private_inventory().inventory_identity != V1_INVENTORY_IDENTITY
    assert v2_task_inventory().inventory_identity != V1_INVENTORY_IDENTITY


def test_output_mode_is_identity_bearing():
    """Two inventories differing only in one output mode are two inventories."""
    base = private_inventory()
    flipped = tuple(
        replace(
            item,
            output_mode=(
                OutputMode.STRUCTURED
                if item.output_mode is OutputMode.FREE
                else OutputMode.FREE
            ),
        )
        if index == 0
        else item
        for index, item in enumerate(base.entries)
    )
    moved = V1TaskInventory.create(version=INVENTORY_VERSION, entries=flipped)
    assert moved.inventory_identity != base.inventory_identity


@pytest.mark.tier_b
def test_an_invalid_output_mode_is_refused():
    with pytest.raises(ContractError, match="output_mode"):
        replace(private_task_entries()[0], output_mode="free")


@pytest.mark.tier_b
def test_requires_inspect_evals_is_derived_from_the_admitted_entries():
    """Hard-coded `False` before V2; now it answers from the entries themselves."""
    assert private_inventory().requires_inspect_evals is False
    assert v2_task_inventory().requires_inspect_evals is True
    assert private_inventory().to_dict()["requires_inspect_evals"] is False
    assert v2_task_inventory().to_dict()["requires_inspect_evals"] is True


@pytest.mark.tier_b
def test_the_frozen_portfolio_is_identical_across_two_builds():
    """Every frozen entry is a pure function of the literal, with no measurement.

    Two builds must agree on the spec fingerprint and on the task identity, which
    is what makes the portfolio a freeze rather than a reading of the installation.
    """
    first = catalog_portfolio_entries()
    second = catalog_portfolio_entries()
    assert [item.task.task_identity for item in first] == [
        item.task.task_identity for item in second
    ]
    assert [item.task.inputs[SPEC_FINGERPRINT_KEY] for item in first] == [
        item.task.inputs[SPEC_FINGERPRINT_KEY] for item in second
    ]
    assert v2_task_inventory().inventory_identity == (
        v2_task_inventory().inventory_identity
    )


@pytest.mark.parametrize(
    "field, value",
    [
        ("upstream_dataset_revision", "0" * 40),
        ("choice_order_seed", 99),
        ("materialized_dataset_digest", "sha256:" + "ab" * 32),
        ("limit", 11),
        ("epochs", 2),
        ("seed", 1735),
        ("shuffle", True),
        (
            "params",
            {
                "cot": False,
                "epochs": 1,
                "high_level_domain": None,
                "subdomain": None,
            },
        ),
    ],
)
def test_inventory_identity_moves_when_any_frozen_spec_field_moves(field, value):
    """Every pinned spec field reaches `inventory_identity` through the task.

    A spec field that does not move the inventory is a field a selected baseline
    would not be bound to -- the run could change underneath the record.
    """
    frozen = _FROZEN_CATALOG_PORTFOLIO[0]
    base_spec = CatalogTaskSpec(
        inspect_evals_version=frozen.inspect_evals_version,
        task_name=frozen.task_name,
        task_version=frozen.task_version,
        upstream_dataset_revision=frozen.upstream_dataset_revision,
        choice_order_seed=frozen.choice_order_seed,
        materialized_dataset_digest=frozen.materialized_dataset_digest,
        params=frozen.params,
        limit=10,
        epochs=1,
        seed=1734,
        shuffle=frozen.shuffle,
    )
    moved_spec = replace(base_spec, **{field: value})
    assert moved_spec.fingerprint() != base_spec.fingerprint()

    entries = v2_task_inventory().entries
    index = next(
        position
        for position, item in enumerate(entries)
        if item.task.task_id == frozen.task_name
    )
    moved_entry = replace(
        entries[index],
        task=catalog_assessment_task(moved_spec, dimension=frozen.dimension),
    )
    moved = V1TaskInventory.create(
        version=INVENTORY_VERSION,
        entries=entries[:index] + (moved_entry,) + entries[index + 1 :],
    )
    assert moved.inventory_identity != v2_task_inventory().inventory_identity


@pytest.mark.tier_b
def test_every_standardized_entry_is_pinned_to_a_measured_digest():
    """A catalog entry with no digest is a catalog entry nobody can rebuild."""
    for item in catalog_portfolio_entries():
        spec = item.task.inputs["catalog_spec"]
        assert spec["schema_version"] == 2
        assert spec["materialized_dataset_digest"].startswith("sha256:")
        assert len(spec["materialized_dataset_digest"]) == len("sha256:") + 64
        assert spec["limit"] == 10
        assert spec["epochs"] == 1
        assert spec["seed"] == 1734
        assert item.task.assets["materialized_dataset_digest"] == (
            spec["materialized_dataset_digest"]
        )
        # A declared upstream revision, in either width upstream uses.
        assert len(spec["upstream_dataset_revision"]) in (40, 64)




# The two catalog spec fields set per task, both measured rather than preferred:
# the seven BFCL categories lie consecutively, so `limit=10` without an eval-level
# shuffle draws only `irrelevance` and the tool dimension would read green while
# testing almost nothing; a `None` choice-order seed is the measured absence of
# choices, not a default.
@pytest.mark.tier_b
@pytest.mark.parametrize(
    "field, expected",
    [
        pytest.param(
            "shuffle",
            {
                "inspect_evals/gpqa_diamond": False,
                "inspect_evals/truthfulqa": False,
                "inspect_evals/ifeval": False,
                "inspect_evals/bfcl": True,
            },
            id="only_bfcl_shuffles_at_the_eval_level",
        ),
        pytest.param(
            "choice_order_seed",
            {
                "inspect_evals/gpqa_diamond": 1734,
                "inspect_evals/truthfulqa": 1734,
                "inspect_evals/ifeval": None,
                "inspect_evals/bfcl": None,
            },
            id="a_choice_order_seed_is_declared_exactly_where_choices_exist",
        ),
    ],
)
def test_only_bfcl_shuffles_at_the_eval_level(field, expected):
    values = {
        item.task.task_id: item.task.inputs["catalog_spec"][field]
        for item in catalog_portfolio_entries()
    }
    assert values == expected


def _constraint_task_identity():
    return next(
        item.task
        for item in private_task_entries()
        if item.task.task_id == "v1-constraint-preservation-json"
    ).task_identity


# Pinned identities: prompt text and catalog literals sit inside the identity, and a
# persisted record binds to these values, so any move must be a deliberate edit here.
@pytest.mark.tier_b
@pytest.mark.parametrize(
    "actual, expected",
    [
        pytest.param(
            lambda: (
                v2_task_inventory().inventory_identity,
                private_inventory().inventory_identity,
            ),
            (
                "sha256:020ad67512b489c297bbac3fdfa342a4951409f6cd1b8dd84166c624ed2a11ec",
                "sha256:3b6aa5ed9c1324cfdf471ca18319f2d0ee354239444ecfd7eea3d80d40e11f66",
            ),
            id="the_inventory_identities_are_the_wo12_values",
        ),
        pytest.param(
            _constraint_task_identity,
            "sha256:75fd8f20359a2b42f27e5ffd5af2db2a2eb4c6a3407342d73a37624464ea3c2b",
            id="the_constraint_task_identity_is_the_wo12_value",
        ),
    ],
)
def test_the_inventory_identities_are_the_wo12_values(actual, expected):
    assert actual() == expected
