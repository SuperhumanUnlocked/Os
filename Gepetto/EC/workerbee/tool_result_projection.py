# ---
# Header_Standard: "V1.4"
# Title: "S5 Tool-Result Projection"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.WorkerBee.ToolResult"
# FilePath: "Gepetto/EC/workerbee/tool_result_projection.py"
# Layer: "Execution"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Beta"
# Status: "Active"
# Summary: >
#   Pure projection layer between an S1 tool response and the two shapes the
#   worker needs: the full result dict (envelope -> dict, telemetry kept for the
#   log) and the lean LLM-facing content (governance wrapper stripped, error
#   message compacted, structured retryable hint). Also builds the success
#   envelope from an S1 200 body through one tool-name projection registry:
#   the producer's reduction events are consumed (never forwarded), guidance
#   is derived from the whole event chain within the Tool Catalog bounds, and
#   the budget counts tool data only. Pure: no HTTP, no sleeping, no
#   loop-module import.
# DocID: "wb-toolresult-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.WorkerBee.ResultEnvelope"
#   - "Gepetto.EC.WorkerBee.ToolDecode"
#   - "Gepetto.EC.Contracts.GovernanceDiagnostics"
#   - "Gepetto.EC.Contracts.Domains.FileOps"
# DependsOn: []
# ---

"""
Tool-Result Projection

Pure functions that turn an S1 tool response into the worker's result dict and
its lean LLM-facing projection. Two boundaries live here:

  - Full result dict: every telemetry/governance field kept for the log
    (envelope_to_result); the body-less error funnel (typed_error_result) types
    a code-side failure via the decode SSOT.
  - LLM projection: only decision-relevant fields reach the model
    (llm_tool_content) -- the S1 governance wrapper is stripped
    (strip_governance_fields), the error message compacted
    (lean_error_message), and a structured retryable hint attached.

success_envelope_from_200 parses the S1 200 body BEFORE any cut and dispatches
on one registry (tool name -> entry): single-file reads project their content as
model data with line metadata lifted to envelope fields; collections hand over
their body without `reduction` and without the governance wrapper. Guidance is
built from the reduction events (the producer's, then the Worker's own), never
from legacy completeness fields.

Pure: no HTTP, no sleeping, no import of the loop module -- so it cannot
re-acquire a cycle with the loop that consumes it.
"""

from __future__ import annotations

import copy
import dataclasses
import json
from typing import Any, Callable

from Gepetto.EC.contracts.domains import fileops
from Gepetto.EC.contracts.governance_diagnostics import GovernanceWrapper

from .result_envelope import (
    ProcessingStage,
    ToolErrorType,
    make_error_envelope,
    make_success_envelope,
)
from .tool_decode import decoded_from_class


def envelope_to_result(envelope) -> dict[str, Any]:
    d: dict[str, Any] = {"status": envelope.status, "trace_ref": envelope.trace_ref}
    if envelope.status == "success":
        d["data"] = envelope.data
        d["processing_stage"] = envelope.processing_stage
        d["original_chars"] = envelope.original_chars
        d["delivered_chars"] = envelope.delivered_chars
        if envelope.lines_returned is not None:
            d["lines_returned"] = envelope.lines_returned
            d["total_lines"] = envelope.total_lines
            d["line_truncated"] = envelope.line_truncated
            d["continuation_hint"] = envelope.continuation_hint
            d["content_char_truncated"] = envelope.content_char_truncated
            # Same single-read gate as the line metadata: None on a read whose
            # S1 body carried no sha, so the key is absent rather than null.
            if envelope.file_sha256 is not None:
                d["file_sha256"] = envelope.file_sha256
        elif envelope.continuation_hint is not None:
            # BL-128: a collection's guidance rides the same key. Before this
            # branch the hint was built and then dropped right here -- it
            # existed on the envelope and never reached the model.
            d["continuation_hint"] = envelope.continuation_hint
    if envelope.error_type:
        d["error_type"] = envelope.error_type
    if envelope.message:
        d["message"] = envelope.message
    if envelope.outcome:
        d["outcome"] = envelope.outcome
    if envelope.failure_class:
        d["failure_class"] = envelope.failure_class
    if envelope.terminal_scope:
        d["terminal_scope"] = envelope.terminal_scope
    if envelope.remediation:
        d["remediation"] = envelope.remediation
    return d


def typed_error_result(
    trace_ref: str,
    error_type: str,
    message: str,
    failure_class: str,
) -> dict[str, Any]:
    """Body-less error result: name the failure_class, let decoded_from_class
    supply outcome/terminal_scope/remediation from the SSOT, then serialize.
    The single funnel for every worker-side error with no S1 wire body to
    decode (local timeouts, unknown tool, poll-state anomalies). Keeps the
    typed contract uniform across wire and code-side failures."""
    decoded = decoded_from_class(failure_class)
    return envelope_to_result(make_error_envelope(
        trace_ref=trace_ref,
        error_type=error_type,
        message=message,
        failure_class=decoded.failure_class,
        outcome=decoded.outcome,
        terminal_scope=decoded.terminal_scope,
        remediation=decoded.remediation,
    ))


