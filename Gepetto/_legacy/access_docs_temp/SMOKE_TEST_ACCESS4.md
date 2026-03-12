# ACCESS-4 Smoke Test Guide

**Version:** 1.0.0  
**Date:** 2025-12-13  
**Purpose:** Verify HTTP Adapter functionality from Spark

---

## Prerequisites

**On Windows (192.168.50.5):**
- [ ] HTTP Adapter running: `.\start_http_adapter.ps1`
- [ ] Firewall allows port 8100 from Spark IP
- [ ] `service.yaml` has correct IP binding

**On Spark (192.168.50.197):**
- [ ] Can reach Windows: `ping 192.168.50.5`
- [ ] Port 8100 accessible: `nc -zv 192.168.50.5 8100`

---

## Test Sequence

### Test 1: Health Check (No Auth)

```bash
curl -s http://192.168.50.5:8100/health | jq .
```

**Expected:**
```json
{
  "status": "healthy",
  "service": "Gepetto Access Service",
  "version": "1.0.0",
  "http_enabled": true,
  "ip_allowlist_count": 2,
  "workspace_configured": true
}
```

---

### Test 2: Workspace Config

```bash
curl -s http://192.168.50.5:8100/config/workspace | jq .
```

**Expected:**
```json
{
  "status": "success",
  "workspace_root": "D:\\ai"
}
```

**Note:** `allowed_roots` is intentionally NOT exposed for security.

---

### Test 3: Read Preview (Header-First Identity)

**Using Header (Recommended):**
```bash
curl -s -X POST http://192.168.50.5:8100/fs/read_preview \
  -H "Content-Type: application/json" \
  -H "X-Access-Client-Id: spark_llm" \
  -d '{"path": "workspace/Status.md", "lines": 20}' | jq .
```

**Using Body (Also Works):**
```bash
curl -s -X POST http://192.168.50.5:8100/fs/read_preview \
  -H "Content-Type: application/json" \
  -d '{"client_id": "spark_llm", "path": "workspace/Status.md", "lines": 20}' | jq .
```

**Expected:**
```json
{
  "status": "success",
  "path": "workspace/Status.md",
  "content": "# Gepetto OS – Status Overview\n\n...",
  "lines_returned": 20,
  "total_lines": 156,
  "truncated": true
}
```

---

### Test 4: List Directory

```bash
curl -s -X POST http://192.168.50.5:8100/fs/list \
  -H "Content-Type: application/json" \
  -H "X-Access-Client-Id: spark_llm" \
  -d '{"path": "workspace"}' | jq .
```

**Expected:**
```json
{
  "status": "success",
  "path": "workspace",
  "files": ["Status.md", "readme.md", ...],
  "directories": ["docs", ...]
}
```

---

### Test 5: Read Tail

```bash
curl -s -X POST http://192.168.50.5:8100/fs/read_tail \
  -H "Content-Type: application/json" \
  -H "X-Access-Client-Id: spark_llm" \
  -d '{"path": "workspace/Status.md", "lines": 10}' | jq .
```

**Expected:**
```json
{
  "status": "success",
  "content": "...\n**Last Updated:** 2025-12-13",
  "lines_returned": 10
}
```

---

### Test 6: Read Range

```bash
curl -s -X POST http://192.168.50.5:8100/fs/read_range \
  -H "Content-Type: application/json" \
  -H "X-Access-Client-Id: spark_llm" \
  -d '{"path": "workspace/Status.md", "start": 1, "end": 5}' | jq .
```

**Expected:**
```json
{
  "status": "success",
  "content": "# Gepetto OS – Status Overview\n\n**Version:** v4.10.0",
  "lines_returned": 5
}
```

---

### Test 7: Write (Should Return 202 Pending)

```bash
curl -s -X POST http://192.168.50.5:8100/fs/write \
  -H "Content-Type: application/json" \
  -H "X-Access-Client-Id: spark_llm" \
  -d '{"path": "workspace/http_test.md", "content": "# HTTP Test\n\nThis is a test."}' | jq .
```

