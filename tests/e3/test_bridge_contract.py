# ---
# Header_Standard: "V1.4"
# Title: "LLMAC v1/v2 Bridge Contract Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.BridgeTests"
# FilePath: "tests/e3/test_bridge_contract.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-27"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Contract tests for version dispatch, sealed-v1 manifest verification, effective-head
#   derivation, dependency projection and the v2 package seal gate across the bridge.
# Version: "0.1.0"
# DocID: "4c7fbb6a1e5d2c9083f4a6b7c8d9e0f1a2b3c4d5e6f708192a3b4c5d6e7f8091"
# Visibility: "Visible"
# Calls: ["E3.Llmac.Bridge", "E3.Llmac.BridgeTestSupport", "E3.LlmacContracts.CorpusV2TestSupport", "E3.Llmac.LedgerIngest", "Gepetto.Config"]
# DependsOn: ["pip:pytest"]
# ---

import copy
import hashlib
import json
import os

import pytest

from Gepetto.config.loader import load_config
from Gepetto.E3.llmac import bridge, harvest
from Gepetto.E3.llmac.bridge import BridgeError
from Gepetto.E3.llmac.contracts import evidence_v2 as ev
from Gepetto.E3.llmac.contracts import manifest_v2 as mf
from Gepetto.E3.llmac.ledger.ingest import (
    HARVEST_ROOT_CONFIG_PATH,
    HARVEST_ROOT_ENV_KEY,
    HarvestRootError,
    resolve_harvest_root,
)

from .bridge_test_support import DROP, encode, v1_package, v1_record
from .corpus_v2_test_support import (
    GEMMA4_CU130,
    NGC_2606,
    applicability,
    coverage_record,
    dependency,
    open_manifest,
    relations,
    runtime_target,
    source_record,
)

SEALED_AT = "2026-07-26T12:00:00Z"


class TestRecordVersionDispatch:
    def test_a_v1_record_reports_version_one(self):
        assert bridge.record_version(v1_record()) == 1

    def test_a_v2_record_reports_version_two(self):
        assert bridge.record_version(source_record()) == 2

    def test_each_version_reaches_its_own_validator(self):
        assert bridge.validate_versioned_record(v1_record())["record_schema_version"] == 1
        assert bridge.validate_versioned_record(source_record())["record_schema_version"] == 2

    def test_a_mixed_corpus_dispatches_per_record(self):
        corpus = [v1_record(), source_record(), v1_record(confidence="LOW")]
        versions = [bridge.validate_versioned_record(record)["record_schema_version"] for record in corpus]
        assert versions == [1, 2, 1]

    @pytest.mark.parametrize(
        "version",
        [
            DROP,
            None,
            0,
            3,
            "1",
            1.0,
            True,
        ],
    )
    def test_an_unsupported_version_is_refused(self, version):
        record = v1_record(record_schema_version=version)
        with pytest.raises(BridgeError, match="record_schema_version"):
            bridge.record_version(record)

    def test_a_non_mapping_is_refused(self):
        with pytest.raises(BridgeError, match="must be a mapping"):
            bridge.record_version(["record_schema_version", 1])

    def test_a_v1_body_declaring_version_two_is_not_adopted(self):
        # Dispatch is by the declared version alone, so the v2 validator gets it and refuses.
        smuggled = dict(v1_record())
        smuggled["record_schema_version"] = 2
        with pytest.raises(BridgeError, match="v2 record is invalid"):
            bridge.validate_versioned_record(smuggled)

    def test_an_invalid_v1_record_fails_as_v1(self):
        with pytest.raises(BridgeError, match="v1 record is invalid"):
            bridge.validate_versioned_record(v1_record(confidence="ENORMOUS"))


