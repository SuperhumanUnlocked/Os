"""Tool-failure contract: the shared failure vocabulary and its pure projections.

Domain leaf: imports nothing from workerbee, file_service, or M2, so it can
never re-acquire a cross-domain cycle. Its one os_organism import is the sibling
contracts.domains.fileops -- itself stdlib-only -- so the edit- and move-surface
reason tokens are keyed by identity rather than re-typed here; that is the same
direction tool_catalog already takes. Consumers import top-down from here
(workerbee result/decode/loop; the M2 operation_router for the denied-reason
map absorbed in AP2).

Owns ONLY the failure vocabulary (enums), the static section-3.5 projections
(outcome, terminal_scope, and the canonical model-facing
remediation), and the denied-reason map. NOT envelope factories,
loop-control budgets, RetryPolicy, or M2's domain/integrity recovery-hint
literal.
"""
from dataclasses import dataclass
from enum import Enum

# Sibling contract module, itself a stdlib-only leaf: importing it keeps the
# edit- and move-surface reason tokens single-sourced instead of re-typed here. The
# "stdlib-only leaf" property this module claims is about workerbee /
# file_service / M2 -- contracts -> contracts.domains is the same direction
# tool_catalog already takes.
from os_organism.EC.contracts.domains import fileops as _fileops


class Outcome(str, Enum):
    """Coarse typed outcome of a tool call. Additive alongside the legacy
    3-valued `status`: set directly on the success path, derived from
    `failure_class` on failure paths."""
    SUCCESS = "success"
    DENIED = "denied"
    ERROR = "error"
    REJECTED = "rejected"


class TerminalScope(str, Enum):
    """How far a failure terminates execution: nothing, the single call,
    or the whole task."""
    NONE = "none"
    CALL = "call"
    TASK = "task"


class RetryKind(str, Enum):
    """Shape of a retry directive. after_operator_action is projection-only
    (model/user display); it never keeps the worker loop alive."""
    NONE = "none"
    IMMEDIATE = "immediate"
    BACKOFF = "backoff"
    AFTER_OPERATOR_ACTION = "after_operator_action"


class FailureClass(str, Enum):
    """Closed domain taxonomy of tool failures. Wire-level reason variants
    (e.g. outside_client_root) are mapped onto these by the decode layer --
    one canonical member per real-world refusal, so a varied surface form
    cannot escape a class-keyed budget."""
    # Reject family -- outcome=rejected, terminal_scope=task
    OPERATOR_REJECTED = "operator_rejected"
    CLIENT_ROOT_CHANGED = "client_root_changed"
    CLIENT_ROOT_UNVERIFIABLE = "client_root_unverifiable"
    REJECTED_WORKSPACE_CHANGE = "rejected_workspace_change"
    OWNERSHIP_VIOLATION = "ownership_violation"
    # Boundary -- outcome=denied, terminal_scope=call
    WORKSPACE_BOUNDARY_VIOLATION = "workspace_boundary_violation"
    # Governance -- outcome=denied, terminal_scope=task (BL-165 OD3). The
    # client holds no grant for the capability's cluster/kind
    # (wire reason `cluster_not_granted`). No call shape can fix it; only a
    # provisioning change can, so the task stops.
    CAPABILITY_NOT_GRANTED = "capability_not_granted"
    # Not-found, in-root -- outcome=error
    FILE_NOT_FOUND = "file_not_found"
    # Directory-target sibling of FILE_NOT_FOUND: list/tree/search_content
    # against a path that does not exist (access_service path_not_found).
    PATH_NOT_FOUND = "path_not_found"
    # Error family -- outcome=error, terminal_scope=call
    PATH_VALIDATION_ERROR = "path_validation_error"
    INVALID_PATH = "invalid_path"
    NOT_A_DIRECTORY = "not_a_directory"
    IS_DIRECTORY = "is_directory"
    # File-target sibling of NOT_A_DIRECTORY: a read/edit/append/delete whose
    # resolved path is a directory, not a file (access_service not_a_file).
    NOT_A_FILE = "not_a_file"
    # Read-session cooldown: a NEW session request refused because a PRIOR
    # denial is still inside its grace window (access_service
    # session_request_recently_denied, via session_request_store.get_latest_
    # denial). Distinct from OPERATOR_REJECTED (an operator actively rejecting a
    # live poll) -- this is the automatic cooldown backstop, not a fresh human
    # decision. Mirrors NOT_A_DIRECTORY: produced with status="denied" at the
    # gate, but canonically an error/call class here.
    SESSION_RECENTLY_DENIED = "session_recently_denied"
    UNSUPPORTED_ACTION = "unsupported_action"
    UNKNOWN_TOOL = "unknown_tool"
    INVALID_JSON = "invalid_json"
    # Tool-argument validation failure (HTTP 422 from the endpoint's request
    # model). Recoverable by fixing the args; distinct from invalid_json (the
    # JSON parsed, the fields did not validate) and from unknown (fail-closed
    # sentinel) -- a known, correctable cause must not hit the n=1 sentinel.
    INVALID_TOOL_ARGS = "invalid_tool_args"
    # Write-domain -- outcome=error, terminal_scope=call. Homes both the
    # pending-poll Hub coarse bucket (domain) and the sync operation_failed
    # grab-bag under write_failed; integrity (target drift) is its own member.
    WRITE_FAILED = "write_failed"
    WRITE_INTEGRITY_ERROR = "write_integrity_error"
    # Transient -- outcome=error, terminal_scope=none
    S1_UNAVAILABLE = "s1_unavailable"
    HUB_UNAVAILABLE = "hub_unavailable"
    HASH_UNAVAILABLE = "hash_unavailable"
    TOOL_TIMEOUT = "tool_timeout"
    # Approval-timeout -- outcome=error, terminal_scope=task. The operator did
    # not approve a pending read-session/write within the worker's poll window.
    # Task-terminal, but an ERROR (not a reject) and NOT the unknown sentinel:
    # routing an approval timeout through `unknown` would mis-fire the n=1
    # same_failure_class budget as a loop abort instead of an honest timeout.
    APPROVAL_TIMEOUT = "approval_timeout"
    # Sentinel -- compatibility alarm (single corrective attempt, then stop)
    UNKNOWN = "unknown"


