# BL-089 IST Audit — Governance-Diagnostic Absence States

**WO:** BL-089 / Phase A — IST Audit (READ-ONLY). Full inventory of absence
semantics for `approval_mode`, `approval_outcome`, `requested_path_kind`:
every legitimate `None`, why, and how `None` propagates to the wire.

**Disposition (2026-07-09):** BL-089 **dissolved** on the basis of this audit —
the premise (ambiguous bare `None` on the approval fields) is a phantom (F1);
the `None`/`NONE` distinction is consumer-inert (F5); no audit persistence
exists (§2). Doc-truth fixes applied to `access_service.py` (AccessDecision
docstring) and `governance_vocab.py` in the same commit. Residual taxonomy
findings (F3, F4) andocked at **BL-001** (Epoptis, audit-event contract).

**Scope note (verbatim from WO):** BL-086 typed the VALUES
(`Gepetto/EC/contracts/governance_vocab.py`, plain `Enum`, `.value` IS the wire
literal). `ApprovalMode.NONE` ("none") is deliberately distinct from Python
`None` (axis never ran). This audit feeds the enum-vs-`None` membership question.

**The three fields have different type shapes** (governance_diagnostics.py:87-89):

| Field | Type | Enum members (`.value`) | Absence value |
|-------|------|-------------------------|---------------|
| `requested_path_kind` | `Optional[RequestedPathKind]` | `absolute`, `relative` | `None` |
| `approval_mode` | `Optional[ApprovalMode]` | `none`, `auto`, `session`, `workflow` | `None` |
| `approval_outcome` | `Optional[ApprovalOutcome]` | `approved`, `denied`, `pending`, `rejected` | `None` |

---

## §1 Producer Matrix

**The single semantic source of every value is `AccessService.check_access`**
(access_service.py). It builds an `AccessDecision` carrying enum members (not
wire strings). The `.value` conversion happens exactly once, downstream, in
`GovernanceWrapper.to_diagnostics` (governance_diagnostics.py:110-142). Two
layers therefore produce absence: (A) the decision layer (enum member vs Python
`None` on the `AccessDecision`), and (B) the routed/wire layer (the whole
diagnostics dict present vs absent).

### A. Decision-layer producers — `access_service.py::check_access`

| file:line | field(s) | value emitted | trigger condition | absence cause |
|-----------|----------|---------------|-------------------|---------------|
| access_service.py:561-570 | `approval_mode`=`NONE`, `approval_outcome`=`DENIED`; `requested_path_kind`=**`None`** | enum / enum / `None` | action verb not in `VALID_ACTIONS` | resolver never ran — action rejected before any path work (identity/fence stage) |
| access_service.py:577-587 | `mode`=`NONE`, `outcome`=`DENIED`; `path_kind`=**`None`** | enum / enum / `None` | `client is None` (unknown_client) | identity-only failure — no client, no path resolution |
| access_service.py:588-599 | `mode`=`NONE`, `outcome`=`DENIED`; `path_kind`=**`None`** | enum / enum / `None` | `display_name is None` (unoccupied_slot) | identity-only failure |
| access_service.py:600-613 | `mode`=`NONE`, `outcome`=`DENIED`; `path_kind`=**`None`** | enum / enum / `None` | `workspace_root is None` (no_workspace_assigned) | identity resolved but no boundary → resolver still never ran |
| access_service.py:623-629 | `requested_path_kind`=`ABSOLUTE`/`RELATIVE` | enum | path shape computed once boundary exists; `except` → `RELATIVE` fallback | — (first site where `path_kind` is non-`None`) |
| access_service.py:633-649 | `path_kind`=enum, `mode`=`NONE`, `outcome`=`DENIED`; `resolved_path`=str **or `None`** | enum / enum / enum | `PathResolutionError` (boundary violation / bad root) | `resolved_path` `None` only when `resolution.resolved is None` |
| access_service.py:661-667 (`diagnostics` bundle) | `path_kind`=enum, `mode`=`NONE`, `outcome`=`DENIED` | enum ×3 | reused by every Step-0.5 denial below | — |
| access_service.py:674-694 | via `**diagnostics` → `mode`=`NONE`, `outcome`=`DENIED` | enum ×3 | read-family miss: `file_not_found` / `not_a_file` | denied before approval logic ran (`NONE`, not `None`) |
| access_service.py:696-716 | via `**diagnostics` | enum ×3 | list-family miss: `path_not_found` / `not_a_directory` | same |
| access_service.py:718-738 | via `**diagnostics` | enum ×3 | write-family miss: `file_not_found` / `not_a_file` | same |
| access_service.py:774-795 | `mode`=`WORKFLOW`, `outcome`=`DENIED` | enum / enum | `session_request_recently_denied` (grace window) | approval axis ran and refused |
| access_service.py:806-822 | `mode`=`WORKFLOW`, `outcome`=`PENDING` | enum / enum | `session_required` (fresh pending) | approval axis in flight |
| access_service.py:835-847 | `mode`=`AUTO`, `outcome`=`APPROVED` | enum / enum | write + `write_auto_approve` | — |
| access_service.py:849-861 | `mode`=`WORKFLOW`, `outcome`=`PENDING` | enum / enum | write, not auto → `pending_confirmation` | — |
| access_service.py:864-874 | `mode`=`read_path_taken` (`AUTO`\|`SESSION`), `outcome`=`APPROVED` | enum / enum | read allow | `read_path_taken` typed `Optional` (:753) but control flow guarantees non-`None` here (writes return earlier) |

