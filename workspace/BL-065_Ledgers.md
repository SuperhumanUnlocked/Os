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
| AP-8 | — | — | keine Drops — M2 router read/write/poll/skeleton (4 Files, ~1940 LOC) import-rein bis auf 2× toter `Mock`-Import (poll+write: `from unittest.mock import MagicMock, Mock` → nur MagicMock genutzt) | grep-bestätigt: alle `Mock(`-Sites sind `MagicMock()`, 0 bare `Mock(` | — | L2/L3 | risikolos | Mirko |
| AP-9 | — | — | keine Drops — M2 flow confirmation_hub/action_registry/operation_result/validation_outcome/sqlite_pending_store (5 Files, ~1660 LOC) import-rein bis auf 1× toter `Path`-Import (confirmation_hub; nur `tmp_path`-Fixture genutzt) | grep-bestätigt: `Path(` = 0 Treffer | — | L1/L2/L3/L5 | risikolos | Mirko |
| AP-10 | — | — | keine Drops — M2/tests (8 Files, ~2195 LOC) import-rein bis auf 3× tote Imports (messages_passthrough: `httpx`; profiles_api: `pytest`; dynamic_endpoint: `json`). AP-Titel-Pins (ap10/AP-11/AP-5/bl061) testen aktives Verhalten → kein Pin-Drop | grep-bestätigt je File (nur Header/String-Literale/Mock-Attribut) | — | L2/L3/L4/L5 | risikolos | Mirko |
| AP-11 | — | — | keine Drops — M2 identity/policy granular_actions/session_manager/session_request_store (3 Files, ~803 LOC) import-rein bis auf 1× toter `os`-Import (granular_actions; nur chr(92)/Path/tempfile genutzt) | grep-bestätigt: `os.` = 0 Treffer | — | L1/L3/L5 | risikolos | Mirko |
| AP-12 | — | — | keine Drops — router api/bootstrap/config/health (6 Files, ~2030 LOC) import-rein bis auf 4 tote Imports (api_heavy_status: `typing.Optional`; bootstrap: `dataclasses.replace`; config_loader: `json` + `pathlib.Path`). Kommentar-Hygiene 0 Edits: Files Intent-sauber; config_loader/health inline-Was-Verbosität niedrigwertig + Wiederhol-Match-Risiko → bewusst gelassen | grep-bestätigt je File: 0 Body-Refs (json/Path nur in Kommentaren bzw. Substrings tmp_path/origins_json) | — | L1/L2/L4 | risikolos | Mirko |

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
| WL-2 | route_write auto-vs-pending Dispatch + pending-workflow (Router-Kernschicht) | `test_operation_router_write.py` — **Cross-Layer-Kette, kein Drop**: check_access Step-4 (L3 client_settings = *Entscheidung*) → route_write (L3 = *Dispatch*) → write_executor pre_hash-*Check* (L3 = beim approve) → http_adapter Dual-Path (L4 wire). Vier Momente desselben Pfads, distinkte Schutzaufträge | L3 |
| WL-2 | target_pre_hash Berechnung+Forwarding beim pending-create (write-existing→hash / write-new→None / append→hash / delete→hash; meta-Exposure nur bei delete) | `test_operation_router_write.py` — distinkt vom Integrity-*Check* in `test_write_executor.py::test_target_pre_hash_mismatch_integrity_failure` (Router berechnet beim create, Executor prüft beim approve) | L3 |
| WL-2 | Edit-Purity no-mutation auf Router-Ebene (pending write/append/delete/edit dispatcht NICHT zu file_ops) | `test_operation_router_write.py::test_route_write_pending_no_filesystem_mutation` + `::test_route_write_edit_pending_no_filesystem_mutation` — dritte Schicht neben `test_file_ops.py::TestEditFilePurity` (L1) + `test_edit_pending_returns_202` (L4); Cross-Layer, behalten | L3 |
| WL-3 | route_poll session+hub-anchor Dispatch + outcome-mapping; anti-IDOR `ownership_violation` collapse (unknown==foreign) auf Router-Ebene; `repeat_original_call` approved-Signal; `hub_unavailable` vs `s1_unavailable` Vokabular-Trennung; non-blocking invariant (5s-Fast-Path lebt im MCP-Adapter, nicht Router) | `test_operation_router_poll.py` (Router-Kernschicht) — Cross-Layer zu http_adapter `TestOps*` (L4) + MCP-Fast-Path (`test_mcp_governance`, L4/UX) | L3 |
| WL-1 | route_read 7-action Dispatch; session_required meta-Propagation + defensive-copy; diagnostics; `edit_dry_run` via read-Pfad (no-mutate) | `test_operation_router_read.py` | L3 |
| WL-3 | confirmation_hub als **Pending-Status-Quelle**: create/approve/reject/cleanup-Statemachine; `get_request` read-path-truth (reason/failure_class aus result_json, pending→outcome=None, malformed-json-Toleranz); `get_pending` shape+filter | `test_confirmation_hub.py` (Hub-Kernschicht) — Cross-Layer: route_poll (L3 router = *konsumiert* get_request) + http_adapter `TestOps*` (L4 wire). Quelle→Mapping→Wire, kein Drop | L3/L5 |
| WL-3 | drift-gate beim approve: client_root_changed-Rejection / unverifiable (empty-current + legacy-NULL) / current_root-Carrier zum Executor-Event | `test_confirmation_hub.py::test_approve_drift_*` + `::test_approve_unverifiable_*` + `::test_approve_carries_current_client_root_*` | L3/L5 |
| WL-3 | client_root-at-request Pfad über **3 Schichten** | route_write *forwarded* (L3, `test_operation_router_write.py`) → sqlite_pending_store *round-trip+create-guard* (L1, `test_sqlite_pending_store.py`) → confirmation_hub drift-gate *vergleicht* beim approve (L3/L5, `test_confirmation_hub.py`); verschiedene Schichten desselben Pfads, kein Drop | L1/L3/L5 |
| WL-2 | target_pre_hash *executor-mapping* (Hub mapped WriteExecutor-integrity-failure → failed/integrity; Check selbst im WriteExecutor) + payload-hash-mismatch | `test_confirmation_hub.py::test_approve_request_target_hash_mismatch_*` + `::test_approve_request_payload_hash_mismatch_*` — Cross-Ref: write_executor *Check* (L3, AP-4/6) + route_write *Forwarding* (L3, AP-8) | L3/L5 |
| L2-Contract | OperationResult `is_terminal()` race-lost-Guard (konsumiert von route_poll) + `as_dict()` omit-none; ValidationOutcome frozen/MappingProxy/ok-property; action_registry 13-action-Klassifikation + MCP-annotations ⊆ registry | `test_operation_result.py` · `test_validation_outcome.py` · `test_action_registry.py` — L2-Contract-Pins, kein WL-Redundanz-Kandidat | L2 |
| WL-5 | Profiles-API: `_build_profiles_from_registry` (Registry→Profile-DTO merge, semantic capabilities, worker-readiness, model_id-sort, Ollama-Filter) + GET /api/worker/models (filter worker_capable+non-ollama, worker_ready-flip) | `test_profiles_api.py` + `test_worker_discovery.py` — Cross-ref WL-5-Watchlist (api_profiles · profiles_api · ap10_m2_routing) | L2/L3/L4 |
| WL-4 | UnifiedProfileDTO (12-Feld) / WorkerModelDTO (6-Feld) field discipline: required-vs-optional, model_dump-shape, json-schema-examples, public-import-surface | `test_dtos_ui_profiles.py` — Cross-ref WL-4-Watchlist (dtos_ui ×2) | L2 |
| WL-1 | check_access existence/type-checks **vor** dem session-gate (list/read_preview → path_not_found/not_a_directory/file_not_found/not_a_file ohne session-request; session_required-creates-request; valid-session-allows; unknown-action-denied) | `test_granular_actions.py` — Cross-ref WL-1-Watchlist (granular_actions explizit, neben mcp_reads · router_read) | L3/L5 |
| WL-6 | Sessions-Logik **unter** der Wire: SessionManager create/timeout/refresh/terminate/list (L1) + SQLiteSessionRequestStore upsert/cleanup/count/approve/deny + F2-deny-Guard + get_latest_denial (L1) | `test_session_manager.py` + `test_session_request_store.py` — Cross-ref ops_sessions_wire (L4, AP-5 = Wire-Schicht darüber) | L1 |
| WL-5 | api_profiles HTTP-Endpoint-Schicht: GET /api/profiles (RuntimeProfileDTO-list-shape, step-values, Ollama-Exclusion by-design, skip-on-unrenderable: DTO-projection-None / malformed dtype_allowed-JSON → skip-not-500, DI-503) + PUT /api/profiles/{id} (body-contract empty/null→400, unknown→422, unknown-profile→404; range below-min/above-max→400; dtype-in-allowed-list; idempotency/diff-before-write only-changed-field; correlation-id supplied/uuid4/error-carry; updated-DTO response-shape) + `_validate_range` null-bound helper-units (L1) | `test_api_profiles.py` — distinkt von M2 `test_profiles_api.py` (L2/L3 `_build_profiles_from_registry` build-logic); verschiedene Schichten desselben WL-5-Pfads, kein Drop. Cross-ref WL-5-Watchlist (api_profiles · profiles_api · ap10_m2_routing) | L4/L1 |