_REJECTED_CLASSES: frozenset[str] = frozenset({
    FailureClass.OPERATOR_REJECTED.value,
    FailureClass.CLIENT_ROOT_CHANGED.value,
    FailureClass.CLIENT_ROOT_UNVERIFIABLE.value,
    FailureClass.REJECTED_WORKSPACE_CHANGE.value,
    FailureClass.OWNERSHIP_VIOLATION.value,
})


# Denied family: boundary and governance refusals.
_DENIED_CLASSES: frozenset[str] = frozenset({
    FailureClass.WORKSPACE_BOUNDARY_VIOLATION.value,
    FailureClass.CAPABILITY_NOT_GRANTED.value,
})


def canonical_outcome(failure_class: str) -> str:
    """Single-source failure_class -> outcome projection. `denied` is reserved
    for boundary/governance refusals and `rejected` for operator/workspace-
    change refusals; every other class resolves to `error`."""
    if failure_class in _REJECTED_CLASSES:
        return Outcome.REJECTED.value
    if failure_class in _DENIED_CLASSES:
        return Outcome.DENIED.value
    return Outcome.ERROR.value


_TRANSIENT_CLASSES: frozenset[str] = frozenset({
    FailureClass.S1_UNAVAILABLE.value,
    FailureClass.HUB_UNAVAILABLE.value,
    FailureClass.HASH_UNAVAILABLE.value,
    FailureClass.TOOL_TIMEOUT.value,
})


# Task-terminal *errors* -- distinct from the reject family: the failure ends the
# whole task but is an `error` outcome, not an operator/workspace rejection. Kept
# separate from _REJECTED_CLASSES so canonical_outcome stays `error` here while
# canonical_terminal_scope still reports `task`.
_TASK_TERMINAL_ERROR_CLASSES: frozenset[str] = frozenset({
    FailureClass.APPROVAL_TIMEOUT.value,
})

# Task-terminal *denials*: a governance refusal no retry or call change can
# lift (BL-165 OD3). `denied` outcome, `task` scope.
_TASK_TERMINAL_DENIED_CLASSES: frozenset[str] = frozenset({
    FailureClass.CAPABILITY_NOT_GRANTED.value,
})


def canonical_terminal_scope(failure_class: str) -> str:
    """Single-source failure_class -> terminal_scope projection (section 3.5,
    static). A structural property of the failure (does it end the call, the
    task, or nothing), NOT a governed knob -- governance owns only retry +
    strike-budget, never the scope itself. Reject classes and task-terminal
    errors (e.g. approval_timeout) end the task; transient classes end nothing;
    every other class ends the single call."""
    if (
        failure_class in _REJECTED_CLASSES
        or failure_class in _TASK_TERMINAL_ERROR_CLASSES
        or failure_class in _TASK_TERMINAL_DENIED_CLASSES
    ):
        return TerminalScope.TASK.value
    if failure_class in _TRANSIENT_CLASSES:
        return TerminalScope.NONE.value
    return TerminalScope.CALL.value


