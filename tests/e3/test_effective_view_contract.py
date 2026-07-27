# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Effective View Contract Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.EffectiveViewTests"
# FilePath: "tests/e3/test_effective_view_contract.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-26"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Contract tests for relations and the deterministic Effective View: supersedes
#   chains, symmetric projections, dependency resolution, forks and determinism.
# Version: "0.1.0"
# DocID: "d47f2c521b365c78dc55bb769eed21213fb0fbe95552da22f98266838ed02b06"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.EffectiveView", "E3.LlmacContracts.CorpusV2TestSupport"]
# DependsOn: ["pip:pytest"]
# ---

import copy
import random

import pytest

from Gepetto.E3.llmac.contracts import effective_view as view
from Gepetto.E3.llmac.contracts.effective_view import EffectiveViewError

from .corpus_v2_test_support import (
    GEMMA,
    NEMOTRON,
    absent_record,
    applicability,
    coverage_record,
    dependency,
    derived_record,
    relations,
    source_record,
)

RECORD_A = "a" * 64
RECORD_B = "b" * 64


class TestRelationShape:
    @pytest.mark.parametrize("kind", view.RELATION_KINDS)
    def test_every_relation_kind_is_accepted(self, kind):
        assert view.validate_relation({"kind": kind, "target_record_id": RECORD_A})

    @pytest.mark.parametrize("kind", ["supersedes", "Supersedes", "REPLACES", "", None])
    def test_an_unknown_relation_kind_is_rejected(self, kind):
        with pytest.raises(EffectiveViewError, match="kind must be one of"):
            view.validate_relation({"kind": kind, "target_record_id": RECORD_A})

    @pytest.mark.parametrize("target", ["", "abc", "A" * 64, 7, None])
    def test_a_malformed_target_is_rejected(self, target):
        with pytest.raises(EffectiveViewError, match="target_record_id"):
            view.validate_relation({"kind": "SUPERSEDES", "target_record_id": target})

    def test_an_unknown_relation_field_is_rejected(self):
        with pytest.raises(EffectiveViewError, match="unknown field"):
            view.validate_relation(
                {"kind": "SUPERSEDES", "target_record_id": RECORD_A, "note": "why"}
            )

    @pytest.mark.parametrize("field", view.RELATION_FIELDS)
    def test_every_relation_field_is_required(self, field):
        block = {"kind": "SUPERSEDES", "target_record_id": RECORD_A}
        del block[field]
        with pytest.raises(EffectiveViewError, match="missing required field"):
            view.validate_relation(block)

    @pytest.mark.parametrize("value", [None, [], "SUPERSEDES", 7])
    def test_a_non_mapping_relation_is_rejected(self, value):
        with pytest.raises(EffectiveViewError, match="must be a mapping"):
            view.validate_relation(value)


class TestRelationListRules:
    def test_a_sorted_unique_list_is_accepted(self):
        assert view.validate_relations(relations(("CORROBORATES", RECORD_A), ("SUPERSEDES", RECORD_B)))

    def test_an_unsorted_list_is_rejected(self):
        unsorted = [
            {"kind": "SUPERSEDES", "target_record_id": RECORD_A},
            {"kind": "CORROBORATES", "target_record_id": RECORD_B},
        ]
        with pytest.raises(EffectiveViewError, match="must be sorted"):
            view.validate_relations(unsorted)

    def test_a_list_unsorted_within_one_kind_is_rejected(self):
        unsorted = [
            {"kind": "SUPERSEDES", "target_record_id": RECORD_B},
            {"kind": "SUPERSEDES", "target_record_id": RECORD_A},
        ]
        with pytest.raises(EffectiveViewError, match="must be sorted"):
            view.validate_relations(unsorted)

    def test_a_duplicate_pair_is_rejected(self):
        duplicated = [
            {"kind": "SUPERSEDES", "target_record_id": RECORD_A},
            {"kind": "SUPERSEDES", "target_record_id": RECORD_A},
        ]
        with pytest.raises(EffectiveViewError, match="must not repeat"):
            view.validate_relations(duplicated)

    def test_two_kinds_on_one_target_are_not_duplicates(self):
        assert view.validate_relations(
            relations(("CONFLICTS_WITH", RECORD_A), ("SUPERSEDES", RECORD_A))
        )

    def test_an_empty_list_is_legal(self):
        assert view.validate_relations([]) == []

    @pytest.mark.parametrize("value", [None, {}, "none", 7])
    def test_a_non_list_is_rejected(self, value):
        with pytest.raises(EffectiveViewError, match="must be a list"):
            view.validate_relations(value)

    def test_a_self_relation_is_rejected(self):
        with pytest.raises(EffectiveViewError, match="self-relation"):
            view.validate_relations(
                relations(("SUPERSEDES", RECORD_A)), owner_id=RECORD_A
            )

    def test_a_self_relation_cannot_be_sealed_into_a_record(self):
        # record_id hashes the relations, so a record cannot name itself without changing
        # the very id it names. The corpus-level guard is the id check; validate_relations
        # is the guard for corpora assembled by other means.
        record = source_record()
        record["relations"] = relations(("SUPERSEDES", record["record_id"]))
        with pytest.raises(EffectiveViewError, match="not a valid Evidence v2 record"):
            view.build_effective_view([record])


