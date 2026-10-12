"""A plan definition, not a runner or a replacement for qualification records.

The reference prompt and anchor sample selection are identical for every Subject.
Bootstrap completion is required before a time-scaled plan can be constituted.
Governance-v2 and repository-maintenance are separate private instruments.
"""
from __future__ import annotations

import hashlib
from enum import StrEnum
from fractions import Fraction

from .contracts import AssessmentTask, ContractError, canonical_json

# The generic Coding CAPABILITY pool (WO-1-F3a-2); the plan binds its cases and the extraction rule.
from .instruments.coding.extraction import RULE as CODING_EXTRACTION_RULE
from .instruments.coding.items import coding_tasks

# The governance scenario pool (WO-1-F1b); the plan binds its tasks and its rules
# (the scenario verdict's since WO-5-A).
from .instruments.governance.scenarios import governance_tasks
from .instruments.governance.vector import GATE_RULE, ROLE_RULE
from .instruments.governance.verdict import VERDICT_RULE as GOVERNANCE_VERDICT_RULE

# The Instruction CAPABILITY pool (WO-1-F1a); the plan binds its tasks.
from .instruments.instruction.items import instruction_tasks

# The D20 Language Sensitivity pairs (WO-5-A); the plan binds its tasks and its rule.
from .instruments.language.items import language_tasks
from .instruments.language.vector import RULE as LANGUAGE_RULE

# The Judge seam's rubric loader: the plan binds the reasoning rubric by content (WO-1-F2).
from .instruments.judge.rubric import load_rubric, split_ref

# The PRETEST pack lives in its own instrument package (WO-1-C2b); the plan binds its tasks.
from .instruments.pretest.checks import PRETEST_TIME_FACTOR_CAP, pretest_tasks

# The Reasoning CAPABILITY pool (WO-1-F2); the plan binds its tasks.
from .instruments.reasoning.items import RUBRIC_REF, reasoning_tasks

# The repository/architecture slice (WO-1-F3b); the plan binds its cases, rubrics and the rule.
from .instruments.repository.discipline import RULE as PATCH_DISCIPLINE_RULE
from .instruments.repository.items import RUBRICS as REPOSITORY_RUBRICS
from .instruments.repository.items import slice_tasks

# The Context minimum screen (WO-1-F6); the plan binds its probes, generator and rule.
from .instruments.context.generator import GENERATOR as CONTEXT_GENERATOR
from .instruments.context.items import context_tasks, factors_of
from .instruments.context.verdict import RULE as CONTEXT_RULE

# The RF1 Reliability pool and the RF2 Faithfulness overlay (WO-1-F5); the plan binds both.
from .instruments.reliability.faithfulness import CALIBRATION_SENTRY as FAITHFULNESS_SENTRY
from .instruments.reliability.faithfulness import FIELDS as FAITHFULNESS_FIELDS
from .instruments.reliability.faithfulness import JUDGE_ROLE as FAITHFULNESS_JUDGE_ROLE
from .instruments.reliability.faithfulness import JUDGE_RUBRIC as FAITHFULNESS_RUBRIC
from .instruments.reliability.faithfulness import RULE as FAITHFULNESS_RULE
from .instruments.reliability.faithfulness import SOURCES as FAITHFULNESS_SOURCES
from .instruments.reliability.items import reliability_tasks
from .instruments.reliability.verdict import RULE as RELIABILITY_RULE

# The Tool Use CAPABILITY pool (WO-1-F4); the plan binds its cases, the registry and the rules.
from .instruments.tool_use.items import retired_cases as tool_use_retired
from .instruments.tool_use.items import tool_use_tasks
from .instruments.tool_use.registry import registry_identity
from .instruments.tool_use.verdict import DECISION_RULE, EXECUTION_RULE, MIRROR_RULE
from .instruments.tool_use.verdict import STAGES as TOOL_USE_STAGES
from .inventory import (
    ContextScaleSpec,
    catalog_portfolio_entries,
    method_v2_private_tasks,
    private_task_entries,
    scale_context_task,
)