# Canonical model-facing remediation per FailureClass: the prose twin
# of the outcome/terminal_scope projection. Short, ASCII, action-guiding -- the
# model sees it on every failed turn. Co-located with the projection it must
# agree with, so retry/stop wording cannot drift from terminal_scope (the bug
# that split _REJECT_MESSAGES from _REMEDIATION). Render-only, not a prompt
# store: cause then action, no tone, no path-policy re-teaching.
_REMEDIATION: dict[str, str] = {
    # Reject family -- terminal_scope=task: stop, no retry, no "new request".
    FailureClass.OPERATOR_REJECTED.value:
        "The operator refused this write. This is a final human decision. "
        "Stop and report; do not retry.",
    FailureClass.CLIENT_ROOT_CHANGED.value:
        "The client workspace root changed. Stop and report; retrying will "
        "not fix this.",
    FailureClass.CLIENT_ROOT_UNVERIFIABLE.value:
        "Stop and report. The client workspace root cannot be verified; "
        "retrying or changing the path will not fix this task.",
    FailureClass.REJECTED_WORKSPACE_CHANGE.value:
        "The workspace root changed. Stop and report; retrying will not fix "
        "this.",
    FailureClass.OWNERSHIP_VIOLATION.value:
        "This request belongs to a different session and cannot be acted on. "
        "Stop and report; do not retry.",
    # Governance -- denied, terminal_scope=task.
    FailureClass.CAPABILITY_NOT_GRANTED.value:
        "This client is not granted this capability. Stop and report; "
        "retrying or changing the call will not fix this.",
    # Boundary -- denied, terminal_scope=call.
    FailureClass.WORKSPACE_BOUNDARY_VIOLATION.value:
        "The path escapes the workspace root. Retry with a path inside the "
        "workspace; the escaping path will keep failing.",
    # Not-found -- error, terminal_scope=call. The root-resolution clause is
    # AP-3/R3b: both gate models rewrote or stripped operator-given paths and
    # then read the miss as proof of nonexistence. Stating where a relative path
    # resolves, and that an operator path is passed through, corrects THIS
    # call's argument -- so it stays inside D7 while carrying the cue.
    FailureClass.FILE_NOT_FOUND.value:
        "No file exists at that path. Relative paths resolve against the "
        "workspace root given at task start, and an operator-given path must "
        "be passed through verbatim. Correct the path argument, then retry.",
    # Directory-target sibling of FILE_NOT_FOUND, same cue.
    FailureClass.PATH_NOT_FOUND.value:
        "Nothing exists at that path. Relative paths resolve against the "
        "workspace root given at task start, and an operator-given path must "
        "be passed through verbatim. Correct the path argument, then retry.",
    # Error family -- terminal_scope=call: fix the cause, then retry.
    #
    # AP-3/R3a. This class is a grab-bag: the denied-branch path_validation_error
    # AND the edit tokens edit_invalid / edit_validation_failed both decode here
    # (tool_decode._FAILURE_CLASS_MAP). The old string spoke only of paths, so a
    # `multiple_matches` edit failure was answered with "the path could not be
    # validated" -- which derailed BOTH gate models at the designed B9 trap
    # (32B retried the old wrong path; 30B fell back to a full rewrite and
    # corrupted the file). One string must therefore serve both senses, edit
    # first: it is the sense that actually reaches a model. Per-subcode strings
    # would need a new FailureClass member, which the closed taxonomy requires
    # MK's worker_policy.yaml to cover -- out of this WO's fence.
    FailureClass.PATH_VALIDATION_ERROR.value:
        "The arguments did not validate against the target. If an edit failed, "
        "old_text did not match exactly once: extend old_text with more "
        "surrounding lines until it is unique. Otherwise correct the path "
        "argument. Then retry.",
    FailureClass.INVALID_PATH.value:
        "The path is malformed. Provide a well-formed path, then retry.",
    # AP-3/D6: rewritten to the NOT_A_FILE house style below -- named cause,
    # then the one argument change that fixes this call. 30B-B11 followed that
    # string exactly, which is why it is the anchor.
    FailureClass.NOT_A_DIRECTORY.value:
        "The path points at a file, not a directory. Give this call a "
        "directory path, then retry.",
    FailureClass.IS_DIRECTORY.value:
        "The path points at a directory, not a file. Give this call a file "
        "path, then retry.",
    # File-target sibling of NOT_A_DIRECTORY -- the house style the AP-3
    # rewrites above and below were written to match.
    FailureClass.NOT_A_FILE.value:
        "The path points at a directory, not a file. Give this call a file "
        "path, then retry.",
    # Automatic cooldown after a prior denial -- nothing in the call can be
    # corrected, so the D7-compliant form states that without redirecting.
    FailureClass.SESSION_RECENTLY_DENIED.value:
        "A recent request for this access was denied and its cooldown has not "
        "elapsed. Repeating it now will fail again.",
    # AP-3/D6: selection failures ARE remediation-correctable -- the fix is to
    # re-issue THIS call with a name/action from what was already offered, which
    # is argument correction, not a redirect to somewhere the model must guess.
    FailureClass.UNSUPPORTED_ACTION.value:
        "This tool does not support that action. Re-issue the call with an "
        "action this tool declares, then retry.",
    FailureClass.UNKNOWN_TOOL.value:
        "No tool has that name. Re-issue the call with a tool name spelled "
        "exactly as in the provided tool list, then retry.",
    FailureClass.INVALID_JSON.value:
        "The tool arguments were not valid JSON. Re-emit the call with "
        "well-formed JSON.",
    FailureClass.INVALID_TOOL_ARGS.value:
        "The tool arguments failed validation. Check the parameter names and "
        "types, then retry with corrected arguments.",
    # AP-3/D6. Both previously pointed off-call ("verify the target",
    # "re-read the file"). Rewritten to say what must change in the call
    # itself; SYS-2 (30B-B9 rebuilt a file from memory and reported success) is
    # why "do not re-submit unchanged" is stated explicitly rather than implied.
    FailureClass.WRITE_FAILED.value:
        "The write failed and the resulting file state is uncertain. Do not "
        "re-submit the same call unchanged; establish the file's current "
        "content first, then send a corrected write.",
    FailureClass.WRITE_INTEGRITY_ERROR.value:
        "The file changed after this request was prepared, so it was not "
        "applied. Rebuild the call against the file's current content, then "
        "retry.",
    # Transient -- terminal_scope=none: a plain retry may succeed.
    FailureClass.S1_UNAVAILABLE.value:
        "The file service is temporarily unavailable; retry.",
    FailureClass.HUB_UNAVAILABLE.value:
        "The approval hub is temporarily unavailable; retry.",
    FailureClass.HASH_UNAVAILABLE.value:
        "The hash service is temporarily unavailable; retry.",
    FailureClass.TOOL_TIMEOUT.value:
        "The tool call timed out. Retry once; if it times out again, stop and "
        "report.",
    # Approval-timeout -- error but terminal_scope=task: terminal, no retry.
    FailureClass.APPROVAL_TIMEOUT.value:
        "The operator did not approve in time. Stop and report; this task "
        "cannot continue.",
    # --- Stale-safe edit surface (BL-084 AP-2 M4) ---------------------------
    #
    # These three are reason TOKENS, not FailureClass members (see
    # _ISSUE_TAXONOMY for why the enum stays closed). `canonical_remediation`
    # is keyed by string, so registering them here is what stops them serving
    # the UNKNOWN sentinel -- "Unexpected failure. Do not repeat the same
    # call" -- which is the opposite of the truth for all three: each has a
    # precise, correctable cause, and a stale base in particular is EXPECTED
    # under concurrency and must be retried, not abandoned.
    #
    # Each names the one thing that must change, in the house style: cause,
    # then the argument to correct.
    _fileops.STALE_BASE.name:
        "The file changed after you read it, so base_sha256 no longer matches "
        "and the edit was not applied. Read the file again and retry with the "
        "sha it reports.",
    _fileops.INVALID_RANGE.name:
        "The line range is outside the file. Lines are 1-based and both ends "
        "are inclusive; the refusal reports line_count. Correct start and end "
        "to sit within it, then retry.",
    _fileops.MIXED_NEWLINES.name:
        "The file mixes CRLF and LF line endings, so an edit cannot be written "
        "back without rewriting endings it did not touch. Normalize the file "
        "to one convention first, then retry.",
    # --- Governed Move surface (BL-084 AP-3, BL-084/D7) --------------------
    #
    # Same mechanism as the three edit tokens above: keyed by the domain's own
    # declarations so the token has one source, and registered here so none of
    # them serves the UNKNOWN sentinel. Move's shape drives the wording: the
    # caller supplied TWO paths, so every string has to say which one to change,
    # and for the group that cannot be corrected at all it has to say that
    # plainly instead of suggesting a path edit that will fail identically.
    _fileops.SOURCE_IS_DESTINATION.name:
        "Source and destination are the same file, so there is nothing to "
        "move. Give a destination_path that names a different file, then "
        "retry.",
    _fileops.DESTINATION_PARENT_MISSING.name:
        "The destination's parent directory does not exist and this call does "
        "not create one. Give a destination_path inside an existing directory, "
        "then retry.",
    _fileops.DESTINATION_EXISTS.name:
        "A file already exists at the destination and overwrite was not set. "
        "Either give an unused destination_path or set overwrite=true to "
        "replace it, then retry.",
    _fileops.DESTINATION_APPEARED.name:
        "A file appeared at the destination after this move was prepared, so "
        "nothing was overwritten. Choose a different destination_path, or set "
        "overwrite=true to replace what is now there.",
    _fileops.DESTINATION_CHANGED.name:
        "The destination is no longer the file this move was approved to "
        "replace, so it was not applied. Establish what is at the destination "
        "now and send the move again against that state.",
    _fileops.SOURCE_CHANGED.name:
        "The source is no longer the file this move was prepared for, so it "
        "was not applied. Establish the source's current state and send the "
        "move again against it.",
    _fileops.CROSS_DEVICE.name:
        "Source and destination are on different volumes and this call moves "
        "files only within one. Give a destination_path on the same volume as "
        "the source, then retry.",
    _fileops.SYMLINK_ENDPOINT.name:
        "The refusal names an endpoint whose own last path component is a "
        "symlink or junction, which this call will not move. Name that "
        "endpoint's real path instead, then retry.",
    _fileops.UNSUPPORTED_PLATFORM.name:
        "This operation runs on Windows only and the host is not Windows. "
        "Stop and report; no argument change will make it succeed.",
    _fileops.ENDPOINT_PERMISSION_DENIED.name:
        "The endpoint named in the refusal denied the operation on permission "
        "grounds. Nothing in the arguments can grant it; use a path you may "
        "write, or stop and report.",
    _fileops.ENDPOINT_SHARING_VIOLATION.name:
        "The endpoint named in the refusal is held open by another process, "
        "so it cannot be moved right now. Your arguments are correct; retry "
        "once, and stop and report if it recurs.",
    # Sentinel -- one corrective attempt, then stop.
    FailureClass.UNKNOWN.value:
        "Unexpected failure. Do not repeat the same call; adjust the arguments "
        "once, then stop if it recurs.",
}


