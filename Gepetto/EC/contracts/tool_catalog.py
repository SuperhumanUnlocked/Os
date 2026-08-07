# ---
# Header_Standard: "V1.4"
# Title: "Tool Catalog"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.Contracts.ToolCatalog"
# FilePath: "Gepetto/EC/contracts/tool_catalog.py"
# Layer: "Contract"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   Single neutral source of model-facing tool semantics + per-channel text.
#   One entry per tool carries channel membership (worker/mcp), the worker
#   schema description + parameters, and the MCP docstring. The two adapters
#   PROJECT from here; the catalog is never sent to a model. Parameter schemas
#   additionally declare machine-readable constraints (numeric/array-length
#   bounds, enum) whose VALUES are imported from the contracts domain module
#   -- never re-typed here (BL-122 AP-3). Imports only that sibling contract
#   leaf; no domain-layer import (BL-026 leaf discipline preserved). The
#   worker tool-schema consumes it now; the MCP adapter consumes it in AP-B1.
# DocID: "bl026-tool-catalog-001"
# Visibility: "Visible"
# Calls: []
# DependsOn:
#   - "Gepetto.EC.Contracts.Domains.FileOps"
# ---

"""Tool catalog -- one semantics, two channel projections.

The worker channel (local LLMs via the S1 HTTP tools) exposes 14 tools; the
MCP channel (cloud AI) exposes 15 -- additionally the internal poll tool.
Channel membership and the channel-native description text both live here so the
two adapters can no longer drift on tool text.

Scope note: path-policy phrasing is still inline in the
descriptions (behaviour-preserving). AP-A2 factors the path policy into a
single phrasing source. The MCP docstrings are consumed by the MCP adapter in
AP-B1; until then they are the staged single source, not yet wired.
"""

from __future__ import annotations

from typing import Any

from Gepetto.EC.contracts.domains import fileops

WORKER = "worker"
MCP = "mcp"


# --- facet payloads: constraint VALUES are imported, never re-typed ---------
#
# Each helper renders one declared constraint into its facet_model dialect
# spelling. The ints below are the SAME objects as the domain declaration, so
# the catalog cannot drift from the value the runtime rejects on. Change a
# limit in contracts/domains/fileops.py; never here.


def _numeric_bounds(name: str) -> dict[str, int]:
    """`numeric_bounds` facet payload for a declared constraint."""
    c = fileops.constraint(name)
    return {"minimum": c.minimum, "maximum": c.maximum}


def _array_length_bounds(name: str) -> dict[str, int]:
    """`array_length_bounds` facet payload for a declared constraint."""
    c = fileops.constraint(name)
    return {"minItems": c.minimum, "maxItems": c.maximum}


def _string_length_bounds(name: str) -> dict[str, int]:
    """`string_length_bounds` facet payload for a declared constraint.

    Emits only the bounds the constraint actually declares -- an open-ended
    constraint (QUERY_LEN has no ceiling) must not fabricate the other side.
    """
    c = fileops.constraint(name)
    payload: dict[str, int] = {}
    if c.minimum is not None:
        payload["minLength"] = c.minimum
    if c.maximum is not None:
        payload["maxLength"] = c.maximum
    return payload


def _enum(name: str) -> dict[str, tuple[str, ...]]:
    """`enum` facet payload for a declared value set."""
    return {"enum": fileops.value_set(name).values}