class TestCorpusIntegrity:
    def test_a_valid_corpus_projects(self):
        result = view.build_effective_view([source_record()])
        assert set(result) == set(view.VIEW_FIELDS)

    def test_an_invalid_record_is_refused(self):
        broken = source_record()
        broken["confidence"] = "LOW"  # id no longer reproduces
        with pytest.raises(EffectiveViewError, match="not a valid Evidence v2 record"):
            view.build_effective_view([broken])

    def test_a_duplicate_local_id_is_refused(self):
        record = source_record()
        with pytest.raises(EffectiveViewError, match="duplicate local record_id"):
            view.build_effective_view([record, copy.deepcopy(record)])

    def test_a_local_id_colliding_with_a_dependency_is_refused(self):
        record = source_record()
        dep = dependency(record_ids=[record["record_id"]])
        with pytest.raises(EffectiveViewError, match="collide with dependency record_id"):
            view.build_effective_view([record], [dep])

    @pytest.mark.parametrize("value", [None, {}, "records", 7])
    def test_a_non_list_corpus_is_refused(self, value):
        with pytest.raises(EffectiveViewError, match="records must be a list"):
            view.build_effective_view(value)


class TestSupersession:
    def test_a_superseded_record_leaves_the_active_set(self):
        old = source_record()
        new = source_record(
            claim={"kind": "RECOMMENDATION", "value": 0.85},
            relations=relations(("SUPERSEDES", old["record_id"])),
        )
        result = view.build_effective_view([old, new])
        assert result["active_records"] == [new["record_id"]]
        assert result["superseded_records"] == [old["record_id"]]

    def test_a_chain_leaves_only_the_head_active(self):
        first = source_record()
        second = source_record(
            claim={"kind": "FACT", "value": 0.85},
            relations=relations(("SUPERSEDES", first["record_id"])),
        )
        third = source_record(
            claim={"kind": "FACT", "value": 0.8},
            relations=relations(("SUPERSEDES", second["record_id"])),
        )
        result = view.build_effective_view([first, second, third])
        assert result["active_records"] == [third["record_id"]]
        assert result["superseded_records"] == sorted([first["record_id"], second["record_id"]])

    def test_multiple_historical_ancestors_are_allowed(self):
        one = source_record(claim={"kind": "FACT", "value": 0.9})
        two = source_record(claim={"kind": "FACT", "value": 0.85})
        successor = source_record(
            claim={"kind": "FACT", "value": 0.8},
            relations=relations(
                ("SUPERSEDES", one["record_id"]), ("SUPERSEDES", two["record_id"])
            ),
        )
        result = view.build_effective_view([one, two, successor])
        assert result["active_records"] == [successor["record_id"]]
        assert result["successor_forks"] == []

    def test_a_stale_successor_edge_does_not_silently_supersede(self):
        # Re-sealing an ancestor moves its id, so the old successor edge now dangles rather
        # than quietly pointing at the new content.
        first = source_record()
        second = source_record(
            claim={"kind": "FACT", "value": 0.85},
            relations=relations(("SUPERSEDES", first["record_id"])),
        )
        moved = source_record(claim={"kind": "FACT", "value": 0.7})
        result = view.build_effective_view([moved, second])
        assert result["superseded_records"] == []
        assert [e["kind"] for e in result["dependency_errors"]] == [view.ERROR_DANGLING_TARGET]


