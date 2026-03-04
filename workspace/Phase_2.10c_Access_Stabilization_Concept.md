# Phase 2.10c — Access Service Stabilization Concept

**Version:** v0.3.1  
**Date:** 2026-03-04  
**Author:** Claude (IST-Analysis + Implementation) + Mirko (Direction)  
**Reviewers:** ChatGPT (Review 1 + 2), Gemini (Review 1)  
**Status:** Final Draft — Awaiting Mirko GO  
**Predecessor:** Phase 2.10 (Portability), Phase 2.10b (Bug Fixes)

---

## 1. Context

After Phase 2.10 (Portability) and Phase 2.10b (Bug Fixes), the Access Service has two critical runtime failures:

1. **Read Sessions do not work** — External clients cannot read files even after session approval
2. **Workspace Root change does not work** — Switching root via UI produces inconsistent state

**Review History:**
- v0.1.0: Initial IST-analysis by Claude
- v0.2.0: Incorporated ChatGPT review (proof-first, session-family, affected files) + Gemini review (admin type, ENV-first rationale)
- v0.3.0: Incorporated ChatGPT review 2 (security hardening `write: require`, curl.exe, reload_config scope, legacy handler safety) + Gemini GO. Final security discussion with Mirko.

---

## 2. IST-Analysis

### 2.1 CRITICAL: `gepetto_ui` Missing from `clients.yaml`

**Symptom:** All UI operations fail silently.

**Evidence chain:**
- `config.js` → `clientId: "gepetto_ui"`
- `api-client.js` → sends `X-Client-Id: gepetto_ui` header on every request
- `service.yaml` → references `gepetto_ui` in `ip_client_binding` (127.0.0.1, ::1), `visible_client_ids`, `approve_client_ids`
- **`clients.yaml` → NO `gepetto_ui` entry exists**

**Impact:** `check_access()` Step 1 returns `"denied"` / `"unknown_client"` for every UI request. This blocks session approvals, workspace changes, file reads, and pending request management — all from the UI.

**Assessment:** Very likely the **single root cause** disguised as "two bugs".

### 2.2 FileOps Endpoints Pass Wrong Action to Gatekeeper

**Symptom:** Step 0.5 pre-validation (file/directory existence checks) never executes.

**Evidence:** All four FileOps read endpoints in `http_endpoints_fileops.py` call `svc.check_access(client_id, "read", req.path)` instead of the granular actions (`"list"`, `"read_preview"`, `"read_tail"`, `"read_range"`) that `check_access()` Step 0.5 expects.

**Session-Family safety (verified):** `session_manager.check_session(client_id, current_revision)` takes NO action parameter. Sessions are scoped by `client_id` + `root_revision` only. Switching to granular actions will NOT break session validation.

### 2.3 `reload_config()` — Stale References + Incomplete Reload

**Symptom:** After workspace root change, write operations may target old root.

**Issue A — Stale `file_ops` reference:**  
`reload_config()` creates new `FileOperations(self.workspace_root)` but only swaps the `workspace_root` attribute on `WriteExecutor` and `ConfirmationHub`. `WriteExecutor.__init__` stores `self.file_ops = file_ops` as a reference → stale after reload.

Verified by inspection of `confirmation_hub.py`: no other references to FileOperations or workspace path exist except via `write_executor` and `workspace_root` attributes.

**Issue B — ENV ignored:**  
`reload_config()` reads only from `service.yaml`, not ENV. Inconsistent with `__init__()` which uses ENV-first. The `apply_workspace_root_change()` method sets ENV before calling `reload_config()`, so this works *in that flow*, but a standalone `reload_config()` call would ignore ENV.

**Issue C — `clients.yaml` and `zones.yaml` NOT reloaded:**  
`reload_config()` only reloads `service.yaml`. `PolicyEngine` is re-instantiated using `self.zones_config` and `self.clients_config` — but these are the **stale in-memory copies** from `__init__()`. If a client or zone was added/changed (like adding `gepetto_ui`), a reload would use the old data. This is currently not a runtime bug (service restart loads fresh), but it's an architectural deficiency that will bite during hot-reload scenarios.

### 2.4 Legacy Endpoint `/config/workspace`

