# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Window Handoff v1 Contract Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.WindowHandoffV1Tests"
# FilePath: "tests/e3/test_window_handoff_v1_contract.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-27"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Contract tests for the maintenance-window handoff: identity and digest determinism per
#   visit, the exact active reading, every named binding, the ordered causal hashes, the
#   structural-only catalog reference, and one linear lineage per handoff id.
# Version: "0.1.0"
# DocID: "2d90ac71fe6b3548c0a1b7e29d4f6538ab10c7e94f26db081a35c9e70b41d6f2"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.WindowHandoffV1", "E3.LlmacContracts.HypothesisV1", "E3.LlmacContracts.ProfileV1", "E3.LlmacContracts.ResolvedLaunchV1", "E3.LlmacContracts.WindowHandoffV1TestSupport", "E3.LlmacContracts.HypothesisV1TestSupport", "E3.LlmacContracts.HypothesisHistoryV1TestSupport", "E3.LlmacContracts.ResolvedLaunchV1TestSupport"]
# DependsOn: ["pip:pytest"]
# ---

import pytest

from Gepetto.E3.llmac.contracts import hypothesis_history_v1 as hh
from Gepetto.E3.llmac.contracts import hypothesis_v1 as hy
from Gepetto.E3.llmac.contracts import profile_v1 as pf
from Gepetto.E3.llmac.contracts import resolved_launch_v1 as rl
from Gepetto.E3.llmac.contracts import window_handoff_v1 as wh
from Gepetto.E3.llmac.contracts.window_handoff_v1 import WindowHandoffError

from .hypothesis_history_v1_test_support import (
    AUTH_1,
    AUTH_3,
    FULL_HISTORY,
    H1,
    H3,
    PROFILE_1,
    PROFILE_2,
    PROFILE_3,
)
from .hypothesis_v1_test_support import BLOCKED_COMPLETION, CELL, open_manifest_cell
from .resolved_launch_v1_test_support import DEVICE_ID, resolved_launch as render_launch
from .window_handoff_v1_test_support import (
    BLOCKER_REFS,
    CATALOG_REF,
    CAUSAL_HASHES,
    CELL_2_HANDOFF,
    CELL_2_HANDOFF_DEPS,
    COMPETING_A,
    CROSS_LINEAGE,
    FORK_A,
    MANIFEST_DIGESTS,
    OBSERVATION_REFS,
    OPENING,
    OPENING_DEPS,
    OPENING_LAUNCH,
    ORPHAN_A,
    REPLACEMENT_GRANT,
    RETRY_DEPS,
    RETRY_LAUNCH,
    ROOT_A,
    ROOT_B,
    SPENT,
    SPENT_DEPS,
    SPENT_LAUNCH,
    SUCCESSOR_A,
    SUCCESSOR_B,
    SUCCESSOR_H2,
    bundle,
    bundles_for,
    dependencies,
    digest,
    handoff,
    handoff_draft,
    spent_dependencies,
)

SPENT_KWARGS = {
    "active": H3,
    "ran": PROFILE_3,
    "granted": AUTH_3,
    "launch": SPENT_LAUNCH,
    "causal_attempt_hashes": CAUSAL_HASHES,
}


def history(records):
    """Each reading against the bundle it was certified with when it was sealed."""
    return wh.validate_handoff_history(records, bundles_for(records))


def spent_handoff(**overrides):
    return handoff(deps=SPENT_DEPS, **dict(SPENT_KWARGS, **overrides))


# ----------------------------------------------------------------- identity
def test_the_opening_handoff_validates_against_the_records_it_names():
    assert wh.validate_window_handoff(ROOT_A, **OPENING_DEPS) is ROOT_A
    assert ROOT_A["visit"] == wh.VISIT_A
    assert ROOT_A["causal_attempt_hashes"] == []


def test_the_handoff_id_derives_from_cell_visit_and_schema_version_only():
    assert wh.handoff_identity_content(ROOT_A) == {
        "cell_id": ROOT_A["cell_id"],
        "visit": wh.VISIT_A,
        "handoff_schema_version": wh.HANDOFF_SCHEMA_VERSION,
    }
    assert wh.compute_handoff_id(ROOT_A) == ROOT_A[wh.HANDOFF_ID_FIELD]


