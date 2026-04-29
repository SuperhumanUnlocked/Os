# BL-046 Slice 1 — Progress Tracker

**Last updated:** 2026-04-26 (E-1 committed — Point of No Return passed; YAML-Welt-Reste retired)
**Branch:** `feature/bl046-slice1-mk-governance` (post-E-1)
**Current AP:** A-0..A-8 ✅ | B-1a..B-1c ✅ | C-1 ✅ | C-2 ✅ | C-3 ✅ | C-4 ✅ | D-1 ✅ | D-2 ✅ | **E-1 ✅** → **Next:** E-2 (Docs)
**Gepetto state:** **UP** (post-E-1, MKStore alleinige SoT für Clients).
**Point of No Return:** ✅ passed in E-1 commit `7bd9ed4`.
**Test-Baseline:** 1512 passed / 0 failed / 0 errors (unverändert post-E-1).

---

## Bootstrap für einen neuen Chat

**Dieser Chat hat E-1 abgeschlossen. Ein neuer Chat resumiert mit E-2 (Docs).**

1. `workspace/master.md` — §6 (aktueller Stand, post-E-1, v1.51.8)
2. `workspace/BL-046_Slice_1_Concept.md` — **v0.6.0** mit Post-A-8-Korrektur
3. `workspace/BL-046_Charter.md` — **v0.7.1** (policy_role Amendment)
4. `workspace/BacklogMaster.md` — BL-048 (Confirmation Flow Normalization) und **BL-049 (Normalize /ops/* authorization to MK governance)** sind beide als Slice-2-Carry-outs gelockt
5. **Diese Datei** — Sub-Scope-Status + DR-4-Korrektur + DR-11 + "Hintergrund — E-1" + "Nächste Aktion — E-2"
6. Git-Verifikation:
   ```powershell
   cd D:\Lab
   git log --oneline -5
   # Erwartet: HEAD = <e1-doc-commit> docs(BL-046 E-1): tracker + master.md post-E-1
   #          davor 7bd9ed4 feat(BL-046 E-1): drop clients.yaml + client_settings table
   #          davor 96a6e2f docs(BL-046 D-2): E-1 path correction post-preflight + preflight scripts
   #          davor 2f1e8f4 docs(BL-046 D-2): tracker post-D-2 PASS + DR-4 correction + DR-11 + BL-049
   #          davor <templates-commit> fix(BL-046 D-1): slot IDs in service.yaml templates + ops nesting fix
   ```
7. Live-State-Verifikation:
   ```powershell
   .\Gepetto\venv\Scripts\python.exe -m Gepetto.persistence status
   # Erwartet: governance | ok | current=2 | expected=2 ; registry | ok | current=2 | expected=2
   ```
8. Test-State-Verifikation:
    ```powershell
    .\Gepetto\venv\Scripts\python.exe -m pytest Gepetto/ --basetemp=C:\Temp\pytest-gepetto --tb=no -q
    # Erwartet: 1512 passed / 0 failed / 0 errors
    ```
9. Resume bei E-2 — Docs. Edits: `FACT_SHEET_S1_AccessService.md` (MKStore-backed, clients.yaml retired), evtl. `FACT_SHEET_M2.md`, `.gitignore`-Audit, BacklogMaster BL-048/BL-049 Detail-Cards verifizieren. Cleanup: Pre-flight + DROP-Scripts aus `workspace/` löschen (oder erst nach E-3). Danach E-3 (Merge nach master, Tag `v1.52.0`, Handoff für Slice 2).

### Was ein Replacement-Chat als erstes tun muss

E-1 ist abgeschlossen. Point of No Return passed. `clients.yaml` weg, `client_settings`-Tabelle gedropt. MKStore in `MK/governance/data/governance.db` ist alleinige SoT für Clients. Live-Smoke 5/5 PASS verifiziert.

Reihenfolge für den neuen Chat:
1. Diese Datei lesen — insbesondere "Hintergrund — E-1" und "Nächste Aktion — E-2"
2. Bootstrap-Verifikation (Schritte 6–8 dieses Bootstraps)
3. E-2-Plan formulieren: welche Doku-Files brauchen Update, in welcher Reihenfolge, in welchem Commit?
4. Edits durchführen, ein Doku-Commit
5. Pre-flight + DROP-Scripts cleanup-Entscheidung
6. → E-3 (Merge + Tag `v1.52.0` + Handoff)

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
| **C-4** | Backend + Test hardcoded-ID migration (erweitert — siehe unten) | ✅ | Sub-Scope-Reihenfolge gelockt: c → b → a → d (DR-6). C-4c ✅ (Commit `0670e2b`). C-4b ✅ (Commit `3d7c513`, 13 Tests gestrichen, ChatGPT-Review approved). C-4a ✅ (Commit `abedf13`). C-4d ✅ (Commit <c4d-commit>, 4 Test-Files + 1 C-4a-Tail in einem Commit, Drift exakt vorhergesagt 1466/42/4 → 1512/0/0). DR-7 lockt Re-Cut: `TestReadAutoApproveBypass` → C-4d, `TestMCPWriteAutoApprove` → C-4a. DR-9 lockt C-4a-Tail (`test_execution_router::WORKER_POLICY` `spark_llm` → `internal_2`) im C-4d-Commit statt eigener Hotfix. Status-Tabelle in Sektion "C-4 Sub-Scopes". |
| **C-5** | UI hardcoded-ID migration | ⏳ | 5 Code-Sites laut A-7 Addendum. Option A/B-Lock für `governance-panel.js` vor C-5. |

### Phase D — Validation (GATE)

| AP | Titel | Status | Was liefert es |
|---|---|---|---|
| D-1 | Test cleanup + grep-gate | ✅ | Grep auf alle 7 Legacy-IDs gegen `Gepetto/`-Code. 3 Code-Sites gefixt: `service.yaml` (`ip_client_binding` + Dead-Config-Listen `visible_client_ids`/`approve_client_ids` auf Slot-IDs), `test_ap10_m2_routing.py::WORKER_POLICY` (`spark_llm`→`internal_2`), `test_e2e.py::WORKER_POLICY_INTEG` (`spark_llm`→`internal_2`). ~250 Whitelist-Hits korrekt klassifiziert. Templates-Fix als Folge-Commit (`service.yaml.example`, `.template`: Slot-IDs + `ops:`-Nesting unter `http:`). Test-Baseline 1512/0/0 unverändert. |
| D-2 | Full-stack smoke | ✅ | **GATE PASS.** 5 Curl-Cases live verifiziert (siehe "Hintergrund — D-2 Smoke" unten): Read internal_0 → 200; Read internal_2 → 200; Write internal_2 → 202 + req_id; Approve via internal_0 → 200 executed; Re-Read → 200 + Content. Erstes Mal seit C-1, dass Gepetto UP ist. UI-403-Fehler als erwarteter C-5-Carry-out klassifiziert (DR-11/BL-049). |

### Phase E — Cleanup (Gepetto UP)

| AP | Titel | Status | Was liefert es |
|---|---|---|---|
| **E-1** | Physical delete | ✅ | **Point of No Return passed** in commit `7bd9ed4`. `git rm Gepetto/MK/policies/clients.yaml` + `DROP TABLE client_settings` aus `access.db` (4 rows). Pre-flight grep bestätigte alle Refs als Comments/Migration-CLI. Post-DROP Test-Baseline 1512/0/0 unverändert. Live-Smoke 5/5 PASS. Backups in `Z_Archiv/BL-046_Slice_1_E1_backup/`. |
| E-2 | Docs | ⏳ | FACT_SHEET_S1, master.md §3/§4 (in progress), .gitignore-Audit, BacklogMaster BL-048/BL-049 finalisieren. |
| E-3 | Merge + tag + handoff | ⏳ | Tag `v1.52.0`, Handoff für Slice 2. |

---

## Migrations-Meilensteine

| Stand | Bedeutung | Rollback |
|---|---|---|
| B-1c ✅ | Daten vollständig migriert inkl. `policy_role`. `governance.db` bereit für C-Konsum. | `git checkout master` — trivial. |
| C-1 ✅ | PolicyEngine MKStore-ready, aber AccessService-Konstruktor noch `dict`-basiert. | `git checkout master` — trivial. |
| C-2 ✅ | S1 liest MKStore. `clients.yaml` wird nicht mehr geladen. `client_settings`-DB-Seed-Logic entfernt, aber DB-Datei + Tabelle noch physisch da. | `git checkout master` — trivial. |
| C-3 ✅ | `/ops/clients` HTTP-Endpoint funktioniert wieder (MKStore-backed). `governance_authorized`-Gate wirkt systemweit (alle 4 /ops/*-Router). M² hat zusätzliche Legacy-Authz-Schichten (siehe DR-4). | `git checkout master` — trivial. |
| C-4 ✅ | Backend + Test Legacy-IDs weg. Tests grün. | `git checkout master` — trivial. |
| D-2 PASS ✅ | Full-Stack-Smoke OK live verifiziert. Gepetto UP. YAML + `client_settings` existieren noch, ungenutzt. | `git checkout master` noch möglich. |
| **E-1 executed ✅** | **`clients.yaml` gelöscht (`git rm`), `client_settings`-Tabelle gedropt aus `access.db`. Point of No Return passed in commit `7bd9ed4`.** | Code-Rollback via `git checkout master` möglich. DB-Rollback braucht Backup aus E-1 Phase 2 (`access.db.pre-E1.*.bak` + `governance.db.pre-E1.*.bak` in `Z_Archiv/`). Praktisch reversibel solange Backup existiert. |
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

## Nächste Aktion — E-2 Docs

**Status Stand 2026-04-26 post-E-1:** Point of No Return passed. MKStore alleinige Clients-SoT. Live-Smoke 5/5 PASS. Bereit für E-2.

### E-2 Scope

Dokumentations-Phase. Edits, die das post-E-1-System spiegeln und für E-3 (Merge + Tag) bereit machen.

| Item | Was zu tun |
|---|---|
| `master.md` §3 (Repo Map) | `clients.yaml` aus Liste entfernt ✅ (in dieser Doku-Runde mit-erledigt) |
| `master.md` §6 (Current Ops) | E-1 als Last Completed, E-2 als Next ✅ (in dieser Doku-Runde) |
| `master.md` Version | v1.51.7 → v1.51.8 ✅ |
| `FACT_SHEET_S1_AccessService.md` | Update: "MKStore-backed; clients.yaml retired in BL-046 Slice 1 E-1 (2026-04-26)". Vermutlich auch Version-Bump und ggf. Hinweise auf entfernte Methoden. |
| `FACT_SHEET_M2.md` | Prüfen, ob `clients.yaml`-Bezug existiert. Falls ja: aktualisieren. |
| `.gitignore` | Audit: gibt es noch Einträge, die `clients.yaml` referenzieren? |
| `BacklogMaster.md` BL-048 + BL-049 | Detail-Cards verifizieren — sollten beide bereits READY sein (im D-2-Doku-Commit so committed). Nur Sanity-Check. |
| `workspace/E1_*.py` Forensics-Scripts | Cleanup-Entscheidung: jetzt löschen oder erst nach E-3? Header sagt "after E-3 merge". Empfehlung: behalten bis E-3, dann zusammen mit Branch-Merge löschen. |

### E-2 Reihenfolge

1. master.md + Tracker (dieser Commit) ✅
2. Lese FACT_SHEET_S1_AccessService.md, FACT_SHEET_M2.md, `.gitignore` — identifiziere Edits
3. Edits in einem zweiten Doku-Commit
4. BacklogMaster Detail-Card-Sanity-Check (kein Edit erwartet, nur Verifikation)
5. Test-Baseline-Verifikation 1512/0/0 (bei reinen Doku-Commits nicht nötig, aber harmlos)
6. → E-3 (Merge + Tag + Handoff)

### E-2 Risiken

| Risiko | Mitigation |
|---|---|
| FACT_SHEET hat versteckte Code-Examples mit Legacy-IDs | Beim Lesen prüfen; falls vorhanden: korrigieren |
| `.gitignore` ist gitignored — ein Eintrag macht eine Datei unsichtbar für Git, nicht löschbar | Audit ist nur Verifikation, kein Edit nötig falls clean |
| BacklogMaster BL-048/BL-049 Detail-Cards driften gegen Realität | Sanity-Check — Ist-Stand vs. Card. Bei Drift: kleiner Fix. |

### Was nach E-2 ansteht

- E-3: Merge nach `master`, Tag `v1.52.0`, Handoff-Memo für Slice 2 (BL-046 Slice 2 = EC Registry schema consolidation)
- Optional: Pre-flight + DROP-Scripts in `workspace/` löschen post-E-3
- Optional: Backups in `Z_Archiv/BL-046_Slice_1_E1_backup/` behalten oder löschen — Empfehlung: behalten für 30+ Tage als Sicherheits-Reserve

---

## Hintergrund — E-1 Point of No Return (abgeschlossen, 2026-04-26)

**Status:** YAML-Welt-Reste retired. MKStore alleinige Clients-SoT. Live-Smoke 5/5 PASS. Commit `7bd9ed4`.

### E-1 Pre-flight-Befunde

Vor dem destruktiven Schritt wurden zwei DBs identifiziert (initialer Tracker-Plan war auf einer DB, Realität hatte Tabelle in einer anderen):

| DB | Tabellen | E-1-Aktion |
|---|---|---|
| `Gepetto/MK/governance/data/governance.db` | `_schema_version` (2), `clients` (7) | Kein DROP — die DB ist post-A-8 sauber. Nur Backup als Sicherheit. |
| `Gepetto/EC/file_service/data/access.db` | `client_settings` (4 rows), `executed_requests`, `session_requests`, `sessions`, `workspace_config` | **`DROP TABLE client_settings`** — die Tabelle war seit C-2 ungenutzt. 4 Rows mit Legacy-IDs (claude_desktop, chatgpt_desktop, spark_llm, gepetto_ui), Stand 2026-04-08. |
| `Gepetto/EC/registry/data/registry.db` | (S0 Service Registry) | Nicht berührt — BL-046-orthogonal. |

### E-1 Pre-flight Code-References

Rekursiver grep gegen `Gepetto/**/*.py` (excl. `venv`, `__pycache__`, `tests`, `conftest`) auf `clients\.yaml` und `client_settings\b`. Hits klassifiziert:

| File | Hits | Kategorie |
|---|---|---|
| `EC/file_service/access_service.py` | 10 | Comments + Docstrings ("no longer loaded", "removed in C-2", "until E-1 drops it") |
| `EC/file_service/file_ops.py` | 1 | Docstring für `ClientLimits`-Dataclass-Herkunft |
| `EC/file_service/adapters/http_endpoints_ops_clients.py` | 11 | Funktionsname `get_client_settings`/`update_client_settings` + audit_log-action-Strings |
| `MK/governance/cli.py` | 11 | `migrate-from-yaml` CLI (one-shot, in B-1c gelaufen) |
| `MK/governance/tooling.py` | 14 | `migrate_from_yaml`-Funktionen (gleiche Kategorie wie cli.py) |

**Befund:** Kein einziger Hit war aktiver lesender/schreibender Code-Pfad. Alles Whitelist (Comments, Docstrings, Funktionsnamen, Migration-CLI). Pre-flight clean.

### E-1 Aktionen

| Phase | Aktion | Outcome |
|---|---|---|
| 1 | Pre-flight greps | Clean (siehe oben) |
| 2 | Backups in `Z_Archiv/BL-046_Slice_1_E1_backup/` | `governance.db.pre-E1.<ts>.bak` + `access.db.pre-E1.<ts>.bak` erstellt |
| 3 | `DROP TABLE client_settings` aus `access.db` | 4 rows deleted; before/after-Verifikation (5→4 Tabellen) erfolgreich |
| 4 | `git rm Gepetto/MK/policies/clients.yaml` | 1 deletion staged |
| 5a | Test-Suite re-run | 1512/0/0 unverändert |
| 5b | Live-Smoke (5 Cases analog D-2) | 5/5 PASS — Read internal_0 →200, Read internal_2 →200, Write internal_2 →202+req_id, Approve →200 executed, Re-Read →200+Content |
| 6 | Commit `7bd9ed4` + push | Erfolgreich |

### E-1 Befunde

1. **Tracker-DB-Pfad-Korrektur war notwendig.** Initialer E-1-Plan referenzierte `governance.db` als DROP-Ziel. Pre-flight zeigte: `client_settings` lebt in `access.db`. Lektion 34.
2. **`migrate-from-yaml` wird zu inert post-E-1.** Die Funktionen in `MK/governance/cli.py` + `tooling.py` sind weiterhin im Code, aber ohne `clients.yaml` und ohne `client_settings` als Inputs können sie nicht mehr ausgeführt werden. Cleanup-Frage für E-2 oder Slice 2.
3. **Backup-Strategie hat sich gelohnt.** Z_Archiv-Pfad gewahrt Reproduzierbarkeit, falls Bug entdeckt wird.
4. **Post-DROP Test-Suite blieb stabil.** Hat den C-2/C-3/C-4-Refactor bit-genau verifiziert: kein Test-Pfad las wirklich aus `client_settings`. Lektion 35.
5. **Live-Smoke-Re-Run war wertvoll.** Test-Suite ist statisch; Smoke verifiziert dynamisch dass kein lazy-loaded Code-Pfad auf entfernte Strukturen stößt. Lektion 36.

### E-1 Verdikt

**PASS.** Phase E-1 abgeschlossen. Slice 1 ist kurz vor Schluss — nur noch E-2 (Docs) + E-3 (Merge + Tag).

---

---

## Hintergrund — D-2 Full-Stack Smoke (abgeschlossen, 2026-04-26)

**Status:** Full-Stack Smoke gegen Live-System gefahren. 5 Curl-Cases. **5/5 PASS.**

### D-2 Setup

| Service | Port | Health |
|---|---|---|
| S1 Access | 8100 | ✅ healthy |
| S2 Router | 8000 | ⚠ unhealthy (Spark+Windows Ollama backends down) — erwartet, nicht D-2-blockierend |
| S5 Worker | 8300 | ✅ healthy |
| M² | 8200 | ✅ healthy (worker_governance_loaded=6) |
| Caddy E2E | 8080 | ✅ healthy |

### D-2 Smoke-Cases

| # | Case | Slot | HTTP | Verifikation |
|---|---|---|---|---|
| 1 | Read `workspace/master.md` | `internal_0` | 200 | C-2 IP-Binding + admin read_auto |
| 2 | Read `workspace/master.md` | `internal_2` | 200 | dito für local_remote read_auto |
| 3 | Write `workspace/d2_smoke_test.txt` | `internal_2` | 202 + req_id `req_c9667ce8b727` | C-1 PolicyEngine 3-way + ConfirmationHub Pending |
| 4 | Approve `req_c9667ce8b727` | `internal_0` | 200 + executed (correlation_id `http_5f1db6c0`) | C-3 Q3-B `governance_authorized` + Actor≠Actor + WriteExecutor Disk-Write |
| 5 | Re-Read `workspace/d2_smoke_test.txt` | `internal_2` | 200 + Content | End-to-End-Persistenz verifiziert |

### D-2 Befunde

1. **Backend-Pfade live verifiziert.** C-1 (3-way Return), C-2 (MKStore-backed AccessService), C-3 (governance_authorized Layer-3-Gate) wirken alle wie spezifiziert.
2. **UI 403-Fehler beim Governance-Tab.** UI sendet `clientId="gepetto_ui"` (Legacy-ID aus `config.js:8`). IP-Binding `127.0.0.1` lehnt das ab → 403. Erwarteter C-5-Carry-out (A-7-Addendum). Nicht-blockierend für D-2 Backend-Gate.
3. **DR-4-Erkenntnis:** Beim live-Test mit Cross-Lesen der M²-Endpoints aufgefallen: `approve_client_ids` und `visible_client_ids` werden in M²/flow, M²/boundary, M²/identity weiterhin aktiv konsumiert. Tracker-Aussage "Dead Config" war nur für S1 zutreffend. DR-4 wurde korrigiert (siehe unten), BL-049 als Slice-2-Carry-out angelegt.
4. **PowerShell-JSON-Quoting-Quirk** beim ersten Curl-Versuch: Inline-Backslash-Escapes in `-d '{\"path\":...}'` werden von PowerShell verfälscht → 422 JSON-decode-Error. Workaround: `$body = '{...}'` Variable + `--data-raw $body`. Lektion 30.

### D-2 Verdikt

**PASS.** Backend-Smoke grün. Phase D abgeschlossen. Bereit für E-1.

---

## Hintergrund — D-1 Test cleanup + grep-gate (abgeschlossen)

**Status Stand 2026-04-26 post-D-1:** Grep-Gate auf alle 7 Legacy-IDs in `Gepetto/`-Code durchgeführt.

### D-1 Outcome

| Code-Site | Fix | Mapping |
|---|---|---|
| `Gepetto/EC/file_service/config/service.yaml` | `ip_client_binding` (4 IDs) + `visible_client_ids` (3 IDs) + `approve_client_ids` (1 ID) | `claude_desktop`→`external_1`, `chatgpt_desktop`→`external_2`, `spark_llm`→`internal_2`, `gepetto_ui`→`internal_0` |
| `Gepetto/M2/tests/test_ap10_m2_routing.py:96` | `WORKER_POLICY` dict-Key | `spark_llm`→`internal_2` |
| `Gepetto/EC/workerbee/tests/integration/test_e2e.py:148` | `WORKER_POLICY_INTEG` dict-Key | `spark_llm`→`internal_2` |

### D-1 Whitelist (250+ Hits korrekt klassifiziert)

| Kategorie | Beispiele | Begründung |
|---|---|---|
| `MK/policies/clients.yaml` + `zones.yaml` | Gesamte Source-of-Truth | Migration-Quelle, lebt bis E-1 |
| `MK/governance/tests/test_yaml_migration.py` | 14 Hits `claude_desktop`/`gepetto_ui` etc. | Tests prüfen explizit YAML-Migration-Pfad |
| `MK/governance/tooling.py:115-118` | `_YAML_TO_SLOT`-Mapping | Single Source of Truth für `migrate-from-yaml` |
| Slot-Mapping-Comments | `# claude_desktop → external_1` in conftest, test_http_adapter | Doku, korrekt |
| `M2/identity/tests/test_session_manager.py` (18 Hits) | `client_id="claude_desktop"` | Opaque-String-Tests, kein MKStore-Bezug |
| `M2/flow/tests/test_confirmation_hub.py` (13 Hits `test_client`) | dito | dito |
| `M2/identity/tests/test_session_request_store.py` | dito | dito |
| `M2/tests/test_admin_cli.py` (4 Hits) | `client_id="claude_desktop"` | dito |
| `M2/tests/test_worker_audit.py` (3 Hits `spark_llm`) | `audit_logger.log_sync(client_id="spark_llm", ...)` | Audit-Logger durchreicht String 1:1, kein MKStore-Lookup |
| `access_service.py:50,453,583` | Docstrings + Audit-Pseudo-Identität "admin" | Docstring/String-Konstante; "admin" als Operator-Identität in Audit-Log ist semantisch separat von MKStore-Slot |
| `M2/identity/stores/session_request_store.py` (5 Hits) | Docstrings/Beispiele | Doku |
| `policy_role="admin"` (alle Vorkommen) | MKStore-Wert, nicht client_id | Korrekt |
| `Slot-Mapping-Comments` in test-Files | dokumentierte Slot-Mappings | Korrekt |
| `chatgpt_desktop` in `_YAML_TO_SLOT` (`tooling.py`) | Migration-Mapping (nicht im Initial-Grep-Pattern, beim Edit entdeckt) | Migration-Quelle |

### D-1 DR-2 Prüfung

`require_confirmation`-Mapping zwischen PolicyEngine und AccessDecision wurde geprüft. Befund:
- **Write-Pfad**: `policy_decision`-Variable wird nach Schritt 3 nicht direkt konsumiert; binärer `client.write_auto_approve` entscheidet zwischen `allow` und `pending_confirmation`. Funktioniert bit-kompatibel zu pre-C-1.
- **Read-Pfad**: dito mit `client.read_auto_approve`.
- **Semantik-Frage**: Sicht A (Zone hat letztes Wort) vs. Sicht B (Client hat letztes Wort). Aktuelles System setzt Sicht B durch, was bit-kompatibel ist.

**Entscheidung (DR-10):** BL-048 bleibt Slice-2-Carry-out. Status quo akzeptiert. Kein D-1-Code-Edit für DR-2.

### D-1 Lessons (NEU)

27. **Grep-Gate als Verifikations-Schritt, nicht Migrations-Schritt.** D-1 sollte mindestens 0 und maximal 5 Code-Sites finden — tatsächlich waren es 3 (1 Production-Config + 2 Test-Konstanten-Dicts). Das ist gesund: zeigt, dass C-4a/d die meiste Arbeit gemacht hat. **Lesson:** Verifikations-Schritte sollten vorhersagbar klein sein. Falls > 5 Hits: das ist kein D-1-Outcome, sondern verdeckter C-4-Restbestand und braucht eigene Klassifikation.

28. **Pseudo-Identitäten in Audit-Logs sind semantisch separat von MKStore-Slots.** `access_service.py:453` setzt `client_id="admin"` im audit_logger.log_sync()-Call für workspace_root_change. "admin" ist hier ein semantischer Marker ("Operator-initiiert"), kein MKStore-Slot. Audit-Logger validiert nichts gegen MKStore. **Lesson:** Bei grep-Gates prüfen, ob ein Hit ein MKStore-Reference oder eine Pseudo-Identität ist. Pseudo-Identitäten sind Whitelist; MKStore-References sind Code-Sites.

29. **`chatgpt_desktop` ist die 8. Legacy-ID.** Nicht im Initial-Grep-Pattern (war nicht in der Tracker-Liste der "7 kanonischen IDs"), aber im `_YAML_TO_SLOT`-Mapping in `tooling.py` enthalten. Beim D-1-Edit entdeckt und mit-migriert (`chatgpt_desktop` → `external_2`). **Lesson:** "7 kanonische IDs" war eine Tracker-Vereinfachung; das wahre Universum hat 8 Legacy-IDs (alle 4 in `MK/policies/clients.yaml` + 4 weitere im `service.yaml`-IP-Binding). Für D-2/E-1: ggf. das `_YAML_TO_SLOT`-Mapping als Single Source of Truth für Legacy-ID-Liste verwenden.

---

## Hintergrund — C-4 Backend + Test hardcoded-ID Migration (abgeschlossen)

### Sub-Scope-Status

| Sub | Was | Failures | Status | Commit |
|---|---|---|---|---|
| **C-4c** | `TestClientSettingsDB` ersatzlos streichen (obsolete `client_settings`-Tabelle) | 4 → 0 | ✅ | `0670e2b` |
| **C-4b** | 4 Klassen aus `test_client_settings.py` ersatzlos streichen (`TestSeedOnce`, `TestApprovalGetters`, `TestClientSettingsCRUD`, `TestOpsClientsAPI`) | 13 → 0 | ✅ | `3d7c513` |
| **C-4a** | Legacy-IDs in Test-Bodies/Headers + 7 Backend-Sites (worker_loop, worker_policy.yaml, assessment/config, mcp_adapter FATAL-Help, M² defaults). Plus `TestMCPWriteAutoApprove`-Umbau (DR-7). Plus Doku-Sites (3 sessions-docstrings, conftest-Comments). | 9 + Backend + ~6 → 0 | ✅ | <c4a-commit> |
| **C-4d** | Test-lokale Legacy-IDs auf `SlotActivation`-Fixture umbauen + Q3-B-Folge. Plus `TestReadAutoApproveBypass`-Umbau (DR-7). Plus 4 verbleibende `TestOpsReadEndpoints::test_ops_pending_*` Setup-Errors. Plus `test_granular_actions.py` Fixture-Umbau. Plus C-4a-Tail (`test_execution_router::WORKER_POLICY` `spark_llm`-Schlüssel, DR-9). | 42 + 4 errors → 0 | ✅ | <c4d-commit> |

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
| C-4a (✅) | 1466 | 42 | 4 | 46 |
| C-4d (✅) | **1512** | **0** | **0** | **0** |

**C-4d-Drift-Outcome (exakt vorhergesagt, +46 / -42 / -4):** Vorhersage 1512/0/0 traf Punkt-genau. Erklärung: pro Cluster sauber klassifiziert, Edit-First-Ansatz ließ keinen Fixture-Drift entstehen. Lektion 19 (klassen-genaue Zählung statt Memo-Schätzung) hat sich erneut bewährt — das pre-Edit-Bild war 41 failed + 4 errors = 45, der eine Surplus-Failure (`test_execution_router`) wurde als C-4a-Tail klassifiziert (DR-9) und im selben Commit mitgenommen. Lektion 24 dokumentiert den Edit-First-Approach (kein Pre-IST-Scan-Memo, direkt zum Edit).

**C-4a-Drift-Outcome (positive Abweichung +11 passed / -12 errors):** Memo-Vorhersage war 1448–1455 / 41–48 / 16. Tatsache 1466 / 42 / 4. Erklärung: Der `test_http_adapter`-Koppel-Block-Edit (Q1=A) hat `TestOpsReadEndpoints` und `TestOpsActionEndpoints` vollständig saniert (Bodies + Headers + `ip_client_binding` + `ops.visible/approve_client_ids` + `hidden_client`-Mutationen in einem Edit). Damit wurden 12 der 16 ursprünglichen Setup-Errors als C-4a-Anteil erfasst, die zuvor C-4d zugeordnet waren. Verbleibend in C-4d: 4 `TestOpsReadEndpoints::test_ops_pending_*` Setup-Errors (visibility-Logik) plus die ~42 Body/Header-Failures. Lektion 21 dokumentiert das Pattern.

C-4d-Drift-Vorhersage post-C-4a revidiert: ~46 → 0 (vs. ursprünglich ~59 → 0). Präemptive C-4d-Reduktion durch C-4a-Koppel-Block.

### C-4a Design-Lock (post-IST-Scan, 2026-04-26)

**Status:** IST-Scan abgeschlossen. Mirko-Antworten Q1=A (test_http_adapter als Koppel-Block), Q2=A (TestMCPWriteAutoApprove ID-Sub + API-Umbau in einem Edit), Q3=C (Tests + Backend parallel in einem Commit). Kein Cross-Review (DR-6).

#### Test-Sites (Body/Header/Mock/Konstruktor) — alle Datei-Hits

| Datei | Site | Vorher | Nachher | Slot |
|---|---|---|---|---|
| `test_mcp_governance.py` | `TestMCPGovernanceInit::test_adapter_initialization` (Z.49) | `assert mcp_adapter.client_id == 'claude_desktop'` | `assert mcp_adapter.client_id == 'external_1'` | external_1 |
| `test_mcp_governance.py` | `TestMCPZoneDeny::test_access_write_denied_zone` (Z.95) | `MCPAdapter('claude_desktop', audit_log_path=...)` | `MCPAdapter('external_1', audit_log_path=..., mk_db_path=temp_workspace['governance_db'])` | external_1 |
| `test_mcp_governance.py` | `TestMCPZoneDeny::test_access_append_denied_zone` (Z.131) | `MCPAdapter('claude_desktop', audit_log_path=...)` | `MCPAdapter('external_1', audit_log_path=..., mk_db_path=temp_workspace['governance_db'])` | external_1 |
| `test_mcp_governance.py` | `TestMCPPathAndAudit::test_audit_log_written` (Z.158) | `assert last_entry['client_id'] == 'claude_desktop'` | `assert last_entry['client_id'] == 'external_1'` | external_1 |
| `test_mcp_governance.py` | `TestMCPWriteAutoApprove` (5 Tests) | `mcp_adapter.access_service.update_client_settings("claude_desktop", write_auto_approve=True)` | `GovernanceTooling(temp_workspace['governance_db']).set_approval("external_1", write=True, actor="test")` | external_1 |
| `test_mcp_governance.py` | `TestMCPPolling::test_session_poll_timeout` (Z.286) | `Mock(client_id="claude_desktop", ...)` in `AccessDecision` | `Mock(client_id="external_1", ...)` | external_1 |
| `test_mcp_governance.py` | `TestMCPPolling::test_no_polling_on_denied` (Z.395) | `Mock(client_id="claude_desktop", ...)` | `Mock(client_id="external_1", ...)` | external_1 |
| `test_mcp_writes.py` | `test_access_write_admin_client_also_pending` (Z.55) | `MCPAdapter('local_client', audit_log_path=...)` | `MCPAdapter('internal_2', audit_log_path=..., mk_db_path=temp_workspace['governance_db'])` | internal_2 |
| `test_mcp_delete.py` | `test_delete_zone_deny` (Z.118) | `MCPAdapter('claude_desktop', audit_log_path=...)` | `MCPAdapter('external_1', audit_log_path=..., mk_db_path=temp_workspace['governance_db'])` | external_1 |
| `test_mcp_edit.py` | `test_edit_zone_deny` (Z.296) | `MCPAdapter('claude_desktop', audit_log_path=...)` | `MCPAdapter('external_1', audit_log_path=..., mk_db_path=temp_workspace['governance_db'])` | external_1 |
| `test_root_enforcement.py` | 5 Hits in `test_check_access_*` | `service.check_access("admin", ...)` / `"test_client"` | `service.check_access("internal_0", ...)` / `"internal_2"` | internal_0, internal_2 |
| `test_workspace_management.py` | `test_workspace_root_change_flow` (Z.151) | `create_session("test_client", ...)` + `check_session("test_client", ...)` | `create_session("internal_2", ...)` + `check_session("internal_2", ...)` | internal_2 |
| `test_workspace_management.py` | `test_component_roots_updated_after_workspace_change` (Z.260, 268) | `service.check_access("test_client", ...)` 2× | `service.check_access("internal_2", ...)` 2× | internal_2 |
| `test_governance_bundle.py` | `WORKER_POLICY` dict (Z.95) + 2 Tests | dict-Key `"spark_llm":` + `evaluate_permissions(WORKER_POLICY, "spark_llm")` | dict-Key `"internal_2":` + `evaluate_permissions(WORKER_POLICY, "internal_2")` | internal_2 |

#### test_http_adapter.py — Koppel-Block (Q1=A)

Bodies + Headers + service.yaml-Strings (`ip_client_binding`, `ops.visible_client_ids`, `ops.approve_client_ids`) müssen zusammen umgestellt werden, weil IP-Validierung sonst bricht.

| Klasse | Sites | Mapping |
|---|---|---|
| `TestHTTPAdapter` (setup_method + alle Tests) | Bodies `client_id`-Felder + Headers `X-Access-Client-Id` + `ip_client_binding` | `spark_llm` → `internal_2`, `gepetto_ui` → `internal_0` |
| `TestOpsEndpointsStubs.config_with_ops_enabled` (fixture) | `ip_client_binding` + `ops.visible_client_ids` + `ops.approve_client_ids` in YAML-String | `gepetto_ui` → `internal_0`, `claude_desktop` → `external_1`, `hidden_client` → `external_2` |
| `TestOpsReadEndpoints.app_with_pending` (fixture) | dito + Bodies in 2 pending-Requests | dito |
| `TestOpsActionEndpoints` (Modul-Level `app_with_pending` fixture) | dito + Bodies + `app.state.config['http']['ip_client_binding']['testclient'].append('hidden_client')` Mutationen + `ops.visible_client_ids.append('gepetto_ui')` | dito; `claude_desktop` hier `internal_2` (T3.2-Variante: local_remote-Kontext) |
| `test_wrong_client_id_for_ip_returns_403` (Z.275) | `"unknown_client"` | bleibt `"unknown_client"` (testet Reject-Pfad) |

**Spezialfall T3.2:** Im Modul-Level `app_with_pending` (Z.~1280) ist `claude_desktop` als `internal_2`/`local_remote` aktiviert (Tracker-Mapping `claude_desktop`* → `internal_2`). Der Body soll `"internal_2"` schicken, **nicht** `"external_1"`. Begründung: Test prüft Pending-Approval-Pfad für `local_remote`, nicht external Desktop-Semantik.

#### Backend-Sites (Q3=C — parallel zu Tests in einem Commit)

| # | Datei | Vorher | Nachher | Mapping |
|---|---|---|---|---|
| 1 | `EC/workerbee/worker_loop.py:79` | `ACCESS_CLIENT_ID = "spark_llm"` | `ACCESS_CLIENT_ID = "internal_2"` | spark_llm → internal_2 |
| 2 | `MK/policies/worker_policy.yaml:50` | `tool_permissions:\n  spark_llm:` | `tool_permissions:\n  internal_2:` | spark_llm → internal_2 |
| 3-N | TBD beim Edit (~11 weitere Sites laut A-7) | Lese inline während Edit | — | — |

**TBD-Sites werden beim Edit gelesen:** `Epoptis/assessment/` (assessment runner ggf. mit `client_id`-Default), MCP-Adapter `EC/file_service/adapters/mcp_adapter.py` (möglicherweise `claude_desktop`-Default für ENV-Lookup), M² Defaults in `M2/service.py` oder `M2/policy/worker_policy.py`. Ich scanne diese inline beim Schreiben des Edits — sie sind alle Konstanten-Substitutionen ohne semantische Wahl.

#### TestMCPWriteAutoApprove — Umbau-Detail (Q2=A)

ID-Sub und API-Umbau in einem Edit pro Test. Konkret pro Test:

Vorher:
```python
mcp_adapter.access_service.update_client_settings("claude_desktop", write_auto_approve=True)
```

Nachher:
```python
GovernanceTooling(temp_workspace['governance_db']).set_approval(
    "external_1", write=True, actor="test"
)
```

**Import nötig:** `from Gepetto.MK.governance.tooling import GovernanceTooling` am Datei-Header (existiert in `test_http_adapter.py` bereits, in `test_mcp_governance.py` neu).

#### Drift-Vorhersage post-C-4a (konservativ)

| Metrik | Vor C-4a | Erwartet nach C-4a |
|---|---|---|
| Passed | 1438 | **+15** = 1453 (9 ursprüngliche C-4a-Failures + 6 TestMCPWriteAutoApprove) |
| Failed | 58 | **~43** |
| Errors | 16 | **16** (alle Setup-Errors sind C-4d) |

Konservativer Korridor: 1448–1455 passed / 41–48 failed / 16 errors. Falls außerhalb: unerwarteter Effekt prüfen (C-3 Lektion 15).

#### Watch-Items für den Edit

| Item | Strategie |
|---|---|
| **MCP-Adapter ENV-Default** | Beim Edit prüfen: `MCPAdapter.__init__` oder `mcp_adapter.py`-Modul hat möglicherweise `claude_desktop`-Default für `ACCESS_CLIENT_ID`-ENV. Falls vorhanden: nach `external_1` migrieren. |
| **Assessment Runner** | `Epoptis/assessment/runner.py` (oder `config.py`) — vermutlich nutzt der Assessment-Runner einen client_id-Default für S1-Aufrufe. Beim Edit prüfen + ggf. nach `internal_2` (= Spark-Slot) migrieren. |
| **conftest.py-Comments** | Comments Z.93–96, Z.118–121, Z.131–135 verweisen auf `claude_desktop` als Legacy-ID. Comments aktualisieren auf Slot-IDs (sonst sind sie irreführend für künftige Reader). |
| **TOC-Drift in geänderten Test-Dateien** | Lektion 20 aus C-4b: bei größeren Edits Datei-Header-TOC mitpflegen. C-4a ändert keine Klassen-Struktur, daher TOC-Drift unwahrscheinlich — trotzdem prüfen. |
| **`unknown_client`-Test** | `test_http_adapter.py::test_wrong_client_id_for_ip_returns_403` (Z.275) nutzt `"unknown_client"` zum Test des Reject-Pfads. **Nicht** umstellen — bleibt `"unknown_client"` (testet semantisch "unbekannt"). |
| **Mock-`Mock(client_id=...)`** | `test_mcp_governance.py::TestMCPPolling` hat 2 Mocks mit `client_id="claude_desktop"`. Sie sind reine String-Konstanten in `AccessDecision`-Returns — Substitution ist sicher mechanisch. |

#### Edit-Reihenfolge (in einem Commit)

1. **Test-Files** zuerst (Bodies/Headers/Konstruktor/Asserts):
   - `test_mcp_governance.py` (8 Hits, davon 5 in TestMCPWriteAutoApprove mit API-Umbau)
   - `test_mcp_writes.py` (1 Hit)
   - `test_mcp_delete.py` (1 Hit)
   - `test_mcp_edit.py` (1 Hit)
   - `test_root_enforcement.py` (5 Hits)
   - `test_workspace_management.py` (3 Hits)
   - `test_governance_bundle.py` (3 Hits)
   - `test_http_adapter.py` (Koppel-Block — größter Edit)
2. **Backend-Code:**
   - `worker_loop.py:79` (1 Konstante)
   - `worker_policy.yaml:50` (1 dict-key)
   - **TBD-Sites scannen + edit:** `Epoptis/assessment/`, `mcp_adapter.py`, M² Defaults
3. **conftest.py-Comments aktualisieren** (kosmetisch)

#### Commit-Plan

```
test(BL-046 C-4a): replace legacy client IDs with slot IDs

Mechanical substitution per canonical mapping (Tracker §Canonical Legacy-ID → Slot-Mapping).

- claude_desktop → external_1 (Desktop-Client semantics)
- spark_llm     → internal_2
- gepetto_ui    → internal_0
- local_client  → internal_2
- hidden_client → external_2
- admin         → internal_0
- test_client   → internal_2
- claude_desktop → internal_2 (T3.2 only: local_remote pending-context)

DR-7 follow-through: TestMCPWriteAutoApprove combines ID-sub +
update_client_settings → GovernanceTooling.set_approval API rewrite
in one edit per test method.

Backend sites: ACCESS_CLIENT_ID in worker_loop.py, tool_permissions
key in worker_policy.yaml, plus ~11 inline-discovered sites in
Epoptis/assessment + mcp_adapter ENV defaults + M² constants.
```

#### Was nach C-4a noch offen bleibt

- C-4d (~38 + 16 errors + 6 TestReadAutoApproveBypass) — `test_client_settings.py` Fixture-Refactor mit Slot-Universum-Strategie + `test_granular_actions.py` + diverse `test_http_adapter.py`-Klassen, sofern noch nicht im Koppel-Block-Edit erfasst
- D-1/D-2/E-1/E-2/E-3 Phase-D + E

---

### Nächster konkreter Schritt — C-4d IST-Scan + Code-Edit

C-4a ist abgeschlossen. C-4d ist der letzte Sub-Scope. Der nächste Chat:

1. Test-Baseline-Verifikation (1466 / 42 / 4)
2. IST-Scan: pro verbleibender Failure die Klasse + Slot-Universum-Anforderung dokumentieren. Hauptkluster:
   - `test_client_settings::TestCheckAccessStep4`, `TestZoneDenyOverridesAuto`, `TestDualPathWriteEndpoints` (~30+ Failures): Test-lokale Fixture-Slot-Aktivierung
   - `test_client_settings::TestReadAutoApproveBypass` (~6 Failures, aus DR-7): Fixture mit 3 `local_remote`-Clients gleichzeitig — hier trifft der Slot-Universum-Konflikt direkt
   - `M2/policy/tests/test_granular_actions.py` (~3 Failures): Slot-IDs in Test-Setup
   - `M2/boundary` Restbestände (~1–2 Failures): bereits durch C-4a-Koppel-Block fast leer
   - `TestOpsReadEndpoints::test_ops_pending_*` (4 Errors): visibility-Logik mit `internal_2`-Slot-Mismatch
3. Slot-Universum-Strategie pro Test-Klasse wählen (siehe "Watch-Items für C-4d" — Default (a) Test-Redesign, Fallback (c) Test-Zusammenführung)
4. Bei nicht-trivialer Strategie: Cross-Review (DR-6 sagt "vielleicht")
5. Code-Edit in Etappen, ein Commit am Ende für C-4d
6. Nach C-4d: D-1 (test cleanup + grep-gate) und D-2 (full-stack smoke gate)

### Watch-Items für C-4d (jetzt aktiv)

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

## Failure-Klassifikation (Stand post-C-4d)

| Kategorie | Count | Symptom | Auflösung |
|---|---|---|---|
| **C-4a** (Legacy-IDs in Bodies/Headers, plus `TestMCPWriteAutoApprove` via DR-7, plus 7 Backend-Sites) | **0** ✅ | (war 9 + Backend + ~6 vor `abedf13`) | **Resolved** in `abedf13` |
| **C-4b** (abgeschaffte AccessService-APIs in den 4 gestrichenen Klassen) | **0** ✅ | (war 13 vor `3d7c513`) | **Resolved** in Commit `3d7c513` |
| **C-4c** (obsolete `client_settings`-Tabelle) | **0** ✅ | (war 4: `no such table: client_settings`) | **Resolved** in Commit `0670e2b` |
| **C-4d** (test-lokale Legacy-IDs + Q3-B-Folge + `TestReadAutoApproveBypass` via DR-7 + Setup-Errors + C-4a-Tail in `test_execution_router`) | **0** ✅ | (war 42 failed + 4 errors vor C-4d-Commit) | **Resolved** in Commit `<c4d-commit>` |
| **D** (unbekannt) | **0** | — | — |
| **Gesamt** | **0** | (alle Phase C komplett grün) | |

**C-4d-Drift-Verifikation:** Vor C-4d 1466 / 42 / 4; nach C-4d 1512 / 0 / 0. Reduktion: +46 passed / -42 failed / -4 errors. **Drift-Vorhersage exakt getroffen** (Punkt-Treffer). Aufschlüsselung der 46 Fixes:
- 32 in `test_client_settings.py` (4 Klassen Fixture-Umbau + Body-Sub)
- 3 in `test_granular_actions.py` (Fixture-Umbau + Body-Sub)
- 4 Setup-Errors in `TestOpsReadEndpoints.app_with_pending` (zweite Pending-Source von `internal_0`/admin auf `internal_2`/local_remote geändert + zone-policy `external` zur Fixture)
- 6 in `TestOpsActionEndpoints` (Authz-Asserts auf C-3-Format umgestellt + Self-Actor-Tests auf `internal_2` mit `governance_authorized=True`)
- 1 C-4a-Tail in `test_execution_router::WORKER_POLICY` (DR-9: spark_llm → internal_2)

**Gate-Check:** Phase C komplett grün. Bereit für D-1 Start.

---

## Decisions Recorded

### DR-1 — C-2/C-4 getrennt halten (bestätigt post-C-2)

Separate Commits eingehalten. Pragmatik-Klausel wurde nicht genutzt — C-2 blieb streng auf Fixture-Infrastruktur beschränkt, alle Legacy-ID-Rewrites bleiben C-4.

### DR-2 — `require_confirmation` in C-2 nicht neu verdrahten (bestätigt)

C-2 bewahrt pre-C-1-Verhalten bit-für-bit. Follow-up als BL-048 im Backlog.

### DR-3 — C-4 Scope-Erweiterung (NEU, post-C-2)

C-4 adressiert nicht nur Legacy-IDs (ursprünglicher Scope), sondern **vier Sub-Scopes**: a) Legacy-IDs in Request-Bodies, b) Abgeschaffte AccessService-APIs, c) Obsolete `client_settings`-Tabelle, d) Test-lokale Legacy-IDs. Alle vier betreffen dieselben ~90 Tests, daher ein gemeinsamer AP.