def canonical_remediation(failure_class: str) -> str:
    """Single-source failure_class -> model-facing remediation projection.
    Total over the closed taxonomy; an unmapped class falls back to
    the UNKNOWN guidance (fail-closed, never empty), matching the decode
    layer's UNKNOWN resolution. Both render paths (reject + wire-decode)
    consume this; neither holds its own prose."""
    return _REMEDIATION.get(failure_class, _REMEDIATION[FailureClass.UNKNOWN.value])


def has_canonical_remediation(key: str) -> bool:
    """True when `key` has its own authored remediation in the SSOT.

    `key` is a FailureClass value OR a declared reason token -- `_REMEDIATION`
    is keyed by string precisely so a token can register prose the closed
    taxonomy has no member for. A caller that wants token-specific guidance
    asks this FIRST and falls back to the class, because
    `canonical_remediation` is total: handed an unregistered token it answers
    with the UNKNOWN sentinel ("Unexpected failure. Do not repeat the same
    call"), which for a correctable refusal is worse than the class text it
    replaced.
    """
    return key in _REMEDIATION


# Denied-branch reason token -> canonical FailureClass. The S1 AccessService
# collapses resolver codes into stable reason strings (sometimes prefixed
# "<token>: <detail>"). Single source for two consumers: the M2 OperationRouter
# (producer; sets failure_class on a denied RoutedReadResult) and the S5
# tool_decode reason-decode fallback. Keys are wire reason tokens, not enum
# members; values reference the canonical FailureClass directly (membership by
# construction -- no string-literal guard needed).
BASE_DENIED_REASON_FAILURE_CLASS_MAP: dict[str, str] = {
    "workspace_boundary_violation": FailureClass.WORKSPACE_BOUNDARY_VIOLATION.value,
    "outside_client_root": FailureClass.WORKSPACE_BOUNDARY_VIOLATION.value,
    "file_not_found": FailureClass.FILE_NOT_FOUND.value,
    "invalid_path": FailureClass.INVALID_PATH.value,
    "workspace_root_invalid": FailureClass.CLIENT_ROOT_UNVERIFIABLE.value,
    "path_validation_error": FailureClass.PATH_VALIDATION_ERROR.value,
    "is_directory": FailureClass.IS_DIRECTORY.value,
    "not_a_directory": FailureClass.NOT_A_DIRECTORY.value,
    "not_a_file": FailureClass.NOT_A_FILE.value,
    "path_not_found": FailureClass.PATH_NOT_FOUND.value,
    "session_request_recently_denied": FailureClass.SESSION_RECENTLY_DENIED.value,
    # BL-165 OD3: the capability gate's grant refusal.
    "cluster_not_granted": FailureClass.CAPABILITY_NOT_GRANTED.value,
}


