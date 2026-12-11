"""
Loads the machine-local deployment binding from deployment_targets.yaml,
applies documented defaults and reads the target-type manifest; errors name
exactly what is missing.

Runs on the MainHost only: `deploy/` drives a deployment, and the device bundle
carries `app/` alone (`build.py`), so the state-root import below never has to
resolve on a device.
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from os_organism.config.yaml_strict import strict_safe_load
from os_organism.persistence.state_root import deployment_binding_path

# Still the anchor for target-type MANIFESTS, which are source artifacts that
# travel with the checkout (`load_target_manifest` below).
_DA_ROOT = Path(__file__).resolve().parents[1]

# BL-050 AP-3: the binding file is operator state (hosts, users, provisioned
# ids), not a source artifact, and it moved from `<device_agents>/` onto the
# configured state root. As in `EC/registry/store`, the name survives as an
# OVERRIDE SLOT rather than a value: `None` means "ask the resolver", which
# happens per call, so importing this module still reads no config. The two
# `test_deploy_ops` cases that point it at an absent file keep working.
_DEFAULT_BINDING_PATH: Optional[Path] = None

# Deploy-time INPUT only. Runtime identity truth is identity.json on the device
# (D-8); device_id is provisioned, NEVER derived from hostname.
_MANDATORY = ("target_type", "host", "ssh_user", "client_id", "agent_id", "device_id", "device_name", "uv_bin")


class BindingError(Exception):
    """Deployment binding is missing, unknown, or incomplete."""


# The direct deploy commands mutate a device and so ask the production
# predicate FIRST, before this module reads a binding. Spelled here rather than
# in `__main__` because this file already holds the deploy path's one edge onto
# `persistence.state_root`.
NOT_PRODUCTION_ROOT = "NOT_PRODUCTION_ROOT"
# BL-203 F203-08: the active production release whose configured state root
# is absent or has no valid marker of its own (`state_root.productive_root_problem`;
# the same spelling as `state_root.UNMARKED_PRODUCTION_ROOT`).
UNMARKED_PRODUCTION_ROOT = "UNMARKED_PRODUCTION_ROOT"


def production_refusal() -> Optional[str]:
    """``None`` when this code is the active production release on an admitted
    state root, else why not.

    Two refusals: not the active production release (`NOT_PRODUCTION_ROOT`),
    or production whose configured state root is absent, unmarked or carries
    an invalid marker (`UNMARKED_PRODUCTION_ROOT`); a check that raises
    refuses with the latter. Both functions are read off their module at the
    call, so a test's patch of `os_organism.persistence.state_root` is what is
    asked. Nothing overrides them: there is no flag, no environment variable
    and no dry run that turns a refusal into a deploy.
    """
    from os_organism.persistence import state_root

    if not state_root.is_production_root():
        return (
            f"{NOT_PRODUCTION_ROOT}: not the active production release; refusing "
            "to mutate a device (no binding read, no Agent contacted)"
        )
    try:
        problem = state_root.productive_root_problem()
    except Exception as exc:  # noqa: BLE001 - a failed check refuses, never deploys
        problem = f"the state root check failed ({type(exc).__name__}: {exc})"
    if problem is None:
        return None
    return (
        f"{UNMARKED_PRODUCTION_ROOT}: {problem}; refusing to mutate a device "
        "(no binding read, no Agent contacted)"
    )


@dataclass
class Binding:
    name: str
    target_type: str
    host: str
    ssh_user: str
    service_user: str
    service_group: str
    client_id: str
    agent_id: str
    device_id: str
    device_name: str
    uv_bin: str
    defaults_applied: list = field(default_factory=list)


def _resolve_binding_path(path=None) -> Path:
    """The binding file to read: explicit argument, else the override slot,
    else the configured state root. Resolved per call, never at import."""
    if path:
        return Path(path)
    if _DEFAULT_BINDING_PATH is not None:
        return Path(_DEFAULT_BINDING_PATH)
    return deployment_binding_path()


def _read_binding_doc(path: Path) -> dict:
    """Parse the binding file into its raw `{name: entry}` mapping.

    Shared by `load_binding` and `list_bindings` so both report a missing or
    malformed file in exactly the same words — an enumeration that failed
    differently from the load would send an operator looking for two faults.
    """
    if not path.is_file():
        raise BindingError(f"binding file not found: {path}")
    doc = strict_safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(doc, dict):
        raise BindingError(f"binding file is not a mapping of targets: {path}")
    return doc


def _build_binding(target_name: str, entry: dict) -> Binding:
    """Validate one raw entry and apply the documented defaults."""
    entry = entry or {}
    missing = [f for f in _MANDATORY if not entry.get(f)]
    if missing:
        raise BindingError(
            f"target '{target_name}' is missing mandatory field(s): {', '.join(missing)}"
        )

    defaults = []
    ssh_user = entry["ssh_user"]
    service_user = entry.get("service_user") or ssh_user
    if not entry.get("service_user"):
        defaults.append(f"service_user=ssh_user({ssh_user})")
    service_group = entry.get("service_group") or service_user
    if not entry.get("service_group"):
        defaults.append(f"service_group=service_user({service_user})")

    return Binding(
        name=target_name,
        target_type=entry["target_type"],
        host=entry["host"],
        ssh_user=ssh_user,
        service_user=service_user,
        service_group=service_group,
        client_id=entry["client_id"],
        agent_id=entry["agent_id"],
        device_id=entry["device_id"],
        device_name=entry["device_name"],
        uv_bin=entry["uv_bin"],
        defaults_applied=defaults,
    )


def load_binding(target_name: str, path=None) -> Binding:
    path = _resolve_binding_path(path)
    doc = _read_binding_doc(path)
    if target_name not in doc:
        raise BindingError(
            f"unknown target '{target_name}'; known targets: {sorted(doc) or '(none)'}"
        )
    return _build_binding(target_name, doc[target_name])


def list_bindings(path=None) -> dict:
    """Every binding in the file, keyed by ``client_id``.

    Keyed by `client_id` rather than by target name because the callers this
    exists for (BL-050 WO-3-B2: reconciler and CLI) start from a client
    identity observed in the registry and need the deployment that owns it —
    the target name is a local label, and looking one up by scanning would put
    the same loop in every consumer.

    A duplicate `client_id` is a `BindingError`, not a silent last-wins
    overwrite: two deployments claiming one client is a provisioning fault the
    operator must see, and the collapsed mapping would hide exactly the
    deployment that got dropped. The message names both target names.

    Every entry is validated through the same path as `load_binding`, so an
    enumeration cannot yield a `Binding` that a direct load would reject.
    """
    doc = _read_binding_doc(_resolve_binding_path(path))
    bindings: dict[str, Binding] = {}
    owner: dict[str, str] = {}
    for target_name in sorted(doc):
        binding = _build_binding(target_name, doc[target_name])
        previous = owner.get(binding.client_id)
        if previous is not None:
            raise BindingError(
                f"duplicate client_id '{binding.client_id}' in {_resolve_binding_path(path)}: "
                f"claimed by targets '{previous}' and '{target_name}'"
            )
        owner[binding.client_id] = target_name
        bindings[binding.client_id] = binding
    return bindings


def load_target_manifest(target_type: str) -> dict:
    """Read targets/<type>/manifest.yaml (platform/arch/agent/layout/...)."""
    manifest = _DA_ROOT / "targets" / target_type / "manifest.yaml"
    if not manifest.is_file():
        raise BindingError(f"no manifest for target_type '{target_type}': {manifest}")
    return strict_safe_load(manifest.read_text(encoding="utf-8")) or {}
