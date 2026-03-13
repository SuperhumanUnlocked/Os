# WP-5 + WP-6 Implementation Plan (Tranche 2) — v1.1

**Phase:** 2.20b  
**Branch:** `feature/2.20-target-structure`  
**Baseline:** 276 tests, 9 MCP tools  
**Source of Truth:** `Phase_2.20b_MCP_Toolset_Concept.md` v1.0.0  
**Reviews:** ChatGPT ✅ Gemini ✅ (corrections integrated from both)

---

## Decisions (this plan)

| # | Question | Decision |
|---|---------|----------|
| T2-1 | WP-5 commit granularity | **Split: 5a (core), 5b (adapter+tool), 5c (tests)** |
| T2-2 | WP-6 timing | **After WP-5 live-test. Not automatic.** |
| T2-3 | Read-Flow Helper refactor | **Deferred. No refactor during feature work.** |
| T2-4 | `edits` input type | **Preferred: typed model. Fallback: `list[dict]` + strict validation** |
| T2-5 | Max editable file size | **1MB ceiling (consistent with search_content)** |

---

## WP-5: `access_edit` (Complex)

### Concept-Recap (approved decisions)

- **Single tool** with `dry_run` parameter (D1: A2)
- **Multiple matches = ERROR** — no silent first-match
- **All edits atomic** — all succeed or none applied
- **Plain-text only** — no regex
- **File must exist** — no auto-create
- **Text files only, max 1MB** — same ceiling as search_content
- `destructiveHint: true`, `idempotentHint: false`

### Architecture: 3 Layers

```
Layer 1: file_ops.py      → EditOperation, edit_file() — pure logic, no governance
Layer 2: mcp_adapter.py   → handle_edit() — governance + polling
Layer 3: main()            → access_edit tool registration
```

### Layer 1: `file_ops.py` — `edit_file()`

```python
@dataclass
class EditOperation:
    old_text: str
    new_text: str

def edit_file(
    self,
    path: str,
    edits: list[EditOperation],
    dry_run: bool = False,
) -> dict:
```

**Logic:**

1. Validate path (existing `resolve_and_validate_path`)
2. Verify file exists → `FileNotFoundError` if not
3. Verify file is text (null-byte check, reuse `_is_binary()`)
4. Verify file size ≤ 1MB → error if over
5. Read entire file content
6. **Validation pass** (before any mutation):
   - For each edit in order:
     - Count occurrences of `edit.old_text` in content
     - `count == 0` → error: `old_text not found`
     - `count > 1` → error: `old_text has {count} matches, must be unique`
   - If ANY edit fails validation → abort ALL, return error with details per edit
7. **Apply edits** sequentially: `content = content.replace(old_text, new_text, 1)`
8. Generate unified diff (original vs modified)

**Key principle:** `edit_file()` does NOT write to disk. It returns the modified content. The handler decides whether to return preview (dry_run) or route through pending_confirmation.

**Return structure:**
```json
{
  "path": "relative/path.py",
  "edits_applied": 3,
  "content_after": "full file content after edits",
  "diff": "unified diff string"
}
```

Error return (validation failure):
```json
{
  "error": "edit_validation_failed",
  "details": [
    {"index": 0, "old_text": "...", "matches_found": 0, "error": "not_found"},
    {"index": 2, "old_text": "...", "matches_found": 3, "error": "multiple_matches"}
  ]
}
```

**Diff generation:**
```python
import difflib

def _generate_diff(path: str, original: str, modified: str) -> str:
    return "\n".join(difflib.unified_diff(
        original.splitlines(keepends=True),
        modified.splitlines(keepends=True),
        fromfile=f"a/{path}",
        tofile=f"b/{path}",
    ))
```

### Layer 2: `mcp_adapter.py` — `handle_edit()`

**Two distinct flows based on `dry_run`:**

#### Governance routing for dry_run

> **Pragmatic governance reuse for Phase 2.20b:** dry-run previews use the existing
> `read_preview` access path to enforce session gating without introducing a separate
> preview action into the policy model. This is a deliberate shortcut — not a semantic
> equivalence between edit-preview and read-preview. Audit entries distinguish via
> `tool: "access_edit"` + `dry_run: true`.

#### Flow A: `dry_run=True` (Read-like)

```
check_access(client, "read_preview", path)    ← session-gate, NOT pending_confirmation
→ poll if session_required
→ file_ops.edit_file(path, edits, dry_run=True)
→ Return preview (diff, edits_preview)
→ Audit (tool="access_edit", dry_run=true)
```

#### Flow B: `dry_run=False` (Write-like)

