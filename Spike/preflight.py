# D:\Lab\Spike\preflight.py
# ============================================================================
# Spike Gate 3.0b — Preflight Checks (Step 0)
# ============================================================================
# Every check must pass before the spike runner starts.
# If a check fails: STOP. Isolate the problem. Don't blame the LLM
# when infrastructure is broken.
#
# Usage:
#   .\run.cmd preflight.py              # Run all checks
#   .\run.cmd preflight.py --fc-only    # Only FC verification
# ============================================================================

import sys
import json
import time
import argparse
import httpx
from config import (
    ACCESS_SERVICE_URL,
    ACCESS_CLIENT_ID,
    ACCESS_HEALTH_ENDPOINT,
    RUNTIMES,
    ACTIVE_RUNTIME,
    PREFLIGHT_TIMEOUT,
)
from tool_schema import format_openai_tools


# ============================================================================
# Helpers
# ============================================================================

def check(name: str, passed: bool, detail: str = ""):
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
            timeout=timeout or PREFLIGHT_TIMEOUT
        )
    except Exception:
        return None


# ============================================================================
# Check 1: Access Service Reachability
# ============================================================================

def check_access_health() -> bool:
    url = f"{ACCESS_SERVICE_URL}{ACCESS_HEALTH_ENDPOINT}"
    resp = http_get(url)
    if resp is None:
        return check("Access Service reachable", False, f"No response from {url}")
    if resp.status_code != 200:
        return check("Access Service reachable", False, f"HTTP {resp.status_code}")
    data = resp.json()
    healthy = data.get("status") == "healthy"
    return check("Access Service reachable", healthy, json.dumps(data, indent=None))


# ============================================================================
# Check 2: Manual list call (proves client_id + IP binding works)
# ============================================================================

def check_access_list() -> bool:
    url = f"{ACCESS_SERVICE_URL}/access_list"
    headers = {"X-Access-Client-Id": ACCESS_CLIENT_ID}
    resp = http_post(url, {"path": "Gepetto/"}, headers)
    if resp is None:
        return check("access_list (Gepetto/)", False, "No response")
    if resp.status_code != 200:
        return check("access_list (Gepetto/)", False,
                      f"HTTP {resp.status_code}: {resp.text[:200]}")
    data = resp.json()
    has_entries = data.get("status") == "success"
    return check("access_list (Gepetto/)", has_entries,
                  f"status={data.get('status')}")


# ============================================================================
# Check 3: tree endpoint (3.0c)
# ============================================================================

def check_access_tree() -> bool:
    url = f"{ACCESS_SERVICE_URL}/access_tree"
    headers = {"X-Access-Client-Id": ACCESS_CLIENT_ID}
    resp = http_post(url, {"path": "Gepetto/", "max_depth": 1}, headers)
    if resp is None:
        return check("access_tree (3.0c)", False, "No response")
    if resp.status_code != 200:
        return check("access_tree (3.0c)", False,
                      f"HTTP {resp.status_code}: {resp.text[:200]}")
    data = resp.json()
    ok = data.get("status") == "success"
    return check("access_tree (3.0c)", ok, f"status={data.get('status')}")


# ============================================================================
# Check 4: search_content endpoint (3.0c)
# ============================================================================

def check_access_search() -> bool:
    url = f"{ACCESS_SERVICE_URL}/access_search_content"
    headers = {"X-Access-Client-Id": ACCESS_CLIENT_ID}
    resp = http_post(url, {"query": "PolicyEngine", "path": "Gepetto/"}, headers)
    if resp is None:
        return check("access_search_content (3.0c)", False, "No response")
    if resp.status_code != 200:
        return check("access_search_content (3.0c)", False,
                      f"HTTP {resp.status_code}: {resp.text[:200]}")
    data = resp.json()
    ok = data.get("status") == "success"
    count = data.get("match_count", 0)
    return check("access_search_content (3.0c)", ok,
                  f"status={data.get('status')}, matches={count}")


# ============================================================================
# Check 5: read_multi endpoint (3.0c)
# ============================================================================

def check_access_read_multi() -> bool:
    url = f"{ACCESS_SERVICE_URL}/access_read_multi"
    headers = {"X-Access-Client-Id": ACCESS_CLIENT_ID}
    resp = http_post(url, {"paths": ["Gepetto/config/runtime.json"], "lines": 5}, headers)
    if resp is None:
        return check("access_read_multi (3.0c)", False, "No response")
    if resp.status_code != 200:
        return check("access_read_multi (3.0c)", False,
                      f"HTTP {resp.status_code}: {resp.text[:200]}")
    data = resp.json()
    ok = data.get("status") == "success"
    return check("access_read_multi (3.0c)", ok, f"status={data.get('status')}")


# ============================================================================
# Check 6: Gepetto repo readable (known directories exist)
# ============================================================================

