# ---
# Header_Standard: "V1.4"
# Title: "S5 Preflight Verification"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.WorkerBee.Preflight"
# FilePath: "Gepetto/EC/workerbee/preflight.py"
# Layer: "Execution"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: >
#   Preflight verification before worker loop starts. Checks: S1 health,
#   vLLM health + model loaded, execution profile exists, context budget
#   alignment (AD-3.4). All checks must pass or task never starts.
# DocID: "wb-preflight-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.FileService.HttpAdapter"
# DependsOn:
#   - "pip:httpx@0.27.0"
# ---

"""
Preflight Verification (WP 3.1 §3.4, AD-3.4)

Every check must pass before the worker loop starts.
If any check fails → preflight_failed, task never executes.

Checks:
  1. S1 Access Service health (tools endpoint)
  2. vLLM health + correct model loaded
  3. Execution profile exists for requested model_profile
  4. Context budget: governance context_limit ≤ runtime max-model-len (AD-3.4)

Design:
  - All checks use httpx with short timeouts (preflight, not production calls)
  - Returns PreflightResult (pass/fail + detail per check)
  - Caller decides what to do on failure (worker loop aborts)
"""

from __future__ import annotations

from dataclasses import dataclass, field

import httpx

from .execution_profiles import ExecutionProfile, get_execution_profile
from .result_envelope import GovernanceBundle


# ============================================================================
# Preflight Result
# ============================================================================


@dataclass(frozen=True)
class PreflightCheck:
    """Result of a single preflight check."""
    name: str
    passed: bool
    detail: str


@dataclass(frozen=True)
class PreflightResult:
    """Aggregated result of all preflight checks."""
    passed: bool
    checks: list[PreflightCheck]
    execution_profile: ExecutionProfile | None = None
    workspace_root: str | None = None

    @property
    def failed_checks(self) -> list[PreflightCheck]:
        return [c for c in self.checks if not c.passed]

    @property
    def failure_summary(self) -> str:
        """Human-readable summary of all failures."""
        if self.passed:
            return "all checks passed"
        parts = [f"{c.name}: {c.detail}" for c in self.failed_checks]
        return "; ".join(parts)


# ============================================================================
# Individual Checks
# ============================================================================

PREFLIGHT_TIMEOUT = 10  # seconds


def check_s1_health(s1_base_url: str) -> tuple[PreflightCheck, str | None]:
    """Check S1 Access Service is reachable and healthy.

    Returns (check_result, workspace_root). workspace_root is extracted
    from S1 /health response for bootstrap injection (WP 3.3bx1 AP-3).
    """
    url = f"{s1_base_url}/health"
    try:
        resp = httpx.get(url, timeout=PREFLIGHT_TIMEOUT)
        if resp.status_code == 200:
            data = resp.json()
            if data.get("status") == "healthy":
                workspace_root = data.get("workspace_root")
                return (
                    PreflightCheck("s1_health", True, "healthy"),
                    workspace_root,
                )
            return PreflightCheck("s1_health", False, f"unhealthy: {data}"), None
        return PreflightCheck("s1_health", False, f"HTTP {resp.status_code}"), None
    except httpx.TimeoutException:
        return PreflightCheck("s1_health", False, f"timeout ({PREFLIGHT_TIMEOUT}s)"), None
    except Exception as e:
        return PreflightCheck("s1_health", False, str(e)[:200]), None


def check_vllm_health(vllm_base_url: str, expected_model_id: str) -> PreflightCheck:
    """Check vLLM is reachable and has the expected model loaded."""
    url = f"{vllm_base_url}/models"
    try:
        resp = httpx.get(url, timeout=PREFLIGHT_TIMEOUT)
        if resp.status_code != 200:
            return PreflightCheck("vllm_health", False, f"HTTP {resp.status_code}")
        data = resp.json()
        models = [m.get("id") for m in data.get("data", [])]
        if expected_model_id in models:
            return PreflightCheck("vllm_health", True, f"model loaded: {expected_model_id}")
        return PreflightCheck(
            "vllm_health", False,
            f"model '{expected_model_id}' not found. Available: {models}"
        )
    except httpx.TimeoutException:
        return PreflightCheck("vllm_health", False, f"timeout ({PREFLIGHT_TIMEOUT}s)")
    except Exception as e:
        return PreflightCheck("vllm_health", False, str(e)[:200])


def check_execution_profile(
    profile_key: str,
    profiles: dict[str, ExecutionProfile] | None = None,
) -> tuple[PreflightCheck, ExecutionProfile | None]:
    """Check that an execution profile exists for the requested model."""
    try:
        profile = get_execution_profile(profile_key, profiles)
        return (
            PreflightCheck("execution_profile", True, f"found: {profile_key}"),
            profile,
        )
    except KeyError as e:
        return PreflightCheck("execution_profile", False, str(e)), None


def check_context_budget(
    governance_context_limit: int,
    execution_profile: ExecutionProfile,
) -> PreflightCheck:
    """
    Verify governance context_limit ≤ runtime --max-model-len (AD-3.4).

    Extracts max-model-len from vllm_flags in execution profile.
    Mismatch → context_budget_mismatch → preflight_failed.
    """
    runtime_max = _extract_max_model_len(execution_profile.vllm_flags)
    if runtime_max is None:
        return PreflightCheck(
            "context_budget", False,
            "cannot determine --max-model-len from execution profile vllm_flags"
        )
    if governance_context_limit <= runtime_max:
        return PreflightCheck(
            "context_budget", True,
            f"governance={governance_context_limit} <= runtime={runtime_max}"
        )
    return PreflightCheck(
        "context_budget", False,
        f"context_budget_mismatch: governance={governance_context_limit} > runtime={runtime_max}"
    )


