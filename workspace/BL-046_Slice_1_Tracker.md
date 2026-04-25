# BL-046 Slice 1 — Progress Tracker

**Last updated:** 2026-04-24 (C-3 fertig — 1438 passed / 75 failed / 16 errors, alle 91 Failures im C-4-Korridor)
**Branch:** `feature/bl046-slice1-mk-governance` (post-C-3-Code, post-Tests)
**Current AP:** A-0..A-8 ✅ | B-1a..B-1c ✅ | C-1 ✅ | C-2 ✅ | **C-3 ✅ (code+tests)** → **Next:** C-3 Commit + Tracker close-out, dann C-4
**Gepetto state:** **DOWN** ab C-1-Commit `d89874e`. Bleibt DOWN bis D-2 GATE PASS.
**Point of No Return:** E-1 (noch weit entfernt)
**Test-Baseline:** 1438 passed / 75 failed / 16 errors. Alle 91 Failures scope-klassifiziert (C-4a–d). Null Failures in Kat D (unbekannt).

---

## Bootstrap für einen neuen Chat

**Dieser Chat hat C-2 abgeschlossen. Ein neuer Chat könnte direkt mit Design-Lock + Code-Generation für C-3 starten.**

1. `workspace/master.md` — §6 (aktueller Stand, ggf. noch nicht auf C-2 aktualisiert)
2. `workspace/BL-046_Slice_1_Concept.md` — **v0.6.0** mit Post-A-8-Korrektur
3. `workspace/BL-046_Charter.md` — **v0.7.1** (policy_role Amendment)
4. `workspace/BL-046_Slice_1_A7_UI_IST_Scan.md` — C-5 Referenz (noch nicht dran, wichtig für UI-Migration)
5. `workspace/BacklogMaster.md` — BL-048 ist der Confirmation-Flow-Follow-up aus C-1 DR-2
6. **Diese Datei** — komplette Design-Lock-Details für C-3 in Sektion "Nächste Aktion — C-3"
7. Git-Verifikation:
   ```powershell
   cd D:\Lab
   git log --oneline master..HEAD
   # Erwartet: 16 Commits, HEAD = b920022 (C-2)
   ```
8. Live-State-Verifikation:
   ```powershell
   .\Gepetto\venv\Scripts\python.exe -m Gepetto.persistence status
   # Erwartet: governance | ok | current=2 | expected=2

   .\Gepetto\venv\Scripts\python.exe -m Gepetto.MK.governance client list
   # Erwartet: 7 Zeilen, 4 populated wie zum Ende B-1c.
   ```
9. Test-State-Verifikation:
   ```powershell
   .\Gepetto\venv\Scripts\python.exe -m pytest Gepetto/ --basetemp=C:\Temp\pytest-gepetto --tb=no -q
   # Erwartet: 1428 passed / 74 failed / 16 errors — alle 90 Failures in C-4-Korridor
   ```
10. Resume beim ersten `⏳` in der AP-Matrix — C-3.

### Was ein Replacement-Chat als erstes tun muss

C-2 ist abgeschlossen und die Failure-Klassifikation ist vollständig. C-3 hat noch **keinen** Design-Lock — ein neuer Chat muss IST-Scan auf `/ops/clients`-Endpoint durchführen und Design-Fragen klären (siehe Sektion "Nächste Aktion — C-3" unten).

Reihenfolge für den neuen Chat:
1. Diese Datei lesen — insbesondere "Chat 6 Hintergrund — C-2 Execution" und "Nächste Aktion — C-3"
2. IST-Scan: `http_endpoints_ops_clients.py` + `governance-panel.js` (A-7-Addendum)
3. Design-Lock als Memo → optional Cross-Review ChatGPT/Gemini falls Auth-Semantik unklar
4. Code-Generation

---

## Chat 5 Hintergrund — C-1 Execution (2026-04-24)

### Design-Lock-Verlauf

Drei-Wege-Diskussion Claude/ChatGPT/Gemini über Q1/Q2 (3-way vs. 2-way Return von `PolicyEngine.evaluate`):
- **ChatGPT:** 2-way mit `require_confirmation → allow`-Collapse.
- **Gemini (Veto):** 3-way behalten, Elevation **innerhalb PolicyEngine** mit Client-Flag-Check.
- **Endanalyse (Claude):** Gemini-Variante gewählt — zukunftsfester.

### Scope-Entscheidung Mirko

1. `append` → `write`-Collapse bestätigt. `zones.yaml append:`-Zellen werden dead config (Slice-2 Cleanup).
2. Option M für C-1-Scope: Code + Tests + Löschung `handle_request`/`_log_request`. AccessService-Konstruktor-Fix blieb C-2.

### C-1 Commit

| Commit | Beschreibung |
|---|---|
| `d89874e` | feat(bl046-slice1 C-1): PolicyEngine MKStore-backed, 3-way return |

---

## Chat 6 Hintergrund — C-2 Execution (2026-04-24)

### Option-Entscheidung Mirko (pre-code)

**Option A** (strenger C-2-Scope, kein `activate_legacy_clients`-Helper) gegenüber Option B (Translation-Helper für Legacy-IDs). Begründung: Legacy-ID-Rewrites gehören architektonisch zu C-4, nicht C-2. Helper wäre Zwischen-Abstraktion ohne Dauerwert.

### Umbau-Reihenfolge

Leicht-vor-schwer: T2 → T4 → T5 → T6 → T1 → T3 → B1 → B2. Eingehalten.

### Scope-Entdeckung während Verifikations-Run

Post-C-2-Verifikation zeigte, dass das ursprüngliche C-4-Scope-Verständnis **drei weitere Sub-Scopes** enthalten muss, die bei der Konzeption nicht gesehen wurden. Dokumentation in Sektion "C-4 Sub-Scopes (erweitert)" unten. Null echter Bugs im Verifikations-Run — alle 90 Failures scope-bedingt.

### C-2 Commit

| Commit | Beschreibung |
|---|---|
| `b920022` | refactor(BL-046 C-2): replace clients.yaml with MKStore in AccessService + tests (+775/-404, 8 files) |

### Geänderte Dateien