def reason_key(reason: str | None) -> str:
    """Normalize a denied reason to its mapping key: the token before the
    first ":", stripped. Empty string for a missing reason."""
    if not reason:
        return ""
    return reason.split(":", 1)[0].strip()


def failure_class_for_denied_reason(reason: str | None) -> str | None:
    """Map a denied-branch reason to its canonical failure_class string, or
    None when the reason is unmapped or missing. None tells the producer to
    omit the wire field. Two distinct families deliberately stay unmapped here:
    identity/Gate-0a reasons (e.g. unknown_client), which BL-062 owns; and
    no_active_session_pending_approval, which is an in-progress workflow state
    (a fresh session request awaiting approval), not a failure -- it routes to
    the Signals axis, never to a failure_class. Deliberate contrast to the
    decode-layer fallback, which maps an unmapped reason to UNKNOWN because the
    worker must always resolve a class."""
    return BASE_DENIED_REASON_FAILURE_CLASS_MAP.get(reason_key(reason))


# Wire failure token -> (issue.code, issue.class). Additive projection: the raw
# failure_class/reason on the wire are UNCHANGED (the M2 wire renderer keeps
# them via WireResult.failure_class); this only enriches the neutral Issue DTO's
# `code` (precise, dot-namespaced) and `class` (coarse, for consumer control
# flow) fields. Keyed by the wire string -- a FailureClass value, a denied
# reason token (e.g. "operator_rejected", which is also OPERATOR_REJECTED's
# value; both resolve here by construction), a router-local class outside the
# enum (edit_*), or the ConfirmationHub domain/integrity recovery-hint literal
# that leaks onto the EC wire via _route_poll_hub 'failed'. Anything unmapped
# falls back to ("system.<token>", "system") -- fail-open to a stable namespaced
# code, never empty (mirrors canonical_remediation's UNKNOWN fallback).
_ISSUE_TAXONOMY: dict[str, tuple[str, str]] = {
    # Reject / governance family.
    FailureClass.OPERATOR_REJECTED.value: ("approval.rejected", "approval"),
    FailureClass.CLIENT_ROOT_CHANGED.value: ("access.client_root_changed", "access"),
    FailureClass.CLIENT_ROOT_UNVERIFIABLE.value: ("access.client_root_unverifiable", "access"),
    FailureClass.REJECTED_WORKSPACE_CHANGE.value: ("access.workspace_changed", "access"),
    FailureClass.OWNERSHIP_VIOLATION.value: ("access.ownership_violation", "access"),
    FailureClass.WORKSPACE_BOUNDARY_VIOLATION.value: ("path.outside_workspace", "access"),
    FailureClass.CAPABILITY_NOT_GRANTED.value: ("access.capability_not_granted", "access"),
    # Not-found.
    FailureClass.FILE_NOT_FOUND.value: ("file.not_found", "not_found"),
    FailureClass.PATH_NOT_FOUND.value: ("path.not_found", "not_found"),
    # Path / target-type / input errors.
    FailureClass.PATH_VALIDATION_ERROR.value: ("path.validation_error", "input"),
    FailureClass.INVALID_PATH.value: ("path.invalid", "input"),
    FailureClass.NOT_A_DIRECTORY.value: ("path.not_directory", "target"),
    FailureClass.IS_DIRECTORY.value: ("path.is_directory", "target"),
    FailureClass.NOT_A_FILE.value: ("path.not_file", "target"),
    FailureClass.SESSION_RECENTLY_DENIED.value: ("session.recently_denied", "session"),
    FailureClass.UNSUPPORTED_ACTION.value: ("system.unsupported_action", "input"),
    FailureClass.UNKNOWN_TOOL.value: ("system.unknown_tool", "input"),
    FailureClass.INVALID_JSON.value: ("system.invalid_json", "input"),
    FailureClass.INVALID_TOOL_ARGS.value: ("system.invalid_tool_args", "input"),
    # Write / edit family.
    FailureClass.WRITE_FAILED.value: ("file.write_failed", "write"),
    FailureClass.WRITE_INTEGRITY_ERROR.value: ("file.write_integrity", "write"),
    # Transient.
    FailureClass.S1_UNAVAILABLE.value: ("system.s1_unavailable", "transient"),
    FailureClass.HUB_UNAVAILABLE.value: ("system.hub_unavailable", "transient"),
    FailureClass.HASH_UNAVAILABLE.value: ("system.hash_unavailable", "transient"),
    FailureClass.TOOL_TIMEOUT.value: ("system.tool_timeout", "transient"),
    # Approval-timeout + sentinel.
    FailureClass.APPROVAL_TIMEOUT.value: ("approval.timeout", "approval"),
    FailureClass.UNKNOWN.value: ("system.unknown", "system"),
    # --- Router-local edit-write classes (M2 operation_router _FC_ constants
    # outside the enum): explicit, not the generic fallback. ---
    "edit_invalid": ("file.edit_invalid", "write"),
    "edit_validation_failed": ("file.edit_validation_failed", "write"),
    # --- Stale-safe edit-surface reasons (BL-084 AP-1 M6), declared in
    # contracts.domains.fileops and keyed here by identity, not re-typed.
    # Registered as TOKENS, not FailureClass members, for the same reason the
    # edit_* pair above is: the enum is closed and every member of it must be
    # covered by MK's worker_policy loop-control table, so promoting one of these
    # is a governance change. Without these three entries they would still
    # resolve -- to the ("system.<token>", "system") fallback, which would file a
    # stale base and a bad line range under "system" and hide both from the write
    # and input families the consumers actually branch on. ---
    _fileops.STALE_BASE.name: ("file.stale_base", "write"),
    _fileops.INVALID_RANGE.name: ("file.invalid_range", "input"),
    _fileops.MIXED_NEWLINES.name: ("file.mixed_newlines", "target"),
    # --- Governed Move reasons (BL-084 AP-3), keyed by identity from the same
    # domain declaration. Classed by what a consumer must DO, which is why they
    # do not all land in one family: the two-path INPUT mistakes, the drift
    # group that is a WRITE refusal, a TARGET-shape rejection, and the one
    # SYSTEM condition no call can correct. ---
    _fileops.SOURCE_IS_DESTINATION.name: ("file.source_is_destination", "input"),
    _fileops.DESTINATION_PARENT_MISSING.name: ("path.destination_parent_missing", "not_found"),
    _fileops.DESTINATION_EXISTS.name: ("file.destination_exists", "target"),
    _fileops.DESTINATION_APPEARED.name: ("file.destination_appeared", "write"),
    _fileops.DESTINATION_CHANGED.name: ("file.destination_changed", "write"),
    _fileops.SOURCE_CHANGED.name: ("file.source_changed", "write"),
    _fileops.CROSS_DEVICE.name: ("file.cross_device", "input"),
    _fileops.SYMLINK_ENDPOINT.name: ("path.symlink_endpoint", "target"),
    # Deliberately identical to what the fallback would produce. Registered
    # anyway: a host condition no call can correct IS a system issue, and an
    # explicit row records that as the decision rather than leaving it to look
    # like a token nobody classified.
    _fileops.UNSUPPORTED_PLATFORM.name: ("system.unsupported_platform", "system"),
    _fileops.ENDPOINT_PERMISSION_DENIED.name: ("file.permission_denied", "write"),
    _fileops.ENDPOINT_SHARING_VIOLATION.name: ("file.sharing_violation", "write"),
    # --- ConfirmationHub 2-value recovery-hint literal (operation_result.py)
    # that leaks onto the EC wire via _route_poll_hub 'failed' (Part D finding):
    # mapped explicitly to the write family, NOT the generic fallback. ---
    "domain": ("file.write_failed", "write"),
    "integrity": ("file.write_integrity", "write"),
}