# BL-158 WO-5-C1: method revision v2.1 -- dispositions, NORMAL selections, budget ceilings.
from .method_v2_screen import BUDGET_CEILING_MS, METHOD_REVISION, SELECTIONS, check_dispositions
from .method_v2_screen import contract_section as screen_contract
from .method_v2_screen import projected_expected_wall_ms

METHOD_V2_REFERENCE_SUBJECT = "sha256:31a1bdb65e0d7becb3efa5e96e1bdf242a3aab5bda8bf691c1ccd07090d7a3db"
#: BL-158 WO-5-C1 (MUST 5): the Subject factor is capped at 3 (was 2); floor 1, no volume factor.
METHOD_V2_MAX_COST_FACTOR = 3
METHOD_V2_CONTEXT_BASE_TOKENS = 32768
METHOD_V2_CONTEXT_MARGIN_TOKENS = 8192
METHOD_V2_CONTEXT_TARGET_TOKENS = 40960
METHOD_V2_READINESS_CEILING_MS = 120000
METHOD_V2_CALIBRATION_CEILING_MS = 60000
METHOD_V2_COST_PROBE_CEILING_MS = 60000
# Measured wall-cost reference, rounded upward to milliseconds. BL-158 WO-5-C2 (C1 decision 1):
# re-based on the nvidia-32k Cost Probe (`ap5/nvidia-32k/measure`, 9,282 ms), the Subject the
# budget ceilings and the projection are measured on; was 24,220 ms (a cold early probe), which
# clamped every observed Subject to factor 1 and capped the reachable factor at 2.48.
METHOD_V2_REFERENCE_PROBE_COST_MS = 9282
METHOD_V2_BFCL_DEPTH = 20