def test_the_two_visits_of_one_cell_are_two_identities():
    assert ROOT_A["cell_id"] == ROOT_B["cell_id"]
    assert ROOT_A[wh.HANDOFF_ID_FIELD] != ROOT_B[wh.HANDOFF_ID_FIELD]


def test_a_re_reading_moves_the_digest_and_not_the_identity():
    assert SUCCESSOR_A[wh.HANDOFF_ID_FIELD] == ROOT_A[wh.HANDOFF_ID_FIELD]
    assert digest(SUCCESSOR_A) != digest(ROOT_A)


def test_the_record_digest_covers_every_field_except_itself():
    content = wh.record_content(ROOT_A)
    assert wh.RECORD_DIGEST_FIELD not in content
    assert set(content) == set(wh.HANDOFF_FIELDS) - {wh.RECORD_DIGEST_FIELD}
    assert wh.compute_record_digest(ROOT_A) == digest(ROOT_A)


def test_the_same_inputs_replay_to_the_same_record():
    assert handoff() == ROOT_A
    assert spent_handoff() == SPENT


def test_a_tampered_field_is_reported_as_tampering():
    forged = dict(ROOT_A, catalog_binding_ref="catalog:swapped/after-sealing")
    with pytest.raises(WindowHandoffError, match="record_digest does not reproduce"):
        wh.validate_window_handoff(forged, **OPENING_DEPS)


def test_a_stated_handoff_id_that_does_not_derive_refuses():
    forged = dict(ROOT_A)
    forged[wh.HANDOFF_ID_FIELD] = "c" * 64
    with pytest.raises(WindowHandoffError, match="handoff_id does not reproduce"):
        wh.validate_window_handoff(forged, **OPENING_DEPS)


# ----------------------------------------------------------------- body
def test_an_unknown_field_refuses():
    with pytest.raises(WindowHandoffError, match="unknown field"):
        handoff(window_opened_by="operator:mirko")


@pytest.mark.parametrize(
    "field, value",
    [
        ("status", "OPEN"),
        ("state", "AWAITING_MANUAL_LAUNCH"),
        ("window_state", "OPEN"),
        ("opened_at", "2026-07-27T09:00:00Z"),
        ("closed_at", "2026-07-27T18:00:00Z"),
        ("created_at", "2026-07-27T09:00:00Z"),
        ("updated_at", "2026-07-27T09:00:00Z"),
        ("verdict", "CELL_READY"),
        ("budget_remaining", 2),
        ("attempt_events", []),
        ("prepared_run", "run:prepared/1"),
    ],
)
def test_lifecycle_and_derived_fields_refuse(field, value):
    with pytest.raises(WindowHandoffError, match="window lifecycle or derived field"):
        handoff(**{field: value})


def test_a_missing_field_refuses():
    draft = handoff_draft()
    del draft["catalog_binding_ref"]
    with pytest.raises(WindowHandoffError, match="missing required field"):
        wh.seal_window_handoff(draft, **OPENING_DEPS)


def test_an_unsupported_schema_version_refuses():
    with pytest.raises(WindowHandoffError, match="handoff_schema_version must be 1"):
        handoff(handoff_schema_version=2)


@pytest.mark.parametrize("value", ["VISIT_C", "visit_a", None, 1])
def test_a_visit_outside_the_vocabulary_refuses(value):
    with pytest.raises(WindowHandoffError, match="visit must be one of"):
        handoff(visit=value)


def test_evidence_manifest_digests_must_not_be_empty():
    with pytest.raises(WindowHandoffError, match="evidence_manifest_digests must not be empty"):
        handoff(evidence_manifest_digests=[])


def test_a_supersedes_that_is_not_a_bare_id_refuses():
    with pytest.raises(WindowHandoffError, match="supersedes must be a bare sha256 id"):
        handoff(supersedes="handoff:previous")


@pytest.mark.parametrize(
    "field", ("evidence_manifest_digests", "causal_attempt_hashes") + wh.REFERENCE_LIST_FIELDS
)
def test_a_list_field_that_is_not_a_list_refuses(field):
    draft = handoff_draft()
    draft[field] = tuple(draft[field])
    with pytest.raises(WindowHandoffError, match=f"{field} must be a list"):
        wh.seal_window_handoff(draft, **OPENING_DEPS)


