# WP BL-032 AP-c1 Konzept — S0-Consumer auf `profile_alias`

**Version:** v1.1.0 (Revision: AP-c1 absorbiert UI + Router, Live-DoD ans Ende)
**Datum:** 2026-04-20
**Parent WP:** `workspace/WP_BL-032.md` v1.2.1 §3 AP-c1
**Vorgänger:** v1.0.0 (APPROVED 2026-04-19)
**Status:** APPROVED — Mirko direct-approval (Triangle skipped, siehe §11)
**Branch:** `feature/bl-032-source-of-truth` (c1a + c1b + c1c + bootstrap-fix committed)

---

## 0. Changelog

### v1.0.0 → v1.1.0 (2026-04-20, Chat 10 discovery)

Grund für die Revision: Chat 10 hat beim Versuch der Live-DoD gemerkt, dass v1.0.0 eine Annahme hatte, die bei der Ausführung nicht haltbar war — "Migrations-Switch-fertig → Live-DoD möglich". Tatsächlich setzt Live-DoD einen komplett migrierten Stack voraus, und AP-c2 (UI) + AP-c3 (Router) sind in v1.0.0 als "separat, parallel zu c1" deklariert. Ergebnis: halb migrierter Stack, S2 Router crasht beim Startup, Chat-Pfade nicht live testbar.

Die Umstellung ist **operational**, nicht architektonisch. Die Ziel-Architektur (§3) bleibt vollständig wie in v1.0.0. Geändert wird die **Reihenfolge** der Umsetzung und der **Scope** von AP-c1.

| # | Änderung | Motivation |
|---|---|---|
| R-1 | AP-c1 absorbiert AP-c2 (UI) und AP-c3 (Router) als c1d + c1e | Kein semi-migrierter Stack; Debugging auf halbem Fundament ist Zeitverschwendung |
| R-2 | Live-DoD (war c1c) verschiebt sich nach hinten als c1f; Test-Migration (was c1c war) als c1c isoliert | Live-DoD braucht kompletten Stack. Test-Migration war das einzig Sinnvolle was in halbem Zustand machbar war |
| R-3 | c1a/c1b/c1c behalten ihre Commit-Messages; Erweiterung ist c1d/c1e/c1f | History-Kontinuität |
| R-4 | §2 erweitert um §2.5 Router-IST + §2.6 UI-IST | Vollständiges Breakage-Inventar nun transparent |
| R-5 | Bootstrap-Fix (`bootstrap.py count_models → count_profiles`) als "discovered issue" dokumentiert; bereits committed | AP-a2-Fallout, kein c1-Design, aber Blocker für Stack-Startup |
| R-6 | §8 Testing Checklist neu strukturiert: "Static DoD" (Tests grün) + "Live DoD" (Smokes) — beide am c1-Ende verifiziert | Klarere Trennung, weniger Mehrdeutigkeit |
| R-7 | Triangle Review für v1.1.0 **skipped** — Mirko direct-approves | Struktur-Änderung ohne Design-Invarianz-Änderung. Siehe §11 |

### v0.2.0 → v1.0.0 (Triangle R2)

*(unchanged, siehe v1.0.0 für Details)*

### v0.1.0 → v0.2.0 (Triangle R1)

*(unchanged, siehe v1.0.0 für Details)*

---

## 1. Kontext

AP-c1 ist der **Full Consumer Migration Sprint** nach der Big-Bang-Schema-Migration in AP-a2. Seit AP-a2 sind `worker_governance.yaml`-Joins auf `model_id` und `InstanceWithModel`-Signaturen in allen Consumern strukturell kaputt. M² und S5 sind seit c1a/c1b migriert. S2 Router und UI waren in v1.0.0 als AP-c3 / AP-c2 separat — das hat sich als nicht-praktikabel erwiesen (siehe §0 R-1).

AP-c1 hat nun gemäß dieser Revision einen vierfachen DoD:
1. **Static DoD:** Alle Unit- und Integration-Tests grün auf allen migrierten Komponenten (M² + S5 + Router).
2. **Worker-Pfad live:** Client `spark_llm` → M² → S5 → vLLM, Green-Path und Deny-Path (worker_authorized=false).
3. **Chat-Pfad live:** Client → M² → S2 → Endpoint, Ollama und Heavy.
4. **Audit-Felder:** `profile_alias` + `model_handle` als Kontext in 5 Spot-Checked Audit-Zeilen.

