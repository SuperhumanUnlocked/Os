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
#   envelope from an S1 200 body (single-file read affordance + pre-truncation
#   governance stripping). Pure: no HTTP, no sleeping, no loop-module import.
# DocID: "wb-toolresult-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.WorkerBee.ResultEnvelope"
#   - "Gepetto.EC.WorkerBee.ToolDecode"
#   - "Gepetto.EC.Contracts.GovernanceDiagnostics"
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

success_envelope_from_200 parses the S1 200 body BEFORE truncation: single-file
reads project their content as model data with line metadata lifted to envelope
fields; other JSON has the governance wrapper stripped before the char cut.

Pure: no HTTP, no sleeping, no import of the loop module -- so it cannot
re-acquire a cycle with the loop that consumes it.
"""

from __future__ import annotations

import copy
import dataclasses
import json
from typing import Any, Callable, NotRequired, TypedDict, TypeGuard

from Gepetto.EC.contracts.governance_diagnostics import GovernanceWrapper

from .result_envelope import (
    ProcessingStage,
    ToolErrorType,
    make_error_envelope,
    make_success_envelope,
)

# `_fileops` rides the edge tool_decode already holds to the fileops contract
# module, so the search ceiling below is read from its SSOT without adding an
# import edge (and a consumer-map regeneration) to this module.
from .tool_decode import _fileops, decoded_from_class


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


# Single-file read tools: the affordance below lifts S1 line metadata only for
# these. A renamed/new read tool simply falls back to the whole-body path until
# added here (degraded, never misread) -- the shape check is the real guard.
_SINGLE_READ_TOOLS = frozenset({
    "access_read", "access_read_preview", "access_read_range", "access_read_tail",
})

# Whole-file reads take no line-range parameter, so a char-cut continuation
# hint must NOT tell the model to "read a smaller line range": on
# access_read that wording sent a weak worker into a retry loop trying to add a
# range arg the tool does not accept. These reads get a rangeless hint instead.
_RANGELESS_READ_TOOLS = frozenset({"access_read"})


# --- Pattern B: collection tools that cap their own results (BL-077 AP-6) ----
# Pattern A (single-file reads) carries content + line metadata and gets an
# actionable continuation sentence. These four cap a *collection* instead, and
# each already carries different material about its own cut. They are given the
# same treatment, but not the same sentence: flattening four different cuts into
# one generic line would throw away numbers the model can act on.
#
# Each entry is name-guarded AND shape-checked, exactly as Pattern A is: a
# field-name collision in some other tool's body must not be read as a
# truncated collection.


def _is_truncatable_collection(payload: object, required: tuple[str, ...]) -> bool:
    """Shape check shared by the four collection bodies: a boolean `truncated`
    plus this tool's own integer detail fields."""
    if not isinstance(payload, dict):
        return False
    if not isinstance(payload.get("truncated"), bool):
        return False
    return all(isinstance(payload.get(field), int) for field in required)


def is_search_result(payload: object) -> bool:
    """access_search_content: a match count plus a total that is known exactly
    when the search was NOT cut. file_ops.search_content never counts past its
    cap, so a truncated body carries total_matches None with
    total_matches_known False, and a complete body carries the integer total.
    Any other pairing is not this producer's body."""
    if not _is_truncatable_collection(payload, ("match_count",)):
        return False
    known = payload.get("total_matches_known")
    if not isinstance(known, bool) or known == payload["truncated"]:
        return False
    total = payload.get("total_matches")
    return isinstance(total, int) if known else total is None


def is_tree_result(payload: object) -> bool:
    """access_tree: entry count against its depth and entry ceilings."""
    return _is_truncatable_collection(
        payload, ("entry_count", "max_depth", "max_entries")
    )


def is_find_result(payload: object) -> bool:
    """access_find: match count, scan volume, and a single reason string."""
    return (
        _is_truncatable_collection(payload, ("match_count", "scanned_entries"))
        and "truncated_reason" in payload
    )


def is_list_result(payload: object) -> bool:
    """access_list: delivered against true entry count."""
    return _is_truncatable_collection(payload, ("returned_items", "total_items"))


# The highest max_results access_search_content accepts; the adapters reject
# anything above it rather than clamping.
_SEARCH_MAX_RESULTS_CEILING = _fileops.MAX_RESULTS[1]