**Finding:** `http_adapter.py` registers `GET /config/workspace` via a standalone `get_workspace()` function. This is separate from `/ops/workspace/current` (different handler in `http_endpoints_ops_workspace.py`). The UI uses only `/ops/workspace/current` (verified in `access-client.js`).

### 2.5 Security Model Verification

**Ops-Zugang:** NOT controlled by `type: admin`. Ops endpoints use `visible_client_ids` and `approve_client_ids` from `service.yaml`. The `type` field controls: (a) session requirement (`external` = session needed, all others = no session), (b) zone policy lookup in PolicyEngine.

**IP enforcement:** `ip_allowlist_middleware` checks `request.client.host` (direct connection, no `X-Forwarded-For`). `validate_client_id_for_ip()` then validates client ID against IP binding. Caddy proxies from localhost, so `request.client.host` = `127.0.0.1` for all Caddy-routed requests.

**Precondition for `gepetto_ui` as admin:** `gepetto_ui` is bound to `127.0.0.1` and `::1` only via `ip_client_binding`. No LAN exposure. This is the existing guardrail.

---

## 3. Confirmed Bugs (Prioritized)

| # | Bug | Severity | Category |
|---|-----|----------|----------|
| B1 | `gepetto_ui` missing from `clients.yaml` | **CRITICAL** | Root Cause |
| B2 | FileOps endpoints pass `"read"` instead of granular actions | Medium | Design Inconsistency |
| B3 | `reload_config()` stale `file_ops` in WriteExecutor/ConfirmationHub | Medium | Stale Reference |
| B4 | `reload_config()` ignores ENV override | Low | Consistency |
| B5 | `reload_config()` doesn't reload `clients.yaml`/`zones.yaml` | Low | Architectural |
| B6 | Legacy `/config/workspace` endpoint still registered | Low | Hygiene |
| B7 | Fact Sheet outdated | Low | Documentation |
| B8 | `InMemorySessionStore` default path is relative → creates stray `data/` dir at CWD | Low | Portability |

---

## 4. Affected Files Inventory

| File | WP | Change |
|------|-----|--------|
| `services/access/config/clients.yaml` | 2.10c.1 | Add `gepetto_ui` as `admin` client |
| `services/access/adapters/http_endpoints_fileops.py` | 2.10c.2 | Change `"read"` → granular actions in `check_access()` calls |
| `services/access/access_service.py` | 2.10c.3 | Fix `reload_config()`: re-instantiate WriteExecutor, ENV-first, reload all YAMLs |
| `services/access/adapters/http_adapter.py` | 2.10c.4 | Remove legacy `GET /config/workspace` route + `get_workspace()` function |
| `services/access/stores/in_memory_store.py` | 2.10c.3 | Fix default path: relative → explicit `None` (require caller to provide path) |
| `services/access/access-service-factsheet.md` | 2.10c.5 | Full update to current state |

---

## 5. Work Packages

### WP 2.10c.1 — Add `gepetto_ui` to `clients.yaml` + Proof (CRITICAL)

**Implementation:**
```yaml
gepetto_ui:
  type: admin
  description: "Gepetto Workbench UI (Admin)"
  limits:
    max_lines: 0
    max_bytes: 0
    allow_full_file: true
  confirmation:
    read: auto
    write: require      # Defense in depth — UI has no write UI today
    append: require     # Least privilege: admin ops, guarded data plane
```

**Security rationale:** `type: admin` grants session-free access and admin zone policies. `write: require` / `append: require` keeps the confirmation gate for file mutations as defense-in-depth. The UI currently has no write functionality (`access-client.js` has no `writeFile`/`appendFile` methods), so `write: auto` would be unnecessary privilege escalation.

**Precondition:** `gepetto_ui` is bound to localhost only via `ip_client_binding` in `service.yaml` (127.0.0.1, ::1). No LAN exposure.