Scope-Grenze: **Cleanup-APs** (`worker_governance.yaml` delete = c5, `migrate.py` prune = c7) bleiben **explizit nicht Teil von c1**. c4 (execution_profiles delete) ist bereits leer — Dateien wurden in c1b physisch gelöscht. AP-c1 macht den inhaltlichen Switch für alle Consumer plus Live-Verify; c5/c7 räumen danach die toten Dateien ab.

---

## 2. IST-Analyse (Breakage-Inventar)

### 2.1 M² — DONE (c1a)

*Siehe v1.0.0 §2.1. Komplett migriert in c1a-Commit `7013da0`. Test-Baseline 182 passed, keine Regression.*

### 2.2 S5 — DONE (c1b)

*Siehe v1.0.0 §2.2. Komplett migriert in c1b-Commit `c0241aa`. Test-Baseline 163 passed, keine Regression.*

### 2.3 M² + S5 Tests — DONE (c1a für M², c1b für S5, c1c für Integration)

*Siehe v1.0.0 §2.3. Plus c1c-Commit `test(workerbee): migrate integration e2e to profile_alias (BL-032 AP-c1c.1)` (18 Tests, alle grün).*

### 2.4 Was v2-bereit war und blieb

*Unverändert ggü. v1.0.0 §2.4.*

### 2.5 S2 Router — bricht in 3 Bereichen (neu in v1.1.0)

| Stelle | Aktueller Code | v2-Status |
|---|---|---|
| `router/config/runtimes_loader.py:165` | `store.list_instances_with_models()` | Methode existiert nicht mehr — heißt jetzt `list_instances_with_profiles()` |
| `runtimes_loader.py:212` | `OllamaModelConfig(id=inst.model_id, …)` | `model_id` entfällt auf `InstanceWithProfile`; neu: `model_handle` |
| `runtimes_loader.py:254` | Docstring "InstanceWithModel" | Stale reference |
| `runtimes_loader.py:279` | `id=inst.runtime_profile_id` | `runtime_profile_id` entfällt; neu: `profile_alias` |
| `runtimes_loader.py:282` | `model_name=inst.model_id` | Siehe oben |
| `runtimes_loader.py:300` | `inst.runtime_profile_id, e` (log) | Siehe oben |
| `router/core/runtime_manager.py:151,250` | `runtime_profile_id`, `list_instances_with_models()` | Siehe oben |

**Zusätzlich unbekannt (muss zu Beginn von c1d verifiziert werden):**
- `inst.health_url`, `inst.container_name`, `inst.start_script`, `inst.stop_script`, `inst.warmup_prompt/max_tokens/timeout_sec`, `inst.max_seq_len`, `inst.capabilities` (als JSON-String) — wurden in v1 von `_instance_to_profile()` gelesen. Ob und wie diese auf `InstanceWithProfile` abgebildet sind, klärt §6.3 c1d-Step 0.

### 2.6 UI — bricht in 4 Files (neu in v1.1.0)

| Datei | Stellen | Typ |
|---|---|---|
| `ui/js/services/m2-client.js` | Z. 35 (docstring), Z. 59 (`body.model_id = modelId`), Z. 91 (docstring) | **Request-Payload zu M²** — Hard-Break wenn nicht migriert (M² 422) |
| `ui/js/panels/chat-view-worker.js` | Z. 134, 202 | Display von Worker-Result (`result.model_id`) |
| `ui/js/panels/chat-view.js` | Z. 278, 285, 288 | Resolution-Logik `runtime_profile_id → model_id` für Chat-Header |
| `ui/js/panels/runtime-launch-panel.js` | Z. 87, 890, 897, 901 | `model_id`-Keying + Resolution in Profile-Karten |

**Grep-Evidenz:** 11 `model_id`-Refs gesamt, 0 `profile_alias`-Refs. UI ist komplett pre-c1a.

**Feld-Mapping-Strategie für UI (c1e):**
- `model_id` → `model_handle` (JavaScript-seitig umschlüsseln; M² sendet das im `/api/profiles`-Response und in `/execute`-Result)
- `runtime_profile_id` → `profile_alias`
- Alle UI-Features die "Canonical Model ID" bezeichnen sind konzeptuell `profile_alias` (Primary) + `model_handle` (HF-Kontext) — UI muss entscheiden welcher Kontext welcher ist

### 2.7 Discovered Infrastructure Issues (gefunden in Chat 10)