# Governance diagnostics injected by S1 onto every response. They
# serve operators/adapters and must not enter the LLM context — the worker
# strips this known wrapper, the inverse of the S1 injection. The field set is
# the typed GovernanceWrapper SSoT: the worker depends on the
# contract leaf's field list, not the access_service. Adding a field is a
# deliberate edit to the DTO; the leaf guard test pins membership.
_GOVERNANCE_DIAGNOSTIC_FIELDS = GovernanceWrapper.field_names()


def strip_governance_fields(data: str | None) -> str | None:
    """Remove the S1 governance wrapper from a tool result body. The tool-
    specific payload (read/list/search/tree) is left untouched. Returns the
    input unchanged if it is not a JSON object."""
    if not data:
        return data
    try:
        body = json.loads(data)
    except (json.JSONDecodeError, ValueError):
        return data
    if not isinstance(body, dict) or not any(k in body for k in _GOVERNANCE_DIAGNOSTIC_FIELDS):
        return data
    cleaned = {k: v for k, v in body.items() if k not in _GOVERNANCE_DIAGNOSTIC_FIELDS}
    return json.dumps(cleaned, ensure_ascii=False)


def lean_error_message(message: str | None) -> str | None:
    """Compact an error message for the model: if it carries a raw S1 response
    body, drop the governance wrapper and keep the reason, so the model is not
    fed diagnostics it then confabulates over. The full message stays in the
    log. Messages without an embedded JSON body pass through unchanged."""
    if not message:
        return message
    start = message.find("{")
    if start == -1:
        return message
    prefix, blob = message[:start], message[start:]
    try:
        body = json.loads(blob)
    except (json.JSONDecodeError, ValueError):
        return message
    if not isinstance(body, dict):
        return message
    reason = body.get("reason")
    if reason:
        return f"{prefix}{reason}".rstrip()
    cleaned = {k: v for k, v in body.items() if k not in _GOVERNANCE_DIAGNOSTIC_FIELDS}
    return f"{prefix}{json.dumps(cleaned, ensure_ascii=False)}"


# --- One projection registry (BL-128 AP-3, D3) -------------------------------
#
# tool name -> how the Worker projects that tool's success body. Membership IS
# the key set: there is no second tool list, and a tool outside it has its body
# passed through (governance wrapper stripped) with no guidance.
#
# Each entry reads the REDUCTION EVENTS the producer recorded at its cut site
# (fileops.ReductionEvent, D1/D5) plus the Worker's own event when it cut (D6),
# never the legacy completeness fields. Guidance (D4) is built from the whole
# chain, the tool's domain counts, the Tool Catalog bounds in `fileops` and
# what is actually visible -- and advises only parameters the tool exposes, in
# range. Generated prose is output only; nothing parses it.

# Catalog bounds the guidance may advise within.
_MAX_RESULTS_CEILING = fileops.MAX_RESULTS[1]
_MAX_DEPTH_FLOOR, _MAX_DEPTH_CEILING = fileops.MAX_DEPTH

# The entry type a directory node carries (same derivation as the producer).
_TYPE_DIRECTORY = fileops.FIND_TYPE.values[2]

_READ = "read"              # body = content + line metadata; content is the data
_COLLECTION = "collection"  # body = JSON object; its top-level lists are the data


@dataclasses.dataclass(frozen=True)
class _Chain:
    """Everything guidance may consult for one result."""

    tool: str
    events: tuple[fileops.ReductionEvent, ...]   # tool events, then the Worker's
    payload: dict[str, Any]                      # domain facts of the body
    visible: int | None = None                   # payload items shown after a Worker cut
    # Batch tools: each entry's own chain, keyed by the entry's path, in order.
    per_path: tuple[tuple[str, tuple[fileops.ReductionEvent, ...]], ...] = ()
    # Reads after a Worker cut: the file line the returned content starts at
    # and the last line whose text is fully visible -- both exact, else None.
    first_line: int | None = None
    last_line: int | None = None
    # Collections after a Worker cut: top-level directories dropped whole (in
    # tool order), and batch entries whose results were dropped.
    dropped: tuple[str, ...] = ()
    hidden_paths: frozenset[str] = frozenset()

    def first(self, reason: str) -> fileops.ReductionEvent | None:
        return next((e for e in self.events if e.reason == reason), None)

    @property
    def worker_cut(self) -> fileops.ReductionEvent | None:
        return next(
            (e for e in self.events if e.stage == fileops.STAGE_WORKER), None,
        )