**Smoke Test (after service restart, before commit):**
```powershell
# 1. Session requests list (Ops read)
curl.exe -s -H "X-Client-Id: gepetto_ui" http://127.0.0.1:8100/ops/sessions/requests | python -m json.tool

# 2. Workspace current (Ops read)
curl.exe -s -H "X-Client-Id: gepetto_ui" http://127.0.0.1:8100/ops/workspace/current | python -m json.tool

# 3. File list (FileOps — proves check_access Step 1 passes)
curl.exe -s -X POST -H "Content-Type: application/json" -H "X-Client-Id: gepetto_ui" -d "{\"path\": \"workspace\"}" http://127.0.0.1:8100/fs/list | python -m json.tool

# 4. Pending list (Ops read)
curl.exe -s -H "X-Client-Id: gepetto_ui" http://127.0.0.1:8100/ops/pending | python -m json.tool
```

**Expected:** All four return HTTP 200 with valid data. No `403`/`unknown_client`.

**Commit:** `fix(access): add gepetto_ui admin client to clients.yaml`

---

### WP 2.10c.2 — Fix FileOps Action Mapping

**Changes in `http_endpoints_fileops.py`:**

| Endpoint | Current | Fixed |
|----------|---------|-------|
| `fs_list` | `check_access(client_id, "read", ...)` | `check_access(client_id, "list", ...)` |
| `fs_read_preview` | `check_access(client_id, "read", ...)` | `check_access(client_id, "read_preview", ...)` |
| `fs_read_tail` | `check_access(client_id, "read", ...)` | `check_access(client_id, "read_tail", ...)` |
| `fs_read_range` | `check_access(client_id, "read", ...)` | `check_access(client_id, "read_range", ...)` |

**Session-Family safety:** Verified — no changes to session logic needed.

**Test impact:** Existing tests in `test_http_adapter.py` and `test_http_integration.py` may assert on `action="read"`. These must be updated to match granular actions.

**Gate:** `python -m pytest tests/` — all tests green.

**Commit:** `fix(access): pass granular actions to check_access in FileOps endpoints`

---

### WP 2.10c.3 — Fix `reload_config()`: Full Reload + Fresh Components

**Changes in `access_service.py` → `reload_config()`:**

```python
def reload_config(self) -> None:
    # 1. Reload ALL config files (not just service.yaml)
    self.service_config = self._load_yaml('service.yaml')
    self.clients_config = self._load_yaml('clients.yaml')
    self.zones_config = self._load_yaml('zones.yaml')
    
    old_root = self.workspace_root
    
    # 2. ENV-first root resolution (consistent with __init__)
    root_str = (
        os.environ.get('GEPETTO_WORKSPACE_ROOT')
        or self.service_config.get('workspace', {}).get('root', '')
    )
    
    try:
        self.workspace_root = Path(root_str).resolve()
    except Exception:
        self.workspace_root = Path(root_str)
    
    # 3. Re-instantiate all file-I/O components (no stale references)
    self.policy_engine = PolicyEngine(
        self.zones_config['zones'],
        self.clients_config['clients'],
        str(self.workspace_root)
    )
    
    self.file_ops = FileOperations(self.workspace_root)
    
    self.write_executor = WriteExecutor(
        workspace_root=self.workspace_root,
        file_ops=self.file_ops,
        audit_logger=self.audit_logger
    )
    
    # Re-wire ConfirmationHub (not re-instantiated: preserves queue state)
    self.confirmation_hub.workspace_root = self.workspace_root
    self.confirmation_hub.write_executor = self.write_executor
    
    # 4. Audit
    self.audit_logger.log_sync(
        client_id="system",
        action="config_reload",
        path="",
        result="success",
        event="config_reloaded",
        old_root=str(old_root),
        new_root=str(self.workspace_root)
    )
```

**Post-fix reference chain invariant:**
```
AccessService.file_ops           → FileOperations(new_root)     ✅ fresh
AccessService.write_executor     → WriteExecutor(new file_ops)  ✅ fresh
AccessService.confirmation_hub
  .write_executor                → same fresh WriteExecutor     ✅ re-wired
  .workspace_root                → new_root                     ✅ re-wired
AccessService.policy_engine      → PolicyEngine(fresh configs)  ✅ fresh
```

**B8 Fix — `InMemorySessionStore` default path:**

The `InMemorySessionStore` (legacy, only used in `test_session_manager.py`) has a relative default path `Path("data/active_sessions.json")` that creates a stray `data/` directory at whatever CWD the process runs from. Fix: change default to `None`. Without a `store_file`, the store operates purely in-memory (correct behavior for unit tests — no filesystem side effects). No `.gitignore` entry — a stray `data/` directory reappearing serves as a canary for regressions.

