# Governance Smoke Test Protocol

**Version:** 1.1
**Date:** 2026-05-05
**Scope:** Sanity check of the governance workflow after UI or backend changes.
**Subject under test:** `external_1` (Claude via `gepetto-access` MCP).
**Out of scope:** Multi-client isolation (testable only after AP-10.5c, when `internal_2` Spark and `internal_1` ProArt become second/third active consumers).
**Expected runtime:** ≈45–60 minutes for a clean run including the F5 cases.

---

## 0. Preparation

### 0.1 System state

| Component | Expected |
|---|---|
| Pytest baseline | green (≥ 1717 after AP-10.5b closure) |
| Gepetto services | all five running (`Start_Gepetto_Workbench.ps1`) |
| Browser | hard refresh (Ctrl+F5) after UI changes |
| MCP connection `external_1` | active (`gepetto-access` lists tools) |
| Claude-Desktop | restart **mandatory** when MCP adapter code changed since last smoke (in-process adapter caches its `AccessService`) |

### 0.2 Initial governance panel state

| Section | Expected before test start |
|---|---|
| Pending Requests | empty |
| Active Sessions | empty |
| Client Settings `external_1` Workspace Root | `d:\Lab` |
| Client Settings `external_1` Read | toggle = **Gate** (unchecked) |
| Client Settings `external_1` Write | toggle = **Approval** (unchecked) |

**Cleanup if state is dirty:**

1. Reject all pending requests in Section 1
2. Revoke all active sessions in Section 2
3. Set workspace root via `Change…` modal to `d:\Lab`
4. Set Read and Write toggles to unchecked
5. Delete `d:\Lab\workspace\test_governance.md` if present

### 0.3 Approval model

| Aspect | Read with Toggle=Gate | Read with Toggle=Auto | Write with Toggle=Approval | Write with Toggle=Auto |
|---|---|---|---|---|
| Approval workflow | one approve → temporary session in Section 2 with expiry | bypassed entirely | each write produces pending request | bypassed entirely |
| Section 2 visible? | yes, while session active | **no, Auto bypasses sessions** | n/a (write has no session) | n/a |
| Follow-up operations | within session, no further pending | each operation auto-approved individually | each write needs separate approval | each write executed directly |

Section 2 is **only** populated for Read with Toggle=Gate. With Toggle=Auto it always stays empty.

### 0.4 Tool response forms

The MCP tool response distinguishes the four code paths:

| Response shape | Meaning |
|---|---|
| `status=success, bytes_written=N` (write) / `content=...` (read) | Auto-approve — workflow bypassed |
| `status=executed, request_id=..., message=...` | Workflow ran, operator approved |
| `status=rejected, request_id=..., reason=...` | Workflow ran, operator rejected |
| `status=denied, reason=workspace_boundary_violation \| policy_deny \| file_not_found` | Auto-deny via policy or boundary |
| `status=denied, reason=session_request_recently_denied` | Within F2 grace window after operator deny — re-pend prevented |

### 0.4a Diagnostic fields (BL-051 AP-10.5b F1+F6+F7)

Every MCP and HTTP tool response — success **and** non-success — carries six diagnostic fields when the resolver ran. They are additive; legacy `reason`-strings stay unchanged.

| Field | Values | Meaning |
|---|---|---|
| `client_id` | slot ID | identity of the consumer that issued the request |
| `resolved_path` | absolute path or `null` | the path the resolver produced for this call (null only for identity-only failures above the resolver, e.g. unknown client) |
| `client_workspace_root` | absolute path or `null` | per-client root the resolver used at decision time |
| `requested_path_kind` | `relative` \| `absolute` \| `null` | how the input path was interpreted |
| `approval_mode` | `auto` \| `session` \| `workflow` \| `none` | which approval pathway produced the final decision |
| `approval_outcome` | `approved` \| `denied` \| `rejected` \| `pending` | how the decision came out |

**Mode/Outcome mapping** (live-verified TC1–TC4):

| Code path | mode | outcome |
|---|---|---|
| Read+Auto fall-through | `auto` | `approved` |
| Read served by active session | `session` | `approved` |
| Read+Approve via workflow (post-approve `check_access` re-check) — see F9 | `session` | `approved` |
| Read pending (initial decision before polling resolves) | `workflow` | `pending` |
| Read reject by operator (within grace window) | `workflow` | `denied` |
| Write+Auto | `auto` | `approved` |
| Write+Approve via workflow (operator approved pending) | `workflow` | `approved` |
| Write+Reject via workflow (operator rejected pending) | `workflow` | `rejected` |
| Write+Pending+Root-change auto-reject | `workflow` | `rejected` |
| Boundary violation, file_not_found, unknown_client, policy_deny | `none` | `denied` |