**`REJECTED` is never produced by `check_access`.** It is set only at the
adapter, post-poll (see §2 / mcp_adapter.py:383).

### B. Routed/wire-layer producers

| file:line | producer | diagnostics dict state | effect on the 3 fields |
|-----------|----------|------------------------|------------------------|
| routed_results.py:247-258 | `_diagnostics_from_decision` → `GovernanceWrapper.from_decision(...).to_diagnostics()` | enum→`.value` string **or `None`** for the 3 fields; keys always present | the sole enum→wire chokepoint |
| operation_router.py:185, 471, 707 | `diagnostics = _diagnostics_from_decision(decision)` | full dict (3 keys present) | attached to nearly every Routed{Read,Write}Result |
| operation_router.py:180-183 | route_read `except` → `RoutedReadResult(outcome="error", failure_class=s1_unavailable)` | **empty dict** (`field(default_factory=dict)`) | all 3 fields absent — S1 unreachable, no decision built |
| operation_router.py (route_write S1-fail, mirror of :471 guard) | same pattern | **empty dict** | all 3 absent |
| operation_router.py:893-958 (`_route_poll_session`) | every `RoutedPollResult` return | **empty dict** (never passes diagnostics) | all 3 fields absent on ALL poll outcomes |
| operation_router.py:960-1019 (`_route_poll_hub`) | every `RoutedPollResult` return | **empty dict** | all 3 fields absent on ALL poll outcomes |
| governance_diagnostics.py:124-139 (`to_diagnostics`) | projection | 5 base keys ALWAYS present (incl. `None`); `client_id` omitted when `None` | `path_kind`/`mode`/`outcome` are always KEYS; value is `.value` or JSON-null |

---

## §2 Consumer Matrix

No consumer branches on the *value* of these fields or on `None` vs enum. Every
consumer operates on **key membership** only (drop / strip / passthrough).

