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

Two-layer architecture:
  Layer 1: Canonical tool definitions — projected from the Tool Catalog
           (Gepetto/EC/contracts/tool_catalog.py), the single source of
           model-facing tool text + semantics for both channels.
  Layer 2: OpenAI formatter — converts canonical defs to OpenAI Function Calling
           format (JSON Schema Draft-07). Single formatter for vLLM + Ollama.

Rules:
  - Governance fields (client_id, session_id) are NEVER exposed to the LLM.
    They are injected by the worker loop at execution time.
  - Minimal descriptions — spike proved Qwen3 understands tools from
    name + params alone.
  - Tool subset filtering is caller-controlled (M2 permissions drive it).
"""

from __future__ import annotations

from typing import Any

from Gepetto.EC.contracts.capability_manifest import write_tool_names
from Gepetto.EC.contracts.tool_catalog import worker_canonical


# ============================================================================
# Layer 1: Canonical Tool Definitions (projected from the Tool Catalog)
# ============================================================================
# Single source of model-facing tool text + semantics:
# Gepetto/EC/contracts/tool_catalog.py. The worker channel renders its tools
# from there; the MCP adapter renders the same catalog (AP-B1). Governance
# parameters (client_id) are injected by the worker loop, never seen by the LLM.
# ============================================================================

CANONICAL_TOOLS: dict[str, dict[str, Any]] = worker_canonical()

# All known tool names (for validation)
ALL_TOOL_NAMES: list[str] = sorted(CANONICAL_TOOLS.keys())

# Write/mutating tool names (for write-ops counter, INV-2). Derived from the
# capability manifest's mcp_hint (write | destructive) -- no longer hardcoded.
# The derived set is pinned to the pre-BL-090 hardcode by an equality guard in
# the worker tests; a divergence there is real drift (a finding), not a bug.
WRITE_TOOL_NAMES: frozenset[str] = write_tool_names()


# ============================================================================
# Layer 2: OpenAI Function Calling Formatter
# ============================================================================


def format_openai_tools(tool_names: list[str] | None = None) -> list[dict[str, Any]]:
    """
    Convert canonical tools to OpenAI Function Calling format.

    Args:
        tool_names: If provided, only include these tools (subset filtering).
                    If None, include all canonical tools.

    Returns:
        List of OpenAI tool definitions for the 'tools' API parameter.
        Governance fields are excluded — only LLM-visible params appear.
    """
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
            if "items" in param_detail:
                prop["items"] = param_detail["items"]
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
    """
    Get HTTP endpoint info for executing a tool call against S1.

    Returns:
        (endpoint_path, http_method) e.g. ("/access_list", "POST")
        or (None, None) if tool is unknown.
    """
    defn = CANONICAL_TOOLS.get(tool_name)
    if defn is None:
        return None, None
    return defn["http_endpoint"], defn["http_method"]
