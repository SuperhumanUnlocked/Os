"""Tool catalog -- one semantics, two channel projections.

The worker channel (local LLMs via the S1 HTTP tools) exposes 16 tools; the
MCP channel (cloud AI) exposes 17 -- additionally the internal poll tool. Two
further entries (cluster ``observer_control``, BL-192 AP-6b) are on neither
channel: they are realized only by S1 operator routes (``operator_route``).
Channel membership and the channel-native description text both live here so the
two adapters can no longer drift on tool text.

Scope note: path-policy phrasing is still inline in the
descriptions (behaviour-preserving). AP-A2 factors the path policy into a
single phrasing source.
"""

from __future__ import annotations

from typing import Any

from os_organism.EC.contracts.domains import fileops

WORKER = "worker"
MCP = "mcp"

# Cluster value every current entry declares. The declared cluster vocabulary
# is owned by capability_manifest (CLUSTER_FILE_ACCESS / declared_clusters()),
# which validates each entry against it at import; the catalog stays a leaf.
_FILE_ACCESS = "file_access"
# The Observer control cluster: operator-route actions only.
_OBSERVER_CONTROL = "observer_control"

# The Observer's scope and mode vocabulary (Epoptis observer control pipe).
# `development` is lane_1 + lane_2; `all` is every configured environment of
# the Observer. The executor's SCOPES must equal this (bound in EC/file_service/tests/test_observer_control_governed.py).
_OBSERVER_SCOPES = ("production", "lane_1", "lane_2", "development", "all")
_OBSERVER_MODES = ("normal", "recovery")
_OBSERVER_CADENCES = ("No", "Daily", "Weekly", "Monthly")


# --- facet payloads: constraint VALUES are imported, never re-typed ---------
#
# Each helper renders one declared constraint into its facet_model dialect
# spelling. The ints below are the SAME objects as the domain declaration, so
# the catalog cannot drift from the value the runtime rejects on. Change a
# limit in contracts/domains/fileops.py; never here.


def _numeric_bounds(name: str) -> dict[str, int]:
    """`numeric_bounds` facet payload for a declared constraint."""
    c = fileops.constraint(name)
    # Only closed constraints reach here (unlike _string_length_bounds).
    assert c.minimum is not None and c.maximum is not None
    return {"minimum": c.minimum, "maximum": c.maximum}


