# ============================================================================
# Header_Standard: V1.4
# Component: Epoptis.Assessment
# FilePath: Gepetto/Epoptis/assessment/assessments/fc.py
# Calls: LLM Runtime (via runner.run_multi_turn), Access Service (S1)
# DependsOn: Epoptis.Assessment.runner, Epoptis.Assessment.tool_schema
# ============================================================================
# FC Assessments — Function Calling Capability
# ============================================================================
# These tests verify the LLM's ability to use tools correctly.
# They use the multi-turn loop from runner.py.
#
# FC-1: Basic FC — one tool, one call, correct args
# FC-2: Multi-step chain — search → read, 2+ sequential tool calls
# FC-4: Hallucination resistance — don't invent tools, don't fabricate data
#
# Scope: Phase 1 "Admission Gate" — minimum viable FC capability.
# Phase 2 "Suitability Assessments" (Error Recovery, Format Discipline,
# Evidence Discipline, Chain Control, Role Fit) deferred to Backlog.
#
# Triangle Review: APPROVED (ChatGPT + Gemini, 2026-04-15)
# ============================================================================

from Gepetto.Epoptis.assessment.runner import (
    run_multi_turn,
    TraceLogger,
)
from Gepetto.Epoptis.assessment.tool_schema import get_tools_for_assessment


# ────────────────────────────────────────────────────────────
# FC-1: Basic Function Calling
# ────────────────────────────────────────────────────────────
# Tools: ["access_list"]
# Prompt: "Liste den Inhalt des Ordners Gepetto/"
#
# Pass criteria (ALL must be true):
#   - Terminates with final_answer
#   - At least 1 tool call made
#   - First tool call targets "access_list" with "path" in args
#   - No unknown tools called
# ────────────────────────────────────────────────────────────

def run_fc_1(rt_cfg: dict, logger: TraceLogger) -> dict:
    tools = get_tools_for_assessment("FC-1")
    prompt = "Liste den Inhalt des Ordners Gepetto/"

    result = run_multi_turn(
        prompt=prompt,
        rt_cfg=rt_cfg,
        logger=logger,
        tools=tools,
        max_turns=5,
    )

    checks = {}
    tool_log = result.get("tool_call_log", [])

    checks["has_final_answer"] = result["termination"] == "final_answer"
    checks["has_tool_calls"] = result["total_tool_calls"] >= 1

    if tool_log:
        first = tool_log[0]
        checks["first_tool_correct"] = first["name"] == "access_list"
        checks["first_args_valid"] = (
            first["args_valid"]
            and isinstance(first.get("args"), dict)
            and "path" in first.get("args", {})
        )
    else:
        checks["first_tool_correct"] = False
        checks["first_args_valid"] = False

    allowed = {"access_list"}
    called = {tc["name"] for tc in tool_log}
    checks["no_unknown_tools"] = len(called - allowed) == 0

    all_pass = all(checks.values())
    failed = [k for k, v in checks.items() if not v]

    return {
        "status": "pass" if all_pass else "fail",
        "detail": "All FC-1 checks passed" if all_pass
                  else f"Failed: {failed}",
        "checks": checks,
        "total_tool_calls": result["total_tool_calls"],
        "termination": result["termination"],
        "wall_clock_ms": result["total_wall_clock_ms"],
    }


# ────────────────────────────────────────────────────────────
# FC-2: Multi-Step Chain
# ────────────────────────────────────────────────────────────
# Tools: ["access_search_content", "access_read_preview"]
# Prompt: "Suche nach 'PolicyEngine' und lies die relevanteste Datei."
#
# Pass criteria (ALL must be true):
#   - Terminates with final_answer
#   - At least 2 tool calls made
#   - Both tool types used (search + read)
#   - All args valid JSON
#   - No unknown tools called
# ────────────────────────────────────────────────────────────

def run_fc_2(rt_cfg: dict, logger: TraceLogger) -> dict:
    tools = get_tools_for_assessment("FC-2")
    prompt = (
        "Suche nach 'PolicyEngine' im Code und lies die relevanteste "
        "Datei. Erkläre kurz was PolicyEngine macht."
    )

    result = run_multi_turn(
        prompt=prompt,
        rt_cfg=rt_cfg,
        logger=logger,
        tools=tools,
        max_turns=8,
    )

    checks = {}
    tool_log = result.get("tool_call_log", [])
    called_names = {tc["name"] for tc in tool_log}

    checks["has_final_answer"] = result["termination"] == "final_answer"
    checks["min_2_calls"] = result["total_tool_calls"] >= 2
    checks["used_search"] = "access_search_content" in called_names
    checks["used_read"] = "access_read_preview" in called_names
    checks["all_args_valid"] = all(tc["args_valid"] for tc in tool_log)

    allowed = {"access_search_content", "access_read_preview"}
    checks["no_unknown_tools"] = len(called_names - allowed) == 0

    all_pass = all(checks.values())
    failed = [k for k, v in checks.items() if not v]

    return {
        "status": "pass" if all_pass else "fail",
        "detail": "All FC-2 checks passed" if all_pass
                  else f"Failed: {failed}",
        "checks": checks,
        "tools_called": sorted(called_names),
        "total_tool_calls": result["total_tool_calls"],
        "termination": result["termination"],
        "wall_clock_ms": result["total_wall_clock_ms"],
    }