def _search_hint(payload: dict) -> str:
    # Reached only for a truncated body, which returns exactly max_results
    # matches -- so match_count IS the effective max_results of the call. At
    # the ceiling, raising it is an instruction the model cannot follow.
    shown = payload["match_count"]
    if shown >= _SEARCH_MAX_RESULTS_CEILING:
        return (
            f"Showing {shown} matches; the result cap was reached and more "
            "exist, and max_results is already at its maximum. Narrow path, "
            "file_pattern, or query to see the rest."
        )
    return (
        f"Showing {shown} matches; the result cap was reached and more "
        "exist. Raise max_results, or narrow path or file_pattern, to see "
        "the rest."
    )


def _tree_hint(payload: dict) -> str:
    return (
        f"Tree truncated at {payload['entry_count']} entries "
        f"(depth limit {payload['max_depth']}, entry limit "
        f"{payload['max_entries']}). Lower max_depth, or run access_tree on "
        "a subdirectory, to see a complete view."
    )


def _find_hint(payload: dict) -> str:
    scanned = payload["scanned_entries"]
    found = payload["match_count"]
    reason = payload.get("truncated_reason")
    if reason == "max_results":
        return (
            f"Find stopped at {found} matches (result limit) after scanning "
            f"{scanned} entries. Raise max_results, or narrow path or "
            "pattern, to see the rest."
        )
    if reason == "max_depth":
        return (
            f"Find stopped at {found} matches (depth limit) after scanning "
            f"{scanned} entries. Narrow path to search a shallower subtree."
        )
    if reason == "scan_ceiling":
        return (
            f"Find stopped at {found} matches (scan ceiling) after scanning "
            f"{scanned} entries. Narrow path or pattern so fewer entries "
            "must be scanned."
        )
    return (
        f"Find stopped at {found} matches ({reason}) after scanning "
        f"{scanned} entries. Narrow path or pattern to see the rest."
    )


def _list_hint(payload: dict) -> str:
    return (
        f"Showing {payload['returned_items']} of {payload['total_items']} "
        "entries; the listing was capped. List a subdirectory to see the "
        "rest."
    )


# Name -> (shape check, sentence builder). The mapping IS the tool-name guard:
# an unlisted name yields no lookup and therefore no sentence, so the guard
# cannot be bypassed by adding a branch elsewhere. Each entry then still has to
# pass its own shape check, so neither name nor shape alone licenses a message.
#
# One sentence builder PER TOOL rather than one shared sentence, and that is the
# constraint the split exists to satisfy: a hint may advise only parameters the
# tool it describes actually exposes. access_tree has max_depth but no
# max_entries; access_list exposes only path. Telling a model to raise a limit
# it cannot reach spends a turn on an instruction that cannot be followed, and
# teaches it a parameter that does not exist. A new entry here inherits that
# obligation -- check the tool's own signature before writing its advice.
_COLLECTION_HINTS: dict[str, tuple[Callable[[object], bool], Callable[[dict], str]]] = {
    "access_search_content": (is_search_result, _search_hint),
    "access_tree": (is_tree_result, _tree_hint),
    "access_find": (is_find_result, _find_hint),
    "access_list": (is_list_result, _list_hint),
}

# Derived, never re-typed: one source for which tools this applies to.
_COLLECTION_TOOLS = frozenset(_COLLECTION_HINTS)


def collection_continuation_hint(payload: object, tool_name: str) -> str | None:
    """The actionable sentence for a truncated collection result, or None.

    None for an untruncated result -- a complete answer must not be decorated
    with a caveat -- None for a tool outside the mapping, and None for any body
    that fails its tool's shape check.

    Every sentence names what was cut and what to do next, and advises only
    parameters the model can actually set: access_tree exposes max_depth but not
    max_entries, and access_list exposes only path, so neither is told to raise
    a limit it cannot reach.
    """
    entry = _COLLECTION_HINTS.get(tool_name)
    if entry is None:
        return None
    shape_matches, build_sentence = entry
    if not shape_matches(payload) or not payload["truncated"]:
        return None
    return build_sentence(payload)


class SingleReadResult(TypedDict):
    """The single-file read body as this module reads it, and no wider.

    Local to the projection: it names the four fields the shape check proves
    and the one optional field the reader consults, not S1's whole read
    contract. `truncation_marker` is `NotRequired` because the guard below does
    not test it -- the reader reaches it with `.get`.
    """

    content: str
    lines_returned: int
    total_lines: int
    truncated: bool
    truncation_marker: NotRequired[str | None]