def issue_code_and_class(token: str) -> tuple[str, str]:
    """Project a wire failure token (a FailureClass value, a denied reason
    token, a router-local edit_* class, or the ConfirmationHub domain/integrity
    leak value) to its (issue.code, issue.class). Additive -- does NOT touch the
    raw failure_class/reason on the wire. Unmapped tokens fall back to a stable
    namespaced ("system.<token>", "system"), never empty (fail-open, mirroring
    canonical_remediation's UNKNOWN fallback). Covers the router non-enum edit_*
    classes and the Hub domain/integrity leak explicitly."""
    return _ISSUE_TAXONOMY.get(token, (f"system.{token}", "system"))


# ---------------------------------------------------------------------------
# Per-projection failure EMISSION POLICY (BL-122 AP-6)
# ---------------------------------------------------------------------------
#
# What each model-facing projection puts in a failure body. Before AP-6 this
# was a wiring accident rather than a decision: the worker imported
# canonical_remediation and the MCP adapter never did, so the two channels
# disagreed with nothing recording that they should. The policy makes the
# difference explicit and the renderers read it, so changing what a channel
# emits is an edit to a declaration, not to a render path.
#
# Deliberately NOT in facet_model: that meta-model owns INPUT schemas (what a
# caller may send). Failure emission is an OUTPUT concern and belongs to the
# failure contract (D4 ownership ruling).
#
# The machine layer is two-tier and stays that way:
#   failure_class -- coarse, closed, every channel, budget/control-flow key.
#   issue.code    -- fine, dot-namespaced, where a projection opts in.
# `reason` is neither: it is variable diagnostic detail (free-form, sometimes
# "<token>: <detail>"), and NOTHING may treat it as normative. Consumers key on
# failure_class or issue.code; reason is for humans and logs.