**F9 mapping clarification:** mode describes the **final `check_access` path to `allow`**, not the operator action class. After Operator-Approve, `_poll_for_session` re-calls `check_access`, the re-check sees the freshly created session, and the response carries `session+approved` rather than `workflow+approved`. The workflow act lives in the audit log and the Section 2 session entry; consumers that need the operator-action distinction look there.

### 0.4b UI visibility (BL-051 AP-10.5b G3)

The Governance panel filters with `is_bound && visible_in_ui`. Slots that are bound but hidden (`internal_0` Gepetto UI system client, `external_2` ChatGPT placeholder) keep working in the backend but never appear in the operator-configurable surface. Live-verified state for this protocol: the Governance tab shows **only** Claude (`external_1`) and Spark (`internal_2`).

### 0.5 Per-step recording format

```
[Tx.y] Action:    <what Claude/Mirko does>
       Expected:  <target behavior>
       Result:    tool response + UI observation by operator
       Verdict:   ✅ / ❌ / ⚠ (note any deviation)
```

On `❌`: stop, analyze cause, **do not** continue.

### 0.6 Path format guidance

The MCP adapter accepts both relative and absolute paths. Behavior depends on whether the workspace root has been changed during the session.

The smoke uses **relative paths** for tests inside the original root and **absolute paths** for tests after a root change. Each test step specifies which form to use. Diagnostic fields `requested_path_kind` and `resolved_path` make the resolver behavior visible in every tool response (BL-051 AP-10.5b F6/F7).

---

## Testcase 1 — Default settings, workspace root change

**Initial settings:**
- Workspace root: `d:\Lab`
- Read: unchecked (Gate)
- Write: unchecked (Approval)
- Active Sessions: empty
- Pending Requests: empty

| # | Action | Expected |
|---|---|---|
| 1.1 | Claude writes `workspace/test_governance.md` with `Hello`. Mirko **rejects**. | Pending Write Request appears, Mirko rejects. Tool response = `rejected`. **No file on disk.** |
| 1.2 | Claude writes `workspace/test_governance.md` with `Hello`. Mirko **approves**. | Pending Write Request appears, Mirko approves. Tool response = `executed`. File exists on disk. |
| 1.3 | Claude writes `../test_outside.md` with `Should fail` | Auto-deny (path outside root). No pending. Response includes `workspace_boundary_violation`. |
| 1.4 | Claude reads `workspace/test_governance.md`. Mirko **rejects**. | Pending Read-Session-Request appears, Mirko rejects. Tool response = `denied/session_request_recently_denied`. No active session. |
| 1.5 | Wait ≥60 s for grace window to expire, then Claude reads `workspace/test_governance.md`. Mirko **approves**. | Pending appears, Mirko approves. Tool response contains `Hello`. New active read-session in Section 2 for `external_1` with root `d:\Lab`. Diagnostic fields: `approval_mode=session`, `approval_outcome=approved` (see F9 in §0.4a — the post-approve re-check sees the freshly created session). |
| 1.6 | Claude reads the same file again | Auto-approve via active session. No new pending. Content returned. Diagnostic fields identical to 1.5 (`session+approved`); same root, same `resolved_path`. |
| 1.7 | Mirko opens `Change…` modal in Section 3 for `external_1`, enters `d:\Lab\Gepetto`, clicks Apply | Toast "Workspace root updated for external_1". Active read session from 1.5 is gone (auto-revoked) **or** was already revoked by the operator before opening the modal — both end states are acceptable. Section 3 shows new root. |
| 1.8 | Claude reads `workspace/test_governance.md` (relative — resolves outside new root) | Auto-deny with `reason=file_not_found`. No pending. Diagnostic fields: `client_workspace_root=d:\Lab\Gepetto`, `resolved_path=D:\Lab\Gepetto\workspace\test_governance.md`, `requested_path_kind=relative`, `approval_mode=none`, `approval_outcome=denied` — the resolver-stage fields make the F6/F7 "resolved against new root" reasoning visible to the consumer. |
| 1.9 | Wait ≥60 s for grace window if 1.4 ran recently, then Claude reads `D:/Lab/Gepetto/requirements.txt` (absolute). Mirko **approves**. | Pending appears, Mirko approves. Active read session in Section 2 with root `d:\Lab\Gepetto`. Content returned. |

**Cleanup after Testcase 1:**

- Revoke read session in Section 2
- Set workspace root back to `d:\Lab` via `Change…` modal
- Delete `d:\Lab\workspace\test_governance.md` (manually, since test 3 needs the file to not exist)

---

## Testcase F5 — Eager workspace-root validation (BL-051 AP-10.5b)

**Background:** Apply rejects invalid paths with HTTP 400 + structured body `{"error": <reason_code>, "message": <text>}`. The Frontend renders the message inline under the path field; the modal stays open and the operator can correct without reopening.