@dataclasses.dataclass(frozen=True)
class _Entry:
    kind: str
    guide: Callable[[_Chain], list[str]]
    # Collections: the domain count of returned items and the payload lists
    # that carry them, so a Worker cut can be stated against what is visible.
    count_field: str | None = None
    noun: str = "items"
    lists: tuple[str, ...] = ()
    # Batch tools: the list whose entries each carry their own `reduction`.
    batch_key: str | None = None
    # Nested collections: the list whose nodes carry `children`, counted
    # recursively so a Worker cut is stated against every visible node.
    nested: str | None = None


def _int(payload: dict[str, Any], key: str) -> int | None:
    value = payload.get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


# -- single-file reads ------------------------------------------------------

def _read_guide(c: _Chain) -> list[str]:
    if not c.events:
        return []
    if c.worker_cut is not None:
        return _read_guide_worker_cut(c)
    facts: list[str] = []
    for e in c.events:
        if e.reason == fileops.REASON_LINE_WINDOW:
            if c.tool == "access_read_preview":
                facts.append(f"Showing the first {e.delivered} of {e.available} lines.")
            elif c.tool == "access_read_tail":
                facts.append(f"Showing the last {e.delivered} of {e.available} lines.")
            else:
                facts.append(
                    f"The line limit returned {e.delivered} of the "
                    f"{e.available} existing lines in the requested range."
                )
        elif e.reason == fileops.REASON_BYTE_LIMIT:
            facts.append(
                f"Content was cut at the byte limit ({e.delivered} of "
                f"{e.available} bytes kept)."
            )
    # Strategy from the WHOLE chain. A byte cut ends the visible text
    # mid-window, so a line offset derived from the line window would point
    # past what the model saw -- no offset is given then.
    lines = c.first(fileops.REASON_LINE_WINDOW)
    content_cut = c.first(fileops.REASON_BYTE_LIMIT)
    if c.tool == "access_read":
        # Whole-file read: it takes no range, so point at the bounded tools.
        facts.append(
            "Use access_read_range or access_read_preview to read a bounded "
            "section."
        )
    elif (
        content_cut or lines is None
        # An offset is derived only from measurements the event actually
        # carries; an event without them yields no line number.
        or lines.delivered is None or lines.available is None
    ):
        facts.append("Read a smaller line range with access_read_range to see the rest.")
    elif c.tool == "access_read_preview":
        facts.append(f"Continue with access_read_range from line {lines.delivered + 1}.")
    elif c.tool == "access_read_tail":
        facts.append(
            f"Lines 1-{lines.available - lines.delivered} precede them; read "
            "them with access_read_range."
        )
    else:
        facts.append("Request the remaining lines with another access_read_range call.")
    return facts


def _read_guide_worker_cut(c: _Chain) -> list[str]:
    """A Worker cut after (or without) the tool's own reduction (D6): what the
    tool RETURNED and what is VISIBLE stand in one sentence, so the returned
    line count can never read as what the model sees. The continuation starts
    at the visible end -- the last fully visible line, stated only when exact."""
    w = c.worker_cut
    assert w is not None
    clauses: list[str] = []
    lines = c.first(fileops.REASON_LINE_WINDOW)
    if lines is not None and lines.delivered is not None and lines.available is not None:
        if c.tool == "access_read_preview":
            clauses.append(f"Returned the first {lines.delivered} of {lines.available} lines")
        elif c.tool == "access_read_tail":
            clauses.append(f"Returned the last {lines.delivered} of {lines.available} lines")
        else:
            clauses.append(
                f"The line limit returned {lines.delivered} of the "
                f"{lines.available} existing lines in the requested range"
            )
    else:
        returned = _int(c.payload, "lines_returned")
        total = _int(c.payload, "total_lines")
        if returned is not None and total is not None:
            clauses.append(f"Returned {returned} of {total} lines")
    byte_cut = c.first(fileops.REASON_BYTE_LIMIT)
    if byte_cut is not None:
        clauses.append(
            f"content was cut at the byte limit ({byte_cut.delivered} of "
            f"{byte_cut.available} bytes kept)"
        )
    visible = f"only {w.delivered} of {w.available} chars are shown"
    if c.last_line is not None:
        visible += f" (through line {c.last_line})"
    clauses.append(visible)
    sentence = "; ".join(clauses)
    facts = [sentence[0].upper() + sentence[1:] + "."]

    total_lines = _int(c.payload, "total_lines")
    if c.last_line is None:
        if c.tool == "access_read":
            facts.append(
                "Use access_read_range or access_read_preview to read a bounded "
                "section."
            )
        else:
            facts.append("Read a smaller line range with access_read_range to see the rest.")
    elif c.tool == "access_read_tail" and total_lines is not None and c.first_line is not None:
        rest = f"Read lines {c.last_line + 1}-{total_lines} with access_read_range"
        if c.first_line > 1:
            rest += f"; lines 1-{c.first_line - 1} precede them"
        facts.append(rest + ".")
    else:
        facts.append(f"Continue with access_read_range from line {c.last_line + 1}.")
    return facts