| file:line | consumer | behavior on `None` | crash-safe? |
|-----------|----------|--------------------|-------------|
| surface_projection.py:42-58 `filter_diagnostics` | drops keys in `AUDIT_DIAGNOSTIC_KEYS` when `include_audit=False`; all 3 fields ARE audit keys | value-blind: `None` and string both dropped by key; `None`/empty dict → `{}` | yes (`if not diagnostics`) |
| surface_projection.py:61-79 `project_status_body` | flattens surviving diagnostics onto status body | n/a — 3 fields already gone by default | yes |
| surface_projection.py:82-99 `project_poll_body` | same gating | poll diagnostics empty anyway | yes |
| wire_renderers.py:54-76 `_routed_to_wire` | copies `result.diagnostics` verbatim onto `WireResult` (no per-field inspection) | passthrough; never reads the 3 fields | yes |
| worker_loop.py:328-341 `_strip_governance_fields` | strips exactly `GovernanceWrapper.field_names()` from LLM tool body by key | `None`-valued key stripped identically to string-valued; absent key ignored | yes (JSON-guarded) |
| worker_loop.py:344-365 `_lean_error_message` | prefers `reason`; else strips wrapper keys from embedded error JSON | same key-membership strip | yes |
| mcp_adapter.py:289-339 `_build_{denied,success,error}_response` | `filter_diagnostics(routed.diagnostics, self._include_audit)` | default: 3 fields dropped; audit: passed through (`None`→JSON null) | yes |
| mcp_adapter.py:356-395 `_handle_pending_confirmation` | after `filter_diagnostics`, **re-adds** `approval_outcome` explicitly: `APPROVED.value` (:374) / `REJECTED.value` (:383) | promotes `approval_outcome` back to a top-level functional field on pending-resolution, bypassing the audit gate | yes |
| http_common.py:181,239,248,254 | `filter_diagnostics(routed.diagnostics, include_audit)` on read/write/poll/pending HTTP bodies | identical to MCP: 3 fields dropped by default | yes |

**No audit-persistence consumer exists.** Grep across the repo finds no writer
that persists these three fields to any DB/log column; the only "audit surface"
is the `include_audit`-gated wire projection. The rejection record in
`apply_workspace_root_change_for_client` (access_service.py:405-427) stores a
`reason` string, not these fields.

---

## §3 Wire Behavior Today (per field, per path)

Default requester body (`include_audit=False`, the normal case — MCP debug ENV
off, HTTP has no debug): **all three keys are OMITTED entirely** — they are in
`AUDIT_DIAGNOSTIC_KEYS` and dropped by `filter_diagnostics`. The external client
sees no `approval_mode` / `approval_outcome` / `requested_path_kind` at all.

Under audit (`GEPETTO_MCP_DEBUG` truthy → mcp_adapter.py:167, or HTTP audit):

| field | value when present | value when `None` on the decision |
|-------|--------------------|-----------------------------------|
| `requested_path_kind` | JSON string `"absolute"`/`"relative"` | **JSON `null`** (key present) — identity-only failures |
| `approval_mode` | `"none"`/`"auto"`/`"session"`/`"workflow"` | JSON `null` only if the decision left it `None` — **does not occur from `check_access`** (always an enum member); `null` reachable only via the routed empty-dict paths where the key is simply absent |
| `approval_outcome` | `"approved"`/`"denied"`/`"pending"`/`"rejected"` | same as `approval_mode` |

Poll responses (both anchors): the three keys are **always absent** regardless
of `include_audit`, because `route_poll` attaches no diagnostics.

Write pending-resolution (mcp_adapter.py:369-395): `approval_outcome` is
present as a top-level `"approved"`/`"rejected"` string **even in the default
non-audit body** — re-added after filtering. This is the one path where a
governance-diagnostic field is functional (not audit) on the wire.

So "wire behavior in one line": by default all three keys are dropped as audit;
under audit `requested_path_kind` can be JSON `null` (identity-only), while
`approval_mode`/`approval_outcome` are never `null` from a real decision (always
an enum member) and are simply absent on poll/S1-fail paths.

---

## §4 Test Inventory (asserting `None` / absence)

