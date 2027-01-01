"""
---
Header_Standard: "V1.4"
Title: "Report Failure API"
DocType: "Code"
CodeType: "Component"
System: "Os"
Component: "os_organism.EC.DeviceAgents"
FilePath: "os_organism/EC/device_agents/app/api/failure.py"
Layer: "API"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: >
  POST /report-failure endpoint. Receives failure reports from Router,
  inspects the container (docker inspect + logs), classifies the failure,
  and writes the Capability Store.
DocID: "failure-api-2940-001"
Visibility: "Visible"
Calls:
  - "os_organism.EC.DeviceAgents"
DependsOn:
  - "pip:fastapi"
  - "pip:pydantic"
Phase: "2.9.6.4"
---

Purpose: Glue endpoint connecting docker_inspector → classifier → capability_store.
Design: ChatGPT (flow), Claude (implementation), Mirko (review).

Pipeline:
  1. Load spec → model name
  2. docker inspect → container state + image identity
  3. docker logs → merged stdout+stderr tail
  4. Load run manifest (if available) → effective_params incl. hardcoded
  5. classify → signature + severity + match_fields
  6. Store upsert
  7. Return result

The container is never removed here: the report names it by the caller's
word, and the profile's next start script removes its own predecessor anyway.

Security: Endpoint should be restricted to internal network.
  TODO: Add IP filter middleware when Agent gets broader network exposure.
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ..core.capability_store import CapabilityStore, RuntimeIdentity
from ..core.classifier import classify_failure
from ..core.spec_loader import (
    SpecNotFoundError,
    SpecParseError,
    argv_placeholder_positions,
    load_spec,
)
from ..platform.linux.container_inspector import DockerInspector

logger = logging.getLogger("spark-agent.api.failure")

router = APIRouter()

# Module-level singletons (stateless, safe to reuse)
_inspector = DockerInspector()
_store = None

# Run Manifest path pattern
_MANIFEST_DIR = Path("/tmp")
_MANIFEST_PREFIX = "gepetto_run_"


# ---------------------------------------------------------------------------
# Request / Response Models
# ---------------------------------------------------------------------------

class ReportFailureRequest(BaseModel):
    """POST /report-failure request body from Router."""
    profile_id: str = Field(..., description="Profile identifier")
    container_name: str = Field(..., description="Docker container name")
    reason: str = Field(..., description="SCRIPT_FAILED | HEALTH_TIMEOUT | WARMUP_FAILED")
    effective_argv: List[str] = Field(
        default_factory=list,
        description="Positional argv from last /resolve response",
    )


class ReportFailureResponse(BaseModel):
    """POST /report-failure response body."""
    ok: bool = Field(...)
    signature: Optional[str] = Field(default=None, description="Classified failure signature")
    severity: Optional[str] = Field(default=None, description="HARD or SOFT")
    message: Optional[str] = Field(default=None, description="Human-readable summary")
    container_removed: bool = Field(
        default=False, description="Always False: a failure report never removes a container",
    )
    store_updated: bool = Field(default=False, description="True if capability store was written")


# ---------------------------------------------------------------------------
# Run Manifest Loader
# ---------------------------------------------------------------------------

def _load_run_manifest(container_name: str) -> Optional[Dict[str, Any]]:
    """
    Try to load the run manifest written by the start script.
    Path: /tmp/gepetto_run_<container_name>.json

    Returns effective_params dict if found, None otherwise.
    This is the preferred source because it includes hardcoded values
    (dtype, quantization) that aren't in argv.
    """
    manifest_path = _MANIFEST_DIR / f"{_MANIFEST_PREFIX}{container_name}.json"
    if not manifest_path.exists():
        logger.debug("No run manifest found at %s", manifest_path)
        return None

    try:
        with manifest_path.open("r", encoding="utf-8") as f:
            data = json.load(f)
        params = data.get("effective_params")
        if isinstance(params, dict):
            logger.info("Loaded run manifest for %s: %s", container_name, list(params.keys()))
            return params
        logger.warning("Run manifest for %s has no effective_params dict", container_name)
        return None
    except Exception as e:
        logger.warning("Failed to read run manifest for %s: %s", container_name, e)
        return None


def _build_effective_params_from_argv(
    spec: Dict[str, Any], effective_argv: List[str]
) -> Dict[str, Any]:
    """
    Fallback: Build effective_params from argv + spec defaults.

    LIMITATION: This does NOT include hardcoded script values (dtype, quantization).
    The run manifest is the preferred source; this reconstructs what the argv
    positions carried when no manifest survived the failure.

    Which fact sits at which argv index comes from the same spec projection the
    resolver launched with, so the names here cannot drift from the values there.
    """
    params: Dict[str, Any] = {}
    defaults = spec.get("defaults", {})

    exec_template = spec.get("exec_template", {})

    for index, param_name in argv_placeholder_positions(exec_template):
        if index < len(effective_argv):
            val = effective_argv[index]
            # Try numeric conversion
            try:
                params[param_name] = float(val) if "." in val else int(val)
            except (ValueError, TypeError):
                params[param_name] = val
        elif param_name in defaults:
            params[param_name] = defaults[param_name]

    # Normalize names: spec uses kv_cache_budget → store uses gpu_memory_utilization
    if "kv_cache_budget" in params:
        params["gpu_memory_utilization"] = params.pop("kv_cache_budget")
    if "max_context" in params:
        params["max_model_len"] = params.pop("max_context")

    return params


# ---------------------------------------------------------------------------
# Endpoint
# ---------------------------------------------------------------------------

@router.post("/report-failure", response_model=ReportFailureResponse)
async def report_failure(request: ReportFailureRequest, http: Request = None) -> ReportFailureResponse:
    """
    Receive failure report from Router, classify, and store.

    This endpoint HAS side effects:
    - Reads docker state (inspect + logs)
    - Writes capability store

    HTTP Strategy:
    - 200: Report processed (check fields for details)
    - 404: Unknown profile_id
    - 500: Agent internal error

    Called by Router as best-effort after Health-Timeout, Script-Failure,
    or Warmup-Failure. Router never blocks on this.
    """
    from ..core import _window, profile_inventory
    from ..platform.linux import container_inspector
    from .runtime import _invoke

    if not profile_inventory.DEVELOPMENT:
        return _report(request)

    def guarded():
        with profile_inventory._deployment() as (slot, _, check):
            _window.bind(check, slot, request)
            spec = load_spec(request.profile_id)
            name = spec["qualified"]["container_name"]
            identity = container_inspector.named_container(name)
            if not identity or name != request.container_name or (check.instance and check.instance != identity):
                raise PermissionError("Missing local container")

            def verify():
                check.window()
                container_inspector.verify_owned(identity, name, request.profile_id,
                                                 revision=spec["metadata"]["profile_revision"])

            verify()
            return _report(request, identity, verify)

    return await asyncio.to_thread(_invoke, http, request.model_dump(), guarded)


def _report(request, identity=None, verify=None):
    logger.info(
        "Failure report: profile=%s container=%s reason=%s argv=%s",
        request.profile_id, request.container_name,
        request.reason, request.effective_argv,
    )

    # --- 1. Load spec for model name ---
    try:
        spec = load_spec(request.profile_id)
    except SpecNotFoundError:
        raise HTTPException(status_code=404, detail=f"Unknown profile: {request.profile_id}") from None
    except SpecParseError as e:
        logger.error("Spec parse error for %s: %s", request.profile_id, e)
        raise HTTPException(status_code=500, detail="Spec parse error") from e

    profile_section = spec.get("profile", {})
    model = profile_section.get("model", "unknown")

    # --- 2. Docker inspect ---
    inspect_result = _inspector.inspect(identity or request.container_name)

    if not inspect_result.exists:
        # Container already gone (--rm still in script, or manual removal)
        logger.warning(
            "Container %s not found — cannot classify. "
            "Ensure --rm is removed from start scripts.",
            request.container_name,
        )
        return ReportFailureResponse(
            ok=False,
            message=f"Container {request.container_name} not found (possibly removed by --rm flag)",
        )

    # --- 3. Docker logs (head + tail for classifier) ---
    logs_head, logs_tail = _inspector.logs_head_tail(identity or request.container_name)

    # --- 4. Classify ---
    classification = classify_failure(inspect_result, logs_head, logs_tail)

    logger.info(
        "Classified %s: signature=%s severity=%s",
        request.container_name, classification.signature, classification.severity,
    )

    # --- 5. Build effective_params ---
    # Prefer run manifest (has hardcoded values), fallback to argv
    effective_params = None if identity else _load_run_manifest(request.container_name)
    if effective_params is None:
        effective_params = _build_effective_params_from_argv(spec, request.effective_argv)
        if effective_params:
            logger.info("Built effective_params from argv (no manifest): %s", effective_params)
        else:
            logger.warning("No effective_params available — store entry will have empty params")

    # --- 6. Build runtime identity from inspect ---
    # image comes from docker inspect, digest from image inspect
    image_name = ""
    image_digest = ""

    if inspect_result.repo_digest:
        # repo_digest format: "nvcr.io/nvidia/vllm@sha256:abc123..."
        parts = inspect_result.repo_digest.split("@")
        if len(parts) == 2:
            image_name = parts[0]
            image_digest = parts[1]
        else:
            image_name = inspect_result.repo_digest
    elif inspect_result.image_id:
        image_name = inspect_result.image_id
        image_digest = inspect_result.image_id  # fallback: use image ID as digest

    runtime_id = RuntimeIdentity(image=image_name, image_digest=image_digest)

    # --- 7. Write to capability store ---
    # UNKNOWN_CRASH is not stored — it drives no decisions (SOFT, never blocked).
    # The classification is still returned to the Router for logging.
    store_updated = False
    if classification.signature == "UNKNOWN_CRASH":
        logger.info(
            "Skipping store write for UNKNOWN_CRASH (no actionable signature): %s",
            request.container_name,
        )
    else:
        if verify:
            verify()
        try:
            (_store or CapabilityStore()).upsert_failure(
                profile=request.profile_id,
                runtime=runtime_id,
                model=model,
                effective_params=effective_params or {},
                signature=classification.signature,
                severity=classification.severity,
                message=classification.message,
                evidence={
                    "exit_code": inspect_result.exit_code,
                    "oom_killed": inspect_result.oom_killed,
                    "reason": request.reason,
                    "error_line": classification.message[:500] if classification.message else None,
                    "classified_from": classification.classified_from,
                    "matched_pattern": classification.matched_pattern,
                    "finished_at": inspect_result.finished_at,
                },
                match_fields=classification.match_fields,
            )
            store_updated = True
            logger.info("Capability store updated for %s / %s", request.profile_id, classification.signature)
        except Exception as e:
            logger.error("Failed to write capability store: %s", e)

    return ReportFailureResponse(
        ok=True,
        signature=classification.signature,
        severity=classification.severity,
        message=classification.message,
        store_updated=store_updated,
    )
