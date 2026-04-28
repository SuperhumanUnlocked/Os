# Handoff: BL-046 Slice 2 Compact — Phase 4.4 (sync_ollama_instances Decision)

**For pasting into next chat as opener.**

---

## Context

BL-046 Slice 2 Compact, Phase 4 läuft. Phase 4.1 (Full Suite) und Phase 4.2 (Identifier-Sweep) sind abgeschlossen. Phase-4-Gate Items 4.1 + 4.2 ✅ erfüllt. **Phase 4.4 ist als nächster Schritt dran**, danach Phase 4.3 (Live-Smoke) als letztes Gate vor Phase 5.

**Branch:** `feature/bl-046` (auf `origin` gepusht bis Stand vor Phase 4.1; lokale Commits ab d2a2066 noch ungepusht)
**DB Schema:** v4 (live)
**Test baseline:** 1116 Tests grün (Phase 4.1, unverändert nach Phase 4.2)

---

## Files to read first (in this exact order)

1. **`D:\Lab\workspace\master.md`** — Bootstrap document.
2. **`D:\Lab\workspace\BL-046_Slice_2_Compact_Tracker.md`** — Live status. Phase 4.2 abgeschlossen mit 4-Block-Befund-Notiz, Lessons-Learned-Tabelle erweitert. Phase 4.4 als NEXT markiert.
3. **`D:\Lab\workspace\BL-046_Slice_2_Compact_Concept.md`** v0.3 — Authoritative plan. Speziell §7 (sync_ollama_instances Entscheidung) lesen.
4. **`D:\Lab\workspace\BL-046_Charter.md`** v0.7.6 — Architecture constitution.
5. **`D:\Lab\workspace\BacklogMaster.md`** v0.25.0 — BL-047 Detail Card erweitert um Spark-TRT-Spec-Trigger und UI-Wire-Frage.

---

## Bootstrap-Verifikation

```powershell
cd D:\Lab
git status
git log --oneline -8
git branch --show-current
```

**Erwartung:** clean tree, auf `feature/bl-046`. Letzte Commits (von oben):
- `docs(bl-046): tracker phase 4.2 done + backlog bl-047 scope expansion + handoff phase 4.4` (kommt am Anfang der nächsten Session)
- `refactor(bl-046): retire historical doc strings + rename bundle display_name -> model_display_name (Phase 4.2 part 1)` (9182335)
- `docs(bl-046): tracker phase 4.1 done (1116 tests green)`
- `test(workerbee): rewrite test_e2e.py for unified RuntimeInstance (Phase 4.1.1)`
- `docs(bl-046): tracker update with Phase 4.1.1 carry-out befund (test_e2e.py)`
- `refactor(router): consumer cut to unified RuntimeInstance (Phase 3.3+3.4)`

---

## Was in Phase 4.2 erledigt wurde (vier Blöcke)

### Block 1 — Retired Klassen-/Methodennamen-Doku gelöscht ✅
5 Files: `models.py`, `store.py`, `test_store.py`, `service.py`, `test_e2e.py` — Doku-Erwähnungen retired Symbole entfernt. Committed in 9182335.

### Block 2 — Bundle-Wire `display_name` → `model_display_name` ✅
4 Production-Files + 7 Test-Files. Bundle-Feldname war historisch `display_name`, Wert kommt aber aus `runtime_instances.model_display_name`. Committed in 9182335.

### Block 3 — BL-047 (FP4 → NVFP4) delegiert an BL-047 selbst ➡
Reiner Pattern-Sweep auf Python/MD wäre Artefakt-only und würde driften. Korrekte Triggering-Migration sind die Spark-TRT-Spec-YAMLs. BL-047 Detail Card erweitert (BacklogMaster v0.25.0).

### Block 4 — UI-JS-Sweep ✅
Eine Doku-Stelle in `m2-client.js`, kein Drift. UI-Wire `/api/profiles` bleibt absichtlich `display_name` (M² `_build_profiles_from_registry` sendet das so). Bundle-Wire ist `model_display_name`. UI-Wire-Rename verschoben auf nach Phase-4.3-Live-Smoke; in BL-047 als offene Frage dokumentiert.

---

## Was als nächstes ansteht: Phase 4.4 + 4.3

### Phase 4.4 — sync_ollama_instances Entscheidung

