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

import logging
import math
import secrets
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import List, Literal

import yaml

from ..platform.linux import container_inspector as linux
from ..platform.linux.container_inspector import DockerInspector
from . import profile_inventory as inventory
from . import spec_loader
from .capability_store import CapabilityStore
from .models import (
    EffectiveLaunch,
    Error,
    ExecBlock,
    PreviewBlock,
    ResolveRequest,
    ResolveResponse,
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


def resolve(request: ResolveRequest) -> ResolveResponse:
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
    for key in request.overrides.keys():
        if key not in overridables:
            return ResolveResponse(
                validated=False,
                errors=[Error(
                    code="UNSUPPORTED_OVERRIDE",
                    field=key,
                    message=f"Parameter '{key}' is not overridable. Allowed: {overridables}"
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
        overridables=overridables,
        constraints=ui_constraints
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
                _store = CapabilityStore()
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
    spec, image, script, body, config = slot._launch_material(intent, _check_command)
    return Launch(slot.device, slot.root, intent, image, body, config, challenge)


def _reserve(slot, token, check, verify):
    """Both namespaces must retain exclusion and revalidate after the survey."""
    slot._require_free(check)
    verify()
    check()
    slot._reserve_start(token, check)


def start_heavy(slot, intent: "Intent | _Script"):
    """Reserve before dispatch. Even success cannot prove the Device is free."""
    if slot is None:
        return _installed(intent)
    if slot.root == inventory._AGENT / "config" / "heavy":
        if (type(intent) is not Intent or intent.namespace != "productive" or intent.session is not None
                or slot.device != "local" or slot._roots[1:] != (inventory._AGENT / "releases", inventory._PROFILES)):
            raise PermissionError("foreign installed start")
        path = inventory._PROFILES / "releases" / inventory._hex(intent.bundle) / "scripts" / intent.script
        return _installed(_Script(path, intent.argv, 120), expected=intent)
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

            _reserve(slot, launch.challenge, check, verify)
            return _run(launch)


@dataclass(frozen=True)
class _Script:
    path: Path
    argv: tuple[str, ...]
    timeout: int


def execute_installed(command, *, capture_output, text, timeout):
    if not capture_output or not text or timeout != 120:
        raise ValueError("invalid process contract")
    try:
        return start_heavy(None, _Script(Path(command[0]), tuple(command[1:]), timeout))
    except (KeyError, TypeError, AttributeError, UnicodeError, yaml.YAMLError, SpecParseError, TimeoutError):
        raise PermissionError("unavailable deployment evidence") from None


_PROCESS = subprocess.run


def _dispatch(request, name, **binding):
    cmd = linux.mediated_command(request.path, request.argv, name, **binding)
    return _PROCESS(cmd, capture_output=True, text=True, timeout=request.timeout)


def _state(slot):
    names = {p.name for p in slot.root.iterdir()}
    if ".writer" in names or ".cid.unattempted" in names:
        raise PermissionError("unresolved Device state")
    if "candidate_current" in names:
        return slot.summary()
    if names - {".guard", ".pending", ".effect", ".cid"}:
        raise PermissionError("incomplete Trial state")
    return None


def _receipt(slot, name, intent):
    token = inventory._hex(inventory._regular(slot.root / ".pending", 64).decode())
    cid = inventory._hex(inventory._regular(slot.root / ".cid", 65).decode().removesuffix("\n"))
    raw = inventory._regular(slot.root / ".effect", 4096)
    record = inventory._document(raw, {"challenge", "bundle", "profile", "image", "revision"})
    image = record["image"]
    if not image.startswith("sha256:"):
        raise PermissionError("invalid receipt image")
    inventory._hex(image[7:])
    if (record != dict(challenge=token, bundle=intent.bundle, profile=intent.profile,
                       image=image, revision=intent.revision)
            or linux.named_container(name) != cid):
        raise PermissionError("wrong productive effect")
    linux.verify_effect(cid, name, image, intent.profile, intent.revision, token)
    return cid, token


def _stop(slot, request, name, intent, check):
    if not any(p.name in {".pending", ".effect", ".cid"} for p in slot.root.iterdir()):
        if linux.named_container(name) is not None:
            raise PermissionError("unowned container")
        return subprocess.CompletedProcess(request.argv, 0, f"Stopping {name}...\nStopped {name}\n", "")
    cid, token = _receipt(slot, name, intent)
    check()
    result = _dispatch(request, name, owned=cid)
    if result.returncode == 0:
        # Independent absence of this ID after an exact synchronous stop/rm,
        # never a vacancy-only survey or a script's suppressed exit code.
        if not linux.removal_confirmed(cid, name):
            raise PermissionError("removal unproven")
        check()
        if inventory._regular(slot.root / ".pending", 64) != token.encode():
            raise PermissionError("changed reservation")
        for member in (".cid", ".effect", ".pending"):
            (slot.root / member).unlink()
    return result


def _installed(request, *, expected=None):
    if type(request) is not _Script or request.timeout != 120:
        raise PermissionError("invalid installed command")
    with inventory._deployment() as (slot, release, check):
        root, entries, files, _ = release
        script, argv = request.path.name, request.argv
        if request.path.parts != (root / "scripts" / script).parts:
            raise PermissionError("foreign script")
        stopping = script.endswith("_stop.sh")
        entry, = (e for e in entries if (
            e["stop_script"] == script and argv == (e["start_script"].removesuffix("_start.sh"),)
            if stopping else e["start_script"] == script))
        spec = spec_loader._validate_spec(yaml.safe_load(files[entry["spec"]]), entry["profile_id"])
        name = spec["qualified"]["container_name"]
        state = _state(slot)
        intent = Intent("productive", entry["profile_id"], spec["metadata"]["profile_revision"],
                        root.name, script, argv, budget=None if stopping or not argv else float(argv[0]))
        if expected is not None:
            if (stopping or expected.profile != intent.profile or expected.revision != intent.revision
                    or expected.bundle != intent.bundle or expected.script != script):
                raise PermissionError("stale productive intent")
            _check_command(expected, spec, script)
        if stopping:
            return _stop(slot, request, name, intent, check)
        effective = _check_command(intent, spec, script)
        reference = spec["profile"]["image"]
        image, digests = linux.local_image(reference)
        store = CapabilityStore()
        for digest in {image, *(d.split("@")[-1] for d in digests)}:
            if store.check_before_launch(profile=intent.profile, runtime_digest=digest,
                                         model=spec["profile"]["model"], effective_params=effective).blocked:
                raise PermissionError("known runtime failure")

        def verify():
            if (linux.named_container(name) is not None or _state(slot) != state
                    or linux.local_image(reference) != (image, digests)
                    or any(p.name in {".cid", ".effect"} for p in slot.root.iterdir())):
                raise PermissionError("productive protection changed")

        token = secrets.token_hex(32)
        _reserve(slot, token, check, verify)
        binding = inventory._canonical(dict(challenge=token, bundle=intent.bundle, profile=intent.profile,
                                            image=image, revision=intent.revision))
        with (slot.root / ".effect").open("xb") as handle:
            handle.write(binding)
        result = _dispatch(request, name, reference=reference, pinned=image,
                           receipt=slot.root / ".cid", effect=token)
        if result.returncode == 0:
            _receipt(slot, name, intent)
        elif 0 < result.returncode < 128:
            # No recovery on timeout, cancellation, signals or missing proof.
            # Only consume the main shell's one-use pre-create acknowledgement
            # synchronously, while both original locks are still held.
            proof = slot.root / ".cid.unattempted"
            if any(p.name == proof.name for p in slot.root.iterdir()):
                check()
                if (inventory._regular(proof, 68) != f"{token}:{result.returncode}".encode()
                        or inventory._regular(slot.root / ".pending", 64) != token.encode()
                        or inventory._regular(slot.root / ".effect", 4096) != binding
                        or any(p.name == ".cid" for p in slot.root.iterdir())):
                    raise PermissionError("contradictory pre-create evidence")
                proof.unlink()
                (slot.root / ".effect").unlink()
                (slot.root / ".pending").unlink()
        return result