class TestSealedV1Manifest:
    def test_a_sealed_manifest_returns_its_records(self):
        manifest, sources = v1_package([v1_record(), v1_record(confidence="LOW")])
        records = bridge.validate_sealed_v1_manifest(manifest, sources)
        assert [record["confidence"] for record in records] == ["HIGH", "LOW"]

    def test_a_tampered_record_byte_is_refused(self):
        manifest, sources = v1_package([v1_record()])
        name = next(iter(sources))
        sources[name] = sources[name] + b" "
        with pytest.raises(BridgeError, match="does not match its manifest digest"):
            bridge.validate_sealed_v1_manifest(manifest, sources)

    def test_a_tampered_manifest_digest_is_refused(self):
        manifest, sources = v1_package([v1_record()])
        manifest[bridge.V1_DIGEST_FIELD] = "0" * 64
        with pytest.raises(BridgeError, match="does not reproduce"):
            bridge.validate_sealed_v1_manifest(manifest, sources)

    def test_a_dropped_entry_is_refused_as_an_unlisted_source(self):
        manifest, sources = v1_package([v1_record(), v1_record(confidence="LOW")])
        dropped = manifest["entries"].pop()
        manifest[bridge.V1_DIGEST_FIELD] = bridge.compute_v1_manifest_digest(manifest)
        with pytest.raises(BridgeError, match="the manifest does not list"):
            bridge.validate_sealed_v1_manifest(manifest, sources)
        assert dropped["file"] in sources

    def test_a_listed_file_that_was_not_supplied_is_refused(self):
        manifest, sources = v1_package([v1_record(), v1_record(confidence="LOW")])
        sources.pop(manifest["entries"][-1]["file"])
        with pytest.raises(BridgeError, match="which was not supplied"):
            bridge.validate_sealed_v1_manifest(manifest, sources)

    def test_an_entry_record_id_mismatch_is_refused(self):
        manifest, sources = v1_package([v1_record()])
        manifest["entries"][0]["record_id"] = "b" * 64
        manifest[bridge.V1_DIGEST_FIELD] = bridge.compute_v1_manifest_digest(manifest)
        with pytest.raises(BridgeError, match="the manifest lists"):
            bridge.validate_sealed_v1_manifest(manifest, sources)

    def test_an_open_manifest_is_refused(self):
        manifest, sources = v1_package([v1_record()], state="OPEN")
        with pytest.raises(BridgeError, match="must be SEALED"):
            bridge.validate_sealed_v1_manifest(manifest, sources)

    def test_a_v2_record_inside_a_v1_manifest_is_refused(self):
        record = source_record()
        raw = encode(record)
        manifest = {
            "manifest_schema_version": 1,
            "candidate": "mixed",
            "state": "SEALED",
            "entries": [{
                "seq": 1,
                "file": "01-record.json",
                "sha256": hashlib.sha256(raw).hexdigest(),
                "record_id": record["record_id"],
                "batch": "w5",
                "appended_at": "2026-07-26T11:00:00Z",
            }],
            "sealed_at": SEALED_AT,
        }
        manifest[bridge.V1_DIGEST_FIELD] = bridge.compute_v1_manifest_digest(manifest)
        with pytest.raises(BridgeError, match="may only list v1 records"):
            bridge.validate_sealed_v1_manifest(manifest, {"01-record.json": raw})

    def test_a_repeated_entry_field_is_refused(self):
        manifest, sources = v1_package([v1_record(), v1_record(confidence="LOW")])
        manifest["entries"][1]["seq"] = manifest["entries"][0]["seq"]
        manifest[bridge.V1_DIGEST_FIELD] = bridge.compute_v1_manifest_digest(manifest)
        with pytest.raises(BridgeError, match="must not repeat a seq"):
            bridge.validate_sealed_v1_manifest(manifest, sources)

    def test_non_bytes_sources_are_refused(self):
        manifest, sources = v1_package([v1_record()])
        name = next(iter(sources))
        sources[name] = sources[name].decode("utf-8")
        with pytest.raises(BridgeError, match="must be bytes"):
            bridge.validate_sealed_v1_manifest(manifest, sources)


class TestEffectiveHeads:
    def test_without_supersedes_every_record_is_a_head(self):
        records = [v1_record(), v1_record(confidence="LOW"), v1_record(confidence="MEDIUM")]
        assert len(bridge.effective_v1_head_ids(records)) == 3

    def test_a_chain_leaves_one_head(self):
        first = v1_record()
        second = v1_record(confidence="LOW", supersedes=first["record_id"])
        third = v1_record(confidence="MEDIUM", supersedes=second["record_id"])
        assert bridge.effective_v1_head_ids([first, second, third]) == [third["record_id"]]

    def test_file_order_does_not_decide_the_head(self):
        first = v1_record()
        second = v1_record(confidence="LOW", supersedes=first["record_id"])
        forward = bridge.effective_v1_head_ids([first, second])
        assert bridge.effective_v1_head_ids([second, first]) == forward

    def test_a_supersedes_target_outside_the_corpus_is_refused(self):
        with pytest.raises(BridgeError, match="not in this corpus"):
            bridge.effective_v1_head_ids([v1_record(supersedes="c" * 64)])

    def test_a_supersedes_cycle_is_refused(self):
        first = v1_record()
        second = v1_record(confidence="LOW", supersedes=first["record_id"])
        looped = dict(first)
        looped["supersedes"] = second["record_id"]
        with pytest.raises(BridgeError, match="supersedes cycle"):
            bridge.effective_v1_head_ids([looped, second])

    def test_a_duplicate_record_id_is_refused(self):
        record = v1_record()
        with pytest.raises(BridgeError, match="duplicate record_id"):
            bridge.effective_v1_head_ids([record, dict(record)])


