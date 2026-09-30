"""Renders the gepetto-device-agent systemd unit from its template and refuses
to emit a unit with any unresolved placeholder.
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
