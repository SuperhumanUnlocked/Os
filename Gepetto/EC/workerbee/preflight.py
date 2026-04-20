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
#   vLLM health + model loaded, profile exists in S5 cache, context budget
#   (two-invariant defense-in-depth per Concept §3.7). All checks must pass
#   or task never starts.
#   BL-032 AP-c1b: profile_alias-based lookup from S0 Registry cache
#   (not YAML); context-budget check uses profile from Registry as authority
#   (not bundle) — Trust-but-verify pattern.
# DocID: "wb-preflight-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.FileService.HttpAdapter"
#   - "Gepetto.EC.Registry.Models"
# DependsOn:
#   - "pip:httpx@0.27.0"
# ---

"""
Preflight Verification (WP 3.1 §3.4, AD-3.4; BL-032 AP-c1b Concept §3.7)

Every check must pass before the worker loop starts.
If any check fails → preflight_failed, task never executes.

Checks:
  1. S1 Access Service health (+ extracts workspace_root for WP 3.3bx1)
  2. vLLM health + correct model_handle loaded
  3. Profile exists in S5 cache (profile_alias lookup, no fallback)
  4. Context budget — two invariants (Concept §3.7):
       4a. selected_context_limit ∈ profile.context_allowed (Enum-check)
       4b. max(profile.context_allowed) ≤ runtime --max-model-len (Cross-check)
     Authority: profile.context_allowed + profile.cli_flags come from the
     S5 Registry cache, NOT from the Bundle. M² sets selected; S5 verifies
     independently against its source of truth.

Design:
  - All checks use httpx with short timeouts (preflight, not production calls)
  - Returns PreflightResult (pass/fail + detail per check)
  - Caller decides what to do on failure (worker loop aborts)
  - check_bootstrap_budget() is exported but NOT part of run_preflight() —
    worker_loop.py calls it separately after preflight (AD-3.10, WP 3.2).
"""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from Gepetto.EC.registry.models import Profile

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
    """Aggregated result of all preflight checks.

    BL-032 AP-c1b: 'profile' replaces the legacy 'execution_profile' field.
    The S0 Registry's Profile dataclass now carries everything that
    ExecutionProfile used to (cli_flags, capabilities, runtime, etc.).
    """
    passed: bool
    checks: list[PreflightCheck]
    profile: Profile | None = None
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


def check_vllm_health(vllm_base_url: str, expected_model_handle: str) -> PreflightCheck:
    """Check vLLM is reachable and has the expected model loaded.

    BL-032 AP-c1b: parameter renamed model_id → model_handle (HF-style,
    OpenAI /v1 'model' field).
    """
    url = f"{vllm_base_url}/models"
    try:
        resp = httpx.get(url, timeout=PREFLIGHT_TIMEOUT)
        if resp.status_code != 200:
            return PreflightCheck("vllm_health", False, f"HTTP {resp.status_code}")
        data = resp.json()
        models = [m.get("id") for m in data.get("data", [])]
        if expected_model_handle in models:
            return PreflightCheck("vllm_health", True, f"model loaded: {expected_model_handle}")
        return PreflightCheck(
            "vllm_health", False,
            f"model '{expected_model_handle}' not found. Available: {models}"
        )
    except httpx.TimeoutException:
        return PreflightCheck("vllm_health", False, f"timeout ({PREFLIGHT_TIMEOUT}s)")
    except Exception as e:
        return PreflightCheck("vllm_health", False, str(e)[:200])


def check_execution_profile(
    profile_alias: str,
    profiles_by_alias: dict[str, Profile],
) -> tuple[PreflightCheck, Profile | None]:
    """Check that a profile exists in the S5 cache (by profile_alias).

    BL-032 AP-c1b: dict lookup, no KeyError try/except, no fallback cascade.
    profile_alias is globally unique (Registry invariant).
    """
    profile = profiles_by_alias.get(profile_alias)
    if profile is not None:
        return (
            PreflightCheck("execution_profile", True, f"found: {profile_alias}"),
            profile,
        )
    available = sorted(profiles_by_alias.keys())
    return (
        PreflightCheck(
            "execution_profile", False,
            f"Profile '{profile_alias}' not found. Available: {available}"
        ),
        None,
    )


