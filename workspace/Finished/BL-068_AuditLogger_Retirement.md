# BL-068 — AuditLogger Retirement
## Concept Document v1.2 (σ-Pivot Sweep, post AP-1 Repo-Grep)

**Origin:** Lifted from BL-05X v0.7 (Axis A2) during BL-Split 2026-05-21.
**Depends on:** Nothing. Parallel-executable with BL-05X.
**Triangle Pflicht:** **No** (σ-pivot-mechanical, no architecture trade-offs).
**Estimated size:** M.

---

## 1. Context

### 1.1 σ-pivot evidence

Two independent writer paths fill `access_log.jsonl` (40 MB on disk):

**Writer Path A — `Gepetto/M2/audit_logger.py` (216 LOC, AuditLogger class):**

| Method | Productive call-sites | Test call-sites |
|---|---|---|
| `log_sync` | 4 (2 in `access_service.py` pending-write flow, 2 in `confirmation_hub.py` approve success/failure paths) | n/a |
| `log_with_context` | 61 (4 HTTP endpoint files: fileops=20, ops_clients=18, ops_pending=11, ops_sessions=12) | n/a |
| `log_worker_event` | **0** | 9 in `test_worker_audit.py` |

**Writer Path B — `Gepetto/EC/file_service/adapters/mcp_adapter.py` (`_write_audit_log` method):**

| Method | Productive call-sites | Test call-sites |
|---|---|---|
| `_write_audit_log` | 30 (post-action observer writes throughout MCP tools) | n/a |

Both writer paths write to the **same** `access_log.jsonl` file via direct JSONL append.

**Readers of `access_log.jsonl`:**

| Reader | Count | Notes |
|---|---|---|
| Productive code | **0** | Verified via repo-wide search |
| Test code | **1** | `test_workspace_root_per_client.py::_read_audit_events` — 5 tests assert correlation_id propagation via JSONL parse |

The single test-reader is an **artifact of test convenience**, not a productive audit consumer. The correlation_id semantics it verifies are also recorded in `executed_requests` (productive audit path) — test can be migrated to SQLite query or replaced by direct field assertion.

**Parallel functional audit path exists:** `executed_requests` table in `access.db` is actively queried by `get_latest_denial` and `get_last_executed`, with 24h cleanup. That is the *consumed* audit surface — SQLite, not JSONL.

Classic σ-pivot pathology (cf. BL-067 PIII-15): operations-surface with zero productive consumer coverage.

### 1.2 Important clarification

This BL retires the legacy JSONL `AuditLogger`, **not the audit concept itself**. The system retains `executed_requests` as operational audit until Epoptis becomes the authoritative unified audit sink in future architecture.

### 1.3 Why σ-pivot-mechanical, not Triangle-relevant

There is no architectural trade-off. The dead code surface is verified:
- `log_worker_event` has zero productive call-sites (only tests for the method itself)
- `access_log.jsonl` has zero productive readers anywhere in the repo
- The single test-reader (`test_workspace_root_per_client.py::_read_audit_events`) verifies correlation_id propagation — semantics also available in `executed_requests` SQLite path
- `executed_requests` covers the functional audit need that consumers actually have
- `confirmation_hub.py` `_write_event`/`_load_queue` is the **pending-state-authoritative** persistence (writes/reads `pending_queue.jsonl`), independent from `access_log.jsonl`. Pending lifecycle remains intact.

Removal is mechanical: drop the class, strip ~95 productive call-sites across two writer paths, delete dead tests, migrate one test-reader, retire the config field.

---

## 2. Justification Gate (Step 2b)

| # | Question | Answer | Evidence |
|---|---|---|---|
| 1 | Simplifies architecture? | **YES** | ~600 LOC audit-call-noise removed from endpoints + service code; 216 LOC class deleted; stops future growth of the 40 MB legacy log |
| 2 | Eliminates (vs. relocates) complexity? | **YES, strictly** | Dead-class removal; no relocation |
| 3 | Unblocks downstream WP? | **MEDIUM** | Clears slate for future Epoptis observability contract; no legacy AuditLogger to compete with |
| 4 | Fixes demonstrated problem? | **YES** | Dead AuditLogger violates Local Cohesion and Observable Encapsulation: it exposes an audit-looking surface with no consumer and no authoritative observability role. 40 MB write-to-nobody is operational waste. |
| 5 | Resolves Target Architecture mismatch? | **YES** | Zero-consumer audit surface violates σ-pivot principle |

**Verdict:** PASS. σ-pivot-mechanical sweep.

---

## 3. Open Questions

