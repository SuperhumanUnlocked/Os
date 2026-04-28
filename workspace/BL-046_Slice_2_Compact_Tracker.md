# BL-046 Slice 2 Compact — Tracker

**Concept:** `workspace/BL-046_Slice_2_Compact_Concept.md` v0.3 (authoritative plan)
**Branch:** `feature/bl-046`
**Last update:** 2026-04-28 — **Triangle Review für UI Consumer Boundary, Path α′ + γ als gewählter Pfad.** Triangle Review (ChatGPT, Gemini) auf Phase-4.3-Smoke-Befunden ergab strukturelle Erkenntnis: die drei UI-Drifts A/B/C sind nicht isolierte Bugs, sondern Symptome einer unmigrierten UI-Konsumenten-Schicht. **Operator-Position 2026-04-28 vormittags ("alle sechs Sub-Items in BL-046") wurde durch Triangle-Review-Konsens revidiert:** A/B/C bleiben in BL-046 v1 Closure als minimaler Stabilisierungspatch (Path α′), D/E/F deferred zu **BL-051** (Governance UI Consumer Boundary Rebuild, READY/ARCH/CROSS, Cluster E). Authoritative Spec für BL-051: `workspace/BL-046_Governance_Process_v1.0.md` (v1.0, APPROVED, 830 Zeilen, Target-Architecture-CONFORMANT). Charter v0.7.6 → v0.8.0 mit §13 Process Documents. **Phase 5 (Merge) blockiert bis 4.3.A/B/C Path α′ durch und Smoke 3 + 5 PASS.** D/E/F sind **kein** Phase-5-Blocker mehr. Nächster Schritt: drei UI-Quick-Fixes (config.js header, runtime field-name, display_name lookup), dann Smoke-Re-Run, dann Phase 5 Cleanup, dann Merge `feature/bl-046` → `master`, Tag `v1.53.0`.

---

## Status Snapshot

| Field | Value |
|---|---|
| Current phase | **Phase 5 Block 4 — Migration 006 (`DROP TABLE models`)** |
| Last commit | `4e419d4` feat(registry): require client_id on runtime instances (Migration 005) |
| Branch tip | local ahead of origin/feature/bl-046 |
| Tag | `bl046-pre-phase5` (lokal, vor Block 3) + `bl046-slice2-pre-bigbang` (gepusht) |
| DB schema version | v4 live (Migration 005 als File geschrieben, **noch nicht angewendet** — Service-Restart triggered Auto-Migration) |
| Test baseline | **1041 Tests grün** nach Block 3. Reduktion von 1114: -72 Pump-Tests, -2 FK-Phantom-Tests, +1 CLI-Negativtest. |

---

## Phase Status

| Phase | Step | Status | Date | Commit |
|---|---|---|---|---|
| **0** | Sicherung | ✅ DONE | 2026-04-27 | aa59311 |
| 0.1 | WAL-Checkpoint | ✅ | 2026-04-27 | (ops) |
| 0.2 | Backup-Verzeichnis | ✅ | 2026-04-27 | (ops) |
| 0.3 | VACUUM INTO Backup (77824 bytes) | ✅ | 2026-04-27 | (ops) |
| 0.4 | Schema-Dump | ✅ | 2026-04-27 | (ops) |
| 0.5 | Tag `bl046-slice2-pre-bigbang` | ✅ | 2026-04-27 | (tag pushed) |
| 0.6 | Test-Baseline 266 bestätigt | ✅ | 2026-04-27 | (verified) |
| **1** | Schema + Backfill | 🔄 in progress | 2026-04-27 | — |
| 1.0 | Migration 004: rename `display_name` → `model_display_name` | ✅ | 2026-04-27 | (committed earlier) |
| 1.1 | pump_client_id.py + Report (22 rows → internal_2) | ✅ | 2026-04-27 | 3651a0f |
| 1.2 | pump_sedcard.py + Report (22 rows backfilled) | ✅ | 2026-04-27 | 834e5c2 |
| 1.3 | pump_agent_spec.py + Report (16 rows: 10 vllm + 6 trt; 6 Ollama skip) | ✅ | 2026-04-27 | 58c9fb3 |
| 1.4 | pump_worker_governance.py + Report (6 matched rows; 16 by-design unmatched) | ✅ | 2026-04-27 | (about to commit) |
| **1 Gate** | Phase 1 Gate Verifikation | ⏳ NEXT | — | — |
| **2** | Code final | ✅ done | 2026-04-27 | — |
| 2.1+2.2 | models.py + store.py — unified RuntimeInstance & API (zusammengelegt) | ✅ | 2026-04-27 | f845258 |
| 2.3 | tooling.py + cli.py + spec_generator deferral | ✅ | 2026-04-27 | 63451d3 |
| 2.4 | Registry-Tests + migrate.py removal | ✅ | 2026-04-27 | (Phase 2.4 commit) |
| **2 Gate** | Phase 2 Gate verifiziert | ✅ | 2026-04-27 | — |
| **3** | Konsumenten-Cut | 🔄 in progress | 2026-04-27 | — |
| 3.1 | M² Resolver + Governance Bundle | ✅ | 2026-04-27 | (3.1+3.2 commit pending) |
| 3.2 | M²-Tests | ✅ | 2026-04-27 | (3.1+3.2 commit pending) |
| 3.3 | Router auf list_instances | ✅ | 2026-04-27 | (3.3+3.4 commit pending) |
| 3.4 | Router-Tests | ✅ | 2026-04-27 | (3.3+3.4 commit pending) |
| ~~3.5~~ | ~~UI Discovery DTOs~~ | ➡️ obsolete (UI hat keine .py-Files; JS-Beifang in 3.1 absorbiert) | 2026-04-27 | — |
| ~~3.6~~ | ~~UI-Tests~~ | ➡️ obsolete (siehe oben) | 2026-04-27 | — |
| ~~3.7~~ | ~~Spec-Generator~~ | ➡️ delegated to BL-050 | 2026-04-27 | docs commit |
| ~~3.8~~ | ~~Spec-Generator-Tests~~ | ➡️ delegated to BL-050 | 2026-04-27 | docs commit |
| **3 Gate** | **Phase 3 Gate erreicht (532 Tests grün)** | ✅ | 2026-04-27 | — |
| **4** | Full Suite + Smoke | 🔄 in progress | 2026-04-27 | — |
| 4.1.1 | test_e2e.py rewrite (Carry-out aus 3.1+3.2) | ✅ | 2026-04-27 | (4.1.1 commit) |
| 4.1 | Full pytest grün (1116 tests) | ✅ | 2026-04-27 | (4.1 verified) |
| 4.2 | BL-047 Substitutionen + alte Identifier-Sweep (Block 1+2 done; Block 3 delegated to BL-047; Block 4 deferred to post-Smoke) | ✅ | 2026-04-27 | 9182335 |
| 4.3 | Live-Smoke (10 Punkte, 1 skipped) | ❌ FAIL (UI-Drift + Bonus-Befunde) | 2026-04-28 | (siehe Smoke-Protokoll) |
| 4.3.A | UI-Header-Drift fix (`config.js` `gepetto_ui` → `internal_0`) | ⏳ NEXT (Path α′) | — | — |
| 4.3.B | UI-Chat-Request-Drift fix (`runtime` → `active_runtime` field-rename) | ⏳ NEXT (Path α′) | — | — |
| 4.3.C | UI-Wording "Active Profile"-Label fix (`display_name` lookup via `unifiedProfiles` cache) | ⏳ NEXT (Path α′) | — | — |
| 4.3.D | S2-Health-Endpoint Ollama-optional fix | ➡️ deferred to BL-051 (S2-DTO-Schicht-Überholung) | 2026-04-28 | — |
| 4.3.E | runtime_status State-Update-Pfad fix | ➡️ deferred to BL-051 (OD-1 Per-Client als Live-Wahrheit) | 2026-04-28 | — |
| 4.3.F | M²-Bundle-Logging einbauen | ➡️ deferred to BL-051 (M² Observability mit Telemetry-Gaps) | 2026-04-28 | — |
| 4.3.RR | Smoke-Re-Run der Punkte 3, 4, 5, 10 + neue Verifikationen | ⏸ pending | — | — |
| 4.4 | sync_ollama_instances Entscheidung (Option A: Retire) | ✅ | 2026-04-27 | (Phase 4.4 commit) |
| **5** | Cleanup + Docs + Merge | 🔄 in progress | — | — |
| 5.0 | Backups (Git-Tag + File-Copy + SQL-Dump) | ✅ | 2026-04-28 | (ops) |
| 5.1 | Block 2: Phase-1-Pumps retiren (4 Pumps + 4 Tests + 2 `__init__` + Verzeichnis) | ✅ | 2026-04-28 | c9eb054 |
| 5.2 | Block 3: Migration **005** (drop agent_spec, client_id NOT NULL, FK weg) + dataclass kw_only + CLI --client-id required + Test-Helper-Sweep | ✅ | 2026-04-28 | 4e419d4 |
| 5.3 | Block 4: Migration **006** (drop models) + `_seed_models`-Sweep | ⏳ NEXT | — | — |
| 5.4 | Block 5: git rm worker_governance.yaml | ⏸ | — | — |
| 5.5 | Block 6: Doc-Updates final (master.md, Charter, FactSheet S0, BacklogMaster, Tracker, Smoke-Protokoll) | ⏸ | — | — |
| 5.6 | Block 7: Live-Migration auf registry.db + Smoke-Verifikation | ⏸ | — | — |
| 5.7 | Block 7: Merge `feature/bl-046` → `master` + Tag `v1.53.0` | ⏸ | — | — |

**Status-Legende:** ⏸ pending · ⏳ next · 🔄 in progress · ✅ done · ❌ blocked · ⚠️ needs decision

