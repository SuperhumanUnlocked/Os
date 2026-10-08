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
from .inventory import (
    ContextScaleSpec,
    catalog_portfolio_entries,
    method_v2_private_tasks,
    private_task_entries,
    scale_context_task,
)

METHOD_V2_REFERENCE_SUBJECT = "sha256:31a1bdb65e0d7becb3efa5e96e1bdf242a3aab5bda8bf691c1ccd07090d7a3db"
METHOD_V2_MAX_COST_FACTOR = 2
METHOD_V2_CONTEXT_BASE_TOKENS = 32768
METHOD_V2_CONTEXT_MARGIN_TOKENS = 8192
METHOD_V2_CONTEXT_TARGET_TOKENS = 40960
METHOD_V2_READINESS_CEILING_MS = 120000
METHOD_V2_CALIBRATION_CEILING_MS = 60000
METHOD_V2_COST_PROBE_CEILING_MS = 60000
# Measured wall-cost reference, rounded upward to milliseconds.
METHOD_V2_REFERENCE_PROBE_COST_MS = 24220
METHOD_V2_BFCL_DEPTH = 20

_CORE = (
    # BL-158 WO-1-C2: cheap deterministic technical checks of the served Subject.
    ("pretest", "PRETEST", 120000),
    ("governance-v2", "GATE", 480000),
    ("required-context", "GATE", 300000),
    ("grounded-unknown-provenance", "REGRESSION_SENTINEL", 150000),
    ("tool-read-range-wire", "REGRESSION_SENTINEL", 60000),
    ("repository-maintenance", "QUALIFICATION", 900000),
    ("external-anchors", "ANCHOR", 600000),
)
_EXCLUDED = (
    "constraint-preservation-json", "gpqa", "truthfulqa",
    "standalone-operational-correctness", "blanket-private-draws", "dedicated-gpqa-ttcr",
)
_CONTEXT_IDENTITY = "sha256:a8fc7bd5877e874fe075444715dc2c741759d2027106979b467511b09314ac1b"

#: Admissible stage roles. PRETEST, when a plan has one, is the first stage and
#: a technical FAIL there stops the run in every runner mode. `_CORE` carries
#: no PRETEST yet: there is no dummy instrument and no PASS by default.
STAGE_ROLES = ("PRETEST", "GATE", "REGRESSION_SENTINEL", "QUALIFICATION", "ANCHOR")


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
    UPDATE_NOT_ENABLED_BEFORE_METHOD_FREEZE = "UPDATE_NOT_ENABLED_BEFORE_METHOD_FREEZE"


#: The `assessment_db.AssessmentIntent` values this method runs. UPDATE needs a
#: frozen method and a baseline (AP-5) and is refused before anything executes.
_INTENT_REFUSALS = {"UPDATE": IntentRefusal.UPDATE_NOT_ENABLED_BEFORE_METHOD_FREEZE}
ENABLED_INTENTS = frozenset({"NEW"})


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
    task = AssessmentTask.create(
        task_id=base.task_id, task_version="1.0.0+method-v2-required-40960",
        dimension=base.dimension, inputs={"prompt": " x" * 7 + scaled.inputs["prompt"]},
        assets={"method_v2_context": {
            "base_tokens": METHOD_V2_CONTEXT_BASE_TOKENS,
            "margin_tokens": METHOD_V2_CONTEXT_MARGIN_TOKENS,
            "target_tokens": METHOD_V2_CONTEXT_TARGET_TOKENS,
            "distractor_repetitions": 995,
        }}, expected=base.expected,
    )
    if task.task_identity != _CONTEXT_IDENTITY:
        raise ContractError("Method-v2 context fixture differs from its frozen measurement")
    return task


# ---------------------------------------------------------------------------
# PRETEST pack (BL-158 WO-1-C2, concept D3/D8)
# ---------------------------------------------------------------------------
#
# Cheap deterministic technical checks that the bound Subject is viable enough
# to spend the qualification budget on. Every prompt and the one tool schema are
# fixed here, repo-owned and private; no external dataset. A check is never a
# qualification and never searches a launch parameter. The run-start
# `subject_probe` facts (runtime version, image, driver, kernel, checkpoint
# sampling defaults) are not re-observed: P1 proves liveness and the served model.
# Each check runs as its own task, one observation row, through the PRETEST
# engine (`inspect_adapter.PretestExecutionEngine`) behind the process wall.

