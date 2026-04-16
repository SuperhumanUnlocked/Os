# ============================================================================
# Header_Standard: V1.4
# Component: Epoptis.Assessment
# FilePath: Gepetto/Epoptis/assessment/preflight.py
# Calls: Access Service (S1), LLM Runtime (OpenAI-compat)
# DependsOn: Epoptis.Assessment.config, Epoptis.Assessment.tool_schema
# ============================================================================
# Assessment Center — Preflight Checks
# ============================================================================
# Ported from D:\Lab\Spike\preflight.py (Phase 3 Spike Gate 3.0b)
#
# Every check must pass before the assessment runner starts.
# If a check fails: STOP. Isolate the problem. Don't blame the LLM
# when infrastructure is broken.
#
# Usage (standalone):
#   cd D:\Lab\Gepetto
#   .\venv\Scripts\python.exe -m Gepetto.Epoptis.assessment.preflight \
#       --device proart --runtime vllm --model RedHatAI/Qwen3-14B-NVFP4
#
#   .\venv\Scripts\python.exe -m Gepetto.Epoptis.assessment.preflight \
#       --device proart --runtime ollama --model qwen3:8b --fc-only
#
# Also callable from runner.py via run_preflight().
# ============================================================================

import sys
import json
import time
import argparse

import httpx

from Gepetto.Epoptis.assessment.config import (
    get_runtime_config,
    DEVICES,
    ACCESS_CLIENT_ID,
    ACCESS_HEALTH_ENDPOINT,
    PREFLIGHT_TIMEOUT,
)
from Gepetto.Epoptis.assessment.tool_schema import format_openai_tools


# ============================================================================
# Helpers
# ============================================================================

def check(name: str, passed: bool, detail: str = "") -> bool:
    """Print check result and return pass/fail."""
    icon = "✅" if passed else "❌"
    msg = f"  {icon} {name}"
    if detail:
        msg += f" — {detail}"
    print(msg)
    return passed


def http_get(url: str, timeout: int = None) -> httpx.Response | None:
    """GET with timeout, returns None on any error."""
    try:
        return httpx.get(url, timeout=timeout or PREFLIGHT_TIMEOUT)
    except Exception:
        return None


def http_post(url: str, json_body: dict, headers: dict = None,
              timeout: int = None) -> httpx.Response | None:
    """POST with timeout, returns None on any error."""
    try:
        return httpx.post(
            url, json=json_body, headers=headers,
            timeout=timeout or PREFLIGHT_TIMEOUT,
        )
    except Exception:
        return None


# ============================================================================
# Check 1: Access Service Reachability
# ============================================================================

def check_access_health(access_url: str) -> bool:
    url = f"{access_url}{ACCESS_HEALTH_ENDPOINT}"
    resp = http_get(url)
    if resp is None:
        return check("Access Service reachable", False, f"No response from {url}")
    if resp.status_code != 200:
        return check("Access Service reachable", False, f"HTTP {resp.status_code}")
    data = resp.json()
    healthy = data.get("status") == "healthy"
    return check("Access Service reachable", healthy, json.dumps(data, indent=None))


# ============================================================================
# Check 2: access_list works (proves client_id + IP binding)
# ============================================================================

def check_access_list(access_url: str) -> bool:
    url = f"{access_url}/access_list"
    headers = {"X-Access-Client-Id": ACCESS_CLIENT_ID}
    resp = http_post(url, {"path": "Gepetto/"}, headers)
    if resp is None:
        return check("access_list (Gepetto/)", False, "No response")
    if resp.status_code != 200:
        return check("access_list (Gepetto/)", False,
                      f"HTTP {resp.status_code}: {resp.text[:200]}")
    data = resp.json()
    ok = data.get("status") == "success"
    return check("access_list (Gepetto/)", ok, f"status={data.get('status')}")


# ============================================================================
# Check 3: access_tree works
# ============================================================================

def check_access_tree(access_url: str) -> bool:
    url = f"{access_url}/access_tree"
    headers = {"X-Access-Client-Id": ACCESS_CLIENT_ID}
    resp = http_post(url, {"path": "Gepetto/", "max_depth": 1}, headers)
    if resp is None:
        return check("access_tree", False, "No response")
    if resp.status_code != 200:
        return check("access_tree", False,
                      f"HTTP {resp.status_code}: {resp.text[:200]}")
    data = resp.json()
    ok = data.get("status") == "success"
    return check("access_tree", ok, f"status={data.get('status')}")


# ============================================================================
# Check 4: access_search_content works
# ============================================================================

