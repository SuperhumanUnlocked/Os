# BL-068 — AuditLogger Retirement
## Concept Document v1.1 (σ-Pivot Sweep, post ChatGPT Pass 1)

**Origin:** Lifted from BL-05X v0.7 (Axis A2) during BL-Split 2026-05-21.
**Depends on:** Nothing. Parallel-executable with BL-05X.
**Triangle Pflicht:** **No** (σ-pivot-mechanical, no architecture trade-offs).
**Estimated size:** M.

---

## 1. Context

### 1.1 σ-pivot evidence

`Gepetto/M2/audit_logger.py` (216 LOC) writes to `access_log.jsonl` (40 MB on disk) but is **never read**.

| Method | Productive call-sites | Test call-sites |
|---|---|---|
| `log_sync` | 2 (in `access_service.py`, both pending-write flow) | n/a |
| `log_with_context` | ~30 (HTTP endpoints) | n/a |
| `log_worker_event` | **0** | 10 in `test_worker_audit.py` |
| **Reader of `access_log.jsonl`** | **0** (verified via repo-wide search) | — |

**Parallel functional audit path exists:** `executed_requests` table in `access.db` is actively queried by `get_latest_denial` and `get_last_executed`, with 24h cleanup. That is the *consumed* audit surface — SQLite, not JSONL.

Classic σ-pivot pathology (cf. BL-067 PIII-15): operations-surface with zero consumer coverage.

### 1.2 Important clarification

This BL retires the legacy JSONL `AuditLogger`, **not the audit concept itself**. The system retains `executed_requests` as operational audit until Epoptis becomes the authoritative unified audit sink in future architecture.

### 1.3 Why σ-pivot-mechanical, not Triangle-relevant

There is no architectural trade-off. The dead code surface is verified:
- `log_worker_event` has zero productive call-sites (only tests for the method itself)
- `access_log.jsonl` has zero readers anywhere in the repo
- `executed_requests` covers the functional audit need that consumers actually have

Removal is mechanical: drop the class, strip the ~30 call-sites, delete tests, retire the config field.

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

None. No architecture trade-offs. The σ-pivot evidence is verified.

---

## 4. Non-Scope

- No replacement audit system is introduced.
- `executed_requests` schema and behaviour remain unchanged.
- Epoptis audit contract is not designed in this BL.
- `access_log.jsonl` file deletion is manual operator cleanup post-merge (the BL does not delete the existing file from disk).

---

## 5. Affected Components

| File | Action | Notes |
|---|---|---|
| `Gepetto/M2/audit_logger.py` (216 LOC) | DELETE | Entire class |
| `Gepetto/M2/tests/test_worker_audit.py` (~200 LOC) | DELETE | Tests `log_worker_event` (zero call-sites) |
| `Gepetto/M2/tests/test_audit_logger.py` | VERIFY + DELETE | Existence + content confirmed in AP-1 (pre-implementation grep) |
| All test files importing `AuditLogger` or referencing `access_log.jsonl` | VERIFY + EDIT/DELETE | Pre-implementation grep in AP-1 finalises the list |
| `Gepetto/EC/file_service/access_service.py` | EDIT | Remove import, init, 2 `log_sync` call-sites, `audit_log_path` config field |
| `Gepetto/EC/file_service/adapters/http_endpoints_fileops.py` | EDIT | ~15 `log_with_context` call-sites |
| `Gepetto/EC/file_service/adapters/http_endpoints_ops_clients.py` | EDIT | ~7 `log_with_context` call-sites |
| `Gepetto/EC/file_service/adapters/http_endpoints_ops_pending.py` | EDIT | All `log_with_context` call-sites |
| `Gepetto/M2/flow/confirmation_hub.py` | EDIT | `self.audit.log_sync(...)` calls in approve/reject removed; `audit_logger` constructor param dropped |
| `Gepetto/EC/file_service/config/service.yaml` + variants | EDIT | `audit_log_path` field removed |
| ~8 test config files | EDIT | `audit_log_path` removed from fixtures |
| `Gepetto/EC/file_service/data/access_log.jsonl` (40 MB) | RETIRE | Not deleted by code; operator manual cleanup post-merge |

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
| **AP-2** | Code-side removal in three internal substeps for debug clarity: <br>**(2a)** Strip ~30 call-sites in HTTP endpoints + service + `confirmation_hub.py`; remove `audit_logger` import + constructor params at consumer sites. <br>**(2b)** Delete `audit_logger.py` + audit-specific test files (`test_worker_audit.py`, `test_audit_logger.py` if confirmed). <br>**(2c)** Remove `audit_log_path` from `service.yaml` + variants + ~8 test config fixtures. <br>After each substep: tests green. | All call-sites gone, files dropped, configs clean, tests pass |
| **AP-3** | Remove AuditLogger/interface/config references from affected fact sheets (`access-service-factsheet.md`, M² docs). **No rationale or history added** — fact sheets stay machine-actionable per documentation discipline. | Docs current, no eulogies |
| **AP-4** | Live smoke with concrete negative checks: <br>**(a)** Pending write E2E (create → approve/reject) functions without `AuditLogger`. <br>**(b)** HTTP fileops endpoint calls succeed without import/constructor errors. <br>**(c)** Service startup green without `audit_log_path` required. <br>**(d)** Post-merge repo grep: `AuditLogger`, `access_log.jsonl`, `audit_log_path` appear only in archived docs (or not at all). | Smoke green, no orphan references |
| **AP-5** | Branch merge + tag | Merged |

**AP count:** 6 (AP-0 through AP-5).