def _read_first_line(tool: str, payload: dict[str, Any]) -> int | None:
    """The file line the returned content starts at, where the body proves it.
    A byte cut trims only the end, so the start survives it. access_read_range
    does not echo its `start`, so its first line is not derivable here."""
    if tool in ("access_read", "access_read_preview"):
        return 1
    if tool == "access_read_tail":
        returned = _int(payload, "lines_returned")
        total = _int(payload, "total_lines")
        if returned is not None and total is not None and 0 < returned <= total:
            return total - returned + 1
    return None


def _last_visible_line(first_line: int | None, content: str, shown: str) -> int | None:
    """Last file line whose text is FULLY visible in `shown` (a strict prefix
    of `content`), or None when not exact. S1 content is universal-newline
    decoded, so '\\n' is its only terminator; a line whose terminator was the
    first char cut is still fully visible."""
    if first_line is None or len(shown) >= len(content):
        return None
    complete = shown.count("\n") + (1 if content[len(shown)] == "\n" else 0)
    return first_line + complete - 1 if complete > 0 else None


# -- collections --------------------------------------------------------------

def _shown(c: _Chain) -> str:
    """'Showing' only when the model sees what the tool returned; after a
    Worker cut the tool's count is what was RETURNED, not what is visible."""
    return "Returned" if c.worker_cut else "Showing"


def _list_guide(c: _Chain) -> list[str]:
    e = c.first(fileops.REASON_ENTRY_LIMIT)
    if e is None:
        return []
    # access_list exposes only `path`: the cap is governance-set.
    return [
        f"{_shown(c)} {e.delivered} of {e.available} entries; the listing was "
        "capped. List a subdirectory to see the rest."
    ]


def _search_guide(c: _Chain) -> list[str]:
    e = c.first(fileops.REASON_RESULT_LIMIT)
    if e is None:
        return []
    # BL-128 AP-1: at the ceiling, raising max_results is an instruction the
    # model cannot follow. The event's limit IS the effective max_results.
    if e.limit is not None and e.limit >= _MAX_RESULTS_CEILING:
        return [
            f"{_shown(c)} {e.delivered} matches; the result cap was reached and "
            "more exist, and max_results is already at its maximum. Narrow "
            "path, file_pattern, or query to see the rest."
        ]
    return [
        f"{_shown(c)} {e.delivered} matches; the result cap was reached and "
        "more exist. Raise max_results, or narrow path or file_pattern, to see "
        "the rest."
    ]


def _tree_guide(c: _Chain) -> list[str]:
    entries = c.first(fileops.REASON_ENTRY_LIMIT)
    depth = c.first(fileops.REASON_DEPTH_LIMIT)
    out: list[str] = []
    returned = " returned" if c.worker_cut else ""
    for e in c.events:
        if e is entries:
            out.append(
                f"Tree truncated at {e.delivered}{returned} entries (entry limit {e.limit})."
            )
        elif e is depth:
            out.append(
                f"Directories at depth limit {e.limit} have contents that were "
                "not listed."
            )
    if entries is None and depth is None:
        return out
    # Strategy from the whole chain. access_tree exposes max_depth, never
    # max_entries. With the entry cap already met, a deeper walk only spends
    # the same budget sooner, so both cuts together point at a subdirectory.
    if entries is not None and depth is not None:
        out.append("Run access_tree on a subdirectory to see a complete view.")
    elif depth is not None:
        if depth.limit is not None and depth.limit < _MAX_DEPTH_CEILING:
            out.append(
                "Raise max_depth, or run access_tree on a subdirectory, to see "
                "deeper levels."
            )
        else:
            out.append(
                "max_depth is already at its maximum; run access_tree on a "
                "subdirectory to see deeper levels."
            )
    else:
        max_depth = _int(c.payload, "max_depth")
        if max_depth is not None and max_depth > _MAX_DEPTH_FLOOR:
            out.append(
                "Lower max_depth, or run access_tree on a subdirectory, to see a "
                "complete view."
            )
        else:
            out.append("Run access_tree on a subdirectory to see a complete view.")
    return out


def _find_guide(c: _Chain) -> list[str]:
    out: list[str] = []
    for e in c.events:
        if e.reason == fileops.REASON_RESULT_LIMIT:
            if e.limit is not None and e.limit >= _MAX_RESULTS_CEILING:
                advice = (
                    "max_results is already at its maximum; narrow path or "
                    "pattern to see the rest."
                )
            else:
                advice = "Raise max_results, or narrow path or pattern, to see the rest."
            returned = " returned" if c.worker_cut else ""
            out.append(
                f"Find stopped at {e.delivered}{returned} matches (result limit). {advice}"
            )
        elif e.reason == fileops.REASON_SCAN_CEILING:
            out.append(
                f"Find stopped after scanning {e.delivered} entries (scan "
                "ceiling). Narrow path so fewer entries must be scanned."
            )
        elif e.reason == fileops.REASON_DEPTH_LIMIT:
            # An internal ceiling, not a parameter: stated as a fact.
            out.append(
                f"Directories below depth {e.limit} were not searched; that "
                "depth limit is fixed. Run access_find on a subdirectory to "
                "search below it."
            )
    return out