| file:line | assertion |
|-----------|-----------|
| test_governance_diagnostics.py:107-111 | `client_id=None` → key not surfaced; five base fields still present even if `None` |
| test_governance_diagnostics.py:115-118 | `GovernanceWrapper()` (all `None`) → `to_diagnostics` emits all base keys with `None` value |
| test_governance_diagnostics.py:255-261 | **D3 core test:** `absent.approval_mode is None` and `to_diagnostics()["approval_mode"] is None`; vs `ApprovalMode.NONE` → `"none"`. The only test that pins Python-`None` ≠ `ApprovalMode.NONE` |
| test_governance_diagnostics.py:237-246 | `ApprovalMode.NONE`/`ApprovalOutcome.DENIED` → `"none"`/`"denied"` survive JSON round-trip |
| test_surface_projection.py:74 | `filter_diagnostics(None, include_audit=False) == {}` |
| test_operation_router_read.py:375-390 | `AccessDecision` built with `resolved_path`/`root`/`path_kind` set but **`approval_mode`/`approval_outcome` unset (dataclass default `None`)** — test-only partial-`None` producer; asserts resolver fields propagate (does not assert on the `None` approval fields) |
| test_mcp_governance.py:793-802 | default adapter (`_include_audit=False`): all 6 wrapper keys incl. the 3 `must be suppressed by default` |
| test_mcp_governance.py:823-832 | debug adapter: `approval_mode=='auto'`, `approval_outcome=='approved'`, `requested_path_kind=='relative'` restored |
| test_mcp_governance.py:376-388 | `filter_diagnostics` drops `approval_mode` by key |
| test_mcp_governance.py:843-883 | pending-resolution: `approval_outcome` overridden to `"rejected"`/`"approved"` (the re-add path), other diagnostics still suppressed |
| test_mcp_governance.py:898-916 | non-audit: `approval_mode`/`approval_outcome` `not in response` |
| test_http_adapter.py:467-468, 1439-1440 | HTTP body omits `approval_mode`/`resolved_path` by default; 5-field set carried under audit |
| test_worker_loop.py:1444-1461 | worker strips exactly `GovernanceWrapper.field_names()` (incl. all 3) from LLM body |
| test_worker_loop.py:1497-1509 | `_lean_error_message` on denied body: `approval_outcome`/`client_id` `not in msg` |
| test_worker_loop.py:1540-1548 | regression: `approval_mode`/`approval_outcome` never reach model context on error |

---

## §5 Findings

**F1 — `approval_mode`/`approval_outcome` are NEVER Python `None` in production.**
Every one of the 14 return paths in `check_access` sets both to an enum member
(identity-only denials use `ApprovalMode.NONE` / `ApprovalOutcome.DENIED`, e.g.
access_service.py:568-569, 585-586, 597-598, 611-612). The `Optional[...] = None`
default on `AccessDecision` (access_service.py:178-179) and the "Both `None`
where the approval axis is not yet meaningful (identity-only failures)" claim in
its docstring (access_service.py:163-164) — echoed in governance_vocab.py:42-45 —
describe a state the code never actually emits. **The documented `None` case for
these two fields is a phantom.** The only real Python-`None` for them arises at
the routed layer as *whole-dict absence* (S1-unavailable at operation_router.py:
180-183; every `route_poll` return), where the key is simply not present — a
different mechanism (key-absent) than a `None` value.
*(Resolved 2026-07-09: docstring + vocab comment corrected in the dissolution
commit.)*

**F2 — Only `requested_path_kind` has a genuine per-field `None`-value state.**
It is `None` on exactly the four pre-resolution identity/fence denials
(unknown_action, unknown_client, unoccupied_slot, no_workspace_assigned —
access_service.py:561-613), where the resolver never ran. This is the one field
whose `None` reaches `to_diagnostics` as a real `None` value → JSON `null` under
audit. This is the cleanest candidate for an explicit "not-run" member.

