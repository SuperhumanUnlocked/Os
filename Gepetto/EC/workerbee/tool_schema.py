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
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: >
#   Two-layer tool schema: Layer 1 = canonical semantics (what the tool IS),
#   Layer 2 = OpenAI formatter (JSON Schema Draft-07 for vLLM/Ollama).
#   S1 remains semantic authority; S5 holds normalized copy.
#   Governance fields (client_id, session_id) never exposed to LLM.
# DocID: "wb-toolschema-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.FileService.HttpAdapter"
# DependsOn: []
# ---

"""
Tool Schema Contract (WP 3.1 §3.2)

Two-layer architecture:
  Layer 1: Canonical tool definitions — what each tool does, its parameters,
           HTTP endpoint, and which parameters are governance-only.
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


# ============================================================================
# Layer 1: Canonical Tool Definitions
# ============================================================================
# Source of truth: Gepetto/EC/file_service/adapters/http_endpoints_fileops.py
# Only LLM-visible parameters are listed here. Governance parameters
# (client_id) are injected by the worker loop, never seen by the LLM.
# ============================================================================

CANONICAL_TOOLS: dict[str, dict[str, Any]] = {
    "access_list": {
        "description": "List directory contents. Paths relative to workspace root (e.g., 'Gepetto/EC/'). Returns names, types, sizes.",
        "parameters": {
            "path": {
                "type": "string",
                "description": "Relative workspace path (e.g. 'Gepetto/' or 'Gepetto/EC/')",
            },
        },
        "required": ["path"],
        "http_endpoint": "/access_list",
        "http_method": "POST",
        "governance_fields": ["client_id"],
    },
    "access_read_preview": {
        "description": "Read first N lines of a file (default 80 — enough for header + imports). Paths relative to workspace root.",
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
        "governance_fields": ["client_id"],
    },
    "access_read_tail": {
        "description": "Read last N lines of a file (default 50). Useful for log tails or file endings.",
        "parameters": {
            "path": {
                "type": "string",
                "description": "Relative path to the file",
            },
            "lines": {
                "type": "integer",
                "description": "Number of lines to read (default: 50, max: 500)",
            },
        },
        "required": ["path"],
        "http_endpoint": "/access_read_tail",
        "http_method": "POST",
        "governance_fields": ["client_id"],
    },
    "access_read_range": {
        "description": "Read line range from a file (1-based, inclusive). Use after preview to go deeper without re-reading header.",
        "parameters": {
            "path": {
                "type": "string",
                "description": "Relative path to the file",
            },
            "start_line": {
                "type": "integer",
                "description": "First line to read (1-based)",
            },
            "end_line": {
                "type": "integer",
                "description": "Last line to read (inclusive)",
            },
        },
        "required": ["path", "start_line", "end_line"],
        "http_endpoint": "/access_read_range",
        "http_method": "POST",
        "governance_fields": ["client_id"],
    },
    "access_tree": {
        "description": (
            "Recursive directory tree. Start here to understand structure before reading files. "
            "Default depth: 3. Paths relative to workspace root."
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
        "governance_fields": ["client_id"],
    },
    "access_search_content": {
        "description": (
            "Search text patterns across files (grep-like). Returns matching lines with context. "
            "Use file_pattern to scope (e.g., '*.py'). Paths relative to workspace root."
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
                "description": "Glob pattern for files (default: '*', e.g. '*.py')",
            },
            "max_results": {
                "type": "integer",
                "description": "Maximum matches to return (default: 20, max: 100)",
            },
        },
        "required": ["query"],
        "http_endpoint": "/access_search_content",
        "http_method": "POST",
        "governance_fields": ["client_id"],
    },
    "access_read_multi": {
        "description": (
            "Read first N lines of multiple files in one call. "
            "Efficient for comparing related files. Max 50 files."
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
        "governance_fields": ["client_id"],
    },
    "access_write": {
        "description": "Create or overwrite a file with full content. Paths relative to workspace root.",
        "parameters": {
            "path": {
                "type": "string",
                "description": "Relative path for the file to write",
            },
            "content": {
                "type": "string",
                "description": "Full file content to write",
            },
        },
        "required": ["path", "content"],
        "http_endpoint": "/access_write",
        "http_method": "POST",
        "governance_fields": ["client_id"],
    },
    "access_append": {
        "description": "Append content to an existing file. Paths relative to workspace root.",
        "parameters": {
            "path": {
                "type": "string",
                "description": "Relative path of the file to append to",
            },
            "content": {
                "type": "string",
                "description": "Content to append",
            },
        },
        "required": ["path", "content"],
        "http_endpoint": "/access_append",
        "http_method": "POST",
        "governance_fields": ["client_id"],
    },
    "access_edit": {
        "description": (
            "Apply search-and-replace edits to a file. Each edit specifies old_text to find "
            "and new_text to replace it with. If dry_run is true, returns preview/diff without "
            "writing. Paths relative to workspace root."
        ),
        "parameters": {
            "path": {
                "type": "string",
                "description": "Relative path to the file",
            },
            "edits": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "old_text": {"type": "string"},
                        "new_text": {"type": "string"},
                    },
                    "required": ["old_text", "new_text"],
                },
                "description": "List of edits, each with old_text and new_text",
            },
            "dry_run": {
                "type": "boolean",
                "description": "If true, returns preview/diff without writing (default: false)",
            },
        },
        "required": ["path", "edits"],
        "http_endpoint": "/access_edit",
        "http_method": "POST",
        "governance_fields": ["client_id"],
    },
    "access_delete": {
        "description": "Delete a file. Directories not supported. Paths relative to workspace root.",
        "parameters": {
            "path": {
                "type": "string",
                "description": "Relative path to the file to delete",
            },
        },
        "required": ["path"],
        "http_endpoint": "/access_delete",
        "http_method": "POST",
        "governance_fields": ["client_id"],
    },
}

# All known tool names (for validation)
ALL_TOOL_NAMES: list[str] = sorted(CANONICAL_TOOLS.keys())

# Write/mutating tool names (for write-ops counter, INV-2)
WRITE_TOOL_NAMES: frozenset[str] = frozenset(
    {"access_write", "access_append", "access_edit", "access_delete"}
)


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