class TestSupersedesCycleDetection:
    """A real cycle cannot be built from content-addressed ids — a record would have to
    hash its own successor's id — so the detector is exercised on a synthetic graph."""

    def _graph(self, edges):
        records = {}
        for source, target in edges:
            records.setdefault(source, {"relations": []})["relations"].append(
                {"kind": "SUPERSEDES", "target_record_id": target}
            )
            records.setdefault(target, {"relations": []})
        return records

    def test_a_two_node_cycle_is_refused(self):
        a, b = "a" * 64, "b" * 64
        records = self._graph([(a, b), (b, a)])
        with pytest.raises(EffectiveViewError, match="SUPERSEDES cycle"):
            view._reject_supersedes_cycles(records, view._supersedes_edges(records))

    def test_a_three_node_cycle_is_refused(self):
        a, b, c = "a" * 64, "b" * 64, "c" * 64
        records = self._graph([(a, b), (b, c), (c, a)])
        with pytest.raises(EffectiveViewError, match="SUPERSEDES cycle"):
            view._reject_supersedes_cycles(records, view._supersedes_edges(records))

    def test_an_acyclic_chain_passes(self):
        a, b, c = "a" * 64, "b" * 64, "c" * 64
        records = self._graph([(a, b), (b, c)])
        assert view._reject_supersedes_cycles(records, view._supersedes_edges(records)) is None

    def test_a_diamond_without_a_cycle_passes(self):
        a, b, c, d = "a" * 64, "b" * 64, "c" * 64, "d" * 64
        records = self._graph([(a, b), (a, c), (b, d), (c, d)])
        assert view._reject_supersedes_cycles(records, view._supersedes_edges(records)) is None


class TestSuccessorForks:
    def _fork(self):
        ancestor = source_record()
        left = source_record(
            claim={"kind": "FACT", "value": 0.85},
            relations=relations(("SUPERSEDES", ancestor["record_id"])),
        )
        right = source_record(
            claim={"kind": "FACT", "value": 0.8},
            relations=relations(("SUPERSEDES", ancestor["record_id"])),
        )
        return ancestor, left, right

    def test_two_incomparable_successors_are_a_fork(self):
        ancestor, left, right = self._fork()
        result = view.build_effective_view([ancestor, left, right])
        assert result["successor_forks"] == [
            {"ancestor": ancestor["record_id"], "successors": sorted([left["record_id"], right["record_id"]])}
        ]

    def test_a_comparable_pair_is_not_a_fork(self):
        ancestor, left, _ = self._fork()
        winner = source_record(
            claim={"kind": "FACT", "value": 0.7},
            relations=relations(
                ("SUPERSEDES", ancestor["record_id"]), ("SUPERSEDES", left["record_id"])
            ),
        )
        result = view.build_effective_view([ancestor, left, winner])
        assert result["successor_forks"] == []
        assert result["active_records"] == [winner["record_id"]]

    def test_a_single_successor_is_not_a_fork(self):
        ancestor = source_record()
        successor = source_record(
            claim={"kind": "FACT", "value": 0.85},
            relations=relations(("SUPERSEDES", ancestor["record_id"])),
        )
        assert view.build_effective_view([ancestor, successor])["successor_forks"] == []