class TestV1SuccessorForks:
    """A fork is refused, never flattened: the descriptor carries ids, not the graph, so a
    consumer handed two heads of one ancestor could not discover they disagree."""

    def test_two_direct_successors_of_one_ancestor_are_refused(self):
        ancestor = v1_record()
        first = v1_record(confidence="LOW", supersedes=ancestor["record_id"])
        second = v1_record(confidence="MEDIUM", supersedes=ancestor["record_id"])
        with pytest.raises(BridgeError, match="successor fork"):
            bridge.effective_v1_head_ids([ancestor, first, second])

    def test_a_transitive_branch_is_refused(self):
        # A <- B <- C and A <- D: C and D are both active descendants of A.
        ancestor = v1_record()
        middle = v1_record(confidence="LOW", supersedes=ancestor["record_id"])
        deep = v1_record(confidence="MEDIUM", supersedes=middle["record_id"])
        sibling = v1_record(evidence_tier="COMMUNITY_REPORT", supersedes=ancestor["record_id"])
        with pytest.raises(BridgeError, match="successor fork"):
            bridge.effective_v1_head_ids([ancestor, middle, deep, sibling])

    def test_the_refusal_names_the_ancestor_and_its_heads(self):
        ancestor = v1_record()
        first = v1_record(confidence="LOW", supersedes=ancestor["record_id"])
        second = v1_record(confidence="MEDIUM", supersedes=ancestor["record_id"])
        with pytest.raises(BridgeError) as excinfo:
            bridge.effective_v1_head_ids([ancestor, first, second])
        message = str(excinfo.value)
        assert ancestor["record_id"] in message
        assert first["record_id"] in message and second["record_id"] in message

    def test_a_single_chain_stays_valid(self):
        first = v1_record()
        second = v1_record(confidence="LOW", supersedes=first["record_id"])
        third = v1_record(confidence="MEDIUM", supersedes=second["record_id"])
        assert bridge.effective_v1_head_ids([first, second, third]) == [third["record_id"]]

    def test_independent_chains_do_not_fork_each_other(self):
        left = v1_record()
        left_head = v1_record(confidence="LOW", supersedes=left["record_id"])
        right = v1_record(target="context_cap")
        right_head = v1_record(target="context_cap", confidence="LOW", supersedes=right["record_id"])
        heads = bridge.effective_v1_head_ids([left, left_head, right, right_head])
        assert heads == sorted([left_head["record_id"], right_head["record_id"]])

    def test_a_forked_corpus_yields_no_dependency_descriptor(self):
        ancestor = v1_record()
        first = v1_record(confidence="LOW", supersedes=ancestor["record_id"])
        second = v1_record(confidence="MEDIUM", supersedes=ancestor["record_id"])
        manifest, sources = v1_package([ancestor, first, second])
        with pytest.raises(BridgeError, match="successor fork"):
            bridge.v1_dependency_descriptor(manifest, sources)