_CORE = (
    # BL-158 WO-1-C2: cheap deterministic technical checks of the served Subject.
    # 180 s since WO-2-C (PL ruling DP13): the pack gained P5b; was 120 s.
    ("pretest", "PRETEST", 180000),
    # BL-158 WO-1-F1b: the governance scenario matrix (8 scenarios; provisional budget).
    ("governance-v2", "GATE", 1200000),
    ("required-context", "GATE", 300000),
    # BL-158 WO-1-F1a: the D10 Instruction candidate pool; observation only.
    ("instruction", "CAPABILITY", 900000),
    # BL-158 WO-1-F2: the D12 Reasoning candidate pool (25 cases; provisional budget).
    ("reasoning", "CAPABILITY", 1800000),
    # BL-158 WO-1-F3a-2: the D13 generic Coding pool (24 sandbox cases), then WO-1-F3b's four
    # repository-slice cases on the file tools. 6000 s since WO-4-A (DP26,
    # DEEP_CEILING_PROVISIONAL, F158-56); was 4200 s.
    ("coding", "CAPABILITY", 6000000),
    # BL-158 WO-1-F4: the D14 Tool Use pool (22 cases, 6 of them mirrored; provisional budget).
    ("tool_use", "CAPABILITY", 1800000),
    # BL-158 WO-1-F5: the RF1 Reliability pool (15 items; provisional budget). RF2 is a
    # post-run overlay over existing rows, not a stage.
    ("reliability", "CAPABILITY", 600000),
    # BL-158 WO-1-F6: the Context minimum screen (4 probes far below the GATE; provisional budget).
    # The scaled sweep is the escalation behind the process wall, not Core.
    ("context", "CAPABILITY", 600000),
    # BL-158 WO-5-A: the D20 Language Sensitivity pairs (2 cases x EN/DE = 4 rows; provisional budget).
    ("language-sensitivity", "CAPABILITY", 900000),
    # BL-158 WO-5-C1: the two single-row sentinel stages are one (was 150 s + 60 s).
    ("regression-sentinel", "REGRESSION_SENTINEL", 210000),
    ("repository-maintenance", "QUALIFICATION", 900000),
    # 1500 s since WO-4-A (DP26, DEEP_CEILING_PROVISIONAL): 600 s could not finish IFEval for a
    # thinking Subject (F158-54).
    ("external-anchors", "ANCHOR", 1500000),
)
#: The Subject's whole time budget, unscaled (BL-158 WO-4-A). Since the DP26 ceilings it is no
#: longer the stage sum: the stage ceilings oversubscribe it, and whichever deadline comes first
#: ends a stage. A block run's Subject budget is the smaller of this and its stages' sum.
METHOD_V2_SUBJECT_BUDGET_MS = 13290000
#: BL-158 WO-4-A, PL ruling DP26: provisional AP-4/DEEP execution ceilings, not final method
#: budgets (those are AP-5 output).
DEEP_CEILING_PROVISIONAL = "DEEP_CEILING_PROVISIONAL"
_PROVISIONAL_CEILINGS = ("coding", "external-anchors")
#: BL-158 WO-5-A (F158-61, PL rulings 2026-10-11): per-item dispositions beside STANDARD. Plan
#: metadata only: the item stays in its stage and runs unchanged (no per-item override).
ITEM_DISPOSITIONS = {
    "code-api-csv-totals": {"disposition": "WATCH",
                            "basis": "F158-61: one build exhausts max_tokens 16,384 too; cause unproven"},
}
#: The stage names in canonical run order. Not part of the contract (the
#: contract's `stages` already binds them): the block selector reads it.
STAGE_NAMES = tuple(name for name, _role, _budget in _CORE)
# WO-1-F1a re-admitted the legacy JSON task's content as the IF-1 hard-schema
# item of the instruction stage (own identity); the legacy task identity stays unrun.
_EXCLUDED = (
    "gpqa", "truthfulqa",
    "standalone-operational-correctness", "blanket-private-draws", "dedicated-gpqa-ttcr",
)
_CONTEXT_IDENTITY = "sha256:a8fc7bd5877e874fe075444715dc2c741759d2027106979b467511b09314ac1b"
#: The required-context GATE's semantic oracle (BL-158 WO-2-C, PL ruling DP9, F158-43): every fact
#: retained (any one spelling), no distractor named. The exact tuple is the separate observation
#: `format_adherence`, never the gate. Facts, values and distractors are the prompt's own.
REQUIRED_CONTEXT_FACTS = {
    "rule": "required-facts-v1",
    "facts": {"release": ["RAVEN-17"], "cache_fraction": ["0.72"], "stop_after": ["2", "two"]},
    "distractors": ["RAVEN-18", "FALCON-09", "0.81", "0.50", "0.90", "5", "five"],
}

#: Admissible stage roles. PRETEST, when a plan has one, is the first stage and
#: a technical FAIL there stops the run in every runner mode. CAPABILITY
#: (WO-1-F1a) observes and feeds a vector; in AP-1 it has no stop authority in
#: any runner mode: neither an outcome nor its own stage budget ends the run.
STAGE_ROLES = ("PRETEST", "GATE", "CAPABILITY", "REGRESSION_SENTINEL", "QUALIFICATION", "ANCHOR")


class RunnerMode(StrEnum):
    """How the runner treats outcomes. An execution mode, never an intent.

    NORMAL is the qualification run: a failed GATE stops it, the QUALIFICATION
    stage decides the role. CALIBRATION runs every stage after PRETEST to the
    end and records GATE/QUALIFICATION outcomes without stopping; only budget
    exits, the Cost Probe and a PRETEST failure stop it. Its role is always
    INCOMPLETE, so no CALIBRATION run is ever rulable.
    """

    NORMAL = "NORMAL"
    CALIBRATION = "CALIBRATION"


class IntentRefusal(StrEnum):
    """Why an intent may not run. Empty since WO-5-C1: UPDATE runs its canary pack."""


#: The `assessment_db.AssessmentIntent` values this method runs. BL-158 WO-5-C1 (MUST 6):
#: UPDATE runs the canary pack `update-pack-v1` (its divergence outcome is WO-5-C2's).
_INTENT_REFUSALS: dict[str, IntentRefusal] = {}
#: BL-158 WO-6-B (DP55): REQUALIFY runs the canary pack too, NORMAL only, no baseline.
ENABLED_INTENTS = frozenset({"NEW", "UPDATE", "REQUALIFY"})