# ----------------------------------------------------------------- dependencies
def test_a_handoff_is_certified_against_sixteen_dependency_classes():
    assert len(wh.HANDOFF_DEPENDENCY_KINDS) == 16
    assert set(wh.BUNDLE_FIELDS) == {wh.BUNDLE_REF_FIELD} | set(wh.HANDOFF_DEPENDENCY_KINDS)
    assert set(OPENING_DEPS) == set(wh.HANDOFF_DEPENDENCY_KINDS)


@pytest.mark.parametrize("name", wh.HANDOFF_DEPENDENCY_KINDS)
def test_every_dependency_class_is_required(name):
    with pytest.raises(WindowHandoffError, match=f"dependency class\\(es\\): .*{name}"):
        wh.validate_window_handoff(ROOT_A, **dict(OPENING_DEPS, **{name: None}))


def test_an_unknown_dependency_class_refuses():
    with pytest.raises(WindowHandoffError, match="unknown dependency class"):
        wh.validate_window_handoff(ROOT_A, **dict(OPENING_DEPS, catalog=[]))


def test_an_empty_attempt_history_is_still_a_supplied_history():
    assert OPENING_DEPS["attempt_events"] == []
    assert wh.validate_window_handoff(ROOT_A, **OPENING_DEPS) is ROOT_A


def test_a_window_does_not_open_on_a_blocked_cell():
    blocked = open_manifest_cell(hypothesis_refs=[H1[hy.RECORD_DIGEST_FIELD]])
    with pytest.raises(WindowHandoffError, match="a window opens on a CELL_READY cell"):
        wh.validate_window_handoff(
            ROOT_A, **dependencies(cell=blocked, completion=BLOCKED_COMPLETION)
        )


# ----------------------------------------------------------------- active reading
def test_the_named_authorization_must_be_the_supplied_one():
    with pytest.raises(WindowHandoffError, match="hypothesis_authorization_ref .* does not match"):
        handoff(hypothesis_authorization_ref="b" * 64)


def test_the_active_hypothesis_id_must_be_the_eligible_one():
    with pytest.raises(WindowHandoffError, match="active_hypothesis_id .* is not the eligible"):
        handoff(active_hypothesis_id="d" * 64)


def test_a_replaced_authorization_may_not_open_a_window():
    with pytest.raises(WindowHandoffError, match="the active reading is not admissible"):
        wh.validate_window_handoff(
            ROOT_A, **dependencies(authorizations=[AUTH_1, REPLACEMENT_GRANT])
        )


def test_the_replacement_authorization_opens_the_window():
    record = handoff(
        deps=dependencies(
            authorizations=[AUTH_1, REPLACEMENT_GRANT], authorization=REPLACEMENT_GRANT
        ),
        hypothesis_authorization_ref=REPLACEMENT_GRANT[hy.RECORD_DIGEST_FIELD],
    )
    assert record["active_hypothesis_id"] == H1[hy.HYPOTHESIS_ID_FIELD]


# ----------------------------------------------------------------- bindings
@pytest.mark.parametrize(
    "field, value",
    [
        ("cell_id", "1" * 64),
        ("column_id", "2" * 64),
        ("candidate_decision_id", "3" * 64),
        ("device_descriptor_ref", "descriptor:other-device/2026-07-27"),
    ],
)
def test_a_binding_that_is_not_the_cells_refuses(field, value):
    with pytest.raises(WindowHandoffError, match=f"{field} does not match the supplied cell"):
        handoff(**{field: value})


def test_the_cell_bindings_are_read_off_the_certified_cell():
    for field in ("column_id", "candidate_decision_id", "device_descriptor_ref"):
        assert ROOT_A[field] == CELL[field]


@pytest.mark.parametrize("field", (pf.PROFILE_RECORD_ID_FIELD, pf.STARTUP_HASH_FIELD))
def test_a_profile_binding_that_is_not_the_running_records_refuses(field):
    with pytest.raises(WindowHandoffError, match=f"{field} does not match the supplied Profile"):
        handoff(**{field: PROFILE_2[field]})


