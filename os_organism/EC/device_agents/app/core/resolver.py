"""
---
Header_Standard: "V1.4"
Title: "C3 Resolver Pipeline"
DocType: "Code"
CodeType: "Component"
System: "Os"
Component: "os_organism.EC.DeviceAgents"
FilePath: "os_organism/EC/device_agents/app/core/resolver.py"
Layer: "Core"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "4 - Mature"
Status: "Active"
Summary: >
  Deterministic parameter resolution pipeline (9 steps). Loads spec,
  validates overrides against constraints, clamps/aborts violations,
  expands to runtime flags, builds effective_launch, generates ui_schema,
  and consults Capability Store for known failures.
DocID: "resolver-2964-001"
Visibility: "Visible"
Calls:
  - "os_organism.EC.DeviceAgents"
DependsOn:
  - "pip:pydantic"
Phase: "2.9.6.4"
---
"""

import json
import logging
import math
import os
import re
import secrets
import shlex
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import List, Literal

import yaml

from ..platform.linux import _trial_guard, _trial_runner, service_manager
from ..platform.linux import container_inspector as linux
from ..platform.linux.container_inspector import DockerInspector
from . import profile_inventory as inventory
from . import spec_loader
from ._trial_memory import _bound_policy, _caps, _plan
from ._trial_ple import load_trial_spec, validate_ple
from .capability_store import CapabilityStore
from .models import (
    EffectiveLaunch,
    Error,
    ExecBlock,
    HeavyResult,
    HeavyStart,
    HeavyStop,
    PreviewBlock,
    ResolveRequest,
    ResolveResponse,
    RuntimeState,
    TrialStart,
    TrialStop,
    UiConstraint,
    UiSchema,
    Warning,
)
from .spec_loader import (
    SpecNotFoundError,
    SpecParseError,
    load_spec,
    placeholder_key,
)

logger = logging.getLogger("spark-agent.resolver")