def check_access_search(access_url: str) -> bool:
    url = f"{access_url}/access_search_content"
    headers = {"X-Access-Client-Id": ACCESS_CLIENT_ID}
    resp = http_post(url, {"query": "PolicyEngine", "path": "Gepetto/"}, headers)
    if resp is None:
        return check("access_search_content", False, "No response")
    if resp.status_code != 200:
        return check("access_search_content", False,
                      f"HTTP {resp.status_code}: {resp.text[:200]}")
    data = resp.json()
    ok = data.get("status") == "success"
    count = data.get("match_count", 0)
    return check("access_search_content", ok,
                  f"status={data.get('status')}, matches={count}")


# ============================================================================
# Check 5: access_read_multi works
# ============================================================================

def check_access_read_multi(access_url: str) -> bool:
    url = f"{access_url}/access_read_multi"
    headers = {"X-Access-Client-Id": ACCESS_CLIENT_ID}
    resp = http_post(
        url,
        {"paths": ["Gepetto/config/runtime.json"], "lines": 5},
        headers,
    )
    if resp is None:
        return check("access_read_multi", False, "No response")
    if resp.status_code != 200:
        return check("access_read_multi", False,
                      f"HTTP {resp.status_code}: {resp.text[:200]}")
    data = resp.json()
    ok = data.get("status") == "success"
    return check("access_read_multi", ok, f"status={data.get('status')}")


# ============================================================================
# Check 6: Gepetto repo structure readable (known dirs exist)
# ============================================================================

def check_repo_structure(access_url: str) -> bool:
    url = f"{access_url}/access_list"
    headers = {"X-Access-Client-Id": ACCESS_CLIENT_ID}
    resp = http_post(url, {"path": "Gepetto/EC/"}, headers)
    if resp is None:
        return check("Gepetto repo structure", False, "No response")
    if resp.status_code != 200:
        return check("Gepetto repo structure", False,
                      f"HTTP {resp.status_code}")
    data = resp.json()
    dirs = data.get("directories", [])
    names = [d.get("name") for d in dirs]
    expected = ["file_service", "router", "ui"]
    found = [d for d in expected if d in names]
    ok = len(found) == len(expected)
    return check("Gepetto repo structure", ok,
                  f"Expected {expected}, found {found}")


# ============================================================================
# Check 7: LLM Runtime reachable (/v1/models)
# ============================================================================

def check_llm_reachable(rt_cfg: dict) -> bool:
    label = f"LLM ({rt_cfg['runtime']})"
    url = f"{rt_cfg['base_url']}/models"
    resp = http_get(url)
    if resp is None:
        return check(f"{label} reachable", False, f"No response from {url}")
    if resp.status_code != 200:
        return check(f"{label} reachable", False, f"HTTP {resp.status_code}")
    data = resp.json()
    models = [m.get("id") for m in data.get("data", [])]
    expected = rt_cfg["model_id"]
    ok = expected in models
    return check(f"{label} reachable", ok,
                  f"models={models}, expected={expected}")


# ============================================================================
# Check 8: LLM FC-capable (minimal tool call — the real gate)
# ============================================================================

def check_llm_fc(rt_cfg: dict) -> bool:
    label = f"LLM FC-capable ({rt_cfg['runtime']})"
    url = f"{rt_cfg['base_url']}/chat/completions"

    tools = format_openai_tools(["access_list"])
    payload = {
        "model": rt_cfg["model_id"],
        "temperature": 0,
        "max_tokens": 512,
        "messages": [
            {"role": "system", "content": "Du bist ein Assistent mit Tool-Zugriff."},
            {"role": "user", "content": "Liste den Inhalt des Ordners Gepetto/"},
        ],
        "tools": tools,
        "tool_choice": "auto",
    }

    print(f"\n  ⏳ FC test running ({rt_cfg['runtime']}, may take 10-30s)...")
    start = time.time()
    try:
        resp = httpx.post(url, json=payload, timeout=60)
    except Exception as e:
        return check(label, False, str(e))
    elapsed = time.time() - start

    if resp.status_code != 200:
        return check(label, False,
                      f"HTTP {resp.status_code}: {resp.text[:300]}")

    data = resp.json()
    choice = data.get("choices", [{}])[0]
    message = choice.get("message", {})
    finish = choice.get("finish_reason", "")
    tool_calls = message.get("tool_calls", [])

    # Success: finish_reason == "tool_calls", at least one call to access_list
    # with valid JSON args containing "path"
    fc_ok = finish == "tool_calls" and len(tool_calls) > 0
    detail_parts = [
        f"finish_reason={finish}",
        f"tool_calls={len(tool_calls)}",
        f"{elapsed:.1f}s",
    ]

    if fc_ok:
        tc = tool_calls[0]
        fn = tc.get("function", {})
        name = fn.get("name", "?")
        args_raw = fn.get("arguments", "{}")
        detail_parts.append(f"name={name}")
        try:
            args = json.loads(args_raw)
            detail_parts.append(f"args={args}")
            if "path" not in args:
                fc_ok = False
                detail_parts.append("MISSING 'path' in args!")
        except json.JSONDecodeError:
            fc_ok = False
            detail_parts.append(f"INVALID JSON: {args_raw[:100]}")

    # Note think block presence
    content = message.get("content", "") or ""
    if "<think>" in content:
        detail_parts.append(f"<think>={len(content)} chars")

    # Token usage
    usage = data.get("usage", {})
    if usage:
        detail_parts.append(
            f"tokens(p={usage.get('prompt_tokens')}, "
            f"c={usage.get('completion_tokens')})"
        )

    return check(label, fc_ok, ", ".join(detail_parts))