### DR-4 — Q3-B `/ops/*` Authorization via `governance_authorized` (C-3 Design-Lock)

**Entscheidung (ursprünglich):** Alle 4 Ops-Router-Familien mit 18 Call-Sites werden durch `extract_and_validate_ops_client` gemäß `MKStore.governance_authorized` authorisiert: `/ops/clients/*` (EC), `/ops/pending/*` inkl. approve/reject (M2/flow), `/ops/workspace/*` (M2/boundary), `/ops/sessions/*` (M2/identity). `approve_client_ids` in `service.yaml` wird Dead Config und ist E-1/Slice-2-Kandidat für Entfernung.

**Korrektur post-D-2 (2026-04-26):** Diese Aussage war nur für `/ops/clients` (S1) zutreffend. Beim D-2-Live-Test kam heraus, dass `approve_client_ids` und `visible_client_ids` in M² weiterhin aktiv konsumiert werden:

| Endpoint | Layer-3-Gate via `governance_authorized` | Zusätzliche Legacy-Authz |
|---|---|---|
| `/ops/clients` GET/PUT (S1) | ✅ | keine (Dead Config) |
| `/ops/pending` GET (M²/flow) | ✅ | `visible_client_ids`-Filter (Z.89, 97) |
| `/ops/pending/{id}` GET (M²/flow) | ✅ | `check_ops_visibility` (404 no-leak) |
| `/ops/pending/{id}/approve` (M²/flow) | ✅ | `check_ops_visibility` Layer 4 |
| `/ops/pending/{id}/reject` (M²/flow) | ✅ | `check_ops_visibility` Layer 4 |
| `/ops/workspace/set` (M²/boundary) | ✅ | `approve_client_ids`-Check Layer 5 |
| `/ops/sessions/revoke` (M²/identity) | ✅ | `approve_client_ids`-Check Layer 5 |
| `/ops/sessions/requests/approve` (M²/identity) | ✅ | `approve_client_ids`-Check Layer 5 |
| `/ops/sessions/requests/deny` (M²/identity) | ✅ | `approve_client_ids`-Check Layer 5 |

