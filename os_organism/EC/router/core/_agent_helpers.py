"""Stateless Device Agent HTTP helpers extracted from RuntimeManager; every
function receives agent_url and holds no class state.
"""

import asyncio
import logging
from contextvars import ContextVar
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
    - ok=False, spec_missing=True → the Agent answered that it holds no Spec
      for the profile (its own 404 SPEC_NOT_FOUND answer, F157-06)
    - ok=False, error="..." → any other HTTP error (404 without that answer,
      500, etc.)
    """
    ok: bool
    agent_down: bool = False
    spec_missing: bool = False
    payload: dict | None = None
    error: str | None = None


#: The Agent's /resolve 404 body for a profile it holds no Spec for:
#: `{"detail": "Profile not found: <id>"}` (device_agents `app/api/resolve.py`,
#: from the resolver's SPEC_NOT_FOUND error). A 404 without it -- an Agent
#: that has no /resolve route at all answers `{"detail": "Not Found"}` -- is
#: NOT a missing Spec and stays a generic Agent error.
_AGENT_NO_SPEC_PREFIX = "Profile not found"


def _is_no_spec_answer(response) -> bool:
    try:
        detail = response.json().get("detail")
    except Exception:  # noqa: BLE001 - an unreadable body is simply not the answer
        return False
    return isinstance(detail, str) and detail.startswith(_AGENT_NO_SPEC_PREFIX)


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


# Only cold readiness imposes an aggregate per-request budget on Agent reads.
cold_reads = ContextVar("cold_reads", default=False)


async def agent_get(
    agent_url: str, path: str, timeout: float = 10.0, *, trace=None
) -> dict:
    """
    GET from Agent2 with JSON response.

    Raises httpx2.HTTPError on network/timeout/status; ValueError if response is not valid JSON.
    """
    options = {"trust_env": False} if agent_url == "http://127.0.0.1:18001" else {}
    async with httpx2.AsyncClient(timeout=timeout, **options) as client:
        async with asyncio.timeout(timeout if cold_reads.get() else None):
            options = {"extensions": {"trace": trace}} if trace else {}
            resp = await client.get(f"{agent_url}{path}", **options)
        resp.raise_for_status()
        try:
            data = resp.json()
            if path == "/runtime/v2/state":
                # Ignore body claims. Duplicate headers coalesce and fail the exact digest check.
                data["_startup"] = resp.headers.get("X-Os-Startup") == "1"
                data["_live_binding"] = resp.headers.get("X-Os-Live-Revision")
            if path == "/runtime/v2/trial":
                data["_protection"] = resp.headers.get("X-Os-Trial-Protection")
                if context := resp.headers.get("X-Os-Trial-Context"):
                    data["_context"] = int(context)
            return data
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

            if response.status_code == 404 and _is_no_spec_answer(response):
                return AgentResolveResult(
                    ok=False,
                    spec_missing=True,
                    error=f"Device holds no Spec for profile: {profile_id}",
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