class TestSymmetricProjection:
    def _pair(self, kind):
        first = source_record()
        second = source_record(
            claim={"kind": "FACT", "value": 0.85},
            relations=relations((kind, first["record_id"])),
        )
        return first, second

    def test_a_conflict_declared_by_one_side_is_exposed_as_a_pair(self):
        first, second = self._pair("CONFLICTS_WITH")
        result = view.build_effective_view([first, second])
        assert result["active_conflicts"] == [sorted([first["record_id"], second["record_id"]])]

    def test_the_conflict_projection_is_not_direction_dependent(self):
        first, second = self._pair("CONFLICTS_WITH")
        forward = view.build_effective_view([first, second])["active_conflicts"]
        backward = view.build_effective_view([second, first])["active_conflicts"]
        assert forward == backward

    def test_an_absent_symmetric_projection_would_be_a_one_sided_list(self):
        # The older record declares nothing; the pair must still appear.
        first, second = self._pair("CONFLICTS_WITH")
        assert first["relations"] == []
        assert view.build_effective_view([first, second])["active_conflicts"] != []

    def test_a_conflict_with_a_superseded_record_is_not_active(self):
        first, second = self._pair("CONFLICTS_WITH")
        successor = source_record(
            claim={"kind": "FACT", "value": 0.8},
            relations=relations(("SUPERSEDES", first["record_id"])),
        )
        result = view.build_effective_view([first, second, successor])
        assert result["active_conflicts"] == []

    def test_active_conflicts_do_not_remove_records_from_the_active_set(self):
        first, second = self._pair("CONFLICTS_WITH")
        result = view.build_effective_view([first, second])
        assert result["active_records"] == sorted([first["record_id"], second["record_id"]])

    def test_corroboration_forms_sets(self):
        first, second = self._pair("CORROBORATES")
        third = source_record(
            claim={"kind": "FACT", "value": 0.8},
            relations=relations(("CORROBORATES", second["record_id"])),
        )
        result = view.build_effective_view([first, second, third])
        assert result["corroboration_sets"] == [
            sorted([first["record_id"], second["record_id"], third["record_id"]])
        ]

    def test_two_disjoint_corroborations_stay_two_sets(self):
        a1, a2 = self._pair("CORROBORATES")
        b1 = source_record(applicability=applicability(artifact=NEMOTRON))
        b2 = source_record(
            applicability=applicability(artifact=NEMOTRON),
            claim={"kind": "FACT", "value": 0.85},
            relations=relations(("CORROBORATES", b1["record_id"])),
        )
        result = view.build_effective_view([a1, a2, b1, b2])
        assert len(result["corroboration_sets"]) == 2
        assert result["corroboration_sets"] == sorted(result["corroboration_sets"])


class TestResolvedRelations:
    def test_a_resolves_edge_is_reported(self):
        defect = source_record(target_key="runtime.known_issue", claim={"kind": "OBSERVATION", "value": {"issue": 39914}})
        fix = source_record(
            claim={"kind": "FACT", "value": 0.9},
            relations=relations(("RESOLVES", defect["record_id"])),
        )
        result = view.build_effective_view([defect, fix])
        assert result["resolved_relations"] == [
            {"source": fix["record_id"], "target": defect["record_id"]}
        ]

    def test_resolution_does_not_supersede_the_defect(self):
        defect = source_record(target_key="runtime.known_issue", claim={"kind": "OBSERVATION", "value": {"issue": 39914}})
        fix = source_record(
            claim={"kind": "FACT", "value": 0.9},
            relations=relations(("RESOLVES", defect["record_id"])),
        )
        result = view.build_effective_view([defect, fix])
        assert defect["record_id"] in result["active_records"]


class TestDependencyResolution:
    def test_an_edge_into_a_dependency_resolves(self):
        dep = dependency(record_ids=[RECORD_A])
        successor = source_record(relations=relations(("SUPERSEDES", RECORD_A)))
        result = view.build_effective_view([successor], [dep])
        assert result["dependency_errors"] == []

    def test_a_dangling_edge_is_reported(self):
        successor = source_record(relations=relations(("SUPERSEDES", RECORD_A)))
        result = view.build_effective_view([successor])
        assert [e["kind"] for e in result["dependency_errors"]] == [view.ERROR_DANGLING_TARGET]

    def test_a_successor_targeting_a_superseded_dependency_ancestor_is_reported(self):
        dep = dependency(record_ids=[RECORD_A, RECORD_B], effective_record_ids=[RECORD_B])
        successor = source_record(relations=relations(("SUPERSEDES", RECORD_A)))
        result = view.build_effective_view([successor], [dep])
        assert [e["kind"] for e in result["dependency_errors"]] == [
            view.ERROR_SUPERSEDED_DEPENDENCY_TARGET
        ]

    def test_a_successor_targeting_the_effective_head_is_clean(self):
        dep = dependency(record_ids=[RECORD_A, RECORD_B], effective_record_ids=[RECORD_B])
        successor = source_record(relations=relations(("SUPERSEDES", RECORD_B)))
        assert view.build_effective_view([successor], [dep])["dependency_errors"] == []

    def test_a_missing_transitive_dependency_is_reported(self):
        dep = dependency(record_ids=[RECORD_A], depends_on=["f" * 64])
        result = view.build_effective_view([], [dep])
        assert [e["kind"] for e in result["dependency_errors"]] == [view.ERROR_MISSING_DEPENDENCY]

    def test_a_dependency_cycle_is_reported(self):
        left = dependency(record_ids=[RECORD_A], depends_on=["d" * 64], digest="c" * 64)
        right = dependency(record_ids=[RECORD_B], depends_on=["c" * 64], digest="d" * 64)
        result = view.build_effective_view([], [left, right])
        assert view.ERROR_DEPENDENCY_CYCLE in [e["kind"] for e in result["dependency_errors"]]

    def test_a_repeated_dependency_digest_is_refused(self):
        dep = dependency(record_ids=[RECORD_A])
        with pytest.raises(EffectiveViewError, match="repeats manifest_digest"):
            view.build_effective_view([], [dep, copy.deepcopy(dep)])


