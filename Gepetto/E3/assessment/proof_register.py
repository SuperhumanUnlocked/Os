"""Assessment-world proof register: properties whose evidence runs in this world.

Same row shape as the root register (`Gepetto/EC/contracts/proof_register_root.py`),
loaded by `Gepetto/EC/contracts/proof_records.py`. Plain data with no imports, so
the Assessment package gains no production edge on EC.
"""

ASSESSMENT_PROOFS = (
    {"proof_id": "E3.assessment.harness_equals_worker",
     "property": "The request the Assessment harness sends is the WorkerBee loop's own: the same messages, "
                 "the same projected tool names and the same tools payload on the wire.",
     "owner": "E3", "world": "assessment",
     "evidence_associations": (
         "Gepetto/E3/assessment/tests/test_governance.py::test_the_harness_request_is_the_worker_loops_own",
         "Gepetto/E3/assessment/tests/test_governance.py::test_a_diverging_harness_request_is_caught",
     ),
     "proposed_roles": ("WIRING",)},
    {"proof_id": "E3.assessment.ec_intake_projection",
     "property": "The Assessment-to-EC intake projection is lossless and asks EC (plan_intake, "
                 "check_generatable, the typed write model) instead of imitating it.",
     "owner": "E3", "world": "assessment",
     "evidence_associations": (
         "Gepetto/E3/assessment/tests/test_ec_projection.py",
         "Gepetto/E3/assessment/tests/test_method_v2_runner.py::test_canonical_or_null_quantization_projects_unchanged",
     ),
     "proposed_roles": ("WIRING",)},
    # --- Phase B-2 -------------------------------------------------------------
    {"proof_id": "E3.assessment.registry_write_boundary",
     "property": "Assessment never mutates the Registry: no production module carries a Registry write surface.",
     "owner": "E3", "world": "assessment", "proposed_roles": ("ORACLE",),
     "evidence_associations": ("Gepetto/E3/assessment/tests/test_registry_write_boundary.py",)},
    {"proof_id": "E3.assessment.standardized_digests",
     "property": "Every standardized inventory entry is pinned to a measured digest.",
     "owner": "E3", "world": "assessment", "proposed_roles": ("NON_VACUITY",),
     "evidence_associations": (
         "Gepetto/E3/assessment/tests/test_inventory.py::test_every_standardized_entry_is_pinned_to_a_measured_digest",)},
    {"proof_id": "E3.assessment.private_task_scorers",
     "property": "Every admitted private task has a scorer.",
     "owner": "E3", "world": "assessment", "proposed_roles": ("NON_VACUITY",),
     "evidence_associations": ("Gepetto/E3/assessment/tests/test_scoring.py::test_every_admitted_private_task_has_a_scorer",)},
    {"proof_id": "E3.assessment.live_oracle_set",
     "property": "The live and oracle smokes hold: oracle readiness, the isolated oracle matrix, and the Coding, "
                 "slice and mirror-harness runs.",
     "owner": "E3", "world": "assessment", "proposed_roles": ("NON_VACUITY",),
     "evidence_associations": (
         "Gepetto/E3/assessment/tests/test_oracle_runtime.py::test_live_oracle_readiness_on_the_configured_wsl_oracle",
         "Gepetto/E3/assessment/tests/test_method_v2_private.py::test_isolated_oracle_matrix",
         "Gepetto/E3/assessment/tests/test_coding.py::test_live_sandbox_smoke",
         "Gepetto/E3/assessment/tests/test_repository.py::test_live_slice_smoke",
         "Gepetto/E3/assessment/tests/test_tool_use.py::test_live_mirror_harness_run_through_the_engine",
     )},
    {"proof_id": "E3.assessment.seed_task_identity",
     "property": "The governance seed task identity and its 480 s limit are pinned.",
     "owner": "E3", "world": "assessment", "proposed_roles": ("ORACLE",),
     "evidence_associations": ("Gepetto/E3/assessment/tests/test_method_v2_private.py",)},
    {"proof_id": "E3.assessment.pretest_engine_seam",
     "property": "Only the execution module imports the pretest engine.",
     "owner": "E3", "world": "assessment", "proposed_roles": ("ORACLE",),
     "evidence_associations": ("Gepetto/E3/assessment/tests/test_pretest.py",)},
    {"proof_id": "E3.assessment.tool_use_oracle",
     "property": "Every tool-use oracle is the registry's own value.",
     "owner": "E3", "world": "assessment", "proposed_roles": ("ORACLE",),
     "evidence_associations": ("Gepetto/E3/assessment/tests/test_tool_use.py::test_every_oracle_is_the_registrys_own_value",)},
)
