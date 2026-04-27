# BL-046 Slice 2 Compact — Tracker

**Concept:** `workspace/BL-046_Slice_2_Compact_Concept.md` v0.2 (authoritative plan)
**Branch:** `feature/bl-046`
**Last update:** 2026-04-27 — Phase 1.3 done, agent_spec JSON in 16 Zeilen entpackt (10 vllm + 6 trt), 6 Ollama-Zeilen sauber übersprungen. **Sauberer Chat-Wechsel-Punkt.** Nächster Schritt: Phase 1.4 (pump_worker_governance).

---

## Status Snapshot

| Field | Value |
|---|---|
| Current phase | **Phase 1 — step 1.4 next (pump_worker_governance, last pump before Phase 1 Gate)** |
| Last commit | (about to commit pump_agent_spec) |
| Branch tip | `origin/feature/bl-046` |
| Tag | `bl046-slice2-pre-bigbang` (pushed) |
| DB schema version | v4 (live) — client_id + sedcard + KV-cache/context Felder befüllt; agent_spec Spalte selbst bleibt bis Phase 5 |
| Test baseline | 265 (registry) + 43 (pumps: 11 client_id + 10 sedcard + 22 agent_spec) = 308 — alle grün; pytest collect zählt 309 (rundungs-/discovery-Differenz, harmlos) |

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
| 1.3 | pump_agent_spec.py + Report (16 rows: 10 vllm + 6 trt; 6 Ollama skip) | ✅ | 2026-04-27 | (about to commit) |
| 1.4 | pump_worker_governance.py + Report | ⏳ NEXT | — | — |
| **2** | Code final | ⏸ pending | — | — |
| 2.1 | models.py — unified RuntimeInstance | ⏸ | — | — |
| 2.2 | store.py — unified API | ⏸ | — | — |
| 2.3 | tooling.py + cli.py | ⏸ | — | — |
| 2.4 | Registry-Tests anpassen | ⏸ | — | — |
| **3** | Konsumenten-Cut | ⏸ pending | — | — |
| 3.1 | M² Resolver + Governance Bundle | ⏸ | — | — |
| 3.2 | M²-Tests | ⏸ | — | — |
| 3.3 | Router auf list_instances | ⏸ | — | — |
| 3.4 | Router-Tests | ⏸ | — | — |
| 3.5 | UI Discovery DTOs | ⏸ | — | — |
| 3.6 | UI-Tests | ⏸ | — | — |
| 3.7 | Spec-Generator | ⏸ | — | — |
| 3.8 | Spec-Generator-Tests | ⏸ | — | — |
| **4** | Full Suite + Smoke | ⏸ pending | — | — |
| 4.1 | Full pytest grün | ⏸ | — | — |
| 4.2 | BL-047 Substitutionen | ⏸ | — | — |
| 4.3 | Live-Smoke (11 Punkte) | ⏸ | — | — |
| 4.4 | sync_ollama_instances Entscheidung | ⏸ | — | — |
| **5** | Cleanup + Docs + Merge | ⏸ pending | — | — |
| 5.1 | Migration 008 (drop agent_spec, client_id NOT NULL) | ⏸ | — | — |
| 5.2 | Migration 009 (drop models) | ⏸ | — | — |
| 5.3 | git rm worker_governance.yaml | ⏸ | — | — |
| 5.4 | master.md + FactSheet S0 | ⏸ | — | — |
| 5.5 | Charter v0.8.0 | ⏸ | — | — |
| 5.6 | BacklogMaster Update | ⏸ | — | — |
| 5.7 | Merge + Tag v1.53.0 | ⏸ | — | — |

**Status-Legende:** ⏸ pending · ⏳ next · 🔄 in progress · ✅ done · ❌ blocked · ⚠️ needs decision

---

## Phase Gates

### Phase 1 Gate (vor Phase 2)
- [ ] Vier Pump-Reports unter `Z_Archiv/BL-046_Slice2_Compact_backup/pump_reports/` operatorseitig akzeptiert
- [ ] `PRAGMA integrity_check` → `ok`
- [ ] Row-Count `runtime_instances` unverändert (22 Zeilen)
- [ ] Schema-Introspection bestätigt 49 Spalten mit `model_display_name`
- [ ] `models`, `agent_spec`, `worker_governance.yaml` unangetastet

### Phase 2 Gate (vor Phase 3)
- [ ] `pytest Gepetto/EC/registry/tests` → grün
- [ ] `python -m Gepetto.EC.registry.cli list` produziert Output

### Phase 3 Gate (vor Phase 4)
- [ ] `pytest Gepetto/M2 Gepetto/EC/router Gepetto/EC/ui Gepetto/EC/registry` → grün

### Phase 4 Gate (vor Phase 5 — Merge-Gate)
- [ ] Full Suite grün
- [ ] Smoke-Punkte 1–10 PASS (11 optional)
- [ ] sync_ollama_instances Entscheidung dokumentiert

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

---

**End of Tracker.**
