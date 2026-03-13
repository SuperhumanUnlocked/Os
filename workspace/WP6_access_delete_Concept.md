# WP-6: `access_delete` — Implementation Concept v2.0

**Version:** 2.0 (Post-Triangle-Review, ready for implementation)  
**Author:** Claude (Implementor)  
**Reviewed by:** ChatGPT (Architecture), Gemini (Sanity Check)  
**Branch:** `feature/2.20-target-structure`  
**Prerequisite:** WP-5 complete (294 tests), Live-Test Gate passed (16/16)

---

## 0. Triangle Review Decisions

| # | Issue | Decision | Raised by |
|---|-------|----------|-----------|
| R1 | Hash re-verification in WriteExecutor | **Removed.** ConfirmationHub is sole authority for stale-target rejection. WriteExecutor executes, doesn't re-adjudicate. | ChatGPT |
| R2 | `_require_read_session()` in handle_delete | **Removed.** Existing write tools don't session-gate. Delete follows same pattern: `check_access()` → policy → confirmation. Verified: `handle_write` has no session gate. | ChatGPT |
| R3 | Downstream audit for `payload_file=None` | **Required in WP-6a.** `admin.py` line 130 crashes on `Path(None)`. `cmd_show` prints `None` as preview text. Must fix. | Gemini |
| R4 | Defensive assertion for payload-required actions | **Added.** WriteExecutor checks `payload_file is None` for write/append/edit → hard error. Prevents silent corruption. | ChatGPT+Gemini |
| R5 | `_calculate_hash` duplication | **Not needed in WriteExecutor.** Since hash verification is ConfirmationHub-only, WriteExecutor doesn't need the helper for delete at all. | ChatGPT |
| R6 | `abs_path` in `delete_file()` return | **Internal helper result only.** Not propagated to tool response. Acceptable. | ChatGPT |
| R7 | Admin display for payload-less requests | **Must be action-aware.** Show path + target_pre_hash + file metadata instead of preview text. | ChatGPT |
| R8 | Test path-traversal status wording | **Use actual status value.** Tests assert on real MCP response (`denied` vs `error`), not assumed category. | ChatGPT |

---

## 1. Gate Analysis Results (content=None)

All 4 gates failed as expected. Fixes are part of WP-6a.

| Gate | Check | Status | Root Cause |
|------|-------|--------|------------|
| 3 | `create_request()` accepts `content=None` | ❌ | `content: str` (not Optional), 3 crashers at lines 138, 143, 161 |
| 4 | No payload file when `content=None` | ❌ | Payload always written unconditionally |
| 5 | `WriteExecutor` skips payload read for delete | ❌ | Always reads payload, no `"delete"` branch |
| 6 | Hash-check path for delete | ❌ | Payload hash always verified in `approve_request()` |

---

## 2. Implementation Plan — 3 Commits

### Commit 1 (WP-6a): Prerequisite Fixes — `content=None` Support

**Scope:** Make existing infrastructure None-safe. Zero behavior change for write/append/edit.

#### File: `Gepetto/M2/flow/confirmation_hub.py`

**A) Change `create_request()` signature:**

```python
def create_request(self,
                  client_id: str,
                  action: str,
                  path: str,
                  content: Optional[str],          # ← was: str
                  target_pre_hash: Optional[str] = None) -> str:
```

**B) Replace payload persistence block (lines 137–143):**

```python
# Store payload in temp file (only if content provided)
if content is not None:
    payload_file = self.payload_dir / f"{request_id}.txt"
    payload_file.write_text(content, encoding='utf-8')
    payload_hash = self._calculate_hash(payload_file)
    preview = content[:200] if len(content) > 200 else content
    payload_bytes = len(content.encode('utf-8'))
    payload_file_rel = str(payload_file.relative_to(self.workspace_root.parent))
else:
    payload_file = None
    payload_hash = None
    preview = None
    payload_bytes = 0
    payload_file_rel = None
```

**C) Update event dict (around line 152):**

Fields `payload_file`, `payload_hash`, `preview` may now be `None`.
`payload_bytes` is `0` for delete.

**D) Guard `approve_request()` payload hash verification (around line 285):**

```python
# Verify payload integrity (skip for payload-less actions like delete)
if created["payload_file"] is not None:
    payload_file = Path(created["payload_file"])
    if not payload_file.is_absolute():
        payload_file = self.workspace_root.parent / payload_file
    expected_hash = created["payload_hash"]
    if not self._verify_hash(payload_file, expected_hash):
        # ... existing rejection logic unchanged ...
```

**E) Guard `_cleanup_payload()` (line ~638):**

```python
if created["payload_file"] is None:
    return  # No payload to clean (e.g., delete action)
payload_file = Path(created["payload_file"])
```

#### File: `Gepetto/EC/file_service/write_executor.py`

**F) Restructure `execute()` — early return for delete, defensive assertion for payload actions:**