---

## Phase Gates

### Phase 1 Gate (vor Phase 2)
- [x] Vier Pump-Reports unter `Z_Archiv/BL-046_Slice2_Compact_backup/pump_reports/` operatorseitig akzeptiert
- [x] `PRAGMA integrity_check` → `ok`
- [x] Row-Count `runtime_instances` unverändert (22 Zeilen)
- [x] Schema-Introspection bestätigt 49 Spalten mit `model_display_name`
- [x] `models`, `agent_spec`, `worker_governance.yaml` unangetastet

### Phase 2 Gate (vor Phase 3)
- [x] `pytest Gepetto/EC/registry/tests` → grün (141 tests passed)
- [x] `python -m Gepetto.EC.registry.cli list` produziert Output (22 Profile)
- [x] Pump-Suite weiterhin grün (72 tests passed)

### Phase 3 Gate (vor Phase 4)
- [x] `pytest Gepetto/M2 Gepetto/EC/router Gepetto/EC/registry/tests Gepetto/EC/registry/data_pumps/tests` → 532 grün (UI-Suite obsolet, keine .py-Files)

### Phase 4 Gate (vor Phase 5 — Merge-Gate)
- [x] Full Suite grün (1114 tests; 2026-04-27)
- [x] BL-047 Substitutionen + alte Identifier-Sweep verifiziert (Phase 4.2: Block 1+2 in-branch done; Block 3 delegated to BL-047 via Spark-TRT-Spec-Trigger; Block 4 zero-drift, UI-Wire deferred)
- [ ] **Smoke-Punkte 1–10 PASS (Smoke ausgeführt 2026-04-28: Backend PASS, UI Smoke 3+5 FAIL — Path α′ drei UI-Quick-Fixes (4.3.A/B/C) blockieren Phase 5; 4.3.D/E/F deferred zu BL-051, kein Phase-5-Blocker mehr)**
- [x] sync_ollama_instances Entscheidung dokumentiert (Phase 4.4: Option A Retire)

---

**2026-04-28 / Triangle Review Outcome — Path α′ + γ, BL-051 created**
Triangle Review (ChatGPT, Gemini) auf Phase-4.3-Smoke-Befunden konvergierte unabhängig auf **Path α′ + γ**: aktuelle Branch wird mit minimalem Stabilisierungspatch (drei UI-Quick-Fixes für 4.3.A/B/C) geschlossen, D/E/F werden in neuen Backlog-Item BL-051 (Governance UI Consumer Boundary Rebuild) gehoben. **Strukturelle Lehre:** D/E/F sind nicht isolierte Smoke-Bugs, sondern Symptome eines fehlenden UI-Stable-DTO-Layers an S2 plus parallel Truth Sources im UI. ChatGPT explizit: "D/E/F nur, wenn sie unmittelbare Smoke-Blocker sind, nicht als Architekturumbau." Mirko-Position vormittags ("alle sechs in BL-046, vollständige Closure") wurde durch Reviewer-Konsens revidiert.

**Persistierte Artefakte:**
- `workspace/BL-046_Governance_Process_v1.0.md` (v1.0, APPROVED, 830 Zeilen, authoritative Spec für BL-051)
- `workspace/BL-046_Charter.md` v0.7.6 → v0.8.0 (§11 Slice 4 vacated to BL-051, Slice 5 = v1 Closure mit Path α′; neuer §13 Process Documents)
- `workspace/BacklogMaster.md` v0.25.0 → v0.26.0 (BL-051 als READY/ARCH/CROSS in Cluster E)
- `workspace/master.md` v1.55.0 → v1.56.0 (§6 Path α′ + D/E/F deferred)

**Phase-4.3-Lehre (strukturelle Coverage-Lücke):** Tests grün != Live-System grün. UI-Schicht und externe Konfig-Files sind Pytest-blind — BL-051 Concept adressiert UI-Test-Setup als Open-Item.

---

**2026-04-27 / Phase 3 Plan-Update — Spec-Generator delegated to BL-050**
Operator-Entscheidung: `spec_generator.py` bleibt der `NotImplementedError`-Stub aus Phase 2.3, wird **nicht** in Phase 3 reanimiert. Statt 8 Sub-Steps (3.1–3.8) hat Phase 3 jetzt 6 Sub-Steps (3.1–3.6) — reine Konsumenten-Migration M²/Router/UI.

**Begründung:** Ein-Operator-Realität rechtfertigt zweimaliges Reanimieren des Spec-Generators nicht. BL-050 vereint zukünftig Spec-YAML- und Script-Generator in einem unified Profile-Generator-Pass. Bis dahin werden Spec-YAMLs auf Spark genau wie Shell-Skripte **manuell gepflegt** (gleicher Operator-Vertrag).

**Doc-Patches in einem Commit:**
- Charter v0.7.5 → v0.7.6: KR-14 transitional clause (§3.2 + §11) auf "beide Generatoren manuell" umgestellt; BL-050 als unified Generator definiert.
- Concept v0.2 → v0.3: §2 Out-of-Scope ergibt `spec_generator.py`; §4.5 Spec-Generator-Zeile entfernt; §5 Phase 3 von 8 auf 6 Sub-Steps reduziert; Phase-3-Gate ohne Spec-Generator-Bedingung; Smoke-Punkt 9 als skipped markiert; §10 DoD aktualisiert.
- BacklogMaster v0.23.0 → v0.24.0: BL-050 Detail Card erweitert um Spec-YAML-Output, Concept-Frage zu `overridables`/`exec_template`/`expansion`/`metadata` als Triangle-Review-pflichtig markiert.

**Triangle-Review:** kein separates für v0.7.6/v0.3 — wird mit Charter v0.8.0 in Phase 5.5 zusammen reviewt.

**Konsequenz für aktuelle Arbeit:** Phase-3-Gate wird einfacher (nur M²/Router/UI/Registry grün). Die 3 Sanity-Tests in `test_spec_generator.py` aus Phase 2.4 laufen weiter, sind aber kein Gate-Item. Smoke-Punkt 9 in Phase 4.3 wird skipped.

**2026-04-27 / Phase 3.1+3.2 — M² Consumer-Cut: drei Files, ein Big-Bang-Commit**
M² wurde in **einem kohärenten Sub-Phase-Lauf** umgestellt: `policy/governance_bundle.py`, `flow/execution_router.py`, `service.py` (~530 Zeilen). Plus zugehörige Tests in 5 Test-Files (`test_governance_bundle`, `test_execution_router`, `test_ap10_m2_routing`, `test_dynamic_endpoint`, `test_profiles_api`, `test_worker_discovery`). `test_profiles_registry.py` als Duplikat zu `test_profiles_api.py` gelöscht (Operator-Entscheidung Option A: Mock-Store-Tests reichen, kein echt-Store-Test nötig für reine Python-Transformation).

**Zentrale Architektur-Entscheidungen:**
- `app.state.worker_governance` und `load_worker_governance()` retired — worker-governance-Felder leben jetzt als Spalten auf `runtime_instances`, gelesen via `RegistryStore` zur Request-Zeit.
- Sortier-Logik (`running first, vllm > trt/tensorrt > sglang, alphabetisch`) in M² `/execute` integriert (lokale `_runtime_priority`-Map + Sort-Lambda auf `list_instances_for_model`). Bewusste Abkehr vom alten `get_instances_by_model_id`-SQL-Pattern.
- `/api/profiles` ohne YAML-Overlay: `_build_profiles_from_registry` liest direkt aus `RuntimeInstance`-Spalten. Ollama-Zeilen werden in der DB-Read-Schleife herausgefiltert (Charter §8: live von Agent, nicht aus DB).
- `/api/worker/models`: filtert auf `worker_capable=True AND runtime != 'ollama'`. `worker_ready` reflektiert nur S5-Reachability (Filter hat schon worker_capable geprüft).

**JS-Beifang in 3.1 mit-erfasst:**
- `EC/ui/js/services/m2-client.js`: Field-Rename `display_name` → `model_display_name` auf der HTTP-Wire.
- `EC/ui/js/panels/chat-view.js`: analoge Konsequenzen.
- Charter ist konsistent: UI ist statisches Web-Asset (kein Python-Service), aber wenn ein DTO-Feld auf der Wire umbenannt wird, muss das JS das wissen. Kein eigener UI-Commit nötig.

**Diagnose-Loop (3 Iterationen bis 111 grün):**
1. Erste Smoke nach Test-Edits: 12 Failures. Cluster-Analyse zeigt: 8 Failures durch `FOREIGN KEY constraint failed` in `test_dynamic_endpoint.py`, 4 Failures durch alte App-State-Erwartungen in `test_worker_discovery.py`.
2. Erste-Cluster-Fix: Test-Fixture in `test_dynamic_endpoint.py` seedete `models`-Stub-Zeilen ohne `display_name`. NOT-NULL-Constraint wurde durch `INSERT OR IGNORE` silent geschluckt → leere `models`-Tabelle → FK-Fehler beim `add_instance`. Fix: `display_name` mit-seeden (gleicher Wert wie `model_id` als Stub).
3. Zweite-Cluster-Fix: `test_worker_discovery.py` war Phase-3.1-Drift-Carry-Over (im ursprünglichen Plan-Sweep nicht erfasst). Komplettes Rewrite mit `RegistryStore`-Mock und `RuntimeInstance`-Helper. Pattern übernommen aus `test_profiles_api.py`.

**Diagnose-Lehre:** Beim ersten Trace-Lauf direkt einen einzelnen Test mit `--tb=long` laufen lassen ist effizienter als Schema-Archaeologie. Schema-Tabellen-Inspektion war 3 Tool-Calls Umweg — ein `pytest -v --tb=long` hätte das `display_name`-NOT-NULL-Symptom in einem Schritt sichtbar gemacht.