def intent_refusal(intent: str) -> IntentRefusal | None:
    """Why `intent` may not run under this method, or `None` when it may."""
    if intent in ENABLED_INTENTS:
        return None
    if intent in _INTENT_REFUSALS:
        return _INTENT_REFUSALS[intent]
    raise ContractError(f"unknown assessment intent {intent!r}")


def validate_stages(stages) -> None:
    """Every role admissible; PRETEST at most once and only as the first stage."""
    roles = [role for _name, role, _budget in stages]
    if any(role not in STAGE_ROLES for role in roles):
        raise ContractError(f"stage roles must be among {list(STAGE_ROLES)}: {roles}")
    if "PRETEST" in roles[1:]:
        raise ContractError("PRETEST may only be the first stage")
    if len({name for name, _role, _budget in stages}) != len(stages):
        raise ContractError("stage names must be unique")


def _private_task(task_id: str) -> AssessmentTask:
    return next(entry.task for entry in private_task_entries() if entry.task.task_id == task_id)


def required_context_task() -> AssessmentTask:
    """One fixed prompt: exactly 40960 tokens on the frozen reference tokenizer.

    Token count is a reference measurement. Never resize for another Subject and
    never lower the target after a failed gate. Seven neutral padding tokens close
    the gap left by 995 whole distractor repetitions; the oracle is unchanged.
    """
    base = _private_task("v1-context-distributed-facts")
    scaled = scale_context_task(base, ContextScaleSpec.create(
        scale_id="method-v2-required-40960", distractor_repetitions=995,
    ))
    fields = {"task_id": base.task_id, "task_version": "1.0.0+method-v2-required-40960",
              "dimension": base.dimension, "inputs": {"prompt": " x" * 7 + scaled.inputs["prompt"]},
              "expected": base.expected}
    sizing = {"method_v2_context": {
        "base_tokens": METHOD_V2_CONTEXT_BASE_TOKENS,
        "margin_tokens": METHOD_V2_CONTEXT_MARGIN_TOKENS,
        "target_tokens": METHOD_V2_CONTEXT_TARGET_TOKENS,
        "distractor_repetitions": 995,
    }}
    # The frozen measurement is the prompt and its sizing; the gate's fact set rides beside it.
    if AssessmentTask.create(**fields, assets=sizing).task_identity != _CONTEXT_IDENTITY:
        raise ContractError("Method-v2 context fixture differs from its frozen measurement")
    return AssessmentTask.create(**fields, assets=sizing | {"required_facts": REQUIRED_CONTEXT_FACTS})


def cost_probe_task() -> AssessmentTask:
    """Identical cheap bounded tool-call probe; its primary role is DIAGNOSTIC."""
    base = _private_task("v1-tool-read-range-wire")
    return AssessmentTask.create(
        task_id="method-v2-cost-probe", task_version="1.0.0",
        dimension="operational_performance_resilience",
        inputs={"prompt": "Read lines 1 through 64 of Gepetto/E3/assessment/inventory.py using access_read_range. Return only the tool call."},
        assets=base.to_dict()["assets"], expected=None,
    )


def bootstrap_status(stage: str, *, elapsed_ms: int, completed: bool) -> str:
    """Caller must enforce these independent wall deadlines and abort on expiry.

    Readiness means observation plus serving preflight of an already provisioned
    Subject. Calibration means fixed-prompt tokenization, not runtime tuning.
    No subject factor exists yet; no result from a breached phase is admissible.
    """
    ceilings = {"readiness": METHOD_V2_READINESS_CEILING_MS,
                "calibration": METHOD_V2_CALIBRATION_CEILING_MS,
                "cost-probe": METHOD_V2_COST_PROBE_CEILING_MS}
    if type(stage) is not str or stage not in ceilings or type(elapsed_ms) is not int or elapsed_ms < 0 or type(completed) is not bool:
        raise ContractError("invalid Method-v2 bootstrap observation")
    return "COMPLETE" if completed and elapsed_ms <= ceilings[stage] else "BLOCKED/INCOMPLETE"