def _numeric_value_error(param: str, value: object) -> Error | None:
    """Reject a value that cannot carry numeric meaning, before any comparison.

    `bool` is excluded despite subclassing `int`: True would otherwise compare as
    1.0 and clamp into a real budget. NaN/inf are excluded because every
    comparison against them is False, so such a value would slip past both the
    minimum abort and the maximum clamp and reach argv unaltered.

    Returns the failure, or None when the value is a usable number. Strings are
    never coerced -- "0.8" is a malformed request, not a budget.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return Error(
            code="INVALID_NUMERIC_VALUE",
            field=param,
            message=f"{param} must be a number, got {type(value).__name__}",
        )
    if not math.isfinite(value):
        return Error(
            code="INVALID_NUMERIC_VALUE",
            field=param,
            message=f"{param} must be a finite number",
        )
    return None


def resolve(request: ResolveRequest, *, read_only=False) -> ResolveResponse:
    """
    C3 Core Pipeline - deterministic parameter resolution.
    
    Pipeline (fixed order):
    1. load_spec(profile_id)
    2. validate_override_keys(overrides, overridables) → unknown = ABORT
    3. effective = qualified facts + operator default
    4. apply the sole admitted kv_cache_budget override
    5. validate_each_constraint:
       a) numeric → clamp + CLAMPED warning
       b) values  → not in list? ABORT with INVALID_VALUE
       c) enum    → not in allowed? ABORT with INVALID_ENUM
    6. expand_to_runtime()
    7. build_effective_launch()
    
    Args:
        request: ResolveRequest with profile_id, overrides
        
    Returns:
        ResolveResponse with validated, warnings, errors, effective_launch
    """
    # === Step 1: Load spec ===
    try:
        spec = load_spec(request.profile_id)
    except SpecNotFoundError:
        return ResolveResponse(
            validated=False,
            errors=[Error(code="SPEC_NOT_FOUND", message=f"Profile not found: {request.profile_id}")]
        )
    except SpecParseError as e:
        return ResolveResponse(
            validated=False,
            errors=[Error(code="SPEC_INVALID", message=str(e))]
        )
    
    if read_only and "composition" not in spec.get("metadata", {}):
        raise ValueError("unexpected non-composed verification")
    return _resolve_spec(request, spec, inspect_runtime=True)


def _resolve_spec(request: ResolveRequest, spec: dict, *, inspect_runtime: bool) -> ResolveResponse:
    """Share deterministic derivation without probing Docker for an internal intent."""
    warnings: List[Warning] = []
    profile = spec["profile"]
    defaults = spec["defaults"]
    qualified = spec["qualified"]
    constraints = spec.get("constraints", {})
    overridables = spec["overridables"]
    exec_template = spec["exec_template"]
    # Runtime normalization: tolerate "trt" as alias for "tensorrt" (legacy specs)
    runtime = {"trt": "tensorrt"}.get(profile["runtime"], profile["runtime"])
    
    # === Step 2: Validate override keys ===
    composed = "composition" in spec.get("metadata", {})
    for key in request.overrides.keys():
        if composed or key not in overridables:
            return ResolveResponse(
                validated=False,
                errors=[Error(
                    code="UNSUPPORTED_OVERRIDE",
                    field=key,
                    message=f"Parameter '{key}' is not overridable. Allowed: {[] if composed else overridables}"
                )]
            )
    
    # === Step 3: Start with defaults ===
    effective = {**qualified, **defaults}
    requested = {}
    
    # === Step 4: Apply explicit overrides ===
    # Mode logic removed in Phase 2.9.5 (UI-Entrümpelung).
    # Defaults come directly from spec "defaults" block.
    for key in overridables:
        if key in request.overrides:
            requested[key] = request.overrides[key]
            effective[key] = request.overrides[key]
    
    # === Step 5: Validate each constraint ===
    for param, constraint in constraints.items():
        if param not in overridables:
            return ResolveResponse(
                validated=False,
                errors=[Error(
                    code="SPEC_INVALID",
                    field=param,
                    message="Constraint targets a non-overridable qualified launch fact",
                )],
            )
        if param not in effective:
            continue
            
        value = effective[param]
        constraint_type = constraint.get("type", "numeric")
        
        if constraint_type == "numeric":
            numeric_error = _numeric_value_error(param, value)
            if numeric_error is not None:
                return ResolveResponse(validated=False, errors=[numeric_error])

            # Get effective range (runtime_overrides take precedence)
            base_range = constraint.get("base_range", {"min": 0.0, "max": 1.0})
            runtime_overrides = constraint.get("runtime_overrides", {}).get(runtime, {})
            
            eff_min = runtime_overrides.get("min", base_range.get("min", 0.0))
            eff_max = runtime_overrides.get("max", base_range.get("max", 1.0))
            warning_above = runtime_overrides.get("warning_above")
            
            original_value = value
            
            # Hard abort: below minimum
            if value < eff_min:
                return ResolveResponse(
                    validated=False,
                    errors=[Error(
                        code="BELOW_MIN",
                        field=param,
                        message=f"Value {value} is below minimum {eff_min}"
                    )]
                )
            
            # Soft clamp: above maximum
            if value > eff_max:
                effective[param] = eff_max
                warnings.append(Warning(
                    code="CLAMPED",
                    field=param,
                    from_value=original_value,
                    to_value=eff_max,
                    message=f"Clamped to {runtime} max constraint ({eff_max})"
                ))
            
            # Warning above threshold (no clamp)
            elif warning_above and value > warning_above:
                warnings.append(Warning(
                    code="HIGH_VALUE",
                    field=param,
                    from_value=value,
                    to_value=value,
                    message=f"Value {value} is above recommended {warning_above} for {runtime}"
                ))
        
        elif constraint_type == "values":
            # Discrete values list - invalid = ABORT
            allowed = constraint.get("allowed", [])
            if value not in allowed:
                return ResolveResponse(
                    validated=False,
                    errors=[Error(
                        code="INVALID_VALUE",
                        field=param,
                        message=f"Value {value} not in allowed values: {allowed}"
                    )]
                )
        
        elif constraint_type == "enum":
            # Enum list - invalid = ABORT
            allowed = constraint.get("allowed", [])
            if value not in allowed:
                return ResolveResponse(
                    validated=False,
                    errors=[Error(
                        code="INVALID_ENUM",
                        field=param,
                        message=f"Value '{value}' not in allowed values: {allowed}"
                    )]
                )
    
    # === Step 6: Expand to runtime-specific flags ===
    runtime_expansion = {}
    if runtime == "vllm":
        runtime_expansion["gpu_memory_utilization"] = effective["kv_cache_budget"]
    elif runtime == "tensorrt":
        runtime_expansion["free_gpu_memory_fraction"] = effective["kv_cache_budget"]
    
    # === Step 7: Build effective launch ===
    
    # Build argv from template (generic: resolves any {key} from effective params)
    argv = []
    argv_order = []
    for arg_template in exec_template.get("argv", []):
        key = placeholder_key(arg_template)
        if key is not None:
            argv_order.append(key)
            if key in effective:
                value = effective[key]
                # Guardrail 1: floats get 2 decimal places (budget formatting)
                if isinstance(value, float):
                    argv.append(f"{value:.2f}")
                else:
                    argv.append(str(value))
            else:
                return ResolveResponse(
                    validated=False,
                    errors=[Error(
                        code="SPEC_INVALID",
                        field=key,
                        message="Exec template references an unknown launch fact",
                    )],
                )
        else:
            # Guardrail 2: not a {key} template — pass literal
            argv.append(arg_template)
    
    # Human-readable flags (ALL flags, not just the 3 parameters)
    flags_human = []
    if runtime == "vllm":
        flags_human.append(f"--gpu-memory-utilization {effective['kv_cache_budget']:.2f}")
        flags_human.append(f"--max-model-len {effective['max_context']}")
        flags_human.append(f"--kv-cache-dtype {effective['kv_cache_dtype']}")
    elif runtime == "tensorrt":
        flags_human.append(f"--free_gpu_memory_fraction {effective['kv_cache_budget']:.2f}")
        flags_human.append(f"--max_seq_len {effective['max_context']}")
        if "batch_size" in effective:
            flags_human.append(f"--max_batch_size {effective['batch_size']}")
    
    # Notes about the RUNTIME's behaviour, derived from `runtime` alone.
    #
    # BL-050 AP-5 WO-5-B0 M5: the `metadata.vram_estimate` note is gone. It was
    # read from hand-authored Spark Specs and no producer survives — generated
    # Specs carry `metadata.profile_revision` and nothing else, and no Registry
    # column holds a VRAM figure. Keeping the branch would have made the note
    # appear or vanish according to which Spec generation a device happened to
    # be on, which is worse than not offering the estimate at all. Do not
    # reintroduce it from a default or a heuristic: an invented VRAM number in
    # an operator preview is read as a measurement.
    notes = []
    if runtime == "vllm":
        notes.append("vLLM uses pre-allocation strategy; VRAM may jump upfront.")


    preview = PreviewBlock(
        profile_id=request.profile_id,
        runtime=runtime,
        requested=requested,
        effective=effective,
        runtime_expansion=runtime_expansion,
        flags_human=flags_human,
        notes=notes
    )
    
    # Script name is a mandatory qualified Device-Spec launch fact: _validate_spec
    # rejects a spec without it, so there is no retired `script:` path form to
    # derive from and no invented stand-in to fall back to.
    script_name = exec_template["script_name"]
    
    exec_block = ExecBlock(
        abi_version="argv_v1",
        argv_order=argv_order,
        script_name=script_name,
        argv=argv,
    )
    
    effective_launch = EffectiveLaunch(preview=preview, exec=exec_block)
    
    # === Step 8: Build ui_schema (UI projection of spec) ===
    ui_constraints = {}
    for param, constraint in constraints.items():
        if param not in overridables:
            continue
        c_type = constraint.get("type", "numeric")
        
        if c_type == "numeric":
            base_range = constraint.get("base_range", {})
            rt_overrides = constraint.get("runtime_overrides", {}).get(runtime, {})
            eff_min = rt_overrides.get("min", base_range.get("min", 0.0))
            eff_max = rt_overrides.get("max", base_range.get("max", 1.0))
            step = constraint.get("step", 0.05)
            
            allowed = []
            val = eff_min
            while val <= eff_max + 1e-9:
                allowed.append(round(val, 2))
                val += step
            
            ui_constraints[param] = UiConstraint(type="numeric", allowed=allowed)
        
        elif c_type in ("values", "enum"):
            ui_constraints[param] = UiConstraint(
                type=c_type,
                allowed=constraint.get("allowed", [])
            )
    
    ui_schema = UiSchema(
        overridables=[] if composed else overridables,
        constraints={} if composed else ui_constraints
    )
    
    # === Step 8.5: Dropdown filter — remove HARD-blocked values (C3-3b) ===
    # Resolve digest once; reused by Step 9.
    _digest = None
    _store = None
    image_tag = profile.get("image")
    if inspect_runtime and image_tag:
        try:
            _inspector = DockerInspector()
            _digest = _inspector.image_identity(image_tag)
            if _digest:
                _store = CapabilityStore().read_only() if composed or inventory.DEVELOPMENT else CapabilityStore()
                for param, uc in ui_schema.constraints.items():
                    if uc.type not in ("values", "enum"):
                        continue
                    blocked = _store.get_hard_blocked_values(
                        profile=request.profile_id,
                        runtime_digest=_digest,
                        model=profile["model"],
                        field=param,
                    )
                    if blocked:
                        before_count = len(uc.allowed)
                        uc.allowed = [v for v in uc.allowed if v not in blocked]
                        logger.info(
                            "Step 8.5: Filtered %s from %s (was %d, now %d)",
                            blocked, param, before_count, len(uc.allowed),
                        )
                        if not uc.allowed:
                            logger.warning(
                                "Step 8.5: All values for %s filtered — dropdown empty",
                                param,
                            )
        except Exception as e:
            # The TYPE, not just the message: this handler is broad by design,
            # and an exception whose class is not recorded costs a source hunt
            # to identify. The one that actually occurred here -- a missing
            # `docker` raising FileNotFoundError out of the inspector -- is
            # handled at its source now, so anything reaching this line is a
            # fault nobody has classified yet and the reader needs its name.
            logger.warning(
                "Step 8.5 dropdown filter failed (non-fatal): %s: %s",
                type(e).__name__, e,
            )

    # === Step 9: Capability Store preflight (C3-3b Step 6b) ===
    # Check store for known failures before launching.
    # Reuses _digest and _store from Step 8.5.
    if _digest and _store:
        try:
            check = _store.check_before_launch(
                profile=request.profile_id,
                runtime_digest=_digest,
                model=profile["model"],
                effective_params=effective,
            )
            if check.blocked:
                logger.warning(
                    "BLOCKED by Capability Store: %s / %s (seen %dx)",
                    request.profile_id, check.signature, check.count,
                )
                return ResolveResponse(
                    validated=False,
                    errors=[Error(
                        code="KNOWN_FAILURE_RUNTIME",
                        field=check.signature,
                        message=f"Blocked: {check.message} (seen {check.count}x)",
                    )],
                    ui_schema=ui_schema,
                )
            if check.warned:
                logger.info(
                    "SOFT warning from Capability Store: %s / %s (seen %dx)",
                    request.profile_id, check.signature, check.count,
                )
                warnings.append(Warning(
                    code="KNOWN_SOFT_FAILURE",
                    field=check.signature or "runtime",
                    from_value=check.count,
                    to_value=check.count,
                    message=f"Previously failed: {check.message} (seen {check.count}x)",
                ))
        except Exception as e:
            logger.warning("Capability Store check failed (non-fatal): %s", e)

    # Log resolution
    override_summary = ", ".join(f"{k}={v}" for k, v in requested.items()) if requested else "none"
    logger.info(
        f"Resolved {request.profile_id}: "
        f"overrides=[{override_summary}], warnings={len(warnings)}"
    )
    
    return ResolveResponse(
        validated=True,
        errors=[],
        warnings=warnings,
        effective_launch=effective_launch,
        ui_schema=ui_schema
    )


@dataclass(frozen=True)
class Intent:
    namespace: Literal["productive", "trial"]
    profile: str
    revision: str
    bundle: str
    script: str
    argv: tuple[str, ...]
    session: str | None = None
    budget: float | None = None


@dataclass(frozen=True)
class Launch:
    device: str
    root: Path
    intent: Intent
    image: str
    script_bytes: bytes
    config_bytes: bytes | None
    challenge: str


@dataclass(frozen=True)
class Protection:
    launch: Launch
    verified_image: str
    assets: Literal["verified", "inapplicable"]
    resources: Literal["verified", "inapplicable"]


def _authorize(launch: Launch) -> Launch | None:
    """Independent exact approval, including Device, roots and launch identity."""
    return None


def _protect(launch: Launch):
    """Must hold image, applicable asset and resource guarantees through use."""
    raise PermissionError("no physical protection provider")


def _run(launch: Launch):
    raise PermissionError("no Heavy runner")


def _check_command(intent, spec, script):
    # Installed deployment stores the launch digest even for a plain Trial,
    # but no separate plain argv. Only its deterministic default may be approved.
    default = spec["defaults"]["kv_cache_budget"]
    if intent.budget is not None and intent.budget != default:
        raise ValueError("Trial budget override refused")
    command, effective = _trial_default(intent.profile, spec)
    if command.script_name != script or intent.script != script or tuple(command.argv) != intent.argv:
        raise ValueError("stale Heavy command")
    return effective


def _trial_default(profile, spec):
    default = spec["defaults"]["kv_cache_budget"]
    if _numeric_value_error("kv_cache_budget", default):
        raise ValueError("invalid Trial budget")
    result = _resolve_spec(ResolveRequest(profile_id=profile), spec, inspect_runtime=False)
    if not result.validated or result.effective_launch.preview.effective["kv_cache_budget"] != default:
        raise ValueError("invalid Trial default")
    return result.effective_launch.exec, result.effective_launch.preview.effective


def _isolated_command(intent, spec, script):
    if _numeric_value_error("kv_cache_budget", intent.budget if intent.budget is not None
                            else spec["defaults"]["kv_cache_budget"]):
        raise ValueError("invalid Heavy budget")
    overrides = {} if intent.budget is None else {"kv_cache_budget": intent.budget}
    request = ResolveRequest(profile_id=intent.profile, overrides=overrides)
    result = _resolve_spec(request, spec, inspect_runtime=False)
    if not result.validated:
        raise ValueError("invalid Heavy launch")
    command = result.effective_launch.exec
    if command.script_name != script or intent.script != script or tuple(command.argv) != intent.argv:
        raise ValueError("stale Heavy command")
    return result.effective_launch.preview.effective


def _derive(slot, intent, challenge):
    spec, image, script, body, config = slot._launch_material(intent, _isolated_command)
    return Launch(slot.device, slot.root, intent, image, body, config, challenge)


def _admit(slot, check, verify, *, final=True):
    """All starts must retain exclusion and revalidate after the survey."""
    slot._require_free(check)
    verify()
    if slot.root == inventory._AGENT / "config" / "heavy":
        _trial_guard.require_recovery(persist=final)
    check()


def _trial_variables(names):
    """Read only the approved process inputs for this comparison under exclusion."""
    environment = os.environ
    values = tuple(environment.get(name) for name in names)
    if not all(values):
        raise ValueError("missing approved Trial variable")
    return values


def _trial_composition(spec, proof, image, argv):
    composition = spec["metadata"]["composition"]
    invocation = composition["invocation"]
    mode = invocation["mode"]
    container = proof["container"]
    env = container.get("env", {})
    names = container.get("env_names", [])
    if (set(container) - {"mounts", "env", "env_names"} or type(names) is not list
            or len(set(names)) != len(names) or set(names).intersection(env)
            or any(not re.fullmatch("[A-Za-z_][A-Za-z0-9_]*", key) for key in [*names, *env])
            or any(type(v) is not str or any(ord(c) < 32 for c in v) for v in env.values())):
        raise ValueError("invalid approved Trial variables")
    validate_ple(spec, container, proof.get("bindings", ()))
    forwarded = _trial_variables(names)

    # Check generated Spec arguments, never the shell preview.
    fixed = spec["qualified"]["fixed_flags"]
    locator = invocation["serve_locator"]
    model, pin = proof["upstream"]
    prefix = [] if mode == "image_entrypoint" else ["vllm", "serve"]
    prefix.append(shlex.quote(locator or model))
    if fixed[:len(prefix)] != prefix:
        raise PermissionError("inconsistent Trial invocation")
    memory = _bound_policy(spec)["memory"]
    if str(memory["context_tokens"]) != argv[1]:
        raise ValueError("unbound Trial context")
    serve = [*prefix[:-1], locator or model]
    revisions = []
    for flag in fixed[len(prefix):]:
        tokens = shlex.split(flag)
        if (len(tokens) not in (1, 2) or len(tokens) == 2 and tokens[1].startswith("--")
                or not re.fullmatch(r"--[a-z][a-z0-9-]*", tokens[0])
                or tokens[0] in {"--model", "--download-dir"}):
            raise PermissionError("ambiguous Trial serve arguments")
        if tokens[0] == "--revision":
            revisions.append(flag)
        serve.extend(tokens)
    if revisions != ([] if locator else ["--revision " + pin]):
        raise PermissionError("inconsistent Trial revision")
    port = spec["profile"]["port"]
    offset = len(prefix)
    if (type(port) is not int or not 1 <= port <= 65535
            or serve[offset:offset+4] != ["--host", "0.0.0.0", "--port", str(port)]
            or any(arg.split("=", 1)[0].replace("_", "-") in {"--host", "--port", "--gpu-memory-utilization",
                                                               "--max-model-len", "--kv-cache-dtype"}
                   for arg in serve[offset+4:])):
        raise ValueError("unbound Trial listener")
    serve.extend(["--gpu-memory-utilization", argv[0], "--max-model-len", argv[1], "--kv-cache-dtype", argv[2]])
    invocation = linux._trial_invocation(image, mode, upstream=locator is None)
    if invocation[0] == [linux.NVIDIA_ENTRYPOINT]:
        if {"NVIDIA_VISIBLE_DEVICES", "CUDA_VISIBLE_DEVICES"}.intersection([*env, *names]):
            raise PermissionError("conflicting GPU selection")
        for mount in container["mounts"].values():
            target = mount.split(":")[1]
            if target in ("/opt", "/opt/nvidia") or target.startswith("/opt/nvidia/"):
                raise PermissionError("mount shadows NVIDIA entrypoint or hooks")
    return invocation, forwarded, serve


def _pinned_image(reference):
    image, digests = linux.local_image(reference)
    repository, digest = reference.split("@")
    # RepoDigests drops a tag, but never drop a registry port or accept
    # a different repository advertising the same content.
    untagged = re.sub(r":[^/:]+$", "", repository)
    if reference not in digests and f"{untagged}@{digest}" not in digests:
        raise PermissionError("foreign Trial repository")
    return image, digests


def _trial_material(slot, expected, client, release):
    summary, data = slot._snapshot()
    if data is None or expected != (summary.display_name, summary.revision, summary.session, summary.bundle):
        raise PermissionError("stale Trial selection")
    proof = inventory._installed_approval(slot, summary, client, release)
    entry = data["entry"]
    files = {key: value.encode() for key, value in data["files"].items()}
    spec = spec_loader._validate_spec(load_trial_spec(files[entry["spec"]]), summary.display_name)
    profile = spec["profile"]
    family, third = {"vllm": ("vllm", "kv_cache_dtype"), "tensorrt": ("trt", "batch_size")}[profile["runtime"]]
    name = spec["qualified"]["container_name"]
    if (not re.fullmatch(family + r"_[A-Za-z0-9_.-]{1,250}", name)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,254}", summary.display_name)
            or "composition" in spec or not profile["model"].strip()
            or spec["exec_template"]["argv"] != ["{kv_cache_budget}", "{max_context}", "{" + third + "}"]):
        raise ValueError("unsupported Trial identity or command")
    if family == "vllm" and "composition" not in spec["metadata"]:
        validate_ple(spec, {})
    command, effective = _trial_default(summary.display_name, spec)
    argv = command.argv
    if command.script_name != entry["start_script"] or float(argv[0]) != effective["kv_cache_budget"]:
        raise ValueError("inexact Trial command")
    reference = summary.image
    image, digests = _pinned_image(reference)
    _check_capabilities(profile, image, digests, effective, strict=inventory.DEVELOPMENT)
    invocation = policy = mounts = None
    if "composition" in spec["metadata"]:
        mounts = inventory._check_trial_assets(summary, proof, argv, spec, files, data)
        invocation = _trial_composition(spec, proof, image, argv)
        policy = spec["metadata"]["composition"]["resource_policy"]
    elif (proof is not None or "activation" in spec["metadata"]
          or b"COMPOSED_LAUNCH_NOT_ADMITTED" in files[entry["start_script"]]):
        raise PermissionError("unexpected Trial preview")
    return (summary, proof, image, digests, invocation, mounts, spec, entry, files), argv, policy


def _precheck_trial(*, profile, revision, session, bundle):
    """Return only a resource estimate. Never convey authority beyond exclusion."""
    expected = profile, revision, session, bundle
    return _admit_trial(expected, None)


def _trial_description(slot, client, release):
    summary, data = slot._snapshot()
    if data is None:
        raise HeavyConflict
    target, approval = inventory._installed_entry(slot, summary, client, release)
    spec = spec_loader._validate_spec(yaml.safe_load(data["files"][data["entry"]["spec"]]), summary.display_name)
    profile = spec["profile"]
    port = profile["port"]
    flags = spec["qualified"]["fixed_flags"]
    if (type(port) is not int or not 1 <= port <= 65535
            or not isinstance(approval.get("device"), str) or not approval["device"].strip()):
        raise HeavyConflict
    if "composition" not in spec["metadata"]:
        if (flags[:2] != ["--host=0.0.0.0", f"--port={port}"]
                or any(f.split("=")[0].split()[0] in {"--host", "--port"} for f in flags[2:])):
            raise HeavyConflict
    served = [f.partition("=")[2] if f.startswith("--served-model-name=") else shlex.split(f)[1]
              for f in flags if f.startswith(("--served-model-name=", "--served-model-name "))]
    if len(served) > 1:
        raise HeavyConflict
    start = TrialStart(namespace="trial", profile_id=summary.display_name, profile_revision=summary.revision,
                       candidate_session_id=summary.session, candidate_bundle_id=summary.bundle,
                       expected_launch=summary.expected_identity, **target)
    invocation = spec["metadata"].get("composition", {}).get("invocation", {})
    model = served[0] if served else invocation.get("serve_locator") or profile["model"]
    return dict(start=start.model_dump(), device=approval["device"], runtime=profile["runtime"],
                runtime_version=profile["runtime_version"], port=port, model=model,
                container=spec["qualified"]["container_name"])


def describe_trial(*, with_protection=False):
    with inventory._deployment() as (slot, profiles, check):
        result = _trial_description(slot, json.loads(profiles[3])["client_id"],
                                    json.loads(check.agent_manifest)["agent_payload_id"])
        summary, data = slot._snapshot()
        spec = yaml.safe_load(data["files"][data["entry"]["spec"]])
        identity = linux.named_container(result["container"])
        if identity:
            owned = dict(identity=identity, name=result["container"], profile=summary.display_name,
                         trial=(summary.session, summary.bundle))
            if linux.verify_owned(**owned) == "running":
                image, _ = linux.local_image(summary.image)
                linux.verify_owned(**owned, launched=(image, summary.revision))
                if "composition" in spec["metadata"]:
                    # An old assignment still has physical state and exact stop.
                    # Only a currently protected instance can be reattached.
                    policy = _bound_policy(spec)
                    total = linux._trial_memory_facts()["total_mib"]
                    gmu = round(spec["defaults"]["kv_cache_budget"] * 1000)
                    limits = _caps(total * gmu // 1000, policy["memory"]["cgroup_slack_gib"])
                    limits["watchdog"] = policy["memory"]["watchdog"]
                    _trial_runner.verify_limits(identity, limits, owned["trial"])
                    if with_protection:
                        result["_context"] = policy["memory"]["context_tokens"]
                result["instance_id"] = identity
        check()
        if with_protection:
            return result, "d10" if "composition" in spec["metadata"] else "plain"
        return result


@inventory.dispatch_guard()
def start_trial(request: TrialStart):
    if type(request) is not TrialStart:
        raise HeavyConflict
    request = TrialStart.model_validate(request)
    try:
        return _admit_trial((request.profile_id, request.profile_revision, request.candidate_session_id,
                             request.candidate_bundle_id), request)
    except (FileExistsError, inventory.HeavyRefusal, HeavyConflict, HeavyUncertain):
        raise
    except Exception:
        raise HeavyConflict from None


def _admit_trial(expected, request):
    if any(type(value) is not str for value in expected):
        raise ValueError("invalid Trial selection")
    with inventory._deployment() as (slot, profiles, check):
        client = json.loads(profiles[3])["client_id"]
        release = json.loads(check.agent_manifest)["agent_payload_id"]
        if inventory.DEVELOPMENT and request is not None:
            from . import _window

            _window.bind(check, slot, request)

        def validate():
            if request is None:
                return
            description = _trial_description(slot, client, release)
            if description["start"] != request.model_dump():
                raise HeavyConflict

        validate()
        material = _trial_material(slot, expected, client, release)

        def verify():
            validate()
            if material != _trial_material(slot, expected, client, release):
                raise PermissionError("Trial changed during survey")

        _admit(slot, check, verify, final=False)
        binding, argv, policy = material
        summary, spec = binding[0], binding[6]
        if inventory.DEVELOPMENT and request is not None:
            if spec["profile"]["port"] != check.window_port:
                raise HeavyConflict

        def admission_plan():
            if "composition" not in spec["metadata"]:
                return None
            return _memory_plan(policy, argv)

        if request is not None:
            name = spec["qualified"]["container_name"]
            conflict = linux.inactive_trial(name, summary)
            if conflict is not None:
                admission_plan()  # Refuse before reclaiming. Re-read after the new survey.
                linux.remove_inactive(conflict, name, check)
                _admit(slot, check, verify, final=False)
            if linux.named_container(name) is not None:
                raise HeavyConflict
        result = admission_plan()
        if result and result["explicit_reserve_warning"]:
            logger.warning("Trial explicit GMU exceeds automatic reserve target")
        check()
        if request is None:
            return result
        # Neither an estimate nor a refused plan consumes recovery.
        _trial_guard.require_recovery()
        check()
        try:
            return HeavyResult(outcome="STARTED", instance_id=_trial_runner.dispatch(slot, material, result, check))
        except Exception:
            raise HeavyUncertain from None


def runtime_state() -> RuntimeState:
    """Never infer vacancy from an empty list or a missing assignment."""
    result = RuntimeState()
    try:
        with inventory.state_read() as finish:
            result = linux.observe_state()
            result.trial = finish()
    except FileExistsError:
        return RuntimeState()
    except Exception:
        # A torn read or lost lock invalidates availability and assignment.
        return RuntimeState(live=result.live, ollama=result.ollama)
    if result.trial.state == "UNKNOWN" and result.occupancy == "FREE":
        result.occupancy = "UNKNOWN"
    return result


@inventory.dispatch_guard()
def stop_ollama():
    # A timed-out HTTP client does not cancel systemctl. Keep exclusion on
    # stdin through dispatch, including when the Python parent disappears.
    if inventory.DEVELOPMENT:
        from . import _window

        with inventory._deployment() as (slot, _, check):
            _window.bind(check, slot, None)
            check.window()
            state = linux.observe_state()
            if not state.live_complete or state.live or state.occupancy != "OLLAMA":
                raise PermissionError("Ollama stop unverified")
            return service_manager.stop_service("ollama", stdin=check.pass_fds[-1])
    with inventory._activation() as active:
        return service_manager.stop_service("ollama", stdin=active.fd)


@inventory.dispatch_guard()
def start_ollama():
    """Use the installed Device guard even for direct calls outside HTTP."""
    with inventory._deployment() as (slot, _, check):
        state = _state(slot)

        def verify():
            if _state(slot) != state:
                raise PermissionError("Device state changed")

        _admit(slot, check, verify)
        if inventory.DEVELOPMENT:
            from . import _window

            _window.bind(check, slot, None)
            check.window()
            _admit(slot, check, verify)
            # sudo closes extra fds. In Development the outer Device flock
            # fences both installations even after service process loss.
            check.activation_fd = check.pass_fds[-1]
        # sudo closes extra descriptors. Activation, installed runtime and
        # Trial writers all take .deploy.lock first. Keep that open file
        # description on non-tty stdin through the last capable client.
        return _PROCESS(service_manager.OLLAMA_START, stdin=check.activation_fd, start_new_session=True,
                        capture_output=True, text=True, timeout=service_manager.ACTION_TIMEOUT_SEC)


def start_heavy(slot, intent: Intent):
    """Internal isolated authority seam. Installed mutations require v2 bindings."""
    if slot is None or slot.root == inventory._AGENT / "config" / "heavy":
        raise PermissionError("installed start requires productive binding")
    with slot._exclusive() as check:
        try:
            (slot.root / ".writer").lstat()
        except FileNotFoundError:
            pass
        else:
            raise PermissionError("stranded Trial writer")
        launch = _derive(slot, intent, secrets.token_hex(32))
        approval = _authorize(launch)
        if type(approval) is not Launch or approval != launch:
            raise PermissionError("Heavy authority refused")
        with _protect(launch) as proof:
            if (type(proof) is not Protection or proof.launch != launch
                    or proof.verified_image != launch.image
                    or proof.assets not in ("verified", "inapplicable")
                    or proof.resources not in ("verified", "inapplicable")):
                raise PermissionError("unverified Heavy launch")
            def verify():
                if _derive(slot, intent, launch.challenge) != launch:
                    raise PermissionError("Heavy launch changed during observation")

            _admit(slot, check, verify)
            return _run(launch)


class HeavyConflict(PermissionError):
    """Binding or observed target conflicts with this request."""


class HeavyUncertain(RuntimeError):
    """No safe conclusion about the physical outcome."""


_PROCESS = subprocess.run


def _state(slot):
    names = {p.name for p in slot.root.iterdir()}
    if ".writer" in names:
        raise PermissionError("unresolved Device state")
    if "candidate_current" in names:
        return slot.summary()
    if not inventory._empty_slot(slot.root):
        raise PermissionError("incomplete Trial state")
    return None


@inventory.dispatch_guard()
def stop_trial(request: TrialStop) -> HeavyResult:
    if type(request) is not TrialStop:
        raise HeavyConflict
    request = TrialStop.model_validate(request)
    try:
        with inventory._deployment() as (slot, _, check):
            if inventory.DEVELOPMENT:
                from . import _window

                _window.bind(check, slot, request)
            linux.stop_trial(request.expected_instance_id, request.profile_id,
                             request.candidate_session_id, request.candidate_bundle_id, check)
            check()
            return HeavyResult(outcome="OFF", instance_id=request.expected_instance_id)
    except (FileExistsError, inventory.HeavyRefusal):
        raise
    except linux.OwnershipConflict:
        raise HeavyConflict from None
    except (OSError, ValueError, TypeError, AttributeError, KeyError, OverflowError,
            subprocess.SubprocessError, yaml.YAMLError, SpecParseError):
        raise HeavyUncertain from None


@inventory.dispatch_guard()
def mutate_productive(request: HeavyStart | HeavyStop) -> HeavyResult:
    """The same closed request shapes apply to HTTP and direct calls."""
    if type(request) not in (HeavyStart, HeavyStop):
        raise HeavyConflict
    try:
        request = type(request).model_validate(request)
        with inventory._deployment() as (slot, release, check):
            if inventory.DEVELOPMENT:
                from . import _window

                _window.bind(check, slot, request)
            root, entries, files, _ = release
            entry = next((e for e in entries if e["profile_id"] == request.profile_id), None)
            if entry is None:
                raise HeavyConflict
            spec = spec_loader._validate_spec(yaml.safe_load(files[entry["spec"]]), request.profile_id)
            name = spec["qualified"]["container_name"]
            stopping = isinstance(request, HeavyStop)
            script = entry["stop_script" if stopping else "start_script"]

            def dispatch(argv, **binding):
                # Only this validated entry under this deployment may reach Bash.
                if inventory.DEVELOPMENT:
                    check.window()
                    if stopping:
                        linux.verify_owned(request.expected_instance_id, name, request.profile_id)
                    elif spec["profile"]["port"] != check.window_port:
                        raise HeavyConflict
                cmd = linux.mediated_command(root / "scripts" / script, argv, name, **binding)
                check()
                result = _PROCESS(cmd, capture_output=True, timeout=120, pass_fds=check.pass_fds)
                if result.returncode != 0:
                    raise HeavyUncertain
                check()
                return result.stdout

            if stopping:
                # Stop needs the installed name and family, never the Trial pointer or current image.
                return _stop(request, name, check, dispatch)
            if "composition" in spec["metadata"]:
                return _start_protected(slot, release, request, name, check)
            return _start(request, root, script, spec, name, slot, check, dispatch)
    except (HeavyConflict, FileExistsError, inventory.HeavyRefusal):
        raise
    except linux.OwnershipConflict:
        raise HeavyConflict from None
    except (OSError, ValueError, TypeError, AttributeError, KeyError, OverflowError,
            subprocess.SubprocessError, yaml.YAMLError, SpecParseError):
        raise HeavyUncertain from None


def _stop(request, name, check, dispatch):
    expected = request.expected_instance_id
    current = linux.named_container(name)
    if current is None:
        if not linux.removal_confirmed(expected, name):
            raise HeavyConflict
    else:
        if current != expected:
            raise HeavyConflict
        linux.verify_owned(expected, name, request.profile_id)
        if linux.named_container(name) != expected:
            raise HeavyConflict
        dispatch((name,), owned=expected)
        if not linux.removal_confirmed(expected, name):
            raise HeavyUncertain
    check()
    return HeavyResult(outcome="OFF", instance_id=expected)


def _check_capabilities(profile, image, digests, effective, *, strict=False):
    store = CapabilityStore()
    if strict:
        store.read_only()
    for digest in {image, *(d.split("@")[-1] for d in digests)}:
        if store.check_before_launch(profile=profile["id"], runtime_digest=digest,
                                     model=profile["model"], effective_params=effective).blocked:
            raise HeavyConflict


def _protected_checks(slot, release, agent, request, check):
    from . import _productive

    state = _state(slot)
    material = _productive.material(slot, release, agent, request)

    def verify():
        if _state(slot) != state or material != _productive.material(slot, release, agent, request):
            raise HeavyConflict

    name = material[0][6]["qualified"]["container_name"]
    collision = linux.named_container(name)
    _admit(slot, check, verify, final=False)
    if collision != linux.named_container(name):
        raise HeavyConflict
    if collision is not None:
        linux.verify_owned(collision, name, request.profile_id, inactive_only=True)
    _, argv, policy = material
    plan = _memory_plan(policy, argv)
    check()
    return material, plan, collision


def _memory_plan(policy, argv):
    return _plan(policy, explicit_gmu_millis=round(float(argv[0]) * 1000), **linux._trial_memory_facts())


def _start_protected(slot, release, request, name, check):
    material, limits, collision = _protected_checks(slot, release, check.agent_manifest, request, check)
    if collision is not None:
        if linux.named_container(name) != collision:
            raise HeavyConflict
        linux.verify_owned(collision, name, request.profile_id, inactive_only=True)
        linux.remove_inactive(collision, name, check)
        renewed, limits, remaining = _protected_checks(slot, release, check.agent_manifest, request, check)
        if remaining is not None or renewed != material:
            raise HeavyConflict
    if linux.named_container(name) is not None:
        raise HeavyConflict
    if limits["explicit_reserve_warning"]:
        logger.warning("Productive explicit GMU exceeds automatic reserve target")
    _trial_guard.require_recovery()
    check()
    try:
        identity = _trial_runner.protected(material, limits, check, trial=None)
    except Exception:
        raise HeavyUncertain from None
    return HeavyResult(outcome="STARTED", instance_id=identity)


def _start(request, root, script, spec, name, slot, check, dispatch):
    if request.profile_bundle_id != root.name or request.profile_revision != spec["metadata"]["profile_revision"]:
        raise HeavyConflict
    resolved = _resolve_spec(ResolveRequest(profile_id=request.profile_id, overrides=request.overrides),
                             spec, inspect_runtime=False)
    if not resolved.validated:
        raise HeavyConflict
    command = resolved.effective_launch.exec
    effective = resolved.effective_launch.preview.effective
    if (command.script_name != script
            or json.dumps(request.effective, sort_keys=True, allow_nan=False) != json.dumps(effective, sort_keys=True)):
        raise HeavyConflict
    state = _state(slot)
    reference = spec["profile"]["image"]
    image, digests = linux.local_image(reference)
    _check_capabilities(spec["profile"], image, digests, effective)

    def verify():
        if _state(slot) != state or linux.local_image(reference) != (image, digests):
            raise HeavyConflict

    collision = linux.named_container(name)
    _admit(slot, check, verify, final=False)
    if collision is not None:
        if linux.named_container(name) != collision:
            raise HeavyConflict
        linux.verify_owned(collision, name, request.profile_id, inactive_only=True)
        linux.remove_inactive(collision, name, check)
        _admit(slot, check, verify, final=False)
    if linux.named_container(name) is not None:
        raise HeavyConflict
    _trial_guard.require_recovery()
    check()
    receipt = dispatch(command.argv, reference=reference, pinned=image)
    if not isinstance(receipt, bytes) or not re.fullmatch(rb"[0-9a-f]{64}\n", receipt):
        raise HeavyUncertain
    identity = receipt[:-1].decode("ascii")
    try:
        linux.verify_owned(identity, name, request.profile_id, launched=(image, request.profile_revision))
    except linux.OwnershipConflict:
        raise HeavyUncertain from None
    if linux.named_container(name) != identity:
        raise HeavyUncertain
    check()
    return HeavyResult(outcome="STARTED", instance_id=identity)
