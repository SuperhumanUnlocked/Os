# BL-046 Slice 1 — Progress Tracker

**Last updated:** 2026-04-24 (C-4b fertig — 1438 passed / 58 failed / 16 errors, 74 Failures im C-4-Korridor; C-4 Sub-Scope-Reihenfolge gelockt; DR-7 lockt Re-Cut)
**Branch:** `feature/bl046-slice1-mk-governance` (post-C-4b)
**Current AP:** A-0..A-8 ✅ | B-1a..B-1c ✅ | C-1 ✅ | C-2 ✅ | C-3 ✅ | **C-4 🔧 (c ✅ · b ✅ · a/d ⏳)** → **Next:** C-4a IST-Scan
**Gepetto state:** **DOWN** ab C-1-Commit `d89874e`. Bleibt DOWN bis D-2 GATE PASS.
**Point of No Return:** E-1 (noch weit entfernt)
**Test-Baseline:** 1438 passed / 58 failed / 16 errors. Alle 74 Failures scope-klassifiziert (C-4a/d). Null Failures in Kat D (unbekannt).

---

## Bootstrap für einen neuen Chat

**Dieser Chat hat C-4b abgeschlossen. Ein neuer Chat resumiert mit C-4a IST-Scan.**

1. `workspace/master.md` — §6 (aktueller Stand, ggf. noch nicht auf C-4b aktualisiert)
2. `workspace/BL-046_Slice_1_Concept.md` — **v0.6.0** mit Post-A-8-Korrektur
3. `workspace/BL-046_Charter.md` — **v0.7.1** (policy_role Amendment)
4. `workspace/BL-046_Slice_1_A7_UI_IST_Scan.md` — C-5 Referenz (noch nicht dran, wichtig für UI-Migration)
5. `workspace/BL-046_Slice_1_C4b_IST_Scan.md` — C-4b-Memo mit Test-Cluster-Tabelle (cross-cutting für C-4a/d)
6. `workspace/BacklogMaster.md` — BL-048 ist der Confirmation-Flow-Follow-up aus C-1 DR-2
7. **Diese Datei** — Sub-Scope-Status + offene Fragen in Sektion "Nächste Aktion — C-4"
8. Git-Verifikation:
   ```powershell
   cd D:\Lab
   git log --oneline -3
   # Erwartet: HEAD = <c4b-doc-commit> docs(BL-046): tracker post-C-4b + DR-7 + persist C-4b memo
   #          davor 3d7c513 test(BL-046 C-4b): drop obsolete client_settings test classes
   #          davor d74d3fb docs(BL-046): tracker post-C-4c, lock C-4 sub-scope order (DR-6)
   ```
9. Live-State-Verifikation:
   ```powershell
   .\Gepetto\venv\Scripts\python.exe -m Gepetto.persistence status
   # Erwartet: governance | ok | current=2 | expected=2

   .\Gepetto\venv\Scripts\python.exe -m Gepetto.MK.governance client list
   # Erwartet: 7 Zeilen, 4 populated wie zum Ende B-1c.
   ```
10. Test-State-Verifikation:
    ```powershell
    .\Gepetto\venv\Scripts\python.exe -m pytest Gepetto/ --basetemp=C:\Temp\pytest-gepetto --tb=no -q
    # Erwartet: 1438 passed / 58 failed / 16 errors — alle 74 Failures in C-4a/d-Korridor
    ```
11. Resume bei C-4a — IST-Scan auf Legacy-IDs in Test-Bodies/Headers + ~13 Backend-Sites (Worker Bee, Assessment, M² defaults). Plus `TestMCPWriteAutoApprove` als verschobener Klassen-Umbau.

### Was ein Replacement-Chat als erstes tun muss

C-4b ist abgeschlossen. Sub-Scope-Reihenfolge ist gelockt (DR-6: c → b → a → d). DR-7 hat zwei Klassen aus C-4b in andere Sub-Scopes verschoben (`TestReadAutoApproveBypass` → C-4d, `TestMCPWriteAutoApprove` → C-4a). C-4a hat noch **keinen** Design-Lock — ein neuer Chat muss IST-Scan auf Legacy-ID-Vorkommen in Test-Bodies/Headers + Backend-Sites durchführen.