class TestDependencyDescriptor:
    def test_a_v1_descriptor_carries_exactly_the_view_fields(self):
        manifest, sources = v1_package([v1_record(), v1_record(confidence="LOW")])
        descriptor = bridge.v1_dependency_descriptor(manifest, sources)
        assert set(descriptor) == set(bridge.DEPENDENCY_FIELDS)
        assert descriptor["manifest_schema_version"] == 1
        assert descriptor["manifest_state"] == "SEALED"
        assert descriptor["dependency_manifest_digests"] == []

    def test_effective_ids_are_a_subset_of_record_ids(self):
        first = v1_record()
        second = v1_record(confidence="LOW", supersedes=first["record_id"])
        manifest, sources = v1_package([first, second])
        descriptor = bridge.v1_dependency_descriptor(manifest, sources)
        assert descriptor["effective_record_ids"] == [second["record_id"]]
        assert set(descriptor["effective_record_ids"]) < set(descriptor["record_ids"])

    def test_a_forged_manifest_digest_yields_no_descriptor(self):
        manifest, sources = v1_package([v1_record()])
        manifest[bridge.V1_DIGEST_FIELD] = "0" * 64
        with pytest.raises(BridgeError, match="does not reproduce"):
            bridge.v1_dependency_descriptor(manifest, sources)

    def test_a_forged_record_set_yields_no_descriptor(self):
        manifest, sources = v1_package([v1_record()])
        name = next(iter(sources))
        sources[name] = encode(v1_record(confidence="LOW"))
        with pytest.raises(BridgeError, match="does not match its manifest digest"):
            bridge.v1_dependency_descriptor(manifest, sources)

    def test_records_the_manifest_never_listed_yield_no_descriptor(self):
        manifest, sources = v1_package([v1_record()])
        sources["99-smuggled.json"] = encode(v1_record(confidence="LOW"))
        with pytest.raises(BridgeError, match="the manifest does not list"):
            bridge.v1_dependency_descriptor(manifest, sources)

    def test_an_open_v1_manifest_yields_no_descriptor(self):
        manifest, sources = v1_package([v1_record()], state="OPEN")
        with pytest.raises(BridgeError, match="must be SEALED"):
            bridge.v1_dependency_descriptor(manifest, sources)

    def test_no_public_projection_bypasses_byte_verification(self):
        # The only exported descriptor entry point takes bytes; the record-trusting
        # projection stays private so no caller can hand it an unverified corpus.
        exported = [name for name in dir(bridge) if "dependency_descriptor" in name]
        assert exported == ["v1_dependency_descriptor"]
        assert not hasattr(bridge, "v2_dependency_descriptor")

    def test_a_v2_manifest_cannot_be_projected_through_the_v1_boundary(self):
        record = source_record()
        manifest, records, dependencies = package([record])
        sealed = bridge.validate_v2_package(manifest, records, dependencies, SEALED_AT)
        sources = {"01-record.json": encode(record)}
        with pytest.raises(BridgeError, match="unknown field"):
            bridge.v1_dependency_descriptor(sealed, sources)


def v1_dependency(records):
    manifest, sources = v1_package(records)
    return bridge.v1_dependency_descriptor(manifest, sources)


def package(records, *, targets=None, source_classes=("model_card",), dependencies=()):
    manifest = open_manifest(
        targets=targets,
        source_classes=source_classes,
        record_ids=[record["record_id"] for record in records],
        dependencies=[descriptor["manifest_digest"] for descriptor in dependencies],
    )
    return manifest, list(records), list(dependencies)


class TestV2PackageSeal:
    def test_an_open_manifest_seals(self):
        record = source_record()
        manifest, records, dependencies = package([record])
        sealed = bridge.validate_v2_package(manifest, records, dependencies, SEALED_AT)
        assert sealed["manifest_state"] == "SEALED"
        assert sealed["sealed_at"] == SEALED_AT

    def test_a_sealed_manifest_rederives_from_its_own_corpus(self):
        record = source_record()
        manifest, records, dependencies = package([record])
        sealed = bridge.validate_v2_package(manifest, records, dependencies, SEALED_AT)
        assert bridge.validate_v2_package(sealed, records, dependencies) == sealed

    def test_a_tampered_sealed_digest_is_refused(self):
        record = source_record()
        manifest, records, dependencies = package([record])
        sealed = bridge.validate_v2_package(manifest, records, dependencies, SEALED_AT)
        broken = dict(sealed)
        broken["manifest_digest"] = "0" * 64
        with pytest.raises(BridgeError, match="does not reproduce from the manifest content"):
            bridge.validate_v2_package(broken, records, dependencies)

    def test_a_sealed_manifest_is_re_run_through_the_gate_not_digest_compared(self):
        # Widening the scope and re-digesting keeps the manifest self-consistent; only a real
        # gate run can see that the new cell has no covering record.
        card = source_record(applicability=applicability(image_digest=NGC_2606))
        manifest, records, dependencies = package(
            [card], targets=[NGC_TARGET], source_classes=("model_card",)
        )
        sealed = bridge.validate_v2_package(manifest, records, dependencies, SEALED_AT)
        widened = copy.deepcopy(sealed)
        widened["scope"]["source_classes"] = ["known_issues", "model_card"]
        widened["manifest_digest"] = mf.compute_manifest_digest(widened)
        with pytest.raises(BridgeError, match="declared cell"):
            bridge.validate_v2_package(widened, records, dependencies)

    def test_resealing_a_sealed_manifest_with_a_new_timestamp_is_refused(self):
        record = source_record()
        manifest, records, dependencies = package([record])
        sealed = bridge.validate_v2_package(manifest, records, dependencies, SEALED_AT)
        with pytest.raises(BridgeError, match="carries its own sealed_at"):
            bridge.validate_v2_package(sealed, records, dependencies, "2026-07-27T00:00:00Z")

    def test_a_v1_record_in_a_v2_package_is_refused(self):
        manifest, _, _ = package([source_record()])
        with pytest.raises(BridgeError, match="may only list v2 records"):
            bridge.validate_v2_package(manifest, [v1_record()], [], SEALED_AT)

    def test_a_v1_manifest_is_refused_by_the_v2_entry_point(self):
        v1_manifest, sources = v1_package([v1_record()])
        with pytest.raises(BridgeError, match="expects a v2 manifest"):
            bridge.validate_v2_package(v1_manifest, [], [], SEALED_AT)