def test_a_resolved_launch_ref_that_is_not_the_descriptors_refuses():
    with pytest.raises(WindowHandoffError, match="resolved_launch_ref .* does not match"):
        handoff(resolved_launch_ref="e" * 64)


def test_a_descriptor_rendered_from_another_profile_refuses():
    with pytest.raises(WindowHandoffError, match="resolved_launch is invalid"):
        wh.validate_window_handoff(ROOT_A, **dependencies(resolved_launch=SPENT_LAUNCH))


def test_a_descriptor_bound_to_another_device_refuses():
    moved = render_launch(
        record=PROFILE_1,
        device_binding={
            "device_id": DEVICE_ID,
            "device_descriptor_ref": "descriptor:other-device/2026-07-27",
        },
    )
    with pytest.raises(WindowHandoffError, match="does not match the device the resolved launch"):
        handoff(deps=dependencies(resolved_launch=moved), launch=moved)


def test_manifest_digests_that_are_not_the_supplied_sealed_set_refuse():
    with pytest.raises(WindowHandoffError, match="is not the set of supplied SEALED manifests"):
        handoff(evidence_manifest_digests=["0" * 64])


def test_the_manifest_digests_are_the_supplied_sealed_manifests():
    assert ROOT_A["evidence_manifest_digests"] == MANIFEST_DIGESTS


# ----------------------------------------------------------------- causal hashes
def test_the_spent_handoff_carries_what_the_history_derived():
    assert len(FULL_HISTORY) == 4
    assert SPENT["causal_attempt_hashes"] == CAUSAL_HASHES


def test_the_causal_hashes_are_exactly_the_attempt_history_result():
    derived = hh.validate_attempt_history(
        FULL_HISTORY, **{name: SPENT_DEPS[name] for name in hh.HISTORY_DEPENDENCY_KINDS}
    )
    assert SPENT["causal_attempt_hashes"] == derived["causal_hashes"]


def test_causal_hashes_in_another_order_refuse():
    with pytest.raises(WindowHandoffError, match="is not what the attempt history derives"):
        spent_handoff(causal_attempt_hashes=CAUSAL_HASHES[::-1])


def test_a_causal_hash_that_was_never_spent_refuses():
    with pytest.raises(WindowHandoffError, match="is not what the attempt history derives"):
        spent_handoff(causal_attempt_hashes=["9" * 64])


def test_an_untouched_cell_may_not_claim_a_spent_hash():
    with pytest.raises(WindowHandoffError, match="is not what the attempt history derives"):
        handoff(causal_attempt_hashes=[PROFILE_1[pf.STARTUP_HASH_FIELD]])


def test_a_repeated_causal_hash_refuses():
    spent = PROFILE_1[pf.STARTUP_HASH_FIELD]
    with pytest.raises(WindowHandoffError, match="must not repeat a hash"):
        handoff(causal_attempt_hashes=[spent, spent])


def test_a_fourth_causal_hash_refuses():
    with pytest.raises(WindowHandoffError, match="over the cell budget of 3"):
        handoff(causal_attempt_hashes=CAUSAL_HASHES + ["8" * 64])


# ----------------------------------------------------------------- reference lists
@pytest.mark.parametrize("field", wh.REFERENCE_LIST_FIELDS)
def test_an_unsorted_reference_list_refuses(field):
    with pytest.raises(WindowHandoffError, match=f"{field} must be sorted"):
        handoff(**{field: OBSERVATION_REFS[::-1]})


@pytest.mark.parametrize("field", wh.REFERENCE_LIST_FIELDS)
def test_a_repeated_reference_refuses(field):
    with pytest.raises(WindowHandoffError, match=f"{field} must not repeat a reference"):
        handoff(**{field: [OBSERVATION_REFS[0], OBSERVATION_REFS[0]]})


@pytest.mark.parametrize("field", wh.REFERENCE_LIST_FIELDS)
def test_prose_in_a_reference_list_refuses(field):
    with pytest.raises(WindowHandoffError, match="strict non-executable reference"):
        handoff(**{field: ["the loader survives at a lower gpu-memory fraction"]})


