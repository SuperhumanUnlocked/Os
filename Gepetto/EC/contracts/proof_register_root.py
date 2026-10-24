"""Root-world proof register: product properties no other register carries.

One row per property (Amendment v0.3), in the shape `proof_records` loads:
``proof_id``, ``property``, ``owner``, ``world``, ``evidence_associations``,
``proposed_roles`` and optionally ``status`` / ``owner_open``. Most rows are a
relationship between two owners that ownership cannot derive: the owner named
is the side whose id prefix the row carries, and the associations are the
tests that claim the relationship today.

Plain data, no imports: the register names tests, it imports nothing they
measure. Assessment-world rows live in `Gepetto/E3/assessment/proof_register.py`.
"""

_ROUTER = "Gepetto/EC/router/tests/"
_M2 = "Gepetto/M2/tests/"
_ML = "Gepetto/EC/mainhost_lifecycle/tests/"

ROOT_PROOFS = (
    {"proof_id": "EC.mainhost.shares_bootstrap_decision_core",
     "property": "MainHost lifecycle classifies ports and owners and reads its service facts through the "
                 "bootstrap decision core, so both agree on which processes are ours.",
     "owner": "EC.MainHostLifecycle", "world": "root",
     "evidence_associations": (_ML + "test_controller.py", _ML + "test_inventory.py",
                               _ML + "test_operations.py", _ML + "test_win_process.py"),
     "proposed_roles": ("WIRING",)},
    {"proof_id": "EC.presence_vocabulary_parity",
     "property": "The device-agent mirror uses the same presence values as MainHost lifecycle.",
     "owner": "EC.MainHostLifecycle", "world": "root",
     "evidence_associations": (_ML + "test_models.py::TestBl143Parity::"
                               "test_device_agent_mirror_uses_the_same_presence_values",),
     "proposed_roles": ("WIRING",)},
    {"proof_id": "EC.release_bundle_identity",
     "property": "The generator's release id equals the id the device-agent bundle builder recomputes from "
                 "the written directory.",
     "owner": "EC.Registry", "world": "root",
     "evidence_associations": ("Gepetto/EC/registry/tests/test_generator_identity.py",),
     "proposed_roles": ("WIRING",)},
    {"proof_id": "EC.registry.specs_resolve_on_agent",
     "property": "Generated device specs resolve and launch through the device agent's own resolver.",
     "owner": "EC.Registry", "world": "root",
     "evidence_associations": ("Gepetto/EC/registry/tests/test_generator_vllm.py::TestVerifySpecs",
                               "Gepetto/EC/device_agents/tests/test_qualified_launch.py"),
     "proposed_roles": ("WIRING",)},
    {"proof_id": "EC.router.agent_observation_contract",
     "property": "The Router's agent client passes observations through and maps every client failure to "
                 "INDETERMINATE, never to absence.",
     "owner": "EC.Router", "world": "root",
     "evidence_associations": (_ROUTER + "test_runtime_observation_client.py",),
     "proposed_roles": ("WIRING",)},
    {"proof_id": "EC.bootstrap.campaign_under_lifecycle_guard",
     "property": "The bootstrap campaign serializes through the one reclaimable MainHost lifecycle guard.",
     "owner": "EC.Bootstrap", "world": "root",
     "evidence_associations": ("Gepetto/EC/bootstrap/tests/test_campaign.py::TestCampaignLockLifecycle",
                               "Gepetto/EC/bootstrap/tests/test_lock.py"),
     "proposed_roles": ("WIRING",)},
    {"proof_id": "EC.bootstrap.exit_code_mapping",
     "property": "Bootstrap main maps every MainHost lifecycle operation result to its ruled exit code.",
     "owner": "EC.Bootstrap", "world": "root",
     "evidence_associations": ("Gepetto/EC/bootstrap/tests/test_main.py",),
     "proposed_roles": ("WIRING",)},
    {"proof_id": "M2.routes_running_instances",
     "property": "M2 /execute selects and routes only RUNNING, worker-capable Registry instances.",
     "owner": "M2", "world": "root",
     "evidence_associations": (_M2 + "test_bl077_ap2_instance_selection.py", _M2 + "test_ap10_m2_routing.py",
                               _M2 + "test_execution_router.py"),
     "proposed_roles": ("WIRING",)},
    {"proof_id": "M2.endpoint_from_registry",
     "property": "The dynamic LLM endpoint comes from the Registry, and a productive Registry is refused "
                 "under test.",
     "owner": "M2", "world": "root",
     "evidence_associations": (_M2 + "test_dynamic_endpoint.py",),
     "proposed_roles": ("WIRING",)},
    {"proof_id": "M2.profiles_from_registry",
     "property": "Unified profiles and worker discovery are derived from Registry columns, with no YAML overlay.",
     "owner": "M2", "world": "root",
     "evidence_associations": (_M2 + "test_profiles_api.py", _M2 + "test_worker_discovery.py"),
     "proposed_roles": ("WIRING",)},
    {"proof_id": "EC.registry.profile_fields_reach_worker",
     "property": "The AP-3 profile fields survive all four stages from the Registry row to the Worker loop boundary.",
     "owner": "EC.Registry", "world": "root",
     "evidence_associations": ("Gepetto/EC/workerbee/tests/test_bl077_ap3_profile_contract.py",),
     "proposed_roles": ("WIRING",)},
    {"proof_id": "EC.router.lifecycle_via_registry_store",
     "property": "Router start, stop, readiness, refresh, shutdown and health read and write lifecycle only "
                 "through the Registry store on its real migrations.",
     "owner": "EC.Router", "world": "root",
     "evidence_associations": tuple(_ROUTER + name for name in (
         "test_bootstrap.py", "test_control_reconciliation.py", "test_deploy_gate.py::TestTheInTaskGate",
         "test_deploy_state.py::TestTheStateReasonMatrix", "test_health.py", "test_host_shutdown.py",
         "test_readiness_evaluation.py", "test_refresh_and_availability.py", "test_s2_registry.py",
         "test_start_gate.py", "test_stop_resolution.py")),
     "proposed_roles": ("WIRING",)},
    {"proof_id": "persistence.registry_seed_wiring",
     "property": "Recovery reseeds the Registry through the Registry's own CLI.",
     "owner": "E3", "world": "root",
     "evidence_associations": ("Gepetto/persistence/tests/test_recovery.py::TestRegistrySeedWiring",),
     "proposed_roles": ("WIRING",)},
    {"proof_id": "E3.comms_harness.captures_live_paths",
     "property": "The comms capture measures the live M2 and Worker code paths, not a copy of them.",
     "owner": "E3.CommsHarness", "world": "root",
     "evidence_associations": ("Gepetto/E3/comms_harness/tests/test_comms_harness.py::TestCaptureMirrorsLiveCodePaths",),
     "proposed_roles": ("WIRING",)},
    {"proof_id": "S1.health.workspace_root_chain",
     "property": "The workspace root S1 /health emits reaches the Worker preflight end to end.",
     "owner": "S1", "world": "root",
     "evidence_associations": ("Gepetto/EC/file_service/tests/test_health_workspace_root.py",),
     "proposed_roles": ("WIRING",)},
    {"proof_id": "S1.startup_maintenance.stale_approved",
     "property": "Startup maintenance moves stale approved requests to failed and keeps the ones inside the grace.",
     "owner": "S1", "world": "root",
     "evidence_associations": ("Gepetto/EC/file_service/tests/test_startup_maintenance.py",),
     "proposed_roles": ("WIRING",)},
    {"proof_id": "M2.confirmation_hub.payload_integrity",
     "property": "The confirmation hub executes only a payload whose hash matches the staged pre-hash.",
     "owner": "M2", "world": "root",
     "evidence_associations": ("Gepetto/M2/flow/tests/test_confirmation_hub.py",),
     "proposed_roles": ("WIRING",)},
    {"proof_id": "EC.device_agents.binding_on_state_root",
     "property": "Both device-binding entry points default to the state root, never to a source path.",
     "owner": "EC.DeviceAgents", "world": "root", "status": "disputed",
     "evidence_associations": ("Gepetto/EC/device_agents/tests/test_binding.py::"
                               "test_both_entry_points_default_to_the_state_root",),
     "proposed_roles": ("WIRING",)},
    {"proof_id": "M2.ui_endpoint.response_model",
     "property": "Every UI-stable endpoint declares a response_model from an allowed dtos.ui module, and the "
                 "allow-list count is guarded against silent key collisions.",
     "owner": None, "owner_open": "PL R3: owner/admission of Gepetto/tests/ awaits the joint ruling",
     "world": "root",
     "evidence_associations": ("Gepetto/tests/test_dto_discipline.py::test_dto_discipline",
                               "Gepetto/tests/test_dto_discipline.py::test_allowlist_count_matches_expected"),
     "proposed_roles": ("ORACLE", "NON_VACUITY")},
)