class TestDependencyDescriptorShape:
    def test_a_valid_descriptor_is_accepted(self):
        assert view.validate_dependency_descriptor(dependency(record_ids=[RECORD_A]))

    def test_an_unsealed_descriptor_is_refused(self):
        dep = dependency(record_ids=[RECORD_A])
        dep["manifest_state"] = "OPEN"
        with pytest.raises(EffectiveViewError, match="manifest_state must be SEALED"):
            view.validate_dependency_descriptor(dep)

    def test_effective_ids_must_be_a_subset_of_record_ids(self):
        dep = dependency(record_ids=[RECORD_A])
        dep["effective_record_ids"] = [RECORD_B]
        with pytest.raises(EffectiveViewError, match="subset of record_ids"):
            view.validate_dependency_descriptor(dep)

    def test_unsorted_record_ids_are_refused(self):
        dep = dependency(record_ids=[RECORD_A, RECORD_B])
        dep["record_ids"] = [RECORD_B, RECORD_A]
        with pytest.raises(EffectiveViewError, match="must be sorted"):
            view.validate_dependency_descriptor(dep)

    def test_duplicate_record_ids_are_refused(self):
        dep = dependency(record_ids=[RECORD_A])
        dep["record_ids"] = [RECORD_A, RECORD_A]
        with pytest.raises(EffectiveViewError, match="must not repeat"):
            view.validate_dependency_descriptor(dep)

    @pytest.mark.parametrize("field", view.DEPENDENCY_FIELDS)
    def test_every_descriptor_field_is_required(self, field):
        dep = dependency(record_ids=[RECORD_A])
        del dep[field]
        with pytest.raises(EffectiveViewError, match="missing required field"):
            view.validate_dependency_descriptor(dep)

    def test_an_unknown_descriptor_field_is_refused(self):
        dep = dependency(record_ids=[RECORD_A])
        dep["notes"] = "why"
        with pytest.raises(EffectiveViewError, match="unknown field"):
            view.validate_dependency_descriptor(dep)


