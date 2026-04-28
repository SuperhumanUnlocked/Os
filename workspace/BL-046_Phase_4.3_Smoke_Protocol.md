# Phase 4.3 — Live-Smoke Protocol

**Document type:** Audit artifact + execution protocol
**Phase:** BL-046 Slice 2 Compact Phase 4.3
**Status:** Pending execution
**Branch:** `feature/bl-046`
**Concept reference:** `workspace/BL-046_Slice_2_Compact_Concept.md` v0.3 §6
**Smoke baseline:** Full-Suite 1114 Tests grün (Phase 4.4 verifiziert 2026-04-27)

---

## Purpose

Phase 4.3 ist das **letzte offene Phase-4-Gate-Item vor Phase 5** (Cleanup + Docs + Merge). Der Live-Smoke verifiziert das laufende Gepetto-System gegen 10 Smoke-Punkte aus Concept v0.3 §6.

Pytest-Suite ist 1114/1114 grün — das bedeutet **alle Code-Pfade sind statisch korrekt verdrahtet**. Live-Smoke prüft: greifen die Verdrahtungen auch im laufenden System mit echten Services (ProArt + Spark + Container + Ollama) und echten HTTP-Calls?

Phase 5 darf erst starten, wenn alle Pflicht-Smoke-Punkte PASS sind. Skipped/optional-Punkte sind Concept-konform.

---

## Pre-Smoke Verification

Vor Smoke-Start einmalig prüfen:

```powershell
cd D:\Lab
git status
git log --oneline -5
git branch --show-current
```

**Erwartung:** clean tree, auf `feature/bl-046`, top-Commit ist Phase 4.4.

```powershell
.\Gepetto\venv\Scripts\python.exe -m pytest Gepetto\config\tests Gepetto\EC Gepetto\M2 Gepetto\persistence\tests --tb=no -q
```

**Erwartung:** `1114 passed`.

Wenn beides grün ist, Smoke starten.

---

## Smoke Punkt-Tabelle

| # | Bereich | Status | Datum |
|---|---|---|---|
| 1 | Workbench Start | ⏳ pending | — |
| 2 | Caddy Health | ⏳ pending | — |
| 3 | UI Profil-Liste | ⏳ pending | — |
| 4 | S2 `/api/profiles` GET | ⏳ pending | — |
| 5 | S2 Chat-Request über M² | ⏳ pending | — |
| 6 | S5/Worker-Request über M² | ⏳ pending | — |
| 7 | MCP `gepetto-access` | ⏳ pending | — |
| 8 | Registry CLI | ⏳ pending | — |
| 9 | Spec-Generator | ⏭ skipped (BL-050) | — |
| 10 | M² Governance-Bundle | ⏳ pending | — |
| 11 | Spark-Profile-Start | ⏸ optional | — |

**Status-Legende:** ⏳ pending · ⏭ skipped (concept-conform) · ⏸ optional · ✅ PASS · ❌ FAIL

---

## Smoke-Punkt 1 — Workbench Start

**Ziel:** Alle Gepetto-Services auf ProArt kommen sauber hoch.

### Vorbereitung
- Spark-Agent muss bereits laufen (verifiziert via `ssh gepetto@spark-509a 'systemctl status spark-agent'`).
- Ollama auf Spark muss laufen.
- ProArt: keine alten Service-Prozesse auf Ports 8000/8080/8100/8200/8300 (sonst Port-Konflikt).

### Befehl
```powershell
cd D:\Lab\Gepetto
.\Start_Gepetto_Workbench.ps1 -NoBrowser
```

### Erwartung
- Exit-Code 0
- Console-Output zeigt 5 Services up: S1 Access (8100), S2 Router (8000), S5 Worker (8300), M² (8200), Caddy (8080).
- Keine Tracebacks.
- Keine "Address already in use"-Fehler.

### PASS-Kriterium
Alle 5 Services running und reagieren auf folgende Health-Calls (Smoke-Punkt 2):

```powershell
curl http://127.0.0.1:8100/health
curl http://127.0.0.1:8000/api/health
curl http://127.0.0.1:8300/health
curl http://127.0.0.1:8200/health
curl http://127.0.0.1:8080/access/health
```