| # | Issue | Status | Fix |
|---|---|---|---|
| 1 | `pytest-current`-Symlink-Bug auf Windows + Python 3.14 verursacht `PermissionError` beim Cleanup | Umgehen via `--basetemp=C:\Temp\pytest-gepetto` | Ops-Dokumentation — master.md §3 könnte ergänzt werden (nicht Teil von c1) |
| 2 | `registry/bootstrap.py` ruft `count_models()` — gibt auf v2-DB 0 zurück → Fatal-Fail bei `Start_Gepetto_Workbench.ps1` | Fix committed: `count_models` → `count_profiles` | Commit `fix(registry): bootstrap check uses count_profiles post-AP-a2 (BL-032)` — bereits auf Branch |

---

## 3. Ziel-Architektur nach AP-c1

*Unverändert ggü. v1.0.0. §3.1 Dreifaches AND, §3.2 ExecuteRequest, §3.3 S5 /run-Payload, §3.4 GovernanceBundle-ProfileInfo, §3.5 S5 Execution-Profile-Quelle (Startup-Cache), §3.6 Temperature-Home, §3.7 Kontextlogik-Enum-Modell, §3.8 /api/profiles, §3.9 Audit-Logger-Schema, §3.10 RegistryStore-API, §3.11 Exklusiv-Slot-Semantik — alle wie v1.0.0.*

**Ergänzung v1.1.0:** Die Ziel-Architektur wird durch das Umschneiden der AP-Reihenfolge NICHT verändert. Was sich ändert ist lediglich der **Pfad** der Implementation.

---

## 4. Triangle Review Decisions (R1 RESOLVED in v0.2.0)

*Unverändert ggü. v1.0.0. Alle 7 Fragen beidseitig PASS.*

**v1.1.0-Anmerkung:** Die neu hinzugekommenen Arbeitsblöcke c1d (Router) und c1e (UI) fallen unter bereits entschiedene Prinzipien: Dreifach-AND (Q1), Hard-Break ohne `model_id`-Fallback (Q4), Test-Migrationsstrategie "migrate, not rewrite" (Q7). Keine neuen Design-Fragen.

---

## 5. Risiken & Fallbacks

Ergänzt um c1d/c1e-spezifische Risiken.

| # | Risiko | Wahrsch. | Impact | Fallback |
|---|---|---|---|---|
| 1 | S5-Cache stale nach `admin update-profile` | M | Niedrig | S5-Restart dokumentiert |
| 2 | `worker_policy.yaml temperature`-Struktur kollidiert | N | Niedrig | Additiv |
| 3 | ProfileInfo-Umbenennung bricht silent | M | Mittel | Linter |
| 4 | Dreifach-AND Edge-Case Ollama | N | Niedrig | §3.8 Defense-in-Depth |
| 5 | /api/profiles Schema bricht UI vor c1e | — | — | **Obsolet durch v1.1.0** (UI ist jetzt Teil von c1) |
| 6 | AP zu groß für einen Chat | M | Mittel | c1d, c1e, c1f je eigener Chat — Split auf Sub-APs bei Bedarf |
| 7 | `get_running_heavy_instance` Signatur v2-inkompat | — | — | **Gelöst in c1a** |
| 8 | Kontextlogik-Enum-Modell bricht Test-Fixtures | — | — | **Gelöst in c1b** |
| **9 (neu v1.1.0)** | `InstanceWithProfile` hat weniger Felder als `InstanceWithModel` — Router liest `health_url`, `container_name`, `warmup_*` etc. die evtl. weg sind | **H** | **H** | c1d Step 0 Pre-Check: Feld-Mapping dokumentieren. Falls Felder weg: auf `runtime.json` oder Profile-Skripte umleiten. Wenn umfangreich → c1d splittet |
| **10 (neu v1.1.0)** | UI-Migration hat keine Auto-Tests — Regressionen werden erst beim Live-Test sichtbar | **M** | Mittel | c1e-Verification ist manueller Browser-Test gegen 3 UI-Flows (Chat-Send, Profile-Badge, Worker-Card). Dokumentiert als UI-Smoke-Checklist |
| **11 (neu v1.1.0)** | Live-DoD (c1f) legt noch weitere AP-a2-Fallout-Bugs frei | M | Mittel | Pattern etabliert in Chat 10: separater Commit mit `fix(…): post-AP-a2 …`, nicht in c1-Commits vermengen. §2.7 wird fortgeschrieben |

---

## 6. Betroffene Dateien (Implementation-Checkliste)

### 6.1 M² (Block c1a) — ✅ DONE