# ============================================================================
# Public API: run_preflight()
# ============================================================================

def run_preflight(rt_cfg: dict, fc_only: bool = False) -> dict:
    """
    Run all preflight checks for a given runtime configuration.

    Args:
        rt_cfg: Runtime config dict from config.get_runtime_config()
        fc_only: If True, skip infrastructure checks (Access Service)

    Returns:
        {
            "infra_ok": bool,  # Infrastructure checks passed
            "fc_ok": bool,     # FC capability check passed
            "all_ok": bool,    # All checks passed
        }
    """
    access_url = rt_cfg["access_service"]

    print(f"\n{'='*60}")
    print(f"  Assessment Center — Preflight Checks")
    print(f"  Device:  {rt_cfg['device']}")
    print(f"  Runtime: {rt_cfg['runtime']}")
    print(f"  Model:   {rt_cfg['model_id']}")
    print(f"  LLM URL: {rt_cfg['base_url']}")
    print(f"  Access:  {access_url}")
    print(f"{'='*60}\n")

    infra_results = []

    if not fc_only:
        print("[Infrastructure — Access Service]")
        infra_results.append(check_access_health(access_url))
        infra_results.append(check_access_list(access_url))
        infra_results.append(check_access_tree(access_url))
        infra_results.append(check_access_search(access_url))
        infra_results.append(check_access_read_multi(access_url))
        infra_results.append(check_repo_structure(access_url))
        print()

    print("[LLM Runtime]")
    llm_reachable = check_llm_reachable(rt_cfg)
    infra_results.append(llm_reachable)
    fc_ok = check_llm_fc(rt_cfg)

    infra_ok = all(infra_results)
    all_ok = infra_ok and fc_ok

    all_results = infra_results + [fc_ok]
    passed = sum(all_results)
    total = len(all_results)

    print(f"\n{'='*60}")
    if not infra_ok:
        print(f"  ❌ Result: {passed}/{total} checks passed")
        print(f"  ⛔ STOP. Infrastructure checks failed.")
    elif not fc_ok:
        print(f"  ⚠️ Result: {passed}/{total} checks passed")
        print(f"  ℹ️ FC not available — FC tests will be skipped, other tests proceed.")
    else:
        print(f"  ✅ Result: {passed}/{total} checks passed")
        print(f"  🚀 All clear. Assessment runner can proceed.")
    print(f"{'='*60}\n")

    return {"infra_ok": infra_ok, "fc_ok": fc_ok, "all_ok": all_ok}


# ============================================================================
# CLI Entry Point
# ============================================================================

def main():
    parser = argparse.ArgumentParser(
        description="Assessment Center — Preflight Checks"
    )
    parser.add_argument(
        "--device", required=True,
        choices=list(DEVICES.keys()),
        help="Target device (e.g. proart, spark)",
    )
    parser.add_argument(
        "--runtime", required=True,
        help="Runtime to check (e.g. vllm, ollama)",
    )
    parser.add_argument(
        "--model", required=True,
        help="Model ID (e.g. RedHatAI/Qwen3-14B-NVFP4)",
    )
    parser.add_argument(
        "--fc-only", action="store_true",
        help="Only run LLM/FC checks (skip Access Service checks)",
    )
    args = parser.parse_args()

    rt_cfg = get_runtime_config(args.device, args.runtime, args.model)
    result = run_preflight(rt_cfg, fc_only=args.fc_only)
    sys.exit(0 if result["infra_ok"] else 1)


if __name__ == "__main__":
    main()
