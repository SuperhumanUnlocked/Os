"""The transport-difference register (BL-165 AP-6, AC5): every way the MCP,
HTTP and Worker channels answer the same capability differently, and what
the system says about it.

The rows are the WO-0-B inventory (R1-R34, recorded at 7aaec2d6), carried
here as the one durable copy. Each has exactly one status:

* ``CLOSED``   -- the difference is gone; ``description`` names the AP that
  closed it. A ``test_ref`` proves the closed state where one exists.
* ``INHERENT`` -- a property of the transport, kept on purpose; pinned by
  ``test_ref``.
* ``DEBT``     -- known and owned (``owner`` = the backlog item that decides
  it); today's behaviour pinned by ``test_ref`` so it cannot drift unseen.

``test_ref`` is a pytest node id relative to the repository root
(``path::name`` or ``path::Class::name``). The register test resolves every
one against the tree. A pinning test documents a row's behaviour; it never
changes its status.

A dumb declaration: stdlib only, no imports from MK, M2, the file service or
the Worker -- those are what the tests measure.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Optional

Status = Literal["CLOSED", "INHERENT", "DEBT"]
STATUSES: tuple[str, ...] = ("CLOSED", "INHERENT", "DEBT")

# The seven WO-0-B dimensions.
DIMENSIONS: tuple[str, ...] = (
    "tool_set",
    "identity",
    "pre_routing",
    "error_envelope",
    "result_envelope",
    "pending",
    "poll",
)


@dataclass(frozen=True, slots=True)
class Difference:
    """One register row."""

    id: str
    dimension: str
    description: str
    status: Status
    owner: Optional[str] = None
    test_ref: Optional[str] = None

    def __post_init__(self) -> None:
        if self.status not in STATUSES:
            raise ValueError(f"{self.id}: status {self.status!r} not in {STATUSES}")
        if self.dimension not in DIMENSIONS:
            raise ValueError(f"{self.id}: dimension {self.dimension!r} not in {DIMENSIONS}")
        if not self.description.strip():
            raise ValueError(f"{self.id}: empty description")
        if self.status in ("INHERENT", "DEBT") and not self.test_ref:
            raise ValueError(f"{self.id}: {self.status} needs a test_ref")
        if self.status == "DEBT" and not self.owner:
            raise ValueError(f"{self.id}: DEBT needs an owner")
        if self.status != "DEBT" and self.owner is not None:
            raise ValueError(f"{self.id}: only a DEBT row has an owner")

    @property
    def proof_id(self) -> str:
        """The row's stable product proof id; derived, so it cannot drift from ``id``."""
        return f"EC.contracts.{self.id}"

    @property
    def proposed_roles(self) -> tuple[str, ...]:
        return PROPOSED_ROLES[self.id]


# Product proposals only (Amendment v0.3); DevInfra decides which role a gate
# requires. WIRING where two channels must agree, NON_VACUITY where a row
# guards against an empty tool inventory, ORACLE for a single-channel pin.
_WIRING = ("R1", "R2", "R3", "R5", "R14", "R15", "R20", "R22", "R23", "R24", "R30", "R31", "R32", "R34")
PROPOSED_ROLES: dict[str, tuple[str, ...]] = {
    f"R{n}": ("WIRING",) if f"R{n}" in _WIRING else ("NON_VACUITY",) if n == 8 else ("ORACLE",)
    for n in range(1, 35)
}

# The register's own proof: a register whose refs dangle proves nothing.
REGISTER_COMPLETENESS: dict[str, object] = {
    "proof_id": "EC.contracts.transport_register.complete",
    "property": "Every register test_ref resolves to a test node and every CLOSED row names the AP that closed it.",
    "owner": "EC.Contracts",
    "world": "root",
    "evidence_associations": (
        "Gepetto/EC/contracts/tests/test_transport_register.py::test_every_test_ref_resolves_to_a_test_node",
        "Gepetto/EC/contracts/tests/test_transport_register.py::test_every_closed_row_names_the_ap_that_closed_it",
    ),
    "proposed_roles": ("NON_VACUITY",),
}