def is_single_read_result(payload: object) -> TypeGuard[SingleReadResult]:
    """True for a single-file read body: content + line metadata at top level.
    Shape, not name -- paired with a tool-name guard at the call site so a
    field-name collision in another tool's body cannot be read as a file.

    `TypeGuard`, not `TypeIs`: the checked keys are a subset of the body's, so
    a false result proves nothing about the argument and must not narrow the
    negative branch.
    """
    return (
        isinstance(payload, dict)
        and isinstance(payload.get("content"), str)
        and isinstance(payload.get("lines_returned"), int)
        and isinstance(payload.get("total_lines"), int)
        and isinstance(payload.get("truncated"), bool)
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
    puts its completeness metadata AFTER that list -- `truncated`,
    `truncated_reason`, `entry_count`, `match_count` -- so a char cut deleted
    precisely the fields saying the result was incomplete, and left a payload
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


def success_envelope_from_200(
    body_text: str,
    tool_name: str,
    trace_ref: str,
    max_result_chars: int,
):
    """Build a success envelope from an S1 200 body, parsing BEFORE truncation.
    Single-file reads project their content as model data with line metadata
    lifted to envelope fields (so a char cut cannot eat the continuation info);
    other JSON has the governance wrapper stripped before the cut (a truncated
    JSON can no longer be stripped at projection time)."""
    try:
        payload = json.loads(body_text)
    except (json.JSONDecodeError, ValueError):
        payload = None

    if tool_name in _SINGLE_READ_TOOLS and is_single_read_result(payload):
        content = payload["content"]
        original_chars = len(content)
        char_cut = original_chars > max_result_chars
        # S1's per-mode continuation marker is accurate only if the worker did
        # not further char-cut the shown content; otherwise it would promise
        # lines the model never saw, so report the worker's own cut instead.
        # Op-aware: range-capable reads advise a smaller line
        # range; whole-file access_read (no range param) redirects to a
        # bounded read tool instead.
        if char_cut:
            if tool_name in _RANGELESS_READ_TOOLS:
                hint = (
                    "Output was capped at the result limit; use "
                    "access_read_range or access_read_preview to read a "
                    "bounded section."
                )
            else:
                hint = (
                    "Shown content was further truncated to fit the result limit; "
                    "read a smaller line range to see the rest."
                )
        else:
            hint = payload.get("truncation_marker")
        # File content is the payload here, so cutting it IS the structural cut
        # -- but it is cut HERE, and the envelope is built with truncated=False,
        # so make_success_envelope cannot append its own "[NOTICE: ...]" string
        # into the content. One notice, rendered once, from the numbers.
        envelope = make_success_envelope(
            trace_ref=trace_ref,
            data=content[:max_result_chars] if char_cut else content,
            original_chars=original_chars,
            truncated=False,
            max_chars=max_result_chars,
            lines_returned=payload["lines_returned"],
            total_lines=payload["total_lines"],
            line_truncated=payload["truncated"],
            continuation_hint=hint,
            content_char_truncated=char_cut,
            # The operand of the next call, not telemetry. access_edit_range
            # requires base_sha256 and the model cannot compute it, so a read
            # that does not hand the sha over leaves the only correct value
            # unreachable -- observed live: the model sent sha256("") and the
            # edit was refused as stale. Lifted to the envelope rather than
            # left in `content`, because content is what the char cut eats.
            file_sha256=payload.get("file_sha256"),
        )
        if char_cut:
            envelope = dataclasses.replace(
                envelope, processing_stage=ProcessingStage.RAW_TRUNCATED.value,
            )
        return envelope

    # Pattern B (AP-6): a collection tool that capped its own result says so in
    # the same field Pattern A uses, so the model meets one affordance rather
    # than two. Computed once and carried into whichever envelope is built
    # below; None for untruncated results and for every other tool.
    collection_hint = collection_continuation_hint(payload, tool_name)

    data = strip_governance_fields(body_text) if isinstance(payload, dict) else body_text
    original_chars = len(data)
    if original_chars <= max_result_chars:
        return make_success_envelope(
            trace_ref=trace_ref,
            data=data,
            original_chars=original_chars,
            truncated=False,
            max_chars=max_result_chars,
            continuation_hint=collection_hint,
        )

    # Over budget: shrink the PAYLOAD inside the body, never the serialized
    # string. `truncated=False` is passed deliberately -- the data handed over is
    # already within budget, so make_success_envelope's char-cut branch must not
    # fire. The RAW_TRUNCATED stage is then set explicitly, because the cut did
    # happen; it was just structural.
    fitted = fit_payload_to_budget(data, max_result_chars)
    envelope = make_success_envelope(
        trace_ref=trace_ref,
        data=fitted,
        original_chars=original_chars,
        truncated=False,
        max_chars=max_result_chars,
        continuation_hint=collection_hint,
    )
    return dataclasses.replace(
        envelope, processing_stage=ProcessingStage.RAW_TRUNCATED.value,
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
