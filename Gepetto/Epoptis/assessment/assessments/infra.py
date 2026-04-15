# ============================================================================
# Header_Standard: V1.4
# Component: Epoptis.Assessment
# FilePath: Gepetto/Epoptis/assessment/assessments/infra.py
# Calls: LLM Runtime (OpenAI-compat), Access Service (S1)
# DependsOn: Epoptis.Assessment.config, Epoptis.Assessment.runner
# ============================================================================
# INFRA Assessments — Infrastructure Validation
# ============================================================================
# These tests verify that the LLM runtime and Access Service are
# operational BEFORE running capability tests (FC, CHAT, PERF).
# They do NOT use the multi-turn loop — they are direct HTTP checks.
#
# INFRA-1: LLM endpoint reachable (/v1/models responds)
# INFRA-2: Model discovery (expected model_id found in /v1/models)
# INFRA-3: Simple completion (non-FC chat request, content check)
# INFRA-4: Access Service operational (health + list + repo structure)
#
# Triangle Review: APPROVED (ChatGPT + Gemini, 2026-04-15)
# ============================================================================

import json
import httpx

from Gepetto.Epoptis.assessment.config import (
    ACCESS_CLIENT_ID,
    ACCESS_HEALTH_ENDPOINT,
    PREFLIGHT_TIMEOUT,
)
from Gepetto.Epoptis.assessment.runner import call_llm, TraceLogger


# ────────────────────────────────────────────────────────────
# INFRA-1: LLM Endpoint Reachable
# ────────────────────────────────────────────────────────────
# Pass: HTTP 200 + JSON response with "data" array
# Fail: Timeout, connection refused, non-200, malformed JSON
# ────────────────────────────────────────────────────────────

def run_infra_1(rt_cfg: dict, logger: TraceLogger) -> dict:
    url = f"{rt_cfg['base_url']}/models"
    try:
        resp = httpx.get(url, timeout=PREFLIGHT_TIMEOUT)
    except Exception as e:
        return {"status": "fail", "detail": f"Connection failed: {e}"}

    if resp.status_code != 200:
        return {
            "status": "fail",
            "detail": f"HTTP {resp.status_code}: {resp.text[:200]}",
        }

    try:
        data = resp.json()
    except Exception:
        return {"status": "fail", "detail": "Response is not valid JSON"}

    if "data" not in data:
        return {
            "status": "fail",
            "detail": "Response missing 'data' field",
        }

    model_count = len(data["data"])
    logger.log_turn(1, {
        "role": "infra_check",
        "check": "endpoint_reachable",
        "url": url,
        "status_code": 200,
        "models_found": model_count,
    })

    return {
        "status": "pass",
        "detail": f"/v1/models reachable, {model_count} model(s) loaded",
        "models_found": model_count,
    }


# ────────────────────────────────────────────────────────────
# INFRA-2: Model Discovery
# ────────────────────────────────────────────────────────────
# Pass: model_id from rt_cfg found in models list
# Fail: model_id not found (lists what IS loaded for debugging)
# ────────────────────────────────────────────────────────────

def run_infra_2(rt_cfg: dict, logger: TraceLogger) -> dict:
    url = f"{rt_cfg['base_url']}/models"
    try:
        resp = httpx.get(url, timeout=PREFLIGHT_TIMEOUT)
        data = resp.json()
    except Exception as e:
        return {"status": "fail", "detail": f"Cannot reach /v1/models: {e}"}

    loaded = [m.get("id") for m in data.get("data", [])]
    expected = rt_cfg["model_id"]

    logger.log_turn(1, {
        "role": "infra_check",
        "check": "model_discovery",
        "expected": expected,
        "loaded": loaded,
    })

    if expected in loaded:
        return {
            "status": "pass",
            "detail": f"Model '{expected}' found",
        }
    else:
        return {
            "status": "fail",
            "detail": f"Model '{expected}' not found. Loaded: {loaded}",
            "loaded_models": loaded,
        }


# ────────────────────────────────────────────────────────────
# INFRA-3: Simple Completion
# ────────────────────────────────────────────────────────────
# Non-FC chat request: send "Antworte mit genau einem Wort: Hallo"
# and verify a coherent, content-relevant response arrives.
#
# Pass: finish_reason="stop", non-empty content containing "hallo"
# Fail: Error, timeout, empty response, wrong content, wrong finish
# ────────────────────────────────────────────────────────────