MCP_PROJECTION = "mcp"
WORKER_PROJECTION = "worker"
FAILURE_PROJECTIONS: tuple[str, ...] = (MCP_PROJECTION, WORKER_PROJECTION)

# D7 constraint on every remediation string, old and new. The model reads these
# on a failed turn; a string that points elsewhere invites a speculative call
# the failure gives it no basis for.
D7_REMEDIATION_CONSTRAINT = (
    "Short, ASCII, model-safe. Describes ONLY how to correct THIS call's own "
    "arguments (or that it cannot be corrected). Never names another tool and "
    "never suggests a follow-up call."
)

# The remediation strings that do NOT satisfy D7: each names another tool or
# asks for a follow-up call.
#
# EMPTY since AP-3 (BL-123 D6). It held seven strings audited in AP-6 and
# quarantined rather than reworded under time pressure -- file_not_found,
# not_a_directory, is_directory, unsupported_action, unknown_tool,
# write_failed, write_integrity_error. All seven were rewritten to the
# not_a_file house style (named cause + the one argument change that fixes
# THIS call), so all seven left the list in one step. D6 makes this ratchet
# shrink-only: a string may leave by being fixed, none may be added.
#
# This set is BOTH the audit result and the MCP suppression list (PL ruling,
# AP-6 addendum option C), deliberately: reword a string to comply, delete it
# from here, and its MCP remediation switches on with no other edit. Emptying
# it therefore RESTORES remediation on the MCP channel for all seven classes --
# the "restored MCP remediation guidance" the BL-123 concept names as an
# expected effect. The ratchet in the tests holds the two meanings together.
D7_NONCOMPLIANT_CLASSES: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class FailureEmissionPolicy:
    """What one projection emits in a failure body.

    `emit_failure_class` is True everywhere -- the coarse class is the control
    -flow key every channel needs -- but it is declared rather than assumed so
    the policy is a complete statement of the body, not a diff against one.
    """

    projection: str
    emit_failure_class: bool
    emit_issue_code: bool
    emit_remediation: bool
    remediation_constraint: str
    note: str
    # Classes for which this projection emits NO remediation even though
    # emit_remediation is True. A per-class carve-out, not a second switch:
    # `emit_remediation` says whether the channel carries remediation at all;
    # this says which classes are held back from it.
    remediation_suppressed_classes: frozenset[str] = frozenset()