```python
def execute(self, request: Dict) -> Dict:
    action = request["action"]
    path = request["path"]
    
    try:
        target_path = self.file_ops.validate_and_resolve_path(path)
        
        # DELETE: no payload involved, just remove target
        if action == "delete":
            if not target_path.exists():
                return {"status": "error", "error": f"File no longer exists: {path}"}
            if not target_path.is_file():
                return {"status": "error", "error": f"Not a file: {path}"}
            
            file_size = target_path.stat().st_size
            target_path.unlink()
            
            return {
                "status": "success",
                "action": "delete",
                "bytes_deleted": file_size
            }
        
        # WRITE/APPEND/EDIT: require payload file
        if request.get("payload_file") is None:
            return {
                "status": "error",
                "error": f"Action '{action}' requires payload but payload_file is None"
            }
        
        payload_file = Path(request["payload_file"])
        if not payload_file.is_absolute():
            payload_file = self.workspace_root.parent / payload_file
        content = payload_file.read_text(encoding='utf-8')
        
        if action == "write":
            result = self.file_ops.write_file(path, content)
            bytes_written = len(content.encode('utf-8'))
        elif action == "append":
            result = self.file_ops.append_file(path, content)
            bytes_written = len(content.encode('utf-8'))
        else:
            return {"status": "error", "error": f"Unknown action: {action}"}
        
        return {"status": "success", "bytes_written": bytes_written}
    
    except Exception as e:
        return {"status": "error", "error": str(e)}
```

**Key design point (R1):** WriteExecutor does NOT re-verify `target_pre_hash` for delete.
That verification happens in `ConfirmationHub.approve_request()` at approval time.
WriteExecutor handles runtime filesystem realities only (file gone, locked, permission).

**Key design point (R4):** Defensive assertion — if somehow a write/append/edit request
arrives without a payload, it fails hard instead of silently corrupting.

#### File: `Gepetto/M2/admin.py`

**G) Make `cmd_show()` action-aware for payload-less requests:**

```python
# Replace the preview block (lines 101-108):
if created['preview'] is not None:
    print(f"Content Preview (first 200 chars):")
    print("---")
    print(created['preview'])
    print("---")
else:
    print(f"Action: {created['action']} (no content payload)")
    print(f"Target Hash: {created.get('target_pre_hash', 'N/A')}")

print()

if created['payload_hash'] is not None:
    print(f"Payload Hash:   {created['payload_hash']}")
print(f"Target Hash:    {created.get('target_pre_hash', 'None')}")
print(f"Payload Size:   {created['payload_bytes']} bytes")
```

**H) Guard `cmd_show_payload()` against None payload_file (line ~130):**

```python
if created["payload_file"] is None:
    print(f"No payload file (action: {created['action']})")
    return
payload_file = Path(created["payload_file"])
```

**I) Guard `cmd_show_context()` similarly if it accesses payload_file.**

#### Commit message:
```
refactor(flow): support content=None in ConfirmationHub, WriteExecutor, admin CLI (WP-6a)
```

#### Tests for WP-6a (~5):
1. `create_request()` with `content=None` → no payload file on disk, event has `payload_file=None`
2. `create_request()` with content (existing behavior) → still works unchanged
3. `approve_request()` for content=None request → skips payload hash check, passes to executor
4. `WriteExecutor.execute()` with `action="delete"` → deletes file, returns success
5. `WriteExecutor.execute()` with `action="write"` and `payload_file=None` → returns hard error (R4 assertion)

---

### Commit 2 (WP-6b): `access_delete` Tool Implementation

**Scope:** New tool through all 4 layers.

#### Layer 1: `Gepetto/EC/file_service/file_ops.py` — `delete_file()`

```python
def delete_file(self, path: str) -> dict:
    """
    Validate path and return metadata for deletion. Does NOT delete.
    """
    abs_path, rel_path = resolve_and_validate_path(
        self.workspace_root, path
    )
    
    if not abs_path.exists():
        raise FileNotFoundError(f"File not found: {rel_path}")
    
    if abs_path.is_dir():
        raise IsADirectoryError(f"Cannot delete directory: {rel_path}")
    
    return {
        "path": str(rel_path),
        "abs_path": abs_path,   # internal use only, not in tool response
        "size": abs_path.stat().st_size
    }
```

#### Layer 2: Already done in WP-6a (WriteExecutor delete branch)

#### Layer 3: `Gepetto/EC/file_service/adapters/mcp_adapter.py` — `handle_delete()`