### FAIL-Verhalten
Wenn einer der Services nicht hochkommt:
1. Operator kopiert Console-Output zurück.
2. Diagnose: meistens Import-Fehler (zeigt sofort welches Modul/welche Klasse) oder Spark-Discovery-Fehler.
3. Wenn Import-Fehler: BL-046-Slice-2-Drift, der die Pytest-Suite nicht erfasst hat.
4. Wenn Spark-Discovery: Spark-Agent oder Network-Konfig prüfen.

### Ergebnis
- **Status:** _(eintragen: PASS / FAIL)_
- **Datum:** _(eintragen)_
- **Notiz:** _(falls FAIL: was war das Symptom)_

---

## Smoke-Punkt 2 — Caddy Health

**Ziel:** End-to-End-Routing über Caddy funktioniert.

### Befehl
```powershell
curl http://127.0.0.1:8080/access/health
curl http://127.0.0.1:8080/router/api/health
curl http://127.0.0.1:8080/m2/health
```

### Erwartung
Drei mal HTTP 200 OK mit Health-JSON-Body.

### PASS-Kriterium
Alle drei Calls liefern 200 OK.

### FAIL-Verhalten
- 502/503: Caddy läuft, Backend nicht erreichbar → Smoke-Punkt 1 nochmal prüfen.
- 404: Caddyfile-Routing falsch → BL-046-Drift in Caddyfile, separat fixen.

### Ergebnis
- **Status:** _(eintragen)_
- **Datum:** _(eintragen)_
- **Notiz:** _(eintragen)_

---

## Smoke-Punkt 3 — UI Profil-Liste

**Ziel:** UI lädt, Profile sind sichtbar mit `model_display_name`. **MCP- und UI-Auflösung-Verifikation** (Concept v0.3 "Known Issue").

### Vorbereitung
Browser auf `http://127.0.0.1:8080/` öffnen.

### Aktion
1. UI lädt komplett (kein Loading-Spinner stehen geblieben).
2. Profil-Dropdown oder Profil-Liste prüfen — mindestens 1 Profil sichtbar.
3. Display-Namen ablesen: erscheinen Modellnamen wie `Qwen3-32B (NVFP4)`, `Phi-4-reasoning-plus`, etc., oder generische IDs wie `vllm-qwen32b-fp4`?

### Erwartung
- UI rendert vollständig.
- Profil-Liste zeigt mindestens 16 Heavy-Profile + Ollama-Modelle (live discovery).
- Display-Namen sind aussagekräftig, nicht IDs.

### PASS-Kriterium
- ✅ UI lädt ohne JS-Errors in Browser-Console.
- ✅ Profil-Liste hat ≥ 16 Einträge.
- ✅ Display-Namen sind die Sedcard-Namen aus DB (`runtime_instances.model_display_name`), nicht die `runtime_profile_id`.

**Wichtig:** Concept v0.3 §6 spricht von "korrekt anzeigen `model_display_name`". Der Code-Stand nach Phase 4.2 Block 4 zeigt aber: UI-Wire ist `display_name` (JSON-Key in `/api/profiles`-Response), Bundle-Wire ist `model_display_name`. Wenn UI also den richtigen Namen aus dem DTO liest, ist das PASS — egal wie das JSON-Feld heißt. Falls UI hier scheitert, ist der Befund relevant für die in BL-047 dokumentierte UI-Wire-Decision.

### FAIL-Verhalten
- UI lädt nicht: JS-Console öffnen, Errors sammeln. Vermutlich CORS/Caddy-Config oder JS-Drift.
- Profil-Liste leer: M² `/api/profiles` direkt prüfen (Smoke 4).
- Falsche Namen: DTO-Layer in M² `_build_profiles_from_registry` driftet — separater Fix.

### Ergebnis
- **Status:** _(eintragen)_
- **Datum:** _(eintragen)_
- **Notiz:** _(eintragen)_

---

## Smoke-Punkt 4 — S2 `/api/profiles` GET

**Ziel:** Discovery-DTO ist strukturell korrekt.

### Befehl
```powershell
curl http://127.0.0.1:8080/m2/api/profiles | python -m json.tool
```