**Out-of-Scope-Befunde, die im 3.1-Cut überlebt haben:**
- `sync_ollama_instances` ist im Code-Pfad `/api/profiles` **nicht mehr aktiv aufgerufen** — `_build_profiles_from_registry` filtert Ollama in der DB-Schleife heraus, plus es gibt einen separaten `_build_ollama_profiles`-Pfad für Live-Agent-Discovery. Damit ist der Phase-2.3-Stub (`NotImplementedError`) effektiv nie erreicht. Kein Caller mehr in M². Phase-4.4-Entscheidung A (Retire) wird damit wahrscheinlicher.
- Der `worker_governance.yaml`-File existiert noch im Repo (Phase-5.3-Drop), wird aber von keinem Code-Pfad in M² mehr gelesen.

**2026-04-27 / Phase 3.2 — `test_profiles_registry.py` gelöscht (Operator-Entscheidung)**
13 Test-Klassen-Duplikate gegen Mock-Store-Variante in `test_profiles_api.py`. Option A (Datei löschen) statt Option C (komplett migrieren) gewählt: Phase-2.4-Präzedenz erlaubt Löschung redundanter Tests bei Big-Bang. Echte Store-Integration ist durch `Gepetto/EC/registry/tests/test_store.py` und Pump-Tests bereits abgedeckt. `_build_profiles_from_registry` ist reine Python-Transformation, kein SQL-Verhalten zu integration-testen.