**Expected:**
```json
{
  "status": "pending_confirmation",
  "request_id": "req_abc123",
  "path": "workspace/http_test.md",
  "action": "write",
  "expires_at": "2025-12-13T15:00:00Z",
  "message": "Write requires confirmation. Use: python access_admin.py approve req_abc123"
}
```

**Verify NOT Executed:**
```bash
# On Windows
ls D:\ai\workspace\http_test.md
# Should NOT exist yet
```

---

### Test 8: Approve Write (On Windows)

```powershell
cd D:\ai\Gepetto\services\access
python access_admin.py list
python access_admin.py approve req_abc123
```

**Verify Executed:**
```powershell
type D:\ai\workspace\http_test.md
# Should show: "# HTTP Test\n\nThis is a test."
```

**Cleanup:**
```powershell
del D:\ai\workspace\http_test.md
```

---

### Test 9: Wrong Client ID (Should Fail)

```bash
curl -s -X POST http://192.168.50.5:8100/fs/read_preview \
  -H "Content-Type: application/json" \
  -H "X-Access-Client-Id: access_admin" \
  -d '{"path": "workspace/Status.md", "lines": 10}' | jq .
```

**Expected:**
```json
{
  "status": "denied",
  "reason": "client_id 'access_admin' not allowed for IP 192.168.50.197"
}
```

---

### Test 10: Identity Mismatch (Should Fail)

```bash
curl -s -X POST http://192.168.50.5:8100/fs/read_preview \
  -H "Content-Type: application/json" \
  -H "X-Access-Client-Id: spark_llm" \
  -d '{"client_id": "gepetto_router", "path": "workspace/Status.md", "lines": 10}' | jq .
```

**Expected:**
```json
{
  "status": "denied",
  "reason": "Identity mismatch: header='spark_llm', body='gepetto_router'"
}
```

---

### Test 11: Path Traversal (Should Fail)

```bash
curl -s -X POST http://192.168.50.5:8100/fs/read_preview \
  -H "Content-Type: application/json" \
  -H "X-Access-Client-Id: spark_llm" \
  -d '{"path": "../../../etc/passwd", "lines": 10}' | jq .
```

**Expected:**
```json
{
  "status": "error",
  "error": "PathValidationError",
  "message": "Path traversal detected"
}
```

---

## Audit Log Verification (On Windows)

Check that all requests are logged with `client_ip` and `correlation_id`:

```powershell
type D:\ai\Gepetto\services\access\data\access_log.jsonl | Select-String "192.168.50.197"
```

**Expected Entry Format:**
```json
{
  "timestamp": "2025-12-13T14:30:00Z",
  "client_id": "spark_llm",
  "action": "read_preview",
  "path": "workspace/Status.md",
  "result": "success",
  "client_ip": "192.168.50.197",
  "correlation_id": "http_abc12345",
  "lines_returned": 20
}
```

---

## Success Criteria

- [ ] Health endpoint accessible without auth
- [ ] All read operations work with `spark_llm` client
- [ ] Write operations return 202 pending
- [ ] Approved writes execute correctly
- [ ] Wrong client_id rejected (403)
- [ ] Identity mismatch rejected (403)
- [ ] Path traversal blocked (400)
- [ ] Audit log contains `client_ip` + `correlation_id`
- [ ] File NOT written until approved

---

## Troubleshooting

**Problem:** `Connection refused`
- Check if HTTP adapter is running on Windows
- Check firewall: `netsh advfirewall firewall show rule name=all | Select-String "8100"`

**Problem:** `IP not in allowlist`
- Verify Spark IP in `service.yaml`: `192.168.50.197`
- Restart HTTP adapter after config change

**Problem:** `client_id not allowed for IP`
- Check `ip_client_binding` in `service.yaml`
- Ensure `spark_llm` is listed for `192.168.50.197`

**Problem:** Write executes immediately
- BUG! Writes should ALWAYS be pending
- Check `confirmation_hub.create_request()` is called

---

**Maintainer:** Mirko Kubin  
**Last Updated:** 2025-12-13