**Ziel:** Operator-Decision-Commit mit kurzem Tracker-Block, der dokumentiert was mit `sync_ollama_instances` passiert. Concept v0.3 §7 listet drei Optionen:

| Option | Inhalt | Status |
|---|---|---|
| A: Retire | `sync_ollama_instances` weg, Ollama-Zeilen aus `runtime_instances` löschen. Ollama-Modelle ausschließlich live über Agent-Shortcut (`/runtime/ollama/models`). | **Default-Plan laut Concept v0.3 + Tracker-Befund Phase 3.1+3.2** |
| B: Behalten mit Markierung | Funktion bleibt, Zeilen werden mit `created_via='migration'`, `worker_capable=False`, leeren KV-cache-Feldern markiert. | Fallback wenn A in Smoke bricht |
| C: Eigene Tabelle | Ollama bekommt separate `ollama_runtimes`-Tabelle. | Slice-Scope-Erweiterung, nur falls A und B problematisch |

**Bestehender Code-Stand (aus Phase-3.1+3.2-Befund):**
- `sync_ollama_instances` ist seit Phase 2.3 ein `NotImplementedError`-Stub.
- Im Code-Pfad `/api/profiles` **nicht mehr aktiv aufgerufen** — `_build_profiles_from_registry` filtert Ollama in der DB-Schleife heraus, plus separater `_build_ollama_profiles`-Pfad für Live-Agent-Discovery.
- Damit ist der Stub effektiv nie erreicht. **Kein Caller mehr in M².**

**Empfohlene Entscheidung: Option A (Retire).** Begründung steht im Tracker (Phase 3.1+3.2-Befund). Kein Triangle-Review nötig laut bisheriger Convention — Operator-Entscheidung reicht.

### Sub-Step-Plan für Phase 4.4