*Alle Dateien gemäß v1.0.0 §6.1 migriert. Commit `7013da0`.*

### 6.2 S5 (Block c1b) — ✅ DONE

*Alle Dateien gemäß v1.0.0 §6.2 migriert. Commit `c0241aa`.*

### 6.2b Integration-Tests (Block c1c) — ✅ DONE

- `EC/workerbee/tests/integration/test_e2e.py` komplett neu (18 Tests grün)
- Commit `test(workerbee): migrate integration e2e to profile_alias (BL-032 AP-c1c.1)`

### 6.3 Router (Block c1d) — NEW, TO DO

**Pre-Check Step 0:** Feld-Mapping `InstanceWithProfile` vs. `InstanceWithModel`. Verifizieren welche v1-Felder (siehe §2.5) auf v2 abgebildet werden und wie. Analog zum c1a Step 0.

| Datei | Art der Änderung | Schätzung LOC |
|---|---|---|
| `EC/router/config/runtimes_loader.py` | `list_instances_with_models` → `list_instances_with_profiles`, `model_id` → `model_handle`, `runtime_profile_id` → `profile_alias`, `_instance_to_profile` Feld-Mapping überarbeiten | ~40 changed |
| `EC/router/core/runtime_manager.py` | Gleiches Pattern an 2 Stellen (Z. 151, 250) | ~10 changed |
| `EC/router/tests/test_s2_registry.py` | Tests verwenden alte `Model`-Klasse + `add_model` + `runtime_profile_id`/`model_id` — **komplett neu** analog Pattern in `M2/tests/test_execution_router.py` (c1a) | ~100 changed |
| Ggf. weitere Router-Tests | Break-Audit zu Beginn von c1d | TBD |

**Zwischensumme c1d:** ~150 LOC. Commit: `feat(router): migrate to profile_alias-based config loader (BL-032 AP-c1d)`

### 6.4 UI (Block c1e) — NEW, TO DO

**Pre-Check Step 0:** `/api/profiles`-Response-Schema bestätigen (post-c1a), Feldnamen die die UI jetzt konsumieren soll verifizieren (`profile_alias`, `model_handle`, `model_alias`, `worker_ready`, `capabilities`, `context_allowed` siehe v1.0.0 §3.8).

| Datei | Art der Änderung | Schätzung LOC |
|---|---|---|
| `EC/ui/js/services/m2-client.js` | Z. 59: POST body `model_id: modelId` → `profile_alias: profileAlias`. Docstrings (Z. 35, 91) aktualisieren | ~15 changed |
| `EC/ui/js/panels/chat-view-worker.js` | Z. 134, 202: `result.model_id` → `result.model_handle` (Display) | ~10 changed |
| `EC/ui/js/panels/chat-view.js` | Z. 278-288: Resolution-Logik umbauen; `active_profile_id`/`profile_id` aus `lastStatus` ist vermutlich schon `profile_alias` | ~30 changed |
| `EC/ui/js/panels/runtime-launch-panel.js` | Z. 87, 890-901: `unifiedProfiles` keyed by `profile_alias` statt `model_id`; `getWorkerInfo()` angepasst | ~50 changed |
| Ggf. weitere Panel-Files | Grep-Scan am c1e-Anfang | TBD |

**Zwischensumme c1e:** ~100-150 LOC. Verifikation manuell: Browser-DevTools, 3-Flow-Smoke (Chat, Badge, Worker-Card). Commit: `feat(ui): migrate client-side to profile_alias (BL-032 AP-c1e)`

### 6.5 Live-DoD (Block c1f) — NEW, TO DO

Keine Code-Änderungen. Durchführung der 5 Smokes + Audit-Spot-Check gemäß §8. Danach Commit: `verify(e2e): AP-c1 live DoD on full stack (BL-032 AP-c1f)`.

### 6.6 Bootstrap-Fix — ✅ DONE (discovered)

- `EC/registry/bootstrap.py` — `count_models` → `count_profiles` (3 Zeilen)
- Commit `fix(registry): bootstrap check uses count_profiles post-AP-a2 (BL-032)` — bereits auf Branch

### 6.7 Außerhalb Scope (bleiben für c5/c7)

- Physische Löschung `MK/policies/worker_governance.yaml` — AP-c5
- Legacy `EC/registry/migrate.py`-Cleanup — AP-c7

---

## 7. Implementation Order

### Gesamtsequenz

