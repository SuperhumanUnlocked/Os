"""
---
Header_Standard: "V1.4"
Title: "Systemd Unit Renderer"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.EC.DeviceAgents"
FilePath: "Gepetto/EC/device_agents/deploy/unit.py"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Review"
Status: "Active"
Summary: >
  Renders the gepetto-device-agent systemd unit from its template. Values come
  from the binding (service user/group) and the target manifest (roots, bind
  host, port). Refuses to emit a unit with any unresolved placeholder.
DocID: "da-unit-001"
Visibility: "Visible"
Calls: []
DependsOn: []
---
"""

from pathlib import Path

SERVICE_NAME = "gepetto-device-agent"  # C-12: fixed service name
_TEMPLATE = Path(__file__).resolve().parent / "templates" / f"{SERVICE_NAME}.service.template"

_PLACEHOLDERS = ("service_user", "service_group", "agent_root", "profiles_root", "bind_host", "port")


def render_unit(values: dict) -> str:
    """Render the unit file. Missing key -> KeyError; any leftover brace (a
    template placeholder we forgot to fill) -> ValueError, never a broken unit."""
    text = _TEMPLATE.read_text(encoding="utf-8")
    rendered = text.format_map({k: values[k] for k in _PLACEHOLDERS})
    if "{" in rendered or "}" in rendered:
        raise ValueError("unit template has unrendered placeholders")
    return rendered