@pytest.mark.parametrize("field", wh.REFERENCE_LIST_FIELDS)
def test_copied_owner_content_in_a_reference_list_refuses(field):
    with pytest.raises(WindowHandoffError, match="strict non-executable reference"):
        handoff(**{field: [{"description": "a confounder the cell already carries"}]})


def test_named_blockers_do_not_refuse_the_handoff():
    assert SUCCESSOR_A["known_blockers"] == BLOCKER_REFS
    assert wh.validate_window_handoff(SUCCESSOR_A, **OPENING_DEPS) is SUCCESSOR_A


# ----------------------------------------------------------------- catalog binding
@pytest.mark.parametrize(
    "value",
    ["catalog binding with spaces", None, "", {"catalog_id": "suite-v1"}, "$(catalog)"],
)
def test_a_malformed_catalog_binding_ref_refuses(value):
    with pytest.raises(WindowHandoffError, match="catalog_binding_ref must be a strict"):
        handoff(catalog_binding_ref=value)


def test_a_well_formed_catalog_binding_ref_is_not_certified_semantically():
    record = handoff(catalog_binding_ref="catalog:never-registered/no-such-suite")
    assert record["catalog_binding_ref"] == "catalog:never-registered/no-such-suite"
    assert digest(record) != digest(ROOT_A)


def test_the_catalog_binding_ref_is_covered_by_the_record_digest():
    assert wh.record_content(ROOT_A)["catalog_binding_ref"] == CATALOG_REF


# ----------------------------------------------------------------- succession
def test_both_readings_of_a_succession_validate_on_their_own_bundles():
    assert wh.validate_window_handoff(ROOT_A, **OPENING_DEPS) is ROOT_A
    assert wh.validate_window_handoff(SUCCESSOR_H2, **RETRY_DEPS) is SUCCESSOR_H2


def test_the_successor_binds_a_later_reading_profile_launch_and_history():
    assert SUCCESSOR_H2[wh.HANDOFF_ID_FIELD] == ROOT_A[wh.HANDOFF_ID_FIELD]
    assert SUCCESSOR_H2["supersedes"] == digest(ROOT_A)
    assert SUCCESSOR_H2["active_hypothesis_id"] != ROOT_A["active_hypothesis_id"]
    assert (
        SUCCESSOR_H2["hypothesis_authorization_ref"] != ROOT_A["hypothesis_authorization_ref"]
    )
    assert SUCCESSOR_H2[pf.PROFILE_RECORD_ID_FIELD] == PROFILE_2[pf.PROFILE_RECORD_ID_FIELD]
    assert SUCCESSOR_H2["resolved_launch_ref"] == RETRY_LAUNCH[rl.RESOLVED_LAUNCH_HASH_FIELD]
    assert ROOT_A["causal_attempt_hashes"] == []
    assert SUCCESSOR_H2["causal_attempt_hashes"] == [PROFILE_1[pf.STARTUP_HASH_FIELD]]


def test_a_real_succession_is_one_lineage_with_the_successor_as_head():
    summary = history([ROOT_A, SUCCESSOR_H2])
    assert summary["cell_id"] == CELL["cell_id"]
    assert summary["handoff_ids"] == [ROOT_A[wh.HANDOFF_ID_FIELD]]
    assert summary["heads"] == {ROOT_A[wh.HANDOFF_ID_FIELD]: digest(SUCCESSOR_H2)}


def test_the_two_readings_of_a_succession_resolve_to_different_bundles():
    root, successor = bundles_for([ROOT_A, SUCCESSOR_H2])
    assert root[wh.BUNDLE_REF_FIELD] == digest(ROOT_A)
    assert successor[wh.BUNDLE_REF_FIELD] == digest(SUCCESSOR_H2)
    for name in ("hypothesis", "authorization", "profile", "resolved_launch"):
        assert root[name] != successor[name]
    assert root["attempt_events"] == []
    assert successor["attempt_events"] == list(OPENING)


@pytest.mark.parametrize(
    "record, wrong", [(ROOT_A, RETRY_DEPS), (SUCCESSOR_H2, OPENING_DEPS)]
)
def test_a_reading_certified_against_the_other_readings_bundle_refuses(record, wrong):
    with pytest.raises(WindowHandoffError, match="handoffs\\[0\\] is invalid"):
        wh.validate_handoff_history([record], [bundle(record, wrong)])