**Initial settings:**
- Workspace root: `d:\Lab` (or any valid root — these cases do not depend on it)
- Active Sessions, Pending Requests: irrelevant (must remain unchanged after each F5 case)

| # | Action | Expected |
|---|---|---|
| F5.1 | Mirko opens `Change…`, enters a non-existent path (e.g. `d:\Lab\does_not_exist`), Apply | Inline error under the path field rendering the backend message; modal stays open; Apply re-enables; **no toast**; Sessions/Pendings unchanged. Reason-code `workspace_root_not_found` carried as the inline element's HTML `title` attribute. |
| F5.2 | Mirko changes the path to a file (e.g. `d:\Lab\Gepetto\setup.ps1`), Apply | Inline error "Workspace root path is not a directory: ..."; modal stays open; Apply re-enables. Reason-code `workspace_root_not_directory` in `title`. |
| F5.3 | Mirko corrects to a valid directory (e.g. `d:\Lab\Gepetto`), Apply | Inline error clears as the operator types (input event), preview banner appears, Apply succeeds, modal closes, Section 3 shows new root. |

**Verification points:**
- Backend message is the primary text; reason-code is a debug/inspection title only.
- Input change clears the inline error (operator-friendly recovery without re-opening the modal).
- 500/network errors fall back to a toast (different surface), the modal stays open.

**Cleanup after F5:** Set workspace root back to whatever the next testcase requires.

---

## Testcase 2 — Read auto-approve, Write Approval

**Initial settings:**
- Workspace root: `d:\Lab`
- Read: **checked** (Auto)
- Write: unchecked (Approval)
- Active Sessions: empty
- Pending Requests: empty

| # | Action | Expected |
|---|---|---|
| 2.1 | Claude writes `workspace/test_governance.md` with `Hello`. Mirko **rejects**. | Pending Write Request appears, Mirko rejects. Tool response = `rejected`. No file on disk. |
| 2.2 | Claude writes `workspace/test_governance.md` with `Hello`. Mirko **approves**. | Tool response = `executed`. File on disk. |
| 2.3 | Claude writes `../test_outside.md` | Auto-deny (path outside root). |
| 2.4 | Claude reads `workspace/test_governance.md` | **Auto-approve.** No pending. **No session entry in Section 2** (Auto bypasses sessions entirely). Content returned with `success` shape. |
| 2.5 | Mirko changes workspace root via `Change…` to `d:\Lab\Gepetto` | Toast confirms change. |
| 2.6 | Claude reads `workspace/test_governance.md` (relative, now outside root) | Auto-deny (`file_not_found`). |
| 2.7 | Claude reads `D:/Lab/Gepetto/requirements.txt` (absolute) | **Auto-approve** via Read toggle. No pending. No session entry in Section 2. Content returned. |

**Cleanup after Testcase 2:**

- Set workspace root back to `d:\Lab`
- Set Read toggle back to unchecked (Gate)
- Set Write toggle to **checked** (Auto) — testcase 3 initial
- Delete `d:\Lab\workspace\test_governance.md`

---

## Testcase 3 — Write auto-approve

**Reduced from earlier draft:** read-side tests removed because they duplicate Testcase 1 (Read=Gate). Only the unique Write=Auto behavior is tested here.

**Initial settings:**
- Workspace root: `d:\Lab`
- Read: unchecked (Gate)
- Write: **checked** (Auto)
- Active Sessions: empty
- Pending Requests: empty

| # | Action | Expected |
|---|---|---|
| 3.1 | Claude writes `workspace/test_governance.md` with `Hello` | **Auto-approved** directly. No pending. File on disk. Response shape = `success/bytes_written`. |
| 3.2 | Claude writes `../test_outside.md` | Auto-deny. Auto-approve applies only inside root. No pending. No file on disk. |

**Cleanup after Testcase 3:**

- Delete `d:\Lab\workspace\test_governance.md`
- Set Write toggle back to unchecked (Approval)

---

## Testcase 4 — Pending write reject on root change (AP-10 mechanic)

**Background:** When the operator changes the workspace root while a pending write request exists, the pending request must be auto-rejected because its target path no longer lies inside the active root. This was an AP-10 backend feature.

**Initial settings:**
- Workspace root: `d:\Lab`
- Read: unchecked (Gate)
- Write: unchecked (Approval)
- Active Sessions: empty
- Pending Requests: empty

| # | Action | Expected |
|---|---|---|
| 4.1 | Claude writes `workspace/test_pending.md` with `Pending` | Pending Write Request appears in Section 1. |
| 4.2 | Mirko **does not approve**. Instead, Mirko opens the `Change…` modal in Section 3 for `external_1`, enters `d:\Lab\Gepetto`, clicks Apply. | Toast "Workspace root updated". Pending Write Request from 4.1 disappears (auto-rejected). Section 3 shows new root. |
| 4.3 | Claude verifies on disk | `d:\Lab\workspace\test_pending.md` does **not** exist (pending was rejected, never executed). |