| Datei | Version | Änderung |
|---|---|---|
| `Gepetto/MK/governance/testing.py` | v1.0.0 NEU | `make_test_governance_db` + `SlotActivation`. Nutzt `MigrationRunner` + `apply_seeds` direkt. |
| `Gepetto/EC/file_service/access_service.py` | v2.0.0 | MKStore im `__init__`. Legacy-Methoden entfernt (`update_client_settings`, `get_all_client_settings`, `_get_read_auto_approve`, `_get_write_auto_approve`, `_init_client_settings`). `clients.yaml` nicht mehr geladen. |
| `Gepetto/EC/file_service/adapters/http_adapter.py` | — | `create_app()` um `mk_db_path`-Parameter erweitert, wird an AccessService durchgereicht (für Test-Fixtures mit ephemerer governance.db). |
| `Gepetto/EC/file_service/adapters/mcp_adapter.py` | v0.3.0 | `mk_db_path`-Parameter, MKStore-Zugriff statt `config.clients` (dict → Client dataclass). |
| `Gepetto/EC/file_service/tests/conftest.py` | v0.1.0 | `make_test_governance_db`, seeded `external_1` + `internal_2`. |
| `Gepetto/EC/file_service/tests/test_http_adapter.py` | — | 7 Stellen umgebaut (T1–T6). |
| `Gepetto/M2/boundary/tests/test_root_enforcement.py` | — | B1.1 + B1.2 umgebaut. Tuple erweitert auf `(config_dir, policies_dir, governance_db)`. |
| `Gepetto/M2/boundary/tests/test_workspace_management.py` | — | B2 umgebaut. Helper `create_test_service()` kapselt DB. |

### Umbau-Details (Tests-Stellen)

| ID | Stelle | Typ | Status |
|---|---|---|---|
| T1 | `test_http_adapter.py` Fixture `config_with_ops_enabled` | eigene clients.yaml (3 IDs) | ✅ |
| T2 | `test_http_adapter.py` `test_ops_routes_not_mounted_when_disabled` | inline clients.yaml | ✅ |
| T3.1 | `test_http_adapter.py` `TestOpsReadEndpoints.app_with_pending` | eigene clients.yaml | ✅ |
| T3.2 | `test_http_adapter.py` Modul-Level `app_with_pending` | clients.yaml, local_remote-Variante | ✅ |
| T4 | `test_http_adapter.py` `test_ops_pending_list_empty_when_no_requests` | inline clients.yaml | ✅ |
| T5 | `test_http_adapter.py` `test_ops_approve_request_not_visible` | Mutation-Hack `hidden_client` | ✅ |
| T6 | `test_http_adapter.py` `test_ops_reject_request_not_visible` | Mutation-Hack identisch T5 | ✅ |
| B1.1 | `test_root_enforcement.py` Fixture `temp_config` | Tuple erweitert | ✅ |
| B1.2 | `test_root_enforcement.py` `test_windows_drive_boundary` | Self-contained DB auf D: | ✅ |
| B2 | `test_workspace_management.py` Helper `create_test_service()` | Kein Tuple-Umbau, Helper kapselt | ✅ |

---

## AP-Matrix

Legende: ⏳ pending · 🔧 in progress · ✅ done · ⛔ blocked

### Phase A — Infrastructure ✅

| AP | Titel | Status | Was liefert es |
|---|---|---|---|
| A-0 bis A-7 | (Details in Git-Log) | ✅ | Branch, Package-Skeleton, Schema-Migration 001, Seed 001, MKStore, GovernanceTooling, CLI, migrate-from-yaml, A-7 UI-IST-Scan |
| A-8 | `policy_role` introduction | ✅ | Migration 002 + Seed 001 erweitert, `MKStore.Client.policy_role`, `set_policy_role`-API, `clear_slot` preserves `policy_role`, CLI `set-policy-role`. +43 Tests. |

### Phase B — Migration ✅

| AP | Titel | Status | Was liefert es |
|---|---|---|---|
| B-1a | Live-Bootstrap | ✅ | `migrate up --db governance` + `seed --db governance`. |
| B-1b | migrate-from-yaml initial live run | ✅ | 4 Slots befüllt (ohne `policy_role`). |
| B-1c | Re-Run nach A-8 | ✅ | `governance.db` v=2, alle 4 populated Slots haben korrekte `policy_role`. |

### Phase C — Rewire (Gepetto DOWN ⚠)