def _entry_cut(events: tuple[fileops.ReductionEvent, ...], hidden: bool = False) -> str:
    """One entry's cuts as a short parenthetical, in chain order; an entry the
    Worker dropped is marked so its returned count cannot read as visible."""
    parts = []
    for e in events:
        if e.reason == fileops.REASON_LINE_WINDOW:
            parts.append(f"{e.delivered} of {e.available} lines")
        elif e.reason == fileops.REASON_BYTE_LIMIT:
            parts.append("cut at the byte limit")
    if hidden:
        parts.append("returned but not shown")
    return ", ".join(parts) or "reduced"


# How many reduced paths the read_multi guidance names before summarizing.
_READ_MULTI_NAMED = 5


def _read_multi_guide(c: _Chain) -> list[str]:
    """One aggregate line for the batch: which paths came back partial, and
    the single-file tools that read the rest (read_multi itself has no range
    parameter, and its entries carry no requested start to offset from)."""
    reduced = [(path, events) for path, events in c.per_path if events]
    if not reduced:
        return []
    # Guidance sits outside the tool-data budget (D6), so it is bounded here:
    # a 50-path batch must not turn the hint into a second payload.
    named = reduced[:_READ_MULTI_NAMED]
    listed = "; ".join(
        f"{path} ({_entry_cut(events, path in c.hidden_paths)})" for path, events in named
    )
    if len(reduced) > len(named):
        listed += f"; and {len(reduced) - len(named)} more files"
    return [
        f"Partly read: {listed}. Read the rest of each with access_read_range "
        "or access_read_preview."
    ]


def _worker_structural_sentence(entry: _Entry, c: _Chain) -> str | None:
    """The Worker's own cut, stated against what is visible (D6): the tool's
    count describes what it returned, never what survived the budget."""
    w = c.worker_cut
    if w is None:
        return None
    total = _int(c.payload, entry.count_field) if entry.count_field else None
    if c.visible is not None and total is not None:
        sentence = (
            f"Only {c.visible} of the {total} returned {entry.noun} fit the "
            "result limit and are shown."
        )
    else:
        # No item count to state against: the Worker's own measure still is.
        sentence = (
            f"Part of this result was cut to fit the result limit ({w.delivered} "
            f"of {w.available} chars shown)."
        )
    if c.dropped:
        # A dropped directory is where the rest lives; name it so the subtree
        # call can target it (bounded like the read_multi paths).
        named = list(c.dropped[:_DROPPED_NAMED])
        listed = ", ".join(named)
        if len(c.dropped) > len(named):
            listed += f" and {len(c.dropped) - len(named)} more"
        target = "that subdirectory" if len(c.dropped) == 1 else "one of those subdirectories"
        sentence += (
            f" Not shown: {listed}; run access_tree on {target} to see its entries."
        )
    return sentence


# How many dropped directories the structural sentence names before summarizing.
_DROPPED_NAMED = 5


_PROJECTIONS: dict[str, _Entry] = {
    "access_read": _Entry(_READ, _read_guide),
    "access_read_preview": _Entry(_READ, _read_guide),
    "access_read_tail": _Entry(_READ, _read_guide),
    "access_read_range": _Entry(_READ, _read_guide),
    "access_list": _Entry(
        _COLLECTION, _list_guide, "returned_items", "entries",
        ("files", "directories"),
    ),
    "access_search_content": _Entry(
        _COLLECTION, _search_guide, "match_count", "matches", ("matches",),
    ),
    # The tree nests its entries, so a top-level count would misstate what is
    # visible: its Worker cut counts every visible node, against entry_count.
    "access_tree": _Entry(
        _COLLECTION, _tree_guide, "entry_count", "entries", nested="tree",
    ),
    "access_find": _Entry(
        _COLLECTION, _find_guide, "match_count", "matches", ("matches",),
    ),
    # A batch of single reads: every entry carries its own reduction, which is
    # consumed per entry and stated once for the batch.
    "access_read_multi": _Entry(
        _COLLECTION, _read_multi_guide, "total_requested", "files",
        ("results",), batch_key="results",
    ),
}

# Derived, never re-typed: the tools this projection governs.
PROJECTED_TOOLS = frozenset(_PROJECTIONS)