Reihenfolge für den neuen Chat:
1. Diese Datei lesen — insbesondere "Nächste Aktion — C-4", DR-6, DR-7 und "Canonical Legacy-ID → Slot-Mapping"
2. `workspace/BL-046_Slice_1_C4b_IST_Scan.md` lesen — die Test-Cluster-Tabelle ist Cross-Cutting für C-4a (Legacy-ID-Klassifikation pro Datei)
3. IST-Scan: grep über `claude_desktop`, `local_client`, `gepetto_ui`, `spark_llm` etc. in Tests + Backend-Code; klassifizieren pro Aufruf-Site
4. Design-Lock-Memo: Mapping-Tabelle pro Site fixieren (verwendet kanonisches Legacy-ID → Slot-Mapping aus diesem Tracker)
5. Code-Generation in Etappen, ein Commit am Ende für C-4a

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
| **C-4** | Backend + Test hardcoded-ID migration (erweitert — siehe unten) | 🔧 | Sub-Scope-Reihenfolge gelockt: c → b → a → d (DR-6). C-4c ✅ (Commit `0670e2b`). C-4b ✅ (Commit `3d7c513`, 13 Tests gestrichen, ChatGPT-Review approved). C-4a/d ⏳. DR-7 lockt Re-Cut: `TestReadAutoApproveBypass` → C-4d, `TestMCPWriteAutoApprove` → C-4a. Status-Tabelle in Sektion "C-4 Sub-Scopes". |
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

## Nächste Aktion — C-4 Backend + Test hardcoded-ID Migration

**Status Stand 2026-04-24 post-C-4b:** Sub-Scope-Reihenfolge gelockt (DR-6: c → b → a → d). C-4c ✅, C-4b ✅. C-4a/d offen. DR-7 lockt Klassen-Re-Cut: `TestReadAutoApproveBypass` → C-4d, `TestMCPWriteAutoApprove` → C-4a.

### Sub-Scope-Status

| Sub | Was | Failures | Status | Commit |
|---|---|---|---|---|
| **C-4c** | `TestClientSettingsDB` ersatzlos streichen (obsolete `client_settings`-Tabelle) | 4 → 0 | ✅ | `0670e2b` |
| **C-4b** | 4 Klassen aus `test_client_settings.py` ersatzlos streichen (`TestSeedOnce`, `TestApprovalGetters`, `TestClientSettingsCRUD`, `TestOpsClientsAPI`) | 13 → 0 | ✅ | `3d7c513` |
| **C-4a** | Legacy-IDs in Test-Bodies/Headers austauschen + ~13 Backend-Sites (Worker Bee, Assessment, M² defaults). Plus `TestMCPWriteAutoApprove`-Umbau (DR-7). | 9 + Backend + ~6 (TestMCPWriteAutoApprove) | ⏳ | — |
| **C-4d** | Test-lokale Legacy-IDs auf `SlotActivation`-Fixture umbauen + Q3-B-Folge. Plus `TestReadAutoApproveBypass`-Umbau (DR-7, Slot-Universum-Konflikt). | ~38 + 16 errors + 6 (TestReadAutoApproveBypass) | ⏳ | — |

### Reihenfolge-Rationale (DR-6)

Leicht-vor-schwer + Risiko-Minimierung:
- **c zuerst** (✅): triviale Streichung, sofortiger Failure-Reduce um 4, schafft Vertrauen in den Korridor.
- **b vor a**: API-Migration ist mechanisch und pro Test-Klasse abgrenzbar (`update_client_settings` → `GovernanceTooling.set_approval(...)`). Sobald die abgeschafften APIs aus den Test-Pfaden weg sind, sind Legacy-ID-Probleme in a leichter zu lesen.
- **a vor d**: a sind Test-lokale Body/Header-Änderungen (single-test scope). d sind Fixture-Refaktorisierungen mit Slot-Universum-Konflikt — letzteres ist die einzige Sub-Scope-Klasse mit echter Design-Frage.
- **d zuletzt**: hier muss erst beim IST-Scan die Slot-Universum-Strategie pro Test entschieden werden (siehe "C-4d Watch-Item" unten).

### Commit-Granularität

**Ein Commit pro Sub-Scope** (vier Commits insgesamt für C-4). Rationale: bisect-tauglich. Backend-Sites (~13) für C-4a kommen mit ins C-4a-Commit, weil sie semantisch zu Legacy-IDs gehören.

