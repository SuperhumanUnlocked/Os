# ---
# Header_Standard: "V1.4"
# Title: "S5 Tool Schema Contract"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.WorkerBee.ToolSchema"
# FilePath: "Gepetto/EC/workerbee/tool_schema.py"
# Layer: "Execution"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Two-layer tool schema: Layer 1 = canonical worker tool defs PROJECTED from
#   the Tool Catalog (Gepetto/EC/contracts/tool_catalog.py, the single source
#   for both channels); Layer 2 = OpenAI formatter (JSON Schema Draft-07 for
#   vLLM/Ollama). Governance fields (client_id) never exposed to the LLM.
# DocID: "wb-toolschema-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.FileService.HttpAdapter"
# DependsOn:
#   - "Gepetto.EC.Contracts.ToolCatalog"
# ---

"""
Tool Schema Contract

Layer 1 canonical defs projected from the Tool Catalog; Layer 2 OpenAI formatter
(JSON Schema Draft-07, one formatter for vLLM + Ollama).

Rules:
  - Governance fields (client_id, session_id) are NEVER exposed to the LLM;
    the worker loop injects them at execution time.
  - Tool subset filtering is caller-controlled (M2 permissions drive it).
"""

from __future__ import annotations

from typing import Any

from Gepetto.EC.contracts.capability_manifest import write_tool_names
from Gepetto.EC.contracts.tool_catalog import worker_canonical

CANONICAL_TOOLS: dict[str, dict[str, Any]] = worker_canonical()

ALL_TOOL_NAMES: list[str] = sorted(CANONICAL_TOOLS.keys())

# Write/mutating tool names (for write-ops counter, INV-2). Derived from the
# capability manifest's mcp_hint (write | destructive) -- no longer hardcoded.
# The derived set is pinned to the hardcode by an equality guard in
# the worker tests; a divergence there is real drift (a finding), not a bug.
#
# Intersected with THIS channel's tools (BL-084 AP-1). mcp_hint is a property of
# a tool, not of a channel, so write_tool_names() answers for every tool the
# catalog declares -- including MCP-only ones like access_edit_range, which the
# worker has no grant for and can never call. The only consumer is worker_loop's
# per-task write-ops counter, which can only ever count tools in CANONICAL_TOOLS,
# so a name outside it is unreachable surface rather than a budget. Restricting
# here keeps mcp_hint the single source of WHAT is mutating while letting the
# worker channel say WHICH of those it actually exposes.
WRITE_TOOL_NAMES: frozenset[str] = write_tool_names() & frozenset(CANONICAL_TOOLS)


# Canonical facet keywords this projection copies onto the wire, beyond the
# always-present type/description. Draft-07 spells each identically to the
# catalog, so the projection is a copy, not a translation. Conservative rule
# (concept section 3): only facets a catalog schema actually declares are
# listed -- const/pattern/format/nullable/examples are modelled in
# facet_model but deliberately not emitted, which its slots record.
_PROJECTED_FACET_KEYWORDS: tuple[str, ...] = (
    "items",
    "default",
    "enum",
    "minimum",
    "maximum",
    "minLength",
    "maxLength",
    "minItems",
    "maxItems",
)


def format_openai_tools(tool_names: list[str] | None = None) -> list[dict[str, Any]]:
    """Convert canonical tools to OpenAI Function Calling format. tool_names
    filters to a subset (None = all); governance fields are excluded — only
    LLM-visible params appear."""
    source = CANONICAL_TOOLS
    if tool_names is not None:
        source = {k: v for k, v in CANONICAL_TOOLS.items() if k in tool_names}

    result: list[dict[str, Any]] = []
    for name, defn in source.items():
        properties: dict[str, Any] = {}
        for param_name, param_detail in defn["parameters"].items():
            prop: dict[str, Any] = {
                "type": param_detail["type"],
                "description": param_detail["description"],
            }
            # Canonical facets carried through verbatim. COPY ONLY -- no text
            # or value is authored here; the catalog is the single source and
            # every one of these keywords is spelled the same in Draft-07.
            for keyword in _PROJECTED_FACET_KEYWORDS:
                if keyword in param_detail:
                    prop[keyword] = param_detail[keyword]
            properties[param_name] = prop

        result.append({
            "type": "function",
            "function": {
                "name": name,
                "description": defn["description"],
                "parameters": {
                    "type": "object",
                    "properties": properties,
                    "required": defn["required"],
                },
            },
        })
    return result


def get_http_endpoint(tool_name: str) -> tuple[str, str] | tuple[None, None]:
    """HTTP endpoint (path, method) for executing a tool against S1, e.g.
    ("/access_list", "POST"), or (None, None) if the tool is unknown."""
    defn = CANONICAL_TOOLS.get(tool_name)
    if defn is None:
        return None, None
    return defn["http_endpoint"], defn["http_method"]