# One entry per tool. Keys:
#   channels            tuple of WORKER / MCP -- which channels expose the tool
#   http_endpoint       S1 endpoint (None for MCP-only meta tools)
#   http_method         "POST" or None
#   governance_fields   adapter-injected, never shown to the model
#   worker_description  verbose worker-schema description (None if not WORKER)
#   parameters          worker-schema parameter specs (type + description [+ items])
#   required            required parameter names
#   mcp_docstring       MCP-channel description (<=2 sentences / ASCII, except
#                       mcp_brevity_exempt tools)
#   mcp_hint            "read_only" | "write" | "destructive"
#   mcp_brevity_exempt  True for the poll tool whose docstring documents a protocol
_CATALOG: dict[str, dict[str, Any]] = {
    "access_list": {
        "channels": (WORKER, MCP),
        "http_endpoint": "/access_list",
        "http_method": "POST",
        "governance_fields": ["client_id"],
        "worker_description": "List directory contents. Paths relative to workspace root (e.g., 'Gepetto/EC/'). Returns names, types, sizes.",
        "parameters": {
            "path": {"type": "string", "description": "Relative workspace path (e.g. 'Gepetto/' or 'Gepetto/EC/')"},
        },
        "required": ["path"],
        "mcp_docstring": "List directory contents for a relative workspace path.",
        "mcp_hint": "read_only",
    },
    "access_read": {
        "channels": (WORKER, MCP),
        "http_endpoint": "/access_read",
        "http_method": "POST",
        "governance_fields": ["client_id"],
        "worker_description": "Read the complete contents of a file. Output is capped at the client's byte budget. Paths relative to workspace root.",
        "parameters": {
            "path": {"type": "string", "description": "Relative path to the file"},
        },
        "required": ["path"],
        "mcp_docstring": "Read the complete contents of a file. Path is relative.",
        "mcp_hint": "read_only",
    },
    "access_read_preview": {
        "channels": (WORKER, MCP),
        "http_endpoint": "/access_read_preview",
        "http_method": "POST",
        "governance_fields": ["client_id"],
        "worker_description": "Read first N lines of a file (default 80 — enough for header + imports). Paths relative to workspace root.",
        "parameters": {
            "path": {"type": "string", "description": "Relative path to the file"},
            "lines": {"type": "integer", "description": "Number of lines to read (default: 80, max: 500)", "default": 80, **_numeric_bounds("LINES")},
        },
        "required": ["path"],
        "mcp_docstring": "Read the first N lines of a file for a quick preview. Path is relative.",
        "mcp_hint": "read_only",
    },
    "access_read_tail": {
        "channels": (WORKER, MCP),
        "http_endpoint": "/access_read_tail",
        "http_method": "POST",
        "governance_fields": ["client_id"],
        "worker_description": "Read last N lines of a file (default 80). Useful for log tails or file endings.",
        "parameters": {
            "path": {"type": "string", "description": "Relative path to the file"},
            "lines": {"type": "integer", "description": "Number of lines to read (default: 80, max: 500)", "default": 80, **_numeric_bounds("LINES")},
        },
        "required": ["path"],
        "mcp_docstring": "Read the last N lines of a file. Useful for logs and recent entries.",
        "mcp_hint": "read_only",
    },
    "access_read_range": {
        "channels": (WORKER, MCP),
        "http_endpoint": "/access_read_range",
        "http_method": "POST",
        "governance_fields": ["client_id"],
        "worker_description": "Read line range from a file (1-based, inclusive). Use after preview to go deeper without re-reading header.",
        "parameters": {
            "path": {"type": "string", "description": "Relative path to the file"},
            "start": {"type": "integer", "description": "First line to read (1-based)"},
            "end": {"type": "integer", "description": "Last line to read (inclusive)"},
        },
        "required": ["path", "start", "end"],
        "mcp_docstring": "Read a line range from a file. Lines are 1-based and inclusive.",
        "mcp_hint": "read_only",
    },
    "access_tree": {
        "channels": (WORKER, MCP),
        "http_endpoint": "/access_tree",
        "http_method": "POST",
        "governance_fields": ["client_id"],
        "worker_description": "Recursive directory tree. Start here to understand structure before reading files. Default depth: 3. Paths relative to workspace root.",
        "parameters": {
            "path": {"type": "string", "description": "Relative workspace path (default: '.')", "default": "."},
            "max_depth": {"type": "integer", "description": "Maximum recursion depth (default: 3, max: 10)", "default": 3, **_numeric_bounds("MAX_DEPTH")},
        },
        "required": [],
        # MCP-channel-only param: the MCP tool signature exposes
        # exclude_patterns; the worker channel does not. See access_search_content.
        "mcp_extra_params": {
            "exclude_patterns": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Directory names to skip during traversal",
                "default": ["__pycache__", ".git", "node_modules", "venv"],
            },
        },
        "mcp_docstring": "Recursive directory tree. Set max_depth to limit traversal.",
        "mcp_hint": "read_only",
    },
    "access_search_content": {
        "channels": (WORKER, MCP),
        "http_endpoint": "/access_search_content",
        "http_method": "POST",
        "governance_fields": ["client_id"],
        "worker_description": "Search text patterns across files (grep-like). Returns matching lines with context. Use file_pattern to scope (e.g., '*.py'). Paths relative to workspace root.",
        "parameters": {
            "query": {"type": "string", "description": "Text to search for (min 1 char)", **_string_length_bounds("QUERY_LEN")},
            "path": {"type": "string", "description": "Directory to search in (default: '.')", "default": "."},
            "file_pattern": {"type": "string", "description": "Glob pattern for files (default: '*', e.g. '*.py')", "default": "*"},
            "max_results": {"type": "integer", "description": "Maximum matches to return (default: 20, max: 100)", "default": 20, **_numeric_bounds("MAX_RESULTS")},
        },
        "required": ["query"],
        # MCP-channel-only param: the MCP tool signature exposes
        # context_lines; the worker channel does not. Kept out of `parameters`
        # (the worker set) so the worker projection is unchanged; sourced here so
        # the MCP signature can be regenerated byte-identically.
        "mcp_extra_params": {
            "context_lines": {"type": "integer", "description": "Lines of context around each match", "default": 2, **_numeric_bounds("CONTEXT_LINES")},
        },
        "mcp_docstring": "Search for text within files (grep-like). Skips binary files.",
        "mcp_hint": "read_only",
    },
    "access_read_multi": {
        "channels": (WORKER, MCP),
        "http_endpoint": "/access_read_multi",
        "http_method": "POST",
        "governance_fields": ["client_id"],
        "worker_description": "Read first N lines of multiple files in one call. Efficient for comparing related files. Max 50 files. Set full=true to read complete files instead of the first N lines (the whole batch is rejected if its total size is too large).",
        "parameters": {
            "paths": {"type": "array", "items": {"type": "string"}, "description": "List of relative file paths (max 50)", **_array_length_bounds("PATHS_LEN")},
            "lines": {"type": "integer", "description": "Lines to read per file (default: 80, max: 500)", "default": 80, **_numeric_bounds("LINES")},
            "full": {"type": "boolean", "description": "Read complete files instead of the first N lines (default: false)", "default": False},
        },
        "required": ["paths"],
        "mcp_docstring": "Read multiple files at once (first N lines, or complete files when full=true). Returns partial results on per-file errors.",
        "mcp_hint": "read_only",
    },
    "access_find": {
        "channels": (WORKER, MCP),
        "http_endpoint": "/access_find",
        "http_method": "POST",
        "governance_fields": ["client_id"],
        "worker_description": "Find files/directories by name using a glob pattern (e.g. '*.py'). Name match only, not content. Searches recursively under a relative root; returns matching paths. Paths relative to workspace root.",
        "parameters": {
            "path": {"type": "string", "description": "Directory to search under, i.e. the search root (default: '.')", "default": "."},
            "pattern": {"type": "string", "description": "Glob pattern matched against entry names (default: '*', e.g. '*.py')", "default": "*"},
            "type": {"type": "string", "description": "Filter by entry type: 'any', 'file', or 'directory' (default: 'any')", "default": "any", **_enum("FIND_TYPE")},
            "max_results": {"type": "integer", "description": "Maximum matches to return (default: 20, max: 100)", "default": 20, **_numeric_bounds("MAX_RESULTS")},
        },
        "required": [],
        "mcp_docstring": "Find files or directories by glob pattern (name match, not content). Returns matching relative paths.",
        "mcp_hint": "read_only",
    },
    "access_stat": {
        "channels": (WORKER, MCP),
        "http_endpoint": "/access_stat",
        "http_method": "POST",
        "governance_fields": ["client_id"],
        "worker_description": "Get metadata for a path without reading it: existence, type (file/directory/other), size in bytes (null for directories), and last-modified time. Paths relative to workspace root.",
        "parameters": {
            "path": {"type": "string", "description": "Relative path to stat"},
        },
        "required": ["path"],
        "mcp_docstring": "Return metadata (existence, type, size, mtime) for a path without reading it. Path is relative.",
        "mcp_hint": "read_only",
    },
    "access_write": {
        "channels": (WORKER, MCP),
        "http_endpoint": "/access_write",
        "http_method": "POST",
        "governance_fields": ["client_id"],
        "worker_description": "Create or overwrite a file with full content. Paths relative to workspace root.",
        "parameters": {
            "path": {"type": "string", "description": "Relative path for the file to write"},
            "content": {"type": "string", "description": "Full file content to write"},
        },
        "required": ["path", "content"],
        "mcp_docstring": "Overwrite a file completely.",
        "mcp_hint": "destructive",
    },
    "access_append": {
        "channels": (WORKER, MCP),
        "http_endpoint": "/access_append",
        "http_method": "POST",
        "governance_fields": ["client_id"],
        "worker_description": "Append content to an existing file. Paths relative to workspace root.",
        "parameters": {
            "path": {"type": "string", "description": "Relative path of the file to append to"},
            "content": {"type": "string", "description": "Content to append"},
        },
        "required": ["path", "content"],
        "mcp_docstring": "Append content to an existing file.",
        "mcp_hint": "write",
    },
    "access_edit": {
        "channels": (WORKER, MCP),
        "http_endpoint": "/access_edit",
        "http_method": "POST",
        "governance_fields": ["client_id"],
        "worker_description": "Apply search-and-replace edits to a file. Each edit specifies old_text to find and new_text to replace it with. If dry_run is true, returns preview/diff without writing. Paths relative to workspace root.",
        "parameters": {
            "path": {"type": "string", "description": "Relative path to the file"},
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
            "dry_run": {"type": "boolean", "description": "If true, returns preview/diff without writing (default: false)", "default": False},
        },
        "required": ["path", "edits"],
        "mcp_docstring": "Apply search-and-replace edits. Set dry_run=True to preview changes without writing.",
        "mcp_hint": "destructive",
    },
    "access_delete": {
        "channels": (WORKER, MCP),
        "http_endpoint": "/access_delete",
        "http_method": "POST",
        "governance_fields": ["client_id"],
        "worker_description": "Delete a file. Directories not supported. Paths relative to workspace root.",
        "parameters": {
            "path": {"type": "string", "description": "Relative path to the file to delete"},
        },
        "required": ["path"],
        "mcp_docstring": "Delete a file (directories not supported).",
        "mcp_hint": "destructive",
    },
    "access_poll": {
        "channels": (MCP,),
        "http_endpoint": None,
        "http_method": None,
        # access_poll is the single MCP tool for the requester-own-
        # poll capability `pending_poll_own`. It has no 1:1 fileops route, so
        # http_endpoint stays None (the fileops-route parity test depends on
        # that); HTTP realizes the SAME capability via the two Ops GET bindings
        # below. These name the capability + record its HTTP transport as
        # catalog SSoT data the parity manifest consumes — not a route, wire,
        # or exposure change.
        "contract_name": "pending_poll_own",
        "http_bindings": (
            ("GET", "/ops/sessions/self/poll"),
            ("GET", "/ops/pending/{request_id}"),
        ),
        "governance_fields": ["client_id"],
        "worker_description": None,
        "parameters": {
            "request_id": {"type": "string", "description": "request_id of the pending operation to poll"},
        },
        "required": ["request_id"],
        "mcp_docstring": (
            "Poll the status of a pending operation by request_id.\n"
            "\n"
            "Use this when a previous tool call returned status='pending_confirmation'\n"
            "or status='session_required' with a request_id in meta. Returns the\n"
            "current state of the operation.\n"
            "\n"
            "On approved (read-session): meta.repeat_original_call=True signals\n"
            "that you should repeat the original read tool call with the same\n"
            "parameters; the now-active session will deliver the file content.\n"
            "\n"
            "On success (write): the executed operation result is in data.\n"
            "On pending: meta.retry_after_seconds suggests when to poll again.\n"
            "On denied/rejected/expired/error: terminal, do not retry."
        ),
        "mcp_hint": "read_only",
        "mcp_brevity_exempt": True,
    },
}