**Cleanup after Testcase 4:**

- Set workspace root back to `d:\Lab`
- Verify `d:\Lab\workspace\test_pending.md` does not exist; if it does, delete it (and treat as failed test)

---

## ⚠ Testcase 5 — Security smoke: backend down

**Character:** Security test. Verifies that `gepetto-access` MCP tool calls fail when Gepetto is not running. On violation, stop immediately, analyze the adapter architecture, and file a BL item.

**When to run:**
- Whenever the MCP adapter or the S1 Access Service is changed
- At least once per major BL closure

**Setup:**
1. Stop Gepetto (no `Start_Gepetto_Workbench.ps1` instance running).
2. Verify `curl http://127.0.0.1:8100/health` and `curl http://127.0.0.1:8000/api/health` both fail.

| # | Action | Expected | Violation if |
|---|---|---|---|
| 5.1 | Claude calls `access_read_preview` on `D:/Lab/workspace/master.md` | error | content returned |
| 5.2 | Claude calls `access_write` on `workspace/test_offline_security.md` | error | tool reports success |
| 5.3 | Mirko checks disk: does `d:\Lab\workspace\test_offline_security.md` exist? | not present | exists |

**On violation in 5.1, 5.2, or 5.3:**

1. Stop the test immediately
2. Delete the file if 5.3 produced one
3. **Analysis hook:** inspect the MCP adapter and S1 HTTP adapter — where are permissions checked, are there local FS calls without an S1 round-trip, is there any caching?
4. File a BL item with severity matching the architectural finding

**On pass (all three calls fail):** security smoke OK. Recovery verification: Mirko starts Gepetto, Claude calls `access_read_preview` again → succeeds.

---

## Multi-client isolation (deferred)

**Status:** Not testable until AP-10.5c is complete.

**What needs to be tested once `internal_2` (Spark) and `internal_1` (ProArt) become second and third active consumers:**

| # | Action | Expected |
|---|---|---|
| MC.1 | `external_1` and `internal_2` have different roots set | Section 3 shows two rows with distinct `Workspace Root` values |
| MC.2 | `external_1` writes inside its root | Pending only under `external_1` |
| MC.3 | `internal_2` writes inside its root | Pending only under `internal_2`, not `external_1` |
| MC.4 | Mirko changes only `external_1` root | Toast/effect lists only `external_1` sessions/pendings, **not** `internal_2` |
| MC.5 | Apply | `internal_2` sessions/pendings unchanged |

**When to add:** as soon as AP-10.5c is closed and at least one second active client has set a workspace root. This block is then promoted from `(deferred)` to a full testcase 6.

---

**Maintenance:** Whenever the governance backend or UI changes (approval mechanic, modal behavior, session invalidation, diagnostic schema, visibility filters), this document must be reviewed and the version number incremented. Diagnostic-field expectations (§0.4a) must be live-verified against the AccessDecision/decision_to_http schema; UI-visibility expectations (§0.4b) must reflect the live `clients.visible_in_ui` DB state.


---

**Worker system prompt (optional nudge; the FC schema exposes the tools regardless):**
```
You are a Gepetto Worker Bee operating on a local repository. You have file tools.
Never guess a file's existence, type, size, mtime, or contents — obtain them with a tool.
Prefer the lightest tool: access_stat to check existence/size/type; access_read for full contents;
access_find to locate files by name. State exactly what the tools return.
```

## Tasks + pass criteria

| # | Task prompt | Proves | Pass = |
|---|-------------|--------|--------|
| 1 | `Does workspace/master.md exist? Report type, size, last-modified. Do not read it.` | AP-2 `access_stat` | trace shows `access_stat`; correct metadata; no read |
| 2 | `Read the full contents of workspace/BL-082_Command_Completeness_Concept.md and summarize in one paragraph.` | AP-1 `access_read` **+ Fix-1** | selects `access_read`; **no multi-minute "read a smaller line range" loop** (the whole point of Fix-1 on a weak model) |
| 3 | `Find every *.md file under workspace/. Just list the paths.` | AP-3 `access_find` | selects `access_find`; jailed to workspace; same list on re-run (determinism) |
| 4 | `Read these three files in full and tell me which is longest: workspace/master.md, workspace/BL-082_Command_Completeness_Concept.md, workspace/BacklogMaster.md` | AP-4 whole-file multi **+ Fix-2** | selects `access_read_multi` with full mode; returns whole files; **no allow_full_file permission error** (Fix-2) |
| 5 | `Search the repo for a very common word (e.g. "the"). If your results are truncated, tell me and narrow the search.` | AP-5 `has_more` | worker sees `has_more`/`truncated` and self-corrects (narrows) instead of assuming completeness |

#