def test_swapped_bundles_refuse():
    swapped = [bundle(ROOT_A, RETRY_DEPS), bundle(SUCCESSOR_H2, OPENING_DEPS)]
    with pytest.raises(WindowHandoffError, match="handoffs\\[0\\] is invalid"):
        wh.validate_handoff_history([ROOT_A, SUCCESSOR_H2], swapped)


def test_a_tampered_historical_reading_refuses():
    tampered = dict(ROOT_A, known_blockers=list(BLOCKER_REFS))
    with pytest.raises(WindowHandoffError, match="handoffs\\[0\\] is invalid: .*does not reproduce"):
        history([tampered, SUCCESSOR_H2])


def test_record_and_bundle_order_do_not_change_the_result():
    entries = bundles_for([ROOT_A, SUCCESSOR_H2])
    forward = wh.validate_handoff_history([ROOT_A, SUCCESSOR_H2], entries)
    reverse = wh.validate_handoff_history([SUCCESSOR_H2, ROOT_A], entries[::-1])
    assert forward == reverse


# ----------------------------------------------------------------- bundle resolution
def test_a_reading_with_no_bundle_refuses():
    with pytest.raises(WindowHandoffError, match="no dependency bundle was supplied"):
        wh.validate_handoff_history([ROOT_A, SUCCESSOR_H2], [bundle(ROOT_A)])


def test_a_bundle_no_supplied_handoff_names_refuses():
    with pytest.raises(WindowHandoffError, match="no supplied handoff names"):
        wh.validate_handoff_history([ROOT_A], [bundle(ROOT_A), bundle(SUCCESSOR_H2)])


def test_two_bundles_for_one_reading_refuse():
    with pytest.raises(WindowHandoffError, match="more than one dependency bundle for reading"):
        wh.validate_handoff_history([ROOT_A], [bundle(ROOT_A), bundle(ROOT_A, RETRY_DEPS)])


def test_a_repeated_bundle_refuses():
    with pytest.raises(WindowHandoffError, match="more than one dependency bundle for reading"):
        wh.validate_handoff_history([ROOT_A], [bundle(ROOT_A), bundle(ROOT_A)])


def test_a_bundle_missing_its_reading_key_refuses():
    with pytest.raises(WindowHandoffError, match="missing required field"):
        wh.validate_handoff_history([ROOT_A], [dict(OPENING_DEPS)])


def test_a_bundle_with_an_unknown_key_refuses():
    with pytest.raises(WindowHandoffError, match="unknown field"):
        wh.validate_handoff_history([ROOT_A], [dict(bundle(ROOT_A), catalog=[])])


def test_a_bundle_keyed_by_something_other_than_a_reading_refuses():
    with pytest.raises(WindowHandoffError, match="handoff_ref must be a bare sha256 id"):
        wh.validate_handoff_history([ROOT_A], [dict(bundle(ROOT_A), handoff_ref="handoff:root")])


def test_a_bundle_with_an_absent_dependency_class_refuses():
    with pytest.raises(WindowHandoffError, match="handoffs\\[0\\] is invalid: .*dependency class"):
        wh.validate_handoff_history([ROOT_A], [dict(bundle(ROOT_A), cell=None)])


def test_a_bundle_that_is_not_a_mapping_refuses():
    with pytest.raises(WindowHandoffError, match="bundles\\[0\\] must be a mapping"):
        wh.validate_handoff_history([ROOT_A], [[]])


def test_bundles_that_are_not_a_list_refuse():
    with pytest.raises(WindowHandoffError, match="bundles must be a list"):
        wh.validate_handoff_history([ROOT_A], ROOT_A)


def test_a_record_without_a_digest_resolves_to_nothing():
    stripped = {name: value for name, value in ROOT_A.items() if name != wh.RECORD_DIGEST_FIELD}
    with pytest.raises(WindowHandoffError, match="no dependency bundle resolves for it"):
        wh.validate_handoff_history([stripped], [bundle(ROOT_A)])


# ----------------------------------------------------------------- history
def test_an_empty_history_refuses():
    with pytest.raises(WindowHandoffError, match="an empty collection names no cell"):
        wh.validate_handoff_history([], [])


