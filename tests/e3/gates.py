# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Test Gate Mapping"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.GateMapping"
# FilePath: "tests/e3/gates.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-28"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The single file-to-gate mapping for the E3 test estate and the path resolver both the
#   executor and the elevated operator command derive from. Imports no collected test
#   module and is not collected itself; runnable as a script for the command surface.
# Version: "0.1.0"
# DocID: "9e2c4a7b1f60d3852ba9e0c4f71d2b6a8503fc9e1d4a7b208c6e35f0a9d1b473"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""One mapping, no second list. Every collected `tests/e3/test_*.py` resolves to exactly
one gate; anything unmapped is a hard error, so a new test file cannot enter collection
unnoticed. Discovery is by filesystem glob — nothing here imports a test module.
"""

from __future__ import annotations

import argparse
import pathlib
import sys

GATE_CORE = "CORE"
GATE_RUNTIME = "RUNTIME"
GATE_CONTRACT = "CONTRACT"
GATE_LEGACY = "LEGACY"
GATE_STAGE_CLOSE = "STAGE_CLOSE"

# Declaration order is the execution order: cheapest and most load-bearing first, the
# stage-close reconciliation last.
#
# WORKFLOW is gone rather than empty. It held the campaign workflow contracts while they
# waited for a consumer; S2b gave every one of them one, so the gate had nothing left to own
# and a gate that owns nothing is a gate that silently stops running anything.
GATE_ORDER = (
    GATE_CORE,
    GATE_RUNTIME,
    GATE_CONTRACT,
    GATE_LEGACY,
    GATE_STAGE_CLOSE,
)

TEST_DIR = pathlib.Path(__file__).resolve().parent
REPO_ROOT = TEST_DIR.parents[1]
TEST_ROOT = "tests/e3"
PRODUCTION_ROOT = "Gepetto/E3/llmac"

# The partition machinery itself. A change here can move any gate's contents, so it
# resolves to the reconciliation gate rather than fanning out to every gate.
GATE_INFRASTRUCTURE = ("tests/e3/gates.py", "tools/e3-gates.ps1")

# Declared as ordered pairs, not a literal dict: a dict swallows a duplicated filename
# silently, and last-wins is exactly the failure a single source of truth must not have.
_DECLARATIONS = (
    # -- CORE: neutral evaluators, scoring, run validity, assessment behaviour ---------
    ("test_assess_replay_cli.py", GATE_CORE),
    ("test_campaign_chaos.py", GATE_CORE),
    ("test_campaign_runner.py", GATE_CORE),
    ("test_campaign_specifications.py", GATE_CORE),
    ("test_campaign_window.py", GATE_CORE),
    ("test_d21_replay_contract.py", GATE_CORE),
    ("test_driver.py", GATE_CORE),
    ("test_evidence.py", GATE_CORE),
    ("test_fc_probe.py", GATE_CORE),
    # The ledger machinery: enforcement and the projector are mechanism, so they gate with
    # the other neutral machinery; the identity and view contracts gate with the contracts.
    ("test_ledger_backup.py", GATE_CORE),
    ("test_ledger_bundles.py", GATE_CORE),
    ("test_ledger_campaign_projections.py", GATE_CORE),
    ("test_ledger_cutover.py", GATE_CORE),
    ("test_ledger_enforcement.py", GATE_CORE),
    ("test_ledger_error_taxonomy.py", GATE_CORE),
    ("test_l1_sentinels.py", GATE_CORE),
    ("test_l1_tool_error_recovery.py", GATE_CORE),
    ("test_l2_grounded_evidence.py", GATE_CORE),
    ("test_l2_structured_output.py", GATE_CORE),
    ("test_l4_warm_prefill.py", GATE_CORE),
    ("test_ledger_group_writer.py", GATE_CORE),
    ("test_ledger_ingest.py", GATE_CORE),
    ("test_ledger_projection_modes.py", GATE_CORE),
    ("test_ledger_projection_rebuild.py", GATE_CORE),
    ("test_ledger_run_payload_carry.py", GATE_CORE),
    ("test_ledger_projector.py", GATE_CORE),
    ("test_ledger_reconcile.py", GATE_CORE),
    ("test_manifest.py", GATE_CORE),
    ("test_probe_specs.py", GATE_CORE),
    ("test_validity.py", GATE_CORE),
    # -- RUNTIME: runtime parsers, endpoint/client behaviour, runtime boundaries -------
    ("test_adapters.py", GATE_RUNTIME),
    ("test_client.py", GATE_RUNTIME),
    ("test_full_log_ingest.py", GATE_RUNTIME),
    ("test_generate_launch_cli.py", GATE_RUNTIME),
    ("test_launch_projection.py", GATE_RUNTIME),
    ("test_launch_render_vllm.py", GATE_RUNTIME),
    ("test_parsers.py", GATE_RUNTIME),
    ("test_project_launch_cli.py", GATE_RUNTIME),
    # -- CONTRACT: Profile, Resolved Launch, identity, Evidence, immutable schemas -----
    ("test_applicability_contract.py", GATE_CONTRACT),
    ("test_artifact_binding_v1_contract.py", GATE_CONTRACT),
    ("test_effective_view_contract.py", GATE_CONTRACT),
    ("test_evidence_v2_contract.py", GATE_CONTRACT),
    ("test_evidence_v2_source_contract.py", GATE_CONTRACT),
    ("test_identity.py", GATE_CONTRACT),
    ("test_interaction_observation_v1_contract.py", GATE_CONTRACT),
    ("test_launch_script_projection_v1_contract.py", GATE_CONTRACT),
    ("test_campaign_cell_content_v1_contract.py", GATE_CONTRACT),
    ("test_campaign_cell_v1_contract.py", GATE_CONTRACT),
    ("test_campaign_preparation_v1_contract.py", GATE_CONTRACT),
    ("test_harvest_preparation_v1_contract.py", GATE_CONTRACT),
    ("test_harvest_step_v1_contract.py", GATE_CONTRACT),
    ("test_hypothesis_attempt_v1_contract.py", GATE_CONTRACT),
    ("test_hypothesis_history_v1_contract.py", GATE_CONTRACT),
    ("test_hypothesis_v1_contract.py", GATE_CONTRACT),
    ("test_issue_sweep_v1_contract.py", GATE_CONTRACT),
    ("test_l0_startup_binding_v1_contract.py", GATE_CONTRACT),
    ("test_l0_technical_lifecycle_v1_contract.py", GATE_CONTRACT),
    ("test_l1_parser_dependent_set_v1_contract.py", GATE_CONTRACT),
    ("test_l4_warm_measurement_v1_contract.py", GATE_CONTRACT),
    ("test_launch_admission_v1_contract.py", GATE_CONTRACT),
    ("test_ledger_catalog.py", GATE_CONTRACT),
    ("test_window_handoff_v1_contract.py", GATE_CONTRACT),
    ("test_ledger_descriptor.py", GATE_CONTRACT),
    ("test_ledger_identity.py", GATE_CONTRACT),
    ("test_ledger_views.py", GATE_CONTRACT),
    ("test_manifest_v2_contract.py", GATE_CONTRACT),
    ("test_measurement_logic_v2_contract.py", GATE_CONTRACT),
    ("test_mechanism_catalog_contract.py", GATE_CONTRACT),
    ("test_nemotron_recipe_input_inventory.py", GATE_CONTRACT),
    ("test_parser_config_v1_contract.py", GATE_CONTRACT),
    ("test_profile_v1_contract.py", GATE_CONTRACT),
    ("test_profile_v1_expectations_contract.py", GATE_CONTRACT),
    ("test_profile_v1_memory_ec_contract.py", GATE_CONTRACT),
    ("test_qualification_l0_startup_binding_catalog_specs.py", GATE_CONTRACT),
    ("test_qualification_l0_technical_lifecycle_catalog_specs.py", GATE_CONTRACT),
    ("test_qualification_l1_d21_catalog_specs.py", GATE_CONTRACT),
    ("test_qualification_l1_parser_dependent_set_catalog_spec.py", GATE_CONTRACT),
    ("test_qualification_l1_sentinel_catalog_specs.py", GATE_CONTRACT),
    ("test_qualification_l1_tool_error_recovery_catalog_specs.py", GATE_CONTRACT),
    ("test_qualification_l2_grounded_evidence_catalog_specs.py", GATE_CONTRACT),
    ("test_qualification_l2_structured_output_catalog_specs.py", GATE_CONTRACT),
    ("test_qualification_l4_warm_prefill_catalog_specs.py", GATE_CONTRACT),
    ("test_qualification_plan_v1_contract.py", GATE_CONTRACT),
    ("test_readiness_policy_v1_contract.py", GATE_CONTRACT),
    ("test_response_observation_v1_contract.py", GATE_CONTRACT),
    ("test_rendered_launch_v1_contract.py", GATE_CONTRACT),
    ("test_resolved_launch_v1_container_contract.py", GATE_CONTRACT),
    ("test_resolved_launch_v1_contract.py", GATE_CONTRACT),
    ("test_subject_id_axis_perturbation.py", GATE_CONTRACT),
    ("test_subject_id_stability_pin.py", GATE_CONTRACT),
    ("test_target_contract.py", GATE_CONTRACT),
    ("test_target_render_metadata_contract.py", GATE_CONTRACT),
    # -- LEGACY: historical PRPs, S1 schema, migrations, v1 bridges --------------------
    ("test_api_identity.py", GATE_LEGACY),
    ("test_api_identity_gate.py", GATE_LEGACY),
    ("test_artifact_identity_axis.py", GATE_LEGACY),
    ("test_bridge_cli_contract.py", GATE_LEGACY),
    ("test_bridge_contract.py", GATE_LEGACY),
    # The command surface is the retired PRP lifecycle plus the evidence-root validators;
    # the productive replay command has its own CORE file.
    ("test_cli.py", GATE_LEGACY),
    ("test_harvest.py", GATE_LEGACY),
    ("test_identity_migration.py", GATE_LEGACY),
    ("test_llmac_run_ps1.py", GATE_LEGACY),
    ("test_reclassification.py", GATE_LEGACY),
    ("test_subjects.py", GATE_LEGACY),
    # -- STAGE_CLOSE: cross-estate integrity and full-collection reconciliation --------
    ("test_contract_ownership.py", GATE_STAGE_CLOSE),
    ("test_gate_mapping.py", GATE_STAGE_CLOSE),
)


class GateMappingError(ValueError):
    pass


def build_mapping(declarations):
    """One declaration per file, checked before the dict exists."""
    mapping, seen = {}, {}
    for name, gate in declarations:
        if name in seen:
            raise GateMappingError(
                f"{name} is declared twice, as {seen[name]} and {gate}; "
                f"each file carries exactly one gate"
            )
        seen[name] = gate
        mapping[name] = gate
    return mapping


MAPPING = build_mapping(_DECLARATIONS)


def collected_files():
    """What pytest would collect here, by filesystem glob. Nothing is imported."""
    return tuple(sorted(p.name for p in TEST_DIR.glob("test_*.py")))


def validate():
    """Unknown, missing, duplicate or stale entries are all hard errors."""
    unknown_gate = sorted(n for n, g in MAPPING.items() if g not in GATE_ORDER)
    if unknown_gate:
        raise GateMappingError(f"mapping assigns an unknown gate to: {', '.join(unknown_gate)}")

    on_disk = set(collected_files())
    mapped = set(MAPPING)
    unmapped = sorted(on_disk - mapped)
    if unmapped:
        raise GateMappingError(
            f"collected test file(s) missing from the mapping: {', '.join(unmapped)}; "
            f"assign a gate in {TEST_ROOT}/gates.py"
        )
    stale = sorted(mapped - on_disk)
    if stale:
        raise GateMappingError(f"mapping names file(s) that no longer exist: {', '.join(stale)}")
    return True


def gate_of(name):
    gate = MAPPING.get(name)
    if gate is None:
        raise GateMappingError(f"{name} has no gate; the mapping is the only source of truth")
    return gate


def files(*gates):
    """Repo-relative posix paths, sorted within a gate and gates in declaration order."""
    validate()
    wanted = list(gates) or list(GATE_ORDER)
    unknown = [g for g in wanted if g not in GATE_ORDER]
    if unknown:
        raise GateMappingError(f"unknown gate(s): {', '.join(unknown)}; gates are {GATE_ORDER}")
    seen, ordered = set(), []
    for gate in GATE_ORDER:
        if gate not in wanted or gate in seen:
            continue
        seen.add(gate)
        ordered.extend(f"{TEST_ROOT}/{name}" for name in sorted(MAPPING) if MAPPING[name] == gate)
    return tuple(ordered)


def _normalize(path):
    return str(path).replace("\\", "/").lstrip("./")


def gates_for_changed(paths):
    """Fail closed: an LLMAC path the mapping cannot resolve selects every gate."""
    validate()
    selected = set()
    for raw in paths:
        path = _normalize(raw)
        # Checked first: gates.py lives under the test root but is not a mapped test file.
        if path in GATE_INFRASTRUCTURE:
            selected.add(GATE_STAGE_CLOSE)
            continue
        if path.startswith(f"{TEST_ROOT}/"):
            name = path[len(TEST_ROOT) + 1:]
            if name in MAPPING:
                selected.add(MAPPING[name])
                continue
            return GATE_ORDER  # support module, fixture or unmapped test: cannot narrow
        if path.startswith(f"{PRODUCTION_ROOT}/"):
            return GATE_ORDER  # production change: no file-level narrowing exists yet
    return tuple(g for g in GATE_ORDER if g in selected)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Resolve E3 test gates to pytest paths.")
    parser.add_argument("--gate", action="append", default=[], metavar="NAME")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--changed", action="append", default=[], metavar="PATH")
    parser.add_argument("--list-gates", action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.check:
            validate()
            print("mapping ok:", len(MAPPING), "files across", len(GATE_ORDER), "gates")
            return 0
        if args.list_gates:
            for gate in GATE_ORDER:
                count = sum(1 for g in MAPPING.values() if g == gate)
                print(f"{gate}\t{count}")
            return 0
        if args.changed:
            chosen = gates_for_changed(args.changed)
            print(" ".join(chosen))
            return 0
        chosen = () if args.all else tuple(args.gate)
        for path in files(*chosen):
            print(path)
        return 0
    except GateMappingError as exc:
        print(f"gate mapping error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
