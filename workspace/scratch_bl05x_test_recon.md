# BL-05X AP-1 Test Reconnaissance Notes

**Status:** Reconnaissance notes for AP-6 and AP-8 scope estimation.
**Created:** 2026-05-23, AP-1 Strang 5.
**Lifecycle:** Workspace-scratch. Delete or move to `workspace/Finished/` after BL-05X closure.

---

## Part A — `test_confirmation_hub.py` (692 LOC, 15 tests)

**AP-6 task:** Migrate fixtures and test bodies from JSONL+payload-file backend to
the new `PendingStore` contract + SQLite backend.

### A.1 Fixture-Coupling

The central `temp_dir` fixture (lines 53-65) returns three paths:

```python
{
    "queue_file":   tmp_path / "pending_queue.jsonl",
    "payload_dir":  tmp_path / "payloads",
    "workspace_root": tmp_path / "workspace",
}
```

The `confirmation_hub` fixture (lines 86-95) constructs the Hub with these via the
old `queue_file=` constructor parameter.

**AP-6 fixture-rewrite:**

- `queue_file` removed from the temp_dir dict; replaced by `db_file = tmp_path / "test_access.db"`.
- `confirmation_hub` fixture constructor changes from `queue_file=...` to `db_file=...`,
  matching the v1.5 Hub constructor (Konzept §4 Affected Components).
- The reference `001_initial_schema.sql` + future `002_pending_writes.sql` must be
  applied to `db_file` during fixture setup, OR the test DB is built via the
  Persistence Framework bootstrap path used in production. Both options need a
  decision in AP-6 — favouring the Framework path so tests exercise the same
  bootstrap that production uses.
- `payload_dir` stays unchanged (payload files remain on filesystem).

### A.2 Test inventory and JSONL-coupling classification

| Test (line) | Asserts on JSONL? | Migration strategy |
|---|---|---|
| `test_create_request_creates_event_and_payload` (102) | YES — reads `queue_file.read_text()` and splits on `\n` (line 119) | Replace with `store.get(request_id)` / `list_active()` assertion on the new SQLite-backed record. Payload-file assertion stays. |
| `test_approve_request_success_executes_and_cleans` (148) | YES — counts events in queue file (line 176) | Replace event-count assertion with state-transition assertion via `store.get(...).status`. |
| `test_approve_request_payload_hash_mismatch_rejects` (199) | NO (only mock-side) | Mechanical: only Hub-method behaviour, no JSONL reach-in. |
| `test_approve_request_target_hash_mismatch_keeps_payload` (240) | NO | Mechanical. |
| `test_reject_request_updates_state_and_cleans` (288) | NO | Mechanical. |
| `test_cleanup_expired_marks_and_cleans` (327) | NO | Mechanical, but verify the lazy-expiration semantic (v1.5 TQ-6): `expire_overdue()` is now read-side only, and `cleanup_expired` in the Hub maps to it. Test will need a small re-read against the new semantic. |
| `test_load_queue_reconstructs_state` (366) | YES — synthetic JSONL with hand-written events (lines 369-405) | **Delete entirely.** `_load_queue` does not exist in the v1.5 Hub (state lives in SQLite, no replay). This test is JSONL-specific. |
| `test_load_queue_handles_orphan_events` (423) | YES — synthetic JSONL with orphan event | **Delete entirely.** Same reason. |
| `test_load_queue_prevents_duplicate_created` (464) | YES — synthetic JSONL with duplicate created event | **Delete entirely.** Same reason. Duplicate-prevention is now enforced by `PRIMARY KEY` constraint in `pending_writes` and `DuplicateRequestError` on `store.create()`. Could add a new test for that, but it is structurally different. |
| `test_jsonl_append_only_no_edits` (512) | YES — verifies file is append-only | **Delete entirely.** JSONL-specific test, the new backend has no append-only file. |
| `test_create_request_content_none_no_payload_file` (547) | NO | Mechanical. |
| `test_create_request_with_content_still_works` (577) | NO | Mechanical. |
| `test_approve_request_content_none_skips_payload_hash` (598) | NO | Mechanical. |
| `test_get_pending_requests_shape_and_pending_filter` (629) | NO | Mechanical. |
| `test_get_pending_requests_client_id_filter` (668) | NO | Mechanical. |

### A.3 AP-6 scope estimate

- **Fixtures:** 1 (`temp_dir`) + 1 (`confirmation_hub`) rewritten. ~20 LOC delta.
- **Mechanical tests:** 8 tests. ~30-50 LOC delta total (mostly just dropping
  `queue_file` references and replacing with `store.get()` calls; the bulk of each
  test stays the same).