_PINS = "Gepetto/EC/contracts/tests/test_transport_pins.py::"
_FS = "Gepetto/EC/file_service/tests/"
_WB = "Gepetto/EC/workerbee/tests/"
_PARITY = "Gepetto/EC/contracts/tests/test_adapter_parity.py::"
_MOVE = _FS + "test_bl084_ap3_move_channels.py::TestChannelParity::"
_EDIT = _FS + "test_bl084_ap2_edit_result_shape.py::TestHttpEditResultShape::"


TRANSPORT_DIFFERENCES: tuple[Difference, ...] = (
    # --- A. tool set offered per channel ---------------------------------
    Difference(
        "R1", "tool_set",
        "Tool inventory per channel: MCP registers the client's projection of the "
        "17 MCP tools (access_poll included) at spawn; HTTP generates one route per "
        "tool with an http_endpoint (16, no access_poll); the Worker sees its "
        "per-task projection of the 16 WORKER tools.",
        "INHERENT", test_ref=_PARITY + "test_mcp_registered_tools_match_catalog",
    ),
    Difference(
        "R2", "tool_set",
        "HTTP is not a catalog channel: `channels` holds WORKER and MCP only, and "
        "HTTP exposure derives from `http_endpoint`.",
        "INHERENT", test_ref=_PARITY + "test_http_fileops_routes_match_catalog_endpoints",
    ),
    Difference(
        "R3", "tool_set",
        "Visibility vs admission (the Worker dispatched any catalog tool, MCP and "
        "HTTP had no per-client filter). Closed in BL-165 AP-3 (aeff2910, the "
        "capability gate decides every call) and AP-4 (54dd8462, every projection "
        "from the resolved set): a call outside the client's grants is denied "
        "cluster_not_granted on MCP, HTTP and Worker.",
        "CLOSED",
        test_ref="Gepetto/EC/contracts/tests/test_module_admission.py::"
        "test_b_without_the_grant_every_channel_is_denied_and_nothing_runs",
    ),
    Difference(
        "R4", "tool_set",
        "access_tree.exclude_patterns and access_search_content.context_lines are "
        "MCP tool parameters and HTTP request fields, but not in the Worker schema.",
        "INHERENT",
        test_ref=_PINS + "test_r4_http_takes_the_mcp_extra_params_the_worker_schema_omits",
    ),
    Difference(
        "R5", "tool_set",
        "The Worker forwards the model's raw arguments to HTTP ({**arguments, "
        "client_id}), so an argument outside its schema that HTTP accepts (R4) is "
        "honoured.",
        "INHERENT", test_ref=_PINS + "test_r5_worker_forwards_arguments_verbatim_to_http",
    ),
    Difference(
        "R6", "tool_set",
        "Unknown extra argument: the HTTP request models ignore it and the call "
        "succeeds; MCP refuses the call (pydantic unexpected_keyword_argument "
        "tool error). The pre-routing rejection taxonomy is BL-106's.",
        "DEBT", owner="BL-106",
        test_ref=_PINS + "test_r6_unknown_argument_http_drops_mcp_refuses",
    ),
    # --- B. identity intake ----------------------------------------------
    Difference(
        "R7", "identity",
        "Client id source: MCP from the process env (external clients also present "
        "ACCESS_ADAPTER_ANCHOR); HTTP from X-Access-Client-Id / X-Client-Id or the "
        "body, resolved against the peer IP; the Worker is fixed internal_2, sent "
        "as header and body over HTTP.",
        "INHERENT",
        test_ref=_FS + "test_mcp_governance.py::TestMCPAnchorResolution::"
        "test_matching_anchor_resolves",
    ),
    Difference(
        "R8", "identity",
        "Identity is bound once per process on MCP (anchor at spawn; the tool list "
        "is the spawn snapshot, refreshed when the client reconnects) and per "
        "request on HTTP and the Worker. Grants and slot viability are re-read on "
        "every call on every channel: each registered MCP tool, the explicit "
        "access_edit / access_read_multi / access_poll included, reaches the "
        "capability gate's precheck.",
        "INHERENT", test_ref=_PINS + "test_r8_every_registered_mcp_tool_reaches_the_precheck",
    ),
    # --- C. pre-routing rejections ---------------------------------------
    Difference(
        "R9", "pre_routing",
        "Identity / peer failures sit outside the routed taxonomy: HTTP answers "
        "400 MissingClientId, 403 'IP <ip> not in allowlist', 403 'client address "
        "unavailable', 403 identity mismatch / not resolved; MCP fails at start; "
        "the Worker decodes those 403s as unknown.",
        "DEBT", owner="BL-106",
        test_ref=_PINS + "test_r9_pre_routing_identity_bodies",
    ),
    Difference(
        "R10", "pre_routing",
        "Argument validation shape: MCP raises the pydantic ValidationError of its "
        "call model (a tool-call error), HTTP answers FastAPI 422 {detail}, the "
        "Worker decodes the 422 to invalid_tool_args.",
        "INHERENT",
        test_ref=_FS + "test_bounds.py::TestQueryMinLength::"
        "test_mcp_rejects_empty_query",
    ),
    Difference(
        "R11", "pre_routing",
        "Empty `edits` list. Closed in BL-165 AP-6 (WO-6-B): EditRequest.edits "
        "has min_length=1, so HTTP rejects at the model as MCP rejects in the "
        "adapter; the router no longer sees an empty batch. Side effect: the HTTP "
        "422 body is FastAPI's `detail` (R10 shape) instead of the routed "
        "edit_invalid body, so the Worker decodes invalid_tool_args.",
        "CLOSED", test_ref=_PINS + "test_r11_empty_edit_batch_is_rejected_at_the_model",
    ),
    Difference(
        "R12", "pre_routing",
        "Unknown tool / malformed call: MCP refuses an undeclared name at "
        "registration and FastMCP answers an unregistered one 'Unknown tool'; "
        "HTTP 404; the Worker types UNKNOWN_TOOL, INVALID_JSON, 'HTTP 202 but no "
        "request_id' (unknown), TOOL_TIMEOUT, S1_UNAVAILABLE.",
        "DEBT", owner="BL-106",
        test_ref=_PINS + "test_r12_unknown_tool_and_202_without_request_id",
    ),
    Difference(
        "R13", "pre_routing",
        "Per-task write-op cap, Worker only: the loop enforces "
        "max_write_ops_per_task, a Worker-local default of 10; M2 sends no such "
        "limit (its dead reader retired in BL-165 AP-4, value unchanged). MCP and "
        "HTTP have no cap.",
        "INHERENT", test_ref=_PINS + "test_r13_write_cap_is_a_worker_local_default",
    ),
    # --- D. error / rejection envelope -----------------------------------
    Difference(
        "R14", "error_envelope",
        "issue_code and remediation are emitted by MCP only; the Worker composes "
        "remediation itself (issue_code off); HTTP emits neither.",
        "INHERENT", test_ref=_MOVE + "test_destination_exists_is_the_same_refusal_on_both",
    ),
    Difference(
        "R15", "error_envelope",
        "A declared refusal token in a denied body stays `reason` on MCP and HTTP "
        "(no failure_class); the Worker maps it through the governed reason_map.",
        "INHERENT", test_ref=_MOVE + "test_a_refusal_carries_its_remediation_to_the_model",
    ),
    Difference(
        "R16", "error_envelope",
        "Routed-error status carrier: MCP in the body only; HTTP adds a status "
        "from one table for file and capability routes (REFUSAL_HTTP_STATUS, "
        "unmapped = 500; stale_base / mixed_newlines 409 and invalid_range 422 "
        "since BL-165 AP-6, F165-07, before 500); the Worker decodes the class "
        "from the body, so its view changed only in the message prefix "
        "(`HTTP 409:` / `HTTP 422:` for `HTTP 500:`).",
        "INHERENT", test_ref=_PINS + "test_r16_one_refusal_status_table",
    ),
    Difference(
        "R17", "error_envelope",
        "Write-path error `reason`. Closed in BL-165 AP-6 (WO-6-B): an HTTP error "
        "body always carries `reason`, with MCP's default (the router's reason, "
        "else the failure class, else operation_failed).",
        "CLOSED", test_ref=_PINS + "test_r17_http_error_body_always_carries_a_reason",
    ),
    Difference(
        "R18", "error_envelope",
        "Audit diagnostics are dropped from requester bodies by default (MCP "
        "restores them under GEPETTO_MCP_DEBUG). Closed in BL-165 AP-6 (WO-6-B): "
        "the HTTP access_edit dry-run body passes the same audit filter.",
        "CLOSED", test_ref=_PINS + "test_r18_http_edit_dry_run_body_has_no_audit_keys",
    ),
    Difference(
        "R19", "error_envelope",
        "A test named for remediation asserted only class and line count (an "
        "observation, consistent with R14). Closed in BL-165 AP-6 (WO-6-B) by "
        "the rename; the test also pins the 422.",
        "CLOSED",
        test_ref=_FS + "test_bl084_ap1_dispatch_and_wire.py::TestHttpEditRangeParity::"
        "test_invalid_range_on_http_carries_line_count",
    ),
    # --- E. result envelope and reduction --------------------------------
    Difference(
        "R20", "result_envelope",
        "The producer's `reduction` object passes through MCP and HTTP inside the "
        "body; the Worker consumes it into envelope fields and a continuation "
        "hint and never forwards it.",
        "INHERENT",
        test_ref=_WB + "test_bl084_apx2_worker_parity.py::TestWorkerCarriesToolReduction::"
        "test_the_tool_event_heads_the_chain",
    ),
    Difference(
        "R21", "result_envelope",
        "Character budget: Worker only (max_single_tool_result_chars); no adapter "
        "budget on MCP or HTTP.",
        "INHERENT",
        test_ref=_WB + "test_structural_truncation.py::TestB1Regression::"
        "test_budget_is_respected",
    ),
    Difference(
        "R22", "result_envelope",
        "`path` in single-read success bodies (MCP injected it, HTTP did not). "
        "Closed in BL-165 AP-6 (WO-6-B/6-C): the router sets the requested path "
        "on every single-read result (access_read, _preview, _tail, _range), so "
        "both adapters render it from one source; the MCP body is unchanged and "
        "the D0 HTTP access_read row was re-recorded with `path` added (PL E-1).",
        "CLOSED", test_ref=_PINS + "test_r22_http_single_reads_echo_the_requested_path",
    ),
    Difference(
        "R23", "result_envelope",
        "access_edit dry-run count key: MCP renames edits_applied to "
        "edits_preview; HTTP keeps edits_applied and adds dry_run: true.",
        "INHERENT", test_ref=_EDIT + "test_http_and_mcp_agree_on_the_dry_run_field_set",
    ),
    Difference(
        "R24", "result_envelope",
        "Success envelope: the same status-keyed body on MCP and HTTP (HTTP adds "
        "the 200); the Worker builds its typed envelope from the HTTP body.",
        "INHERENT", test_ref=_MOVE + "test_success_bodies_are_identical",
    ),
    Difference(
        "R25", "result_envelope",
        "access_read_multi whole-batch rejection: MCP returns the preflight body as "
        "the tool result; HTTP sends it with 413.",
        "INHERENT",
        test_ref=_FS + "test_http_adapter.py::TestHTTPAdapter::"
        "test_read_multi_full_batch_ceiling_rejected",
    ),
    # --- F. pending confirmation / session / dry_run ---------------------
    Difference(
        "R26", "pending",
        "Write pending_confirmation: MCP polls server-side up to 5 s; HTTP answers "
        "202 at once; the Worker polls /ops/pending every 5 s up to 45 s.",
        "INHERENT",
        test_ref=_FS + "test_mcp_governance.py::TestMCPPolling::"
        "test_fast_path_timeout_returns_pending_with_request_kind",
    ),
    Difference(
        "R27", "pending",
        "Read session_required: MCP fast-path polls the session anchor; HTTP "
        "answers 202; the Worker polls every 5 s up to 180 s, then re-issues once.",
        "INHERENT",
        test_ref=_WB + "test_approval_polling.py::TestWritePollConstants::test_poll_interval",
    ),
    Difference(
        "R28", "pending",
        "Retry hints: MCP pending bodies carry retry_after_seconds 3 (read) / 5 "
        "(write); HTTP adds none; the Worker's poll intervals are internal.",
        "INHERENT", test_ref=_PINS + "test_r28_mcp_retry_hints_are_3_and_5",
    ),
    Difference(
        "R29", "pending",
        "MCP adds approval_outcome (approved / rejected) to a fast-path terminal "
        "body; HTTP callers poll /ops/pending separately.",
        "INHERENT",
        test_ref=_FS + "test_mcp_governance.py::TestFastPathTerminalApprovalOutcome::"
        "test_rejected_overrides_pending_approval_outcome",
    ),
    Difference(
        "R30", "pending",
        "access_edit dry_run is routed as the read action edit_dry_run on both "
        "adapters (shape differences: R18, R23).",
        "INHERENT",
        test_ref=_EDIT + "test_dry_run_carries_the_shaped_fields_and_no_content_after",
    ),
    Difference(
        "R31", "pending",
        "access_move / access_edit_range dry_run is in-band on the write route on "
        "every channel; the dry-run bodies are identical.",
        "INHERENT", test_ref=_MOVE + "test_dry_run_bodies_are_identical_and_move_nothing",
    ),
    # --- G. access_poll forms --------------------------------------------
    Difference(
        "R32", "poll",
        "access_poll is an MCP tool, two Ops GET routes on HTTP, and an internal "
        "blocking loop in the Worker (never model-visible).",
        "INHERENT", test_ref=_PARITY + "test_requester_poll_capability_named_and_bound",
    ),
    Difference(
        "R33", "poll",
        "Poll body idiom: MCP status-keyed plus meta; HTTP /ops/sessions/self/poll "
        "outcome-keyed (non-error states 200); /ops/pending/{id} a metadata DTO.",
        "INHERENT",
        test_ref=_FS + "test_ops_authz.py::TestRoutedPollToHttp::"
        "test_ownership_violation_is_403",
    ),
    Difference(
        "R34", "poll",
        "Session approval: MCP sets meta.repeat_original_call for the consumer to "
        "repeat; HTTP reports the outcome; the Worker re-issues the original call "
        "once, bounded.",
        "INHERENT",
        test_ref=_WB + "test_tool_executor.py::TestExecuteToolCallReadSessionReissue::"
        "test_approved_session_reissues_once_to_success",
    ),
)