def _tool_events(payload: dict[str, Any]) -> tuple[fileops.ReductionEvent, ...] | None:
    """The producer's events, validated against the contract. None when the
    `reduction` value is malformed: a chain that cannot be read is not read
    at all (no guidance), rather than read in part."""
    body = payload.get(fileops.REDUCTION_KEY)
    if body is None:
        return ()
    raw = body.get(fileops.REDUCTION_EVENTS_KEY) if isinstance(body, dict) else None
    if not isinstance(raw, list):
        return None
    try:
        return tuple(fileops.ReductionEvent(**event) for event in raw)
    except (TypeError, ValueError):
        return None


def _worker_event(reason: str, limit: int, delivered: int, available: int) -> fileops.ReductionEvent:
    return fileops.ReductionEvent(
        stage=fileops.STAGE_WORKER, reason=reason, unit=fileops.UNIT_CHARS,
        limit=limit, delivered=delivered, available=available,
    )


def _guidance(entry: _Entry, chain: _Chain) -> str | None:
    sentences = entry.guide(chain)
    if entry.kind == _COLLECTION:
        worker = _worker_structural_sentence(entry, chain)
        if worker is not None:
            sentences.append(worker)
    return " ".join(sentences) or None


def _wire(events: tuple[fileops.ReductionEvent, ...]) -> tuple[dict[str, Any], ...] | None:
    return tuple(e.to_wire() for e in events) or None


def _payload_items(body: dict[str, Any], keys: tuple[str, ...]) -> int:
    return sum(len(body[k]) for k in keys if isinstance(body.get(k), list))


def _all_list_items(body: dict[str, Any]) -> int:
    return sum(len(v) for v in body.values() if isinstance(v, list))


def _nested_nodes(nodes: Any) -> int:
    """Every node of a nested listing, children included."""
    if not isinstance(nodes, list):
        return 0
    return sum(
        1 + _nested_nodes(n.get("children")) for n in nodes if isinstance(n, dict)
    )


def _dropped_directories(before: Any, after: Any) -> tuple[str, ...]:
    """Top-level directory nodes present in `before` and absent from `after`,
    in tool order. The budget shortens only top-level lists, so a directory is
    either kept with its subtree or dropped whole."""
    if not isinstance(before, list):
        return ()
    kept = {n.get("path") for n in after if isinstance(n, dict)} if isinstance(after, list) else set()
    return tuple(
        str(n["path"]) for n in before
        if isinstance(n, dict) and n.get("type") == _TYPE_DIRECTORY
        and n.get("path") is not None and n.get("path") not in kept
    )


# Rendered FROM the structured fields, never stored beside them: the numbers
# are the source of truth and this is their projection (AP-4t). Action-only --
# what "incomplete" implies about absence is the system prompt's job, so no
# epistemic clause appears here.
_INCOMPLETE_NOTICE = (
    "Result incomplete: {delivered} of {original} chars delivered. "
    "Narrow the scope and fetch again."
)


def render_incomplete_notice(delivered_chars: int, original_chars: int) -> str:
    """The model-facing sentence for a structurally cut result."""
    return _INCOMPLETE_NOTICE.format(delivered=delivered_chars, original=original_chars)


# Resolution of the keep-fraction bisect. Permille rather than a float so the
# search is exact and terminates in ~10 serializations regardless of payload size.
_KEEP_RESOLUTION = 1000


def fit_payload_to_budget(data: str, budget: int) -> str:
    """Shrink a tool body's PAYLOAD until the serialized whole fits `budget`.

    The defect this replaces (BL-123 IST-4 F2/F3): the old path cut the
    serialized JSON string at `budget` chars. Every tool that returns a list
    puts its completeness metadata AFTER that list -- the counts such as
    `entry_count` and `match_count` -- so a char cut deleted precisely the
    fields saying the result was incomplete, and left a payload
    prefix that reads as complete. 30B-B1 is that failure.

    Here the body is shrunk structurally: list-valued fields lose elements from
    the end, largest list first, until the re-serialized object fits. Every
    scalar survives by construction, so the tool's own counts remain -- and now
    disagree with the shortened list, which is itself an honest signal.

    Returns the serialized, budget-respecting body. Non-dict or unparseable
    bodies are returned unchanged: there is no structure to shrink, and cutting
    the string is exactly what this function exists to stop.
    """
    try:
        body = json.loads(data)
    except (json.JSONDecodeError, ValueError):
        return data
    if not isinstance(body, dict):
        return data

    lists = [k for k, v in body.items() if isinstance(v, list) and v]
    if not lists:
        # Scalars alone exceed the budget. Returning a valid, complete envelope
        # slightly over budget beats returning a broken one -- validity is the
        # harder guarantee and the one the model actually depends on.
        return data

    work = copy.deepcopy(body)

    def apply(permille: int) -> str:
        for key in lists:
            # Floor of 1 while anything is kept at all: a small list beside a
            # large one would otherwise round to zero and read as "this field is
            # empty" rather than "this field was shortened".
            keep = len(body[key]) * permille // _KEEP_RESOLUTION
            work[key] = body[key][:max(1, keep) if permille > 0 else 0]
        return json.dumps(work, ensure_ascii=False)

    # One keep-fraction across ALL payload lists, bisected. Shrinking the widest
    # list alone would be simpler but lopsided: access_list carries `files` AND
    # `directories`, and a widest-first rule empties one while leaving the other
    # untouched. Every list losing the same fraction keeps the delivered sample
    # representative of the whole result.
    low, high, best = 0, _KEEP_RESOLUTION, 0
    while low <= high:
        mid = (low + high) // 2
        if len(apply(mid)) <= budget:
            best, low = mid, mid + 1
        else:
            high = mid - 1

    return apply(best)