Changes in `in_memory_store.py`:
- `__init__`: Default `store_file=None` (no implicit path creation)
- All file I/O methods (`_load_from_file`, `_save_to_file_locked`, `get`, `set`, `delete`, `list_active`, `cleanup_expired`): guard with `if self.store_file:` checks
- Without `store_file`: pure in-memory dict, no disk persistence

Test impact: `test_session_manager.py` creates `InMemorySessionStore()` without arguments → now purely in-memory. Tests are actually **better** isolated (no filesystem side effects).

**ConfirmationHub NOT re-instantiated:** Preserves in-flight queue state (`pending_queue.jsonl`, loaded requests). Only root-dependent attributes are re-wired. Verified by inspection: no other FileOperations or workspace path references in `confirmation_hub.py` beyond `write_executor` and `workspace_root`.

**Gate:** `python -m pytest tests/` + workspace change smoke test via UI.

**Commit:** `fix(access): full config reload with fresh component instances in reload_config`

---

### WP 2.10c.4 — Remove Legacy `/config/workspace` Endpoint

**Scope:** Remove `GET /config/workspace` route binding AND the `get_workspace()` handler function from `http_adapter.py`. This handler is exclusively used by the legacy route (verified: `/ops/workspace/current` uses a separate handler in `http_endpoints_ops_workspace.py`).

**Also remove** from `create_app()` factory: `new_app.get("/config/workspace")(get_workspace)`.

**Gate:** Verify no 404 regressions on `/ops/workspace/current`.

**Commit:** `refactor(access): remove legacy /config/workspace endpoint`

---

### WP 2.10c.5 — Update Fact Sheet

**Scope:** Update `access-service-factsheet.md` to reflect:
- `gepetto_ui` as admin client with `write: require`
- Correct endpoint paths (`/ops/workspace/*`, no `/config/workspace`)
- Current code version
- Security model documentation (IP binding, Ops auth via `visible_client_ids`/`approve_client_ids`)

**Commit:** `docs(access): update fact sheet to v1.5.0`

---

## 6. Implementation Order

| Step | WP | Gate |
|------|-----|------|
| 1 | 2.10c.1 — `gepetto_ui` client | Smoke test (4x curl.exe) |
| 2 | 2.10c.2 — Action mapping | `python -m pytest tests/` |
| 3 | 2.10c.3 — `reload_config()` fix | `python -m pytest tests/` + workspace change smoke |
| 4 | 2.10c.4 — Remove legacy endpoint | Verify `/ops/workspace/current` still works |
| 5 | 2.10c.5 — Fact Sheet | Manual review |

---

## 7. Decisions Log

| # | Question | Decision | Decided By |
|---|----------|----------|------------|
| D1 | `gepetto_ui` client type | `admin` with `write: require` / `append: require` | Mirko + Triangle Review (2026-03-04) |
| D2 | Zone paths root-agnostic? | No — zones tied to specific workspace_root | Triangle Review consensus |
| D3 | Remove legacy `/config/workspace`? | Yes — UI uses `/ops/workspace/current` (verified in code) | Verified by Claude, endorsed by reviewers |
| D4 | Session scope by action? | No — sessions are client+revision scoped. Granular actions safe. | Verified in `session_manager.py` |
| D5 | `reload_config()` scope | Reload ALL YAMLs (service + clients + zones), not just service.yaml | ChatGPT Review 2 finding |

---

## 8. Risks & Mitigations

| Risk | Mitigation |
|------|------------|
| `gepetto_ui` as admin: UI compromise = full admin ops | `write: require` keeps data-plane guarded; IP-binding restricts to localhost only |
| Existing tests use `action="read"` | Update test assertions in WP 2.10c.2 |
| `ConfirmationHub` has other stale refs | Verified by code inspection: only `workspace_root` + `write_executor` are root-dependent |
| Removing legacy endpoint breaks unknown consumer | Verified: UI uses `/ops/*`, `get_workspace()` is exclusive to legacy route |
| `reload_config()` now reloads clients/zones | Low risk: fresh data is correct behavior. No known side effects. |
