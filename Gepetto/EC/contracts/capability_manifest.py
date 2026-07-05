# ---
# Header_Standard: "V1.4"
# Title: "Tool Capability Manifest"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.Contracts.CapabilityManifest"
# FilePath: "Gepetto/EC/contracts/capability_manifest.py"
# Layer: "Contract"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "1 - Emerging"
# Status: "Active"
# Summary: >
#   Production ToolCapability manifest -- the joined Axis-A capability record,
#   promoted from the former test-only _operation_manifest(). One record per
#   tool: catalog-sourced declaration (name, channels, HTTP binding, param
#   schema, MCP/worker text, mcp_hint) plus the thin `toolset` namespace and
#   leaf-derived action-name strings. Builder validates every record on
#   construction (JSON-Schema Phase-1 profile + non-blank action names +
#   toolset present). stdlib-only leaf: imports ONLY tool_catalog; the M2-side
#   category/params_type agreement stays TEST-asserted (a contracts leaf must
#   not import M2). First live consumer: worker WRITE_TOOL_NAMES via
#   write_tool_names().
# DocID: "bl090-capability-manifest-001"
# Visibility: "Visible"
# Calls: []
# DependsOn:
#   - "Gepetto.EC.Contracts.ToolCatalog"
# ---

"""Tool capability manifest -- one typed record per tool, built from the catalog.

Promotes the BL-069 test-only `_operation_manifest()` join to a production,
stdlib-only leaf. The record carries Axis-A declaration truth (catalog-sourced)
plus the `toolset` namespace and `action` name(s) as STRINGS. The M2-side
classification (ActionCategory / params_type) is NOT imported here -- that would
invert layering (contracts -> M2); cross-layer agreement lives in the tests.

Phase-1 scope (BL-090 AP-1): the record + builder + build-time validation. The
per-transport exposure-kind / bounds_key / poll_binding topology axes arrive in
AP-2; MCP store-driven param registration in AP-3.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from Gepetto.EC.contracts import tool_catalog

# Thin capability-group namespace. One value in Phase 1; projections/grants may
# filter by it. No lifecycle machinery (§3.2).
TOOLSET_FILE_ACCESS = "file_access"

# Phase-1 JSON-Schema profile (§3.2.1): the param subset every live Axis-A
# format can express AND the hand-written Pydantic (Axis B) can validate.
# Composition/reference keywords ($ref, anyOf, ...) are forbidden until the
# git/SQL ToolSet BL defines the richer subset + a static meta-model.
_ALLOWED_SCHEMA_KEYWORDS = frozenset(
    {"type", "description", "properties", "required", "items", "enum", "default"}
)

# Leaf-side tool -> action-name derivation. Rule: strip the "access_" prefix;
# the two exceptions below are the only non-1:1 tools. These action-name STRINGS
# are agreed against M2 action_registry.REGISTRY in the tests (§2.9, §3.4) --
# never by importing M2 here.
_MULTI_ACTION_TOOLS: dict[str, tuple[str, ...]] = {
    "access_edit": ("edit", "edit_dry_run"),
}
# Meta/poll capability: realized as an MCP tool but has no action_registry
# action (its actions tuple is legitimately empty; do not treat empty as an
# error -- "action-names non-empty" means each NAME is non-blank, not that the
# tuple is non-empty).
_META_TOOLS: frozenset[str] = frozenset({"access_poll"})


@dataclass(frozen=True, slots=True)
class ToolCapability:
    """One tool's joined Axis-A capability record.

    Fields are catalog-sourced except `toolset` (the namespace) and `actions`
    (leaf-derived name strings). `http_endpoint`/`http_method` are None for
    MCP-only meta tools (access_poll), which bind HTTP transport differently
    (catalog contract_name/http_bindings) -- tolerated, not required.

    §8c record-versioning trigger: this record is in-process only. If it is ever
    serialized/persisted or read cross-process, add a `schema_version` field.
    """

    name: str
    toolset: str
    channels: tuple[str, ...]
    http_endpoint: str | None
    http_method: str | None
    governance_fields: tuple[str, ...]
    worker_description: str | None
    mcp_docstring: str
    # §8c effect-promotion trigger: `mcp_hint` is a transport-named field used
    # here as the risk classifier (read_only|write|destructive). If an API-line
    # or governance consumer needs a transport-neutral read/write/destructive
    # effect, promote it to `effect` and project `mcp_hint` from that.
    mcp_hint: str
    mcp_brevity_exempt: bool
    parameters: dict[str, Any]
    required: tuple[str, ...]
    actions: tuple[str, ...]


def _actions_for_tool(name: str) -> tuple[str, ...]:
    """Action-name string(s) for a tool. Empty tuple for meta/poll tools."""
    if name in _META_TOOLS:
        return ()
    if name in _MULTI_ACTION_TOOLS:
        return _MULTI_ACTION_TOOLS[name]
    return (name.removeprefix("access_"),)


def _assert_schema_profile(node: Any, ctx: str) -> None:
    """Recursively assert a param schema uses only Phase-1 profile keywords.

    A schema node's KEYS must be a subset of the allowed keywords. Recurse into
    `properties` values and `items` -- but property NAMES (the keys under
    `properties`) are identifiers, not keywords, so they are not checked.
    """
    if not isinstance(node, dict):
        return
    forbidden = set(node) - _ALLOWED_SCHEMA_KEYWORDS
    if forbidden:
        raise ValueError(
            f"{ctx}: forbidden JSON-Schema keyword(s) {sorted(forbidden)} "
            f"outside the Phase-1 profile {sorted(_ALLOWED_SCHEMA_KEYWORDS)}"
        )
    props = node.get("properties")
    if isinstance(props, dict):
        for prop_name, prop_node in props.items():
            _assert_schema_profile(prop_node, f"{ctx}.{prop_name}")
    items = node.get("items")
    if items is not None:
        _assert_schema_profile(items, f"{ctx}.items")


def _validate(cap: ToolCapability) -> None:
    """Build-time record validation. Malformed -> ValueError (fails at import).

    Phase 1: JSON-Schema profile conformance + non-blank action names + toolset
    present. Exposure/bounds validation is deferred to AP-2.
    """
    if not cap.toolset:
        raise ValueError(f"{cap.name}: toolset missing")
    for action in cap.actions:
        if not action or not action.strip():
            raise ValueError(f"{cap.name}: blank action name in {cap.actions!r}")
    for param_name, schema in cap.parameters.items():
        _assert_schema_profile(schema, f"{cap.name}.{param_name}")


def build_manifest() -> dict[str, ToolCapability]:
    """Build and validate the ToolCapability manifest from the tool catalog."""
    manifest: dict[str, ToolCapability] = {}
    for name, spec in tool_catalog._CATALOG.items():
        cap = ToolCapability(
            name=name,
            toolset=TOOLSET_FILE_ACCESS,
            channels=tuple(spec["channels"]),
            http_endpoint=spec["http_endpoint"],
            http_method=spec["http_method"],
            governance_fields=tuple(spec["governance_fields"]),
            worker_description=spec["worker_description"],
            mcp_docstring=spec["mcp_docstring"],
            mcp_hint=spec["mcp_hint"],
            mcp_brevity_exempt=bool(spec.get("mcp_brevity_exempt", False)),
            parameters=spec["parameters"],
            required=tuple(spec["required"]),
            actions=_actions_for_tool(name),
        )
        _validate(cap)
        manifest[name] = cap
    return manifest


MANIFEST: dict[str, ToolCapability] = build_manifest()


def write_tool_names() -> frozenset[str]:
    """Tools whose mcp_hint denotes a mutating effect (write | destructive).

    The single source for the worker's WRITE_TOOL_NAMES -- replaces the former
    hardcoded set (guarded by an equality assertion in the worker tests).
    """
    return frozenset(
        name for name, cap in MANIFEST.items() if cap.mcp_hint in ("write", "destructive")
    )