def _budgeted(data: str, budget: int) -> tuple[str, fileops.ReductionEvent | None]:
    """Fit tool DATA to the Worker budget (D6). The Worker event is recorded
    only when something was actually removed: a body with no payload list to
    shrink (or no JSON at all) is handed over whole rather than broken, and
    then nothing was cut."""
    if len(data) <= budget:
        return data, None
    fitted = fit_payload_to_budget(data, budget)
    try:
        before, after = json.loads(data), json.loads(fitted)
    except (json.JSONDecodeError, ValueError):
        return data, None
    if not isinstance(before, dict) or _all_list_items(after) >= _all_list_items(before):
        return data, None
    return fitted, _worker_event(
        fileops.REASON_WORKER_STRUCTURAL_BUDGET, budget, len(fitted), len(data),
    )


def _stage(cut: bool) -> str:
    return ProcessingStage.RAW_TRUNCATED.value if cut else ProcessingStage.RAW.value


def success_envelope_from_200(
    body_text: str,
    tool_name: str,
    trace_ref: str,
    max_result_chars: int,
):
    """Build a success envelope from an S1 200 body, parsing BEFORE any cut.

    A tool in the projection registry has its `reduction` consumed here, never
    forwarded: single-file reads project their content as model data with the
    line metadata lifted to envelope fields; collections hand over the body
    without `reduction` and without the governance wrapper. The budget counts
    that tool data only -- guidance and reduction metadata sit outside it (D6).
    Any other tool's body passes through with the wrapper stripped."""
    try:
        payload = json.loads(body_text)
    except (json.JSONDecodeError, ValueError):
        payload = None

    entry = _PROJECTIONS.get(tool_name)
    if entry is None or not isinstance(payload, dict):
        data = (strip_governance_fields(body_text) if isinstance(payload, dict) else None) or body_text
        shown, cut = _budgeted(data, max_result_chars)
        return make_success_envelope(
            trace_ref=trace_ref,
            data=shown,
            original_chars=len(data),
            processing_stage=_stage(cut is not None),
            reduction_events=_wire((cut,)) if cut is not None else None,
        )

    tool_events = _tool_events(payload)
    known = tool_events if tool_events is not None else ()

    if entry.kind == _READ and isinstance(payload.get("content"), str):
        content = payload["content"]
        char_cut = None
        shown = content
        if len(content) > max_result_chars:
            # File content is the payload, so cutting it IS the Worker's cut --
            # made here, and recorded as its event after the tool's.
            shown = content[:max_result_chars]
            char_cut = _worker_event(
                fileops.REASON_WORKER_CHAR_BUDGET, max_result_chars,
                len(shown), len(content),
            )
        events = known + ((char_cut,) if char_cut is not None else ())
        first_line = _read_first_line(tool_name, payload) if char_cut is not None else None
        hint = (
            _guidance(entry, _Chain(
                tool_name, events, payload,
                first_line=first_line,
                last_line=_last_visible_line(first_line, content, shown),
            ))
            if tool_events is not None else None
        )
        return make_success_envelope(
            trace_ref=trace_ref,
            data=shown,
            original_chars=len(content),
            processing_stage=_stage(char_cut is not None),
            lines_returned=_int(payload, "lines_returned"),
            total_lines=_int(payload, "total_lines"),
            # The tool itself reduced this read (line window or byte cap).
            line_truncated=bool(known),
            continuation_hint=hint,
            content_char_truncated=char_cut is not None,
            # The operand of the next call, not telemetry. access_edit_range
            # requires base_sha256 and the model cannot compute it, so a read
            # that does not hand the sha over leaves the only correct value
            # unreachable -- observed live: the model sent sha256("") and the
            # edit was refused as stale. Lifted to the envelope rather than
            # left in `content`, because content is what the char cut eats.
            file_sha256=payload.get("file_sha256"),
            reduction_events=_wire(events),
        )

    # Collection: the tool data is the body minus what is not tool data. It is
    # re-serialized only when something was removed, so an ordinary body
    # reaches the model byte-for-byte as S1 sent it.
    tool_data = {
        k: v for k, v in payload.items()
        if k != fileops.REDUCTION_KEY and k not in _GOVERNANCE_DIAGNOSTIC_FIELDS
    }
    per_path: list[tuple[str, tuple[fileops.ReductionEvent, ...]]] = []
    batch_changed = False
    if entry.batch_key and isinstance(payload.get(entry.batch_key), list):
        items = []
        for item in payload[entry.batch_key]:
            if isinstance(item, dict) and fileops.REDUCTION_KEY in item:
                item_events = _tool_events(item)
                item = {k: v for k, v in item.items() if k != fileops.REDUCTION_KEY}
                batch_changed = True
                if item_events is None:
                    # Unreadable chain: the entry is still consumed, not read.
                    tool_events = None
                else:
                    per_path.append((str(item.get("path", "?")), item_events))
                    known = known + item_events
            items.append(item)
        tool_data[entry.batch_key] = items
    data = (
        body_text if len(tool_data) == len(payload) and not batch_changed
        else json.dumps(tool_data, ensure_ascii=False)
    )
    shown, cut = _budgeted(data, max_result_chars)
    events = known + ((cut,) if cut is not None else ())
    visible: int | None = None
    dropped: tuple[str, ...] = ()
    hidden_paths: frozenset[str] = frozenset()
    if cut is not None:
        shown_body = json.loads(shown)
        if entry.nested:
            visible = _nested_nodes(shown_body.get(entry.nested))
            dropped = _dropped_directories(
                tool_data.get(entry.nested), shown_body.get(entry.nested),
            )
        elif entry.lists:
            visible = _payload_items(shown_body, entry.lists)
        if entry.batch_key and isinstance(shown_body.get(entry.batch_key), list):
            kept = {
                str(item.get("path", "?")) for item in shown_body[entry.batch_key]
                if isinstance(item, dict)
            }
            hidden_paths = frozenset(path for path, _ in per_path if path not in kept)
    hint = (
        _guidance(entry, _Chain(
            tool_name, events, payload, visible, tuple(per_path),
            dropped=dropped, hidden_paths=hidden_paths,
        ))
        if tool_events is not None else None
    )
    return make_success_envelope(
        trace_ref=trace_ref,
        data=shown,
        original_chars=len(data),
        processing_stage=_stage(cut is not None),
        continuation_hint=hint,
        reduction_events=_wire(events),
    )