```
c1a (M²)            DONE  ─ commit 7013da0
c1b (S5)            DONE  ─ commit c0241aa
c1c (Tests Integ)   DONE  ─ commit test(workerbee): … c1c.1
BOOTSTRAP-FIX       DONE  ─ commit fix(registry): count_profiles
c1d (Router)        TODO  ◄── hier geht's weiter
c1e (UI)            TODO
c1f (Live-DoD)      TODO
c5 / c7 (Cleanup)   later, separate APs
```

### Block c1d — Router-Migration (NEXT)

**Step 0 (PRE-CHECK):** `InstanceWithProfile` Feld-Inventar vs. aktuelle Nutzung in `runtimes_loader.py` + `runtime_manager.py`. Liefert entweder (a) klares Mapping oder (b) Liste toter v1-Felder mit Umleitungsstrategie.

1. `runtimes_loader.py` Rewrite: Methoden-Umbenennung + Feld-Mapping
2. `runtime_manager.py` Rewrite: 2 Stellen analog
3. `test_s2_registry.py` komplett neu (Pattern aus `M2/tests/test_execution_router.py`)
4. Ggf. weitere betroffene Router-Tests migrieren
5. Unit-Tests grün (Router-Baseline vor c1d evaluieren + danach verifizieren — keine Regression in Registry-Tests oder anderen)
6. **Commit:** `feat(router): migrate to profile_alias-based config loader (BL-032 AP-c1d)`

### Block c1e — UI-Migration

**Step 0 (PRE-CHECK):** `curl http://127.0.0.1:8200/api/profiles` gegen laufenden M² (Router muss für das nicht laufen!), Response-Schema inspizieren, Feldnamen für UI-Umstellung fixieren.

1. `m2-client.js` Rewrite: Request-Payload `profile_alias` statt `model_id`
2. `chat-view-worker.js`: Display auf `model_handle`
3. `chat-view.js`: Resolution-Logik auf `profile_alias`
4. `runtime-launch-panel.js`: Keying + getWorkerInfo-API
5. Manual Browser-Smoke (3 Flows): Chat-Send, Profile-Badge-Anzeige, Worker-Result-Card
6. **Commit:** `feat(ui): migrate client-side to profile_alias (BL-032 AP-c1e)`

### Block c1f — Live-DoD (5 Smokes + Audit + Close)

**Voraussetzung:** c1d + c1e durch. Kompletter Stack startet fehlerfrei (`Start_Gepetto_Workbench.ps1 -NoBrowser` läuft durch; alle 5 Health-Endpoints 200).

1. Worker-Green: `spark_llm` + worker-capable Profil → S5 → vLLM. HTTP 200, `final_answer` vorhanden, `total_tool_calls >= 1`.
2. Worker-Deny: `claude_desktop` (worker_authorized=false) + gleiches Profil → Graceful Degradation zu S2 Chat.
3. Chat-Heavy: Profil `worker_capable=false` → S2 Heavy.
4. Chat-Ollama: Ollama-Profil → S2 forward_to_s2_ollama.
5. Context-Not-Allowed: `context_requested=10000` bei `allowed=[2048,8192,32768]` → HTTP 400 `context_not_allowed`.
6. Audit-Spot-Check: 5 Zeilen mit `profile_alias` + `model_handle` non-null.
7. master.md §6 "Current Ops" Update: AP-c1 als Ganzes complete.
8. **Commit:** `verify(e2e): AP-c1 live DoD on full stack (BL-032 AP-c1f)`

---

## 8. Testing Checklist

### 8.1 Static DoD (nach c1d + c1e)

- [x] M²-Unit-Tests grün (182) — c1a
- [x] S5-Unit-Tests grün (163) — c1b
- [x] Registry-Tests grün (339/341) — unchanged
- [x] Integration-Tests grün (18) — c1c
- [ ] Router-Unit-Tests grün — c1d
- [ ] UI: keine Auto-Tests — manueller Browser-Smoke dokumentiert

### 8.2 Stack-Start-DoD (nach c1d, vor c1f)

- [ ] `Start_Gepetto_Workbench.ps1 -NoBrowser` läuft fehlerfrei durch
- [ ] Alle 5 Health-Endpoints HTTP 200:
  - [ ] S1 Access (8100)
  - [ ] S2 Router (8000)
  - [ ] S5 Worker (8300)
  - [ ] M² (8200)
  - [ ] Caddy (8080)
- [ ] `/api/profiles` liefert 22 Profile mit `profile_alias` + `model_handle`-Feldern

### 8.3 Live DoD (c1f)