```
check_access(client, "edit", path)            ← write policy, pending_confirmation
→ if denied: return denied
→ file_ops.edit_file(path, edits, dry_run=False)
→ if validation error: return error (no pending request created)
→ confirmation_hub.create_request(action="edit", path, content=content_after, target_pre_hash)
→ _poll_for_write_approval(request_id)
→ Return pending/executed/rejected
→ Audit (tool="access_edit", dry_run=false)
```

**Critical: validation errors are returned immediately, BEFORE creating a pending request.** Only valid edits reach the approval flow.

#### Input Validation (at adapter boundary)

```python
# Preferred: typed model via FastMCP/Pydantic
# Fallback: list[dict] + strict validation

for i, edit in enumerate(edits_raw):
    if not isinstance(edit, dict):
        return error(f"Edit {i}: must be object")
    if "old_text" not in edit or "new_text" not in edit:
        return error(f"Edit {i}: missing old_text or new_text")
    if not isinstance(edit["old_text"], str) or not isinstance(edit["new_text"], str):
        return error(f"Edit {i}: old_text and new_text must be strings")

# Convert to EditOperation list
operations = [EditOperation(e["old_text"], e["new_text"]) for e in edits_raw]
```

### Layer 3: Tool Registration

```python
@mcp.tool(annotations=ToolAnnotations(
    readOnlyHint=False, destructiveHint=True,
    idempotentHint=False, openWorldHint=False
))
def access_edit(
    path: str,
    edits: list[dict],
    dry_run: bool = False,
) -> dict:
    """Apply search-and-replace edits. Set dry_run=True to preview changes without writing."""
    return adapter.handle_edit(path, edits, dry_run)
```

**Note:** Check if FastMCP supports `list[EditOperationInput]` (typed Pydantic model) in tool signatures. If yes, use typed model. If no, use `list[dict]` + strict validation at adapter boundary.

### Policy Engine / Access Service changes

- `policy_engine.py`: Add `"edit": "write"` to action_map
- `access_service.py`: Add `"edit"` to file-exists check (same block as read actions)
- `access_service.py`: No change to session gate (dry_run uses `read_preview` action)

### Tests (~16)

| # | Test | Category |
|---|------|----------|
| 1 | Single edit dry_run returns preview + diff | Happy path |
| 2 | Single edit success (dry_run=False) → pending_confirmation | Happy path |
| 3 | Multiple edits applied atomically | Happy path |
| 4 | Edits preserve surrounding content unchanged | Content integrity |
| 5 | old_text not found → validation error | Validation |
| 6 | old_text multiple matches → error with count | Validation |
| 7 | Empty edits list → error | Validation |
| 8 | Mixed valid/invalid edits → ALL rejected (atomicity) | Atomicity |
| 9 | Edit on non-existent file → file_not_found error | Validation |
| 10 | Edit on file > 1MB → error | Size guard |
| 11 | Edit on binary file → error | Type guard |
| 12 | Edit path escape → denied | Governance |
| 13 | Edit without session (dry_run=True) → session_required | Governance |
| 14 | Edit pending_confirmation flow (dry_run=False) | Governance |
| 15 | Edit zone deny → denied | Governance |
| 16 | target_pre_hash calculated for edit | Integrity |

### Affected Files

| File | Changes |
|------|---------|
| `file_ops.py` | Add `EditOperation` dataclass, `edit_file()`, `_generate_diff()`, size/binary guards |
| `mcp_adapter.py` | Add `handle_edit()` with dual flow, input validation, tool registration |
| `access_service.py` | Add `"edit"` to file-exists check |
| `policy_engine.py` | Add `"edit": "write"` to action_map |
| `test_mcp_edit.py` | ~16 tests |

### Commits

```
feat(file-ops): add edit_file with atomic validation, diff, and size guard (WP-5a)
feat(mcp): add access_edit tool with dry_run and governance flows (WP-5b)
test(mcp): add 16 tests for access_edit (WP-5c)
```

---

## WP-6: `access_delete` (Medium) — BLOCKED on prerequisites

### Status: Plan ready, not yet approved for implementation

**Prerequisites before WP-6 can start:**

1. ✅ WP-5 complete and tested
2. ⬜ 10-tool set live-tested (Claude Desktop hard-restart + MCP Inspector)
3. ⬜ `ConfirmationHub.create_request()` verified to accept `content=None`
4. ⬜ Payload persistence verified: no empty payload file written when `content=None` (Gemini flag)
5. ⬜ `WriteExecutor` action="delete" must NOT attempt to read payload file
6. ⬜ Hash-check path verified for delete (no content comparison needed)
7. ⬜ `WriteExecutor` extension designed (action="delete" handling)

### Concept-Recap