def test_readings_of_two_cells_are_not_one_history():
    assert CELL_2_HANDOFF["cell_id"] != ROOT_A["cell_id"]
    assert (
        wh.validate_window_handoff(CELL_2_HANDOFF, **CELL_2_HANDOFF_DEPS) is CELL_2_HANDOFF
    )
    with pytest.raises(WindowHandoffError, match="the supplied readings name"):
        history([ROOT_A, CELL_2_HANDOFF])


def test_a_root_and_its_direct_successor_form_one_lineage():
    summary = history([ROOT_A, SUCCESSOR_A])
    assert summary["handoff_ids"] == [ROOT_A[wh.HANDOFF_ID_FIELD]]
    assert summary["heads"] == {ROOT_A[wh.HANDOFF_ID_FIELD]: digest(SUCCESSOR_A)}


def test_the_two_visits_are_two_lineages_with_two_heads():
    summary = history([ROOT_A, SUCCESSOR_A, ROOT_B, SUCCESSOR_B])
    assert summary["handoff_ids"] == sorted(
        {ROOT_A[wh.HANDOFF_ID_FIELD], ROOT_B[wh.HANDOFF_ID_FIELD]}
    )
    assert summary["heads"] == {
        ROOT_A[wh.HANDOFF_ID_FIELD]: digest(SUCCESSOR_A),
        ROOT_B[wh.HANDOFF_ID_FIELD]: digest(SUCCESSOR_B),
    }


def test_a_missing_predecessor_refuses():
    with pytest.raises(WindowHandoffError, match="not a supplied reading of the same lineage"):
        history([ORPHAN_A])


def test_a_fork_refuses():
    with pytest.raises(WindowHandoffError, match="forks"):
        history([ROOT_A, SUCCESSOR_A, FORK_A])


def test_a_competing_head_refuses():
    with pytest.raises(WindowHandoffError, match="carries 2 reading\\(s\\) that supersede nothing"):
        history([ROOT_A, COMPETING_A])


def test_an_edge_across_visits_refuses():
    with pytest.raises(WindowHandoffError, match="not a supplied reading of the same lineage"):
        history([ROOT_A, CROSS_LINEAGE])


def test_a_duplicate_reading_refuses():
    with pytest.raises(WindowHandoffError, match="more than once"):
        history([ROOT_A, ROOT_A])


def test_a_forged_cycle_fails_digest_reproduction_first():
    forged = dict(ROOT_A, supersedes=digest(SUCCESSOR_A))
    with pytest.raises(WindowHandoffError, match="record_digest does not reproduce"):
        history([forged, SUCCESSOR_A])


def test_restamping_a_cycle_leaves_the_lineage_it_came_from_headless():
    closed = handoff(supersedes=digest(SUCCESSOR_A))
    with pytest.raises(WindowHandoffError, match="not a supplied reading of the same lineage"):
        history([closed, SUCCESSOR_A])


def test_an_invalid_record_in_a_history_is_reported_by_position():
    malformed = dict(ROOT_A, catalog_binding_ref="catalog binding with spaces")
    with pytest.raises(WindowHandoffError, match="handoffs\\[1\\] is invalid"):
        wh.validate_handoff_history(
            [SUCCESSOR_A, malformed], [bundle(SUCCESSOR_A), bundle(ROOT_A)]
        )


def test_a_history_that_is_not_a_list_refuses():
    with pytest.raises(WindowHandoffError, match="handoffs must be a list"):
        wh.validate_handoff_history(ROOT_A, [])


def test_the_spent_handoff_forms_its_own_lineage():
    summary = wh.validate_handoff_history([SPENT], [bundle(SPENT, spent_dependencies())])
    assert summary["heads"] == {SPENT[wh.HANDOFF_ID_FIELD]: digest(SPENT)}


def test_the_opening_launch_is_the_one_the_prepared_profile_renders():
    assert OPENING_LAUNCH[pf.PROFILE_RECORD_ID_FIELD] == PROFILE_1[pf.PROFILE_RECORD_ID_FIELD]
    assert ROOT_A["resolved_launch_ref"] == OPENING_LAUNCH[rl.RESOLVED_LAUNCH_HASH_FIELD]