None. No architecture trade-offs. AP-1 repo-grep (2026-05-22) confirmed:
- Two writer paths (`AuditLogger` + `MCPAdapter._write_audit_log`), zero productive readers.
- One test-reader exists; migration to `executed_requests` query is straightforward.
- `ConfirmationHub` pending-state persistence is independent and unaffected.
- `test_audit_logger.py` does **not** exist (removed earlier or never created).

---

## 4. Non-Scope

- No replacement audit system is introduced.
- `executed_requests` schema and behaviour remain unchanged.
- Epoptis audit contract is not designed in this BL.
- `access_log.jsonl` file deletion is manual operator cleanup post-merge (the BL does not delete the existing file from disk).

---

## 5. Affected Components

### Productive code

| File | Action | Notes |
|---|---|---|
| `Gepetto/M2/audit_logger.py` (216 LOC) | DELETE | Entire class |
| `Gepetto/EC/file_service/access_service.py` | EDIT | Remove import, init (lines 69, 315–317, 345, 348), 2 `log_sync` call-sites (400, 562), `audit_log_path` config-field load + `self.audit_log_path` attribute |
| `Gepetto/EC/file_service/adapters/mcp_adapter.py` | EDIT | **Second writer path.** Remove `audit_log_path` constructor param (line 91), init block (130–142 incl. `audit_store_absolute`), `_write_audit_log` method (~14 LOC), all 30 `_write_audit_log` call-sites |
| `Gepetto/EC/file_service/write_executor.py` | EDIT | Remove `audit_logger` constructor param + docstring reference (lines 50, 57) |
| `Gepetto/EC/file_service/adapters/http_endpoints_fileops.py` | EDIT | 20 `log_with_context` call-sites |
| `Gepetto/EC/file_service/adapters/http_endpoints_ops_clients.py` | EDIT | 18 `log_with_context` call-sites |
| `Gepetto/EC/file_service/adapters/http_endpoints_ops_pending.py` | EDIT | 11 `log_with_context` call-sites |
| `Gepetto/EC/file_service/adapters/http_endpoints_ops_sessions.py` | EDIT | 12 `log_with_context` call-sites |
| `Gepetto/M2/flow/confirmation_hub.py` | EDIT | 2 `self.audit.log_sync(...)` calls in approve success/failure paths (361, 389), `audit_logger` constructor param dropped (57), `self.audit` attribute removed |
| `Gepetto/M2/service.py` | EDIT | Docstring comment mention of `AuditLogger` (line 62) cleaned |

### Configuration

| File | Action | Notes |
|---|---|---|
| `Gepetto/EC/file_service/config/service.yaml` | EDIT | `audit_log_path` field removed |
| `Gepetto/EC/file_service/config/service.yaml.example` | EDIT | `audit_log_path` field removed |
| `Gepetto/EC/file_service/config/service.yaml.template` | EDIT | `audit_log_path` field removed |

### Test files

| File | Action | Notes |
|---|---|---|
| `Gepetto/M2/tests/test_worker_audit.py` (~200 LOC) | DELETE | Tests `log_worker_event` + `log_sync` + `log_with_context` against zero-consumer AuditLogger |
| `Gepetto/EC/file_service/tests/test_write_executor.py` | EDIT | Remove `AuditLogger` import + Mock fixture, drop `audit_logger`-param from WriteExecutor instantiation |
| `Gepetto/M2/flow/tests/test_confirmation_hub.py` | EDIT | Remove `AuditLogger` import + `mock_audit_logger` fixture (89–91), drop `audit_logger`-param from all 4 hub instantiations (98, 420, 460, 508), drop 2 audit-related assertions (202–203) |
| `Gepetto/EC/file_service/tests/test_workspace_root_per_client.py` | EDIT (migrate) | Single test-reader of `access_log.jsonl`. Migrate `_read_audit_events` (218) to query `executed_requests` table, OR drop 5 audit-event assertions if correlation_id verification redundant with existing tests |
| `Gepetto/EC/file_service/tests/conftest.py` | EDIT | Remove `audit_file` fixture (61), `audit_log_path` config entry (76), `audit_log_path=` constructor arg (128) |
| `Gepetto/EC/file_service/tests/test_client_settings.py` | EDIT | Remove `audit_log_path` from 2 config fixtures (80, 261) |
| `Gepetto/EC/file_service/tests/test_http_adapter.py` | EDIT | Remove `audit_log_path` from 6 config blocks (150, 405, 508, 599, 738, 873) |
| `Gepetto/EC/file_service/tests/test_mcp_governance.py` | EDIT | Drop `audit_log_path=` constructor arg (623) |
| `Gepetto/EC/file_service/tests/test_mcp_writes.py` | EDIT | Drop `audit_log_path=` constructor arg (56), remove `local_access_log.jsonl` fixture reference (51) |
| `Gepetto/EC/file_service/tests/test_ops_authz.py` | EDIT | Remove `audit_log_path` from config fixture (85) |
| `Gepetto/EC/file_service/tests/test_ops_sessions_wire.py` | EDIT | Remove `audit_log_path` from YAML block (115) |
| `Gepetto/M2/policy/tests/test_granular_actions.py` | EDIT | Remove `audit_log_path` from inline YAML block (82) |

