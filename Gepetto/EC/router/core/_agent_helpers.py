# ---
# Header_Standard: "V1.4"
# Title: "Agent2 HTTP Helpers for RuntimeManager"
# DocType: "Code"
# CodeType: "Component"
# System: "Gepetto"
# Component: "Gepetto.EC.Router.Core.AgentHelpers"
# FilePath: "Gepetto/EC/router/core/_agent_helpers.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Stateless Agent2 HTTP helper functions extracted from RuntimeManager.
#   All functions receive agent_url as parameter — no class state.
#   Covers: HTTP POST/GET, /resolve, failure reporting.
#   AD-3.18: All runtime lifecycle operations via Agent2 HTTP.
# DocID: "agent-helpers-001"
# Visibility: "Visible"
# Calls:
#   - "Agent2 HTTP API (/runtime/*, /resolve, /report-failure)"
# DependsOn:
#   - "pip:httpx2"
# ---

import asyncio
import logging
from dataclasses import dataclass

import httpx2

logger = logging.getLogger(__name__)


@dataclass
class AgentResolveResult:
    """
    Normalized result from Spark-Agent /resolve call.

    States:
    - ok=True, payload={...} → Agent answered, check payload["validated"]
    - ok=False, agent_down=True → Network/timeout error
    - ok=False, error="..." → HTTP error (404, 500, etc.)
    """
    ok: bool
    agent_down: bool = False
    payload: dict | None = None
    error: str | None = None


async def agent_post(
    agent_url: str, path: str, json_data: dict, timeout: float = 10.0
) -> dict:
    """
    POST to Agent2 with JSON body and JSON response.

    Raises httpx2.HTTPError on network/timeout/status; ValueError if response is not valid JSON.
    """
    async with httpx2.AsyncClient(timeout=timeout) as client:
        resp = await client.post(f"{agent_url}{path}", json=json_data)
        resp.raise_for_status()
        try:
            return resp.json()
        except Exception as e:
            raise ValueError(
                f"Agent2 response not JSON "
                f"(HTTP {resp.status_code}): {resp.text[:200]}"
            ) from e


async def agent_get(
    agent_url: str, path: str, timeout: float = 10.0
) -> dict:
    """
    GET from Agent2 with JSON response.

    Raises httpx2.HTTPError on network/timeout/status; ValueError if response is not valid JSON.
    """
    async with httpx2.AsyncClient(timeout=timeout) as client:
        resp = await client.get(f"{agent_url}{path}")
        resp.raise_for_status()
        try:
            return resp.json()
        except Exception as e:
            raise ValueError(
                f"Agent2 response not JSON "
                f"(HTTP {resp.status_code}): {resp.text[:200]}"
            ) from e


async def resolve_via_agent(
    agent_url: str,
    profile_id: str,
    overrides: dict,
) -> AgentResolveResult:
    """
    Call Spark-Agent /resolve endpoint; returns normalized AgentResolveResult
    (see dataclass for the ok / agent_down / error state combos).
    """
    try:
        async with httpx2.AsyncClient(timeout=5.0) as client:
            response = await client.post(
                f"{agent_url}/resolve",
                json={
                    "profile_id": profile_id,
                    "overrides": overrides,
                },
            )

            if response.status_code == 404:
                return AgentResolveResult(
                    ok=False,
                    error=f"Profile not found: {profile_id}",
                )

            if response.status_code >= 400:
                return AgentResolveResult(
                    ok=False,
                    error=f"Agent error: HTTP {response.status_code}",
                )

            return AgentResolveResult(ok=True, payload=response.json())

    except httpx2.RequestError as e:
        logger.warning("Agent unreachable: %s", e)
        return AgentResolveResult(
            ok=False,
            agent_down=True,
            error=f"Agent unreachable: {e}",
        )


async def post_failure_report(agent_url: str, payload: dict) -> None:
    """Async HTTP POST to Agent /report-failure. Called as fire-and-forget task."""
    try:
        async with httpx2.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                f"{agent_url}/report-failure", json=payload
            )
            logger.info(
                "Failure reported to agent: profile=%s reason=%s http=%d",
                payload.get("profile_id"),
                payload.get("reason"),
                resp.status_code,
            )
    except Exception as e:
        logger.warning("Failed to report failure to agent (non-fatal): %s", e)


def report_failure_to_agent(
    agent_url: str,
    *,
    profile_id: str,
    container_name: str,
    reason: str,
    effective_argv: list[str] | None,
) -> None:
    """
    Best-effort failure report to Spark-Agent.

    Fire-and-forget: schedules async task, never raises, never blocks.
    Agent will inspect container, classify failure, and update Capability Store.
    reason: SCRIPT_FAILED | HEALTH_TIMEOUT | WARMUP_FAILED | CONTAINER_EXITED_EARLY
    """
    payload = {
        "profile_id": profile_id,
        "container_name": container_name,
        "reason": reason,
        "effective_argv": effective_argv or [],
    }
    try:
        asyncio.create_task(post_failure_report(agent_url, payload))
    except Exception as e:
        # Ultra-defensive: event loop issues should not break failure path
        logger.warning("Could not schedule failure report task (non-fatal): %s", e)