- **JSONL-specific test deletions:** 4 tests (`test_load_queue_*` × 3 + `test_jsonl_append_only_no_edits`). Roughly 200 LOC removed.
- **New tests for v1.5 semantics:** Should be added in AP-6 or AP-10 — the
  `EXPIRED` ApprovalResult path (Ghost-Approval closure) needs unit coverage;
  the JSON-truncation contract needs unit coverage. Best fit: unit tests added
  to a NEW `test_sqlite_pending_store.py` file in AP-4 alongside the store
  implementation, leaving `test_confirmation_hub.py` focused on Hub behaviour.

**Net delta estimate:** `test_confirmation_hub.py` shrinks from ~692 LOC to roughly 500-550 LOC.

---

## Part B — `test_mcp_governance.py` reload-mocks (7 points)

**AP-8 task:** After `hub.reload()` is removed from the production code path in
AP-7 and the method is deleted from the Hub in AP-8, these 7 mock points break.

### B.1 Classification table

| Line | Test name | Type | AP-8 strategy |
|---|---|---|---|
| 334 | `test_write_poll_approved` (T4) | **Active mock** — `original_reload = mcp_adapter.confirmation_hub.reload` saved, wrapped, re-assigned at line 345 | **Drop both lines.** The wrapping was needed in v1.4 to verify `reload()` was called during polling. In v1.5 the poll directly reads from SQLite, no reload step exists. The remaining `mock_get_request` mock still covers the polling-resolves-to-X assertions. |
| 345 | (same test, assignment of wrapped mock) | (covered above) | (covered above) |
| 370 | `test_write_poll_rejected` (T5) | **Passive mock** — `confirmation_hub.reload = Mock()` to silence the call | **Drop the line.** In v1.5 there is no reload to silence. |
| 381 | `test_write_poll_timeout` (T6) | **Passive mock** — same pattern | **Drop the line.** |
| 404 | `test_write_poll_expired` (T7) | **Passive mock** — same pattern. Bonus: this test depends on `mock_get_request` returning `{"status": "expired"}` which is exactly the v1.5 EXPIRED semantic; test continues to work. | **Drop the line.** |
| 445 | `test_append_poll_approved` (T8) | **Passive mock** — same pattern | **Drop the line.** |
| 468 | `test_write_poll_execution_failed` (T9) | **Passive mock** — same pattern | **Drop the line.** |

### B.2 AP-8 scope estimate

- **All 7 mock lines:** simple deletions. No surrounding test logic depends on
  the reload behaviour itself; the polling tests verify what `get_request()`
  returns over successive calls, which is exactly the right thing to verify
  against the v1.5 SQLite-backed poll.
- **The `original_reload` save+wrap pattern at lines 334+345:** also pure delete,
  the wrapping was an artefact of v1.4's need to count-and-pass-through reload
  calls.
- **No new tests needed for the v1.5 poll semantic** in this file — the
  multi-process SQLite visibility is verified in AP-10 live smoke
  (Symmetry verification), not in the unit-mock-based suite.

**Net delta estimate:** `test_mcp_governance.py` loses 7-9 lines of mock setup.
Test count unchanged.

---

## Part C — Other findings during reconnaissance (not in scope, recorded for completeness)

### C.1 `test_confirmation_hub.py` header is V1.4 with stale Summary

The file-header `Summary` field says:

```
Summary: >
  Unit tests for ConfirmationHub: event-based state machine, JSONL persistence,
  integrity checks, payload management.
```

After BL-05X the Summary needs updating ("SQLite persistence" instead of "JSONL
persistence"). This is mechanical doc-hygiene and natural-fit AP-6 Beifang,
since the file is already being touched there.

### C.2 The `ConfirmationHub` docstring (confirmation_hub.py:24-32) also says
"event-based JSONL persistence". Same Beifang, also natural fit for AP-5 where
the Hub is migrated to the store contract. Recording here so it does not get
lost.

### C.3 No surprising test patterns

No tests reach into internal state of the Hub via `confirmation_hub.state` (the
in-memory dict that v1.5 removes). All state inspection goes through
`get_pending_requests()` / `get_request()`, which are public API and survive
the migration unchanged. This is good news for AP-5 — the Hub's public surface
to its callers (tests included) is migration-stable.

---

## Summary: Confidence for AP-6 and AP-8 planning

- **AP-6 effort:** Medium. ~200 LOC shrinks (4 deleted tests) + ~50 LOC adjusted
  (8 mechanical tests) + 1 fixture rewrite. Estimated 1 session.
- **AP-8 effort:** Trivial for the mock-cleanup part (~9 LOC of deletes in
  `test_mcp_governance.py`). The bulk of AP-8 is Hub-side code removal
  (`_load_queue`, `reload()`, the legacy JSONL writer paths) which is unrelated
  to test reconnaissance.
- **Risk surface for AP-6/AP-8:** Low. No hidden coupling, no internal-state
  reach-in. The migration is largely a mechanical surface swap on the test
  fixture layer.
