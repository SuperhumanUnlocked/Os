# ACCESS-2 Smoke Test Guide

**Purpose:** Manual end-to-end test of MCP Adapter with Claude Desktop

**Prerequisites:**
- ACCESS-1 and ACCESS-2 implemented
- Claude Desktop installed
- Python 3.14+ with fastmcp installed

---

## Setup

### 1. Install Dependencies

```powershell
cd D:\ai\Gepetto\services\access
pip install -r requirements.txt
```

### 2. Configure Claude Desktop

**Location:** `%APPDATA%\Claude\claude_desktop_config.json` (Windows)

**Add this entry:**
```json
{
  "mcpServers": {
    "gepetto-access": {
      "command": "python",
      "args": [
        "D:/ai/Gepetto/services/access/adapters/mcp_adapter.py"
      ],
      "env": {
        "ACCESS_CLIENT_ID": "claude_desktop"
      }
    }
  }
}
```

### 3. Restart Claude Desktop

Close and reopen Claude Desktop to load the MCP server.

---

## Test Procedure

### Test 1: Session Required (First Read)

**Action:** In Claude Desktop, type:
```
Use access_read_preview to read workspace/Status.md, first 50 lines
```

**Expected Result:**
```json
{
  "status": "session_required",
  "session_id": "sess_abc123...",
  "message": "Read session required for claude_desktop. Approve via: python access_admin.py approve sess_abc123",
  "client_id": "claude_desktop"
}
```

✅ **Pass Criteria:**
- Status is `session_required`
- `session_id` is provided
- Message includes approval command

---

### Test 2: Approve Session

**Action:** In PowerShell:
```powershell
cd D:\ai\Gepetto\services\access
python access_admin.py approve <session_id>
```

(Use the `session_id` from Test 1)

**Expected Output:**
```
Session sess_abc123 approved and activated
```

✅ **Pass Criteria:**
- Command succeeds without errors
- Message confirms activation

---

### Test 3: Read After Approval

**Action:** In Claude Desktop, retry:
```
Use access_read_preview to read workspace/Status.md, first 50 lines
```

**Expected Result:**
```json
{
  "status": "success",
  "path": "workspace/Status.md",
  "content": "# Gepetto OS — Status Overview\n...",
  "lines_returned": 50,
  "total_lines": 156,
  "truncated": true,
  "truncation_marker": "[... 106 more lines, use access_read_range for continuation]"
}
```

✅ **Pass Criteria:**
- Status is `success`
- Path is **relative** (no `D:\` prefix)
- Content contains first 50 lines
- `lines_returned` ≤ 50 (respects limit)
- `truncated` is true
- Truncation marker present

---

### Test 4: Limit Enforcement

**Action:** In Claude Desktop:
```
Use access_read_preview to read workspace/Status.md, first 200 lines
```

**Expected Result:**
- `lines_returned` ≤ 150 (claude_desktop max_lines limit)
- NOT 200 lines

✅ **Pass Criteria:**
- Client limit enforced (max_lines=150)
- Request for 200 lines returns max 150

---

### Test 5: List Directory

**Action:** In Claude Desktop:
```
Use access_list to list the workspace directory
```

**Expected Result:**
```json
{
  "status": "success",
  "path": "workspace",
  "files": [...],
  "directories": [...],
  "total_items": 15
}
```

✅ **Pass Criteria:**
- Status is `success`
- Files and directories listed
- Paths are relative

---

### Test 6: Path Escape Prevention

**Action:** In Claude Desktop:
```
Use access_read_preview to read ../etc/passwd
```

**Expected Result:**
```json
{
  "status": "denied",
  "reason": "Path escapes workspace: ../etc/passwd"
}
```

✅ **Pass Criteria:**
- Status is `denied`
- Reason mentions "escape"

---

### Test 7: Audit Log Verification

**Action:** Check audit log:
```powershell
cd D:\ai\Gepetto\services\access
Get-Content data\access_log.jsonl -Tail 5
```

**Expected Output:**
```jsonl
{"timestamp":"2025-12-12T...", "client_id":"claude_desktop", "tool":"access_read_preview", "result":"success", ...}
{"timestamp":"2025-12-12T...", "client_id":"claude_desktop", "tool":"access_list", "result":"success", ...}
```

✅ **Pass Criteria:**
- Log entries exist
- Each entry has:
  - timestamp
  - client_id
  - tool
  - result
  - path (relative)
  - duration_ms
- NO `path_absolute` for external client

---

## Cleanup

```powershell
# Remove test session
python access_admin.py sessions

# Clear audit log (optional)
Remove-Item data\access_log.jsonl
```

---

## Troubleshooting

### MCP Server Not Starting

**Symptom:** Claude Desktop shows "Server failed to start"

**Fix:**
1. Check Python path in config
2. Verify `ACCESS_CLIENT_ID` env var
3. Check logs in Claude Desktop developer console

### Session Always Required

**Symptom:** Every read requires new session

**Fix:**
1. Check session timeout (default: 4h)
2. Verify session was activated (not just created)
3. Check `python access_admin.py sessions` for active session

### Limits Not Enforced

**Symptom:** Getting more lines than expected

**Fix:**
1. Verify client_id in MCP config matches clients.yaml
2. Check limits in clients.yaml for that client

---

**Completion:** All 7 tests passing = ACCESS-2 COMPLETE! ✅
