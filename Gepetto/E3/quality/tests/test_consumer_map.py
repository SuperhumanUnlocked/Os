# ---
# Header_Standard: "V1.4"
# Title: "Consumer Map Parity and Closure"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.E3.Quality.Tests.ConsumerMapParity"
# FilePath: "Gepetto/E3/quality/tests/test_consumer_map.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Regenerates catalog_consumers.json and refuses any difference, proves the planner's consumer closure is sound for every mapped module, and keeps the red proofs: a dropped consumer, a hole and an unavailable map all fail closed."
# DocID: "bl147-ap4-consumer-map-tests-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.QualityPlanner", "Gepetto.E3.QualityCatalog"]
# DependsOn: ["pip:pytest"]
# ---

"""BL-147 AP-4 WO-4-C, PL R3: the consumer map is generated and pinned.

`dev.consumer_map_parity` triggers on `**/*.py`, so this module runs in every
plan that touches Python: an import edge the committed map does not know turns
the gate red in the plan that introduced it, and the only way back to green is
regenerating the map -- a CATALOG_CHANGE, planned GLOBAL once.
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import replace

import pytest

from Gepetto.E3.quality import (
    ChangeKind,
    EvidenceCatalog,
    plan_development,
    representative_catalog,
)
from Gepetto.E3.quality.catalog_scoped import ASSESSMENT_PRODUCT_IMPORTS
from Gepetto.E3.quality.planner import (
    CONSUMER_MAP_PATH,
    ConsumerMap,
    committed_consumer_map,
    consumer_closure,
    world_family_ids,
)
from Gepetto.E3.quality.tests.consumer_map import (
    CONSUMER_MAP,
    REPO_ROOT,
    build,
    render,
)
from Gepetto.E3.quality.tests.test_evidence_category import _Graph
from Gepetto.E3.quality.tests.test_quality_planner import (
    changeset,
    execution_context,
    snapshot_entry,
)

TOOL_CATALOG = "Gepetto/EC/contracts/tool_catalog.py"


@pytest.fixture(scope="module")
def catalog() -> EvidenceCatalog:
    return representative_catalog(execution_context())


@pytest.fixture(scope="module")
def committed_text() -> str:
    return CONSUMER_MAP.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def generated() -> dict:
    return build()


@pytest.fixture(scope="module")
def consumers() -> ConsumerMap:
    return committed_consumer_map()


def plan_of(catalog, *paths, consumers=None, kind=ChangeKind.MODIFIED):
    return plan_development(
        changeset(catalog, *(snapshot_entry(path, kind=kind) for path in paths)),
        catalog, consumers=consumers,
    )


def is_global(plan) -> bool:
    return any(batch.provider == "full_pytest" for batch in plan.batches)


class TestParity:
    def test_the_planner_reads_the_generated_file(self):
        assert CONSUMER_MAP_PATH == CONSUMER_MAP

    def test_committed_map_is_what_the_graph_produces(self, committed_text, generated):
        """The whole guard: regenerate from `git ls-files` and both venvs."""
        assert render(generated) == committed_text, (
            "the consumer map is stale; regenerate with "
            "`python -m Gepetto.E3.quality.tests.consumer_map --write`"
        )

    def test_dropping_one_consumer_is_red(self, committed_text, generated):
        """Red proof, kept: a map missing one edge is not the generated map."""
        tampered = json.loads(committed_text)
        row = tampered["modules"][TOOL_CATALOG]
        row["tests"] = row["tests"][1:]
        assert render(tampered) != render(generated)

    def test_the_file_is_lf_only_and_tracked_as_such(self, committed_text):
        """EOL-drift guard (design 6.3): the generator writes `\\n` only."""
        raw = CONSUMER_MAP.read_bytes()
        assert b"\r\n" not in raw and raw.endswith(b"\n")
        eol = subprocess.run(
            ("git", "-C", str(REPO_ROOT), "ls-files", "--eol", "--",
             "Gepetto/E3/quality/catalog_consumers.json"),
            capture_output=True, text=True, check=True,
        ).stdout
        assert eol == "" or "w/lf" in eol, eol

    def test_the_map_holds_every_static_edge(self, generated):
        """Superset of the `_Graph` every import guard uses: nothing it sees is lost."""
        tracked = tuple(sorted(generated["modules"]))
        graph = _Graph(tracked)
        for importer, targets in graph.imports.items():
            for target in targets:
                row = generated["modules"][target]
                assert importer in row["tests"] + row["providers"] + row["production"], (
                    importer, target,
                )

    def test_bare_sys_path_imports_are_edges(self, generated):
        """F-E: `import bounds` from a test beside the module is an edge now."""
        tests = generated["modules"]["Gepetto/EC/file_service/bounds.py"]["tests"]
        assert "Gepetto/EC/file_service/tests/test_file_ops.py" in tests
        production = generated["modules"]["Gepetto/M2/identity/stores/session_store.py"]["production"]
        assert "Gepetto/M2/identity/session_manager.py" in production

    def test_declared_fixture_providers_are_providers(self, generated):
        """Design 3.4: the four persistence/MK holes came from this file."""
        row = generated["modules"]["Gepetto/persistence/runner.py"]
        assert "Gepetto/EC/file_service/test_support.py" in row["providers"]


class TestClosure:
    def test_no_mapped_module_has_a_hole(self, catalog, consumers):
        """Live: every consumer of every module is run by some Family."""
        holes = {
            path: closure.hole for path in consumers.modules
            if (closure := consumer_closure(catalog, consumers, path)).hole
        }
        assert holes == {}

    def test_every_direct_test_consumer_runs_in_the_producers_plan(self, catalog, consumers):
        """Soundness per relation, over every row: the plan for a producer runs
        each test module that imports it (`covers`, the production rule)."""
        missing = []
        for path, row in sorted(consumers.modules.items()):
            if not row["tests"]:
                continue
            plan = plan_of(catalog, path, consumers=consumers)
            if is_global(plan):
                continue
            selectors = {
                reference.member_id.partition(":")[2].partition("::")[0]
                for batch in plan.batches for reference in batch.members
            }
            for test in row["tests"]:
                if test in consumers.unowned:
                    continue
                if not any(test == s or test.startswith(s + "/") for s in selectors):
                    missing.append((path, test))
        assert missing == []

    def test_the_named_anchor_selects_its_consumers(self, catalog):
        """Design §1 #5: `tool_catalog.py` reaches the M2/WorkerBee consumers."""
        plan = plan_of(catalog, TOOL_CATALOG)
        assert not is_global(plan)
        assert {
            "m2.action_vocabulary", "m2.batch_preflight", "m2.component_journey",
            "m2.result_wire_contracts", "m2.worker_policy_actions",
            "ec_workerbee.tool_execution_contract", "cross.worker_tool_surface",
        } <= set(plan.family_ids)

    def test_an_injected_hole_is_global(self, catalog, consumers):
        """Fail-closed edge of the closure rule: a consumer no Family runs."""
        injected = replace(consumers, modules={
            **consumers.modules,
            TOOL_CATALOG: {**consumers.modules[TOOL_CATALOG],
                           "tests": ("Gepetto/nowhere/test_ghost.py",)},
        })
        assert consumer_closure(catalog, injected, TOOL_CATALOG).hole
        plan = plan_of(catalog, TOOL_CATALOG, consumers=injected)
        assert is_global(plan)
        assert {r.code.value for r in plan.reasons} == {"SHARED_GLOBAL_SURFACE"}

    def test_an_unavailable_map_is_the_old_planner(self, catalog):
        """A drill universe mirrors no data: fallback surfaces stay GLOBAL."""
        assert is_global(plan_of(catalog, TOOL_CATALOG, consumers=ConsumerMap.unavailable()))

    def test_an_absent_row_is_not_guessed(self, catalog, consumers):
        pruned = replace(consumers, modules={
            k: v for k, v in consumers.modules.items() if k != TOOL_CATALOG
        })
        assert is_global(plan_of(catalog, TOOL_CATALOG, consumers=pruned))


class TestWorldReach:
    def test_the_nine_former_triggers_stay_reached(self, consumers):
        """The hand-kept list is replaced, never narrowed: 9 ⊆ derived reach."""
        assert set(ASSESSMENT_PRODUCT_IMPORTS) <= consumers.executed["assessment"]

    def test_f_b_a_transitively_executed_module_runs_the_assessment_world(self, catalog):
        """F-B: `operation_router.py` is executed by the Assessment world only
        transitively; it planned M2 containment without assessment evidence."""
        plan = plan_of(catalog, "Gepetto/M2/flow/operation_router.py")
        assert world_family_ids(catalog, "assessment") <= set(plan.family_ids)

    def test_a_hole_never_drops_the_world_reach(self, catalog, consumers):
        path = ASSESSMENT_PRODUCT_IMPORTS[0]
        injected = replace(consumers, modules={
            **consumers.modules,
            path: {**consumers.modules[path], "tests": ("Gepetto/nowhere/test_ghost.py",)},
        })
        closure = consumer_closure(catalog, injected, path)
        assert closure.hole and world_family_ids(catalog, "assessment") <= closure.reach