### Cross-Review

| Sub | Cross-Review nötig? | Begründung |
|---|---|---|
| C-4b | nein | mechanischer API-Refactor |
| C-4a | nein | mechanische ID-Substitution |
| C-4d | **vielleicht** | falls Slot-Universum-Strategie nicht-trivial wird oder Tests semantisch verschoben werden — beim C-4d-IST-Scan entscheiden |

### Drift-Vorhersage pro Sub-Scope (Korridor-Disziplin)

| Nach | Passed | Failed | Errors | Total |
|---|---|---|---|---|
| C-4c (✅) | 1438 | 71 | 16 | 87 |
| C-4b (✅) | 1438 | 58 | 16 | 74 |
| C-4a | 1438 + ~15 | ~43 | 16 | ~59 |
| C-4d | 1438 + ~59 | ~0 | 0 | ~0 |

Hinweis: Pass-Counts nach a/d sind grobe Schätzungen unter Annahme, dass `TestReadAutoApproveBypass` (6 Tests) und `TestMCPWriteAutoApprove` (6 Tests) durch DR-7 in C-4a/d wieder grün werden. Die exakten Zahlen pro Sub-Scope-Run werden vor jedem Commit als Drift-Vorhersage formuliert.

### Nächster konkreter Schritt — C-4a IST-Scan

1. `grep`-Audit über alle Tests + Backend-Code: welche Vorkommen der Legacy-IDs `claude_desktop`, `local_client`, `gepetto_ui`, `spark_llm`, `ext_client`, `auto_client`, `confirm_client` sind in C-4a-Scope (Bodies/Headers/Defaults) vs. C-4d-Scope (Fixture-Configs)?
2. Mapping pro Site fixieren — verwendet kanonisches Legacy-ID → Slot-Mapping aus diesem Tracker
3. `TestMCPWriteAutoApprove` Umbau-Plan (DR-7-Verschiebung): `claude_desktop` → `external_1`, `update_client_settings(...)` → `GovernanceTooling.set_approval(...)`, plus eventuell Header-Anpassung wenn MCP-Adapter `claude_desktop` als Header verwendet
4. Design-Lock-Memo (kurz, im Tracker) — kein Cross-Review (mechanischer Refactor)
5. Code: ein Commit für C-4a

### Watch-Items für C-4d (nicht jetzt, beim C-4d-IST-Scan dran)

| Item | Strategie-Optionen |
|---|---|
| Slot-Universum-Konflikt | (a) Test-Redesign auf 1 Slot/Test mit `set_approval` mid-test. (b) Zusätzliche Slot-Nutzung. (c) Tests zusammenführen. **Empfehlung Default: (a)**, Fallback (c) pro Einzelfall. (b) verworfen — verwässert `policy_role`-Semantik. |
| Q3-B-Folge | Tests, die nicht-geseedete IDs verwenden, scheitern jetzt mit `not_governance_authorized` statt `denied`. Lösung beim Fixture-Umbau (Seeding mit `governance_authorized=True`). |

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

## Failure-Klassifikation (Stand post-C-4b)

| Kategorie | Count | Symptom | Auflösung |
|---|---|---|---|
| **C-4a** (Legacy-IDs in Bodies/Headers, plus `TestMCPWriteAutoApprove` via DR-7) | 9 + ~6 | `ValueError: Unknown or unoccupied client_id`, `assert 'external_1' == 'claude_desktop'`, `update_client_settings`-AttributeError in MCPWriteAutoApprove | C-4a löst |
| **C-4b** (abgeschaffte AccessService-APIs in den 4 gestrichenen Klassen) | **0** ✅ | (war 13 vor `3d7c513`) | **Resolved** in Commit `3d7c513` (4 Klassen aus `test_client_settings.py` gestrichen — semantische Coverage in `MK/governance/tests/` + `test_ops_authz.py`). |
| **C-4c** (obsolete `client_settings`-Tabelle) | **0** ✅ | (war 4: `no such table: client_settings`) | **Resolved** in Commit `0670e2b` (TestClientSettingsDB gestrichen — semantische Coverage in `MK/governance/tests/`). |
| **C-4d** (test-lokale Legacy-IDs + Q3-B-Folge, plus `TestReadAutoApproveBypass` via DR-7) | ~38 + ~6 | `assert 'denied' == 'allow'`, `assert 403 == 200/202`, `not_governance_authorized` für ungeseedete IDs, plus `update_client_settings`-AttributeError in TestReadAutoApproveBypass | C-4d löst |
| **C-4d** (Setup-Errors, IP-Binding/Slot-Mismatch) | 16 | Setup-Fehler beim Fixture-Build | C-4d löst |
| **D** (unbekannt) | **0** | — | — |
| **Gesamt** | **74** | (58 failed + 16 errors) | |

