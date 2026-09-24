# ---
# Header_Standard: "V1.4"
# Title: "Maintained Live Evidence Visibility"
# DocType: "Code"
# CodeType: "Diagnostic"
# System: "Gepetto"
# Component: "Gepetto.Epoptis.DependencyReporting.LiveTests"
# FilePath: "Gepetto/Epoptis/dependency_reporting/live_tests/visibility.py"
# Owner: "Mirko Kubin"
# Status: "Active"
# Summary: "Read-only property inventory; no live execution or release attestation."
# DocID: "bl144-ap2-live-visibility"
# ---
"""Manual visibility only: python -m Gepetto.Epoptis.dependency_reporting.live_tests.visibility.

Normal evidence listed on UNIQUE_MATERIAL rows is partial, never a coverage claim.
This command performs no probes and emits no test verdict or release receipt.
"""

from __future__ import annotations

import json

LIVE_PROPERTIES = ({'node': 'Gepetto/Epoptis/dependency_reporting/live_tests/test_live_smoke.py::test_live_run_succeeds_and_mutates_nothing',
  'property': 'A complete report leaves the observed machine fingerprints unchanged.',
  'owner': 'E3',
  'family': 'epoptis.dependency_reporting',
  'normal_evidence': ('Gepetto/Epoptis/dependency_reporting/tests/test_world_state.py::test_run_uv_cannot_bypass_the_guard',
                      'Gepetto/Epoptis/dependency_reporting/tests/test_world_state.py::test_every_reconciling_verb_is_refused',
                      'Gepetto/Epoptis/dependency_reporting/tests/test_adapters.py::test_offline_run_succeeds_with_unknown_upstream',
                      'Gepetto/Epoptis/dependency_reporting/tests/test_adapters.py::test_report_contains_no_forbidden_terms'),
  'disposition': 'UNIQUE_MATERIAL',
  'reason': 'Normal argv guards and offline success do not fingerprint the complete real reporter run.'},
 {'node': 'Gepetto/Epoptis/dependency_reporting/live_tests/test_live_smoke.py::test_live_run_observes_both_worlds_with_three_checks_each',
  'property': 'The assembled report contains every declared world, three distinct checks and interpreter '
              'observations separate from pins.',
  'owner': 'E3',
  'family': 'epoptis.dependency_reporting',
  'normal_evidence': ('Gepetto/Epoptis/dependency_reporting/tests/test_world_state.py::test_a_conforming_environment_names_the_groups_it_was_projected_against',
                      'Gepetto/Epoptis/dependency_reporting/tests/test_world_state.py::test_the_world_row_no_longer_reads_its_own_declaration_source'),
  'disposition': 'UNIQUE_MATERIAL',
  'reason': 'Component checks do not assert the complete three-world report/check wiring; current lock '
            'conformity is an additional host diagnostic.'},
 {'node': 'Gepetto/Epoptis/dependency_reporting/live_tests/test_live_smoke.py::test_live_run_observes_the_declared_packages_upstream',
  'property': 'Declared package counts, stable upstream versions, explained unknowns and factual liveness '
              'survive observation.',
  'owner': 'E3',
  'family': 'epoptis.dependency_reporting',
  'normal_evidence': ('Gepetto/Epoptis/dependency_reporting/tests/test_declarations.py::test_the_real_worlds_declare_the_counts_the_work_order_states',
                      'Gepetto/Epoptis/dependency_reporting/tests/test_declarations.py::test_choose_latest_skips_prereleases_and_records_only_the_ones_ahead',
                      'Gepetto/Epoptis/dependency_reporting/tests/test_declarations.py::test_a_project_with_only_prereleases_degrades_instead_of_promoting_one',
                      'Gepetto/Epoptis/dependency_reporting/tests/test_adapters.py::test_invariant_rejects_an_unexplained_unknown',
                      'Gepetto/Epoptis/dependency_reporting/tests/test_liveness_and_output.py::test_liveness_carries_exactly_the_three_authorised_keys',
                      'Gepetto/Epoptis/dependency_reporting/tests/test_liveness_and_output.py::test_an_index_that_dates_nothing_gives_null_not_an_empty_list',
                      'Gepetto/Epoptis/dependency_reporting/tests/test_liveness_and_output.py::test_a_non_active_project_status_is_a_signal',
                      'Gepetto/Epoptis/dependency_reporting/tests/test_liveness_and_output.py::test_a_yank_at_or_above_installed_carries_the_publishers_own_reason'),
  'disposition': 'COVERED',
  'reason': 'Normal real-declaration and controlled upstream-payload assertions protect these semantics; '
            'live index availability adds diagnostic observation, not a unique release contract.'},
 {'node': 'Gepetto/Epoptis/dependency_reporting/live_tests/test_live_smoke.py::test_live_run_writes_both_views',
  'property': 'Written views retain the findings/facts split, world/declaration sections and inline unknown '
              'reasons.',
  'owner': 'E3',
  'family': 'epoptis.dependency_reporting',
  'normal_evidence': ('Gepetto/Epoptis/dependency_reporting/tests/test_liveness_and_output.py::test_the_run_writes_exactly_two_artifacts',
                      'Gepetto/Epoptis/dependency_reporting/tests/test_liveness_and_output.py::test_the_rendered_view_prints_dates_and_never_an_age'),
  'disposition': 'UNIQUE_MATERIAL',
  'reason': 'Normal artifact-count/date assertions do not protect all report section and inline-reason '
            'assertions.'},
 {'node': 'Gepetto/Epoptis/dependency_reporting/live_tests/test_live_smoke.py::test_launcher_is_present_and_uses_no_uv',
  'property': 'The canonical dependency-report launcher exists and invokes the governed Python without uv.',
  'owner': 'E3',
  'family': 'epoptis.dependency_reporting',
  'normal_evidence': (),
  'disposition': 'UNIQUE_MATERIAL',
  'reason': 'The live-marked source assertion is the only maintained test of this launcher constraint; it '
            'needs no live host execution.'},
 {'node': 'Gepetto/Epoptis/dependency_reporting/live_tests/test_live_smoke.py::test_live_report_carries_the_runtime_context_block',
  'property': 'Full report assembly retains governed runtimes, embedded SQLite evidence and distinct host '
              'inventory.',
  'owner': 'E3',
  'family': 'epoptis.dependency_reporting',
  'normal_evidence': ('Gepetto/Epoptis/dependency_reporting/tests/test_runtime_context.py::test_every_governed_runtime_is_asked_separately',
                      'Gepetto/Epoptis/dependency_reporting/tests/test_runtime_context.py::test_a_host_row_is_categorised_and_carries_no_second_probe',
                      'Gepetto/Epoptis/dependency_reporting/tests/test_runtime_context.py::test_an_absolute_probe_binary_is_not_reported_as_a_path_lookup'),
  'disposition': 'UNIQUE_MATERIAL',
  'reason': 'Normal component assertions do not pin the complete runtime_context block emitted by '
            'generate_report; actual host conformity is diagnostic.'},
 {'node': 'Gepetto/Epoptis/dependency_reporting/live_tests/test_live_smoke.py::test_the_pre_existing_report_shape_is_unchanged',
  'property': 'The full report preserves exact top-level/coverage keys, required run fields and ordered '
              'manifest rows.',
  'owner': 'E3',
  'family': 'epoptis.dependency_reporting',
  'normal_evidence': ('Gepetto/Epoptis/dependency_reporting/tests/test_adapters.py::test_offline_run_succeeds_with_unknown_upstream',),
  'disposition': 'UNIQUE_MATERIAL',
  'reason': 'Normal report success/count assertions do not reject loss of every field checked by this '
            'compatibility oracle.'},
 {'node': 'Gepetto/Epoptis/dependency_reporting/live_tests/test_live_smoke.py::test_the_governed_runtimes_are_asked_not_the_host',
  'property': 'SQLite module origin in each observed runtime lies beneath that runtime base prefix.',
  'owner': 'E3',
  'family': 'epoptis.dependency_reporting',
  'normal_evidence': ('Gepetto/Epoptis/dependency_reporting/tests/test_runtime_context.py::test_every_governed_runtime_is_asked_separately',
                      'Gepetto/Epoptis/dependency_reporting/tests/test_runtime_context.py::test_a_world_without_an_interpreter_is_unknown_with_a_reason_not_borrowed'),
  'disposition': 'UNIQUE_MATERIAL',
  'reason': 'Injected per-interpreter answers prove routing, but not the actual embedded module origin '
            'returned by the real child.'},
 {'node': 'Gepetto/Epoptis/dependency_reporting/live_tests/test_world_state_live.py::test_observing_a_drifting_world_changes_nothing_on_the_canonical_one',
  'property': 'A full divergent-world observation neither repairs that world nor mutates the canonical '
              'machine and reports its pin/population drift.',
  'owner': 'E3',
  'family': 'epoptis.dependency_reporting',
  'normal_evidence': ('Gepetto/Epoptis/dependency_reporting/tests/test_world_state.py::test_run_uv_cannot_bypass_the_guard',
                      'Gepetto/Epoptis/dependency_reporting/tests/test_world_state.py::test_the_four_sets_partition_the_union',
                      'Gepetto/Epoptis/dependency_reporting/tests/test_world_state.py::test_extraneous_is_reported_not_swallowed',
                      'Gepetto/Epoptis/dependency_reporting/tests/test_world_state.py::test_a_pin_the_environment_does_not_satisfy_violates'),
  'disposition': 'UNIQUE_MATERIAL',
  'reason': 'Normal guards and comparison oracles do not fingerprint a complete drift observation. This is '
            'separate from conforming-host observation.'},
 {'node': 'Gepetto/Epoptis/dependency_reporting/live_tests/test_world_state_live.py::test_a_diverging_world_expands_to_packages_in_the_markdown',
  'property': 'Divergent-world Markdown expands missing/extraneous packages while JSON preserves complete '
              'population evidence.',
  'owner': 'E3',
  'family': 'epoptis.dependency_reporting',
  'normal_evidence': ('Gepetto/Epoptis/dependency_reporting/tests/test_world_state.py::test_the_four_sets_partition_the_union',
                      'Gepetto/Epoptis/dependency_reporting/tests/test_world_state.py::test_extraneous_is_reported_not_swallowed'),
  'disposition': 'UNIQUE_MATERIAL',
  'reason': 'Normal population comparison does not assert divergent Markdown expansion and lossless JSON '
            'round-trip.'},
 {'node': 'Gepetto/Epoptis/dependency_reporting/live_tests/test_world_state_live.py::test_a_stale_lock_is_reported_as_not_current',
  'property': 'The actual lock-currency command reports a stale lock as violating without rewriting it.',
  'owner': 'E3',
  'family': 'epoptis.dependency_reporting',
  'normal_evidence': ('Gepetto/Epoptis/dependency_reporting/tests/test_world_state.py::test_uv_lock_check_specifically_is_refused',
                      'Gepetto/Epoptis/dependency_reporting/tests/test_world_state.py::test_every_argv_this_module_builds_passes_its_own_guard'),
  'disposition': 'UNIQUE_MATERIAL',
  'reason': 'Allowed argv shapes do not prove the external command stale-lock verdict or unchanged lock '
            'bytes.'})


def main() -> None:
    print(json.dumps({"purpose": "Manual live-evidence visibility; outside release acceptance",
        "execution": "NOT_RUN", "properties": LIVE_PROPERTIES,
        "manual_execution": "Use canonical lane-exec T0 with an explicitly selected node and -m live; obtain any required host/network authority first."}, indent=2))


if __name__ == "__main__":
    main()