_FAILURE_EMISSION_POLICY: dict[str, FailureEmissionPolicy] = {
    MCP_PROJECTION: FailureEmissionPolicy(
        projection=MCP_PROJECTION,
        emit_failure_class=True,
        emit_issue_code=True,
        emit_remediation=True,
        remediation_constraint=D7_REMEDIATION_CONSTRAINT,
        note=(
            "D7 = YES, constrained. Remediation is new on this channel (AP-6); "
            "issue.code is new on ANY channel -- it was computed and then "
            "dropped at the surface projection, so MCP is its first emitter. "
            "The 7-class suppression (PL option C) is GONE as of BL-123 AP-3: "
            "all seven were rewritten to comply, D7_NONCOMPLIANT_CLASSES is "
            "empty, and this channel now emits remediation for every class."
        ),
        remediation_suppressed_classes=D7_NONCOMPLIANT_CLASSES,
    ),
    WORKER_PROJECTION: FailureEmissionPolicy(
        projection=WORKER_PROJECTION,
        emit_failure_class=True,
        emit_issue_code=False,
        emit_remediation=True,
        remediation_constraint=D7_REMEDIATION_CONSTRAINT,
        note=(
            "Unchanged behaviour, now declared: the worker already emitted "
            "remediation via canonical_remediation. issue.code stays off -- the "
            "worker keys its budgets on failure_class, and adding a second "
            "identifier it does not consume would be surface without a "
            "consumer. No class is suppressed: the D7-noncompliant strings "
            "already ship here, and withholding them now would move a wire "
            "that has consumers, trading a prose defect for a behaviour change."
        ),
        remediation_suppressed_classes=frozenset(),
    ),
}


def failure_emission_policy(projection: str) -> FailureEmissionPolicy:
    """The emission policy for one projection. Unknown -> ValueError.

    Fail-closed: a renderer naming a projection that has no declared policy is
    a wiring bug, and must not silently fall back to emitting everything (or
    nothing).
    """
    try:
        return _FAILURE_EMISSION_POLICY[projection]
    except KeyError:
        raise ValueError(
            f"unknown failure projection {projection!r}; declared: "
            f"{list(_FAILURE_EMISSION_POLICY)}"
        ) from None


def remediation_for(projection: str, failure_class: str) -> str | None:
    """The remediation this projection emits for a class, or None when it emits
    none -- either because the channel carries no remediation at all, or
    because this class is suppressed on it (see
    `remediation_suppressed_classes`). Read at call time so the policy is live,
    not baked in at import."""
    policy = failure_emission_policy(projection)
    if not policy.emit_remediation:
        return None
    if failure_class in policy.remediation_suppressed_classes:
        return None
    return canonical_remediation(failure_class)


def issue_code_for(projection: str, token: str) -> str | None:
    """The issue.code this projection emits for a wire token, or None if its
    policy says it emits none."""
    if not failure_emission_policy(projection).emit_issue_code:
        return None
    return issue_code_and_class(token)[0]
