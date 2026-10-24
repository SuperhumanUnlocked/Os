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
)