**Realitäts-Status:** `governance_authorized` ist Eintritts-Gate. M²-Endpoints haben **zusätzlich** fine-grained Authz/Privacy-Layer aus YAML-Config. Beide Schichten wirken; D-2 hat verifiziert, dass die Kombination funktional korrekt ist (Case 4 Approve läuft durch beide Schichten und liefert 200).

**Konsequenz:** "Dead Config"-Aussage war prämature. Vollständige Migration zu `governance_authorized` als alleinige Authz-Achse ist substanzieller Refactor (~10 Code-Sites, mehrere Test-Bereiche, Privacy-Filter-Re-Definition) und gehört nicht mehr in Slice 1. Siehe DR-11 und BL-049.

**Kritische Invarianten (bestätigt durch D-2):**
- Actor≠Actor bleibt separat erhalten (eigener Helper `check_actor_non_identity`)
- Fail-closed: unknown/unoccupied/unauthorized → 403, DB-Fehler → 500 (siehe DR-5)
- Test-Matrix deckt alle 4 Endpoints ab (authorized + unauthorized)

**Was nicht mehr stimmt aus dem ursprünglichen DR-4:**

```yaml
# service.yaml - vorherige Aussage:
http:
  ops:
    approve_client_ids: [...]  # DEPRECATED seit BL-046 C-3.
```