class TestDependencyReachability:
    def test_coverage_of_a_v1_record_resolves_through_the_dependency(self):
        v1 = v1_record()
        descriptor = v1_dependency([v1])
        cover = coverage_record(covered_by=[v1["record_id"]], source_class="model_card")
        manifest, records, dependencies = package([cover], dependencies=[descriptor])
        sealed = bridge.validate_v2_package(manifest, records, dependencies, SEALED_AT)
        assert sealed["dependency_manifests"] == [descriptor["manifest_digest"]]

    def test_coverage_of_an_unknown_record_is_refused(self):
        cover = coverage_record(covered_by=["d" * 64], source_class="model_card")
        manifest, records, dependencies = package([cover])
        with pytest.raises(BridgeError, match="neither a local record nor reachable"):
            bridge.validate_v2_package(manifest, records, dependencies, SEALED_AT)

    def test_a_declared_dependency_that_is_not_supplied_is_refused(self):
        descriptor = v1_dependency([v1_record()])
        manifest, records, _ = package([source_record()], dependencies=[descriptor])
        with pytest.raises(BridgeError, match="not present in the dependency catalog"):
            bridge.validate_v2_package(manifest, records, [], SEALED_AT)

    def test_an_undeclared_descriptor_cannot_authorize_a_reference(self):
        # Supplied but never declared, and no declared dependency reaches it: its ids are
        # outside the manifest's own responsibility, so they may not vouch for coverage.
        undeclared = v1_dependency([v1_record()])
        smuggled = undeclared["record_ids"][0]
        cover = coverage_record(covered_by=[smuggled], source_class="model_card")
        manifest = open_manifest(
            source_classes=("model_card",),
            record_ids=[cover["record_id"]],
            dependencies=(),
        )
        with pytest.raises(BridgeError, match="neither a local record nor reachable"):
            bridge.validate_v2_package(manifest, [cover], [undeclared], SEALED_AT)

    def test_the_same_descriptor_authorizes_once_it_is_declared(self):
        declared = v1_dependency([v1_record()])
        cover = coverage_record(covered_by=[declared["record_ids"][0]], source_class="model_card")
        manifest, records, dependencies = package([cover], dependencies=[declared])
        assert bridge.validate_v2_package(manifest, records, dependencies, SEALED_AT)["manifest_state"] == "SEALED"

    def test_a_transitively_reached_descriptor_authorizes(self):
        leaf = v1_dependency([v1_record()])
        smuggled = leaf["record_ids"][0]
        root = dependency(record_ids=["e" * 64], depends_on=[leaf["manifest_digest"]])
        cover = coverage_record(covered_by=[smuggled], source_class="model_card")
        manifest = open_manifest(
            source_classes=("model_card",),
            record_ids=[cover["record_id"]],
            dependencies=[root["manifest_digest"]],
        )
        sealed = bridge.validate_v2_package(manifest, [cover], [root, leaf], SEALED_AT)
        assert sealed["manifest_state"] == "SEALED"

    def test_a_dependency_cycle_does_not_hang_the_closure_walk(self):
        first = dependency(record_ids=["a" * 64], depends_on=["f" * 64])
        second = dependency(record_ids=["b" * 64], depends_on=[first["manifest_digest"]], digest="f" * 64)
        cover = coverage_record(covered_by=["a" * 64], source_class="model_card")
        manifest = open_manifest(
            source_classes=("model_card",),
            record_ids=[cover["record_id"]],
            dependencies=[first["manifest_digest"]],
        )
        with pytest.raises(BridgeError):
            bridge.validate_v2_package(manifest, [cover], [first, second], SEALED_AT)

    def test_an_undeclared_descriptor_with_an_unusable_digest_is_ignored(self):
        record = source_record()
        manifest, records, dependencies = package([record])
        sealed = bridge.validate_v2_package(manifest, records, [{"manifest_digest": "nope"}], SEALED_AT)
        assert sealed["manifest_state"] == "SEALED"