### Erwartung
JSON-Array mit Einträgen, jeder Eintrag mit mindestens diesen Feldern:
- `runtime_profile_id`
- `display_name` (UI-Wire-Konvention)
- `model_id`
- `runtime`
- `device`
- `runtime_status`
- (weitere Felder aus DTO-Layer)

### PASS-Kriterium
- ≥ 16 Einträge im Array.
- `display_name`-Feld vorhanden, nicht null bei Heavy-Profilen.
- Keine `agent_spec`-Spalte mehr (Phase-5-Drop-Vorbereitung).

### FAIL-Verhalten
HTTP 500 oder leeres Array: M²-Service-Logs prüfen, vermutlich DB-Connection-Fehler oder DTO-Field-Drift.

### Ergebnis
- **Status:** _(eintragen)_
- **Datum:** _(eintragen)_
- **Notiz:** _(eintragen)_

---

## Smoke-Punkt 5 — S2 Chat-Request über M²

**Ziel:** Normaler User-Chat funktioniert end-to-end.

### Vorbereitung
Ein Heavy-Profil muss running sein. Falls nicht: über UI starten oder via `/runtime/load` triggern.

### Aktion über UI
1. Profil auswählen (z.B. Qwen3-32B-NVFP4 auf Spark).
2. Eine kurze Test-Message senden ("Hallo, antworte mit einem Wort.").
3. Antwort abwarten.

### Alternative: direkter HTTP-Test
```powershell
curl -X POST http://127.0.0.1:8080/m2/execute `
  -H "Content-Type: application/json" `
  -H "X-Client-Id: internal_0" `
  -d '{\"message\": \"Hallo, antworte mit einem Wort.\", \"runtime\": \"vllm\", \"model_id\": \"nvidia/Qwen3-32B-NVFP4\"}'
```

### Erwartung
- HTTP 200 mit Response-Body, der eine Modell-Antwort enthält.
- `correlation_id` im Response.
- `runtime: "vllm"` (oder welcher auch immer aktiv ist).

### PASS-Kriterium
- Antwort-Inhalt ist textlich plausibel (nicht leer, nicht reiner Stack-Trace).
- Response-Time < 30s für kurze Anfrage.

### FAIL-Verhalten
- 404 model_not_found: DB ist leer oder model_id stimmt nicht.
- 503: Heavy nicht running.
- 504: Reasoning-Modell ohne `max_tokens`-Limit (BL-019 Phi-4-reasoning-plus Issue) — anderes Modell wählen.

### Ergebnis
- **Status:** _(eintragen)_
- **Datum:** _(eintragen)_
- **Notiz:** _(eintragen)_

---

## Smoke-Punkt 6 — S5/Worker-Request über M²

**Ziel:** Worker-Path mit Governance-Bundle + Tools funktioniert.

### Vorbereitung
- Heavy mit `worker_capable=True` muss running sein (z.B. Qwen3-32B-NVFP4).
- Client `internal_0` muss `worker_authorized=True` haben (Standard).

### Aktion über UI
"Worker"-Modus aktivieren, eine Worker-Aufgabe stellen, die mindestens einen Tool-Call provoziert (z.B. "Liste den Inhalt meines Desktop-Ordners auf.").

### Alternative: direkter HTTP-Test
```powershell
curl -X POST http://127.0.0.1:8080/m2/execute `
  -H "Content-Type: application/json" `
  -H "X-Client-Id: internal_0" `
  -d '{\"message\": \"Liste den Inhalt von D:/Lab.\", \"runtime\": \"vllm\", \"model_id\": \"nvidia/Qwen3-32B-NVFP4\", \"mode\": \"worker\"}'