### Documentation

| File | Action | Notes |
|---|---|---|
| `Gepetto/EC/file_service/access-service-factsheet.md` | EDIT | Drop Audit-Log line (90) + ASCII tree entry (288); no rationale added |

### Data files (operator cleanup)

| File | Action | Notes |
|---|---|---|
| `Gepetto/EC/file_service/data/access_log.jsonl` (40 MB) | RETIRE | Not deleted by code; operator manual cleanup post-merge |

**Notes on items not in list:**
- `Gepetto/M2/tests/test_audit_logger.py` — does not exist (verified AP-1 grep).
- `workspace/Finished/*` + `Z_Archiv/*` — historical, no edits.
- Sub-fact-sheets and master.md — touched in AP-3, not enumerated here.

---

## 6. Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| AuditLogger removal breaks unknown consumer | Very Low | Repo-wide search complete; AP-1 grep finalises test list |
| Future Epoptis design wanted AuditLogger | Low | Epoptis defines own observability contract; legacy would be replaced |
| Merge conflict with BL-05X (parallel) | Medium | Both touch `confirmation_hub.py` + HTTP endpoints. **Sequence: BL-068 merges first** (smaller, mechanical), BL-05X rebases on master. |

---

## 7. Fallback

If unknown consumer surfaces during AP-1 grep:

- Adjust scope: keep `AuditLogger` writer for that consumer, retire the rest
- Or: close BL-068 as "investigated, consumer found, deferred"

Worst case: 0 LOC removed, σ-pivot verdict revised.

---

## 8. Implementation Order

| AP | Scope | Output |
|---|---|---|
| **AP-0** | Branch `feature/bl-068` from `master` | Branch ready |
| **AP-1** | Repo-wide grep: all imports of `AuditLogger`, all references to `access_log.jsonl`, `audit_log_path`, all test files touching audit. Finalise affected-file list. Surface any unknown consumer. | Verified list, no surprises during AP-2 |
| **AP-2** | Code-side removal in four internal substeps for debug clarity: <br>**(2a)** Strip productive call-sites: 61 `log_with_context` in 4 HTTP endpoint files + 4 `log_sync` (2 access_service + 2 confirmation_hub) + 30 `_write_audit_log` in `mcp_adapter.py`. Remove `audit_logger` import + constructor params at all consumer sites (`access_service.py`, `confirmation_hub.py`, `write_executor.py`, `mcp_adapter.py`). Remove `_write_audit_log` method + audit init block from `mcp_adapter.py`. <br>**(2b)** Migrate `test_workspace_root_per_client.py::_read_audit_events`: replace JSONL parse with `executed_requests` SQLite query (or drop assertions if correlation_id verified elsewhere). Decision recorded in AP-2b commit message. <br>**(2c)** Delete `audit_logger.py` + `test_worker_audit.py`. Update test files for dropped `audit_logger` params/fixtures (`test_write_executor.py`, `test_confirmation_hub.py`, `test_mcp_governance.py`, `test_mcp_writes.py`). <br>**(2d)** Remove `audit_log_path` from `service.yaml` + 2 variants + 8 test config fixtures + 1 inline YAML in `test_granular_actions.py`. <br>After each substep: tests green. | All call-sites gone, files dropped, configs clean, tests pass |
| **AP-3** | Remove AuditLogger/interface/config references from affected fact sheets (`access-service-factsheet.md`, M² docs). **No rationale or history added** — fact sheets stay machine-actionable per documentation discipline. | Docs current, no eulogies |
| **AP-4** | Live smoke with concrete negative checks: <br>**(a)** Pending write E2E (create → approve/reject) functions without `AuditLogger`. <br>**(b)** HTTP fileops endpoint calls succeed without import/constructor errors. <br>**(c)** Service startup green without `audit_log_path` required. <br>**(d)** Post-merge repo grep: `AuditLogger`, `access_log.jsonl`, `audit_log_path` appear only in archived docs (or not at all). | Smoke green, no orphan references |
| **AP-5** | Branch merge + tag | Merged |

**AP count:** 6 (AP-0 through AP-5).