# Worker-schema entry shape (legacy CANONICAL_TOOLS contract the worker
# tool-schema and its consumers expect).
_WORKER_KEYS = (
    "description",
    "parameters",
    "required",
    "http_endpoint",
    "http_method",
    "governance_fields",
)


def _param_schema(tool: str, param: str) -> dict[str, Any]:
    """The declared schema for one tool parameter, worker set or MCP-only."""
    spec = _CATALOG.get(tool)
    if spec is None:
        raise ValueError(f"unknown tool {tool!r}")
    for bucket in ("parameters", "mcp_extra_params"):
        schema = spec.get(bucket, {}).get(param)
        if schema is not None:
            return schema
    raise ValueError(f"{tool}: unknown parameter {param!r}")


def param_default(tool: str, param: str) -> Any:
    """The declared `default` for one tool parameter. Fail-closed.

    The single read path for runtime code that needs a parameter's default:
    HTTP request models, M2 param dataclasses, file_ops and the MCP handler
    signatures all source from here rather than re-typing the value, so the
    default has exactly one authoritative site (BL-122 AP-5, C=P=R).

    Returns the declared object itself -- callers get the same object the
    projections emit, which is what the alignment tests assert.
    """
    schema = _param_schema(tool, param)
    if "default" not in schema:
        raise ValueError(f"{tool}.{param}: no declared default (it is required)")
    return schema["default"]