| AP | Titel | Status | Was liefert es |
|---|---|---|---|
| **C-1** | PolicyEngine refactor | ✅ | `dict` → `MKStore`, Zone-Lookup via `client.policy_role`, 3-way Return mit Gemini-Elevation. `append → write` Collapse. Legacy `handle_request`/`_log_request` entfernt. 45 neue Tests. Commit `d89874e`. |
| **C-2** | S1 config/init rewire | ✅ | MKStore in `AccessService.__init__`. 5 Legacy-Methoden entfernt. Test-Helper `make_test_governance_db` in `Gepetto/MK/governance/testing.py`. conftest + http_adapter + M² boundary umgebaut. 1428 passed, 90 scope-klassifizierte Failures, 0 echte Bugs. |
| **C-3** | S1 /ops/clients handler + /ops/* Authz-Gate (Q3-B) | ✅ | GET delegiert an `MKStore.list_clients()`, PUT an `GovernanceTooling.set_approval()`. Layer-3-Authz `governance_authorized` in `extract_and_validate_ops_client` wirkt systemweit auf 4 Router-Familien (clients, pending, workspace, sessions). `check_ops_authorization` → `check_actor_non_identity` (Actor≠Actor isoliert). `approve_client_ids`/`visible_client_ids` als Dead Config markiert. 11 neue Tests in `test_ops_authz.py`, `SlotActivation.governance_authorized`-Field erweitert. Test-Baseline: 1438 passed (von 1427), 91 Failures alle in C-4-Korridor. |
| **C-4** | Backend + Test hardcoded-ID migration (erweitert — siehe unten) | ⏳ | ~13 Backend-Sites + ~90 Tests. Vier Sub-Scopes (Legacy-IDs, abgeschaffte APIs, obsolete Tabelle, test-lokale IDs). |
| **C-5** | UI hardcoded-ID migration | ⏳ | 5 Code-Sites laut A-7 Addendum. Option A/B-Lock für `governance-panel.js` vor C-5. |

### Phase D — Validation (GATE)

| AP | Titel | Status | Was liefert es |
|---|---|---|---|
| D-1 | Test cleanup + grep-gate | ⏳ | Altnamen auf 0 im aktiven Code. `require_confirmation`-Retour durchreichen (Teil von C-2 oder separat — siehe DR-2). |
| D-2 | Full-stack smoke | ⏳ | **GATE** — PASS → Phase E; FAIL → debug oder `git checkout master`. |

### Phase E — Cleanup (Gepetto UP)

| AP | Titel | Status | Was liefert es |
|---|---|---|---|
| E-1 | Physical delete | ⏳ | **Point of No Return** — `rm clients.yaml` + `DROP TABLE client_settings`. |
| E-2 | Docs | ⏳ | FACT_SHEET + master.md §3/§4/§6 + .gitignore. |
| E-3 | Merge + tag + handoff | ⏳ | Tag `v1.52.0`, Handoff für Slice 2. |

---

## Migrations-Meilensteine

| Stand | Bedeutung | Rollback |
|---|---|---|
| B-1c ✅ | Daten vollständig migriert inkl. `policy_role`. `governance.db` bereit für C-Konsum. | `git checkout master` — trivial. |
| C-1 ✅ | PolicyEngine MKStore-ready, aber AccessService-Konstruktor noch `dict`-basiert. | `git checkout master` — trivial. |
| **C-2 ✅** | **S1 liest MKStore. `clients.yaml` wird nicht mehr geladen. `client_settings`-DB-Seed-Logic entfernt, aber DB-Datei + Tabelle noch physisch da.** | `git checkout master` — trivial. Branch hat DB + Code, master hat YAML-Welt. |
| C-3 committed | `/ops/clients` HTTP-Endpoint funktioniert wieder (MKStore-backed). | `git checkout master` — trivial. |
| C-4 committed | Backend + Test Legacy-IDs weg. Tests grün. | `git checkout master` — trivial. |
| D-2 PASS | Full-Stack-Smoke OK. YAML + `client_settings` existieren noch, ungenutzt. | `git checkout master` noch möglich. |
| E-1 executed | `clients.yaml` gelöscht, `DROP TABLE client_settings`. **Point of No Return.** | Nur Git-History. |
| E-3 | Merge + Tag `v1.52.0`. Slice 1 geschlossen. | — |

---

## Aktive Konventionen

- **Ein Commit pro AP** — Code + Tests gemeinsam
- **Full-Suite-Gate pro AP-Commit** (nicht nur Fokus-Run). Nicht bei reinen Doku-Commits. **Achtung Phase C:** Full-Suite ist rot bis D-2. Verlangt werden dokumentierte Failure-Muster innerhalb des erwarteten Korridors, nicht Null-Failures.
- **Fachfremde Fixes: eigener Commit vor AP-Commit** — bisect-safe
- **Seed-Dateien sind Git-Wahrheit für Fresh Installs** (Lektion aus A-8). Live-DB-Upgrade läuft über Migration-UPDATEs parallel dazu.
- **Scope-Contract-Regel** (Lektion aus A-8): Exakt der Mirko-definierte Scope. Zusätzliche Checks nur bei konkretem Widerspruch.
- **Design-Lock vor Code** (C-1-Lektion): Bei semantisch geladenen Refactors zuerst IST-Scan und Design-Lock als Memo, danach Cross-Review wenn Sicherheit betroffen, dann Code.

---

## Nächste Aktion — C-3 S1 /ops/clients Handler

**Status Stand 2026-04-24:** C-3 Design-Lock abgeschlossen. Cross-Review ChatGPT durchlaufen und integriert (Q3-B-Bedingungen). IST-Scan auf `http_endpoints_ops_clients.py` + `http_common.py` + `access_service.py` erledigt.

### IST-Scan Ergebnisse

| Befund | Quelle |
|---|---|
| `http_endpoints_ops_clients.py` bricht an zwei Stellen | GET-Handler Z.92 (`svc.get_all_client_settings()`), PUT-Handler Z.150 (`svc.update_client_settings(...)`). Beide Methoden in C-2 entfernt. |
| `extract_and_validate_ops_client` lebt in `http_common.py` | NICHT `http_endpoint_helpers.py`. Korrektur zum Bootstrap-Prompt. |
| Heute: Authz = IP-Binding (Layer 2) | `validate_client_id_for_ip` prüft `config.http.ip_client_binding`. Keine Rollen-/Flag-Prüfung. |
| MKStore-Zugriff | `request.app.state.access_service.mk_store` (public attr, seit C-2). |
| GovernanceTooling-Zugriff | `GovernanceTooling(svc.mk_db_path)` pro PUT-Call. |
| `Client`-Dataclass Felder | 17 Felder inkl. `governance_authorized`, `visible_in_ui`, 4 authz-flags, approvals, limits. |
| Heute-Response | Dict-List mit unklarer Field-Projection (`get_all_client_settings()` weg). |
| `visible_client_ids`-Filter im GET-Handler | YAML-Welt-Artefakt, kein MKStore-Pendant nötig. |

### Design-Lock (Q1–Q5)

| Q | Thema | Entscheidung | Rationale |
|---|---|---|---|
| Q1 | Response-DTO Felder | Drin: `client_id, display_name, client_type, policy_role, visible_in_ui, description, read_auto_approve, write_auto_approve, ollama_authorized, worker_authorized, governance_authorized, registry_authorized`. Draußen: `active_profile_id, max_lines, max_bytes, allow_full_file` (→ BL-032 Runtime-Domäne). | UI-Governance-Panel braucht Identity + Authz + Approvals. Runtime-Felder gehören semantisch zu devices/profiles/runtime_instances. |
| Q1b | Filter | **Kein** Filter — alle 7 Slots werden ausgeliefert. `visible_client_ids`-Filter aus dem GET-Handler ersatzlos entfernt. `visible_in_ui` bleibt als Frontend-Hint im DTO. | `visible_client_ids` war billige YAML-Welt-Authz. Bei Q3-B ersetzt durch `governance_authorized`-Gate. Admin-Panel braucht auch leere Slots (A-7). |
| Q2 | DTO-Typ | Pydantic `ClientResponseDTO` im File (parallel zu `UpdateClientSettingsRequest`). | OpenAPI-Doku for free, konsistent mit bestehender Request-DTO-Konvention. |
| Q3 | Authz-Scope | **Q3-B systemweit:** `governance_authorized`-Check in `extract_and_validate_ops_client`. Wirkt automatisch auf **alle 4 Ops-Router** mit insgesamt 18 Call-Sites: `/ops/clients/*` (EC), `/ops/pending/*` inkl. approve/reject (M2/flow), `/ops/workspace/*` (M2/boundary), `/ops/sessions/*` (M2/identity). Siehe "Q3-B Authorization Decision" unten für 6 Bedingungen. | Alle Ops-Routen sind MK-Governance-Ops. Single Source of Truth = MKStore. `approve_client_ids` wird Dead Config. Zentrale Authz im Helper = kein Feature-Flag-Umweg. |
| Q4 | PUT-Semantik | Nur `read_auto_approve` + `write_auto_approve` schreibbar. `display_name`/`policy_role` bleiben out-of-scope (eigene Endpoints später, wenn UI-Bedarf entsteht). Parameter-Name `slot_id` (nicht `target_client_id`). | Minimaler C-3-Scope, matcht heutiges Verhalten bit-für-bit. Erweiterung jederzeit möglich, keine Einbahnstraße. |
| Q5 | `actor` für `set_approval` | Aufrufender `client_id` aus Header wird als `actor` an `GovernanceTooling.set_approval(slot, read=..., write=..., actor=caller)` durchgereicht. Landet in `updated_by`-Spalte. | Canonical per `tooling.py`-Signatur. |

### Q3-B Authorization Decision — 6 Bedingungen (Cross-Review-integriert)

Dies ist eine bewusste Authorization-Semantik-Änderung für alle `/ops/*`-Routen, keine Seiteneffekt-Änderung von C-3.

| # | Bedingung | Umsetzung in C-3 |
|---|---|---|
| B1 | `/ops/*` Authz läuft über `MKStore.governance_authorized` | `extract_and_validate_ops_client` holt Client via `svc.mk_store.get_client(client_id)`, prüft Flag. |
| B2 | Unknown client, unoccupied slot (`display_name is None`), oder `governance_authorized=False` → 403 | Drei Returns mit distinktiven `reason`-Strings: `unknown_client`, `unoccupied_slot`, `not_governance_authorized`. |
| B3 | Actor≠Actor bleibt separat erhalten | `check_ops_authorization` wird umbenannt zu `check_actor_non_identity`, `approve_client_ids`-Teil entfernt. Einzeiler: `if approving == requesting → 403`. Weiter aktiv für `/ops/approve` + `/ops/reject`. |
| B4 | `approve_client_ids` als Dead Config markieren | Kommentar-Block in `service.yaml` + Note in `access_service.py` + DR-4 im Tracker. E-1-Kandidat (kann in Slice 1 Cleanup raus). |
| B5 | Vollständige Authz-Test-Matrix für alle 4 Ops-Router-Familien | 11 neue Tests (siehe "Test-Plan" unten). |
| B6 | DB-Fehler → Fail-closed | Exception propagiert → FastAPI 500. Bewusste Entscheidung: 500 = ehrliches "kaputt"-Signal, nicht artifizielles 403. Dokumentiert als DR-5. |

### Betroffene Dateien

| Datei | Änderung |
|---|---|
| `Gepetto/EC/file_service/adapters/http_common.py` | `extract_and_validate_ops_client` erweitert um Layer 3 (MKStore-Lookup + `governance_authorized`-Check). `check_ops_authorization` umbenannt zu `check_actor_non_identity`, `approve_client_ids`-Branch entfernt. |
| `Gepetto/EC/file_service/adapters/http_endpoints_ops_clients.py` | Kompletter Rewrite. Neues Pydantic `ClientResponseDTO`. GET → `MKStore.list_clients()` + Projektion. PUT → `GovernanceTooling.set_approval()`. `visible_client_ids`-Filter entfernt. Pfad-Param `{slot_id}` statt `{target_client_id}`. |
| `Gepetto/M2/flow/http_endpoints_ops_pending.py` | Nutzt zentralen Helper automatisch. Aufrufer von `check_ops_authorization` → `check_actor_non_identity` umbenennen (siehe Call-Site-Liste unten). |
| `Gepetto/M2/boundary/http_endpoints_ops_workspace.py` | Nutzt zentralen Helper automatisch. Keine direkte Code-Änderung nötig, außer ggf. `check_ops_authorization`-Aufrufe. |
| `Gepetto/M2/identity/http_endpoints_ops_sessions.py` | Nutzt zentralen Helper automatisch. Keine direkte Code-Änderung nötig, außer ggf. `check_ops_authorization`-Aufrufe. |
| `Gepetto/EC/file_service/config/service.yaml` | Deprecation-Kommentar über `approve_client_ids`. |
| `Gepetto/EC/file_service/access_service.py` | Einzeiliger Kommentar im bestehenden "Client Settings removed in C-2"-Block: verweist auf Q3-B als Ops-Authz-Source. |
| `Gepetto/EC/file_service/tests/test_http_adapter.py` | Fixture-Anpassung für `governance_authorized`-Seed in conftest. Neue Tests für alle 4 Router-Familien. |

**Cross-Domain-Note:** Drei der vier Router leben in `Gepetto/M2/` (Governance-Domain), nicht in `Gepetto/EC/file_service/`. Sie importieren `extract_and_validate_ops_client` aus dem EC-Helper — das ist bestehendes Pattern, keine neue Cross-Domain-Kopplung. Q3-B ist damit eine cross-domain-wirksame Authz-Änderung ohne Code-Mehrarbeit in M2.

### Test-Plan (B5)

| # | Test | Endpoint | Ziel |
|---|---|---|---|
| 1 | `test_ops_clients_get_authorized` | GET `/ops/clients` | Slot mit `governance_authorized=1` → 200, alle 7 Slots in Response |
| 2 | `test_ops_clients_get_unauthorized` | GET `/ops/clients` | Slot mit `governance_authorized=0` → 403, reason=`not_governance_authorized` |
| 3 | `test_ops_clients_put_authorized` | PUT `/ops/clients/internal_2` | `governance_authorized=1` + valides payload → 200, `set_approval` wirkt |
| 4 | `test_ops_clients_put_unauthorized` | PUT `/ops/clients/internal_2` | `governance_authorized=0` → 403 |
| 5 | `test_ops_clients_unknown_client` | GET oder PUT | Header-Client-ID existiert nicht in MKStore → 403, reason=`unknown_client` |
| 6 | `test_ops_clients_unoccupied_slot` | GET oder PUT | Header-Client-ID ist reservierter Slot (`display_name IS NULL`) → 403, reason=`unoccupied_slot` |
| 7 | `test_ops_pending_authz_enforced` | GET `/ops/pending` | `governance_authorized=0` → 403 (Router-Familie M2/flow abgedeckt) |
| 8 | `test_ops_approve_actor_non_identity_still_enforced` | POST `/ops/pending/{id}/approve` | Slot approved eigene Request → 403, reason enthält `Actor≠Actor` (Regression-Test, nicht C-3-Feature aber durch Umbenennung gefährdet) |
| 9 | `test_ops_workspace_authz_enforced` | GET `/ops/workspace/*` | `governance_authorized=0` → 403 (Router-Familie M2/boundary abgedeckt) |
| 10 | `test_ops_sessions_authz_enforced` | GET `/ops/sessions/*` | `governance_authorized=0` → 403 (Router-Familie M2/identity abgedeckt) |
| 11 | `test_ops_all_routers_authorized_happy_path` | Je 1 GET pro Router | Authorized Client kommt durch alle 4 Router-Familien → 2xx |

**Test-Strategie:** Tests 7–11 sind bewusst knapp — sie verifizieren nur, dass der zentrale Helper auch für die anderen Router greift. Eine vollständige Endpoint-Matrix für workspace/sessions gehört zu den jeweiligen Feature-Tests, nicht zum Authz-Gate.

**Call-Site-Liste für `check_ops_authorization` → `check_actor_non_identity` Umbenennung:**

| Datei | Zeile | Aktion |
|---|---|---|
| `http_common.py` | 271 | Funktion umbenennen, `approve_client_ids`-Branch raus, Signatur auf `(approving_client_id, requesting_client_id) → Optional[JSONResponse]` reduzieren |
| `http_adapter.py` | 77 | Import-Name anpassen |
| `http_endpoints_ops_pending.py` | 44, 287, 432 | Import + 2 Call-Sites (approve + reject) |

**Gesamt: 5 Call-Sites in 3 Dateien.** Weniger als befürchtet.

### Commit-Plan

1. ~~Tracker-Update committen (Doku-only — `--no-verify`, kein Full-Suite-Gate)~~ ✅ Commit `(tbd)` — Design-Lock
2. ~~Tracker-Nachbesserung: Q3-B Scope auf alle 4 Router-Familien + Call-Site-Liste~~ ✅ Dieser Edit — committen als Doku-Amendment
3. Code schreiben: `http_common.py` erweitern (Layer 3 + Umbenennung), `http_endpoints_ops_clients.py` rewriten, M2-Imports + Call-Sites in `ops_pending.py`/`http_adapter.py` anpassen, `service.yaml` Kommentar, `access_service.py` Kommentar
4. Tests schreiben: 11 neue Tests + Fixture-Anpassung für `governance_authorized`-Seed
5. Full-Suite-Run, Failure-Klassifikation (erwartet: ~16 errors weniger durch behobene `/ops/pending`-Setup-Errors, restlicher C-4-Korridor stabil)
6. Commit `feat(BL-046 C-3): /ops/clients MKStore-backed + /ops/* governance_authorized gate`
7. Tracker nachziehen (C-3 ✅, DR-4/DR-5 Status aktualisieren)

---

## C-4 Sub-Scopes (erweitert, post-C-2-Analyse)

Ursprünglicher C-4-Scope war "Legacy-IDs → Slot-IDs" (~13 Backend-Sites). Die C-2-Verifikation hat **drei weitere Sub-Scopes** aufgedeckt, die im gleichen C-4-AP adressiert werden müssen, weil dieselben Tests betroffen sind.

### C-4a — Legacy-IDs in Request-Bodies/Headers (ursprünglicher Scope)

Tests senden `claude_desktop` / `local_client` etc. direkt. MKStore antwortet `None` → `ValueError: Unknown or unoccupied client_id`.

| Count | Test-Beispiele |
|---|---|
| 7 | `test_mcp_delete::test_delete_zone_deny`, `test_mcp_edit::test_edit_zone_deny`, `test_mcp_governance::TestMCPZoneDeny::*` (2), `test_mcp_writes::test_access_write_admin_client_also_pending` |
| 2 | `test_mcp_governance::test_adapter_initialization`, `TestMCPPathAndAudit::test_audit_log_written` (assert `'external_1' == 'claude_desktop'`) |

Plus: **~13 Backend-Sites** in Worker Bee, Assessment, M² defaults. Per A-7 dokumentiert.

### C-4b — Abgeschaffte AccessService-APIs (NEU)

Tests rufen in v2.0.0 entfernte Methoden. Muss auf `GovernanceTooling` / `MKStore`-Direktzugriff umgeschrieben werden.

| Count | Aufgerufene Methode | Neue Zielschnittstelle |
|---|---|---|
| 18 | `update_client_settings(client_id, read_auto_approve=..., write_auto_approve=...)` | `GovernanceTooling(db).set_approval(slot_id, read=..., write=...)` |
| 3 | `get_all_client_settings()` | `MKStore(db).list_slots()` + Attribut-Zugriff |
| 3 | `_get_read_auto_approve(client_id)` / `_get_write_auto_approve(client_id)` | `MKStore.get_client(slot_id).read_auto_approve` / `.write_auto_approve` |

Betroffen: `test_client_settings.py::TestSeedOnce`, `TestApprovalGetters`, `TestReadAutoApproveBypass`, `TestClientSettingsCRUD`, `TestOpsClientsAPI` (~21 Tests); `test_mcp_governance.py::TestMCPWriteAutoApprove` (5 Tests).

### C-4c — Obsolete DB-Schema-Erwartungen (NEU)

Tests queryen direkt die `client_settings`-Tabelle (WP 3.3b-Artefakt). Tabelle existiert in MK-Governance-DB nicht mehr — Daten liegen in `devices` + `profiles` + `runtime_instances` (BL-032-Schema).

| Count | Symptom | Empfehlung |
|---|---|---|
| 4 | `sqlite3.OperationalError: no such table: client_settings` | `TestClientSettingsDB`-Klasse ersatzlos streichen. Äquivalente Tests existieren in `MK/governance/tests/`. |

### C-4d — Test-lokale Legacy-IDs (NEU, größter Sub-Scope)

Tests mit inline `clients.yaml`-Fixtures (`ext_client`, `auto_client`, `confirm_client`). Diese IDs existieren **nicht** in C-2-conftest.py → default-deny.

| Count | Symptom | Test-Bereiche |
|---|---|---|
| ~37 | `assert 'denied' == 'allow'` / `'pending_confirmation'` | `test_client_settings::TestCheckAccessStep4`, `TestZoneDenyOverridesAuto`, `TestDualPathWriteEndpoints`, `TestReadAutoApproveBypass` (Teil) |
| — | `assert 403 == 200/202` | `test_http_adapter::TestHTTPAdapter::*` (~8), `test_client_settings::TestDualPathWriteEndpoints::*` (~10) |
| — | `assert 'unknown_client' == 'policy_deny'` | `test_client_settings::TestZoneDenyOverridesAuto`, `M2/policy::test_granular_actions` |
| 16 | Setup-Error: `assert 403 == 202` (IP-Binding fails, client_id nicht in MKStore) | `test_http_adapter::TestOpsReadEndpoints/TestOpsActionEndpoints` |
| 5 | Diverse (M2-Ebene) | `M2/boundary::test_check_access_valid_path_continues_to_policy`, `test_component_roots_updated_after_workspace_change`; `M2/policy/test_granular_actions::*` (3) |

**Umbau-Muster:** Inline `clients.yaml` → `SlotActivation` mit Test-lokalem Namen als `display_name`. Beispiel:

```python
# Vorher
clients = {"clients": {"auto_client": {"type": "local_remote", "confirmation": {...}}}}

# Nachher
governance_db = make_test_governance_db(tmp_path, activate=[
    SlotActivation(slot="internal_2", display_name="auto_client",
                   policy_role="local_remote", read_auto_approve=True, write_auto_approve=True),
])
```

### C-4 Risiko — Slot-Universum-Konflikt

**Achtung:** C-4d hat einen latenten Blocker. Das Slot-Universum hat nur **drei** `internal_*`-Slots (`internal_0`, `internal_2`, `internal_3` populated; `internal_1` reserviert). Tests, die mehrere test-lokale `local_remote`-Clients **gleichzeitig** brauchen (z.B. `auto_client` UND `confirm_client`), passen nicht 1:1 auf dieses Universum. Mögliche Strategien:

- **(a)** Test-Redesign: Szenarien auf einen einzigen Slot pro Test reduzieren, `SlotActivation` pro Test-Methode wechseln
- **(b)** Mehrfach-Nutzung: `external_1` und `external_3` missbrauchen für `local_remote`-Semantik (widerspricht aber slot-Kategorie)
- **(c)** Tests zusammenführen: zwei Tests mit unterschiedlichen read/write-Flags → ein Test mit `set_approval` zwischendurch

Zu entscheiden im C-4-Design-Lock.

### C-4 Geschätzter Umfang

| Datei | Betroffene Tests | Dominanter Sub-Scope |
|---|---|---|
| `EC/file_service/tests/test_client_settings.py` | ~65 | C-4b + C-4c + C-4d |
| `EC/file_service/tests/test_http_adapter.py` | ~8 + 16 errors | C-4d |
| `EC/file_service/tests/test_mcp_governance.py` | ~7 | C-4a + C-4b |
| `EC/file_service/tests/test_mcp_delete.py` | 1 | C-4a |
| `EC/file_service/tests/test_mcp_edit.py` | 1 | C-4a |
| `EC/file_service/tests/test_mcp_writes.py` | 1 | C-4a |
| `M2/boundary/tests/test_root_enforcement.py` | 1 | C-4d |
| `M2/boundary/tests/test_workspace_management.py` | 1 | C-4d |
| `M2/policy/tests/test_granular_actions.py` | 3 | C-4d |
| Backend-Sites (Worker Bee, Assessment, M² defaults) | ~13 | C-4a |
| **Gesamt** | **~103** | |

---

## Canonical Legacy-ID → Slot-Mapping (Referenz für C-4)

| Legacy-ID | Slot-ID | `display_name` | `policy_role` | `read_auto` | `write_auto` | Herkunft |
|---|---|---|---|---|---|---|
| `claude_desktop` | `external_1` | `Claude` | `external` | `False` | `False` | kanonisch |
| `claude_desktop`* | `internal_2` | `Claude` | `local_remote` | `True` | `False` | *nur T3.2 |
| `spark_llm` | `internal_2` | `Spark` | `local_remote` | `True` | `False` | kanonisch |
| `gepetto_ui` | `internal_0` | `Gepetto_UI` | `admin` | `True` | `True` | kanonisch |
| `test_client` | `internal_2` | `Spark` | `local_remote` | `True` | `False` | für B1/B2 |
| `admin` | `internal_0` | `Gepetto_UI` | `admin` | `True` | `True` | für B1/B2 |
| `hidden_client` | `external_2` | `Hidden` | `external` | `False` | `False` | kanonisch |
| `local_client` | `internal_2` | (test-spezifisch) | `local_remote` | — | — | aus `test_mcp_writes` |
| `ext_client` | `external_1` | `ext_client` | `external` | Test-abhängig | — | test-lokal (C-4d) |
| `auto_client` | `internal_2` | `auto_client` | `local_remote` | `True` | `True` | test-lokal (C-4d) |
| `confirm_client` | `internal_2` | `confirm_client` | `local_remote` | `True` | `False` | test-lokal (C-4d) |

---

## Failure-Klassifikation (Stand post-C-3)

| Kategorie | Count | Symptom | Auflösung |
|---|---|---|---|
| **C-4a** (Legacy-IDs in Bodies/Headers) | 9 | `ValueError: Unknown or unoccupied client_id`, `assert 'external_1' == 'claude_desktop'` | C-4 löst |
| **C-4b** (abgeschaffte AccessService-APIs) | 24 | `AttributeError: no attribute 'update_client_settings' / 'get_all_client_settings' / '_get_*_auto_approve'` | C-4 löst |
| **C-4c** (obsolete `client_settings`-Tabelle) | 4 | `no such table: client_settings` | C-4 löst (Tests streichen) |
| **C-4d** (test-lokale Legacy-IDs + Q3-B-Folge) | 38 | `assert 'denied' == 'allow'`, `assert 403 == 200/202`, `not_governance_authorized` für ungeseedete IDs | C-4 löst |
| **C-4d** (Setup-Errors, IP-Binding/Slot-Mismatch) | 16 | Setup-Fehler beim Fixture-Build | C-4 löst |
| **D** (unbekannt) | **0** | — | — |
| **Gesamt** | **91** | (75 failed + 16 errors) | |

**Q3-B-Drift gegenüber C-2:** +1 Failure netto. `test_ops_pending_list_empty_when_no_requests` schlägt jetzt mit `not_governance_authorized` statt `denied` fehl, weil `gepetto_ui` nicht in MKStore geseedet ist. Der Test war bereits in C-2 rot (test-lokale Legacy-ID); C-3 fügt nur einen zweiten Grund hinzu. C-4d-Sanierung der Fixture löst beide gleichzeitig.

**Gate-Check:** Null Failures in Kat D. C-3-Commit-Bedingung erfüllt.

---

## Decisions Recorded

### DR-1 — C-2/C-4 getrennt halten (bestätigt post-C-2)

Separate Commits eingehalten. Pragmatik-Klausel wurde nicht genutzt — C-2 blieb streng auf Fixture-Infrastruktur beschränkt, alle Legacy-ID-Rewrites bleiben C-4.

### DR-2 — `require_confirmation` in C-2 nicht neu verdrahten (bestätigt)

C-2 bewahrt pre-C-1-Verhalten bit-für-bit. Follow-up als BL-048 im Backlog.

### DR-3 — C-4 Scope-Erweiterung (NEU, post-C-2)

C-4 adressiert nicht nur Legacy-IDs (ursprünglicher Scope), sondern **vier Sub-Scopes**: a) Legacy-IDs in Request-Bodies, b) Abgeschaffte AccessService-APIs, c) Obsolete `client_settings`-Tabelle, d) Test-lokale Legacy-IDs. Alle vier betreffen dieselben ~90 Tests, daher ein gemeinsamer AP.

### DR-4 — Q3-B `/ops/*` Authorization via `governance_authorized` (C-3 Design-Lock)

**Entscheidung:** Alle 4 Ops-Router-Familien mit 18 Call-Sites werden durch `extract_and_validate_ops_client` gemäß `MKStore.governance_authorized` authorisiert: `/ops/clients/*` (EC), `/ops/pending/*` inkl. approve/reject (M2/flow), `/ops/workspace/*` (M2/boundary), `/ops/sessions/*` (M2/identity). `approve_client_ids` in `service.yaml` wird Dead Config und ist E-1/Slice-2-Kandidat für Entfernung.

**Cross-Review:** ChatGPT-Analyse dokumentiert und 6 Bedingungen integriert (siehe "Q3-B Authorization Decision" oben). Kein weiterer Review vor Code.

**Kritische Invarianten:**
- Actor≠Actor bleibt separat erhalten (eigener Helper `check_actor_non_identity`)
- Fail-closed: unknown/unoccupied/unauthorized → 403, DB-Fehler → 500 (siehe DR-5)
- Test-Matrix deckt alle 4 Endpoints ab (authorized + unauthorized)

**Was als Dead Config zurückbleibt:**

```yaml
# service.yaml (wird in C-3 mit Deprecation-Kommentar versehen)
http:
  ops:
    approve_client_ids: [...]  # DEPRECATED seit BL-046 C-3. Authz läuft jetzt über MKStore.governance_authorized. Nicht mehr verwendet im Code. Entfernung in Slice 1 E-1 oder Slice 2 geplant.
```

### DR-5 — DB-Fehler im Ops-Authz-Pfad: 500 statt 403 (C-3 Design-Lock)

**Entscheidung:** Wenn `svc.mk_store.get_client()` während Ops-Authz eine Exception wirft (DB-Datei fehlt, Connection-Fehler, Corruption), propagiert die Exception → FastAPI liefert 500.

**Rationale:** Fail-closed heist nicht "freundlich 403", sondern "kein Request wird bedient". 500 ist ein ehrliches "kaputt"-Signal an Monitoring und Operator, kein vorgetäuschtes "verboten". Ein DB-Ausfall im Governance-Layer verdient Alarm, nicht Camouflage.

**Alternative verworfen:** try/except in `extract_and_validate_ops_client` mit 403 + reason=`governance_unavailable` — würde DB-Defekte maskieren.

**Konsequenz für Tests:** Kein expliziter DB-Fehler-Test in C-3. Falls bei D-2 Smoke-Verifikation ein DB-Ausfall produziert werden soll, separat prüfen.

### Backlog Carry-Out — BL-048 Confirmation Flow Normalization

**Trigger:** Nach BL-046 Slice 1 Close-Out (E-3 Merge).
**Scope:** `require_confirmation` aus PolicyEngine explizit auf `AccessDecision(status="pending_confirmation", ...)` mappen. Read-Path + Write-Path separat. Confirmation-Hub-Integration prüfen.
**Nicht in Scope:** S1-Endpoint-Retirement (Slice 4), Confirmation-Workflow-Redesign.

---

## Watch-Items (global, bis Slice 1 Ende)

| Item | Handhabung |
|---|---|
| Charter §5.2 Textkommentar (ChatGPT R2) | Kein Edit. Ggf. in Slice 2. |
| **Option A/B-Lock für `governance-panel.js` (A-7)** | Vor C-5 entscheiden: (A) mechanischer Slot-ID-Swap vs. (B) Helper entfernen, `client_type` aus DTO. A-7 empfiehlt B. |
| Slice-4-Carry-over (S1-Endpoint-Retirement) | In Slice 1 nicht anfassen. |
| `internal_2` = Spark + Assessment Konfliation | Phase 4.1 löst auf. |
| `internal_1` reserviert für ProArt | Bleibt `NULL` während BL-046. Phase 4.1.1 setzt `display_name = "ProArt"` per CLI. |
| `internal_0` partial-merge | Bestätigt in B-1c live: `display_name='Gepetto_UI'` + `policy_role='admin'` bleiben seed/Migration-owned. |
| **pytest.ini scope** | Kein `testpaths`/`norecursedirs`. Full-Suite immer mit `pytest Gepetto/`. |
| **C-4d Slot-Universum-Konflikt** (NEU) | Im C-4-Design-Lock entscheiden: Test-Redesign, Slot-Missbrauch, oder Test-Zusammenführung. |

---

## Rollback-Grenzen

| Zustand | Rollback |
|---|---|
| Phase A, B-1a, B-1b, B-1c, C-1, **C-2** | `git checkout master` — trivial. DB bleibt auf Disk, ungenutzt. |
| Phase C ab C-3 in Bearbeitung | `git checkout master` — YAML + `client_settings` noch authoritative auf master. |
| D-2 FAIL | Debug on branch oder `git checkout master` |
| E-1 executed | **Point of no return** — Recovery nur via Git-History |

---

## Lektionen

### Aus C-1 (unverändert)

1. **Drei-Wege-Cross-Review funktioniert bei scharfer Fragestellung.** Zeit-Invest ~1h, spart Refactor-Schulden.
2. **`require_confirmation` war nie toter Rückgabewert — nur nicht konsumiert.** Semantische Präzision: "toter Pfad" ≠ "tote Information".
3. **Option M (medium scope) war der richtige Call.** Scope-Disziplin: was gehört zusammen, was gehört getrennt?
4. **Test-Fixtures können komplett neu geschrieben werden.** Keine Migration alter Tests bei strukturellem Bruch.
5. **Failure-Count = Corridor-Check, nicht Panic-Signal.** Kriterium: "alle Failures im vorhergesagten Scope", nicht "Null Failures".

### Lektionen aus C-3 Design-Lock

10. **Security-Relevante Scope-Erweiterungen brauchen explizite Bedingungen, nicht nur Empfehlungen.** Q3-B war zunächst "architektonisch richtig"-Bauchgefühl. ChatGPT hat die sechs Bedingungen formuliert, die aus der Empfehlung eine auditable Entscheidung machen. Lesson: bei Security-Decisions immer Bedingungen und nicht nur Richtungen locken.

11. **`approve_client_ids` hatte Dual-Use-Semantik.** Ein einzelnes Config-Feld vermischte Authorization ("darf dieser Client Ops?") und Invariante ("nicht eigene Request approven"). Beim Umbau muss das explizit getrennt werden — sonst verschwindet entweder die Authz (wenn man den Actor≠Actor-Teil rausnimmt) oder die Invariante (wenn man die Liste pauschal entfernt).

12. **Fail-closed heist nicht freundlich 403, sondern kein Request bedient.** 500 bei DB-Fehler ist das richtige Signal an Operator/Monitoring. Artifizielles 403 würde Defekte maskieren.

### Lektionen aus C-3 Code

13. **Tool-Signaturen muss man lesen, nicht raten.** Im ersten Test-Wurf habe ich `create_app(svc)` geschrieben statt `create_app(config_dir=..., policies_dir=..., mk_db_path=...)`. Folge: 9 Setup-Errors mit kryptischer pathlib-TypeError. Lesson: bei jedem Factory-Aufruf, dessen Signatur man nicht aktuell verifiziert hat, vorher in 30 Sekunden den Source lesen.

14. **Test-Routes muss man verifizieren, nicht raten.** Im zweiten Wurf nahm ich an `/ops/workspace` und `/ops/sessions` seien nackte GET-Pfade — tatsächlich heißen sie `/ops/workspace/current` und `/ops/sessions/list`. Folge: 2 Tests scheiterten mit 404. Lesson: bei Cross-Domain-Routern vorher die `@router.get`-Decorators auflisten, bevor Tests geschrieben werden.

15. **Drift-Vorhersage als Korridor-Disziplin funktioniert.** Vor dem Test-Run vorhergesagt: 1437 passed / 75 failed / 16 errors. Tatsächlich: 1438 / 75 / 16. Die +1 Differenz war ein zusätzlich seit C-2 grüner Test, den die Q3-B-Tests nicht erklären. Lesson: prediction-vs-actual als Routine — wenn die Differenz klein ist, ist der Code-Pfad sauber; wenn sie groß ist, gibt es einen unerwarteten Effekt zu erklären.

16. **Test-Helper-Erweiterungen sollten im Produktions-Package landen, nicht in conftest.** `SlotActivation.governance_authorized` wurde direkt im `Gepetto.MK.governance.testing`-Modul ergänzt, nicht in einer test-lokalen Spezialisierung. Pattern aus C-2 Lektion 8 bestätigt sich für jeden weiteren AP, der Test-Daten-Achsen braucht.

### Aus C-2 (NEU)

6. **Scope-Definitionen können während der Execution erweitert werden müssen.** Das ursprüngliche C-4-Verständnis war zu eng — die post-C-2-Verifikation deckte drei zusätzliche Sub-Scopes auf. Das ist kein Planungsfehler, sondern normaler Architektur-Discovery-Prozess. Wichtig: scope-changes explizit dokumentieren (DR-3), nicht stillschweigend ausweiten.

7. **Eine saubere Failure-Klassifikation ist selbst ein Commit-Artefakt.** Die 90 Failures in vier Kategorien einzuordnen dauerte ~20 Minuten, macht aber den Commit auditable und die C-4-Arbeit planbar. Ohne diese Klassifikation wäre C-4 ein amorphes "fix the tests"-AP.

8. **Test-Helper im Produktions-Package (nicht Test-Tree) ist der richtige Ort für fixture-fabrics.** `Gepetto/MK/governance/testing.py` statt `Gepetto/MK/governance/tests/_helpers.py`. Rationale: cross-tree-Imports von `_helpers`-Modulen sind keine stabile Foundation. Pattern wird für BL-047 Registry übernommen.

9. **PowerShell `Tee-Object` + pytest-ANSI-Codes: zwei Schritte.** Konsole mit Farben, Datei post-processing mit `-replace "`e\[[0-9;]*m"`. Sonst entweder Datei unlesbar (Raw-ANSI) oder Konsole farblos. Convenience-Wrapper sparen 30 Sekunden pro Testlauf.