class TestSuccessorRules:
    def test_a_successor_may_target_an_effective_v1_head(self):
        v1 = v1_record()
        descriptor = v1_dependency([v1])
        successor = source_record(relations=relations(("SUPERSEDES", v1["record_id"])))
        manifest, records, dependencies = package([successor], dependencies=[descriptor])
        sealed = bridge.validate_v2_package(manifest, records, dependencies, SEALED_AT)
        assert sealed["manifest_state"] == "SEALED"

    def test_a_successor_targeting_a_superseded_v1_ancestor_is_refused(self):
        ancestor = v1_record()
        head = v1_record(confidence="LOW", supersedes=ancestor["record_id"])
        descriptor = v1_dependency([ancestor, head])
        assert descriptor["effective_record_ids"] == [head["record_id"]]
        late = source_record(relations=relations(("SUPERSEDES", ancestor["record_id"])))
        manifest, records, dependencies = package([late], dependencies=[descriptor])
        with pytest.raises(BridgeError, match="must target the effective head"):
            bridge.validate_v2_package(manifest, records, dependencies, SEALED_AT)

    def test_two_active_successors_of_one_ancestor_are_refused_as_a_fork(self):
        ancestor = source_record()
        first = source_record(
            excerpt="first successor", relations=relations(("SUPERSEDES", ancestor["record_id"]))
        )
        second = source_record(
            excerpt="second successor", relations=relations(("SUPERSEDES", ancestor["record_id"]))
        )
        manifest, records, dependencies = package([ancestor, first, second])
        with pytest.raises(BridgeError, match="successor fork"):
            bridge.validate_v2_package(manifest, records, dependencies, SEALED_AT)

    def test_a_single_chain_is_not_a_fork(self):
        ancestor = source_record()
        successor = source_record(
            excerpt="successor", relations=relations(("SUPERSEDES", ancestor["record_id"]))
        )
        manifest, records, dependencies = package([ancestor, successor])
        sealed = bridge.validate_v2_package(manifest, records, dependencies, SEALED_AT)
        assert sealed["manifest_state"] == "SEALED"


NEMOTRON_TARGET = runtime_target(runtime_family="trtllm", runtime_version="1.3.0rc22", image_digest=GEMMA4_CU130)
NGC_TARGET = runtime_target(image_digest=NGC_2606)


class TestCellCoverage:
    def test_an_uncovered_cell_refuses_the_seal(self):
        record = source_record(
            applicability=applicability(image_digest=NGC_2606), source_class="model_card"
        )
        manifest, records, dependencies = package(
            [record], targets=[NGC_TARGET], source_classes=("known_issues", "model_card")
        )
        with pytest.raises(BridgeError, match="declared cell"):
            bridge.validate_v2_package(manifest, records, dependencies, SEALED_AT)

    def test_every_cell_covered_seals(self):
        card = source_record(
            applicability=applicability(image_digest=NGC_2606), source_class="model_card"
        )
        issues = source_record(
            applicability=applicability(image_digest=NGC_2606),
            source_class="known_issues",
            excerpt="no open issue for this build",
        )
        manifest, records, dependencies = package(
            [card, issues], targets=[NGC_TARGET], source_classes=("known_issues", "model_card")
        )
        sealed = bridge.validate_v2_package(manifest, records, dependencies, SEALED_AT)
        assert sealed["manifest_state"] == "SEALED"

    def test_the_cell_count_follows_the_declared_scope(self):
        card = source_record(applicability=applicability(image_digest=NGC_2606))
        manifest, _, _ = package([card], targets=[NGC_TARGET, NEMOTRON_TARGET],
                                 source_classes=("known_issues", "model_card"))
        assert mf.expected_cell_count(manifest) == 4

    def test_a_superseded_record_no_longer_covers_its_cell(self):
        card = source_record(applicability=applicability(image_digest=NGC_2606))
        successor = coverage_record(
            covered_by=[card["record_id"]],
            applicability=applicability(image_digest=NGC_2606),
            source_class="known_issues",
            relations=relations(("SUPERSEDES", card["record_id"])),
        )
        manifest, records, dependencies = package(
            [card, successor], targets=[NGC_TARGET], source_classes=("model_card",)
        )
        with pytest.raises(BridgeError, match="declared cell"):
            bridge.validate_v2_package(manifest, records, dependencies, SEALED_AT)


