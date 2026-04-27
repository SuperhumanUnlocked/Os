# BL-046 Slice 2 Compact — Tracker

**Concept:** `workspace/BL-046_Slice_2_Compact_Concept.md` v0.2 (authoritative plan)
**Branch:** `feature/bl-046`
**Last update:** 2026-04-27 — Tracker created, ready to start Phase 0

---

## Status Snapshot

| Field | Value |
|---|---|
| Current phase | **Phase 0 — ready to start** |
| Last commit | (Tracker creation commit, see git log) |
| Branch tip | `origin/feature/bl-046` |
| DB schema version | v3 (live) |
| Test baseline | 266 (registry tests) / 1512 (full suite) |

---

## Phase Status

| Phase | Step | Status | Date | Commit |
|---|---|---|---|---|
| **0** | Sicherung | ⏳ NEXT | — | — |
| 0.1 | WAL-Checkpoint | ⏸ | — | — |
| 0.2 | VACUUM INTO Backup | ⏸ | — | — |
| 0.3 | Schema-Dump | ⏸ | — | — |
| 0.4 | Tag `bl046-slice2-pre-bigbang` | ⏸ | — | — |
| 0.5 | Test-Baseline dokumentieren | ⏸ | — | — |
| **1** | Schema + Backfill | ⏸ pending | — | — |
| 1.0 | Migration 004 (client_id Spalte) | ⏸ | — | — |
| 1.1 | pump_client_id.py + Report | ⏸ | — | — |
| 1.2 | pump_sedcard.py + Report | ⏸ | — | — |
| 1.3 | pump_agent_spec.py + Report | ⏸ | — | — |
| 1.4 | pump_worker_governance.py + Report | ⏸ | — | — |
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
- [ ] Schema-Introspection bestätigt 50 Spalten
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

(keine)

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

---

**End of Tracker.**
