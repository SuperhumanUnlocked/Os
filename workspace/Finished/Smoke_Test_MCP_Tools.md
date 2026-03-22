# Smoke Test Protocol: Gepetto Access MCP Tools

**Purpose:** Repeatable live-test checklist for all gepetto-access MCP tools.  
**Scope:** 11 tools (7 Read, 4 Write). Tests run via Claude Desktop MCP integration.  
**Prerequisite:** Active approved session for `claude_desktop` client ID.  
**Write-Test Approval:** Mirko runs `access_admin` in separate terminal to approve pending requests.

```powershell
# Terminal for approving write requests:
cd D:\Lab\Gepetto
$env:PYTHONPATH = "D:\Lab"
.\venv\Scripts\python.exe -m Gepetto.EC.file_service.access_admin
```

---

## Test Tracking

| # | Tool | Test | Result | Date | Notes |
|---|------|------|--------|------|-------|
| T00 | (any read tool) | Session-denied without approval | ✅ | 2026-03-12 | Returns session_required, request_created=true |
| T01 | access_list | Happy path | ✅ | 2026-03-12 | 11 files + 2 dirs returned |
| T02 | access_list | Error: path traversal | ✅ | 2026-03-12 | status=denied, workspace_boundary_violation |
| T03 | access_read_preview | Happy path | ✅ | 2026-03-12 | 10 lines, truncation marker present |
| T04 | access_read_tail | Happy path | ✅ | 2026-03-12 | Last 10 lines correct |
| T05 | access_read_range | Happy path (1-based) | ✅ | 2026-03-12 | Exactly 5 lines returned |
| T06 | access_read_range | Error: start > end | ✅ | 2026-03-12 | status=error, "Invalid line range: 100-5" |
| T07 | access_tree | Happy path (depth limit) | ✅ | 2026-03-12 | Recursive tree, depth=2 respected |
| T08 | access_read_multi | Happy path (2 files) | ✅ | 2026-03-12 | Both files, 5 lines each |
| T09 | access_search_content | Happy path (grep) | ✅ | 2026-03-12 | 5 matches with line numbers + context |
| T10 | access_search_content | No matches | ✅ | 2026-03-12 | See note¹ |
| T11 | access_write | Write flow | ✅ | 2026-03-12 | status=executed, content verified |
| T12 | access_append | Append to file | ✅ | 2026-03-12 | status=executed, appended line verified |
| T13 | access_edit | dry_run preview | ✅ | 2026-03-12 | Diff correct, file unchanged on disk |
| T14 | access_edit | Write flow | ✅ | 2026-03-12 | status=executed, replacement verified |
| T15 | access_edit | Error: old_text not found | ✅ | 2026-03-12 | status=error, edit_validation_failed, not_found |
| T16 | access_delete | Delete existing file → pending | ⏳ | | |
| T17 | access_delete | Approve → file deleted | ⏳ | | |
| T18 | access_delete | Delete non-existent file | ⏳ | | |

> ¹ T10: Search string was found in this test protocol itself (1 match). Use a directory
> without the test protocol, or accept the self-match as valid behavior.

---

## Observations from Run 2026-03-12

1. **Write status = `executed`** — access_admin auto-approved all write requests instantly.
   Both `pending_confirmation` and `executed` are valid success responses depending on
   whether approval happens before or after the MCP response returns.
2. **`access_tree` has no `extensions` parameter** — only `exclude_patterns`, `max_depth`, `path`.
   Filter by extension is not supported; use `exclude_patterns` for negative filtering.
3. **`access_search_content` parameter is `query`** (not `pattern`). Also has `file_pattern`,
   `context_lines`, `max_results` — all optional.
4. **Tool-caching in Claude Desktop** — `tool_search` must be called before each tool's first
   use in a session. Schemas are not retained across tool calls reliably.
5. **Session governance works** — without read-approval, all tools return `session_required`
   with `request_created: true`.

---

## Read Tools

### T00: Session Governance — Denied Without Approval
**Action:** Call any read tool without an active approved session.
```
Tool: access_read_preview
path: "workspace/master.md"
lines: 10
```
**Expected:** status=session_required, session_id=null, request_created=true.  
**Follow-up:** Approve the session in access_admin, then proceed with remaining tests.

---

### T01: access_list — Happy Path
**Action:** List contents of `workspace` directory.
```
Tool: access_list
path: "workspace"
```
**Expected:** status=success, list of files and directories with name/type/size.

### T02: access_list — Error: Path Traversal
**Action:** Attempt to list a path outside the workspace.
```
Tool: access_list
path: "../../Windows"
```
**Expected:** status=denied, reason contains workspace_boundary_violation.

---

### T03: access_read_preview — Happy Path
**Action:** Read first 10 lines of a known file.
```
Tool: access_read_preview
path: "workspace/master.md"
lines: 10
```
**Expected:** status=success, content contains first 10 lines, header visible.

---

### T04: access_read_tail — Happy Path
**Action:** Read last 10 lines of a known file.
```
Tool: access_read_tail
path: "workspace/master.md"
lines: 10
```
**Expected:** status=success, content contains last 10 lines.

---

### T05: access_read_range — Happy Path
**Action:** Read lines 1-5 (1-based inclusive).
```
Tool: access_read_range
path: "workspace/master.md"
start: 1
end: 5
```
**Expected:** status=success, exactly 5 lines returned.

### T06: access_read_range — Error: Invalid Range
**Action:** Request range where start > end.
```
Tool: access_read_range
path: "workspace/master.md"
start: 100
end: 5
```
**Expected:** status=error, message indicates invalid range.