1. **Verifikations-Sweep:** `Select-String 'sync_ollama_instances'` über Production-Code (`Gepetto\` ohne Tests) — sicherstellen dass wirklich kein Caller mehr existiert.
2. **Entscheidung dokumentieren** im Tracker als kurzer Phase-4.4-Block: "Option A gewählt. Begründung: kein Caller, Live-Agent-Discovery deckt Ollama-Modelle ab."
3. **Code-Cleanup:** `sync_ollama_instances` Stub aus `tooling.py` (oder wo auch immer er lebt — vor dem Edit verifizieren) entfernen. Falls Tests den Stub mocken: mit-löschen.
4. **Smoke:** Pytest-Lauf auf den geänderten Modul-Tests, dann Full-Suite zur Sicherheit. Erwartung: 1116 Tests grün (möglicherweise weniger, falls Stub-Tests retired werden).
5. **Commit:** `chore(registry): retire sync_ollama_instances (Phase 4.4)` plus Tracker-Update.
6. **Phase-4-Gate Item 4.4 ✅** markieren.

### Phase 4.3 — Live-Smoke (10 Punkte, 1 skipped)

Nach Phase 4.4. Operator-Sitzung mit laufenden Services + Spark. 10 Smoke-Punkte aus Concept v0.3 §6:

| # | Smoke-Punkt | Erwartung |
|---|---|---|
| 1 | `Start_Gepetto_Workbench.ps1 -NoBrowser` | Exit-Code 0, alle Services up |
| 2 | `curl http://127.0.0.1:8080/access/health` | 200 OK |
| 3 | UI Profil-Liste lädt | Mindestens 1 Profil mit korrektem `model_display_name` |
| 4 | S2 `/api/profiles` GET | DTO-Liste returnt |
| 5 | Normaler S2-Chat-Request über M² | Response kommt zurück |
| 6 | S5/Worker-Request über M² | Response kommt zurück |
| 7 | MCP-Tool-Aufruf über `gepetto-access` | Funktioniert wieder |
| 8 | Registry CLI `list` / `show <profile>` | Output strukturiert korrekt |
| 9 | Spec-Generator `generate-specs --verify` | **Skipped** — BL-050 |
| 10 | M² Governance-Bundle für Worker-Profil | `worker_status`, `default_*`, `worker_context_limit` korrekt aus DB |

**Wichtig für Smoke-Punkt 8:** Concept v0.3 §6 sagt "UI Stage 3 zeigt `model_display_name` korrekt" — das Wording ist nach Block 4 inkonsistent mit dem Code-Stand (UI-Wire ist `display_name`). **In Phase 4.3 verifizieren:** Stimmt das Smoke-Wording oder der Code-Stand? Eine der beiden Seiten muss korrigiert werden — entweder Smoke-Wording im Concept anpassen, oder UI-Wire umbenennen.

### Phase 5 — Cleanup + Docs + Merge

Nach Phase 4.3 Smoke-PASS. Concept v0.3 §5 Phase 5 hat 7 Sub-Steps (Migrationen 008+009, `git rm worker_governance.yaml`, master.md + FactSheet S0, Charter v0.8.0, BacklogMaster, Merge + Tag v1.53.0).

---

## Phase 4 Gate (vor Phase 5 — Merge-Gate)

- [x] 4.1 Full Suite grün (1116 tests)
- [x] 4.2 BL-047 + alte Identifier-Sweep verifiziert (Block 1+2 in-branch, Block 3 delegated, Block 4 zero-drift)
- [ ] 4.3 Smoke-Punkte 1–8, 10 PASS (9 skipped, 11 optional)
- [ ] 4.4 sync_ollama_instances Entscheidung dokumentiert

---

## Working Conventions (recap)

- One step at a time, explicit confirmation between steps
- **Mirko liest keinen Code.** Code-Diffs nicht im Chat zur Review zeigen. Verifikation über Test-Läufe.
- Mirko executes commits. Claude provides commands. All commits use `--no-verify`.
- Python venv: `D:\Lab\Gepetto\venv\Scripts\python.exe`
- **Mirko führt Grep-Befehle aus, kopiert Output zurück.** Kein direkter `gepetto-access:access_search_content`-Zugriff in dieser Session — wir nutzen `Select-String` in PowerShell.
- `fs-local:write_file` für Komplett-Rewrites; `fs-local:edit_file` für gezielte 3–5-Zeilen-Edits
- "Alte Dinge alle raus" — keine Doku-Strings über retired Symbole in lebenden Files. Geschichte wird im Git-Log, BacklogMaster und Tracker geführt, nicht in Source.
- **Field-Sweep ohne Triggering-Quelle ist Artefakt-only.** Wenn die Source-of-Truth woanders liegt (z.B. Spark-Specs), dort starten oder als separates WP delegieren — nicht blind die Symptom-Stellen umbenennen.

---

## Tools, die wir benutzen

- `fs-local`: read_text_file, read_multiple_files, write_file, edit_file, search_files
- `git-local`: git_status, git_log, git_set_working_dir
- **Mirko-side:** PowerShell `Select-String` für Pattern-Sweeps, `pytest` für Verifikation, `git add/commit` für Persistierung

---

## Lessons Learned aus Chat 5 (übernommen in Tracker)

1. **Doku-Strings über retired Symbole sind nicht "Drift-Dokumentation".** Direkt mitlöschen.
2. **Field-Rename ist nie nur eine Stelle.** Cluster-Analyse via Smoke-Output.
3. **Pattern-Sweep mit Filter-Kette gewinnt Genauigkeit pro Iteration.** Erst minimaler Filter, dann ergänzen wenn Output zu lang.
4. **Vor jedem Sweep-Edit Klassifikation: "Drift oder legitim?"** 13 Treffer, 12 legitim, 1 Drift.
5. **Field-Sweep ohne Triggering-Quelle ist Artefakt-only-Arbeit.** Source-of-Truth-Kette bis zur Wurzel verfolgen.
6. **Wire-Inkonsistenz ist akzeptabel bei intern-konsistenten Wires + schwachem Verifikationspfad.** "Alle alten Dinge raus" ist Default, aber Konservativität bei fehlender Smoke.

---

## Ausstehender Doc-Commit (am Anfang der nächsten Session)

Die drei Phase-4.2-Abschluss-Doc-Edits dieses Chats müssen committed werden:

```powershell
cd D:\Lab
git add workspace/BacklogMaster.md workspace/BL-046_Slice_2_Compact_Tracker.md workspace/BL-046_Phase_4.4_Handoff.md
git commit --no-verify -m "docs(bl-046): tracker phase 4.2 done + backlog bl-047 scope expansion + handoff phase 4.4"
```

Dann erst Phase 4.4 starten.

---

## Quick git verify (always run first)

```powershell
cd D:\Lab
git status
git log --oneline -5
git branch --show-current
```

Expected: clean tree, on `feature/bl-046`. Top commit should be the Phase-4.2-Doc-Update-Commit (oben).

---

**End of Handoff.**
