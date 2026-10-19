# Retained product test boundary

Product ownership: release fixtures/oracles, world declarations/lock parity, EOL policy,
and import-boundary baseline. No retained test imports a DevInfra-owned implementation.
The root and Assessment projects/locks remain product facts, not tool inputs derived
from a moved helper. Temp isolation is product-owned; its two fixture ASTs are identical
to the previous fixture implementations after removing docstrings.

## Mechanical deletion instructions

| Path / block | Product-owned result | Removal with MOVE originals |
|---|---|---|
| __init__.py | Product test namespace marker only | Nothing. |
| conftest.py | Docstring, future import, product_fixtures imports | Remove the entire region between BEGIN/END TEMPORARY DEVINFRA FIXTURE REGISTRATION, inclusive. It includes pytest import, lazy pytest_collectstart harness registration and process marker registration. |
| product_fixtures.py | Parent/fresh-child tempfile isolation and real_temp_root opt-out | Nothing. No execution/state-bracket fixture is imported from quality. |
| test_dep_surface.py | Six TestWorldLockParity nodes and packaging/TOML parity helpers only | Nothing. The MX node keeps its text-lock mutation and named parity divergence; classification belongs to DevInfra. |
| test_dep_surface_devinfra.py | No product-owned node | Delete whole temporary fragment: four classifier/scan/render classes (29 nodes) and TestMaintenanceExemption MX classify assertion (1). Bodies are AST-identical to the transferred DevInfra classes. No MOVE original was changed to create it. |
| retained_independence.py | Retained collection boundary and fail-closed import tripwire | Keep. It can run with MOVE paths present or excluded and checks no MOVE module is imported, even if an import exception is swallowed. |

## Transfer reconciliation

Reference: D:\Gepetto_DevInfra, master f65efbb22ea23ed7cf7566b934fe6e36f7a791ef,
MIGRATION_LEDGER.md AP-2c SPLIT ownership and AP-2d completion. Reference is read-only.

| Source property | Owner / destination | Nodes |
|---|---|---:|
| test_release_*.py | Product; no release test module exists in DevInfra | 208 |
| TestWorldLockParity including MX text-lock mutation/divergence | Product test_dep_surface.py | 6 |
| EOL policy / import-boundary baseline | Product; neither test module exists in DevInfra | 6 / 1 |
| TestClassify/TestScan/TestChangedFiles/TestRender | DevInfra tests/devtools/test_dep_surface.py | 29 |
| MX classify assertion only | DevInfra TestMaintenanceExemption::test_the_mx_edge_survives_the_guard_exemption | 1 |
| Retained product total | Exact node list below | **221** |

The source MX node contains two assertions with different owners: the product node keeps
parity; DevInfra's separately named node keeps classification. No assertion is unowned
or assigned to both. Temporary source copies under product are migration copies, not
second ownership. Original MOVE files remain unchanged until final integration.

## Independence invocation