class TestDependencyStateInTheActiveSet:
    def test_an_effective_dependency_record_is_active(self):
        dep = dependency(record_ids=[RECORD_A])
        result = view.build_effective_view([], [dep])
        assert result["active_records"] == [RECORD_A]
        assert result["superseded_records"] == []

    def test_a_dependency_superseded_record_is_not_active(self):
        dep = dependency(record_ids=[RECORD_A, RECORD_B], effective_record_ids=[RECORD_B])
        result = view.build_effective_view([], [dep])
        assert result["active_records"] == [RECORD_B]
        assert result["superseded_records"] == [RECORD_A]

    def test_a_local_edge_supersedes_a_dependency_head(self):
        dep = dependency(record_ids=[RECORD_B])
        local = source_record(relations=relations(("SUPERSEDES", RECORD_B)))
        result = view.build_effective_view([local], [dep])
        assert result["active_records"] == [local["record_id"]]
        assert result["superseded_records"] == [RECORD_B]

    def test_known_is_local_plus_reachable_dependency_ids(self):
        dep = dependency(record_ids=[RECORD_A])
        local = source_record()
        result = view.build_effective_view([local], [dep])
        assert result["active_records"] == sorted([RECORD_A, local["record_id"]])

    def test_a_conflict_with_an_active_dependency_record_projects(self):
        dep = dependency(record_ids=[RECORD_A])
        local = source_record(relations=relations(("CONFLICTS_WITH", RECORD_A)))
        result = view.build_effective_view([local], [dep])
        assert result["active_conflicts"] == [sorted([RECORD_A, local["record_id"]])]

    def test_a_corroboration_with_an_active_dependency_record_projects(self):
        dep = dependency(record_ids=[RECORD_A])
        local = source_record(relations=relations(("CORROBORATES", RECORD_A)))
        result = view.build_effective_view([local], [dep])
        assert result["corroboration_sets"] == [sorted([RECORD_A, local["record_id"]])]

    def test_a_conflict_with_a_superseded_dependency_record_does_not_project(self):
        dep = dependency(record_ids=[RECORD_A, RECORD_B], effective_record_ids=[RECORD_B])
        local = source_record(relations=relations(("CONFLICTS_WITH", RECORD_A)))
        result = view.build_effective_view([local], [dep])
        assert result["active_conflicts"] == []

    def test_a_dependency_record_never_covers_a_cell(self):
        dep = dependency(record_ids=[RECORD_A])
        local = source_record()
        result = view.build_effective_view([local], [dep])
        covered = [rid for ids in result["coverage_map"].values() for rid in ids]
        assert covered == [local["record_id"]]
        assert RECORD_A not in covered


class TestTransitiveForkDetection:
    def _chain(self):
        ancestor = source_record()
        branch = source_record(
            claim={"kind": "FACT", "value": 0.85},
            relations=relations(("SUPERSEDES", ancestor["record_id"])),
        )
        other = source_record(
            claim={"kind": "FACT", "value": 0.8},
            relations=relations(("SUPERSEDES", ancestor["record_id"])),
        )
        deeper = source_record(
            claim={"kind": "FACT", "value": 0.75},
            relations=relations(("SUPERSEDES", branch["record_id"])),
        )
        return ancestor, branch, other, deeper

    def test_a_fork_is_seen_through_a_deeper_descendant(self):
        # B supersedes A, C supersedes A, D supersedes B; active C and D still fork A.
        ancestor, branch, other, deeper = self._chain()
        result = view.build_effective_view([ancestor, branch, other, deeper])
        assert result["active_records"] == sorted([other["record_id"], deeper["record_id"]])
        assert result["successor_forks"] == [
            {
                "ancestor": ancestor["record_id"],
                "successors": sorted([other["record_id"], deeper["record_id"]]),
            }
        ]

    def test_the_intermediate_ancestor_also_forks_nothing(self):
        ancestor, branch, other, deeper = self._chain()
        result = view.build_effective_view([ancestor, branch, other, deeper])
        forked = {entry["ancestor"] for entry in result["successor_forks"]}
        assert branch["record_id"] not in forked

    def test_a_record_superseding_both_branches_is_not_a_fork(self):
        ancestor, branch, other, deeper = self._chain()
        winner = source_record(
            claim={"kind": "FACT", "value": 0.7},
            relations=relations(
                ("SUPERSEDES", deeper["record_id"]), ("SUPERSEDES", other["record_id"])
            ),
        )
        result = view.build_effective_view([ancestor, branch, other, deeper, winner])
        assert result["active_records"] == [winner["record_id"]]
        assert result["successor_forks"] == []

    def test_a_dependency_head_can_be_a_fork_ancestor(self):
        dep = dependency(record_ids=[RECORD_A])
        left = source_record(relations=relations(("SUPERSEDES", RECORD_A)))
        right = source_record(
            claim={"kind": "FACT", "value": 0.85},
            relations=relations(("SUPERSEDES", RECORD_A)),
        )
        result = view.build_effective_view([left, right], [dep])
        assert result["successor_forks"] == [
            {"ancestor": RECORD_A, "successors": sorted([left["record_id"], right["record_id"]])}
        ]

    def test_a_long_chain_is_not_a_fork(self):
        first = source_record()
        second = source_record(
            claim={"kind": "FACT", "value": 0.85},
            relations=relations(("SUPERSEDES", first["record_id"])),
        )
        third = source_record(
            claim={"kind": "FACT", "value": 0.8},
            relations=relations(("SUPERSEDES", second["record_id"])),
        )
        assert view.build_effective_view([first, second, third])["successor_forks"] == []

    def test_transitive_fork_detection_is_order_independent(self):
        corpus = list(self._chain())
        forward = view.build_effective_view(corpus)["successor_forks"]
        backward = view.build_effective_view(list(reversed(corpus)))["successor_forks"]
        assert forward == backward