def llm_tool_content(result: dict[str, Any]) -> dict[str, Any]:
    """Lean projection of a tool result for the LLM messages array. The model
    sees only decision-relevant fields: status, payload (success), a compact
    error/reject signal with a structured ``retryable`` hint, and -- when the
    payload was cut -- the completeness fields plus their rendered notice.

    Truncation is decision-relevant, not telemetry (AP-4t, reversing an AP-3.3
    judgement). `raw_truncated` / `original_chars` / `delivered_chars` were
    computed at every layer and then dropped here, leaving the model to infer a
    cut from prose embedded in a broken payload. They are now projected, and the
    notice is rendered FROM them at this seam so the numbers stay the single
    truth. trace_ref and the S1 governance wrapper remain log-only.
    """
    status = result["status"]
    lean: dict[str, Any] = {"status": status}
    if "data" in result:
        lean["data"] = strip_governance_fields(result["data"])
    for _read_field in (
        "lines_returned", "total_lines", "line_truncated",
        "continuation_hint", "content_char_truncated",
        # Decision-relevant, exactly like the line metadata beside it: this is
        # the value access_edit_range's base_sha256 takes. Dropping it here
        # would put it in the envelope and still not in the model's context.
        "file_sha256",
    ):
        if result.get(_read_field) is not None:
            lean[_read_field] = result[_read_field]
    if result.get("processing_stage") == ProcessingStage.RAW_TRUNCATED.value:
        delivered = result.get("delivered_chars")
        original = result.get("original_chars")
        lean["raw_truncated"] = True
        lean["original_chars"] = original
        lean["delivered_chars"] = delivered
        if delivered is not None and original is not None:
            lean["notice"] = render_incomplete_notice(delivered, original)
    if "error_type" in result:
        lean["error_type"] = result["error_type"]
    if "message" in result:
        lean["message"] = lean_error_message(result["message"])
    if "outcome" in result:
        lean["outcome"] = result["outcome"]
    if "failure_class" in result:
        lean["failure_class"] = result["failure_class"]
    if "terminal_scope" in result:
        lean["terminal_scope"] = result["terminal_scope"]
    if "remediation" in result:
        lean["remediation"] = result["remediation"]
    if status == "rejected":
        lean["retryable"] = False
    elif status == "error":
        lean["retryable"] = result.get("error_type") == ToolErrorType.TOOL_TIMEOUT.value
    return lean