Use the existing product lane-exec.ps1 T0 wrapper with the exact retained module set
below, -p no:cacheprovider, -p no:xdist and
-p Gepetto.E3.devtools.tests.retained_independence. Repeat with
--retained-move-excluded. The flag excludes quality/**, E3/tests/**, moved helper paths
and every non-retained devtools test/support path from collection. Both runs also block
MOVE imports and verify 221 unique retained nodes. Temporary JSON node lists are compared
exactly and removed before reporting. Collection exclusion does not physically remove
sources or change the repository-wide EOL/import-graph oracle subjects.

| Retained module | Nodes |
|---|---:|
| Gepetto/E3/devtools/tests/test_dep_surface.py | 6 |
| Gepetto/E3/devtools/tests/test_eol_policy.py | 6 |
| Gepetto/E3/devtools/tests/test_import_boundaries.py | 1 |
| Gepetto/E3/devtools/tests/test_release_activate.py | 172 |
| Gepetto/E3/devtools/tests/test_release_materialize.py | 36 |

## Exact retained node list

- `Gepetto/E3/devtools/tests/test_dep_surface.py::TestWorldLockParity::test_a_divergent_version_is_caught`
- `Gepetto/E3/devtools/tests/test_dep_surface.py::TestWorldLockParity::test_root_runtime_dependencies_are_declared_verbatim_in_the_assessment_world`
- `Gepetto/E3/devtools/tests/test_dep_surface.py::TestWorldLockParity::test_shared_packages_resolve_to_one_version`
- `Gepetto/E3/devtools/tests/test_dep_surface.py::TestWorldLockParity::test_the_mx_edge_survives_the_guard_exemption`
- `Gepetto/E3/devtools/tests/test_dep_surface.py::TestWorldLockParity::test_the_parity_is_not_vacuous`
- `Gepetto/E3/devtools/tests/test_dep_surface.py::TestWorldLockParity::test_the_root_world_no_longer_declares_assessment_packages`
- `Gepetto/E3/devtools/tests/test_eol_policy.py::test_the_guard_leaves_undeclared_and_empty_files_alone`
- `Gepetto/E3/devtools/tests/test_eol_policy.py::test_the_guard_refuses_a_drifted_row[w/crlf-attr/text eol=lf]`
- `Gepetto/E3/devtools/tests/test_eol_policy.py::test_the_guard_refuses_a_drifted_row[w/lf-attr/text eol=crlf]`
- `Gepetto/E3/devtools/tests/test_eol_policy.py::test_the_guard_refuses_a_drifted_row[w/mixed-attr/text eol=lf]`
- `Gepetto/E3/devtools/tests/test_eol_policy.py::test_tracked_files_have_their_declared_line_endings`
- `Gepetto/E3/devtools/tests/test_eol_policy.py::test_untracked_files_have_their_declared_line_endings`
- `Gepetto/E3/devtools/tests/test_import_boundaries.py::test_the_import_boundary_baseline_holds`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestActivationCycle::test_a_confirmed_release_starts_proves_and_passes_with_its_receipt`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestActivationCycle::test_a_confirmed_release_stops_production_and_snapshots_every_database`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestActivationCycle::test_a_line_without_the_leading_release_verb_keeps_the_lifecycle_route[longer-word]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestActivationCycle::test_a_line_without_the_leading_release_verb_keeps_the_lifecycle_route[release-as-argument]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestActivationCycle::test_a_line_without_the_leading_release_verb_keeps_the_lifecycle_route[suffix]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestActivationCycle::test_a_line_without_the_leading_release_verb_keeps_the_lifecycle_route[unbalanced-quote-is-no-verb]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestActivationCycle::test_a_prod_root_without_stores_switches_and_reports_them_absent`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestActivationCycle::test_a_stale_lifecycle_lock_does_not_block`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestActivationCycle::test_activate_activate_switch_back_activate`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestActivationCycle::test_activate_prints_the_start_command_and_starts_nothing`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestActivationCycle::test_an_adapter_whose_ancestor_names_a_foreign_dev_root_is_cleared`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestActivationCycle::test_only_the_active_release_is_production`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestActivationCycle::test_release_prepares_an_approved_tag_and_the_candidate_reports_prepared`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestActivationCycle::test_the_forwarder_carries_no_absolute_path_and_is_crlf`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestActivationCycle::test_the_forwarder_dispatches_into_the_current_release[lifecycle-arg-mcp]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestActivationCycle::test_the_forwarder_dispatches_into_the_current_release[lifecycle-cmd-specials]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestActivationCycle::test_the_forwarder_dispatches_into_the_current_release[lifecycle-empty-eq-delims]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestActivationCycle::test_the_forwarder_dispatches_into_the_current_release[mcp-args]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestActivationCycle::test_the_forwarder_dispatches_into_the_current_release[mcp-bare]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestActivationCycle::test_the_forwarder_dispatches_into_the_current_release[mcp-cmd-specials]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestActivationCycle::test_the_forwarder_dispatches_into_the_current_release[mcp-empty-eq-delims]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestActivationCycle::test_the_forwarder_dispatches_into_the_current_release[mcp-empty-not-last]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestActivationCycle::test_the_forwarder_dispatches_into_the_current_release[mcp-leading-delimiter]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestActivationCycle::test_the_forwarder_dispatches_into_the_current_release[mcp-quoted-upper]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestActivationCycle::test_the_forwarder_dispatches_into_the_current_release[mcp-quoted-verb]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestActivationCycle::test_the_forwarder_dispatches_into_the_current_release[start]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestActivationCycle::test_the_forwarder_dispatches_into_the_current_release[status]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestActivationCycle::test_the_forwarder_dispatches_into_the_current_release[unbalanced-quote-is-no-verb]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestActivationCycle::test_the_forwarder_passes_the_mcp_stream_through_untouched`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestActivationCycle::test_the_forwarder_routes_release_to_the_entry_of_the_current_release[bare]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestActivationCycle::test_the_forwarder_routes_release_to_the_entry_of_the_current_release[leading-delimiter]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestActivationCycle::test_the_forwarder_routes_release_to_the_entry_of_the_current_release[quoted-verb-source-first]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestActivationCycle::test_the_forwarder_routes_release_to_the_entry_of_the_current_release[upper-exit-passes]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestActivationCycle::test_the_one_time_bridge_runs_as_documented_and_restores`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestActivationCycle::test_through_current_the_identity_is_the_real_release_path`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_current_release_without_the_entry_refuses_the_verb`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_database_held_after_the_snapshots_blocks_the_cutover`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_degraded_start_is_exit_3_never_pass`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_failed_materialization_leaves_no_release_and_no_work_dir`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_failed_snapshot_stops_the_rest_and_moves_no_pointer`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_file_that_cannot_be_opened_blocks_every_snapshot`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_foreign_release_lock_refuses_every_tool_and_is_never_broken[activate-resume]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_foreign_release_lock_refuses_every_tool_and_is_never_broken[activate]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_foreign_release_lock_refuses_every_tool_and_is_never_broken[switch-back-resume]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_foreign_release_lock_refuses_every_tool_and_is_never_broken[switch-back]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_handed_over_lock_must_be_this_operations[not-the-parent]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_handed_over_lock_must_be_this_operations[other-token]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_handed_over_lock_must_be_this_operations[the-flow-s-lock]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_held_database_blocks_every_snapshot`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_held_database_or_a_listed_writer_blocks_the_cutover[activate-held-database]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_held_database_or_a_listed_writer_blocks_the_cutover[activate-listed-writer]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_held_database_or_a_listed_writer_blocks_the_cutover[switch-back-held-database]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_held_database_or_a_listed_writer_blocks_the_cutover[switch-back-listed-writer]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_held_lifecycle_lock_is_refused[malformed]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_held_lifecycle_lock_is_refused[unverifiable-live-holder]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_held_release_lock_refuses_and_is_never_broken`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_listener_on_a_configured_port_is_refused`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_missing_database_blocks_every_snapshot`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_missing_instance_configuration_is_refused`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_missing_release_is_refused`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_process_table_that_cannot_clear_a_writer_blocks[process-table-unreadable]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_process_table_that_cannot_clear_a_writer_blocks[python-unreadable-command-line]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_pruning_snapshot_needs_the_prune_token`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_receipt_that_cannot_be_written_is_never_pass`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_refused_restore_ends_failed_after_stop_with_its_recovery_command`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_rehearsal_is_never_activated_on_the_default_prod_root`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_release_line_the_entry_cannot_bind_is_refused[missing-source]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_release_line_the_entry_cannot_bind_is_refused[no-materializer]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_release_line_the_entry_cannot_bind_is_refused[no-source]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_release_line_the_entry_cannot_bind_is_refused[no-tag]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_release_line_the_entry_cannot_bind_is_refused[not-a-worktree]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_release_line_the_entry_cannot_bind_is_refused[prod-root-retyped]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_release_line_the_entry_cannot_bind_is_refused[relative-source]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_release_line_the_entry_cannot_bind_is_refused[source-empty]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_release_line_the_entry_cannot_bind_is_refused[source-inside-prod-root]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_release_line_the_entry_cannot_bind_is_refused[source-twice]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_release_line_the_entry_cannot_bind_is_refused[source-without-path]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_release_line_the_entry_cannot_bind_is_refused[two-tags]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_release_line_the_entry_cannot_bind_is_refused[unknown-flag]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_release_line_the_entry_cannot_bind_is_refused[unsafe-tag]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_release_without_its_next_stage_does_nothing`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_stop_that_is_not_proven_never_reports_stopped[port-still-bound]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_stop_that_is_not_proven_never_reports_stopped[stop-exit-1]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_tampered_release_is_refused_naming_the_path[caddy]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_tampered_release_is_refused_naming_the_path[changed]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_tampered_release_is_refused_naming_the_path[missing]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_tampered_release_is_refused_naming_the_path[unlisted]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_tampered_release_is_refused_naming_the_path[venv]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_a_writer_that_appears_after_the_stop_blocks_every_snapshot`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_an_aborted_writer_check_cancels_and_sends_the_clients_back[abort]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_an_aborted_writer_check_cancels_and_sends_the_clients_back[end-of-input]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_an_adapter_command_line_without_the_prod_root_is_a_writer`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_an_interpreter_that_is_not_uv_managed_is_refused`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_an_unparsable_journal_stops_every_tool[args0-[]]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_an_unparsable_journal_stops_every_tool[args0-{"op": "activate", "target": "r2", "old_current": "r1", "step": "halfway", "started_at": "", "updated_at": ""}]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_an_unparsable_journal_stops_every_tool[args0-{"op": "activate"}]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_an_unparsable_journal_stops_every_tool[args0-{broken]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_an_unparsable_journal_stops_every_tool[args1-[]]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_an_unparsable_journal_stops_every_tool[args1-{"op": "activate", "target": "r2", "old_current": "r1", "step": "halfway", "started_at": "", "updated_at": ""}]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_an_unparsable_journal_stops_every_tool[args1-{"op": "activate"}]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_an_unparsable_journal_stops_every_tool[args1-{broken]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_an_unparsable_journal_stops_every_tool[args2-[]]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_an_unparsable_journal_stops_every_tool[args2-{"op": "activate", "target": "r2", "old_current": "r1", "step": "halfway", "started_at": "", "updated_at": ""}]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_an_unparsable_journal_stops_every_tool[args2-{"op": "activate"}]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_an_unparsable_journal_stops_every_tool[args2-{broken]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_an_unproven_identity_never_sends_clients_back[production-false]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_an_unproven_identity_never_sends_clients_back[unanswerable]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_an_unproven_identity_never_sends_clients_back[wrong-commit]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_an_unproven_identity_never_sends_clients_back[wrong-tag]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_prepare_refuses_before_the_build[already-current]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_prepare_refuses_before_the_build[no-origin-master]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_prepare_refuses_before_the_build[previous-exists]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_prepare_refuses_before_the_build[release-exists]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_prepare_refuses_before_the_build[tag-outside-origin-master]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_prepare_refuses_before_the_build[unknown-tag]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_retention_that_moves_after_the_confirmation_stops_the_rest`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_switch_back_without_a_previous_release_is_refused`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_the_candidate_flow_checks_every_binding_and_the_pin`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_the_current_release_is_not_activated_again`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_the_default_prod_root_is_never_created`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_the_entry_refuses_a_line_without_the_prod_root_pair`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_without_the_typed_tag_nothing_is_stopped[case-differs]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_without_the_typed_tag_nothing_is_stopped[no-input]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_without_the_typed_tag_nothing_is_stopped[other-tag]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestCutoverRefusals::test_writers_bound_to_the_prod_root_are_named_and_never_ended`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_a_held_database_blocks_the_resume_and_moves_nothing[activate-after-current-removed]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_a_held_database_blocks_the_resume_and_moves_nothing[activate-after-current_done]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_a_held_database_blocks_the_resume_and_moves_nothing[activate-after-intent]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_a_held_database_blocks_the_resume_and_moves_nothing[switch-back-after-current-removed]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_a_held_database_blocks_the_resume_and_moves_nothing[switch-back-after-current_done]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_a_held_database_blocks_the_resume_and_moves_nothing[switch-back-after-intent]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_a_journal_that_does_not_belong_here_is_refused_and_kept[activate-current-not-repointed]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_a_journal_that_does_not_belong_here_is_refused_and_kept[activate-intent-current-moved]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_a_journal_that_does_not_belong_here_is_refused_and_kept[activate-old-current-missing]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_a_journal_that_does_not_belong_here_is_refused_and_kept[activate-previous-not-repointed]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_a_journal_that_does_not_belong_here_is_refused_and_kept[activate-resume-current-not-repointed]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_a_journal_that_does_not_belong_here_is_refused_and_kept[activate-resume-intent-current-moved]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_a_journal_that_does_not_belong_here_is_refused_and_kept[activate-resume-old-current-missing]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_a_journal_that_does_not_belong_here_is_refused_and_kept[activate-resume-previous-not-repointed]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_a_journal_that_does_not_belong_here_is_refused_and_kept[activate-resume-target-missing]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_a_journal_that_does_not_belong_here_is_refused_and_kept[activate-target-missing]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_a_journal_that_does_not_belong_here_is_refused_and_kept[switch-back-current-not-repointed]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_a_journal_that_does_not_belong_here_is_refused_and_kept[switch-back-intent-current-moved]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_a_journal_that_does_not_belong_here_is_refused_and_kept[switch-back-old-current-missing]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_a_journal_that_does_not_belong_here_is_refused_and_kept[switch-back-previous-not-repointed]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_a_journal_that_does_not_belong_here_is_refused_and_kept[switch-back-target-missing]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_a_listed_writer_blocks_the_resume_and_moves_nothing[activate]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_a_listed_writer_blocks_the_resume_and_moves_nothing[switch-back]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_a_rehearsal_target_is_never_resumed_on_the_default_prod_root`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_an_altered_target_is_never_made_current_by_a_resume[activate]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_an_altered_target_is_never_made_current_by_a_resume[switch-back]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_an_interrupted_first_cutover_leaves_previous_absent`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_any_tool_start_finishes_the_journal[activate-after-current-removed]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_any_tool_start_finishes_the_journal[activate-after-current-repointed]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_any_tool_start_finishes_the_journal[activate-after-current_done]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_any_tool_start_finishes_the_journal[activate-after-intent-disk-misleading]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_any_tool_start_finishes_the_journal[activate-after-intent]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_any_tool_start_finishes_the_journal[activate-after-previous-repointed]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_any_tool_start_finishes_the_journal[activate-after-previous_done]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_any_tool_start_finishes_the_journal[switch-back-after-current-removed]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_any_tool_start_finishes_the_journal[switch-back-after-current-repointed]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_any_tool_start_finishes_the_journal[switch-back-after-current_done]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_any_tool_start_finishes_the_journal[switch-back-after-intent-disk-misleading]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_any_tool_start_finishes_the_journal[switch-back-after-intent]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_any_tool_start_finishes_the_journal[switch-back-after-previous-repointed]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_any_tool_start_finishes_the_journal[switch-back-after-previous_done]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_inside_a_release_operation_another_cut_over_is_foreign`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_resume_without_a_pending_journal_runs_the_fence_and_changes_nothing[activate-done]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_resume_without_a_pending_journal_runs_the_fence_and_changes_nothing[activate-none]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_resume_without_a_pending_journal_runs_the_fence_and_changes_nothing[switch-back-done]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_resume_without_a_pending_journal_runs_the_fence_and_changes_nothing[switch-back-none]`
- `Gepetto/E3/devtools/tests/test_release_activate.py::TestInterruptedCutover::test_resuming_a_finished_journal_changes_nothing`
- `Gepetto/E3/devtools/tests/test_release_materialize.py::TestAbortCleansUp::test_a_failed_step_is_named_and_the_partial_release_removed[4 (uv sync)-uv.lock-this is [[[ not a lock\n]`
- `Gepetto/E3/devtools/tests/test_release_materialize.py::TestAbortCleansUp::test_a_failed_step_is_named_and_the_partial_release_removed[5 (compileall)-Gepetto/broken.py-def broken(:\n]`
- `Gepetto/E3/devtools/tests/test_release_materialize.py::TestAbortCleansUp::test_a_zip_hash_mismatch_aborts_and_caches_nothing[corrupt-cache]`
- `Gepetto/E3/devtools/tests/test_release_materialize.py::TestAbortCleansUp::test_a_zip_hash_mismatch_aborts_and_caches_nothing[no-cache]`
- `Gepetto/E3/devtools/tests/test_release_materialize.py::TestAbortCleansUp::test_an_exe_hash_mismatch_aborts`
- `Gepetto/E3/devtools/tests/test_release_materialize.py::TestAbortCleansUp::test_an_interpreter_that_is_not_the_pin_aborts`
- `Gepetto/E3/devtools/tests/test_release_materialize.py::TestDigestsRecompute::test_a_changed_file_no_longer_matches_its_listing`
- `Gepetto/E3/devtools/tests/test_release_materialize.py::TestDigestsRecompute::test_the_file_list_is_canonical_and_is_the_tree`
- `Gepetto/E3/devtools/tests/test_release_materialize.py::TestDigestsRecompute::test_tree_digest_recomputes`
- `Gepetto/E3/devtools/tests/test_release_materialize.py::TestDigestsRecompute::test_venv_digest_recomputes`
- `Gepetto/E3/devtools/tests/test_release_materialize.py::TestHappyPath::test_a_cache_hit_skips_the_download`
- `Gepetto/E3/devtools/tests/test_release_materialize.py::TestHappyPath::test_a_corrupt_cache_is_discarded_and_replaced_by_one_download`
- `Gepetto/E3/devtools/tests/test_release_materialize.py::TestHappyPath::test_a_rehearsal_names_its_directory_and_is_never_production`
- `Gepetto/E3/devtools/tests/test_release_materialize.py::TestHappyPath::test_an_existing_forwarder_is_kept_unless_forced`
- `Gepetto/E3/devtools/tests/test_release_materialize.py::TestHappyPath::test_caddy_is_the_locked_binary_downloaded_once_and_cached`
- `Gepetto/E3/devtools/tests/test_release_materialize.py::TestHappyPath::test_source_digest_is_the_tag_archive`
- `Gepetto/E3/devtools/tests/test_release_materialize.py::TestHappyPath::test_the_activate_command_is_printed`
- `Gepetto/E3/devtools/tests/test_release_materialize.py::TestHappyPath::test_the_documented_unseal_restores_writes`
- `Gepetto/E3/devtools/tests/test_release_materialize.py::TestHappyPath::test_the_forwarder_is_installed_beside_releases`
- `Gepetto/E3/devtools/tests/test_release_materialize.py::TestHappyPath::test_the_managed_interpreter_is_proven`
- `Gepetto/E3/devtools/tests/test_release_materialize.py::TestHappyPath::test_the_manifest_is_exactly_v1_with_provenance`
- `Gepetto/E3/devtools/tests/test_release_materialize.py::TestHappyPath::test_the_sealed_release_refuses_writes_and_still_runs`
- `Gepetto/E3/devtools/tests/test_release_materialize.py::TestHappyPath::test_the_temporary_archive_is_gone`
- `Gepetto/E3/devtools/tests/test_release_materialize.py::TestHappyPath::test_the_tree_is_the_tag_with_attributes_applied_and_compiled`
- `Gepetto/E3/devtools/tests/test_release_materialize.py::TestHappyPath::test_the_wo_2_c_reader_accepts_the_release`
- `Gepetto/E3/devtools/tests/test_release_materialize.py::TestRefusals::test_a_caddy_lock_without_both_hashes_is_refused`
- `Gepetto/E3/devtools/tests/test_release_materialize.py::TestRefusals::test_a_missing_caddy_lock_is_refused`
- `Gepetto/E3/devtools/tests/test_release_materialize.py::TestRefusals::test_a_rehearsal_on_the_default_prod_root_is_refused[D:\\Gepetto_Prod]`
- `Gepetto/E3/devtools/tests/test_release_materialize.py::TestRefusals::test_a_rehearsal_on_the_default_prod_root_is_refused[None]`
- `Gepetto/E3/devtools/tests/test_release_materialize.py::TestRefusals::test_a_rehearsal_on_the_default_prod_root_is_refused[d:\\gepetto_prod\\]`
- `Gepetto/E3/devtools/tests/test_release_materialize.py::TestRefusals::test_a_release_id_without_rehearsal_is_refused`
- `Gepetto/E3/devtools/tests/test_release_materialize.py::TestRefusals::test_an_existing_release_is_refused_and_left_untouched`
- `Gepetto/E3/devtools/tests/test_release_materialize.py::TestRefusals::test_an_uncommitted_materializer_is_refused`
- `Gepetto/E3/devtools/tests/test_release_materialize.py::TestRefusals::test_an_unknown_tag_is_refused`
- `Gepetto/E3/devtools/tests/test_release_materialize.py::TestRefusals::test_no_seal_outside_a_rehearsal_is_refused`
- `Gepetto/E3/devtools/tests/test_release_materialize.py::TestRefusals::test_the_default_root_guard_runs_before_any_filesystem_access`
