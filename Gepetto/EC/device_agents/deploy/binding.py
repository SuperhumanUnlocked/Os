"""
---
Header_Standard: "V1.4"
Title: "Deployment Binding Loader"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.EC.DeviceAgents"
FilePath: "Gepetto/EC/device_agents/deploy/binding.py"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Review"
Status: "Active"
Summary: >
  Loads a machine-local deployment binding (host/ssh/service users + identity
  inputs) from deployment_targets.local.yaml, applies documented defaults, and
  reads the target-type manifest. Structured errors name exactly what is missing.
DocID: "da-binding-001"
Visibility: "Visible"
Calls: []
DependsOn:
  - "pip:pyyaml@6.0"
---
"""

from dataclasses import dataclass, field
from pathlib import Path

import yaml

_DA_ROOT = Path(__file__).resolve().parents[1]
_DEFAULT_BINDING_PATH = _DA_ROOT / "deployment_targets.local.yaml"

# Deploy-time INPUT only. Runtime identity truth is identity.json on the device
# (D-8); device_id is provisioned, NEVER derived from hostname.
_MANDATORY = ("target_type", "host", "ssh_user", "client_id", "agent_id", "device_id", "device_name", "uv_bin")


class BindingError(Exception):
    """Deployment binding is missing, unknown, or incomplete."""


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


def load_binding(target_name: str, path=None) -> Binding:
    path = Path(path) if path else _DEFAULT_BINDING_PATH
    if not path.is_file():
        raise BindingError(f"binding file not found: {path}")
    doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if target_name not in doc:
        raise BindingError(
            f"unknown target '{target_name}'; known targets: {sorted(doc) or '(none)'}"
        )
    entry = doc[target_name] or {}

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


def load_target_manifest(target_type: str) -> dict:
    """Read targets/<type>/manifest.yaml (platform/arch/agent/layout/...)."""
    manifest = _DA_ROOT / "targets" / target_type / "manifest.yaml"
    if not manifest.is_file():
        raise BindingError(f"no manifest for target_type '{target_type}': {manifest}")
    return yaml.safe_load(manifest.read_text(encoding="utf-8")) or {}