- [ ] Smoke Worker-Green — HTTP 200, `termination=final_answer`
- [ ] Smoke Worker-Deny — Graceful Degradation (keine 4xx)
- [ ] Smoke Chat-Heavy — S2 Heavy-Pfad
- [ ] Smoke Chat-Ollama — S2 Ollama-Pfad
- [ ] Smoke Context-Not-Allowed — HTTP 400 exakt spezifiziertes Error-Format
- [ ] Audit-Spot-Check: 5 Einträge, `profile_alias` + `model_handle` non-null, `correlation_id` propagiert

---

## 9. Handoff-Info

- **Vorgänger-Commit (vor c1):** `29b369b` (AP-b5 spec_generator)
- **Commits bis jetzt:** c1a `7013da0`, c1b `c0241aa`, c1c `<latest>`, bootstrap-fix `<latest>`, plus docs-ops updates
- **Erwartete Commits bis c1-Ende:** +3 (c1d, c1e, c1f) = insgesamt 6-7
- **Test-Baseline vor c1:** ~1109+ passed (Main), 339 (Registry)
- **Test-Baseline nach c1:** ~1130+ passed (Main), 339 (Registry), 18 (Integration), + Router-Tests vollständig
- **Nächster AP nach c1:** c5 (worker_governance.yaml delete) + c7 (migrate.py cleanup). Beide trivial und unabhängig.

---

## 10. Änderungen gegenüber WP §3 AP-c1 (normativ)

Dieses Konzept **erweitert und neu-schneidet** die WP-Beschreibung:

| # | WP §3 AP-c1 | Dieses Konzept v1.1.0 | Begründung |
|---|---|---|---|
| 1 | M² + S5 Migration, DoD 3-fach | Full Consumer Migration (M² + S5 + Router + UI), DoD 4-fach | v1.0.0-Reihenfolge in Chat 10 als nicht-praktikabel erkannt |
| 2 | "Audit loggt profile_alias, HF-Handle als Kontext" | Signatur-Umbau | Typ-System |
| 3 | — | ExecuteRequest: kein `model_id`-Fallback | §2.4 Big-Bang |
| 4 | — | AP-Splitting c1a/c1b/c1c/c1d/c1e/c1f | AP-Granularität + Token-Budget |
| 5 | — | Temperature in `worker_policy.yaml` | Q1 |
| 6 | "S5 In-Memory-Cache" | Startup-Cache | Q2 |
| 7 | "Validiert gegen profile.context_allowed" | Enum + Cross-Check | §3.7 |
| 8 | — | `ExecuteRequest.context_requested` | §3.7 |
| 9 | — | `worker_policy.yaml` um `defaults`-Sektion | Q1 |
| **10 (neu v1.1.0)** | — | **AP-c2 (UI) und AP-c3 (Router) sind Teile von AP-c1**, nicht parallele APs | Debugging-Reihenfolge |
| **11 (neu v1.1.0)** | — | Bootstrap-Fix `count_profiles` als Discovered-Issue dokumentiert | AP-a2-Fallout, stack-startup-blocker |

---

## 11. Prozess zum Go

1. ✅ Triangle R1 (v0.2.0) — beide PASS, 7 Fragen entschieden
2. ✅ Triangle R2 (v1.0.0) — beide PASS, finale Schärfungen integriert
3. ⏭️ **Triangle v1.1.0 — SKIPPED per Mirko-Direct-Approval**
   - Begründung: v1.1.0 ändert die **Reihenfolge** der APs und den **Scope** von c1 (Absorption von c2 + c3), keine **Design-Invarianten**. Alle Architektur-Entscheidungen aus v1.0.0 (§3, §4) bleiben unverändert. Triangle-Wert liegt in Design-Review, nicht in Ops-Planung. Ops-Dringlichkeit: "Stack aktuell nicht lauffähig" überwiegt Review-Overhead.
   - Mit Mirko-Approval: v1.1.0 wird direkt persistiert als `workspace/WP_BL-032_AP-c1_Concept.md` (überschreibt v1.0.0).
4. **Persist** v1.1.0 (Mirko approved → Claude schreibt, Mirko committed: `docs(workspace): revise WP_BL-032_AP-c1_Concept to v1.1.0`)
5. **Handoff Chat 10 → Chat 11** schreiben: Fokus c1d (Router).
6. **Implementation in neuen Chats** gemäß c1d → c1e → c1f.

---

**END OF CONCEPT v1.1.0 — APPROVED (Mirko direct, 2026-04-20)**
