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
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Preflight verification before worker loop starts. Checks: S1 health,
#   vLLM health + model loaded, execution profile exists, context budget
#   alignment (AD-3.4). All checks must pass or task never starts.
# DocID: "wb-preflight-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.FileService.HttpAdapter"
# DependsOn:
#   - "pip:httpx2"
# ---

"""
Preflight Verification (AD-3.4)

Every check must pass before the worker loop starts; any failure →
preflight_failed and the task never executes.

Checks:
  1. S1 Access Service health (tools endpoint)
  2. vLLM health + correct model loaded
  3. Context validity is resolved once by result_envelope.resolve_context_budget
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import httpx2

# The one governance identity S5 acts as, owned by approval_polling (the same
# constant the tool executor and the approval pollers send on every S1 call).
# Imported, never redeclared -- the workspace root must be resolved for exactly
# the client whose boundary the tool calls will be checked against.
from .approval_polling import ACCESS_CLIENT_ID
from .result_envelope import GovernanceBundle

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PreflightCheck:
    name: str
    passed: bool
    detail: str


@dataclass(frozen=True)
class PreflightResult:
    passed: bool
    checks: list[PreflightCheck]
    workspace_root: str | None = None

    @property
    def failed_checks(self) -> list[PreflightCheck]:
        return [c for c in self.checks if not c.passed]

    @property
    def failure_summary(self) -> str:
        if self.passed:
            return "all checks passed"
        parts = [f"{c.name}: {c.detail}" for c in self.failed_checks]
        return "; ".join(parts)


PREFLIGHT_TIMEOUT = 10  # seconds


def check_s1_health(s1_base_url: str) -> tuple[PreflightCheck, str | None]:
    """Check S1 Access Service is reachable and healthy. Returns (check,
    workspace_root); workspace_root is lifted from S1 /health for bootstrap
    injection.

    The client-id header is what makes that lift resolve: S1 answers with a
    `workspace_root` key only for an authenticated worker-self caller, and the
    root it returns is that client's own governance boundary (MK governance,
    the same value the Governance panel shows). Anonymous /health carries no
    such key -- so before this header was sent the lift was structurally always
    None and the workspace-root line was never injected.
    """
    url = f"{s1_base_url}/health"
    try:
        resp = httpx2.get(
            url,
            timeout=PREFLIGHT_TIMEOUT,
            headers={"X-Access-Client-Id": ACCESS_CLIENT_ID},
        )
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
    except httpx2.TimeoutException:
        return PreflightCheck("s1_health", False, f"timeout ({PREFLIGHT_TIMEOUT}s)"), None
    except Exception as e:
        return PreflightCheck("s1_health", False, str(e)[:200]), None


def check_vllm_health(vllm_base_url: str, expected_model_id: str) -> PreflightCheck:
    url = f"{vllm_base_url}/models"
    try:
        resp = httpx2.get(url, timeout=PREFLIGHT_TIMEOUT)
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
    except httpx2.TimeoutException:
        return PreflightCheck("vllm_health", False, f"timeout ({PREFLIGHT_TIMEOUT}s)")
    except Exception as e:
        return PreflightCheck("vllm_health", False, str(e)[:200])


# Max combined chars for system_prompt + pre_task_context (~3000 tokens at 4c/tok)
BOOTSTRAP_MAX_CHARS = 12000


def check_bootstrap_budget(
    system_prompt: str | None,
    pre_task_context: str | None,
    max_chars: int = BOOTSTRAP_MAX_CHARS,
) -> PreflightCheck:
    """Verify combined bootstrap content doesn't exhaust context budget
    (Phase 1 heuristic: ~4 chars/token)."""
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


def run_preflight(
    bundle: GovernanceBundle,
    s1_base_url: str,
    vllm_base_url: str,
) -> PreflightResult:
    """Run all preflight checks; ALL must pass for the task to proceed.
    Returns a PreflightResult with pass/fail + detail per check."""
    checks: list[PreflightCheck] = []
    workspace_root: str | None = None

    s1_check, workspace_root = check_s1_health(s1_base_url)
    checks.append(s1_check)
    if s1_check.passed and workspace_root is None:
        # Healthy S1, but it would not name this client's root. The task still
        # runs -- the root line is orientation, not a gate -- but the system
        # prompt promises a root "provided at task start", so a silent absence
        # is worth a line in the S5 window.
        logger.warning(
            "S1 healthy but returned no workspace_root for client '%s' — "
            "the workspace-root line will NOT be injected",
            ACCESS_CLIENT_ID,
        )

    checks.append(check_vllm_health(vllm_base_url, bundle.profile.model_id))

    all_passed = all(c.passed for c in checks)
    return PreflightResult(
        passed=all_passed,
        checks=checks,
        workspace_root=workspace_root,
    )