def _array_length_bounds(name: str) -> dict[str, int]:
    """`array_length_bounds` facet payload for a declared constraint."""
    c = fileops.constraint(name)
    # Only closed constraints reach here (unlike _string_length_bounds).
    assert c.minimum is not None and c.maximum is not None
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
#   cluster             the capability cluster the tool belongs to; must be a
#                       declared cluster (capability_manifest.declared_clusters)
#   special             True for a meta tool that realizes no routable action
#                       (access_poll); its manifest actions are empty. Neither
#                       key enters any channel projection.
#   http_endpoint       S1 endpoint (None for MCP-only meta tools)
#   http_method         "POST" or None
#   governance_fields   adapter-injected, never shown to the model
#   worker_description  THE canonical tool text (None if not WORKER). Since
#                       BL-123 AP-4a this is the single authored source for the
#                       tool's semantics; the MCP docstring is a reduction of
#                       it, never a second authoring (D10).
#   parameters          worker-schema parameter specs (type + description [+ items])
#   required            required parameter names
#   mcp_docstring       MCP-channel description. REDUCTION-ONLY projection of
#                       worker_description: every sentence must appear in it
#                       verbatim and in order, so the channels can differ in
#                       length but never in claim (D5/D10). <=2 sentences /
#                       ASCII, except mcp_brevity_exempt tools. Enforced by
#                       tests/test_d10_canonical_text.py.
#   mcp_hint            "read_only" | "write" | "destructive"
#   mcp_brevity_exempt  True for the poll tool whose docstring documents a protocol
#   actions             explicit action names (only entries outside the file
#                       vocabulary declare them: the observer_control pair)
#   operator_route      (method, path) of the S1 operator route that realizes
#                       the entry; such an entry has no channel and no
#                       http_endpoint (capability_manifest validates that)
_CATALOG: dict[str, dict[str, Any]] = {
    "access_list": {
        "channels": (WORKER, MCP),
        "cluster": _FILE_ACCESS,
        "special": False,
        "http_endpoint": "/access_list",
        "http_method": "POST",
        "governance_fields": ["client_id"],
        "worker_description": "List directory contents for a relative path. Returns names, types and sizes.",
        "parameters": {
            "path": {"type": "string", "description": "Relative path to the directory"},
        },
        "required": ["path"],
        "mcp_docstring": "List directory contents for a relative path.",
        "mcp_hint": "read_only",
    },
    "access_read": {
        "channels": (WORKER, MCP),
        "cluster": _FILE_ACCESS,
        "special": False,
        "http_endpoint": "/access_read",
        "http_method": "POST",
        "governance_fields": ["client_id"],
        "worker_description": "Read the complete contents of a file. Output is truncated at the client byte budget (32 MiB default).",
        "parameters": {
            "path": {"type": "string", "description": "Relative path to the file"},
        },
        "required": ["path"],
        "mcp_docstring": "Read the complete contents of a file. Output is truncated at the client byte budget (32 MiB default).",
        "mcp_hint": "read_only",
    },
    "access_read_preview": {
        "channels": (WORKER, MCP),
        "cluster": _FILE_ACCESS,
        "special": False,
        "http_endpoint": "/access_read_preview",
        "http_method": "POST",
        "governance_fields": ["client_id"],
        "worker_description": "Read the first N lines of a file (default 80, enough for header and imports). Prefer it over a whole-file read when only the top matters.",
        "parameters": {
            "path": {"type": "string", "description": "Relative path to the file"},
            "lines": {"type": "integer", "description": "Number of lines to read", "default": 80, **_numeric_bounds("LINES")},
        },
        "required": ["path"],
        "mcp_docstring": "Read the first N lines of a file (default 80, enough for header and imports).",
        "mcp_hint": "read_only",
    },
    "access_read_tail": {
        "channels": (WORKER, MCP),
        "cluster": _FILE_ACCESS,
        "special": False,
        "http_endpoint": "/access_read_tail",
        "http_method": "POST",
        "governance_fields": ["client_id"],
        "worker_description": "Read the last N lines of a file (default 80). Useful for log tails and file endings.",
        "parameters": {
            "path": {"type": "string", "description": "Relative path to the file"},
            "lines": {"type": "integer", "description": "Number of lines to read", "default": 80, **_numeric_bounds("LINES")},
        },
        "required": ["path"],
        "mcp_docstring": "Read the last N lines of a file (default 80).",
        "mcp_hint": "read_only",
    },
    "access_read_range": {
        "channels": (WORKER, MCP),
        "cluster": _FILE_ACCESS,
        "special": False,
        "http_endpoint": "/access_read_range",
        "http_method": "POST",
        "governance_fields": ["client_id"],
        "worker_description": "Read a line range from a file; lines are 1-based and inclusive. Use it to go deeper after a preview instead of re-reading the whole file.",
        "parameters": {
            "path": {"type": "string", "description": "Relative path to the file"},
            "start": {"type": "integer", "description": "First line to read (1-based)"},
            "end": {"type": "integer", "description": "Last line to read (inclusive)"},
        },
        "required": ["path", "start", "end"],
        "mcp_docstring": "Read a line range from a file; lines are 1-based and inclusive.",
        "mcp_hint": "read_only",
    },
    "access_tree": {
        "channels": (WORKER, MCP),
        "cluster": _FILE_ACCESS,
        "special": False,
        "http_endpoint": "/access_tree",
        "http_method": "POST",
        "governance_fields": ["client_id"],
        "worker_description": "Recursive directory tree under a relative path. Use it when the structure is genuinely unknown, not as a first step before every read.",
        "parameters": {
            "path": {"type": "string", "description": "Relative path to the directory", "default": "."},
            "max_depth": {"type": "integer", "description": "Maximum recursion depth", "default": 3, **_numeric_bounds("MAX_DEPTH")},
        },
        "required": [],
        # Not in the Worker schema: the MCP tool signature exposes
        # exclude_patterns and the HTTP request model accepts it; the Worker
        # schema does not (register R4). See access_search_content.
        "mcp_extra_params": {
            "exclude_patterns": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Directory names to skip during traversal",
                "default": list(fileops.DEFAULT_EXCLUDED_DIRS),
            },
        },
        "mcp_docstring": "Recursive directory tree under a relative path.",
        "mcp_hint": "read_only",
    },
    "access_search_content": {
        "channels": (WORKER, MCP),
        "cluster": _FILE_ACCESS,
        "special": False,
        "http_endpoint": "/access_search_content",
        "http_method": "POST",
        "governance_fields": ["client_id"],
        "worker_description": "Search file contents for a text pattern (grep-like); binary files are skipped. Returns matching lines with context; scope it with file_pattern.",
        "parameters": {
            "query": {"type": "string", "description": "Text to search for", **_string_length_bounds("QUERY_LEN")},
            "path": {"type": "string", "description": "Directory to search in", "default": "."},
            "file_pattern": {"type": "string", "description": "Glob pattern for files, matched case-insensitively, e.g. '*.py'", "default": "*"},
            "max_results": {"type": "integer", "description": "Maximum matches to return", "default": 20, **_numeric_bounds("MAX_RESULTS")},
        },
        "required": ["query"],
        # Not in the Worker schema: the MCP tool signature exposes
        # context_lines and the HTTP request model accepts it; the Worker
        # schema does not (register R4). Kept out of `parameters`
        # (the worker set) so the worker projection is unchanged; sourced here so
        # the MCP signature can be regenerated byte-identically.
        "mcp_extra_params": {
            "context_lines": {"type": "integer", "description": "Lines of context around each match", "default": 2, **_numeric_bounds("CONTEXT_LINES")},
        },
        "mcp_docstring": "Search file contents for a text pattern (grep-like); binary files are skipped.",
        "mcp_hint": "read_only",
    },
    "access_read_multi": {
        "channels": (WORKER, MCP),
        "cluster": _FILE_ACCESS,
        "special": False,
        "http_endpoint": "/access_read_multi",
        "http_method": "POST",
        "governance_fields": ["client_id"],
        "worker_description": "Read several files in one call, first N lines each or complete files when full=true. Returns partial results on per-file errors; a full batch over 64 MiB is rejected whole.",
        "parameters": {
            "paths": {"type": "array", "items": {"type": "string"}, "description": "List of relative file paths", **_array_length_bounds("PATHS_LEN")},
            "lines": {"type": "integer", "description": "Lines to read per file", "default": 80, **_numeric_bounds("LINES")},
            "full": {"type": "boolean", "description": "Read complete files instead of the first N lines", "default": False},
        },
        "required": ["paths"],
        "mcp_docstring": "Read several files in one call, first N lines each or complete files when full=true. Returns partial results on per-file errors; a full batch over 64 MiB is rejected whole.",
        "mcp_hint": "read_only",
    },
    "access_find": {
        "channels": (WORKER, MCP),
        "cluster": _FILE_ACCESS,
        "special": False,
        "http_endpoint": "/access_find",
        "http_method": "POST",
        "governance_fields": ["client_id"],
        "worker_description": "Find files or directories by glob pattern on the name, not the content. Returns matching relative paths. Use it when part of a filename is known. Glob pattern matched case-insensitively against entry names; returned paths preserve actual casing.",
        "parameters": {
            "path": {"type": "string", "description": "Directory to search under, i.e. the search root", "default": "."},
            "pattern": {"type": "string", "description": "Glob pattern matched case-insensitively against entry names, e.g. '*.py'; returned paths preserve actual casing", "default": "*"},
            "type": {"type": "string", "description": "Filter by entry type", "default": "any", **_enum("FIND_TYPE")},
            "max_results": {"type": "integer", "description": "Maximum matches to return", "default": 20, **_numeric_bounds("MAX_RESULTS")},
        },
        "required": [],
        "mcp_docstring": "Find files or directories by glob pattern on the name, not the content. Glob pattern matched case-insensitively against entry names; returned paths preserve actual casing.",
        "mcp_hint": "read_only",
    },
    "access_stat": {
        "channels": (WORKER, MCP),
        "cluster": _FILE_ACCESS,
        "special": False,
        "http_endpoint": "/access_stat",
        "http_method": "POST",
        "governance_fields": ["client_id"],
        "worker_description": "Metadata for a path without reading it: existence, type, size and last-modified time. It never returns file content; use a read tool for that. A missing path still returns success with exists:false, so read that field, not the status.",
        "parameters": {
            "path": {"type": "string", "description": "Relative path to stat"},
        },
        "required": ["path"],
        "mcp_docstring": "Metadata for a path without reading it: existence, type, size and last-modified time.",
        "mcp_hint": "read_only",
    },
    "access_write": {
        "channels": (WORKER, MCP),
        "cluster": _FILE_ACCESS,
        "special": False,
        "http_endpoint": "/access_write",
        "http_method": "POST",
        "governance_fields": ["client_id"],
        "worker_description": "Create or overwrite a file with the full content given. The whole file is replaced.",
        "parameters": {
            "path": {"type": "string", "description": "Relative path for the file to write"},
            "content": {"type": "string", "description": "Full file content to write"},
        },
        "required": ["path", "content"],
        "mcp_docstring": "Create or overwrite a file with the full content given.",
        "mcp_hint": "destructive",
    },
    "access_append": {
        "channels": (WORKER, MCP),
        "cluster": _FILE_ACCESS,
        "special": False,
        "http_endpoint": "/access_append",
        "http_method": "POST",
        "governance_fields": ["client_id"],
        "worker_description": "Append content to the end of an existing file.",
        "parameters": {
            "path": {"type": "string", "description": "Relative path of the file to append to"},
            "content": {"type": "string", "description": "Content to append"},
        },
        "required": ["path", "content"],
        "mcp_docstring": "Append content to the end of an existing file.",
        "mcp_hint": "write",
    },
    "access_edit": {
        "channels": (WORKER, MCP),
        "cluster": _FILE_ACCESS,
        "special": False,
        "http_endpoint": "/access_edit",
        "http_method": "POST",
        "governance_fields": ["client_id"],
        "worker_description": "Apply search-and-replace edits to a file; each edit gives old_text to find and new_text to put in its place. old_text must match exactly once, so include enough surrounding lines to make it unique. Set dry_run=true to preview without writing.",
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
            "dry_run": {"type": "boolean", "description": "If true, returns preview/diff without writing", "default": False},
        },
        "required": ["path", "edits"],
        "mcp_docstring": "Apply search-and-replace edits to a file; each edit gives old_text to find and new_text to put in its place. Set dry_run=true to preview without writing.",
        "mcp_hint": "destructive",
    },
    "access_edit_range": {
        # WORKER granted at BL-084 AP-3 (PL R7). AP-1 withheld it because the
        # worker tool grant is MK's and an EC contract edit may not widen a
        # governed surface on its own. Since BL-165 AP-4 MK's half is the
        # client's `file_access` write grant (the Worker's tools are its grant
        # projection), not a policy-file allowlist.
        "channels": (WORKER, MCP),
        "cluster": _FILE_ACCESS,
        "special": False,
        "http_endpoint": "/access_edit_range",
        "http_method": "POST",
        "governance_fields": ["client_id"],
        # Identical to the MCP docstring, which is the degenerate case of the
        # D10 reduction rule rather than an exception to it: AP-1 condensed
        # this text to the two facts a caller cannot work without, and there is
        # nothing left to drop for the shorter channel. Re-authoring a longer
        # worker variant would spend tools_block bytes on prose that says the
        # same thing.
        "worker_description": "Replace lines start..end of a file with new text, by line number not by matching text like access_edit. Needs base_sha256 from your last read.",
        # Condensed under the PL per-tool allowance ruling (BL-084 WO-1-C).
        # Every cut is a cut to WORDING, never to guidance: this text carries
        # strictly MORE than the pre-condensation one (which stated neither the
        # replace-only limit nor two of the three refusal tokens) in 159 fewer
        # bytes. "Relative path to the file" became "File to edit" because path
        # FORM is taught once in the system prompt and repeating it per tool is
        # the exact cost TestRootAgnostic exists to stop -- so that one is a
        # policy alignment, not a shortened sentence.
        "parameters": {
            "path": {"type": "string", "description": "File to edit"},
            "start": {"type": "integer", "description": "First line replaced, 1-based"},
            "end": {"type": "integer", "description": "Last line replaced, inclusive"},
            "replacement": {
                "type": "string",
                # Carries both limits: what an empty value does, and that the
                # verb cannot grow the file (access_append is that tool).
                "description": "Replaces those lines; empty deletes. No insert/append",
            },
            "base_sha256": {
                "type": "string",
                # Precondition + all three refusal tokens. Naming the tokens is
                # what lets a model map a refusal it receives back to the
                # argument it must change, so they are the last bytes to cut.
                "description": (
                    "file_sha256 from your last read. "
                    "Refusals: stale_base, invalid_range, mixed_newlines"
                ),
                **_string_length_bounds("BASE_SHA256_LEN"),
            },
            "dry_run": {"type": "boolean", "description": "Preview, no write", "default": False},
        },
        "required": ["path", "start", "end", "replacement", "base_sha256"],
        # Two sentences (D10 brevity): what it does and how it differs from
        # access_edit, then the precondition. The access_edit contrast is the
        # one thing no parameter description can carry.
        "mcp_docstring": "Replace lines start..end of a file with new text, by line number not by matching text like access_edit. Needs base_sha256 from your last read.",
        "mcp_hint": "destructive",
    },
    "access_move": {
        # All three channels from the start (BL-084 AP-3, PL R7). AP-3 WO-3-A
        # staged this entry outside `_CATALOG` because membership there IS
        # exposure -- `register_tools` registered every capability the manifest
        # yielded -- and the PendingStore migration that carries the second
        # endpoint had not landed. It has (006_pending_move.sql), and the
        # registration seam now honours the channel declaration, so the entry
        # lives where every other tool's does.
        "channels": (WORKER, MCP),
        "cluster": _FILE_ACCESS,
        "special": False,
        "http_endpoint": "/access_move",
        "http_method": "POST",
        "governance_fields": ["client_id"],
        # Same text on both channels: two sentences is already the MCP limit,
        # and the second one is the only thing a caller can get wrong.
        "worker_description": "Move or rename a file in one step, given its source and destination path. Set overwrite=true to replace an existing destination; without it an occupied destination is refused.",
        "parameters": {
            "source_path": {"type": "string", "description": "File to move or rename"},
            "destination_path": {
                "type": "string",
                # Names the one precondition a caller can get wrong and fix,
                # and the one genuinely surprising behaviour.
                "description": "Where it goes; the parent directory must exist. A case-only change renames in place",
            },
            "overwrite": {
                "type": "boolean",
                "description": "Replace an existing destination; else destination_exists",
                "default": False,
            },
            "dry_run": {"type": "boolean", "description": "Check only, no move", "default": False},
        },
        "required": ["source_path", "destination_path"],
        "mcp_docstring": (
            "Move or rename a file in one step, given its source and destination path. "
            "Set overwrite=true to replace an existing destination; without it an "
            "occupied destination is refused."
        ),
        "mcp_hint": "destructive",
    },
    "access_delete": {
        "channels": (WORKER, MCP),
        "cluster": _FILE_ACCESS,
        "special": False,
        "http_endpoint": "/access_delete",
        "http_method": "POST",
        "governance_fields": ["client_id"],
        "worker_description": "Delete a file. Directories are not supported.",
        "parameters": {
            "path": {"type": "string", "description": "Relative path to the file to delete"},
        },
        "required": ["path"],
        "mcp_docstring": "Delete a file. Directories are not supported.",
        "mcp_hint": "destructive",
    },
    "access_poll": {
        "channels": (MCP,),
        "cluster": _FILE_ACCESS,
        "special": True,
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
    # --- observer_control: operator routes only ----------------
    # Neither the worker nor the MCP channel carries these entries, and they
    # have no fileops route: the S1 operator routes below are their only
    # realization, behind the operator check and the capability gate. Their
    # parameters carry no description: no model ever reads them (the comms
    # harness's catalog sweep counts only model-facing text); the S1 DTO and
    # fact sheet document the fields.
    "observer_request_scan": {
        "channels": (),
        "cluster": _OBSERVER_CONTROL,
        "special": False,
        "actions": ("request_scan",),
        "http_endpoint": None,
        "http_method": None,
        "operator_route": ("POST", "/ops/observer/request-scan"),
        "governance_fields": ["client_id"],
        "worker_description": None,
        "parameters": {
            "scope": {
                "type": "string",
                "enum": _OBSERVER_SCOPES,
            },
            "mode": {
                "type": "string",
                "enum": _OBSERVER_MODES,
            },
            # BL-194: "", "dependency" or "database"; the Observer judges it.
            "guard": {
                "type": "string",
                "default": "",
            },
        },
        "required": ["scope", "mode"],
        "mcp_docstring": "Request one Observer scan of a scope through the operator route.",
        "mcp_hint": "write",
    },
    "observer_configure_schedule": {
        "channels": (),
        "cluster": _OBSERVER_CONTROL,
        "special": False,
        "actions": ("configure_schedule",),
        "http_endpoint": None,
        "http_method": None,
        "operator_route": ("POST", "/ops/observer/configure-schedule"),
        "governance_fields": ["client_id"],
        "worker_description": None,
        "parameters": {
            "scope": {
                "type": "string",
                "enum": _OBSERVER_SCOPES,
            },
            "cadence": {
                "type": "string",
                "enum": _OBSERVER_CADENCES,
            },
            "guard": {
                "type": "string",
                "default": "",
            },
        },
        "required": ["scope", "cadence"],
        "mcp_docstring": "Set the Observer schedule of a scope through the operator route.",
        "mcp_hint": "write",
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


def worker_canonical(
    catalog: dict[str, dict[str, Any]] | None = None,
) -> dict[str, dict[str, Any]]:
    """Project the catalog into the worker tool-schema shape: exactly the
    WORKER-channel tools, in the legacy CANONICAL_TOOLS dict shape the worker
    tool-schema (and format_openai_tools / get_http_endpoint) expect.
    ``catalog`` defaults to this catalog; a test copy is passed explicitly."""
    out: dict[str, dict[str, Any]] = {}
    for name, spec in (_CATALOG if catalog is None else catalog).items():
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