Ist falsch. Korrekte Aussage:

```yaml
http:
  ops:
    approve_client_ids: [...]  # Legacy authz layer for /ops/workspace +
                                # /ops/sessions destructive ops. Active.
                                # Scheduled for removal in BL-049.
    visible_client_ids: [...]   # Legacy privacy filter for /ops/pending
                                # list + approve/reject visibility check.
                                # Active. Scheduled for removal in BL-049.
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

### DR-10 — BL-048 Confirmation Flow Normalization als Slice-2-Carry-out (post-D-1)

**Entscheidung:** Die DR-2-Frage „`require_confirmation` aus PolicyEngine durchreichen?“ wird in Slice 1 nicht beantwortet. BL-048 (Confirmation Flow Normalization) bleibt Slice-2-Carry-out. Status quo akzeptiert.

**Rationale:** Aktuelles `check_access` ist bit-kompatibel zu pre-C-1: `client.write_auto_approve`/`read_auto_approve` entscheiden binär zwischen `allow` und `pending_confirmation`/`session_required`. PolicyEngine returnt zwar 3-way (`allow`/`deny`/`require_confirmation`), aber `policy_decision` wird in Schritt 4 nicht direkt konsumiert. Das ist bewusste Sicht-B-Semantik („Client hat letztes Wort über Auto-Approval“) und funktioniert.

**Aufwand-Schätzung volles BL-048:** 2–4 Stunden + Risiko Test-Suite-Drift bei Read-Path-Änderung. Das ist zu groß für D-1-Hygienezustand und braucht eigene Cross-Review. **Aufwand Quick-Fix nur Write-Pfad:** ~30 Min, aber ändert zone=allow + write_auto_approve=False Edge-Case (vorher pending, danach allow) — unnötige Verhaltensänderung in Slice 1.

**Konsequenz:** DR-2 bleibt offen, BL-048 ist BacklogMaster-Eintrag mit Slice-2-Trigger. Dokumentations-Hint im PolicyEngine-Comment („C-2/C-3 debt“) bleibt korrekt — nur das Trigger-Slice verschiebt sich von Slice 1 nach Slice 2.

**Lesson für Slice 2:** BL-048 benötigt explizite Sicht-A-vs-Sicht-B-Entscheidung **vor** Code. Beide Sichten sind defensible; der aktuelle Code setzt Sicht B durch. Falls Slice 2 Sicht A wählt, muss `check_access` Schritt 4 `policy_decision == "allow"` direkt konsumieren statt erst `write_auto_approve` zu fragen.

### DR-9 — C-4a-Tail in C-4d-Commit (post-C-4d, statt eigener Hotfix)

**Entscheidung:** Ein übersehener C-4a-Site (`Gepetto/M2/tests/test_execution_router.py::WORKER_POLICY` test-lokales dict mit Schlüssel `"spark_llm"`) wurde beim klassen-genauen Failure-Zählen für C-4d entdeckt und im **selben C-4d-Commit** mitgenommen, statt als separater Hotfix-Commit "C-4a Phase II" geführt zu werden.

**Rationale:** (a) der Edit-Pattern ist identisch mit C-4a (Slot-ID-Substitution, mechanisch), (b) das Tail wirkte nicht in der Failure-Klassifikation während C-4a, weil der gefilterte Test-Run in C-4d-Vorbereitung den Test in `Gepetto/M2/tests/` erst aufgrund der full-suite-Zählung sichtbar machte, (c) ein eigener Hotfix-Commit für 1 Test mit 1 Schlüssel-Sub wäre unverhältnismäßige Bisect-Granularität.

**Konsequenz:** Commit-Message von C-4d nennt das Tail explizit. Tracker DR-8 bleibt unberührt (die 7 dort gezählten Backend-Sites waren Production-Code, dieser hier ist Test-Code-Lokal-Dict). Commit-Granularität bleibt "ein Commit pro Sub-Scope" mit der Präzisierung: kleine Tail-Hits aus Memo-Schätz-Drift dürfen im nächsten thematisch passenden Commit landen, sofern in der Commit-Message benannt.

**Lesson für D-1:** Beim grep-Gate ist sichergestellt, dass solche Tails sichtbar werden, weil grep alle Code-Sites (auch Test-lokale Dicts) findet — nicht nur Production-Defaults wie der C-4a-IST-Scan.

### DR-8 — C-4a Backend-Site-Count: 7 statt ~13 (post-C-4a IST-Scan)
**Entscheidung:** Beim C-4a-IST-Scan wurden nur 7 reale Backend-Sites gefunden (statt der A-7-Memo-Schätzung "~13"):
1. `EC/workerbee/worker_loop.py:79` `ACCESS_CLIENT_ID`
2. `MK/policies/worker_policy.yaml:50` `tool_permissions`-Schlüssel
3. `Epoptis/assessment/config.py` `ACCESS_CLIENT_ID`
4. `EC/file_service/adapters/mcp_adapter.py` FATAL-Hilfetext (3 print-Statements als ein Edit)
5. `M2/policy/worker_policy.py` `evaluate_permissions(client_id=...)` Default + Modul-Docstring
6. `M2/policy/governance_bundle.py` `assemble_governance_bundle(client_id=...)` Default
7. `M2/identity/http_endpoints_ops_sessions.py` Body-Beispiele in 3 Docstrings (als ein Edit)

**Rationale:** EC/file_service Production-Code (`access_service.py`, `http_*.py`) war bereits post-C-2/C-3 vollständig slot-aware — keine weiteren Edits nötig. M² hat nur in den zwei genannten Files Legacy-Defaults; alle anderen M²-Files (admin.py, audit_logger.py, confirmation_hub.py, session_manager.py, http_endpoints_ops_*) lesen `client_id` aus Headers/Parameters ohne Defaults.

**Konsequenz:** Lektion 19 bestätigt (Memo-Schätzungen sind unzuverlässig). Beim C-4a-Scan wurden Production-Files nach `*.py` durchsucht plus drei wahrscheinliche Verdachtskandidaten gelesen — `gepetto-access`-Content-Search war im Branch-DOWN-Mode nicht verfügbar (403-Forbidden), daher Lese-basierter Scan.

**Folge für D-1:** Der `grep -r`-Gate in D-1 muss alle 7 kanonischen Legacy-IDs (`claude_desktop`, `local_client`, `gepetto_ui`, `spark_llm`, `admin`, `test_client`, `hidden_client`) gegen `Gepetto/` und `workspace/` prüfen — mit dokumentiertem Ausnahme-Whitelist (Tracker-Einträge, Concept-Mappings, Memo-Verweise sind keine Code-Sites).

### DR-11 — BL-049 (Ops-Authz-Refactor) als Slice-2-Carry-out (post-D-2)

**Entscheidung:** Die vollständige Entfernung von `approve_client_ids` und `visible_client_ids` aus dem Code wird **nicht** in Slice 1 durchgezogen. Stattdessen separater AP **BL-049 — Normalize /ops/* authorization to MK governance** in Slice 2.

**Rationale:**
1. Slice 1 ist nahe Schluss (E-1 Point of No Return + E-2 Docs + E-3 Merge)
2. Volle Migration ist substanziell: ~10 Code-Sites + mehrere Test-Bereiche + Privacy-Filter-Re-Definition + Drift-Vorhersage + Cross-Review
3. Tests `test_http_adapter.py` (4 Fixtures + 3 Verhaltens-Asserts) und `test_ops_authz.py` (4 dedizierte Tests für `approve_client_ids`-Authz) müssten umgeschrieben werden
4. 1512 grüne Tests sind ein wertvolles Asset; ein "kurzer Cleanup" wäre hier ein Risiko ohne Slice-1-Gewinn
5. Single-User-Realität macht `visible_client_ids` zur Phantom-Komplexität, aber das Re-Design ("was sollen pending-Visibility-Regeln in single-user sein?") ist eine eigene Design-Frage für BL-049

**Aufwand-Schätzung BL-049 (für Slice-2-Planung):**
- Code-Edits: ~5–7 Files (3 M²-Endpoint-Files, http_common.py, 3 Tests)
- Test-Updates: ~10–15 Tests (Streichung Visibility-Tests, Umschreiben Authz-Tests)
- Drift-Korridor: −0 bis −25 Tests (Streichung dominiert; grüne Tests bleiben)
- Cross-Review: ja (Privacy-Filter-Re-Design ist semantisch geladen)
- Aufwand: 2–4 h

**Status quo bis BL-049:**
- Configs (`service.yaml.example`, `.template`): Comments dokumentieren "Legacy active, scheduled for BL-049"
- Live `service.yaml`: bleibt unverändert (gitignored, maschinen-lokal)
- Code: keine Änderung
- D-2 PASS verifiziert, dass das aktuelle Hybrid-System funktional korrekt ist

**Lesson:** "Dead Config"-Claims müssen durch grep-Verifikation gegen den Code geprüft werden, **bevor** sie im Tracker als Status festgehalten werden. Der C-3-IST-Scan hat das nur für S1 gemacht, nicht für M². Lektion 32.

### Backlog Carry-Out — BL-048 Confirmation Flow Normalization (unverändert)

**Trigger:** Nach BL-046 Slice 1 Close-Out (E-3 Merge).
**Scope:** `require_confirmation` aus PolicyEngine explizit auf `AccessDecision(status="pending_confirmation", ...)` mappen. Read-Path + Write-Path separat. Confirmation-Hub-Integration prüfen.
**Nicht in Scope:** S1-Endpoint-Retirement (Slice 4), Confirmation-Workflow-Redesign.

### Backlog Carry-Out — BL-049 Normalize /ops/* authorization to MK governance (NEU)

**Trigger:** Nach BL-046 Slice 1 Close-Out (E-3 Merge), als eigenes WP in Slice 2 oder dedizierter AP.
**Scope:**
- `approve_client_ids` Konsumenten in M² entfernen (4 Sites: workspace/set, sessions/revoke, sessions/requests/{approve,deny})
- `visible_client_ids` Konsumenten in M² entfernen (4 Sites: pending list + 3 visibility checks)
- `check_ops_visibility`-Helper aus `http_common.py` entfernen oder neu definieren (single-user pending-visibility = identity = no filter)
- Configs: beide Felder aus `service.yaml.example` + `.template` entfernen
- Tests: `test_ops_authz.py` (4 approve_client_ids-Tests umschreiben auf governance_authorized), `test_http_adapter.py` (4 Fixture-Strings entfernen, 3 Verhaltens-Asserts umschreiben)
- Actor≠Actor (`check_actor_non_identity`) bleibt unberührt (orthogonal)
**Ziel-Modell:** `governance_authorized=True` ⇒ darf alle /ops/*-Aktionen (modulo Actor≠Actor)
**Nicht in Scope:** UI-Migration (C-5), MCP-Authz, Multi-User-Design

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
| **C-4d Slot-Universum-Konflikt** (resolved post-C-4d) | Lektion 25 dokumentiert: `internal_3` ist freier Platzhalter, kein reserviertes Slot. Watch-Item war auf einer Phantom-Annahme aufgebaut. Phase D-1+ irrelevant. |

---

## Rollback-Grenzen

| Zustand | Rollback |
|---|---|
| Phase A, B-1a, B-1b, B-1c, C-1, C-2, **C-3, C-4** | `git checkout master` — trivial. DB bleibt auf Disk, ungenutzt. |
| Phase D in Bearbeitung | `git checkout master` — YAML + `client_settings` noch authoritative auf master. |
| D-2 FAIL | Debug on branch oder `git checkout master` |
| E-1 executed | Code-Rollback via `git checkout master` möglich. DB-Rollback braucht Backup aus E-1 Phase 2 (`access.db.pre-E1.*.bak` + `governance.db.pre-E1.*.bak` in `Z_Archiv/`). **Ohne Backup:** DB-State `client_settings`-Tabelle weg, aber `governance.db` mit MKStore-Daten bleibt unberührt; `clients.yaml`-Restore via Git-History; Re-Bootstrap der `client_settings`-Tabelle nicht nötig (Tabelle ist ungenutzt). | Praktisch reversibel solange Backup existiert. |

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

### Aus E-1 (NEU)

34. **Tracker-Aussagen über DB-Strukturen müssen mit Pre-flight verifiziert werden.** Initialer E-1-Plan im Tracker referenzierte `Gepetto/EC/file_service/data/governance.db` als DROP-Ziel für `client_settings`. Pre-flight (2026-04-26) zeigte: dieser Pfad existiert nicht; die Tabelle lebt in `access.db`, und die governance.db ist in `MK/governance/data/`. Tracker wurde post-Pre-flight korrigiert. **Lesson:** Bei destruktiven AP-Plänen mit DB-Operations gehört eine Pre-flight-Inspektion der DB-Struktur (Tabellen-Listing, Row-Counts) **vor** den Plan, nicht erst zur Ausführung. Das Pattern ist analog zu "Dead Config"-Claims (Lektion 33): Annahmen über Code-/DB-Status müssen mit dem tatsächlichen Stand abgeglichen werden.

35. **Test-Suite-Stabilität nach destruktiver DB-Operation ist Bit-genaue Validierung der Refactor-Vollständigkeit.** Post-DROP `client_settings` blieb 1512/0/0 unverändert. Das ist mehr als "Tests sind grün" — es ist eine bit-genaue Bestätigung, dass C-2/C-3/C-4 wirklich alle Tabellen-Reads/Writes entfernt haben. Wenn auch nur ein Test versteckt aus `client_settings` gelesen hätte, hätte er gefailt. **Lesson:** Destruktive Aktionen sind selbst Test-Fälle. Die Stille der Test-Suite ist ein positives Signal, das wertvoller ist als jeder explizite Refactor-Coverage-Test.

36. **Live-Smoke-Re-Run nach destruktiver Aktion ist nicht optional, sondern Pflicht-Komplement zur Test-Suite.** Test-Suite läuft mit Test-Fixtures und Test-DBs; sie deckt nicht alle lazy-loaded Code-Pfade des Live-Systems ab. Beispiel: Wenn ein Module-Level-Import aus `clients.yaml` gäbe (was es post-C-2 nicht mehr gibt), würde die Test-Suite es nicht sehen, aber der Live-Smoke beim Bring-up. **Lesson:** Smoke-Re-Run nach DROP/RM ist die einzige Verifikation, dass Initialisierungs-Pfade nicht stößen. Für künftige destruktive APs (Slice 2 BL-049 z.B.) als Pflicht-Schritt eintragen, nicht als Optional.

---

### Aus D-2 (NEU)

30. **PowerShell-JSON-Quoting-Quirk bei Curl-Smoke-Tests.** Inline-Backslash-Escapes für JSON-Strings (`-d '{\"path\":...}'`) werden von PowerShell verfälscht und führen zu 422-JSON-Decode-Errors auf Server-Seite. Workaround: Body in eine `$body`-Variable als single-quoted String, dann mit `--data-raw $body` schicken. Beispiel:
   ```powershell
   $body = '{"path": "workspace/master.md", "lines": 5}'
   curl.exe -X POST http://127.0.0.1:8100/access_read_preview --data-raw $body
   ```
   Pattern für alle künftigen Curl-basierten Smoke-Tests in Windows-PowerShell-Umgebungen. Linux/macOS-Curl hat das Problem nicht.

31. **Erwarteter Drift unterscheidet sich von Fehler.** Während D-2-Smoke produzierte das UI ~12 ungültige `/ops/*`-Calls/Minute mit 403-Forbidden, weil `config.js:8` noch `clientId="gepetto_ui"` schickt (C-5-Carry-out, vom A-7-Addendum vorhergesehen). Das ist **kein** D-2-Bug, sondern erwarteter Frontend-Drift. **Lesson:** Bei Smoke-Gates pre-flight die Liste der **erwarteten Drifts** dokumentieren — sonst wird jeder erwartete 403 zum Diskussions-Anlass und verlangsamt das Verdikt. Pre-D-2 hätte der Tracker ausweisen sollen: "UI 403 erwartet, weil C-5 nicht ausgeführt".

32. **`service.yaml` ist `.gitignore`d — Templates sind Git-Wahrheit.** Bei D-1 wurde die live `service.yaml` als Code-Site editiert und in der Commit-Message benannt, aber nie staged/committed (weil seit `5211922` gitignored). Live wirkt der Edit (D-2 hat es verifiziert), aber bei Branch-Wechsel oder Maschinen-Wechsel ist der Edit nicht reproduzierbar. **Lesson:** Bei künftigen "alle aktiven Code-Pfade slot-aware"-Gates explizit auch `service.yaml.example` und `service.yaml.template` gegen die Slot-IDs prüfen — sonst zieht die nächste Maschine eine pre-D-1-Variante. Beim D-2-Doku-Update als Folge-Commit `<templates-commit>` adressiert.

33. **"Dead Config"-Claims brauchen grep-Verifikation gegen den Code, nicht nur Memory-Annahme.** DR-4 (ursprünglich) hat behauptet, `approve_client_ids` sei Dead Config systemweit. Tatsächlich war es nur Dead in S1 — in M² (3 Endpoint-Familien) noch aktiv. Erst beim D-2-Live-Cross-Read der M²-Endpoints wurde das sichtbar. **Lesson:** Bei Behauptungen über Code-Status ("X wird nicht mehr gelesen", "Y ist tot") immer ein grep gegen den Code laufen lassen, bevor das im Tracker landet. Für BL-049: vollständige Dead-Config-Verifikation per `Select-String` als Pre-Edit-Schritt.

---

### Aus C-4d (NEU)

24. **Edit-First-Pattern für mechanische Sub-Scopes.** Bei C-4d wurde das für C-4a/b etablierte Pre-IST-Scan-Memo übersprungen — Mirko hat explizit gefragt "warum reparierst du nicht gleich, wenn du sowieso die Dateien liest, anstatt nur alles aufzuschreiben". Resultat: signifikant weniger Token-Verbrauch für Doku-Schritte vor dem Edit, schnellere Cluster-zu-Cluster-Iteration, und das Memo-Pattern (Outcome-Block, Lektion 18) lebt nur noch im Tracker-Update am Ende des Commits weiter. **Lesson:** Für Sub-Scopes, deren Edits mechanisch sind (Slot-ID-Sub, Fixture-Umbau, Assert-Update auf bekanntes Format), ist Pre-IST-Scan-Memo unnötiger Overhead. Fokus auf: genügend lesen, um den Code zu verstehen — dann editen, dann pro Cluster Test-Run, am Ende Tracker-Outcome. Bei Sub-Scopes mit semantischer Frage (z.B. C-1 PolicyEngine 3-way return, C-3 Q3-B Authz-Layering) bleibt der Pre-IST-Scan-Memo + Cross-Review der richtige Pattern. Trigger zum Pattern-Wechsel: "ist der Edit pro Cluster mechanisch, oder gibt es semantische Entscheidungen?".

25. **Phantom-Risiko durch unklare Slot-Annahmen.** Das C-4d-Watch-Item "Slot-Universum-Konflikt" basierte auf der Annahme, `internal_3` sei reserviert wie `internal_1`. Tatsächlich ist `internal_3` ein freier Platzhalter (Mirko-Antwort Q1). Folge: das vermeintlich blockierende Risiko verschwand komplett, sobald die Annahme verifiziert war. **Lesson:** Bei Watch-Items, die auf einer ungeprüften Annahme basieren, vor dem Edit-Beginn die Annahme verifizieren — nicht den Edit aufgrund eines Phantom-Risikos umgestalten. Für D-1: alle Whitelist-Annahmen ("Tracker-Einträge sind keine Code-Sites") explizit gegen die Tatsächlichkeit prüfen.

26. **Test-Logik-Defekte sind keine Slot-Mapping-Probleme.** Die 4 Setup-Errors in `TestOpsReadEndpoints` und 6 Failures in `TestOpsActionEndpoints` waren **inhaltliche Test-Defekte**, nicht reine Slot-ID-Substitution: (i) `internal_0/admin` erzeugt 200 statt 202 wegen zone-policy `admin: write: allow`, (ii) Asserts checkten C-3-vor-Format (`error="Forbidden"`, `"not authorized to approve"`), das C-3 entfernt hat, (iii) `external` policy_role fehlte komplett in der Modul-Level Fixture-zone-policy. **Lesson:** Bei Authz/Policy-Refactors entstehen Test-Defekte unterschiedlicher Art. Stacktrace pro Failure-Cluster lesen, nicht alle als "Slot-Mapping" pauschalisieren — das spart einen Edit-Roundtrip.

### Aus C-4a

21. **Koppel-Block-Edits können angrenzende Sub-Scope-Arbeit miterledigen, wenn die Grenze unscharf und die Edits interdependent sind.** Bei C-4a war im `test_http_adapter`-Koppel-Block (Q1=A) `ip_client_binding` nicht trennbar von Bodies/Headers — wenn nur Bodies migriert worden wären ohne `ip_client_binding`-Konsistenz, wären die Tests in einem Halb-zustand zerbrochen. Der Koppel-Block-Edit hat den C-4d-Anteil dieser Klassen (`TestOpsReadEndpoints` + `TestOpsActionEndpoints` Setup-Fixture-Konfiguration) präemptiv saniert, was sich in der positiven Drift (+11 passed / -12 errors) zeigte. **Lesson:** Bei künftigen Sub-Scope-Schnitten prüfen, ob Edits interdependent sind. Falls ja: Koppel-Block-Strategie als Default verwenden statt strikt zu trennen — das spart einen Commit-Zyklus und vermeidet Halb-Zustände im Working-Tree. Wichtig: Drift-Vorhersage muss den Koppel-Block-Effekt als Surplus-Korridor explizit erwähnen ("erwartet 1448–1455 passed primär aus C-4a-Anteil; Surplus von 0–12 passed möglich aus C-4d-Koppel-Effekt").

22. **Lese-basierter Scan ist akzeptabler Fallback wenn Content-Grep-Tools im Branch-DOWN-Mode nicht verfügbar sind.** `gepetto-access` lieferte 403-Forbidden im DOWN-Branch (post-C-1). Stattdessen wurde der Scan via `fs-local:read_multiple_files` auf wahrscheinliche Verdachtsfälle (gefundene per `search_files`-Glob) durchgeführt. Für 12 M²-Production-Files in einem Lese-Call funktioniert das gut, für deutlich mehr Dateien wäre es ineffizient. **Lesson:** Bei DOWN-Branch-Scans Glob-basiertes File-Listing + Multi-Read als Fallback. Für größere Codebasen während DOWN-Phase: PowerShell-Native-Grep (`Select-String -Path Gepetto\*.py -Pattern "spark_llm"`) als Alternative — Mirko-ausgeführt, kein Tool-Call nötig.

23. **Backend-Default-Edits sind Code-Pfade, nicht Doku.** `evaluate_permissions(client_id="spark_llm")` und `assemble_governance_bundle(client_id="spark_llm")` wurden als "sicher mechanisch" eingestuft, aber sie sind aufrufbare Defaults — wenn ein Test später `evaluate_permissions(WORKER_POLICY)` ohne expliziten `client_id` aufruft, würde der Default jetzt `internal_2`-Lookup machen statt `spark_llm`. Im aktuellen Test-Stand kein Aufrufer ohne expliziten `client_id`, aber der Test-Run nach den Default-Edits (1466/42/4 stabil) hat das verifiziert. **Lesson:** Backend-Defaults migrieren ist ein eigener semantischer Risikop-Punkt; Test-Run nach jedem Default-Edit bestätigt, dass kein impliziter Aufrufer betroffen ist. Mechanisch heisst nicht risikolos.

### Aus C-4b

17. **Cross-Review-Bedingungen sind aussagekräftiger als Cross-Review-Endorsements.** ChatGPT hat C-4b approved, aber mit einer prüfbaren Bedingung (`test_ops_authz.py` muss GET+PUT-Authz-Coverage haben). Eine Bedingung schlägt eine pauschale "sieht gut aus"-Antwort: sie zwingt zur Verifikation und macht den Review auditable. Lesson: bei Cross-Reviews um Bedingungen bitten, nicht um Approvals.

18. **IST-Scan-Memos sollten Outcome-Blöcke bekommen.** Das C-4b-Memo war ursprünglich nur ein IST-Snapshot mit Empfehlungen. Beim Persistieren in den Workspace wurde ein Outcome-Block angehängt ("was wurde umgesetzt, was war die tatsächliche Drift"). Das macht das Memo für spätere Chats (z.B. C-4a-IST-Scan) nutzbar als Cross-Cutting-Referenz, ohne dass sie raten müssen, ob die Empfehlungen befolgt wurden. Pattern für alle künftigen IST-Scans: am Ende der Execution Outcome-Block einfügen.

19. **Memo-Schätzungen sind weniger zuverlässig als klassen-genaue Zählung.** Das Memo sagte "~17 Failures-Reduktion". Klassen-genaue Zählung (1+3+5+4) ergab 13. Tatsächliche Reduktion: 13 — keine Parametrisierungs-Multiplikatoren in den gestrichenen Klassen. Lesson: bei Streichungen lieber Test-Methoden zählen als Memo-Schätzungen übernehmen. Drift-Korridor von der konservativen Zählung zur Memo-Schätzung als obere Grenze — nicht andersrum.

20. **TOC-Drift bei Code-File-Headers ist eigene Wartungs-Aufgabe.** Nach 4 gestrichenen Klassen war der `Coverage:`-Header in `test_client_settings.py` veraltet (zeigte noch Sektionen #1/#2/#3/#6/#7). Der TOC wurde im selben Edit bereinigt. Pattern: bei Streichungen immer prüfen, ob File-Header-TOC mitgepflegt werden muss.

### Aus C-2 (NEU)

6. **Scope-Definitionen können während der Execution erweitert werden müssen.** Das ursprüngliche C-4-Verständnis war zu eng — die post-C-2-Verifikation deckte drei zusätzliche Sub-Scopes auf. Das ist kein Planungsfehler, sondern normaler Architektur-Discovery-Prozess. Wichtig: scope-changes explizit dokumentieren (DR-3), nicht stillschweigend ausweiten.

7. **Eine saubere Failure-Klassifikation ist selbst ein Commit-Artefakt.** Die 90 Failures in vier Kategorien einzuordnen dauerte ~20 Minuten, macht aber den Commit auditable und die C-4-Arbeit planbar. Ohne diese Klassifikation wäre C-4 ein amorphes "fix the tests"-AP.

8. **Test-Helper im Produktions-Package (nicht Test-Tree) ist der richtige Ort für fixture-fabrics.** `Gepetto/MK/governance/testing.py` statt `Gepetto/MK/governance/tests/_helpers.py`. Rationale: cross-tree-Imports von `_helpers`-Modulen sind keine stabile Foundation. Pattern wird für BL-047 Registry übernommen.

9. **PowerShell `Tee-Object` + pytest-ANSI-Codes: zwei Schritte.** Konsole mit Farben, Datei post-processing mit `-replace "`e\[[0-9;]*m"`. Sonst entweder Datei unlesbar (Raw-ANSI) oder Konsole farblos. Convenience-Wrapper sparen 30 Sekunden pro Testlauf.