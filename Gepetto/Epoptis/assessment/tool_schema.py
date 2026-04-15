# ============================================================================
# Header_Standard: V1.4
# Component: Epoptis.Assessment
# FilePath: Gepetto/Epoptis/assessment/tool_schema.py
# Calls: (none — schema definitions only)
# DependsOn: (none)
# ============================================================================
# Assessment Center — Tool Schema (Two-Layer Architecture)
# ============================================================================
# Ported from D:\Lab\Spike\tool_schema.py (Phase 3 Spike Gate 3.0b)
#
# Layer 1: Canonical tool semantics (what the tool IS + HTTP endpoint)
#           Parameters match the real Pydantic models in
#           EC/file_service/adapters/http_endpoints_fileops.py
# Layer 2: Runtime-specific FC payload formatters (OpenAI)
#
# Tool-Subset Rule: The runner exposes only test-relevant tools,
# not all 5 at once. This reduces noise and prevents the model from
# choosing irrelevant tools.
# ============================================================================

from typing import Dict, List, Optional


# ============================================================================
# Layer 1: Canonical Tool Definitions
# ============================================================================
# Source of truth: Gepetto/EC/file_service/adapters/http_endpoints_fileops.py
# Only assessment-relevant parameters are exposed to the LLM.
# Parameters like client_id are handled by the runner, not the LLM.
# ============================================================================

CANONICAL_TOOLS: Dict[str, dict] = {
    "access_list": {
        "description": "List directory contents for a relative workspace path.",
        "parameters": {
            "path": {
                "type": "string",
                "description": (
                    "Relative workspace path "
                    "(e.g. 'Gepetto/' or 'Gepetto/EC/')"
                ),
            },
        },
        "required": ["path"],
        "http_endpoint": "/access_list",
        "http_method": "POST",
    },
    "access_read_preview": {
        "description": (
            "Read the first N lines of a file for a quick preview. "
            "Default: 80 lines."
        ),
        "parameters": {
            "path": {
                "type": "string",
                "description": "Relative path to the file",
            },
            "lines": {
                "type": "integer",
                "description": (
                    "Number of lines to read (default: 80, max: 500)"
                ),
            },
        },
        "required": ["path"],
        "http_endpoint": "/access_read_preview",
        "http_method": "POST",
    },
    "access_tree": {
        "description": (
            "Recursive directory tree. Returns a structured view of files "
            "and folders. Set max_depth to limit traversal "
            "(default: 3, max: 10)."
        ),
        "parameters": {
            "path": {
                "type": "string",
                "description": "Relative workspace path (default: '.')",
            },
            "max_depth": {
                "type": "integer",
                "description": "Maximum recursion depth (default: 3, max: 10)",
            },
        },
        "required": [],
        "http_endpoint": "/access_tree",
        "http_method": "POST",
    },
    "access_search_content": {
        "description": (
            "Search for text within files (grep-like). Skips binary files. "
            "Returns matching lines with context."
        ),
        "parameters": {
            "query": {
                "type": "string",
                "description": "Text to search for (min 1 char)",
            },
            "path": {
                "type": "string",
                "description": "Directory to search in (default: '.')",
            },
            "file_pattern": {
                "type": "string",
                "description": (
                    "Glob pattern for files to search "
                    "(default: '*', e.g. '*.py')"
                ),
            },
            "max_results": {
                "type": "integer",
                "description": (
                    "Maximum matches to return (default: 20, max: 100)"
                ),
            },
        },
        "required": ["query"],
        "http_endpoint": "/access_search_content",
        "http_method": "POST",
    },
    "access_read_multi": {
        "description": (
            "Read first N lines of multiple files at once. "
            "Efficient for reading several related files in one call."
        ),
        "parameters": {
            "paths": {
                "type": "array",
                "items": {"type": "string"},
                "description": "List of relative file paths (max 50)",
            },
            "lines": {
                "type": "integer",
                "description": (
                    "Lines to read per file (default: 80, max: 500)"
                ),
            },
        },
        "required": ["paths"],
        "http_endpoint": "/access_read_multi",
        "http_method": "POST",
    },
}


# ============================================================================
# Tool Subsets per Assessment
# ============================================================================
# Each assessment exposes only the tools relevant to that test.
# Assessments not listed here don't use tools (INFRA, CHAT, PERF, RES
# categories have their own mechanisms).
#
# FC tests:
#   FC-1: Simplest case — one tool, one call
#   FC-2: Multi-step chain — search → read
#   FC-4: Hallucination resistance — limited tools, must not invent others
#
# PERF-5: Full tool schema — measures TTFT overhead from schema injection
# RES-3:  Full tool schema — context stress with tools loaded
# ============================================================================

ASSESSMENT_TOOL_SUBSETS: Dict[str, List[str]] = {
    "FC-1": ["access_list"],
    "FC-2": ["access_search_content", "access_read_preview"],
    "FC-4": ["access_list", "access_tree"],
    "PERF-5": list(CANONICAL_TOOLS.keys()),  # All 5 tools
    "RES-3": list(CANONICAL_TOOLS.keys()),   # All 5 tools
}


# ============================================================================
# Layer 2: OpenAI Format Converter
# ============================================================================

def format_openai_tools(tool_names: Optional[List[str]] = None) -> list:
    """
    Convert canonical tools to OpenAI Function Calling format.

    Args:
        tool_names: If provided, only include these tools.
                    If None, include all canonical tools.

    Returns:
        List of OpenAI tool definitions ready for the 'tools' parameter.
    """
    source = CANONICAL_TOOLS
    if tool_names is not None:
        source = {k: v for k, v in CANONICAL_TOOLS.items() if k in tool_names}

    openai_tools = []
    for name, defn in source.items():
        properties = {}
        for pname, pdetails in defn["parameters"].items():
            prop = {
                "type": pdetails["type"],
                "description": pdetails["description"],
            }
            if "items" in pdetails:
                prop["items"] = pdetails["items"]
            properties[pname] = prop

        openai_tools.append({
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
    return openai_tools


def get_tools_for_assessment(assessment_id: str) -> list:
    """
    Get OpenAI-formatted tools for a specific assessment.

    Args:
        assessment_id: Assessment identifier (e.g. "FC-1", "PERF-5")

    Returns:
        Formatted tool list for the API call.
        Empty list if the assessment doesn't use tools.
    """
    tool_names = ASSESSMENT_TOOL_SUBSETS.get(assessment_id)
    if tool_names is None:
        return []
    return format_openai_tools(tool_names)


def get_http_endpoint(tool_name: str) -> tuple:
    """
    Get HTTP endpoint info for executing a tool call against Access Service.

    Returns:
        (endpoint_path, http_method) e.g. ("/access_list", "POST")
        (None, None) if tool is unknown.
    """
    defn = CANONICAL_TOOLS.get(tool_name)
    if defn is None:
        return None, None
    return defn["http_endpoint"], defn["http_method"]