class TestDependencySchemaVersion:
    @pytest.mark.parametrize("version", view.DEPENDENCY_SCHEMA_VERSIONS)
    def test_a_supported_schema_version_is_accepted(self, version):
        dep = dependency(record_ids=[RECORD_A])
        dep["manifest_schema_version"] = version
        assert view.validate_dependency_descriptor(dep)

    @pytest.mark.parametrize("version", [0, 3, 99, -1, True, "2", 2.0, None])
    def test_an_unsupported_schema_version_is_refused(self, version):
        dep = dependency(record_ids=[RECORD_A])
        dep["manifest_schema_version"] = version
        with pytest.raises(EffectiveViewError, match="manifest_schema_version must be one of"):
            view.validate_dependency_descriptor(dep)

    def test_a_v1_dependency_is_supported(self):
        dep = dependency(record_ids=[RECORD_A])
        dep["manifest_schema_version"] = 1
        assert view.build_effective_view([], [dep])["active_records"] == [RECORD_A]


class TestContradictoryDependencyState:
    def _pair(self, left_effective, right_effective):
        left = dependency(
            record_ids=[RECORD_A], effective_record_ids=left_effective, digest="1" * 64
        )
        right = dependency(
            record_ids=[RECORD_A], effective_record_ids=right_effective, digest="2" * 64
        )
        return left, right

    def test_disagreeing_descriptors_fail_closed(self):
        left, right = self._pair([RECORD_A], [])
        with pytest.raises(EffectiveViewError, match="must agree on effective state"):
            view.build_effective_view([], [left, right])

    def test_the_refusal_is_independent_of_descriptor_order(self):
        left, right = self._pair([RECORD_A], [])
        with pytest.raises(EffectiveViewError, match="must agree on effective state"):
            view.build_effective_view([], [right, left])

    def test_the_message_names_both_manifests(self):
        left, right = self._pair([RECORD_A], [])
        with pytest.raises(EffectiveViewError) as exc:
            view.build_effective_view([], [left, right])
        assert "1" * 64 in str(exc.value) and "2" * 64 in str(exc.value)

    def test_agreement_on_effective_is_accepted_once(self):
        left, right = self._pair([RECORD_A], [RECORD_A])
        result = view.build_effective_view([], [left, right])
        assert result["active_records"] == [RECORD_A]
        assert result["superseded_records"] == []

    def test_agreement_on_superseded_is_accepted_once(self):
        left, right = self._pair([], [])
        result = view.build_effective_view([], [left, right])
        assert result["active_records"] == []
        assert result["superseded_records"] == [RECORD_A]

    def test_a_union_would_have_made_it_silently_active(self):
        left, right = self._pair([RECORD_A], [])
        assert RECORD_A in left["effective_record_ids"]
        assert RECORD_A not in right["effective_record_ids"]
        with pytest.raises(EffectiveViewError):
            view.build_effective_view([], [left, right])

    def test_disjoint_descriptors_are_unaffected(self):
        left = dependency(record_ids=[RECORD_A], digest="1" * 64)
        right = dependency(record_ids=[RECORD_B], effective_record_ids=[], digest="2" * 64)
        result = view.build_effective_view([], [left, right])
        assert result["active_records"] == [RECORD_A]
        assert result["superseded_records"] == [RECORD_B]

    def test_the_check_runs_before_the_active_projection(self):
        left, right = self._pair([RECORD_A], [])
        local = source_record(relations=relations(("SUPERSEDES", RECORD_A)))
        with pytest.raises(EffectiveViewError, match="must agree on effective state"):
            view.build_effective_view([local], [left, right])


