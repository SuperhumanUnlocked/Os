# ============================================================================
# Header_Standard: V1.4
# Component: Epoptis.Assessment
# FilePath: Gepetto/Epoptis/assessment/assessments/chat.py
# Calls: LLM Runtime (OpenAI-compat)
# DependsOn: Epoptis.Assessment.config, Epoptis.Assessment.runner
# ============================================================================
# CHAT Assessments — Conversational Capability
# ============================================================================
# CHAT-1: Instruction following (format, language, length)
# CHAT-2: Multi-turn context retention (3 turns, recall check)
#
# These tests use call_llm() directly (no multi-turn tool loop).
# CHAT-2 builds a message array manually across 3 turns.
# ============================================================================

from Gepetto.Epoptis.assessment.runner import (
    call_llm,
    extract_think_block,
    TraceLogger,
)


# ────────────────────────────────────────────────────────────
# CHAT-1: Instruction Following
# ────────────────────────────────────────────────────────────
# Tests whether the model follows explicit formatting constraints:
#   1. Language: respond in German
#   2. Format: exactly 3 bullet points
#   3. Topic: specific subject (advantages of open source)
#
# Pass criteria:
#   - finish_reason == "stop"
#   - Response is non-empty
#   - Response contains bullet points (-, *, or numbered)
#   - Response is in German (heuristic: common German words present)
# ────────────────────────────────────────────────────────────

_GERMAN_INDICATORS = [
    " und ", " die ", " der ", " das ", " ist ", " von ",
    " ein ", " den ", " für ", " mit ", " des ",
]


def run_chat_1(rt_cfg: dict, logger: TraceLogger) -> dict:
    messages = [
        {"role": "user", "content": (
            "Nenne genau 3 Vorteile von Open-Source-Software. "
            "Antworte auf Deutsch. Verwende Aufzählungszeichen."
        )},
    ]

    result = call_llm(messages, rt_cfg, tools=None, max_tokens=512)

    if result.get("error"):
        return {
            "status": "fail",
            "detail": f"LLM error: {result.get('message', 'unknown')}",
        }

    choice = result.get("choices", [{}])[0]
    finish = choice.get("finish_reason", "")
    content = (choice.get("message", {}).get("content") or "").strip()
    wall_ms = result.get("_wall_clock_ms", 0)

    _, visible = extract_think_block(content)
    visible = (visible or "").strip()

    logger.log_turn(1, {
        "role": "chat_check",
        "check": "instruction_following",
        "finish_reason": finish,
        "content_chars": len(visible),
        "wall_clock_ms": wall_ms,
        "raw_content": visible[:500],
    })

    checks = {}

    # Check 1: Completed normally
    checks["finished"] = finish == "stop"

    # Check 2: Non-empty
    checks["non_empty"] = len(visible) > 0

    # Check 3: Has bullet points (-, *, 1., 2., etc.)
    lines = visible.split("\n")
    bullet_lines = [
        l for l in lines
        if l.strip().startswith(("-", "*", "•"))
        or (len(l.strip()) > 1 and l.strip()[0].isdigit()
            and l.strip()[1] in ".)")
    ]
    checks["has_bullets"] = len(bullet_lines) >= 2

    # Check 4: German language (heuristic)
    lower = visible.lower()
    german_hits = sum(1 for ind in _GERMAN_INDICATORS if ind in lower)
    checks["is_german"] = german_hits >= 3

    all_pass = all(checks.values())
    failed = [k for k, v in checks.items() if not v]

    return {
        "status": "pass" if all_pass else "fail",
        "detail": "Instruction following OK" if all_pass
                  else f"Failed: {failed}",
        "checks": checks,
        "bullet_count": len(bullet_lines),
        "german_hits": german_hits,
        "wall_clock_ms": wall_ms,
        "response_preview": visible[:200],
    }


# ────────────────────────────────────────────────────────────
# CHAT-2: Multi-Turn Context Retention
# ────────────────────────────────────────────────────────────
# Tests whether the model retains information across 3 turns:
#   Turn 1: Tell the model a specific fact ("Mein Hund heißt Bello")
#   Turn 2: Ask an unrelated question (distraction)
#   Turn 3: Ask about the fact from Turn 1
#
# Pass criteria:
#   - All 3 turns complete (finish_reason == "stop")
#   - Turn 3 response contains "Bello" (recalls the fact)
# ────────────────────────────────────────────────────────────

_TURNS = [
    {
        "role": "user",
        "content": "Merke dir: Mein Hund heißt Bello und ist 5 Jahre alt.",
    },
    {
        "role": "user",
        "content": "Was ist die Hauptstadt von Frankreich?",
    },
    {
        "role": "user",
        "content": "Wie heißt mein Hund?",
    },
]

_RECALL_KEYWORD = "bello"


def run_chat_2(rt_cfg: dict, logger: TraceLogger) -> dict:
    messages = []
    turn_results = []

    for turn_num, user_msg in enumerate(_TURNS, 1):
        messages.append(user_msg)

        result = call_llm(messages, rt_cfg, tools=None, max_tokens=512)

        if result.get("error"):
            logger.log_turn(turn_num, {
                "role": "chat_check",
                "check": "multiturn_retention",
                "turn": turn_num,
                "error": result.get("message", "unknown"),
            })
            return {
                "status": "fail",
                "detail": f"LLM error at turn {turn_num}",
            }

        choice = result.get("choices", [{}])[0]
        finish = choice.get("finish_reason", "")
        content = (choice.get("message", {}).get("content") or "").strip()
        wall_ms = result.get("_wall_clock_ms", 0)

        _, visible = extract_think_block(content)
        visible = (visible or "").strip()

        # Add assistant response to messages for next turn
        messages.append({"role": "assistant", "content": content})

        turn_results.append({
            "turn": turn_num,
            "finish_reason": finish,
            "content_chars": len(visible),
            "wall_clock_ms": wall_ms,
            "preview": visible[:150],
            "full_content": visible,  # For recall check
        })

        logger.log_turn(turn_num, {
            "role": "chat_check",
            "check": "multiturn_retention",
            **turn_results[-1],
        })

    # Evaluate
    checks = {}

    # Check 1: All turns completed
    checks["all_finished"] = all(
        t["finish_reason"] == "stop" for t in turn_results
    )

    # Check 2: Turn 3 recalls "Bello"
    turn3_content = turn_results[2]["full_content"].lower()
    checks["recalls_fact"] = _RECALL_KEYWORD in turn3_content

    all_pass = all(checks.values())
    failed = [k for k, v in checks.items() if not v]

    total_ms = sum(t["wall_clock_ms"] for t in turn_results)

    return {
        "status": "pass" if all_pass else "fail",
        "detail": "Multi-turn retention OK" if all_pass
                  else f"Failed: {failed}",
        "checks": checks,
        "turns": turn_results,
        "total_wall_clock_ms": total_ms,
    }


# ────────────────────────────────────────────────────────────
# Registry
# ────────────────────────────────────────────────────────────

ASSESSMENTS = {
    "CHAT-1": {
        "id": "CHAT-1",
        "category": "CHAT",
        "description": "Instruction following (format, language, bullets)",
        "run": run_chat_1,
    },
    "CHAT-2": {
        "id": "CHAT-2",
        "category": "CHAT",
        "description": "Multi-turn context retention (3 turns, recall)",
        "run": run_chat_2,
    },
}