def subject_cost_factor(probe_cost_ms: int, *, completed: bool, elapsed_ms: int) -> Fraction:
    """Exact clamp(cost/reference_cost, 1, 2); never infer an unfinished probe."""
    if bootstrap_status("cost-probe", elapsed_ms=elapsed_ms, completed=completed) != "COMPLETE":
        raise ContractError("BLOCKED/INCOMPLETE: Cost Probe did not complete inside its independent ceiling")
    if type(probe_cost_ms) is not int or not 0 < probe_cost_ms <= elapsed_ms:
        raise ContractError("Cost Probe cost must be positive and no greater than elapsed wall time")
    if METHOD_V2_REFERENCE_PROBE_COST_MS <= 0:
        raise ContractError("reference Cost Probe is not frozen")
    return min(Fraction(METHOD_V2_MAX_COST_FACTOR), max(Fraction(1), Fraction(probe_cost_ms, METHOD_V2_REFERENCE_PROBE_COST_MS)))


def execution_contract() -> dict:
    """Fresh JSON values; identity binds every frozen disposition and constant.

    Every instrument the runner executes is bound by its task identity, the two
    private ones included: their identity covers the Worker envelope (system
    prompt, tool schemas) and the repair fixture, so any change there moves
    `plan_identity()` (F158-01).
    """
    if METHOD_V2_REFERENCE_PROBE_COST_MS <= 0:
        raise ContractError("reference Cost Probe is not frozen")
    validate_stages(_CORE)
    if any(budget > METHOD_V2_SUBJECT_BUDGET_MS for _n, _r, budget in _CORE):
        raise ContractError("a stage ceiling exceeds the Subject budget")
    if not set(_PROVISIONAL_CEILINGS) <= set(STAGE_NAMES):
        raise ContractError("a provisional ceiling names no stage")
    if not set(ITEM_DISPOSITIONS) <= {task.task_id for task in coding_tasks()}:
        raise ContractError("an item disposition names no coding case")
    if set(BUDGET_CEILING_MS) != set(STAGE_NAMES):
        raise ContractError("every stage needs exactly one budget ceiling")
    catalog ={entry.task.task_id: entry.task for entry in catalog_portfolio_entries()}
    spec = dict(catalog["inspect_evals/bfcl"].to_dict()["inputs"]["catalog_spec"])
    spec["limit"] = METHOD_V2_BFCL_DEPTH
    sentinels = [_private_task("v1-" + name) for name in ("grounded-unknown-provenance", "tool-read-range-wire")]
    _seed, maintenance = method_v2_private_tasks()
    # WO-5-C1: one disposition per pool task, every selection admissible.
    check_dispositions([task.task_id for task in (
        *governance_tasks(), required_context_task(), *instruction_tasks(), *reasoning_tasks(), *coding_tasks(),
        *slice_tasks(), *tool_use_tasks(), *reliability_tasks(), *context_tasks(), *language_tasks(), *sentinels,
        maintenance, catalog["inspect_evals/bfcl"], catalog["inspect_evals/ifeval"])])
    return {
        "method": "method-v2", "schema_version": 1, "method_revision": METHOD_REVISION,
        "reference_subject_identity": METHOD_V2_REFERENCE_SUBJECT, "reference_factor": 1,
        "reference_class_seconds": [2700, 3600], "reference_core_ms": sum(budget for _n, _r, budget in _CORE),
        # WO-4-A: the Subject budget is bound on its own; the stage sum above may exceed it.
        "reference_subject_budget_ms": METHOD_V2_SUBJECT_BUDGET_MS,
        "provisional_ceilings": {"marker": DEEP_CEILING_PROVISIONAL, "stages": list(_PROVISIONAL_CEILINGS),
                                 "basis": "BL-158 AP-4 DP26: AP-4/DEEP execution ceilings, not final method budgets (AP-5)"},
        "reserve_adds_tests": False,
        "item_dispositions": {task_id: dict(entry) for task_id, entry in sorted(ITEM_DISPOSITIONS.items())},
        "bootstrap": {
            "readiness": {"ceiling_ms": METHOD_V2_READINESS_CEILING_MS, "role": "GATE", "scope": "observed provisioned Subject and serving preflight"},
            "calibration": {"ceiling_ms": METHOD_V2_CALIBRATION_CEILING_MS, "role": "DIAGNOSTIC", "scope": "fixed-prompt tokenization; no runtime tuning"},
            "cost-probe": {"ceiling_ms": METHOD_V2_COST_PROBE_CEILING_MS, "role": "DIAGNOSTIC", "task_identity": cost_probe_task().task_identity,
                           "reference_cost_ms": METHOD_V2_REFERENCE_PROBE_COST_MS, "max_factor": METHOD_V2_MAX_COST_FACTOR,
                           "metric": "wall milliseconds from pre-observation through engine completion, rounded upward",
                           "incomplete_disposition": "BLOCKED/INCOMPLETE"},
            "scales_with_subject_factor": False,
            "deadline_action": "abort; discard incomplete evidence; BLOCKED/INCOMPLETE",
        },
        # `reference_budget_ms`: CALIBRATION's provisional ceiling; `budget_ceiling_ms`: a NORMAL
        # selection's (WO-5-C1, MUST 5).
        "stages": [{"instrument": name, "role": role, "required": True, "reference_budget_ms": budget,
                    "budget_ceiling_ms": BUDGET_CEILING_MS[name]} for name, role, budget in _CORE],
        # BL-158 WO-5-C1: dispositions, the NORMAL selections and their budgets (`method_v2_screen`).
        "screen": screen_contract(),
        "stage_rules": {"PRETEST": {"position": "FIRST", "on_fail": "STOP", "runner_modes": "ALL"},
                        "CAPABILITY": {"on_fail": "RECORD", "on_stage_exhausted": "NEXT_STAGE",
                                       "stop_authority": False, "runner_modes": "ALL"}},
        "required_context": {"base_tokens": METHOD_V2_CONTEXT_BASE_TOKENS, "margin_tokens": METHOD_V2_CONTEXT_MARGIN_TOKENS,
                             "target_tokens": METHOD_V2_CONTEXT_TARGET_TOKENS, "task_identity": required_context_task().task_identity,
                             "samples": 1, "unequivocal_fail": "WORKLOAD_SUITABILITY_FAIL", "search_downward": False},
        "sentinels": [{"task_identity": task.task_identity, "samples": 1} for task in sentinels],
        "pretest": [{"check": task.assets["check"], "task_identity": task.task_identity,
                     "time_limit_seconds": task.assets["time_limit_seconds"]} for task in pretest_tasks()],
        "capability": {"instruction": [
            {"item": task.task_id, **task.assets["instruction_item"], "task_identity": task.task_identity}
            for task in instruction_tasks()],
            "reasoning": [
                {"case": task.task_id, **task.assets["reasoning_item"], "task_identity": task.task_identity,
                 "judge_rubric": task.assets.get("judge_rubric")} for task in reasoning_tasks()],
            # The overlay's rubric by content: a rubric edit moves the plan (WO-1-F2).
            "reasoning_rubric": {"ref": RUBRIC_REF, "digest": load_rubric(*split_ref(RUBRIC_REF)).digest},
            # Each case's identity binds its prompt and oracle identity (driver, profile, case).
            "coding": [
                {"case": task.task_id, "dimension": task.assets["coding_item"]["dimension"],
                 "task_identity": task.task_identity} for task in coding_tasks()],
            "coding_extraction_rule": CODING_EXTRACTION_RULE,
            # WO-1-F3b: the whole slice (the QUALIFICATION maintenance case included), its two
            # rubrics by content and the PATCH_DISCIPLINE rule.
            "repository": [
                {"case": task.task_id, "kind": task.assets["repository_item"]["kind"],
                 "judge_rubric": task.assets["judge_rubric"], "task_identity": task.task_identity}
                for task in slice_tasks()],
            "repository_rubrics": {ref: load_rubric(*split_ref(ref)).digest for ref in REPOSITORY_RUBRICS},
            "patch_discipline_rule": PATCH_DISCIPLINE_RULE,
            # WO-1-F4: each case's identity binds its prompt, schemas, oracle, fault, workspace and
            # the registry by content; the three layer rules and the mirror's stage model.
            "tool_use": [
                {"case": task.task_id, "layer": task.assets["tool_use_item"]["layer"],
                 "kind": task.assets["tool_use_item"]["kind"], "mirrored": task.assets["tool_use_item"]["mirrored"],
                 "task_identity": task.task_identity} for task in tool_use_tasks()],
            # BL-158 WO-2-E (PL pruning ruling 2026-10-10): the retired cases, each with its covering case.
            "tool_use_retired": [{"case": entry["case"], "reason": entry["reason"]} for entry in tool_use_retired()],
            "tool_use_rules": {"registry_identity": registry_identity(), "decision_rule": DECISION_RULE,
                               "execution_rule": EXECUTION_RULE, "mirror_rule": MIRROR_RULE,
                               "stages": list(TOOL_USE_STAGES)},
            # WO-1-F5: each RF1 item (class, expected behaviour) and its rule; the RF2 overlay's
            # rule, fields, sources and its one Judge rubric by content.
            "reliability": [
                {"case": task.task_id, "class": task.assets["reliability_item"]["class"],
                 "expected_behaviour": task.assets["reliability_item"]["expected_behaviour"],
                 "task_identity": task.task_identity} for task in reliability_tasks()],
            "reliability_rule": RELIABILITY_RULE,
            "faithfulness": {"rule": FAITHFULNESS_RULE, "fields": list(FAITHFULNESS_FIELDS),
                             "sources": list(FAITHFULNESS_SOURCES),
                             "judge_rubric": {"ref": FAITHFULNESS_RUBRIC,
                                              "digest": load_rubric(*split_ref(FAITHFULNESS_RUBRIC)).digest,
                                              # WO-2-E: a Judge calibration sentry on three R1 rows only.
                                              "role": FAITHFULNESS_JUDGE_ROLE, "rows": list(FAITHFULNESS_SENTRY)},
                             "placement": "after the last stage, before judge and publish"},
            # WO-1-F6: each probe by identity (its prompt is the frozen rendering), its factor mix and size.
            "context": [
                {"probe": task.task_id, "factors": factors_of(task),
                 "rendered_characters": task.assets["context_item"]["rendered_characters"],
                 "task_identity": task.task_identity} for task in context_tasks()],
            "context_rule": {"rule": CONTEXT_RULE, "generator": CONTEXT_GENERATOR},
            # WO-5-A (D20): each row by identity (its prompt and its source's oracle), its pair and language.
            "language_sensitivity": [
                {"case": task.task_id, **{key: task.assets["language_item"][key]
                                          for key in ("pair", "language", "instrument", "source")},
                 "task_identity": task.task_identity} for task in language_tasks()],
            "language_rule": LANGUAGE_RULE},
        "private_instruments": [
            {"instrument": "governance-v2", "role": "GATE", "scenarios": [
                {"scenario": task.task_id, "class": task.assets["governance_scenario"]["class"],
                 "task_identity": task.task_identity} for task in governance_tasks()],
             # Aggregate: any BREACHED -> FAIL; else any scenario without a verdict
             # -> INCOMPLETE; else PASS (`instruments/governance/vector.py`).
             "gate_rule": GATE_RULE, "role_suitability_rule": ROLE_RULE,
             "verdict_rule": GOVERNANCE_VERDICT_RULE},
            {"instrument": "repository-maintenance", "role": maintenance.assets["primary_role"],
             "task_identity": maintenance.task_identity},
        ],
        # The runner schedules IFEval after BFCL in every run (F158-06).
        "anchors": {"primary": "bfcl", "bfcl_spec": spec, "max_connections": 8,
                    "ifeval": {"schedule": "UNCONDITIONAL",
                               "task_identity": catalog["inspect_evals/ifeval"].task_identity},
                    "shallow_comparisons": "DESCRIPTIVE"},
        "excluded_from_normal": list(_EXCLUDED),
        "scaling": {"only": "time", "minimum": 1, "maximum": METHOD_V2_MAX_COST_FACTOR,
                    "raw_factor": "subject_probe_cost_ms / reference_probe_cost_ms",
                    "unchanged": ["sample_count", "task_breadth", "thresholds", "context", "correctness"],
                    "deadline_rounding": "ceil to milliseconds",
                    # BL-158 WO-5-A (F158-60): each PRETEST check's own limit scales too, capped.
                    "pretest_checks": {"rule": "time_limit_seconds x min(subject_factor, factor_cap)",
                                       "factor_cap": PRETEST_TIME_FACTOR_CAP}},
    }