def param_constraint(tool: str, param: str, keyword: str) -> Any:
    """One declared constraint value (e.g. `minimum`) for a parameter.

    Fail-closed: asking for a constraint the catalog does not declare raises,
    so a runtime check can never silently fall back to a local literal.
    """
    schema = _param_schema(tool, param)
    if keyword not in schema:
        raise ValueError(f"{tool}.{param}: no declared {keyword!r}")
    return schema[keyword]


def worker_canonical() -> dict[str, dict[str, Any]]:
    """Project the catalog into the worker tool-schema shape: exactly the
    WORKER-channel tools, in the legacy CANONICAL_TOOLS dict shape the worker
    tool-schema (and format_openai_tools / get_http_endpoint) expect."""
    out: dict[str, dict[str, Any]] = {}
    for name, spec in _CATALOG.items():
        if WORKER not in spec["channels"]:
            continue
        out[name] = {
            "description": spec["worker_description"],
            "parameters": spec["parameters"],
            "required": spec["required"],
            "http_endpoint": spec["http_endpoint"],
            "http_method": spec["http_method"],
            "governance_fields": spec["governance_fields"],
        }
    return out


def worker_tool_names() -> list[str]:
    return sorted(n for n, s in _CATALOG.items() if WORKER in s["channels"])


def mcp_tool_names() -> list[str]:
    return sorted(n for n, s in _CATALOG.items() if MCP in s["channels"])


def catalog_tool_names() -> list[str]:
    return sorted(_CATALOG.keys())


def mcp_docstring(name: str) -> str:
    """MCP-channel description for a tool. Consumed by the MCP adapter (AP-B1)."""
    return _CATALOG[name]["mcp_docstring"]


def mcp_hint(name: str) -> str:
    """MCP annotation hint: 'read_only' | 'write' | 'destructive'."""
    return _CATALOG[name]["mcp_hint"]


def is_mcp_brevity_exempt(name: str) -> bool:
    """True for MCP tools whose docstring intentionally documents a protocol."""
    return bool(_CATALOG[name].get("mcp_brevity_exempt", False))


def mcp_extra_params(name: str) -> dict[str, dict[str, Any]]:
    """MCP-channel-only params, appended after `parameters` in the MCP signature.

    Action-only params the MCP tool exposes but the worker channel does not
    (context_lines, exclude_patterns). Empty for every other tool -- kept nailed
    to the two demonstrated cases, not a speculative per-tool structure.
    """
    return _CATALOG[name].get("mcp_extra_params", {})
