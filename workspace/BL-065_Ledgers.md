# BL-065 — Ledgers

Operatives Laufprotokoll zu BL-065. Drei Register: Deletion · Canonical Coverage Map · Observation.
Lebensdauer: ephemer — bei BL-Abschluss archivieren oder löschen.

## 1. Deletion Ledger

Pro Drop: Datei · Test · Klasse · Grund · Evidence · Replacement · Layer · Risiko · Operator-OK.

| AP | Datei | Test | Grund | Evidence | Replacement | Layer | Risiko | Operator-OK |
|---|---|---|---|---|---|---|---|---|
| AP-1 | — | — | keine Drops — lebende MCP-Tool-Oberfläche, 0 Dead-Trigger erfüllt | — | — | — | — | — |
| AP-2 | — | — | keine Drops — JIT-freshness-Verdacht gegenstandslos (reload/JIT-Tests bereits in BL-05X entfernt) | `freshness`/`reload` nur im Header, nicht im Body | — | — | — | — |
| AP-3 | — | — | keine Drops — 4 DTO-Contract-Files import-rein; Hygiene: 21 redundante Banner raus, 5 orientierungstragende behalten | — | — | L2 | — | — |
| AP-4 | — | — | keine Drops — file_service Core (6 Files) import-rein; Hygiene: 7 tote Imports raus (os×2, pytest×2, Path, FileOpResult, sqlite3) | grep-bestätigt: 0 Body-Refs | — | L1–L4 | — | — |
| AP-5 | — | — | keine Drops — ops_authz import-rein; ops_sessions_wire: 1 toter Import raus (datetime) | grep-bestätigt: 0 Body-Refs | — | L4/L6 | — | — |
| AP-6 | — | — | keine Drops — http_adapter (1410 LOC, Riese) import-rein; 1 toter Import raus (GovernanceTooling) | grep-bestätigt: nur Zeile 59 | — | L4 | — | — |
| AP-7 | — | — | keine Drops — workspace_root_per_client (1393 LOC, Riese) import-rein; 1 toter Import raus (json, Top-Level verdeckt durch lokales `import json as _json`) | grep-bestätigt: nur Zeile 53 | — | L3/L4/L5 | — | — |

## 2. Canonical Coverage Map

Pro WL-Pfad: „Verhalten X kanonisch in Datei Y / Test Z auf Layer N." (Ernte ab P1, Entscheidung in P2.)

| WL | Verhalten | Kanonisch in | Layer |
|---|---|---|---|
| WL-2 | auto-vs-pending (200/202) write/append/edit/delete | check_access Step-4 in `test_client_settings.py::TestCheckAccessStep4`; Wire-Doppel L4 in `TestDualPathWriteEndpoints` — Cross-Ref `test_http_adapter.py` (AP-6) | L3/L4 |
| WL-2 | Executor-Dispatch write/append/edit/delete → file_ops | `test_write_executor.py` | L3 |
| WL-2 | target_pre_hash Integrity-Check | `test_write_executor.py::test_target_pre_hash_mismatch_integrity_failure` (Wire-Key `details` vs BL-070 `edit_details`) | L3 |
| WL-2 | Edit-Purity (kein Disk-Mutate vor Approval) | `test_file_ops.py::TestEditFilePurity` (L1); Wire-Recheck in `test_edit_pending_returns_202` (L4) | L1/L4 |
| WL-6 | /ops/* zentrale authz-Gate (→403 not_governance_authorized / unoccupied_slot) über clients/pending/workspace/sessions | `test_ops_authz.py` | L4 |
| WL-6 | Actor≠Actor Self-Approval-Guard | Unit-Helper `test_ops_authz.py::TestActorNonIdentityRegression` (L3) **+ e2e** `test_http_adapter.py::test_ops_approve/reject_same_actor_denied` (L4) — Cross-Layer, beide behalten | L3/L4 |
| WL-6 | /ops/sessions/* Wire-Shape (status-Literale, field-presence, 400-not-422, extra=forbid) | `test_ops_sessions_wire.py`; DTO-Cross-Ref `ActiveSessionDTO`(7)/`SessionRequestDTO`(6) in AP-3-DTO-Files (L2) → WL-4 später | L4/L6 |
| WL-2 | write-pending 202 no-side-effect-Invariante | `test_http_adapter.py::test_write_returns_pending_not_executed` assertiert „Datei NICHT geschrieben" — distinkt von `test_write_pending_returns_202` (nur Status). **Kein Drop**: client_settings = 200/202-Policy-Matrix, http_adapter = no-side-effect + Diagnostics | L4 |
| WL-3 | /ops/pending list+detail Wire (required-nullable, preview List-only, hash/bytes Detail-only, terminal-rejected outcome, 404) | `test_http_adapter.py::TestOpsReadEndpoints` | L4 |
| WL-3 | approve→execute (Write materialisiert) / reject→remove, OperationResult-Wire (resolved_by, X-Request-ID) | `test_http_adapter.py::TestOpsActionEndpoints` | L4 |
| WL-3/WL-6 | worker-self-read a–f (owner-match vs gov-fallback, anti-IDOR, kein Existenz-Leak) | `test_http_adapter.py::TestOpsReadEndpoints` | L4 |
| WL-6 | GET /ops/clients GovernanceClientDTO-Shape (present is_bound/workspace_root; absent governance_authorized/policy_role/max_lines) | kanonisch `test_ops_authz.py::test_ops_clients_get_authorized`; **P2-DROP-KANDIDAT**: `test_workspace_root_per_client.py::test_get_clients_returns_governance_dto_shape` = selbst-deklarierter Mirror, gleiche L4-Assertion + Fixture → droppbare Seite | L4 |
| WL-6 | AccessDecision-Diagnostics (resolved_path/client_workspace_root/requested_path_kind) + approval_mode/outcome-Matrix | Decision-Ebene L3 volle Matrix in `test_workspace_root_per_client.py::TestAccessDecisionDiagnostics`+`TestApprovalModeOutcome`; Wire-Forwarding L4 (2 Punkte) in `test_http_adapter.py::TestHttpResponseDiagnostics` — Cross-Layer, beide behalten | L3/L4 |

## 3. Observation Ledger

Befunde außerhalb der laufenden Phase. Notiz, keine Aktion. Aufnahme nur mit Tag + Grund.

| Datei | Test / Ort | Tag | Grund |
|---|---|---|---|
| MCP-Tool-Tests (alle 7) | V1.4-Header `DependsOn` | →BL-05W | `pip:pytest@7.4.3` veraltet; Suite läuft pytest 8.x. Header-Policy, nicht P1. |
| registry/tests/test_cli.py | test_import_missing_source_returns_error | →AP-14 (registry) | ResourceWarning: unclosed sqlite (persistence/runner.py:413) im Baseline-Lauf. |
| test_mcp_governance.py | V1.4-Header Summary (Z. 15) | →BL-05W | Listet „JIT config freshness" + „polling T1-T10" — beides nicht mehr im Body (JIT/reload-Tests in BL-05X entfernt). Header-exempt; Doku-Drift. |
| DTO-Test-Files (4) | V1.4-Header-Titles + behaltene Banner | →BL-05W | Literaler String `\u2014` statt Em-Dash (Header-Tooling-Artefakt) durchgängig. Kosmetisch, nicht P1. |
| test_*.py (AP-4, 6 Files) | V1.4-Header DependsOn | →BL-05W | pytest-Pin streut über die Files (7.4.0 / 7.4.3 / 8.0.0); Header-Policy, nicht P1. |