## 3. Observation Ledger

Befunde außerhalb der laufenden Phase. Notiz, keine Aktion. Aufnahme nur mit Tag + Grund.

| Datei | Test / Ort | Tag | Grund |
|---|---|---|---|
| MCP-Tool-Tests (alle 7) | V1.4-Header `DependsOn` | →BL-05W | `pip:pytest@7.4.3` veraltet; Suite läuft pytest 8.x. Header-Policy, nicht P1. |
| registry/tests/test_cli.py | test_import_missing_source_returns_error | →AP-14 (registry) | ResourceWarning: unclosed sqlite (persistence/runner.py:413) im Baseline-Lauf. |
| test_mcp_governance.py | V1.4-Header Summary (Z. 15) | →BL-05W | Listet „JIT config freshness" + „polling T1-T10" — beides nicht mehr im Body (JIT/reload-Tests in BL-05X entfernt). Header-exempt; Doku-Drift. |
| DTO-Test-Files (4) | V1.4-Header-Titles + behaltene Banner | →BL-05W | Literaler String `\u2014` statt Em-Dash (Header-Tooling-Artefakt) durchgängig. Kosmetisch, nicht P1. |
| test_*.py (AP-4, 6 Files) | V1.4-Header DependsOn | →BL-05W | pytest-Pin streut über die Files (7.4.0 / 7.4.3 / 8.0.0); Header-Policy, nicht P1. |
| execution_router/ap10_m2_routing/messages_passthrough/dynamic_endpoint | forward_to_s2/_ollama/_s5 + normalize_s2_response | →P2 | forward_*-Familie über 4 Files verstreut, gemeinsames `httpx.AsyncClient`/`httpx.post`-Mock-Setup; verschiedene Aspekte (payload/messages/error/timeout/llm_endpoint/bootstrap) → kein Drop, aber Konsolidierungs-Kandidat. **Pfad NICHT in WL-1–6** (S2/S5-Execution-Forward, nicht file-access) — ggf. eigener WL. |
| test_dynamic_endpoint.py | test_no_env_no_config_returns_none | →P3 | Assertion-los (nur `pass` + „Can't easily isolate"-Kommentar); fängt keine Mutation. Hardening: reparieren oder droppen. |
| test_session_manager.py + test_session_request_store.py | `sys.path.insert` + nicht-package-relative Imports | →P3 | `from session_manager import ...` / `from stores.in_memory_store import ...` statt voll-qualifiziert `Gepetto.M2.identity.*`; funktional+grün, aber fragil/inkonsistent mit der Suite. Hardening: Import-Struktur. |