def _extract_max_model_len(vllm_flags: list[str]) -> int | None:
    """Extract --max-model-len value from vllm_flags list."""
    for flag in vllm_flags:
        # Handle "--max-model-len 32768" as single string
        if "--max-model-len" in flag:
            parts = flag.split()
            for i, part in enumerate(parts):
                if part == "--max-model-len" and i + 1 < len(parts):
                    try:
                        return int(parts[i + 1])
                    except ValueError:
                        return None
    return None


# ============================================================================
# Bootstrap Budget Check (AD-3.10, WP 3.2)
# ============================================================================

# Max combined chars for system_prompt + pre_task_context (~3000 tokens at 4c/tok)
BOOTSTRAP_MAX_CHARS = 12000


def check_bootstrap_budget(
    system_prompt: str | None,
    pre_task_context: str | None,
    max_chars: int = BOOTSTRAP_MAX_CHARS,
) -> PreflightCheck:
    """
    Verify combined bootstrap content doesn't exhaust context budget.
    Simple char-based check (Phase 1 heuristic: ~4 chars/token).
    """
    prompt_len = len(system_prompt) if system_prompt else 0
    context_len = len(pre_task_context) if pre_task_context else 0
    total = prompt_len + context_len
    approx_tokens = total // 4

    if total <= max_chars:
        return PreflightCheck(
            "bootstrap_budget", True,
            f"bootstrap={total} chars (~{approx_tokens} tokens), limit={max_chars}"
        )
    return PreflightCheck(
        "bootstrap_budget", False,
        f"bootstrap_too_large: {total} chars (~{approx_tokens} tokens) > limit {max_chars}"
    )


# ============================================================================
# Orchestrator
# ============================================================================


def run_preflight(
    bundle: GovernanceBundle,
    s1_base_url: str,
    vllm_base_url: str,
    execution_profiles: dict[str, ExecutionProfile] | None = None,
    model_profile: str | None = None,
) -> PreflightResult:
    """
    Run all preflight checks. ALL must pass for the task to proceed.

    Args:
        bundle: Governance bundle from M2 (inline, AD-3.6).
        s1_base_url: S1 Access Service base URL (e.g. "http://127.0.0.1:8100").
        vllm_base_url: vLLM OpenAI-compat base URL (e.g. "http://192.168.50.151:8001/v1").
        execution_profiles: Pre-loaded profiles dict. If None, loads from default YAML.

    Returns:
        PreflightResult with pass/fail and detail per check.
    """
    checks: list[PreflightCheck] = []
    exec_profile: ExecutionProfile | None = None
    workspace_root: str | None = None

    # 1. S1 health (also extracts workspace_root, WP 3.3bx1 AP-3)
    s1_check, workspace_root = check_s1_health(s1_base_url)
    checks.append(s1_check)

    # 2. vLLM health + model loaded
    checks.append(check_vllm_health(vllm_base_url, bundle.profile.model_id))

    # 3. Execution profile exists
    # Priority: model_profile from M² (exact MK key) > derived fallbacks
    profile_check: PreflightCheck | None = None
    if model_profile:
        profile_check, exec_profile = check_execution_profile(
            model_profile, execution_profiles,
        )
    if profile_check is None or not profile_check.passed:
        # Fallback 1: derive from display_name
        profile_check, exec_profile = check_execution_profile(
            bundle.profile.display_name.lower().replace(" ", "_").replace("-", "_"),
            execution_profiles,
        )
    if not profile_check.passed:
        # Fallback 2: derive from model_id
        profile_check, exec_profile = check_execution_profile(
            _derive_profile_key(bundle),
            execution_profiles,
        )
    checks.append(profile_check)

    # 4. Context budget (only if profile was found)
    if exec_profile is not None:
        checks.append(check_context_budget(
            bundle.profile.context_limit,
            exec_profile,
        ))
    else:
        checks.append(PreflightCheck(
            "context_budget", False,
            "skipped: no execution profile to verify against"
        ))

    all_passed = all(c.passed for c in checks)
    return PreflightResult(
        passed=all_passed,
        checks=checks,
        execution_profile=exec_profile if all_passed else None,
        workspace_root=workspace_root,
    )


def run_preflight_offline(
    bundle: GovernanceBundle,
    profile_key: str,
    execution_profiles: dict[str, ExecutionProfile] | None = None,
) -> PreflightResult:
    """
    Offline preflight — checks that don't require network.
    Used in unit tests and for fast-fail before network checks.

    Checks: execution profile exists + context budget alignment.
    """
    checks: list[PreflightCheck] = []

    profile_check, exec_profile = check_execution_profile(
        profile_key, execution_profiles
    )
    checks.append(profile_check)

    if exec_profile is not None:
        checks.append(check_context_budget(
            bundle.profile.context_limit,
            exec_profile,
        ))
    else:
        checks.append(PreflightCheck(
            "context_budget", False,
            "skipped: no execution profile to verify against"
        ))

    all_passed = all(c.passed for c in checks)
    return PreflightResult(
        passed=all_passed,
        checks=checks,
        execution_profile=exec_profile if all_passed else None,
    )


def _derive_profile_key(bundle: GovernanceBundle) -> str:
    """
    Derive execution profile key from governance bundle.
    This is a fallback — the proper key comes from the request's model_profile.
    """
    # model_id like "nvidia/Qwen3-8B-FP4" → "qwen3_8b_fp4"
    model_id = bundle.profile.model_id
    if "/" in model_id:
        model_id = model_id.split("/", 1)[1]
    return model_id.lower().replace("-", "_")