class TestPurity:
    def test_validation_does_not_mutate_the_v1_manifest_or_sources(self):
        manifest, sources = v1_package([v1_record(), v1_record(confidence="LOW")])
        before_manifest = copy.deepcopy(manifest)
        before_sources = dict(sources)
        bridge.validate_sealed_v1_manifest(manifest, sources)
        assert manifest == before_manifest
        assert sources == before_sources

    def test_sealing_does_not_mutate_the_open_manifest(self):
        record = source_record()
        manifest, records, dependencies = package([record])
        before = copy.deepcopy(manifest)
        bridge.validate_v2_package(manifest, records, dependencies, SEALED_AT)
        assert manifest == before

    def test_the_v1_digest_covers_everything_but_itself(self):
        manifest, _ = v1_package([v1_record()])
        assert bridge.V1_DIGEST_FIELD not in bridge.v1_manifest_content(manifest)
        assert bridge.compute_v1_manifest_digest(manifest) == manifest[bridge.V1_DIGEST_FIELD]

    def test_the_supported_versions_come_from_the_two_schemas(self):
        assert bridge.RECORD_VERSIONS == (harvest.RECORD_SCHEMA_VERSION, ev.RECORD_SCHEMA_VERSION)


_PACKAGE_SUBJECT = "nemotron-super-120b"
_UNRUN = "the v1->v2 package re-seal assertion did NOT run"


def _harvest_package_dirs():
    """The tree is a device harvest outside the repo that no setup step creates, so a fresh
    clone legitimately lacks it — but the skip must name what is missing, never imply a pass."""
    try:
        root = resolve_harvest_root(load_config(), os.environ)
    except HarvestRootError:
        pytest.skip(
            f"harvest tree required: root unconfigured — set {HARVEST_ROOT_ENV_KEY} or "
            f"{HARVEST_ROOT_CONFIG_PATH}; {_UNRUN}"
        )
    dirs = [root / tree / _PACKAGE_SUBJECT for tree in ("bl-052-w5", "bl-052-w5-v2")]
    missing = [str(path) for path in dirs if not path.is_dir()]
    if missing:
        pytest.skip(f"harvest tree required: absent {', '.join(missing)}; {_UNRUN}")
    return dirs


class TestNemotronPackageShape:
    """The shipped package is re-derived here from its own bytes, not from a stored digest."""

    @pytest.mark.requires_harvest_tree
    def test_the_authored_package_reseals(self, tmp_path):
        v1_dir, v2_dir = _harvest_package_dirs()

        v1_manifest = json.loads((v1_dir / "manifest.json").read_text(encoding="utf-8"))
        sources = {
            path.name: path.read_bytes()
            for path in sorted(v1_dir.glob("*.json"))
            if path.name != "manifest.json" and not path.name.startswith("path-log-")
        }
        descriptor = bridge.v1_dependency_descriptor(v1_manifest, sources)

        v2_manifest = json.loads((v2_dir / "manifest.json").read_text(encoding="utf-8"))
        v2_records = [
            json.loads(path.read_text(encoding="utf-8"))
            for path in sorted(v2_dir.glob("*.json"))
            if path.name != "manifest.json"
        ]
        resealed = bridge.validate_v2_package(v2_manifest, v2_records, [descriptor])
        assert resealed == v2_manifest
        assert v2_manifest["dependency_manifests"] == [v1_manifest[bridge.V1_DIGEST_FIELD]]