**F3 — The same `None` (dict-absence) means two different things.** At
operation_router.py:180-183 an empty diagnostics dict means **"S1/decision layer
crashed — no decision exists"** (`s1_unavailable`); at
operation_router.py:893-1019 an empty diagnostics dict means **"this is a poll,
diagnostics are structurally not carried"** (a normal, healthy poll). Both
surface identically to the client as "the three keys are absent." A consumer
cannot distinguish resolver-failure from poll-by-design from the diagnostics
alone — only `failure_class`/`outcome` disambiguates. This directly maps to the
WO's candidate causes *resolver-failed* vs *not-applicable*.
*(Andocked at BL-001, 2026-07-09.)*

**F4 — `ApprovalMode.NONE` currently absorbs two distinct causes.** It is
emitted both for (a) identity-only failures where NO approval logic is
applicable (unknown_client etc.) and (b) Step-0.5 existence/type denials that
occur *after* boundary resolution but still before the approval gate
(access_service.py:661-666 bundle, reused at :674-738). BL-086's own comment
calls `NONE` "denied before any approval logic ran" (governance_vocab.py:55),
which fits both, but the two have different upstream context (path resolved vs
not). Candidate split point: *not-applicable* (identity) vs *not-reached*
(post-resolution pre-gate).
*(Andocked at BL-001, 2026-07-09.)*

**F5 — The `None`/`NONE` distinction BL-086 preserves is currently
consumer-inert.** No consumer branches on it (§2): worker strip, surface
filter, wire renderers, and both adapters act on key membership only. Its sole
observable manifestation today is `JSON null` vs `"none"` string, and only under
audit. Enumizing the absence states (BL-089) has value for producer clarity and
audit-surface precision, but there is **no existing downstream reader whose
behavior would change** — the concept should note it is defining semantics for
future/audit consumers, not fixing a current mis-branch.
*(Primary dissolution ground alongside F1.)*

**F6 — `approval_outcome` is a split-personality field on the wire.** It is an
audit key everywhere (dropped by default) EXCEPT the write pending-resolution
path (mcp_adapter.py:374, 383) where it is explicitly promoted to a functional
top-level field carrying the terminal `approved`/`rejected`. Any absence-state
enumization must preserve this asymmetry or it will change the default write
wire (regression-pinned at test_mcp_governance.py:843-883).

**F7 — `REJECTED` has no `check_access` producer.** `ApprovalOutcome.REJECTED`
is set only at mcp_adapter.py:383 after a Hub poll resolves to rejected. So the
enum is produced across two layers (decision + adapter), which the taxonomy work
should keep in view when deciding whether "resolver-failed" / "not-run" members
live on the same enum or a separate absence axis.

---

## Terminal Summary (5 lines)

1. **Construction sites:** `requested_path_kind` — 4 real `None`-value sites (identity/fence denials) + 1 enum-set site (+fallback), all in `check_access`; `approval_mode`/`approval_outcome` — 14 decision sites, **every one sets an enum member, zero real `None`** (plus 1 `REJECTED` at the adapter).
2. **Distinct absence causes observed:** (a) resolver-never-ran / identity-only → `requested_path_kind=None` + `mode=NONE`; (b) post-resolution pre-gate denial → `mode=NONE`; (c) S1/decision crash → whole-dict absent; (d) poll-by-design → whole-dict absent. Causes (c) and (d) are wire-indistinguishable.
3. **Wire behavior:** by default all three keys are dropped as audit; under audit only `requested_path_kind` is ever JSON `null` (identity-only), `mode`/`outcome` are always enum strings from a real decision, absent only on poll/S1-fail; `approval_outcome` alone is promoted to a functional default-visible field on write pending-resolution.
4. **Surprise 1:** the `None`-for-approval-fields case documented in BL-086 / the `AccessDecision` docstring is a **phantom** — `check_access` emits `ApprovalMode.NONE`/`ApprovalOutcome.DENIED`, never Python `None`; the only real `None` is `requested_path_kind` and whole-dict key-absence.
5. **Surprise 2:** the `None`-vs-`NONE` distinction is **consumer-inert today** — every consumer acts on key membership, none branches on the value, so enumization defines semantics for future/audit readers rather than fixing a live mis-branch.
