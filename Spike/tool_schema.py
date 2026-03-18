# D:\Lab\Spike\tool_schema.py
# ============================================================================
# Spike Gate 3.0b — Tool Schema (Two-Layer Architecture)
# ============================================================================
# Layer 1: Canonical tool semantics (what the tool IS + HTTP endpoint)
#           Parameters match the real Pydantic models in http_endpoints_fileops.py
# Layer 2: Runtime-specific FC payload formatters (OpenAI, Ollama)
#
# Tool-Subset Rule (§3 Step 1): The runner exposes only test-relevant tools,
# not all 5 at once. This reduces noise and prevents the model from choosing
# irrelevant tools.
# ============================================================================

from typing import Dict, List, Optional


# ============================================================================
# Layer 1: Canonical Tool Definitions
# ============================================================================
# Source of truth: Gepetto/EC/file_service/adapters/http_endpoints_fileops.py
# These match the real Pydantic request models (verified against 3.0c code).
# Only spike-relevant parameters are exposed to the LLM. Parameters like
# client_id are handled by the runner, not the LLM.
# ============================================================================

CANONICAL_TOOLS: Dict[str, dict] = {
    "access_list": {
        "description": "List directory contents for a relative workspace path.",
        "parameters": {
            "path": {
                "type": "string",
                "description": "Relative workspace path (e.g. 'Gepetto/' or 'Gepetto/EC/')",
            },
        },
        "required": ["path"],
        "http_endpoint": "/access_list",
        "http_method": "POST",
    },
    "access_read_preview": {
        "description": "Read the first N lines of a file for a quick preview. Default: 80 lines.",
        "parameters": {
            "path": {
                "type": "string",
                "description": "Relative path to the file",
            },
            "lines": {
                "type": "integer",
                "description": "Number of lines to read (default: 80, max: 500)",
            },
        },
        "required": ["path"],
        "http_endpoint": "/access_read_preview",
        "http_method": "POST",
    },
    "access_tree": {
        "description": (
            "Recursive directory tree. Returns a structured view of files and folders. "
            "Set max_depth to limit traversal (default: 3, max: 10)."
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
                "description": "Glob pattern for files to search (default: '*', e.g. '*.py')",
            },
            "max_results": {
                "type": "integer",
                "description": "Maximum matches to return (default: 20, max: 100)",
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
                "description": "Lines to read per file (default: 80, max: 500)",
            },
        },
        "required": ["paths"],
        "http_endpoint": "/access_read_multi",
        "http_method": "POST",
    },
}


# ============================================================================
# Tool Subsets per Test (§3, Step 1)
# ============================================================================
# Each test exposes only the tools relevant to that test.
# This reduces noise and prevents the model from choosing irrelevant tools.
# ============================================================================

TEST_TOOL_SUBSETS: Dict[str, List[str]] = {
    "A": ["access_tree", "access_list"],
    "B": ["access_search_content", "access_read_preview"],
    "C": ["access_tree", "access_list", "access_read_preview"],
    "D": ["access_search_content", "access_list"],
    "E": ["access_tree", "access_read_multi", "access_read_preview"],
}


# ============================================================================
# Layer 2: Runtime-Specific Formatters
# ============================================================================


def format_openai_tools(tool_names: Optional[List[str]] = None) -> list:
    """
    Convert canonical tools to OpenAI Function Calling format.

    Args:
        tool_names: If provided, only include these tools (for test subsets).
                    If None, include all canonical tools.

    Returns:
        List of OpenAI tool definitions ready for the 'tools' parameter.
    """
    tools_to_format = CANONICAL_TOOLS
    if tool_names is not None:
        tools_to_format = {k: v for k, v in CANONICAL_TOOLS.items() if k in tool_names}

    openai_tools = []
    for tool_name, tool_def in tools_to_format.items():
        properties = {}
        for param_name, param_details in tool_def["parameters"].items():
            prop = {
                "type": param_details["type"],
                "description": param_details["description"],
            }
            if "items" in param_details:
                prop["items"] = param_details["items"]
            properties[param_name] = prop

        openai_tools.append({
            "type": "function",
            "function": {
                "name": tool_name,
                "description": tool_def["description"],
                "parameters": {
                    "type": "object",
                    "properties": properties,
                    "required": tool_def["required"],
                },
            },
        })
    return openai_tools


def get_tools_for_test(test_id: str, fmt: str = "openai") -> list:
    """
    Get formatted tools for a specific test.

    Args:
        test_id: Test identifier ("A", "B", "C", "D", "E")
        fmt: Format ("openai" for vLLM/TRT/Ollama)

    Returns:
        Formatted tool list for the API call.
    """
    tool_names = TEST_TOOL_SUBSETS.get(test_id)
    if tool_names is None:
        raise ValueError(f"Unknown test_id: {test_id}. Valid: {list(TEST_TOOL_SUBSETS.keys())}")

    if fmt == "openai":
        return format_openai_tools(tool_names)
    else:
        raise ValueError(f"Unknown format: {fmt}. Valid: ['openai']")


def get_http_endpoint(tool_name: str) -> tuple:
    """
    Get HTTP endpoint info for executing a tool call against Access Service.

    Returns:
        (endpoint_path, http_method) e.g. ("/access_list", "POST")
    """
    tool_def = CANONICAL_TOOLS.get(tool_name)
    if tool_def is None:
        return None, None
    return tool_def["http_endpoint"], tool_def["http_method"]