# PL R5: the borderline WIRING bindings of WO-P5-B are not frozen. Each stays
# with its current evidence; `recorded` says whether its selector is an
# association of the named proof id today.
DISPUTED = (
    {"binding": 125, "selector": _ML + "test_operations.py",
     "proposed": "a", "proof_id": "EC.mainhost.shares_bootstrap_decision_core", "recorded": True},
    {"binding": 284, "selector": "Gepetto/EC/file_service/tests/test_mcp_writes.py",
     "proposed": "a", "proof_id": "EC.contracts.R26", "recorded": False},
    {"binding": 325, "selector": "Gepetto/EC/file_service/tests/test_mcp_writes.py",
     "proposed": "a", "proof_id": "EC.contracts.R26", "recorded": False},
    {"binding": 302, "selector": "Gepetto/persistence/tests/test_sqlite_floor_and_wal.py",
     "proposed": "a", "proof_id": "persistence.connection_contract", "recorded": False},
    {"binding": 345, "selector": "Gepetto/EC/file_service/tests/test_workspace_root_per_client.py",
     "proposed": "a", "proof_id": "S1.workspace.containment", "recorded": False},
    {"binding": 364, "selector": "Gepetto/EC/device_agents/tests/test_binding.py::"
                                 "test_both_entry_points_default_to_the_state_root",
     "proposed": "b", "proof_id": "EC.device_agents.binding_on_state_root", "recorded": True},
    {"binding": 128, "selector": "Gepetto/EC/profiles/tests/test_cli.py",
     "proposed": "c", "proof_id": None, "recorded": False},
    {"binding": 130, "selector": "Gepetto/EC/profiles/tests/test_reconcile.py::TestAggregation",
     "proposed": "c", "proof_id": None, "recorded": False},
    {"binding": 147, "selector": "Gepetto/EC/profiles/tests/test_cli.py",
     "proposed": "c", "proof_id": None, "recorded": False},
    {"binding": 148, "selector": "Gepetto/EC/profiles/tests/test_provisioning.py",
     "proposed": "c", "proof_id": None, "recorded": False},
    {"binding": 149, "selector": "Gepetto/EC/profiles/tests/test_reconcile.py",
     "proposed": "c", "proof_id": None, "recorded": False},
)