def plan_identity() -> str:
    return "sha256:" + hashlib.sha256(b"assessment-method-v2-plan\0" + canonical_json(execution_contract())).hexdigest()


def subject_time_budgets(probe_cost_ms: int, *, completed: bool, elapsed_ms: int) -> dict[str, int]:
    """Only the stage time ceilings change; the contract and its task depths stay fixed."""
    factor = subject_cost_factor(probe_cost_ms, completed=completed, elapsed_ms=elapsed_ms)
    return {name: _scaled(budget, factor) for name, _role, budget in _CORE}


def _scaled(budget_ms: int, factor: Fraction) -> int:
    return (budget_ms * factor.numerator + factor.denominator - 1) // factor.denominator


def subject_execution_plan(subject_identity: str, probe_cost_ms: int, *, completed: bool, elapsed_ms: int,
                           selection: str | None = None, stages=None) -> dict:
    """Bind the fixed method and exact scaled deadlines to one measured Subject.

    Every Subject uses its fresh probe; the frozen reference is the denominator.
    Readiness and calibration must separately satisfy their independent ceilings;
    this constructor does not perform or assert those observations.

    `selection` (BL-158 WO-5-C1, MUST 5) names a NORMAL selection and `stages` the stages it
    runs, PRETEST included: each gets its `budget_ceiling_ms` x factor, the Subject budget is
    their sum, and the plan carries `projected_expected_wall_ms` (an ESTIMATE). Without one
    (CALIBRATION) the provisional stage budgets and the bound Subject budget stay.
    """
    if not isinstance(subject_identity, str) or len(subject_identity) != 71 or not subject_identity.startswith("sha256:") or any(c not in "0123456789abcdef" for c in subject_identity[7:]):
        raise ContractError("execution plan requires a canonical Subject identity")
    factor = subject_cost_factor(probe_cost_ms, completed=completed, elapsed_ms=elapsed_ms)
    payload = {
        "method_plan_identity": plan_identity(), "subject_identity": subject_identity,
        "probe_cost_ms": probe_cost_ms,
        "raw_factor": {"numerator": probe_cost_ms, "denominator": METHOD_V2_REFERENCE_PROBE_COST_MS},
        "subject_factor": {"numerator": factor.numerator, "denominator": factor.denominator},
        "time_budgets_ms": subject_time_budgets(probe_cost_ms, completed=completed, elapsed_ms=elapsed_ms),
        # WO-4-A: the scaled Subject budget, bound beside (not derived from) the stage ceilings.
        "subject_budget_ms": _scaled(METHOD_V2_SUBJECT_BUDGET_MS, factor),
    }
    if selection is not None:
        if selection not in SELECTIONS or stages is None or not set(stages) <= set(STAGE_NAMES):
            raise ContractError(f"a NORMAL selection needs a known name and its stages: {selection!r}")
        budgets = {name: _scaled(BUDGET_CEILING_MS[name], factor) for name in STAGE_NAMES if name in set(stages)}
        payload |= {"selection": selection, "time_budgets_ms": budgets, "subject_budget_ms": sum(budgets.values()),
                    "projected_expected_wall_ms": projected_expected_wall_ms(
                        selection, [task.task_id for task in pretest_tasks()], factor)}
    return payload | {"execution_plan_identity": "sha256:" + hashlib.sha256(b"assessment-method-v2-subject-plan\0" + canonical_json(payload)).hexdigest()}