```python
def handle_delete(self, path: str) -> dict:
    """Handle access_delete tool call."""
    self._ensure_config_freshness()
    start_time = time.time()
    
    # Policy check — same pattern as handle_write/handle_append (R2: no session gate)
    decision = self.access_service.check_access(self.client_id, "delete", path)
    
    if decision.status == "denied":
        self._write_audit_log({...})  # same pattern as handle_write
        return {"status": "denied", "reason": decision.reason}
    
    # Validate file exists and is deletable
    try:
        meta = self.file_ops.delete_file(path)
    except FileNotFoundError:
        return {"status": "error", "error": "file_not_found",
                "message": f"File not found: {path}"}
    except IsADirectoryError:
        return {"status": "error", "error": "directory_not_supported",
                "message": f"Cannot delete directories: {path}"}
    except Exception as e:
        return {"status": "error", "error": "validation_failed",
                "message": str(e)}
    
    # Calculate target_pre_hash (always, for delete)
    target_pre_hash = self._calculate_file_hash(meta["abs_path"])
    
    # Create pending request (content=None for delete)
    request_id = self.confirmation_hub.create_request(
        client_id=self.client_id,
        action="delete",
        path=path,
        content=None,
        target_pre_hash=target_pre_hash
    )
    
    # Audit
    self._write_audit_log({...})  # same pattern
    
    # Approval polling
    poll_result = self._poll_for_write_approval(request_id)
    if poll_result:
        return poll_result
    
    return {
        "status": "pending_confirmation",
        "request_id": request_id,
        "message": f"Delete request created for: {path}",
        "target_pre_hash": target_pre_hash
    }
```

#### Layer 4: Tool Registration in `main()`

```python
@mcp.tool(annotations=ToolAnnotations(
    readOnlyHint=False, destructiveHint=True,
    idempotentHint=False, openWorldHint=False
))
def access_delete(
    path: Annotated[str, Field(description="Relative workspace path")],
) -> dict:
    """Delete a file. Requires human approval. Directories not supported."""
    return adapter.handle_delete(path)
```

#### Policy/Access changes:

- `policy_engine.py`: Add `"delete": "write"` to `action_map`
  - Note (R8): delete is write-class permission but requires file to exist (like append, unlike write which can create)
- `access_service.py`: Add `"delete"` to the action list that requires target file to exist

#### Commit message:
```
feat(mcp): add access_delete tool with governance and hash verification (WP-6b)
```

---

### Commit 3 (WP-6c): Tests

**File:** `Gepetto/EC/file_service/tests/test_mcp_delete.py`

| # | Test | Assertion |
|---|------|-----------|
| 1 | Delete existing file → pending_confirmation | status=pending_confirmation, request_id present |
| 2 | Delete non-existent file → error | status=error, error=file_not_found |
| 3 | Delete directory → error | status=error, error=directory_not_supported |
| 4 | Delete path traversal → boundary error | Assert actual status/reason from MCP layer (R8) |
| 5 | Delete zone deny → denied | status=denied, zone policy blocks |
| 6 | Delete approved → executed | Mock approval, file removed from disk, returns bytes_deleted |
| 7 | Delete rejected → rejected | Mock rejection, file still exists on disk |
| 8 | target_pre_hash calculated | Capture create_request kwargs, verify hash present, content=None |

#### Commit message:
```
test(mcp): add access_delete tests (WP-6c)
```

---

## 3. Compatibility Sweep (R3 — Gemini flag)

Files that access `payload_file`, `payload_hash`, or `preview` from created events:

| File | Access | Fix needed |
|------|--------|------------|
| `M2/admin.py` `cmd_show()` | `created['preview']`, prints directly | Yes — guard with None check, show action-based display |
| `M2/admin.py` `cmd_show_payload()` | `Path(created["payload_file"])` | Yes — crashes on None, needs early return |
| `M2/admin.py` `cmd_show_context()` | May access payload_file | Check and guard |
| `M2/flow/confirmation_hub.py` `approve_request()` | `Path(created["payload_file"])` | Yes — guarded in WP-6a change D |
| `M2/flow/confirmation_hub.py` `_cleanup_payload()` | `Path(created["payload_file"])` | Yes — guarded in WP-6a change E |
| `EC/file_service/write_executor.py` | `Path(request["payload_file"])` | Yes — restructured in WP-6a change F |

All downstream JSONL event consumers must treat `payload_file`, `payload_hash`, `preview` as nullable. The `action` field is the discriminator — not `payload_file` presence.

---

## 4. Responsibility Split (Final, per R1)

```
┌─────────────────────────────┐
│  ConfirmationHub            │
│  (Approval Layer — M²)      │
│                             │
│  ✓ payload_hash integrity   │
│  ✓ target_pre_hash match    │
│  ✓ expiry enforcement       │
│  ✓ approval/rejection flow  │
└──────────────┬──────────────┘
               │ approved request
               ▼
┌─────────────────────────────┐
│  WriteExecutor              │
│  (Execution Layer — EC)     │
│                             │
│  ✓ path validation          │
│  ✓ read payload (if any)    │
│  ✓ perform filesystem op    │
│  ✓ handle runtime failures  │
│  ✗ NO hash re-verification  │
│  ✗ NO approval decisions    │
└─────────────────────────────┘
```

---

## 5. Non-Goals (Explicit)

- No directory deletion — files only
- No recursive delete
- No soft-delete / trash
- No undo — governance flow IS the safety net
- No shared util refactor for `_calculate_hash` (not needed per R5)
- No `_require_read_session()` for delete (per R2)

---

## 6. Expected Final State

- **11 tools** total (7 Read + 4 Write)
- **~302+ tests** passing (294 + ~5 WP-6a + ~8 WP-6c)
- `Smoke_Test_MCP_Tools.md` extended with T16–T18 (delete tests)
- `master.md` tool count updated