class TestCoverageMap:
    def test_a_source_assertion_covers_its_cell(self):
        record = source_record()
        result = view.build_effective_view([record])
        key = view.coverage_key(record["applicability"], record["source_class"])
        assert result["coverage_map"][key] == [record["record_id"]]

    def test_a_coverage_reference_covers_its_cell(self):
        base = source_record()
        cover = coverage_record(covered_by=[base["record_id"]])
        result = view.build_effective_view([base, cover])
        key = view.coverage_key(cover["applicability"], cover["source_class"])
        assert result["coverage_map"][key] == [cover["record_id"]]

    def test_a_derived_assertion_does_not_cover_a_cell(self):
        base = source_record()
        derived = derived_record(inputs=[base["record_id"]])
        result = view.build_effective_view([base, derived])
        assert derived["record_id"] not in [
            rid for ids in result["coverage_map"].values() for rid in ids
        ]

    def test_a_superseded_record_stops_covering(self):
        old = source_record()
        new = source_record(
            claim={"kind": "FACT", "value": 0.85},
            relations=relations(("SUPERSEDES", old["record_id"])),
        )
        result = view.build_effective_view([old, new])
        key = view.coverage_key(old["applicability"], old["source_class"])
        assert result["coverage_map"][key] == [new["record_id"]]

    def test_two_conflicting_records_may_cover_one_cell(self):
        first = source_record()
        second = source_record(
            claim={"kind": "FACT", "value": 0.85},
            relations=relations(("CONFLICTS_WITH", first["record_id"])),
        )
        result = view.build_effective_view([first, second])
        key = view.coverage_key(first["applicability"], first["source_class"])
        assert result["coverage_map"][key] == sorted([first["record_id"], second["record_id"]])

    def test_the_coverage_map_is_immutable(self):
        result = view.build_effective_view([source_record()])
        with pytest.raises(TypeError):
            result["coverage_map"]["injected"] = []

    def test_the_key_is_canonical_and_order_independent(self):
        record = source_record()
        flipped = copy.deepcopy(record["applicability"])
        flipped = {key: flipped[key] for key in reversed(list(flipped))}
        assert view.coverage_key(record["applicability"], "model_card") == view.coverage_key(
            flipped, "model_card"
        )

    def test_different_source_classes_are_different_cells(self):
        card = source_record(source_class="model_card")
        book = source_record(source_class="vendor_playbook")
        result = view.build_effective_view([card, book])
        assert len(result["coverage_map"]) == 2


class TestDeterminism:
    def _corpus(self):
        ancestor = source_record()
        successor = source_record(
            claim={"kind": "FACT", "value": 0.85},
            relations=relations(("SUPERSEDES", ancestor["record_id"])),
        )
        other = source_record(
            applicability=applicability(artifact=NEMOTRON),
            relations=relations(("CORROBORATES", successor["record_id"])),
        )
        absent = absent_record()
        return [ancestor, successor, other, absent]

    def test_the_view_is_independent_of_input_order(self):
        corpus = self._corpus()
        reference = view.build_effective_view(list(corpus))
        rng = random.Random(20260726)
        for _ in range(12):
            shuffled = list(corpus)
            rng.shuffle(shuffled)
            candidate = view.build_effective_view(shuffled)
            assert dict(candidate, coverage_map=dict(candidate["coverage_map"])) == dict(
                reference, coverage_map=dict(reference["coverage_map"])
            )

    def test_reversed_input_gives_the_identical_view(self):
        corpus = self._corpus()
        forward = view.build_effective_view(list(corpus))
        backward = view.build_effective_view(list(reversed(corpus)))
        assert forward["active_records"] == backward["active_records"]
        assert forward["corroboration_sets"] == backward["corroboration_sets"]

    def test_every_declared_view_field_is_present(self):
        result = view.build_effective_view([source_record()])
        assert tuple(sorted(result)) == tuple(sorted(view.VIEW_FIELDS))

    def test_all_list_outputs_are_sorted(self):
        result = view.build_effective_view(self._corpus())
        for field in ("active_records", "superseded_records"):
            assert result[field] == sorted(result[field])