---

### T07: access_tree — Happy Path
**Action:** Show tree of workspace directory with depth limit.
```
Tool: access_tree
path: "workspace"
max_depth: 2
```
**Expected:** status=success, recursive tree, depth limit respected.  
**Note:** No `extensions` parameter exists. Use `exclude_patterns` for negative filtering.

---

### T08: access_read_multi — Happy Path
**Action:** Read first 5 lines of two files simultaneously.
```
Tool: access_read_multi
paths: ["workspace/master.md", "workspace/MCP_Tool_Rules.md"]
lines: 5
```
**Expected:** status=success, both files returned with first 5 lines each.

---

### T09: access_search_content — Happy Path
**Action:** Search for a known string in workspace directory.
```
Tool: access_search_content
path: "workspace"
query: "Phase 2.20b"
max_results: 5
```
**Expected:** status=success, matches found with line numbers and context. match_count > 0.

### T10: access_search_content — No Matches
**Action:** Search for a nonexistent string in a subdirectory without this test file.
```
Tool: access_search_content
path: "workspace/Backlog"
query: "ZZZZNONEXISTENT12345"
```
**Expected:** status=success, match_count=0.

---

## Write Tools

> **IMPORTANT:** Write tools create pending confirmation requests.
> Mirko must approve each in the `access_admin` terminal.
> Response may be `pending_confirmation` (async) or `executed` (instant approval).
> Use scratch file `workspace/_smoke_test_scratch.txt` for all write tests.

### Pre-Setup: Create Scratch File
Create the scratch file via access_write (approve in access_admin):
```
Tool: access_write
path: "workspace/_smoke_test_scratch.txt"
content: "Line 1: Original content\nLine 2: For testing\nLine 3: Do not modify manually\n"
```
Approve → verify file exists via access_read_preview.

---

### T11: access_write — Write Flow
**Action:** Overwrite the scratch file with new content.
```
Tool: access_write
path: "workspace/_smoke_test_scratch.txt"
content: "Line 1: Overwritten by smoke test\nLine 2: New content\n"
```
**Expected:** status=pending_confirmation or executed, request_id present.  
**Follow-up:** Approve (if pending) → read file → verify content changed.

---

### T12: access_append — Append to File
**Action:** Append a line to the scratch file.
```
Tool: access_append
path: "workspace/_smoke_test_scratch.txt"
content: "Line 3: Appended by smoke test\n"
```
**Expected:** status=pending_confirmation or executed, request_id present.  
**Follow-up:** Approve (if pending) → read file → verify appended line at end.

---

### T13: access_edit — Dry Run Preview
**Action:** Preview an edit without writing (dry_run=true).
```
Tool: access_edit
path: "workspace/_smoke_test_scratch.txt"
edits: [{"old_text": "Overwritten by smoke test", "new_text": "Edited by smoke test"}]
dry_run: true
```
**Expected:** status=success, response contains unified diff. File NOT modified on disk.  
**Follow-up:** Read file to confirm content unchanged.

### T14: access_edit — Write Flow
**Action:** Apply an edit (dry_run=false).
```
Tool: access_edit
path: "workspace/_smoke_test_scratch.txt"
edits: [{"old_text": "Overwritten by smoke test", "new_text": "Edited by smoke test"}]
dry_run: false
```
**Expected:** status=pending_confirmation or executed, request_id present.  
**Follow-up:** Approve (if pending) → read file → verify text replaced.

### T15: access_edit — Error: old_text Not Found
**Action:** Edit with a non-existent search string.
```
Tool: access_edit
path: "workspace/_smoke_test_scratch.txt"
edits: [{"old_text": "THIS_TEXT_DOES_NOT_EXIST", "new_text": "replacement"}]
dry_run: true
```
**Expected:** status=error, error=edit_validation_failed, detail shows not_found with matches_found=0.

---

## Delete Tool

> **Pre-Setup:** The scratch file from write tests must exist. If not, re-create via access_write.

### T16: access_delete — Delete Existing File → Pending
**Action:** Delete the scratch file.
```
Tool: access_delete
path: "workspace/_smoke_test_scratch.txt"
```
**Expected:** status=pending_confirmation or executed, request_id present, target_pre_hash starts with sha256:.  
**Follow-up:** File should still exist if pending (not yet approved).

### T17: access_delete — Approve → File Deleted
**Action:** Approve the pending delete request in access_admin.
```
access_admin approve <request_id>
```
**Expected:** Request approved and executed, file no longer exists on disk.  
**Follow-up:** Verify via access_read_preview → should return error (file_not_found or denied).

### T18: access_delete — Delete Non-Existent File
**Action:** Try to delete a file that doesn't exist.
```
Tool: access_delete
path: "workspace/_smoke_test_scratch.txt"
```
**Expected:** status=denied, reason contains file_not_found.

---

## Cleanup

The scratch file is already deleted by T16/T17. If tests were skipped:
```powershell
Remove-Item D:\Lab\workspace\_smoke_test_scratch.txt -ErrorAction SilentlyContinue
```

---

## Revision History

| Version | Date | Changes |
|---------|------|---------|
| 1.0 | 2026-03-12 | Initial: 10 tools, 15 tests |
| 1.1 | 2026-03-12 | Added T00 (session governance), fixed access_tree (no extensions param), fixed T10 (search in Backlog subdir), updated Expected for write tests (pending or executed), added Observations section, recorded all results |
| 1.2 | 2026-03-12 | Added T16–T18 (access_delete): pending flow, approve+verify, non-existent file. Scope: 11 tools, 19 tests |