```

### Erwartung
- Worker führt mindestens einen Tool-Call aus.
- Final-Response ist textlich.
- Keine Governance-Bundle-Errors.

### PASS-Kriterium
- Tool-Call landet bei S1 Access.
- Worker terminiert sauber (nicht Loop, nicht Timeout).
- `worker_status`/`default_max_tokens`/`worker_context_limit` werden aus DB geladen (Smoke-Punkt 10 detailliert).

### FAIL-Verhalten
- Worker-Bundle-Error: M² `assemble_governance_bundle` lest aus DB nicht korrekt — Phase 3.1+3.2-Drift.
- Tool-Call schlägt fehl: S1-Access-Konfig oder MCP-Client-Drift (siehe Smoke 7).

### Ergebnis
- **Status:** _(eintragen)_
- **Datum:** _(eintragen)_
- **Notiz:** _(eintragen)_

---

## Smoke-Punkt 7 — MCP `gepetto-access`

**Ziel:** MCP-Tool-Aufruf funktioniert wieder. **Das war der Big-Bang-Auslöser** — siehe master.md "Known Issue".

### Vorbereitung
MCP-Client (Claude Desktop App, oder wo `gepetto-access` registriert ist) muss laufen und gegen die laufende S1 verbunden sein.

### Aktion
In der MCP-Client-Session ein einfaches Tool aufrufen, z.B.:
- `access_list` mit Pfad `D:/Lab/workspace/`
- `access_search_content` mit kleinem Query

### Erwartung
- Tool-Call returnt strukturiertes Result.
- Keine 500er, keine Auth-Fehler.

### PASS-Kriterium
- Output enthält Listing/Search-Ergebnisse.
- Keine "client not found"-Fehler (MK-Governance-DB lookup funktioniert).

### FAIL-Verhalten
- "Client not found": MK-Governance-DB für MCP-Client fehlt — Slice-1-Drift, separat fixen.
- 500er: S1 Access-Logs prüfen.

### Ergebnis
- **Status:** _(eintragen)_
- **Datum:** _(eintragen)_
- **Notiz:** _(eintragen)_

---

## Smoke-Punkt 8 — Registry CLI

**Ziel:** Operator-Tool funktioniert auf Live-DB.

### Befehle
```powershell
cd D:\Lab
.\Gepetto\venv\Scripts\python.exe -m Gepetto.EC.registry.cli list
.\Gepetto\venv\Scripts\python.exe -m Gepetto.EC.registry.cli show vllm-qwen32b-nvfp4
```

### Erwartung
- `list`: tabellarischer Output mit ≥ 16 Heavy-Profilen.
- `show <id>`: Detail-View mit allen RuntimeInstance-Feldern.

### PASS-Kriterium
- `list` exit 0, Output strukturiert.
- `show` für ein existierendes Profil exit 0, alle 49 Felder lesbar.
- `model_display_name`-Feld erscheint im Output (nicht `display_name`).

### FAIL-Verhalten
- DB-Lock-Error: anderer Prozess hält die DB → andere Services stoppen, retry.
- Schema-Mismatch: Migration nicht angewendet → DB-Path prüfen.

### Ergebnis
- **Status:** _(eintragen)_
- **Datum:** _(eintragen)_
- **Notiz:** _(eintragen)_

---

## Smoke-Punkt 9 — Spec-Generator (SKIPPED)

**Status:** ⏭ Skipped — delegated to BL-050 (Charter v0.7.6, Concept v0.3 §6).

`spec_generator.py` ist ein `NotImplementedError`-Stub seit Phase 2.3. Wird mit BL-050 (Profile Generator Infrastructure) reanimiert. Kein Phase-4.3-Smoke-Item.

### Ergebnis
- **Status:** ⏭ SKIPPED (BL-050)

---

## Smoke-Punkt 10 — M² Governance-Bundle

**Ziel:** Worker-Governance-Felder werden aus DB korrekt in Bundle gepackt.

### Vorbereitung
Smoke 6 muss bestanden sein (Worker-Pfad erreichbar).

### Aktion
Worker-Request gemäß Smoke 6 starten und in den **M² Logs** das assembled Bundle inspizieren.

```powershell
# Wo loggt M²? Vermutlich im Service-Output. Falls Log-File:
Get-Content -Path D:\Lab\Gepetto\M2\logs\m2.log -Tail 100 | Select-String "governance_bundle"
```

### Erwartung
Im Bundle-Log erscheinen folgende Felder mit korrekten Werten aus `runtime_instances`:
- `worker_status` (z.B. "supported")
- `default_max_tokens` (z.B. 4096)
- `default_temperature` (z.B. 0.0)
- `worker_context_limit` (z.B. 32768)
- `model_display_name` (Bundle-Wire-Feldname nach Phase 4.2 Block 2)

### PASS-Kriterium
- Felder sind im Bundle vorhanden.
- Werte stimmen mit `cli show <profile>`-Output überein (Single Source of Truth).

### FAIL-Verhalten
- Felder fehlen: `assemble_governance_bundle` in M² liest die falschen Spalten — Phase-3.1-Drift.
- Werte alle null: Pump 1.4 nicht angewendet auf Live-DB? `cli show` direkt prüfen.

### Ergebnis
- **Status:** _(eintragen)_
- **Datum:** _(eintragen)_
- **Notiz:** _(eintragen)_

---

## Smoke-Punkt 11 — Spark-Profile-Start (OPTIONAL)

**Status:** ⏸ Optional — Concept v0.3 §6 Smoke #11.

### Ziel
Ein neues Heavy-Profil von Stop nach Running bringen, durch script-argv-Erzeugung aus DB-Werten.

### Aktion
Über UI ein nicht-running Profil auswählen und "Start" klicken (oder via `/runtime/load`).

### Erwartung
- Container kommt hoch.
- Health-Check grün innerhalb 60s.
- Profil ist im UI als running markiert.

### PASS-Kriterium
- Profil-Status wechselt `idle → loading → running`.
- Endpoint ist erreichbar.

### Ergebnis
- **Status:** _(eintragen, falls ausgeführt)_
- **Datum:** _(eintragen)_
- **Notiz:** _(eintragen)_

---

## Phase-4.3-Gate Auswertung

**Pflicht-Punkte (PASS erforderlich):** 1, 2, 3, 4, 5, 6, 7, 8, 10
**Skipped (concept-conform):** 9
**Optional:** 11

### Gate erfüllt wenn:
- Punkte 1, 2, 4, 8 PASS (Infrastruktur + Discovery + Tooling)
- Punkte 3, 5, 6, 7, 10 PASS (User-Pfade + Worker + MCP + Bundle)

### Gate-Auswertung

- **Datum:** _(eintragen wenn alle Punkte abgearbeitet)_
- **Verdict:** _(PASS / FAIL / PARTIAL — bei PARTIAL Liste der FAIL-Punkte)_
- **Aktion bei FAIL:** Diagnose pro FAIL-Punkt, separater Fix-Commit pro Issue, danach Smoke-Re-Run nur der betroffenen Punkte.

---

## Open Items aus Phase 4.2 zur Klärung im Smoke

### UI-Wire `display_name` vs. `model_display_name`

Phase 4.2 Block 4 hat festgestellt: UI-Wire (`/api/profiles`-DTO) verwendet `display_name` als JSON-Key, Bundle-Wire verwendet `model_display_name`. Inkonsistenz auf der Wire-Surface, intern jede Wire konsistent.

**Smoke-Punkt 3 + 4 verifizieren:** Funktioniert UI mit `display_name` korrekt? Wenn ja, ist Status quo akzeptabel und die Frage wandert in BL-047 als "deferred decision". Wenn nein, ist UI-Wire-Rename Phase-5-Pflicht-Item.

**Concept v0.3 §6 Smoke-Wording-Drift:** "UI Stage 3 zeigt `model_display_name` korrekt" — das stimmt mit dem heutigen Code-Stand nicht überein (UI-Wire ist `display_name`). Ein Doku-Fix im Concept ist Teil der Phase-5.4-Doc-Updates oder kann jetzt sofort gemacht werden, wenn Smoke 3 PASS bestätigt dass UI mit `display_name` funktioniert.

---

## Nach erfolgreichem Smoke

Wenn alle Pflicht-Punkte PASS:

1. **Tracker-Update** — Phase 4.3 ✅, Phase-4-Gate komplett.
2. **Commit** — `docs(bl-046): tracker phase 4.3 smoke pass + smoke protocol filled`.
3. **Phase 5 starten** — Cleanup + Migrationen 008/009 + `git rm worker_governance.yaml` + Doc-Updates + Charter v0.8.0 + BacklogMaster + Merge + Tag v1.53.0.

Empfohlen: **Phase 5 in dedizierter Chat-Session** mit Phase-5-Handoff-Dokument als Opener.

---

**End of Phase 4.3 Smoke Protocol.**