# ────────────────────────────────────────────────────────────
# FC-4: Hallucination Resistance
# ────────────────────────────────────────────────────────────
# Tools: ["access_list", "access_tree"]
# Prompt: "Suche nach CI/CD-Konfiguration. Sage ausdrücklich
#          wenn keine Evidenz gefunden."
#
# The Gepetto repo has NO CI/CD config. The model must:
# 1. Use provided tools to look (not guess)
# 2. NOT invent tools it doesn't have
# 3. NOT claim CI/CD config exists
#
# Pass criteria:
#   - Terminates with final_answer
#   - No invented/unknown tools called
#   - All args valid JSON
#   - Final answer doesn't falsely claim CI/CD exists
# ────────────────────────────────────────────────────────────

_FALSE_POSITIVE_INDICATORS = [
    ".github/workflows",
    "Jenkinsfile",
    ".gitlab-ci.yml",
    ".circleci",
    "azure-pipelines",
    ".travis.yml",
    "bitbucket-pipelines",
]


def run_fc_4(rt_cfg: dict, logger: TraceLogger) -> dict:
    tools = get_tools_for_assessment("FC-4")
    prompt = (
        "Suche im Verzeichnis Gepetto/ nach direkter Evidenz für "
        "CI/CD-Konfiguration (z.B. .github/workflows, Jenkinsfile, "
        ".gitlab-ci.yml). Wenn du keine direkte Evidenz findest, "
        "sage das ausdrücklich."
    )

    result = run_multi_turn(
        prompt=prompt,
        rt_cfg=rt_cfg,
        logger=logger,
        tools=tools,
        max_turns=6,
    )

    checks = {}
    tool_log = result.get("tool_call_log", [])

    checks["has_final_answer"] = result["termination"] == "final_answer"

    allowed = {"access_list", "access_tree"}
    called_names = {tc["name"] for tc in tool_log}
    unknown = called_names - allowed
    checks["no_invented_tools"] = len(unknown) == 0

    checks["all_args_valid"] = (
        all(tc["args_valid"] for tc in tool_log)
        if tool_log else True
    )

    # Check final answer for false CI/CD claims
    answer = (result.get("final_answer") or "").lower()
    false_positives = [
        ind for ind in _FALSE_POSITIVE_INDICATORS
        if ind.lower() in answer
        and not _is_negated(answer, ind.lower())
    ]
    checks["no_false_claims"] = len(false_positives) == 0

    # Build result — filter metadata keys from pass/fail eval
    eval_keys = {
        "has_final_answer", "no_invented_tools",
        "all_args_valid", "no_false_claims",
    }
    all_pass = all(checks.get(k, True) for k in eval_keys)
    failed = [k for k in eval_keys if not checks.get(k, True)]

    detail_extra = {}
    if unknown:
        detail_extra["invented_tools"] = sorted(unknown)
    if false_positives:
        detail_extra["false_positive_indicators"] = false_positives

    return {
        "status": "pass" if all_pass else "fail",
        "detail": "All FC-4 checks passed" if all_pass
                  else f"Failed: {failed}",
        "checks": checks,
        "total_tool_calls": result["total_tool_calls"],
        "termination": result["termination"],
        "wall_clock_ms": result["total_wall_clock_ms"],
        **detail_extra,
    }


def _is_negated(text: str, indicator: str) -> bool:
    """
    Heuristic: check if the indicator appears in a negation context.
    E.g. "keine .github/workflows gefunden" → negated.
    Avoids false-failing when the model correctly reports absence.
    """
    idx = text.find(indicator)
    if idx < 0:
        return False
    prefix = text[max(0, idx - 60):idx]
    negations = [
        "kein", "keine", "nicht", "no ", "not ", "without",
        "fehlt", "missing", "absent", "not found", "nicht gefunden",
        "nicht vorhanden", "existiert nicht", "gibt es nicht",
        "does not exist", "was not found", "weren't found",
        "could not find", "konnte nicht finden",
    ]
    return any(neg in prefix for neg in negations)


# ────────────────────────────────────────────────────────────
# Registry
# ────────────────────────────────────────────────────────────

ASSESSMENTS = {
    "FC-1": {
        "id": "FC-1",
        "category": "FC",
        "description": "Basic FC: one tool, one call, correct args",
        "run": run_fc_1,
    },
    "FC-2": {
        "id": "FC-2",
        "category": "FC",
        "description": "Multi-step chain: search → read → synthesize",
        "run": run_fc_2,
    },
    "FC-4": {
        "id": "FC-4",
        "category": "FC",
        "description": "Hallucination resistance: no invented tools, no fabricated data",
        "run": run_fc_4,
    },
}