def check_context_budget(
    bundle: GovernanceBundle,
    profile: Profile,
) -> PreflightCheck:
    """
    Defense-in-depth context budget check (Concept §3.7).

    Authority: allowed-list + runtime cli_flags come from S5's own profile
    cache (Registry), NOT from the Bundle. M² sets 'selected'; S5 verifies
    independently against its source of truth — Trust-but-verify.

    Two invariants — fail on first violation:
      1. Enum-check:  bundle.selected_context_limit ∈ profile.context_allowed
      2. Cross-check: max(profile.context_allowed) ≤ cli_flags --max-model-len
    """
    selected = bundle.profile.selected_context_limit
    allowed = profile.context_allowed          # Registry, not Bundle
    cli_flags = profile.cli_flags              # @property → list[str]

    # Invariant 1: Enum-check against Registry whitelist
    if selected not in allowed:
        return PreflightCheck(
            "context_budget", False,
            f"context_limit_not_in_allowed: selected={selected}, allowed={allowed}"
        )

    # Invariant 2: Cross-check against runtime --max-model-len
    # If cli_flags has no --max-model-len, runtime_max is None and we let it
    # pass: invariant 1 already guarded bundle↔registry alignment, and missing
    # flag is a sync-parser concern (AP-b), not S5's runtime concern.
    runtime_max = _parse_max_model_len(cli_flags)
    if runtime_max is not None and max(allowed) > runtime_max:
        return PreflightCheck(
            "context_budget", False,
            f"context_allowed_exceeds_runtime: max_allowed={max(allowed)}, "
            f"runtime_max_model_len={runtime_max}"
        )

    return PreflightCheck(
        "context_budget", True,
        f"selected={selected} in allowed={allowed}; "
        f"max_allowed={max(allowed)} <= runtime={runtime_max}"
    )


def _parse_max_model_len(cli_flags: list[str]) -> int | None:
    """Extract --max-model-len N from a cli_flags list.

    Supports both forms produced by the AP-b sync-parser:
      - separate tokens:  ["--max-model-len", "32768"]
      - equals syntax:    ["--max-model-len=32768"]

    Returns None if flag absent or value not integer-parseable.
    """
    for i, flag in enumerate(cli_flags):
        if flag == "--max-model-len" and i + 1 < len(cli_flags):
            try:
                return int(cli_flags[i + 1])
            except ValueError:
                return None
        if flag.startswith("--max-model-len="):
            try:
                return int(flag.split("=", 1)[1])
            except ValueError:
                return None
    return None


# ============================================================================
# Bootstrap Budget Check (AD-3.10, WP 3.2)
# Exported for worker_loop.py — not part of run_preflight() orchestration.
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
    profiles_by_alias: dict[str, Profile],
) -> PreflightResult:
    """
    Run all preflight checks. ALL must pass for the task to proceed.

    BL-032 AP-c1b (Concept §3.7): profile_alias-based lookup; two-invariant
    context-budget check. No fallback cascade — profile_alias is unique.

    Args:
        bundle: Governance bundle from M² (inline, AD-3.6).
        s1_base_url: S1 Access Service base URL.
        vllm_base_url: vLLM OpenAI-compat base URL.
        profiles_by_alias: S5 Registry cache (populated in http_adapter lifespan).

    Returns:
        PreflightResult with pass/fail and detail per check.
    """
    checks: list[PreflightCheck] = []
    profile: Profile | None = None

    # 1. S1 health (also extracts workspace_root, WP 3.3bx1 AP-3)
    s1_check, workspace_root = check_s1_health(s1_base_url)
    checks.append(s1_check)

    # 2. vLLM health + expected model loaded
    checks.append(check_vllm_health(vllm_base_url, bundle.profile.model_handle))

    # 3. Profile exists in cache (via profile_alias, no fallback)
    profile_check, profile = check_execution_profile(
        bundle.profile.profile_alias,
        profiles_by_alias,
    )
    checks.append(profile_check)

    # 4. Context budget (only if profile was found)
    if profile is not None:
        checks.append(check_context_budget(bundle, profile))
    else:
        checks.append(PreflightCheck(
            "context_budget", False,
            "skipped: no profile to verify against"
        ))

    all_passed = all(c.passed for c in checks)
    return PreflightResult(
        passed=all_passed,
        checks=checks,
        profile=profile if all_passed else None,
        workspace_root=workspace_root,
    )


def run_preflight_offline(
    bundle: GovernanceBundle,
    profiles_by_alias: dict[str, Profile],
) -> PreflightResult:
    """
    Offline preflight — skips network checks. Used in unit tests and
    for fast-fail before network checks.

    BL-032 AP-c1b: single source of truth for identity — profile_alias
    is read from bundle.profile.profile_alias, not a separate parameter.
    """
    checks: list[PreflightCheck] = []

    profile_check, profile = check_execution_profile(
        bundle.profile.profile_alias,
        profiles_by_alias,
    )
    checks.append(profile_check)

    if profile is not None:
        checks.append(check_context_budget(bundle, profile))
    else:
        checks.append(PreflightCheck(
            "context_budget", False,
            "skipped: no profile to verify against"
        ))

    all_passed = all(c.passed for c in checks)
    return PreflightResult(
        passed=all_passed,
        checks=checks,
        profile=profile if all_passed else None,
    )