- **Files only** — directories NOT supported
- `destructiveHint: true`, `idempotentHint: false`
- **ALWAYS** through `pending_confirmation` flow
- **target_pre_hash must match at execution time** — prevents deleting a file that changed after the request was created

### Architecture: 4 Layers

```
Layer 1: file_ops.py         → delete_file() — validates, returns metadata (NO deletion)
Layer 2: write_executor.py   → action="delete" handling (actual deletion)
Layer 3: mcp_adapter.py      → handle_delete() — governance + polling
Layer 4: main()              → access_delete tool registration
```

### Layer 1: `file_ops.py` — `delete_file()`

```python
def delete_file(self, path: str) -> dict:
```

**Logic:**

1. Validate path (`resolve_and_validate_path`)
2. Verify file exists → `FileNotFoundError` if not
3. Verify it's a file → `IsADirectoryError` if directory
4. Return metadata: `{path, abs_path, size}`

Does NOT delete. Returns info for the confirmation request.

### Layer 2: `write_executor.py` — delete action

```python
if action == "delete":
    abs_path = self.file_ops.validate_and_resolve_path(path)
    # CRITICAL: verify target_pre_hash matches current file
    current_hash = calculate_file_hash(abs_path)
    if current_hash != target_pre_hash:
        raise HashMismatchError(...)
    abs_path.unlink()
    self.audit_logger.log_sync(...)
    return {"status": "success", "action": "delete", "path": path}
```

### Layer 3: `mcp_adapter.py` — `handle_delete()`

```python
def handle_delete(self, path: str) -> dict:
    check_access(client, "delete", path)
    if denied: return denied
    
    target_path = file_ops.validate_and_resolve_path(path)
    if not exists: return error("file_not_found")
    if is_dir: return error("directories_not_supported")
    
    target_pre_hash = calculate_file_hash(target_path)
    
    request_id = confirmation_hub.create_request(
        action="delete", path=path, content=None,
        target_pre_hash=target_pre_hash
    )
    
    poll_result = _poll_for_write_approval(request_id)
    return poll_result or pending_confirmation
```

### Layer 4: Tool Registration

```python
@mcp.tool(annotations=ToolAnnotations(
    readOnlyHint=False, destructiveHint=True,
    idempotentHint=False, openWorldHint=False
))
def access_delete(path: str) -> dict:
    """Delete a file. Requires human approval. Directories not supported."""
    return adapter.handle_delete(path)
```

### Policy Engine / Access Service changes

- `policy_engine.py`: Add `"delete": "write"` to action_map
- `access_service.py`: Add `"delete"` to file-exists check

### Tests (~8)

| # | Test | Category |
|---|------|----------|
| 1 | Delete existing file → pending_confirmation | Happy path |
| 2 | Delete non-existent file → file_not_found | Validation |
| 3 | Delete directory → error | Validation |
| 4 | Delete path escape → denied | Governance |
| 5 | Delete zone deny → denied | Governance |
| 6 | Delete poll approved → executed | Polling |
| 7 | Delete poll rejected → rejected | Polling |
| 8 | target_pre_hash calculated for delete | Integrity |

### Affected Files

| File | Changes |
|------|---------|
| `file_ops.py` | Add `delete_file()` (metadata only) |
| `write_executor.py` | Add `action="delete"` with hash verification |
| `confirmation_hub.py` | Verify `content=None` support (prerequisite) |
| `mcp_adapter.py` | Add `handle_delete()`, tool registration |
| `access_service.py` | Add `"delete"` to file-exists check |
| `policy_engine.py` | Add `"delete": "write"` to action_map |
| `test_mcp_delete.py` | ~8 tests |

### Commit

```
feat(mcp): add access_delete tool with governance and hash verification (WP-6)
```

---

## Execution Sequence

```
1. WP-5a: Core edit logic (file_ops.py)
2. WP-5b: Adapter + tool registration (mcp_adapter.py, policy_engine.py, access_service.py)
3. WP-5c: Tests (test_mcp_edit.py)
4. Full suite → 292+ passed
5. Commit + push
6. GATE: Live-test 10-tool set (Claude Desktop restart, MCP Inspector)
7. GATE: Verify content=None in ConfirmationHub + WriteExecutor
8. WP-6: Implementation (if gates pass)
9. Full suite → 300+ passed
10. Commit + push + decide on tag/merge
```

---

## Expected Final State

| Metric | After WP-5 | After WP-6 (if done) |
|--------|-----------|-----------|
| MCP Tools | 10 | 11 |
| Tests | ~292 | ~300 |
| Actions in policy_engine | 10 | 11 |
| Write-like tools | 4 (write, append, edit) | 5 (+delete) |