**C-4b-Drift-Verifikation:** Vor C-4b 71 failed; nach C-4b 58 failed. Reduktion = 13 (1+3+5+4 Tests aus 4 gestrichenen Klassen). Pass-Count exakt 1438 (unverändert) — keine Tests vorher grün, jetzt rot. Reine Streichung, null Kollateralschaden.

**Gate-Check:** Null Failures in Kat D. C-4b-Commit-Bedingung erfüllt.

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

### DR-6 — C-4 Sub-Scope-Reihenfolge: c → b → a → d (post-C-4c)

**Entscheidung:** Reihenfolge gelockt nach leicht-vor-schwer + Risiko-Minimierung. C-4c ✅ als Eröffnung, C-4b als mechanischer API-Refactor, C-4a als mechanische ID-Substitution mit Backend-Sites, C-4d zuletzt wegen Slot-Universum-Konflikt.

**Commit-Granularität:** Ein Commit pro Sub-Scope (bisect-tauglich).

**Cross-Review:** Kein Cross-Review für b/a/c (mechanische Refactors). Für d eventuell — beim C-4d-IST-Scan entscheiden.

**Slot-Universum-Strategie für C-4d:** TBD beim C-4d-IST-Scan. Drei Optionen dokumentiert in "Nächste Aktion — C-4 / Watch-Items für C-4d". Default-Empfehlung: Test-Redesign (Strategie a), Fallback Tests-Zusammenführen (c).

**Konsequenz:** Drift-Vorhersage pro Sub-Scope wird vor jedem Test-Run formuliert (C-3-Lektion 15).

### DR-7 — C-4b Sub-Scope-Re-Cut auf reine Streichung (post-C-4b IST-Scan)

**Entscheidung:** C-4b wird auf reine Streichung verschlankt. Vier Klassen aus `test_client_settings.py` werden ersatzlos gestrichen (`TestSeedOnce`, `TestApprovalGetters`, `TestClientSettingsCRUD`, `TestOpsClientsAPI`). Zwei ursprünglich C-4b-zugeordnete Klassen werden in andere Sub-Scopes verschoben:
- `TestReadAutoApproveBypass` → **C-4d** (Slot-Universum-Konflikt: Test braucht 3 `local_remote`-Clients gleichzeitig, das ist Fixture-Problem nicht API-Problem)
- `TestMCPWriteAutoApprove` → **C-4a** (Legacy-ID `claude_desktop` im Body/Header dominiert, API-Umbau ist sekundär)

**Rationale:** Der C-4b-IST-Scan (`workspace/BL-046_Slice_1_C4b_IST_Scan.md`) hat gezeigt, dass die abgeschafften AccessService-APIs ausschließlich in Tests aufgerufen werden — null Produktions-Aufrufe. Vier der sechs betroffenen Klassen testen Implementierungs-Details des nicht mehr existierenden `client_settings`-Schemas; deren Verhaltens-Coverage liegt vollständig in `MK/governance/tests/` + `test_ops_authz.py`. Streichen ist ersatzlos im selben Sinn wie C-4c.

**Cross-Review:** ChatGPT hat die Verschlankung approved mit harter Bedingung: Streichung von `TestOpsClientsAPI` nur wenn `test_ops_authz.py` GET+PUT für `/ops/clients` inklusive Authz-Pfade abdeckt. Bedingung verifiziert (4 dedizierte Tests bei Z.197/214/235/263 in `test_ops_authz.py`).

**Drift-Verifikation:** Vorhersage 13–18 Failures-Reduktion, tatsächlich exakt 13 (1+3+5+4 aus den 4 gestrichenen Klassen). Pass-Count exakt 1438 (unverändert).