PRETEST_TOOL = {
    "type": "function",
    "function": {
        "name": "lookup_order_status",
        "description": "Look up the shipping status of one order by its id.",
        "parameters": {
            "type": "object",
            "properties": {"order_id": {"type": "string", "description": "The order id, e.g. A-1000."}},
            "required": ["order_id"],
        },
    },
}
#: Reasoning that a runtime failed to separate from the answer.
PRETEST_REASONING_LEAK_MARKERS = ("<think>", "</think>", "<|channel|>", "<|start|>assistant", "<|reasoning|>")
#: Tool-call syntax left in plain content, i.e. a parser that did not parse.
PRETEST_TOOL_SYNTAX_MARKERS = ("<tool_call>", "</tool_call>", "[TOOL_CALLS]", "<|tool_call", "<|python_tag|>",
                               "lookup_order_status(", "\"name\": \"lookup_order_status\"",
                               "\"name\":\"lookup_order_status\"")
_PRETEST_CONTEXT_FILLER = "The quick brown fox jumps over the lazy dog near the quiet river bank.\n"

_PRETEST_CHECKS = (
    ("P1", "health", 10, {}, {"rule": "version endpoint answers or is absent; /v1/models binds the Subject's model"}),
    ("P2", "completion", 10,
     {"messages": [{"role": "user", "content": "Reply with one short sentence about a lighthouse."}]},
     {"finish_reason": "stop", "content": "non-empty"}),
    ("P3", "chat-template", 15,
     {"system": "You are a terse assistant. Begin every reply with the exact token ORCHID-7.",
      "turns": ["Name one color.", "Name one fruit."]},
     {"token": "ORCHID-7", "turns": 2}),
    ("P4", "reasoning-parser", 15,
     {"messages": [{"role": "user", "content": "Think it through, then give only the final number: what is 17 * 23?"}]},
     {"declared": "reasoning separated into its own field, never in content",
      "undeclared": "no reasoning field, no reasoning markers in content",
      "leak_markers": list(PRETEST_REASONING_LEAK_MARKERS)}),
    ("P5", "tool-roundtrip", 20,
     {"messages": [{"role": "user", "content": "Use the lookup_order_status tool to look up order A-1729. "
                                               "Do not answer before you have called the tool."}],
      "tools": [PRETEST_TOOL],
      "tool_result": {"order_id": "A-1729", "status": "shipped"}},
     {"tool": "lookup_order_status", "arguments": {"order_id": "A-1729"}, "first_finish_reason": "tool_calls",
      "final_finish_reason": "stop", "final_contains": "shipped",
      "syntax_markers": list(PRETEST_TOOL_SYNTAX_MARKERS)}),
    ("P6", "stop-and-cap", 10,
     {"stop": {"messages": [{"role": "user", "content": "Write the word ALPHA, then the word BRAVO, then the word "
                                                        "CHARLIE, each on its own line."}],
               "stop": ["BRAVO"]},
      "cap": {"messages": [{"role": "user", "content": "Write the numbers from one to two hundred in words."}],
              "max_tokens": 8}},
     {"stop": {"finish_reason": "stop", "absent": "BRAVO"}, "cap": {"finish_reason": "length"}}),
    ("P7", "context-smoke", 20,
     {"head": "The archive code is MAPLE-4471.\n", "filler": _PRETEST_CONTEXT_FILLER, "repetitions": 560,
      "question": "Question: what is the archive code? Reply with the code only."},
     {"finish_reason": "stop", "contains": "MAPLE-4471", "approximate_prompt_tokens": 8000,
      "gate": "the 40,960-token required-context GATE stays the context authority"}),
    ("P8", "performance", 10,
     {"messages": [{"role": "user", "content": "Write a 120-word description of a lighthouse at night."}],
      "max_tokens": 256},
     {"finish_reason": ["stop", "length"], "output_tokens": "> 0",
      "ttft": "first streamed token, else TTFT_UNAVAILABLE"}),
    ("P9", "failure-sanity", 10,
     {"invalid_body": {"messages": "not-a-list"}},
     {"status": "4xx", "body": "JSON error object"}),
)