def difference(row_id: str) -> Difference:
    """The register row ``row_id``. Unknown id -> KeyError."""
    for row in TRANSPORT_DIFFERENCES:
        if row.id == row_id:
            return row
    raise KeyError(row_id)


# --- Agreements -----------------------------------------------------------
# The other half of the channel story: where MCP, HTTP, the Worker and the
# declarations must say the SAME thing. Proof-record rows (the shape
# `proof_records.records_from_rows` loads), kept apart from the difference
# rows above because a difference is a status decision and an agreement is
# not. Associations are the tests that claim each agreement today.
_CT = "Gepetto/EC/contracts/tests/"
_FST = "Gepetto/EC/file_service/tests/"
_WBT = "Gepetto/EC/workerbee/tests/"

AGREEMENTS: tuple[dict[str, object], ...] = (
    {"proof_id": "S1.adapters.channel_behaviour",
     "property": "The MCP and HTTP adapters serve the same request behaviour: happy paths, limits and response shape.",
     "owner": "S1", "world": "root", "proposed_roles": ("ORACLE",),
     "evidence_associations": (_FST + "test_http_adapter.py::TestHTTPAdapter", _FST + "test_mcp_reads.py::TestMCPReads")},
    {"proof_id": "S1.mcp.dispatch_covers_manifest",
     "property": "The MCP dispatch map covers every manifest tool, and the canonical manifest baseline is complete.",
     "owner": "S1", "world": "root", "proposed_roles": ("NON_VACUITY",),
     "evidence_associations": (_FST + "test_mcp_manifest_pilot.py",
                               _FST + "test_mcp_manifest_pilot.py::test_dispatch_map_covers_every_manifest_tool")},
    {"proof_id": "S1.mcp.manifest_seam_parity",
     "property": "The manifest-driven MCP seam reaches the same governance approval cycle and read behaviour as "
                 "hand registration.",
     "owner": "S1", "world": "root", "proposed_roles": ("ORACLE", "WIRING"),
     "evidence_associations": (_FST + "test_mcp_manifest_pilot.py",
                               _FST + "test_mcp_manifest_pilot.py::TestWriteApproveThroughSeam",
                               _FST + "test_mcp_manifest_pilot.py::test_access_read_behavioral_parity_success_and_error")},
    {"proof_id": "EC.contracts.tool_catalog_membership",
     "property": "Tool names and channel membership agree between the canonical declarations and their Worker and "
                 "MCP consumers.",
     "owner": "EC.Contracts", "world": "root", "proposed_roles": ("ORACLE", "WIRING"),
     "evidence_associations": (_CT + "test_tool_catalog.py::TestChannelMembership",
                               _CT + "test_tool_catalog.py::TestWorkerProjection",
                               _WBT + "test_tool_schema.py::TestAllToolNames")},
    {"proof_id": "EC.workerbee.advertised_params_accepted",
     "property": "Every parameter the Worker advertises is accepted by its endpoint DTO, and every required DTO field "
                 "is advertised as required.",
     "owner": "EC.WorkerBee", "world": "root", "proposed_roles": ("ORACLE",),
     "evidence_associations": (_WBT + "test_tool_schema.py::TestToolSchemaEndpointContract",)},
    {"proof_id": "EC.workerbee.projection_frozen",
     "property": "The Worker's OpenAI tool projection cannot drift silently; a change is a declared projection change.",
     "owner": "EC.WorkerBee", "world": "root", "proposed_roles": ("WIRING",),
     "evidence_associations": (_WBT + "test_tool_schema.py::TestWorkerProjectionByteIdentical",)},
    {"proof_id": "EC.contracts.facet_conformance",
     "property": "Facet x tool x parameter x projection conformance is exhaustive, every hole is justified by "
                 "declared topology, and the matrix is not empty.",
     "owner": "EC.Contracts", "world": "root", "proposed_roles": ("WIRING", "NON_VACUITY"),
     "evidence_associations": (_CT + "test_conformance_matrix.py", _CT + "test_conformance_matrix.py::test_matrix_is_non_trivial")},
    {"proof_id": "EC.contracts.facet_single_source",
     "property": "Each enforced facet value has one authoritative site, proven per consuming layer.",
     "owner": "EC.Contracts", "world": "root", "proposed_roles": ("ORACLE", "WIRING"),
     "evidence_associations": (_CT + "test_runtime_alignment.py",)},
    {"proof_id": "EC.contracts.facet_omissions",
     "property": "Every facet omission states a reason, and every facet is accounted for on every projection.",
     "owner": "EC.Contracts", "world": "root", "proposed_roles": ("NON_VACUITY",),
     "evidence_associations": (_CT + "test_facet_model.py",)},
    {"proof_id": "S1.input_bounds_parity",
     "property": "Every canonical input bound is rejected by both transports for the same out-of-bound value.",
     "owner": "S1", "world": "root", "proposed_roles": ("ORACLE",),
     "evidence_associations": (_CT + "test_domain_fileops.py", _FST + "test_bounds.py::TestBoundsParity")},
    {"proof_id": "EC.contracts.capability_manifest_sync",
     "property": "The capability manifest and the M2 action registry describe the same actions.",
     "owner": "EC.Contracts", "world": "root", "proposed_roles": ("ORACLE", "WIRING"),
     "evidence_associations": (_CT + "test_capability_manifest.py",)},
    {"proof_id": "EC.contracts.schema_fingerprint",
     "property": "The schema fingerprint is stable on identical state and moves on any facet change.",
     "owner": "EC.Contracts", "world": "root", "proposed_roles": ("ORACLE", "NON_VACUITY"),
     "evidence_associations": (_FST + "test_schema_fingerprint.py",)},
    {"proof_id": "EC.contracts.failure_vocabulary_total",
     "property": "Every failure class resolves to a dot-namespaced code and a class, and every declared reason has "
                 "a taxonomy row.",
     "owner": "EC.Contracts", "world": "root", "proposed_roles": ("ORACLE", "NON_VACUITY"),
     "evidence_associations": (_CT + "test_tool_failure_contract.py::test_issue_code_and_class_pins_rulings",
                               _CT + "test_tool_failure_contract.py::test_issue_code_and_class_total_over_enum",
                               _CT + "test_tool_failure_contract.py::test_every_declared_reason_has_an_explicit_taxonomy_row")},
    {"proof_id": "S1.mcp.failure_emission",
     "property": "A denied MCP body carries class, code and remediation for every class; a success body is untouched.",
     "owner": "S1", "world": "root", "proposed_roles": ("ORACLE", "NON_VACUITY"),
     "evidence_associations": (_FST + "test_denied_failure_class.py",
                               _FST + "test_mcp_failure_emission.py::test_denied_body_carries_class_code_and_remediation",
                               _FST + "test_mcp_failure_emission.py::test_mcp_emits_remediation_for_every_class",
                               _FST + "test_mcp_failure_emission.py::test_success_body_is_untouched")},
    {"proof_id": "EC.workerbee.failure_decode",
     "property": "The Worker types a refusal identically from the wire and from a body-less path, and gives the "
                 "model a lean message with a retryable hint.",
     "owner": "EC.WorkerBee", "world": "root", "proposed_roles": ("ORACLE", "WIRING"),
     "evidence_associations": (_WBT + "test_tool_decode.py::test_decoded_from_class_parity_with_wire",
                               _WBT + "test_tool_result_projection.py::TestLeanErrorMessageAndRetryable")},
    {"proof_id": "EC.contracts.governance_diagnostics",
     "property": "Governance diagnostics have one typed field set, are kept for audit and left out of default "
                 "payloads, and their consumers use the DTO.",
     "owner": "EC.Contracts", "world": "root", "proposed_roles": ("ORACLE", "WIRING", "NON_VACUITY"),
     "evidence_associations": (_CT + "test_governance_diagnostics.py",
                               _CT + "test_governance_diagnostics.py::TestFieldSetMembership",
                               _CT + "test_governance_diagnostics.py::TestSSoTConsumersUseTheDto",
                               _FST + "test_mcp_governance.py::TestMCPGovernanceInit",
                               _FST + "test_mcp_governance.py::TestMCPResponseDiagnostics")},
    {"proof_id": "S1.access_decision_diagnostics",
     "property": "An AccessDecision carries the resolved path, the client workspace root and the path kind whenever "
                 "the resolver ran.",
     "owner": "S1", "world": "root", "proposed_roles": ("WIRING",),
     "evidence_associations": (_FST + "test_workspace_root_per_client.py::TestAccessDecisionDiagnostics",)},
    {"proof_id": "EC.contracts.legacy_exceptions_live",
     "property": "Every legacy-symbol exception is still needed.",
     "owner": "EC.Contracts", "world": "root", "proposed_roles": ("NON_VACUITY",),
     "evidence_associations": (_CT + "test_no_legacy_symbols.py::test_every_exception_is_still_needed",)},
)