**Konsequenz für C-4a/d:**
- C-4a-Failure-Korridor erhöht sich um ~6 (TestMCPWriteAutoApprove)
- C-4d-Failure-Korridor erhöht sich um ~6 (TestReadAutoApproveBypass)
- Gesamt-C-4-Schluss-Drift unverändert (74 → 0)

**Slot-Mapping für verschobene Klassen:**
- `claude_desktop` → `external_1` (kanonisch, Desktop-Client-Semantik)
- `auto_client`/`ext_client`/`confirm_client` → wie in "Canonical Legacy-ID → Slot-Mapping"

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

### Aus C-4b (NEU)

17. **Cross-Review-Bedingungen sind aussagekräftiger als Cross-Review-Endorsements.** ChatGPT hat C-4b approved, aber mit einer prüfbaren Bedingung (`test_ops_authz.py` muss GET+PUT-Authz-Coverage haben). Eine Bedingung schlägt eine pauschale "sieht gut aus"-Antwort: sie zwingt zur Verifikation und macht den Review auditable. Lesson: bei Cross-Reviews um Bedingungen bitten, nicht um Approvals.

18. **IST-Scan-Memos sollten Outcome-Blöcke bekommen.** Das C-4b-Memo war ursprünglich nur ein IST-Snapshot mit Empfehlungen. Beim Persistieren in den Workspace wurde ein Outcome-Block angehängt ("was wurde umgesetzt, was war die tatsächliche Drift"). Das macht das Memo für spätere Chats (z.B. C-4a-IST-Scan) nutzbar als Cross-Cutting-Referenz, ohne dass sie raten müssen, ob die Empfehlungen befolgt wurden. Pattern für alle künftigen IST-Scans: am Ende der Execution Outcome-Block einfügen.

19. **Memo-Schätzungen sind weniger zuverlässig als klassen-genaue Zählung.** Das Memo sagte "~17 Failures-Reduktion". Klassen-genaue Zählung (1+3+5+4) ergab 13. Tatsächliche Reduktion: 13 — keine Parametrisierungs-Multiplikatoren in den gestrichenen Klassen. Lesson: bei Streichungen lieber Test-Methoden zählen als Memo-Schätzungen übernehmen. Drift-Korridor von der konservativen Zählung zur Memo-Schätzung als obere Grenze — nicht andersrum.

20. **TOC-Drift bei Code-File-Headers ist eigene Wartungs-Aufgabe.** Nach 4 gestrichenen Klassen war der `Coverage:`-Header in `test_client_settings.py` veraltet (zeigte noch Sektionen #1/#2/#3/#6/#7). Der TOC wurde im selben Edit bereinigt. Pattern: bei Streichungen immer prüfen, ob File-Header-TOC mitgepflegt werden muss.

### Aus C-2 (NEU)

6. **Scope-Definitionen können während der Execution erweitert werden müssen.** Das ursprüngliche C-4-Verständnis war zu eng — die post-C-2-Verifikation deckte drei zusätzliche Sub-Scopes auf. Das ist kein Planungsfehler, sondern normaler Architektur-Discovery-Prozess. Wichtig: scope-changes explizit dokumentieren (DR-3), nicht stillschweigend ausweiten.

7. **Eine saubere Failure-Klassifikation ist selbst ein Commit-Artefakt.** Die 90 Failures in vier Kategorien einzuordnen dauerte ~20 Minuten, macht aber den Commit auditable und die C-4-Arbeit planbar. Ohne diese Klassifikation wäre C-4 ein amorphes "fix the tests"-AP.

8. **Test-Helper im Produktions-Package (nicht Test-Tree) ist der richtige Ort für fixture-fabrics.** `Gepetto/MK/governance/testing.py` statt `Gepetto/MK/governance/tests/_helpers.py`. Rationale: cross-tree-Imports von `_helpers`-Modulen sind keine stabile Foundation. Pattern wird für BL-047 Registry übernommen.

9. **PowerShell `Tee-Object` + pytest-ANSI-Codes: zwei Schritte.** Konsole mit Farben, Datei post-processing mit `-replace "`e\[[0-9;]*m"`. Sonst entweder Datei unlesbar (Raw-ANSI) oder Konsole farblos. Convenience-Wrapper sparen 30 Sekunden pro Testlauf.