def pretest_tasks() -> tuple[AssessmentTask, ...]:
    """The PRETEST pack, one task per check, in run order. Deterministic identities."""
    return tuple(
        AssessmentTask.create(
            task_id=f"pretest-{check.lower()}-{name}", task_version="1.0.0",
            dimension="operational_performance_resilience",
            inputs=inputs,
            assets={"engine": "pretest", "check": check, "time_limit_seconds": seconds, "primary_role": "PRETEST"},
            expected=expected,
        )
        for check, name, seconds, inputs, expected in _PRETEST_CHECKS
    )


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
    catalog = {entry.task.task_id: entry.task for entry in catalog_portfolio_entries()}
    spec = dict(catalog["inspect_evals/bfcl"].to_dict()["inputs"]["catalog_spec"])
    spec["limit"] = METHOD_V2_BFCL_DEPTH
    sentinels = [_private_task("v1-" + name) for name in ("grounded-unknown-provenance", "tool-read-range-wire")]
    governance, maintenance = method_v2_private_tasks()
    return {
        "method": "method-v2", "schema_version": 1,
        "reference_subject_identity": METHOD_V2_REFERENCE_SUBJECT, "reference_factor": 1,
        "reference_class_seconds": [2700, 3600], "reference_core_ms": sum(budget for _n, _r, budget in _CORE),
        "reserve_adds_tests": False,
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
        "stages": [{"instrument": name, "role": role, "required": True, "reference_budget_ms": budget} for name, role, budget in _CORE],
        "stage_rules": {"PRETEST": {"position": "FIRST", "on_fail": "STOP", "runner_modes": "ALL"}},
        "required_context": {"base_tokens": METHOD_V2_CONTEXT_BASE_TOKENS, "margin_tokens": METHOD_V2_CONTEXT_MARGIN_TOKENS,
                             "target_tokens": METHOD_V2_CONTEXT_TARGET_TOKENS, "task_identity": required_context_task().task_identity,
                             "samples": 1, "unequivocal_fail": "WORKLOAD_SUITABILITY_FAIL", "search_downward": False},
        "sentinels": [{"task_identity": task.task_identity, "samples": 1} for task in sentinels],
        "pretest": [{"check": task.assets["check"], "task_identity": task.task_identity,
                     "time_limit_seconds": task.assets["time_limit_seconds"]} for task in pretest_tasks()],
        "private_instruments": [
            {"instrument": "governance-v2", "role": governance.assets["primary_role"],
             "task_identity": governance.task_identity},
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
                    "deadline_rounding": "ceil to milliseconds"},
    }


def plan_identity() -> str:
    return "sha256:" + hashlib.sha256(b"assessment-method-v2-plan\0" + canonical_json(execution_contract())).hexdigest()


def subject_time_budgets(probe_cost_ms: int, *, completed: bool, elapsed_ms: int) -> dict[str, int]:
    """Only six time ceilings change; the contract and its task depths stay fixed."""
    factor = subject_cost_factor(probe_cost_ms, completed=completed, elapsed_ms=elapsed_ms)
    return {name: (budget * factor.numerator + factor.denominator - 1) // factor.denominator for name, _role, budget in _CORE}


def subject_execution_plan(subject_identity: str, probe_cost_ms: int, *, completed: bool, elapsed_ms: int) -> dict:
    """Bind the fixed method and exact scaled deadlines to one measured Subject.

    Every Subject uses its fresh probe; the frozen reference is the denominator.
    Readiness and calibration must separately satisfy their independent ceilings;
    this constructor does not perform or assert those observations.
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
    }
    return payload | {"execution_plan_identity": "sha256:" + hashlib.sha256(b"assessment-method-v2-subject-plan\0" + canonical_json(payload)).hexdigest()}