**2026-04-27 / Phase 3.3 Vorbereitung — Router-Drift-Bestandsaufnahme**
17-Pattern-Scan auf `Gepetto\EC\router\` zeigt drei echte Drift-Punkte (alle Phase-2-API-Carry-Over):
- `config\runtimes_loader.py` Z.165: `store.list_instances_with_models()` → `store.list_instances()`. Plus `inst.display_name` → `inst.model_display_name` an mehreren Stellen.
- `core\runtime_manager.py` Z.250: gleicher Pattern.
- `tests\test_s2_registry.py`: import `Model` (existiert nicht mehr), `_add_model`-Helper, `store.add_model(Model(...))` — Kollektion-Error blockiert die ganze Router-Suite. Vermutlich Big-Bang-Rewrite analog `test_profiles_api.py`-Pattern.

Falsche Treffer (kein Action): `class ModelsResponse` (Pydantic-Klasse ≠ Registry-Model), `async def get_models` (FastAPI-Route für Ollama).

UI-Bestandsaufnahme: `Gepetto\EC\ui` enthält **keine .py-Files**. Phase 3.5+3.6 fallen damit konzeptionell weg — die UI-Wire-Field-Änderungen sind in 3.1 als JS-Beifang erfasst.

---

**2026-04-27 / Phase 3.3+3.4 — Router Consumer-Cut: schmaler als erwartet**
Drift-Bestandsaufnahme aus dem Vor-Chat war präzise: drei Drift-Punkte, alle reine Phase-2-API-Carry-Over.
- `runtimes_loader.py` Z.165: `list_instances_with_models()` → `list_instances()`. Plus `inst.display_name` → `inst.model_display_name` an zwei Stellen (Ollama-Builder + Profile-Builder). Plus 1 kosmetische Docstring-Korrektur (`InstanceWithModel` → `RuntimeInstance`).
- `runtime_manager.py` Z.250: gleiche API-Drift im `_get_live_profiles`-Live-Read-Pfad. Live-Read-Pattern + `RegistryStore`-Context-Manager unangetastet.
- `test_s2_registry.py`: Helper-Refactor statt Komplett-Rewrite. Operator-Entscheidung nach File-Read: Test-Architektur war strukturell tragfähig, nur das Datenmodell-Layer drunter tot. `_add_model` → `_seed_models` (FK-Stub-Pattern aus 3.1+3.2), `_add_instance` mit `model_display_name`-Default, 4 Einzeltests bekamen `_seed_models` statt `_add_model`. Insgesamt ~15 Zeilen Diff statt 600-Zeilen-Rewrite.

**Nicht aufgetreten:**
- Keine Sortier-Logik im Router. Loader macht List-Comprehension auf `all_instances`, kein Order-Anspruch. Konsistent mit M²-Befund: jeder Konsument hat eigene Sortier-Strategie wenn nötig.
- Spark-Host-Substitution (`_replace_url_host`) bleibt unberührt — läuft auf URL-Strings, nicht auf Instance-Feldern.
- Single-commit-Schnitt für 3.3+3.4 wie geplant. Code-Only-Commit wäre wegen Test-Collection-Error rot gewesen.

**Test-Smoke direkt grün:** Kein Diagnose-Loop nötig. 99 Router-Tests beim ersten Lauf grün. Phase-3-Gate-Lauf (kombiniert M² + Router + Registry + Pumps) zeigt 532 grün — deutlich höher als die naive 111+99+141+72=423-Erwartung. Differenz kommt aus rekursiv erfassten M²-Subdirs/Adjazenzen, die in der 111-Baseline nicht erfasst waren. Kein Regress, nur breitere Erfassung beim Gate-Run.

**2026-04-27 / Phase 3.3+3.4 — `InstanceWithModel`-Mention im docstring:** Cosmetic-Touch. War in `runtimes_loader.py:_instance_to_profile` der einzige Rest dieser Klasse — jetzt sauber.

**2026-04-27 / Phase 4.1 Vorbefund — `test_e2e.py` Carry-out aus 3.1+3.2**
Erster Full-Suite-Lauf nach Phase 3.3+3.4-Push wirft Collection-Error in `Gepetto/EC/workerbee/tests/integration/test_e2e.py`:
```
ImportError: cannot import name 'load_worker_governance' from 'Gepetto.M2.service'
```
Datei wurde im 3.1+3.2-Plan-Sweep übersehen, analog zu `test_worker_discovery.py` damals. Strukturell hängt sie an drei retired-Bestandteilen: `load_worker_governance` (Import + 4 Tests), `app.state.worker_governance` (Fixture), `InstanceWithModel`/`display_name`/`get_instances_by_model_id` (5 Tests).

**Funktionsfähig bleiben:** `TestModuleImports` (10), `TestThinRouterBoundaryComprehensive` (AST-Scan), `test_runtime_json_has_m2_and_workerbee`, `test_worker_policy_yaml_loads`.

**Strukturell tot:** `test_worker_governance_yaml_loads`, `test_ollama_in_governance` (YAML-Loader retired); `TestM2ToS5Flow`, `TestM2ToS2Flow`, `TestM2WorkerUnavailable` (Architektur-/Fixture-Drift).

**Operator-Entscheidung:** Komplett-Rewrite (Option A) statt Skip-Skeletons (Option B). Begründung: Skip wäre Test-Coverage-Verlust für den kritischsten M²-Pfad (`/execute`, `forward_to_s5`, `decide_route`), den die Tests bewusst prüfen sollen. Phase-2.4-Skip-Präzedenz galt für Code-Stub + Test-Stub gemeinsam; hier ist der getestete Code live in Production.

**Konsequenz für Phase-3-Gate-Aussage:** Der "532 Tests grün"-Lauf war valide, aber unvollständig — Pytest hat `test_e2e.py` wegen Import-Error nicht collected. Phase-3-Gate bleibt erreicht (M²-Code-Pfade gehen durch Tests in 5 anderen M²-Test-Files), aber die Test-Erfassungsbreite war kleiner als die Zahl suggerierte.

**Carry-out:** Phase-4.1.1 (Test-Rewrite analog `test_profiles_api.py`-Pattern) als erster Sub-Step in Phase 4.1, vor Full-Suite-Lauf. Pattern + Sub-Step-Schnitt im Handoff-Artefakt zum Phase-4-Chat dokumentiert.

**2026-04-27 / Phase 4.1.1 — `test_e2e.py` Komplett-Rewrite ausgeführt**
Datei vollständig per `write_file` neu geschrieben (Header auf Phase 4.1.1 / unified RuntimeInstance gehoben). Beibehalten: 10 Module-Imports + 1 AST-Boundary-Scan + 2 Config-Tests = 13 Tests. Retired: 2 YAML-Loader-Tests. Rewritten: 3 Routing-Flow-Tests (S5-Worker, S2-Ollama, S5-Unavailable) auf Charter-§8-runtime-first-Request-Schema und unified `RuntimeInstance`-Helper `_make_running_vllm`.

**Diagnose-Iteration (eine Runde):** Erste Smoke 14/16 — zwei Failures, beide 404 statt 200/503, beide aus Tests die `_get_fresh_store` mocken. Cluster-Ursache: zweischichtiges Context-Manager-Mock-Pattern aus 3.1+3.2 passt **nicht** auf den M²-`/execute`-Handler. Der Handler nutzt das Pattern `store = _get_fresh_store(); with store: store.foo()` (ohne `as`-Binding) — die äußere `store`-Variable wird im `with`-Block weiter benutzt, der `__enter__`-Return-Wert nie ausgepackt. Mock muss daher **ein einziges Objekt** sein, das gleichzeitig die Store-Methoden trägt und sich als Context-Manager verhält. `MagicMock` liefert `__enter__`/`__exit__` automatisch — der Rückgabewert ist hier irrelevant. Fix: `_patched_store` zurückgegeben als einschichtiger Mock; nach Fix 16/16 grün.

**2026-04-27 / Phase 4.1 — Full-Suite-Lauf 1116 Tests grün**
Kombinierter Lauf `pytest Gepetto/config/tests Gepetto/EC Gepetto/M2 Gepetto/persistence/tests` produziert **1116 passed, 0 failed, 0 errors**. Mehr als doppelt so viele Tests wie die naive Phase-3-Gate-Erwartung von ~545+ — Differenz kommt aus den nicht in 532 erfassten Subdirs (`config/tests`, `EC/file_service`, `EC/caddy`, `EC/ui` falls .py vorhanden, `persistence/tests` plus alle weiteren EC-Subdirs).

**Phase-2.4-Carry-out aufgelöst:** Der historisch berichtete Conftest-Namespace-Konflikt zwischen `EC/registry/tests` und `EC/registry/data_pumps/tests` (181 Errors bei kombiniertem Lauf in der Phase-2.4-Diagnose) ist **nicht aufgetreten**. Kein `--import-mode=importlib` nötig. Mögliche Ursache: zwischenzeitliche conftest-/Fixture-Bereinigungen während Phase 2.4 oder Phase 3 haben das implizit gelöst.

**Phase-4-Gate-Item 4.1 ✅ erfüllt.**

**2026-04-27 / Phase 4.2 — Vier Blöcke abgearbeitet, kein neues Drift im Branch**
Phase 4.2 lief in vier Blöcken durch und produzierte einen Commit (9182335) plus zwei Delegationen:

**Block 1 — Retired Klassen-/Methodennamen-Doku gelöscht.** Pattern-Sweep auf `InstanceWithModel`, `list_instances_with_models`, `get_instance_with_model`, `get_instances_by_model_id`, `load_worker_governance` ergab nur Doku-Erwähnungen ("X retired", "Y is gone") in 4 Files. Auf Operator-Anweisung **alle entfernt** statt zu bewahren — keine historische Doku in lebenden Files. Files geändert: `Gepetto/EC/registry/models.py`, `Gepetto/EC/registry/store.py`, `Gepetto/EC/registry/tests/test_store.py`, `Gepetto/M2/service.py`, `Gepetto/EC/workerbee/tests/integration/test_e2e.py`.

**Block 2 — Bundle-Wire `display_name` → `model_display_name`.** Sweep ergab 13 `display_name`-Treffer in EC. Klassifizierung zeigte: 12 sind legitim (MK-Clients in `clients.display_name` gemäß Charter §3.3, CLI argparse-Parameter, Router `EngineInfo`-DTO), 1 Cluster ist Drift (Bundle-Feldname war historisch `display_name`, Wert kommt aber aus `runtime_instances.model_display_name`). Bundle-Wire-Rename in 4 Production-Files: `Gepetto/M2/policy/governance_bundle.py`, `Gepetto/EC/workerbee/result_envelope.py`, `Gepetto/EC/workerbee/http_adapter.py`, `Gepetto/EC/workerbee/preflight.py`. Plus 7 Test-Files angepasst. Verifikation: Full-Suite 1116 Tests grün (unverändert).

**Block 3 — BL-047 (FP4 → NVFP4) delegiert an BL-047 selbst.** Während der Vorbereitung erkannt: ein reiner Pattern-Sweep auf Python/MD-Files wäre Artefakt-only und würde beim nächsten Spec-Re-Import driften. Korrekte Triggering-Migration ist die **Spark-TRT-Spec-YAML-Edits** (`Spark/agent/specs/trt-*.yaml`). Wenn diese auf NVFP4-Handles migriert werden, ziehen alle Downstream-Identifier (Registry-Rows via re-import, Profile-IDs in Tests, Doku-Stellen) automatisch nach. BL-047 Detail Card (BacklogMaster v0.25.0) entsprechend erweitert. Block 3 ist damit kein Phase-4.2-Liefer-Item, sondern ein eigenes Backlog-WP.

**Block 4 — UI-JS-Sweep: ein Doku-Kommentar, kein Drift.** Pattern-Sweep auf `Gepetto/EC/ui/**/*.js` ergab eine Stelle in `m2-client.js`: ein Doku-Kommentar in der `getProfiles()`-Beschreibung dokumentiert das `display_name`-Feld der `/api/profiles`-Response. Live-Code-Pfade in M² (`_build_profiles_from_registry`, `_build_ollama_profiles`) verwenden tatsächlich noch `display_name` als JSON-Key auf der UI-Wire. Damit ist der JS-Doku-Kommentar **korrekt**, kein Lügen, kein Edit nötig.

**Befund: Zwei verschiedene Wires, zwei verschiedene Feldnamen.** Bundle-Wire (M² → S5, intern) ist `model_display_name` (nach Block 2). UI-Wire (M² → UI, extern) ist `display_name`. Beide sind innerhalb ihrer Wire konsistent, aber inkonsistent zueinander.

**UI-Wire-Rename-Frage explizit verschoben.** Argument pro Rename ("alle alten Dinge raus"-Konsistenz-Prinzip) gegen Argument pro Beibehalten (UI-Wire ist eigener Vertrag, Smoke-Verifikation 4.3 erst abwarten, kein Pytest für JS bedeutet schwacher Verifikationspfad). Operator-Entscheidung: **nicht jetzt anfassen, Entscheidung nach Phase-4.3-Live-Smoke**. Smoke-Punkt 8 (Concept v0.3 §6 "UI Stage 3 zeigt model_display_name korrekt") ist selbst inkonsistent formuliert — die Smoke wird zeigen, ob das Smoke-Wording oder der Code-Stand korrigiert werden muss. Frage als Open Item in BL-047 dokumentiert.

**Konsequenz für Phase-4-Gate:** Item 4.2 erfüllt. Block 1+2 in-branch done, Block 3 als BL-047-Scope-Item, Block 4 zero-drift mit verschobener UI-Wire-Frage. Phase 4.2 schließt. Nächster Schritt ist Phase 4.4 (sync_ollama-Entscheidung dokumentieren) als kurzer Operator-Decision-Commit, dann Phase 4.3 (Live-Smoke) als Pflicht-Gate vor Phase 5.

**2026-04-27 / Phase 4.4 — sync_ollama_instances retired (Option A)**
Verifikations-Sweep `Select-String 'sync_ollama_instances'` über `Gepetto/` ergab 7 Treffer in 3 Files — alle entweder Stub-Definition selbst, Stub-Tests, oder Doku-Kommentare über bereits entfernte Konsumenten. **Kein Production-Caller mehr.** Damit ist der Phase-3.1+3.2-Befund ("sync_ollama_instances ist im Code-Pfad nicht mehr aktiv aufgerufen") final bestätigt. Operator-Entscheidung **Option A (Retire)** entsprechend Concept v0.3 §7 Default-Plan.

**Cleanup-Edits:**
- `Gepetto/EC/registry/store.py`: Section-Header `OLLAMA AUTO-SYNC — DEFERRED` + Methoden-Stub (Z. 502-528) komplett entfernt.
- `Gepetto/EC/registry/tests/test_store.py`: `TestSyncOllamaDeferral`-Klasse + zugehöriger Section-Header-Kommentar entfernt; Top-Doku-Kategorienliste auf 9 reduziert.
- `Gepetto/M2/tests/test_ap10_m2_routing.py`: Doku-Kommentar am File-Ende über retired `TestProfilesOllamaSync`-Klasse entfernt (Anti-Pattern "Doku über retired Symbole in lebenden Files" konsistent mit Phase-4.2-Block-1-Konvention).

**Konsequenz für Ollama-Discovery:** Ollama-Modelle leben ab jetzt **ausschließlich** als Live-Discovery-Pfad. M² `_build_ollama_profiles` fragt den Spark-Agent direkt unter `/runtime/ollama/models`, kein DB-Roundtrip, keine `runtime_instances`-Zeilen für Ollama-Modelle. Charter §8 (Ollama Special Rules) ist damit zu 100% live realisiert: Ollama ist Ende-zu-Ende kein Profile-Konzept mehr, sondern reine Service-Lifecycle-Verwaltung.

**Erwartung Smoke:** Tests-Reduktion um 2 (entfernte `TestSyncOllamaDeferral`-Tests) → Erwartung 1114 Tests grün statt 1116.

**Phase-4-Gate-Item 4.4 ✅ erfüllt.** Phase 4.3 (Live-Smoke) ist nun das letzte offene Gate-Item vor Phase 5.

---

## Open Issues / Deviations from Concept

**2026-04-27 / Phase 0 — Schema v3 Realitätsabgleich**
Migration 003 (alter Plan A-1) hatte die `client_id`-Spalte und `display_name`-Spalte bereits mitgebracht. Compact-Concept v0.1/v0.2 ging fälschlich davon aus, `client_id` wäre neu hinzuzufügen (Migration 004). Tatsächlich existieren beide Spalten in Schema v3, `client_id` ist nullable und leer.

**Konsequenz für den Plan:**
- Migration 004 ist jetzt: `ALTER TABLE runtime_instances RENAME COLUMN display_name TO model_display_name` (Operator-Wahl Option A).
- `pump_client_id.py` (Phase 1.1) befüllt die existierende leere `client_id`-Spalte, kein Schema-Change.
- Spaltenzählung im Concept v0.2 angepasst: 49 → 49 (kein Übergangs-50) → 48 nach `agent_spec`-Drop.
- Concept v0.2 entsprechend geändert (Decision Summary, §3.1, §3.2, §5 Phase 1).

**2026-04-27 / Phase 1.2 — Sedcard-NULLs in source dokumentiert**
Nach Pump 1.2: 143 Sedcard-Felder blieben NULL, weil sie in `models` nie befüllt wurden:
- `training_language`, `strengths`, `response_time_avg`, `work_quality`, `reasoning_depth`, `notes` → alle 22/22 NULL.
- `quantization` → 9/22 NULL (alte Modelle ohne Quantisierungsangabe).
- `parameter_count` → 2/22 NULL.
- `model_display_name`, `model_family` → alle 22 sauber gefüllt.

Kein Slice-2-Problem — Sedcard-Vervollständigung ist Aufgabe von Assessment Center / E³ später. Carry-out: TODO im FactSheet S0 nach Phase 5.5.

**2026-04-27 / Phase 1.3 — agent_spec JSON liefert weniger Felder als Concept v0.2 §3.1 listet**
Live-Inventur (Schema v1.1) hat ergeben, dass das `agent_spec` JSON-Format **keine** der drei Felder `cli_flags`, `quirks`, `fc_parser` enthält. Concept v0.2 §3.1 / §5 Phase 1.3 listete sie als Pump-1.3-Ziele. Realität: null Treffer auf jedem geprüften Pfad in 16/16 Spec-Zeilen (10 vllm, 6 trt).

**Konsequenz:** Pump 1.3 wurde auf die tatsächlich extrahierbaren 6 Felder beschränkt (`context_*`, `kv_cache_budget_*`, `kv_cache_dtype`, `kv_cache_dtype_allowed`). Verschiebung der drei nicht-ableitbaren Felder:
- `cli_flags` → bleibt Default `'{}'`. Mögliche spätere Quelle in Phase 1.4 (`worker_governance.yaml`) oder manuell.
- `quirks` → bleibt Default `'{}'`. Manuelle Curation, keine geplante Datenquelle.
- `fc_parser` → bleibt NULL. Voraussichtlich aus `worker_governance.yaml` in Phase 1.4 ableitbar — in Phase 1.4 verifizieren.

Deviation ist auch im Pump-Report (`pump_agent_spec_*.md` Sektion „Out-of-Scope Columns") dokumentiert. Concept v0.2 §3.1 wird **nicht** retrospektiv geändert — Tracker ist die laufende Wahrheit.

**Konsequenz für Phase 1 Gate:** Spaltenzählung im Phase-1-Gate-Check unverändert (49). Aber: Phase-5-Drop von `agent_spec` ist legitim, weil alle ableitbaren Felder live extrahiert sind.

**Zusatznotiz — Test-Baseline-Korrektur:**
Früherer Tracker-Wert „266 (registry)" war ungenau. Tatsächlich hat die Registry-Suite **265** Tests (test_admin 45, test_migrate 32, test_spec_generator 39, test_store 149). pump_sedcard hat **10** Tests (Tracker hatte 11). Korrektur ohne Funktionsfolge.

**2026-04-27 / Phase 1.4 — fc_parser hat keine Datenquelle in Phase 1**
Nach Inventur von `worker_governance.yaml`: `fc_parser` ist auch dort nicht vertreten (Hypothese aus 1.3 widerlegt). Damit hat `fc_parser` **keine Phase-1-Datenquelle** und bleibt in allen 22 Zeilen NULL.

**Konsequenz:** `fc_parser` muss in Phase 2.3 (`tooling.py` + `cli.py`) als Operator-Set-Feld behandelt werden — Pydantic-Validator prüft Zulässigkeit (z.B. `hermes`, `qwen3_xml`), aber das Befüllen geschieht manuell pro Profil. Alternativ könnte ein späterer Spec-YAML-Pump (out of Slice 2 Scope) das automatisieren.

Im Pump-Report `pump_worker_governance_*.md` Sektion „Out-of-Scope Columns" dokumentiert.

**2026-04-27 / Phase 2.1+2.2 — Sub-Steps zusammengelegt**
Bestandsaufnahme der Konsumenten innerhalb der Registry zeigte: `models.py` und `store.py` sind hart gekoppelt (Type-Hints, Return-Typen). Eine 2.1-only-Änderung würde `store.py` instant nicht mehr importierbar machen — d.h. kein einzelner Test wäre mehr collectable. Konsequenz: 2.1+2.2 in einen Commit zusammengelegt; saubere Atomicity statt strukturell defekter Zwischenstand. Drei statt vier Commits in Phase 2 (2.1+2.2 / 2.3 / 2.4).

**2026-04-27 / Phase 2.1+2.2 — `sync_ollama_instances` als NotImplementedError-Stub**
Methode existiert noch im Code-Pfad (Imports brechen nicht), aber jeder Aufruf raised mit klarer Phase-4.4-Referenz. Alternative wäre Vorgriff auf Concept-§7-Option-A (retire) gewesen — verworfen, weil Smoke 4.3 erst zeigen muss, ob noch Caller existieren. Falls ja: Entscheidung B/C in 4.4. Falls nein: dann erst retiren.

**2026-04-27 / Phase 2.1+2.2 — SQL aus `_INSTANCE_COLUMNS` generiert**
Bei 49 Spalten ist das alte Pattern (Tuple manuell synchron zur INSERT-SQL halten) zu fehleranfällig. Neu: `add_instance` baut INSERT-SQL aus `_INSTANCE_COLUMNS`-Liste. Spaltenliste ist die Wahrheit. Dataclass + Spaltenliste sind die zwei Stellen, an denen Spalten-Adds gepflegt werden müssen — nicht mehr drei.

**2026-04-27 / Phase 2.1+2.2 — Bool→Int Coercion bei SQLite-Binding**
SQLite akzeptiert Python-`bool` nicht direkt als Parameter. `worker_capable` (neu in Phase 1) braucht explizite `int(...)`-Konvertierung an zwei Stellen (`add_instance`, `update_instance`). Im alten Code nicht nötig, weil keine Bool-Spalte existierte.

**2026-04-27 / Phase 2.4 — Test-Reparatur und migrate.py-Removal abgeschlossen**
`test_admin.py` (579 Zeilen, 45 Tests) → `test_cli.py` (~620 Zeilen, 46 Tests). `test_store.py` (1037 Zeilen, ~149 Tests) → ~770 Zeilen, ~80 Tests. `test_spec_generator.py` (490 Zeilen, ~39 Tests) → ~50 Zeilen, 3 Sanity-Tests. `migrate.py` + `test_migrate.py` gelöscht.

**Resultat:** 141 Registry + 72 Pump = 213 Tests grün. CLI-Smoke OK.

**Drei Iterationen waren nötig** in der Diagnose-Schleife:
1. Erste Smoke: 32 fails wegen FK-Constraints. Fix: `_seed_models()`-Helper in beide Test-Files, INSERT OR IGNORE in models-Tabelle vor add_instance.
2. Zweite Smoke: 16 fails wegen Pydantic `extra="forbid"` lehnt `runtime_status` ab. Fix in tooling.py: `runtime_status` zum InstanceWriteModel hinzugefügt + lazy-Import VALID_STATUSES + `update_instance()` raised explizit bei runtime_status (use update_status). Saubere Schichttrennung Pydantic/Authorization.
3. Dritte Smoke: 1 fail im import-roundtrip wegen Reihenfolge (Models-Seed war NACH dem Import, muss aber davor sein). Fix: Models-Seed vor CLI-import.

**Diagnose-Loop-Pattern bestätigt:** Bei einem 32-Fail-Smoke ist die erste Fragestellung "was haben sie GEMEINSAM", nicht "welcher Test war's". 32 fails → 1 Bug, 16 fails → 1 Bug, 1 fail → 1 Bug. Geht schneller als test-by-test.

**2026-04-27 / Phase 2.3 — Spec-Generator deferred statt umgestellt**
Konzept-Inventur ergab: `spec_generator.py` baut praktisch alle YAML-Felder aus dem `agent_spec`-JSON-Blob zusammen (`overridables`, `exec_template.argv`, `expansion`, `metadata`). Phase 1.3 hat **nur den strukturierbaren Teil** entpackt (KV-cache, Context). Die anderen Felder haben **keine saubere Source in der neuen Spaltenwelt**. Eine vollständige Umstellung in 2.3 würde Datenmodell-Entscheidungen erzwingen (neue Spalte `extras_json`? aus `cli_flags`/`quirks` ableiten? eigenes Feld für `argv`?), die konzeptionell nach Phase 3.7 gehören. Konsequenz: `_build_spec_dict`, `generate_spec`, `generate_specs`, `verify_specs` raisen `NotImplementedError` mit Phase-3.7-Verweis. Helper-Funktionen + Result-Dataclasses bleiben für Wiederverwendung erhalten.

**2026-04-27 / Phase 2.3 — Auto-Backup-Mechanik reduziert**
Alte `admin.py` machte Auto-Backup-JSON nach **jeder** mutierenden Operation (add-model, add-instance, import). Überlappt funktional mit Provenance-Spalten (`created_via`, `created_by`, `created_at`, `last_updated`) und der Phase-0-`VACUUM-INTO`-Sicherung. Im neuen `tooling.py` reduziert auf **echte Disaster-Recovery-Trigger**: `pre_import` und `pre_delete`. INSERT/UPDATE laufen ohne Backup — Provenance + `last_updated` reichen. `cli import` ruft Tooling, das macht Pre-Backup; `cli delete-instance` ebenfalls.

**2026-04-27 / Phase 2.3 — add-model Subcommand entfernt, Sedcard wandert in add-instance**
Nach Big-Bang gibt es keine `models`-Tabelle als Schreibtarget mehr (Drop in Phase 5.2). Sedcard-Felder (`display_name`, `family`, `params`, `quantization`) wandern als optionale Flags in `cli add-instance`. `cli.py` hat 7 Subcommands (`list`, `show`, `add-instance`, `update-instance`, `delete-instance`, `export`, `import`); `update-instance` ist neu und exposed alle 28 mutablen Felder.

**2026-04-27 / Phase 2.3 — MKStore nicht hart importiert in tooling.py**
Concept §4.3 sagt "Cross-DB FK-Validierung gegen MKStore". Implementiert als Duck-Type: `RegistryTooling(store, mk_store=None)`. CLI öffnet keinen MKStore — `cli add-instance --client-id internal_2` validiert NICHT gegen MK heute. Begründung: CLI ist Operator-Tool, Operator wird vertraut; M² als späterer Konsument bringt MKStore mit. Saubere Trennung, kein zirkulärer Import zwischen EC und MK.

**2026-04-27 / Phase 2.4-Vorbereitung — 4 Collection-Errors statt Test-Failures**
Pytest-Lauf zeigt: `test_admin.py`, `test_migrate.py`, `test_spec_generator.py`, `test_store.py` haben **alle Collection-Errors** — die Module lassen sich nicht mal importieren wegen `from Gepetto.EC.registry.models import Model, InstanceWithModel`. Bedeutet: 4 Reparaturpunkte für Imports, **keine** 200 individuellen Test-Reparaturen erstmal. Erst nach Imports-Heilung sehen wir die echte Schadenslage.

**Pattern-Hits in Tests:**
- `Model(`-Konstruktor: nur `test_admin.py` (5 Stellen) und `test_store.py` (vermutlich 30+)
- `InstanceWithModel`: nur `test_store.py` (4-5 Stellen Z. 841/859/915/1087)
- `agent_spec`-Verwendung: nur `test_admin.py`
- `add_model`/`get_model`/`update_model`/`delete_model`: dominiert in `test_admin.py` + `test_store.py`
- `list_instances_with_models` / `get_instance_with_model` / `get_instances_by_model_id`: in `test_store.py` (40+) und `test_migrate.py` (1 Stelle Z. 428)
- `_helpers.py` (41 Zeilen): **clean**, kein Touch nötig (nur `MigrationRunner`-Import)

**2026-04-27 / Phase 2.4-Vorbereitung — migrate.py ist obsolete, wird gelöscht**
Inventur von `migrate.py` (379 Zeilen) ergab: 48 `Model`-Hits + 14 `agent_spec`-Hits + 1 `add_model`-Hit. Strukturell auf altem Datenmodell gebaut.

Aber: `migrate.py` ist **One-Time-Migration** (laut Docstring): "runtimes.yaml + Agent Spec YAMLs → Registry DB". Hat seinen Job einmal erledigt, DB ist gefüllt + erweitert. Phase-1-Pumps haben sogar darüber hinaus befillt. Kein laufender Production-Pfad. Wird in Phase 5.4 (FactSheet-Update) ohnehin obsolet.

Dazu: Die 14 `agent_spec`-Stellen in `migrate.py` sind genau die Logik die `pump_agent_spec.py` (Phase 1.3) ablöst — Verpacken statt Entpacken. Doppelt obsolete Funktion.

**Entscheidung:** `migrate.py` und `test_migrate.py` werden in Phase 2.4 **gelöscht** (`git rm`), nicht refaktoriert oder deferred. Operator-Bestimmt nach Empfehlung. Falls je Re-Bootstrap nötig: Phase-0-Backup, `cli import`, oder die Pumps re-runnen.

**2026-04-27 / Phase 1.4 — 16 von 22 Zeilen ohne worker-governance overlay (by design)**
Die YAML enthält 6 Einträge, die DB hat 21 unique model_ids. Match-Lage: 6/22 Zeilen bekommen den Overlay (`worker_capable=1`), 16/22 bleiben bei DB-Default (`worker_capable=0`). Das ist Charter-konform: YAML-Präsenz IST das `worker_capable`-Signal.

Unmatched Zeilen sind Chat-only (Ollama, oder Heavy-Profiles ohne Spike-Worker-Test):
- alle 6 Ollama-Modelle außer `qwen2.5:32b`
- 10 Heavy-Profiles (Llama-Familien, Phi-4, GPT-OSS, Qwen3-30B-MoE, Qwen3-32B-FP4 — nicht zu verwechseln mit `Qwen3-32B-NVFP4` der gematcht ist).

Kein Slice-2-Problem. Worker-Eligibility wird durch spätere Spike-Tests (E³ / Assessment Center) erweitert. Carry-out: kein TODO, das ist normaler Betrieb.

**2026-04-27 / Phase 1 abgeschlossen — Gate-Vorbereitung**
Alle vier Pumps live verifiziert. DB-Stand:
- 22 rows in `runtime_instances`
- `client_id`: 22/22 gefüllt (alle `internal_2`)
- `model_display_name` + 9 Sedcard-Felder: gefüllt wo Source vorhanden (143 NULLs dokumentiert in 1.2 Open-Issue)
- `context_*`, `kv_cache_budget_*`: 16/22 gefüllt (6 Ollama by design NULL)
- `kv_cache_dtype`, `kv_cache_dtype_allowed`: 10/22 gefüllt (vllm only, by design)
- `worker_status`, `default_*`, `worker_context_limit`: 6/22 gefüllt (worker-eligible only)
- `worker_capable`: 6/22 = 1, 16/22 = 0
- `cli_flags`, `quirks`: alle 22 = `'{}'` (Default, by design)
- `fc_parser`: alle 22 = NULL (no Phase-1 source, deferred to Phase 2.3)
- `agent_spec` (JSON-Spalte) + `models`-Tabelle + `worker_governance.yaml`: unangetastet, gehen in Phase 5 weg.

Phase 1 Gate Items zu verifizieren:
- [ ] Vier Pump-Reports unter `Z_Archiv/.../pump_reports/` operatorseitig akzeptiert
- [ ] `PRAGMA integrity_check` → `ok`
- [ ] Row-Count `runtime_instances` unverändert (22)
- [ ] Schema-Introspection: 49 Spalten, davon `model_display_name` (nicht `display_name`)
- [ ] `models`, `agent_spec`, `worker_governance.yaml` unangetastet

---

## Bootstrap-Checkliste für neuen Chat

Bei Chat-Wechsel oder Kontext-Reset diese Schritte ausführen, bevor weitergearbeitet wird:

1. **`workspace/master.md` lesen** — §6 zeigt aktuellen Stand auf hoher Ebene.
2. **Diesen Tracker lesen** — aktuelle Phase, letzte Schritte, offene Issues.
3. **Concept lesen, falls Schritt-Details unklar** — `workspace/BL-046_Slice_2_Compact_Concept.md`.
4. **Repo-Stand verifizieren:**
   ```powershell
   cd D:\Lab
   git status
   git log --oneline -10
   git branch --show-current
   ```
   Erwartung: clean tree, auf `feature/bl-046`, letzter Commit passt zum Tracker.
5. **DB-Schema-Stand verifizieren:**
   ```powershell
   D:\Lab\Gepetto\venv\Scripts\python.exe -m Gepetto.persistence status --db registry
   ```
   Erwartung passt zum Tracker (z.B. v3 vor Phase 1, v4+ während Phase 1).
6. **Pump-Reports-Stand verifizieren (falls in Phase 1+):**
   ```powershell
   dir D:\Lab\Z_Archiv\BL-046_Slice2_Compact_backup\pump_reports\
   ```
7. **Bei Diskrepanz Tracker ↔ Repo:** Tracker korrigieren bevor Arbeit fortgesetzt wird. Realität gewinnt.

---

## Tracker-Update-Konvention

- **Pro Schritt-Abschluss:** Status auf ✅ setzen, Datum + Commit-Hash eintragen.
- **Pro Phase-Übergang:** Phase-Gate-Checkliste befüllen.
- **Pro Plan-Abweichung:** in "Open Issues / Deviations" eintragen mit Datum + Begründung.
- **Tracker-Update kann Teil des Schritt-Commits sein** (single commit für Code + Tracker-Update).

---

## Lessons Learned (laufend)

| Datum | Phase | Lesson |
|---|---|---|
| 2026-04-26 | (alter Plan A-1) | SQLite akzeptiert CHECK-Constraints in `ALTER TABLE ADD COLUMN`. Funktional an Spalte gebunden. |
| 2026-04-26 | (alter Plan A-2) | Schema-Erweiterung ohne Code-Anpassung läuft, weil Mapper nur alte Spalten lesen — neue Spalten werden mit DB-Defaults befüllt. |
| 2026-04-26 | (alter Plan A-0) | FactSheet-Drift bei Live-Test entdeckt (262→266). Verifikation gegen Live-State immer wertvoller als gegen Doku. |
| 2026-04-27 | Phase 1.1 | Pump-Tests gegen MK-DB müssen `make_test_governance_db` aus `Gepetto.MK.governance.testing` nutzen, nicht inline-Schema. `MKStore._row_to_client` verlangt alle 17+ Spalten der `clients`-Tabelle, ein minimales 3-Spalten-Schema schlägt mit `IndexError: No item with that key` fehl. |
| 2026-04-27 | Phase 1.1 | Realität Live-DB: alle 22 `runtime_instances` haben `device='spark'`, kein ProArt-Eintrag. Mapping `proart→internal_1` bleibt im Code als Vorbereitung, hat aber heute keinen Wirkungsbereich. |
| 2026-04-27 | Phase 1.2 | Source-NULL-Zähler im Pump-Report ist wertvoll — dokumentiert sofort, welche Sedcard-Felder historisch nie befüllt wurden. Pump-Pattern "NULL-counter pro Zielspalte" sollte 1.3+1.4 übernehmen. |
| 2026-04-27 | Phase 1.2 | `_RERUN_INDICATOR = 'model_display_name'` als Single-Column-Filter für Idempotenz funktioniert sauber, weil display_name in der Live-DB initial in 22/22 Zeilen NULL ist. Für 1.3/1.4 ähnlich vorgehen: eine charakteristische Zielspalte als Indikator wählen, nicht alle prüfen. |
| 2026-04-27 | Phase 1.3 | Inventur vor Pump-Code rentiert sich. JSON-Schema 1.1 unterscheidet sich strukturell von dem, was Concept v0.2 §3.1 annahm: Felder heißen `max_context` statt `context_length`, `kv_cache_budget` statt `gpu_memory_utilization`, und `cli_flags`/`quirks`/`fc_parser` existieren gar nicht. Lehre: Concept-Felder gegen Live-JSON spiegeln, nicht annehmen, dass Spalten- und Spec-Naming kongruent sind. |
| 2026-04-27 | Phase 1.3 | vllm- und tensorrt-Specs teilen sich das Schema 1.1, aber unterscheiden sich in zwei Dimensionen: vllm hat `kv_cache_dtype`-Block (TRT bakt das in die Engine zur Build-Zeit), und vllm hat oft `runtime_overrides.<rt>.max` als zusätzliche Engung der `base_range.max`. Pump-Mapping: Override hat Priorität, base_range.max ist Fallback. Ergibt für vllm-Profile engere `*_max_technical`-Werte als die nominale base_range. |
| 2026-04-27 | Phase 1.3 | Plausibilitätschecks (`ui_max ≤ max_technical`, `default ∈ allowed-Liste`) als Anomalie-Reporting im Pump funktionieren gut: Werte werden geschrieben, Anomalie wird gemeldet, Validation bleibt Aufgabe von `tooling.py` Pydantic in Phase 2.3. Klare Layer-Trennung Pump/Validator. |
| 2026-04-27 | Phase 1.4 | YAML-Pumps brauchen mehr Validation als JSON-Pumps (Type-Coercion, fehlende Required-Fields), aber das Pattern "validate_entry pure, run() integriert" bleibt sauber testbar. Test-Aufteilung in Pure-Function-Block + DB-Block + I/O-Block bewährt sich. |
| 2026-04-27 | Phase 1.4 | Heredoc + Python-f-string mit Backslash-Escapes (`\"`) vermüllt PowerShell. Stattdessen `'{}'.format(...)` benutzen oder Variablen in lokale Names extrahieren. Re-Confirm der bekannten master.md-Regel "Forward-Slashes in Python-Strings, keine Raw-Strings mit Backslashes". |
| 2026-04-27 | Phase 1.4 | YAML-Orphan-Detection mit `matched_keys`-Set funktioniert sauber, **aber** muss auch `already_set`-Zeilen als Match zählen — sonst werden bei Rerun auf einer schon-gepumpten DB alle YAML-Keys fälschlich als Orphans gemeldet. Im Code mit `if model_id in governance: matched_keys.add(model_id)` im already-set-Pfad gelöst. |
| 2026-04-27 | Phase 2.1+2.2 | Bestandsaufnahme der Konsumenten **vor** dem Refactor (8 Patterns × Production + Tests via `Select-String`) hat klar gezeigt, wie eng `models.py` und `store.py` gekoppelt sind. Lesson: Bei Refactor mehrerer Module zuerst eine Cross-File-Pattern-Suche machen, dann entscheiden ob Sub-Steps zusammenfließen müssen. Das hat hier den Plan-Schnitt 4 → 3 Commits getrieben. |
| 2026-04-27 | Phase 2.1+2.2 | SQL-Generierung aus Spaltenliste statt hardgecodet skaliert besser bei wachsenden Tabellen (49 Spalten). Trade-off: kleine Indirection beim Lesen, aber die 49-Spalten-INSERT händisch zu pflegen ist kein realistischer Maintainability-Pfad. |
| 2026-04-27 | Phase 2.1+2.2 | `frozen=True` bleibt unproblematisch trotz `runtime_status`-Mutationen, weil die Mutation ausschließlich auf SQL-Ebene stattfindet. Das Dataclass ist ein Read-Only-Snapshot. Pre-Refactor-Verifikation hat das bestätigt. Concept §4.1 kann hier 1:1 übernommen werden. |
| 2026-04-27 | Phase 2.3 | Reduzierte Auto-Backup-Strategie ist sauberer als 1:1-Übernahme: Provenance-Spalten + `last_updated` decken INSERT/UPDATE-Recovery ab; Phase-0-`VACUUM-INTO` deckt strukturelle Eingriffe ab; explizites Pre-Backup nur wo es wirklich destruktiv ist (`import` mit `clear_first`, `delete-instance`). Spart Backup-Flut und Code, ohne Sicherheit zu verlieren. |
| 2026-04-27 | Phase 2.3 | Pydantic-Validatoren lokal im Modul (Concept-konform §4.3) ist YAGNI-konform: 6 Regeln, ~150 Zeilen — kein eigenes `validation.py` nötig. Falls > 150 Zeilen werden: trivialer Später-Refactor. Gleicher Pattern wie Pumps haben gezeigt: kleine Module mit klarer Verantwortung schlagen vorgezogene Modularisierung. |
| 2026-04-27 | Phase 2.3 | Cross-DB FK über Duck-Typing (`mk_store: Any = None`) statt hartem Import vermeidet zirkuläre Abhängigkeiten zwischen EC und MK. Erlaubt Tooling-Tests ohne MK-Setup; CLI nutzt es bewusst nicht (Operator-Vertrauen); M² wird später MKStore mitbringen. Optional-Pattern statt Pflicht-Dependency ist hier richtige Architektur. |
| 2026-04-27 | Phase 2.3 | Spec-Generator-Stilllegung (`NotImplementedError`) ist ehrlicher als ein Half-Baked-Refactor: die Datenmodell-Frage für `overridables`/`exec_template`/`expansion`/`metadata` gehört nach Phase 3.7 mit Concept-Update, nicht in 2.3 als Beifang. Helper bleiben für spätere Wiederverwendung erhalten. |
| 2026-04-27 | Phase 2.4-Vorbereitung | Vor Code-Änderungen einen Diagnose-Pytest-Lauf machen ist Pflicht. Hat sofort gezeigt: nicht 200 kaputte Tests, sondern 4 Collection-Errors — deutlich schlankere Reparaturlage als befürchtet. Plus: hat `migrate.py` als fünften Production-Code-Bruchpunkt aufgedeckt, der bei reinem Test-Fokus übersehen worden wäre. Diagnose-Lauf ist in Big-Bang-Refactor-Branches kein Luxus. |
| 2026-04-27 | Phase 2.4 | `_seed_models()`-Pattern in jedem Test-File (statt zentraler conftest.py) ist hier richtig: kein Test-File-File-Coupling, jeder Test-Block bringt seine eigenen FK-Targets mit, INSERT OR IGNORE macht es idempotent. Konvention bleibt bis Phase 5.2 gültig (DROP TABLE models). |
| 2026-04-27 | Phase 2.4 | Pydantic `extra="forbid"` ist Schema-Validation, nicht Authorization. `runtime_status` MUSS in InstanceWriteModel sein für add/import-Pfade (volle Zeile validiert), aber tooling.update_instance() filtert es **eine Schicht höher** raus. Saubere Schichttrennung: Pydantic = Schema, Tooling = Operation-Authorization. |
| 2026-04-27 | Phase 2.4 | 32-fails-mit-identischer-Ursache ist KEIN 32-fails-Diagnose-Aufwand. Erste Frage: "was haben sie gemeinsam?" Hier alle FK-IntegrityErrors auf models. Zweite Iteration: 16 fails alle mit `runtime_status extra_forbidden`. Dritte Iteration: 1 fail. Iterativer Diagnose-Loop schlägt big-bang-Test-Rewrite. |
| 2026-04-27 | Phase 3 Planung | Charter §3.2 transitional clause war komplexer als nötig. Ein-Operator-Realität rechtfertigt einfachere Handarbeit-Variante (Spec-YAMLs auf Spark manuell wie Skripte). BL-050 vereint Skript- und Spec-YAML-Generator in einem Pass — Räumt beides gemeinsam auf, statt `spec_generator.py` jetzt zu reanimieren und in 3 Monaten erneut anzufassen. Saubere Delegation über Concept v0.3 + Charter v0.7.6 + BacklogMaster v0.24.0. |
| 2026-04-27 | Bootstrap | Pytest collection-error bei kombiniertem Lauf von `Gepetto/EC/registry/tests` + `Gepetto/EC/registry/data_pumps/tests` zeigt 31 passed, 182 errors. Getrennt: 141 + 72 = 213 grün. Vermutete Ursache: conftest- oder Fixture-Namespace-Kollision zwischen den beiden Verzeichnissen. Nicht-blockierend für Phase 3. Carry-out: in Phase 4.1 (Full-Suite) über `--import-mode=importlib` oder gemeinsamen conftest lösen. |

| 2026-04-27 | Phase 3.1+3.2 | `display_name`-NOT-NULL in legacy `models`-Tabelle ist ein versteckter Bug-Vector für Test-Fixtures: `INSERT OR IGNORE` schluckt NOT-NULL-Constraints — die Tabelle bleibt leer und der eigentliche FK-Insert auf `runtime_instances.model_id` schlägt fehl. Phase-2.4-Pattern muss `display_name` mit-seeden. Bei Test-Drift `_seed_models()` immer `model_id`, `display_name`, `registered_at` übergeben. |
| 2026-04-27 | Phase 3.1+3.2 | Wenn der erste Pytest-Trace nicht ausreicht, ist der direkte nächste Reflex `pytest <ein-test> -v --tb=long`, **nicht** Schema-Archaeologie. Schema-Tabellen-Inspektion ist drei Tool-Calls teurer und liefert nicht den Beweis welche `model_id` welcher Test einfügt. |
| 2026-04-27 | Phase 3.1+3.2 | YAML-Retirement über Code-Pfad-Abschneidung statt Datei-Löschung: `worker_governance.yaml` lebt noch im Repo, aber kein M²-Code liest sie mehr. Phase-5.3-`git rm` wird symbolisch. Saubere Trennung: Code-Pfade in 3.1 abschneiden, File-Deletion erst in Phase 5 nach Smoke. |
| 2026-04-27 | Phase 3.1+3.2 | Mock-Store als Context-Manager (`__enter__` / `__exit__`) ist das richtige Mock-Pattern für `with RegistryStore() as s:`-Aufrufe in M²-Endpoints. Direkt `mock_store_cls.return_value = MagicMock()` reicht nicht — der Test bekommt dann ein Mock für den Context-Manager statt für den Store. |
| 2026-04-27 | Phase 3.1+3.2 | Plan-Trennung 3.1 (Code) und 3.2 (Tests) als Convention bewusst aufgegeben: zwei aufeinanderfolgende sub-step-commits wären nur künstlich getrennt, weil M²-Tests gegen den geänderten Code laufen müssen — ein Code-Only-Commit wäre Pytest-rot. Big-Bang-Branch-Konvention: kein roter Zwischenzustand in der Suite, ein Commit für kohärente Sub-Step-Bündel. |
| 2026-04-27 | Phase 3.3+3.4 | File-Read vor Refactor liefert die ehrliche Aufwandsschätzung. Pattern-Scan hätte einen 600-Zeilen-Rewrite vermuten lassen; volles Lesen zeigte: Test-Architektur tragfähig, nur Datenmodell-Layer tot. Helper-Refactor (~15 Zeilen) statt Komplett-Rewrite. Lehre: Pattern-Scan-Trefferzahl ≠ Rewrite-Aufwand. |
| 2026-04-27 | Phase 3.3+3.4 | `edit_file` hat schwankende Match-Zuverlässigkeit bei mehrzeiligen Blöcken mit Sonderzeichen (Em-Dash, Kommentar-Endmarker). Kleinere Edit-Häppchen (3–5 Zeilen Match) sind zuverlässiger als ein großer Block. Bei Fehlschlag des großen Edits: zerlegen statt mit Whitespace experimentieren. |
| 2026-04-27 | Phase 3.3+3.4 | Test-Helper-Default `kw.setdefault("model_display_name", model_id)` ist ein sauberer Drift-Absorber: Tests, die `model_display_name` explizit setzen, bleiben unberührt; Tests, die es nicht brauchen, bekommen einen sinnvollen Stub statt NULL. Pattern übertragbar auf andere denormalisierte Felder. |
| 2026-04-27 | Phase 4.1.1 | Mock-Pattern hängt vom Konsumenten-Code ab. `with RegistryStore() as s: s.foo()` braucht zweischichtiges CM-Wrapping (äußerer CM-Mock → `__enter__` returnt inneren Store-Mock mit Methoden), wie in `test_worker_discovery.py` aus 3.1+3.2 etabliert. **Aber:** `store = _get_fresh_store(); with store: store.foo()` (kein `as`-Binding) braucht **einschichtiges** Mock — ein einziges Objekt, das gleichzeitig die Store-Methoden trägt und CM ist. Bei Pattern-Übernahme aus einem anderen Test-File **erst die Konsumenten-Bindung im Production-Code prüfen**, nicht das Pattern blind kopieren. Symptom bei falschem Mock: 404 (Test wird auf einer leeren Mock-Rückgabe ausgeführt, weil die Methoden-Stubs auf den falschen Mock-Layer gelegt wurden). |
| 2026-04-27 | Phase 4.1 | Naive Test-Count-Erwartung skaliert nicht mit dem realen Coverage-Stand. Phase-4.1-Lauf produzierte 1116 statt erwarteter ~545+ — mehr als doppelt so viele Tests wie aus 532 + reanimierte 13 abgeleitet. Differenz kommt aus den für Phase-3-Gate nicht erfassten Subdirs (`config/tests`, `EC/file_service`, `EC/caddy`, `persistence/tests`, weitere EC-Subdirs). Lehre: für Phase-Gates breite Pfad-Argumente vermerken (`Gepetto/EC` statt `Gepetto/EC/registry`), oder den Test-Count nicht aufaddieren — das Pattern "hier sollten X Tests dazukommen" ist nicht kalibriert wenn Pytest rekursiv collected. |
| 2026-04-27 | Phase 4.1 | Phase-2.4-Conftest-Carry-out hat sich von selbst aufgelöst. Der vermutete Namespace-Konflikt zwischen `EC/registry/tests` und `EC/registry/data_pumps/tests` (181 Collection-Errors damals) trat im Phase-4.1-Lauf nicht auf. Kein `--import-mode=importlib` nötig. Lehre: Nicht jeder dokumentierte Carry-out muss aktiv adressiert werden — manche sind durch zwischenliegende Cleanups schon repariert. Beim Phase-Wechsel **erst den Lauf machen**, dann Carry-outs nur abarbeiten wenn sie wirklich noch beobachtbar sind. |
| 2026-04-27 | Phase 4.2 | Doku-Strings über retired Symbole sind in Gepetto-Größe nicht erwünscht. "X retired", "Y is gone" gehören ins Git-Log und in BacklogMaster, nicht in Source-Files. Bei Refactor-Sweeps direkt mitlöschen, nicht als "Drift-Dokumentation" rechtfertigen. Ein-Operator-Projekte profitieren von dieser Strenge mehr als Multi-Contributor-Projekte. |
| 2026-04-27 | Phase 4.2 | Field-Rename ist nie nur eine Stelle. Bundle-`display_name` → `model_display_name` betraf 4 Production-Files + 7 Test-Files. Cluster-Analyse via Smoke-Output (49 Failures durch eine Ursache, nicht 49 Probleme) identifiziert sie alle zuverlässig. Pattern-Edit für ein einzelnes Symptom-Cluster schlägt File-by-File-Rewrite. |
| 2026-04-27 | Phase 4.2 | Pattern-Sweep mit Filter-Kette gewinnt Genauigkeit pro Iteration. Erst minimaler Filter (`Select-String 'PATTERN'`), dann Backup-/Z_Archiv-/pytest_cache-Filter ergänzen wenn Output zu lang wird. Nicht alle Filter vorab spekulieren — erste-Lauf-Trefferzahl bestimmt was gefiltert werden muss. |
| 2026-04-27 | Phase 4.2 | Vor jedem Sweep-Edit Klassifikation: "Ist das Drift oder legitim?" 13 `display_name`-Treffer hatten 12 legitime Quellen (MK-Clients, CLI argparse, Router-DTO) und 1 Drift-Cluster. Ohne Klassifikation wären 12 falsche Edits passiert. Schritt-Reihenfolge: Sweep → Klassifikation → Edit — nicht Sweep → Edit. |
| 2026-04-27 | Phase 4.2 | Field-Sweep ohne Triggering-Quelle ist Artefakt-only-Arbeit. BL-047 (FP4 → NVFP4) durfte nicht als Python/MD-Sweep gestartet werden, weil die Spark-TRT-Spec-YAMLs die Quelle der Identifier sind. Wenn die Quelle unmigriert bleibt, driftet jedes nachgelagerte Artefakt zurück. Lehre: Vor Identifier-Sweeps die **Source-of-Truth-Kette** bis zur Wurzel verfolgen — wenn die Wurzel woanders liegt, dort starten oder das Ganze als separates WP delegieren. |
| 2026-04-27 | Phase 4.2 | Wire-Inkonsistenz zwischen Bundle-Wire und UI-Wire ist akzeptabel, wenn jede Wire intern konsistent ist und der Verifikationspfad für eine Vereinheitlichung schwach ist. Der UI-Wire-Rename-Vorschlag scheiterte an: kein Pytest für JS, nur UI-Klick-Smoke. Lehre: "alle alten Dinge raus" ist Default-Anweisung, aber bei fehlendem Verifikationspfad gilt Konservativität — lieber post-Smoke entscheiden als blind editieren. |
| 2026-04-28 | Phase 4.3 | **Live-Smoke deckt Drift auf, den Pytest-Coverage strukturell nicht erfassen kann.** 1114 Tests grün bedeutete "Backend statisch korrekt verdrahtet", nicht "Live-System funktional komplett". Drei UI-Schicht-Drifts wurden nur durch das laufende System sichtbar: (a) GovernanceTab-Header-Drift (`X-Client-Id` nicht oder falsch gesendet), (b) Chat-Request-Param-Drift (`runtime` fehlt), (c) MCP-Konfig-Drift (`claude_desktop` als Slot-ID). Lehre: UI-Schicht (kein Pytest) und externe Konfig-Files (Claude-Desktop-Konfig) sind Pytest-blind. Big-Bang-Migrationen, die Identifier-Schemas ändern, müssen in der Plan-Phase explizit eine **UI-Schicht-Sweep-Liste** und eine **externe-Konfig-Sweep-Liste** mitführen. |
| 2026-04-28 | Phase 4.3 | **Diagnose-Reflex: Live-Symptom → Tracer-Call gegen Backend, nicht Code-Inspektion.** Beim 403 auf `/ops/pending` war die richtige nächste Frage "funktioniert der Endpoint mit korrektem Header?" — ein einziger curl-Call mit `-H "X-Client-Id: internal_0"` hat sofort gezeigt, dass Backend sauber ist und Drift in der UI-Schicht sitzt. Falsche Reflexe wären gewesen: S1-Authorization-Code lesen, MK-DB-Schema vermuten, Slice-1-Cleanup-Reread. Tracer-Call vor Code-Inspektion spart Token und liefert präziseren Befund. |
| 2026-04-28 | Phase 4.3 | **Operator-Position: "Wir schließen den BL-046 nicht mit einem kaputten System."** Smoke-Verdict ist nicht nur Compliance-Check, sondern Substanz-Check. Ein FAIL bei UI-Smoke 3 + 5 bedeutet: User-Pfad ist defekt. Das ist nicht "separates Backlog-Item für später", sondern Phase-4.3-Carry-out. Phase 5 (Merge) blockiert. Lehre: Bei Smoke-Auswertung nicht das Pflicht-PASS-Kriterium aufweichen, weil es bequem wäre — das System muss mindestens auf dem Vor-Branch-Niveau funktionieren, sonst ist der Branch nicht mergebar. |

**End of Tracker.**