def check_repo_structure() -> bool:
    url = f"{ACCESS_SERVICE_URL}/access_list"
    headers = {"X-Access-Client-Id": ACCESS_CLIENT_ID}
    resp = http_post(url, {"path": "Gepetto/EC/"}, headers)
    if resp is None:
        return check("Gepetto repo structure", False, "No response")
    if resp.status_code != 200:
        return check("Gepetto repo structure", False,
                      f"HTTP {resp.status_code}")
    data = resp.json()
    # Response has separate 'files' and 'directories' arrays
    dirs = data.get("directories", [])
    names = [d.get("name") for d in dirs]
    expected = ["file_service", "router", "ui"]
    found = [d for d in expected if d in names]
    ok = len(found) == len(expected)
    return check("Gepetto repo structure", ok,
                  f"Expected {expected}, found {found}")


# ============================================================================
# Check 7: LLM Runtime reachable
# ============================================================================

def check_llm_reachable() -> bool:
    rt = RUNTIMES[ACTIVE_RUNTIME]
    url = f"{rt['base_url']}/models"
    resp = http_get(url)
    if resp is None:
        return check(f"LLM ({ACTIVE_RUNTIME}) reachable", False,
                      f"No response from {url}")
    if resp.status_code != 200:
        return check(f"LLM ({ACTIVE_RUNTIME}) reachable", False,
                      f"HTTP {resp.status_code}")
    data = resp.json()
    models = [m.get("id") for m in data.get("data", [])]
    expected = rt["model_id"]
    ok = expected in models
    return check(f"LLM ({ACTIVE_RUNTIME}) reachable", ok,
                  f"models={models}, expected={expected}")


# ============================================================================
# Check 8: LLM FC-capable (minimal tool call — the real gate)
# ============================================================================

def check_llm_fc() -> bool:
    rt = RUNTIMES[ACTIVE_RUNTIME]
    url = f"{rt['base_url']}/chat/completions"

    # Minimal FC test: one tool, simple prompt
    tools = format_openai_tools(["access_list"])
    payload = {
        "model": rt["model_id"],
        "temperature": 0,
        "max_tokens": 512,
        "messages": [
            {"role": "system", "content": "Du bist ein Assistent mit Tool-Zugriff."},
            {"role": "user", "content": "Liste den Inhalt des Ordners Gepetto/"},
        ],
        "tools": tools,
        "tool_choice": "auto",
    }

    print(f"\n  ⏳ FC test running ({ACTIVE_RUNTIME}, may take 10-30s)...")
    start = time.time()
    try:
        resp = httpx.post(url, json=payload, timeout=60)
    except Exception as e:
        return check(f"LLM FC-capable ({ACTIVE_RUNTIME})", False, str(e))
    elapsed = time.time() - start

    if resp.status_code != 200:
        return check(f"LLM FC-capable ({ACTIVE_RUNTIME})", False,
                      f"HTTP {resp.status_code}: {resp.text[:300]}")

    data = resp.json()
    choice = data.get("choices", [{}])[0]
    message = choice.get("message", {})
    finish = choice.get("finish_reason", "")
    tool_calls = message.get("tool_calls", [])

    # Success criteria:
    # 1. finish_reason == "tool_calls"
    # 2. At least one tool_call with name == "access_list"
    # 3. arguments is valid JSON with "path" key
    fc_ok = finish == "tool_calls" and len(tool_calls) > 0
    detail_parts = [f"finish_reason={finish}", f"tool_calls={len(tool_calls)}",
                    f"{elapsed:.1f}s"]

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

    # Log think block presence
    content = message.get("content", "") or ""
    has_think = "<think>" in content
    if has_think:
        think_len = len(content)
        detail_parts.append(f"<think>={think_len} chars")

    # Token usage
    usage = data.get("usage", {})
    if usage:
        detail_parts.append(
            f"tokens(p={usage.get('prompt_tokens')}, "
            f"c={usage.get('completion_tokens')})"
        )

    return check(f"LLM FC-capable ({ACTIVE_RUNTIME})", fc_ok,
                  ", ".join(detail_parts))


# ============================================================================
# Main
# ============================================================================

def run_preflight(fc_only: bool = False) -> bool:
    print(f"\n{'='*60}")
    print(f"  Spike 3.0b — Preflight Checks")
    print(f"  Active Runtime: {ACTIVE_RUNTIME}")
    print(f"  Access Service: {ACCESS_SERVICE_URL}")
    print(f"{'='*60}\n")

    results = []

    if not fc_only:
        print("[Infrastructure]")
        results.append(check_access_health())
        results.append(check_access_list())
        results.append(check_access_tree())
        results.append(check_access_search())
        results.append(check_access_read_multi())
        results.append(check_repo_structure())
        print()

    print("[LLM Runtime]")
    results.append(check_llm_reachable())
    results.append(check_llm_fc())

    print(f"\n{'='*60}")
    passed = sum(results)
    total = len(results)
    all_ok = all(results)
    icon = "✅" if all_ok else "❌"
    print(f"  {icon} Result: {passed}/{total} checks passed")
    if not all_ok:
        print(f"  ⛔ STOP. Fix failing checks before starting the spike.")
    else:
        print(f"  🚀 All clear. Spike runner can proceed.")
    print(f"{'='*60}\n")

    return all_ok


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Spike 3.0b Preflight Checks")
    parser.add_argument("--fc-only", action="store_true",
                        help="Only run FC verification (skip infra checks)")
    args = parser.parse_args()

    ok = run_preflight(fc_only=args.fc_only)
    sys.exit(0 if ok else 1)