def run_infra_3(rt_cfg: dict, logger: TraceLogger) -> dict:
    messages = [
        {"role": "user", "content": "Antworte mit genau einem Wort: Hallo"},
    ]

    # max_tokens=256: Qwen3 and other thinking models generate <think>
    # blocks that can consume 100+ tokens before the actual response.
    result = call_llm(messages, rt_cfg, tools=None, max_tokens=256)

    if result.get("error"):
        return {
            "status": "fail",
            "detail": f"LLM error: {result.get('message', 'unknown')}",
        }

    choice = result.get("choices", [{}])[0]
    message = choice.get("message", {})
    finish = choice.get("finish_reason", "")
    content = (message.get("content") or "").strip()
    wall_ms = result.get("_wall_clock_ms", 0)

    from Gepetto.Epoptis.assessment.runner import extract_think_block
    _, visible_content = extract_think_block(content)
    visible_content = (visible_content or "").strip()

    logger.log_turn(1, {
        "role": "infra_check",
        "check": "simple_completion",
        "finish_reason": finish,
        "content_chars": len(visible_content),
        "wall_clock_ms": wall_ms,
        "raw_content": visible_content[:200],
    })

    if finish != "stop":
        return {
            "status": "fail",
            "detail": f"Unexpected finish_reason: {finish}",
        }

    if not visible_content:
        return {
            "status": "fail",
            "detail": "Empty response content",
        }

    # Content check: response should contain "hallo" (or close variant)
    # Catches models returning syntactically valid but semantically
    # wrong responses (e.g. "Banane" instead of "Hallo").
    content_relevant = "hallo" in visible_content.lower()

    if not content_relevant:
        return {
            "status": "fail",
            "detail": (
                f"Response doesn't contain 'hallo': "
                f"'{visible_content[:100]}'"
            ),
            "wall_clock_ms": wall_ms,
        }

    return {
        "status": "pass",
        "detail": f"Response OK ({len(visible_content)} chars, {wall_ms}ms)",
        "wall_clock_ms": wall_ms,
        "response_preview": visible_content[:100],
    }


# ────────────────────────────────────────────────────────────
# INFRA-4: Access Service Operational
# ────────────────────────────────────────────────────────────
# Verifies:
#   a) Access Service /health returns "healthy"
#   b) access_list can read Gepetto/ directory
#   c) Known repo structure exists (EC/file_service, EC/router, EC/ui)
#
# Pass: All three sub-checks pass
# Fail: Any sub-check fails (detail says which)
# ────────────────────────────────────────────────────────────

def run_infra_4(rt_cfg: dict, logger: TraceLogger) -> dict:
    access_url = rt_cfg["access_service"]
    headers = {"X-Access-Client-Id": ACCESS_CLIENT_ID}
    sub_results = []

    # Sub-check a: Health
    try:
        resp = httpx.get(
            f"{access_url}{ACCESS_HEALTH_ENDPOINT}",
            timeout=PREFLIGHT_TIMEOUT,
        )
        health_ok = (
            resp.status_code == 200
            and resp.json().get("status") == "healthy"
        )
    except Exception:
        health_ok = False
    sub_results.append(("health", health_ok))

    # Sub-check b: access_list Gepetto/
    try:
        resp = httpx.post(
            f"{access_url}/access_list",
            json={"path": "Gepetto/"},
            headers=headers,
            timeout=PREFLIGHT_TIMEOUT,
        )
        list_ok = (
            resp.status_code == 200
            and resp.json().get("status") == "success"
        )
    except Exception:
        list_ok = False
    sub_results.append(("access_list", list_ok))

    # Sub-check c: Repo structure (known directories)
    structure_ok = False
    try:
        resp = httpx.post(
            f"{access_url}/access_list",
            json={"path": "Gepetto/EC/"},
            headers=headers,
            timeout=PREFLIGHT_TIMEOUT,
        )
        if resp.status_code == 200:
            dirs = resp.json().get("directories", [])
            names = [d.get("name") for d in dirs]
            expected = ["file_service", "router", "ui"]
            structure_ok = all(d in names for d in expected)
    except Exception:
        pass
    sub_results.append(("repo_structure", structure_ok))

    logger.log_turn(1, {
        "role": "infra_check",
        "check": "access_service",
        "sub_results": {name: ok for name, ok in sub_results},
    })

    failed = [name for name, ok in sub_results if not ok]
    if failed:
        return {
            "status": "fail",
            "detail": f"Sub-checks failed: {failed}",
        }

    return {
        "status": "pass",
        "detail": "Access Service operational, repo structure verified",
    }


# ────────────────────────────────────────────────────────────
# Registry
# ────────────────────────────────────────────────────────────

ASSESSMENTS = {
    "INFRA-1": {
        "id": "INFRA-1",
        "category": "INFRA",
        "description": "LLM endpoint reachable (/v1/models)",
        "run": run_infra_1,
    },
    "INFRA-2": {
        "id": "INFRA-2",
        "category": "INFRA",
        "description": "Model discovery (expected model_id loaded)",
        "run": run_infra_2,
    },
    "INFRA-3": {
        "id": "INFRA-3",
        "category": "INFRA",
        "description": "Simple completion (content-validated response)",
        "run": run_infra_3,
    },
    "INFRA-4": {
        "id": "INFRA-4",
        "category": "INFRA",
        "description": "Access Service operational + repo readable",
        "run": run_infra_4,
    },
}
