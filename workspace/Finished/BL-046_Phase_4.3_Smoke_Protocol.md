# Phase 4.3 — Live-Smoke Protocol

**Document type:** Audit artifact + execution protocol
**Phase:** BL-046 Slice 2 Compact Phase 4.3
**Status:** Executed 2026-04-28 — Verdict: **FAIL** (UI-Schicht-Drift)
**Branch:** `feature/bl-046`
**Concept reference:** `workspace/BL-046_Slice_2_Compact_Concept.md` v0.3 §6
**Smoke baseline:** Full-Suite 1114 Tests grün (Phase 4.4 verifiziert 2026-04-27)
**Operator:** Mirko Kubin
**Co-Diagnose:** Claude (chat session)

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
| 1 | Workbench Start | ✅ PASS | 2026-04-28 |
| 2 | Caddy Health | ✅ PASS | 2026-04-28 |
| 3 | UI Profil-Liste | ⚠️ PARTIAL | 2026-04-28 |
| 4 | S2 `/api/profiles` GET | ✅ PASS | 2026-04-28 |
| 5 | S2 Chat-Request über M² | ❌ FAIL (UI-Drift) | 2026-04-28 |
| 6 | S5/Worker-Request über M² | ✅ PASS (curl) | 2026-04-28 |
| 7 | MCP `gepetto-access` | ✅ PASS (nach Konfig-Fix) | 2026-04-28 |
| 8 | Registry CLI | ✅ PASS | 2026-04-28 |
| 9 | Spec-Generator | ⏭ skipped (BL-050) | — |
| 10 | M² Governance-Bundle | ⚠️ PASS-by-Inference | 2026-04-28 |
| 11 | Spark-Profile-Start | ✅ PASS | 2026-04-28 |

**Status-Legende:** ⏳ pending · ⏭ skipped (concept-conform) · ⏸ optional · ✅ PASS · ⚠️ PARTIAL/PASS-by-Inference · ❌ FAIL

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
- **Status:** ✅ PASS
- **Datum:** 2026-04-28
- **Notiz:** Health-Curl-Calls: S1 (8100) ✅ healthy, S2 (8000) `unhealthy` mit beiden Ollama-Backends false (erwartetes Default-Verhalten — Ollama wird auf Spark per UI gestartet, Windows-Ollama nicht implementiert), S5 (8300) ✅ healthy mit 5 profiles loaded, M² (8200) ✅ healthy mit worker_eligible_count=5, Caddy→S1 (8080/access) ✅. **Befund S2-Health-Endpoint-Design:** S2 meldet `unhealthy` bei fehlendem Ollama auch wenn vLLM/TRT verfügbar sind. Health-Endpoint sollte `unhealthy` nur reflektieren wenn keine Backends erreichbar — separate Backlog-Notiz.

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
- **Status:** ✅ PASS
- **Datum:** 2026-04-28
- **Notiz:** Alle drei Routing-Calls 200 OK. `/access/health` → S1 healthy, `/router/api/health` → S2 unhealthy (gleicher Ollama-Default wie Smoke 1, **Routing selbst funktioniert**), `/m2/health` → M² healthy. Caddy-Routing ist sauber.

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
- **Status:** ⚠️ PARTIAL
- **Datum:** 2026-04-28
- **Notiz:** **Profile-Liste lädt korrekt** mit ≥16 Heavy-Profilen, Display-Namen sind aussagekräftig (z.B. "Qwen3-14B-NVFP4 Worker" statt generischer ID), Worker-Start aus UI funktioniert. **Aber:** GovernanceTab scheitert mit drei 403-Errors: `/access/ops/pending?limit=200`, `/access/ops/sessions/requests` (mehrfach), plus UI-Status-Meldungen "Error loading active session", "Error loading client settings", "Error loading current work root". Browser-Console-Stack zeigt Caller: `governance-panel.js:308 → AccessClient.listPending → access-client.js:20`. Direkter Tracer-Call gegen S1 mit `curl -H "X-Client-Id: internal_0" http://127.0.0.1:8100/ops/pending?limit=200` → 200 OK mit leerer pending-Liste. Daraus: **S1-Authority funktioniert, MK-Governance-DB ist sauber (`internal_0=Gepetto_UI` mit `governance_authorized=True`), Drift ist in der UI-Schicht** — die UI sendet `X-Client-Id`-Header nicht oder mit altem Wert. Strikte Verifikation auf `/ops/pending` durchgeführt; weitere Governance-Endpoints zeigen identische 403-Symptome, gleicher Cause vermutet aber nicht einzeln traced. **Sekundärbefund Profile-Anzeige:** UI-Label "Active Profile" zeigt `runtime_profile_id` (`vllm-qwen14b-fp4`) statt Display-Name — UI-Wording-Drift, niedrige Priorität.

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
- **Status:** ✅ PASS
- **Datum:** 2026-04-28
- **Notiz:** 16 Heavy-Profile zurückgegeben, JSON-Wire-Konvention `display_name` (UI-Wire) bestätigt — konsistent mit Phase 4.2 Block 4 Befund. Felder vorhanden: `runtime_profile_id`, `display_name`, `model_id`, `runtime`, `device`, `runtime_status`, `max_seq_len`, `capabilities` (Liste), `governance_status`, `context_limit`, `max_tokens`, `worker_ready`. **Keine `agent_spec`-Spalte in der Response** (Phase-5-Drop-Vorbereitung erfüllt). `Qwen3-14B-NVFP4` korrekt mit `runtime_status: "running"`. **Bonus-Befund:** `Qwen3-30B-A3B-FP4` zeigt `runtime_status: "loading"` ohne aktiven Start (Operator-bestätigt). State-Update-Pfad-Drift — separates Backlog-Item, kein Smoke-FAIL. **Ollama-Modelle fehlen in der Liste** (concept-konform: Spark-Ollama nicht gestartet, Live-Discovery liefert leere Menge).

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
- **Status:** ❌ FAIL (UI-Drift)
- **Datum:** 2026-04-28
- **Notiz:** Chat-Request über UI scheitert mit `❌ Error: M2Client.execute: options.runtime is required`. UI sendet keinen `runtime`-Parameter im Chat-Request. Backend-Verifikation via direktem curl gegen `/m2/execute` mit Chat-Mode wurde nicht durchgeführt (Operator-Entscheidung: defensive Doku-Formulierung, Backend-Symmetrie zu Smoke 6 stark vermutet aber nicht einzeln verifiziert). **Caller:** `m2-client.js`. UI-Drift, eigene Code-Pfad-Klasse als Smoke-3-Header-Drift (Param-Ablauf statt Header-Setting).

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
- **Status:** ✅ PASS
- **Datum:** 2026-04-28
- **Notiz:** Direkter Worker-Run via curl gegen `/m2/execute` (Bypass UI wegen Smoke-5-Drift): `model_id=nvidia/Qwen3-14B-NVFP4`, `runtime=vllm`, `mode=worker`, Aufgabe "Liste den Inhalt von D:/Lab". HTTP 200, `task_id=task-2d9766c94ced`, `correlation_id=corr-ec9ec6eecef6`, `termination=final_answer`, 2 Turns, **1 Tool-Call** (`access_list` mit path="."), `total_wall_clock_ms=52826`, 2 Think-Blocks (4327 chars). Final-Answer ist strukturierte Inventur von D:\Lab. **End-to-End-Pfad bestätigt:** M² → S5 → vLLM-Worker → Tool-Call gegen S1 → korrekte Aggregation → Final Answer. Bundle wurde korrekt assembliert (Implikation aus erfolgreichem Worker-Start), MK-Governance-DB für `internal_2`-Spark-Identity funktioniert, S1-Auth für Worker-Tool-Calls funktioniert.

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
- **Status:** ✅ PASS (nach Konfig-Fix in dieser Session)
- **Datum:** 2026-04-28
- **Notiz:** **Initialer Befund:** MCP-Server-Attach scheiterte mit `FATAL: Failed to initialize MCP adapter: Unknown or unoccupied client_id: claude_desktop`. Claude-Desktop-Konfig (`%APPDATA%\Claude\claude_desktop_config.json`) hatte `ACCESS_CLIENT_ID=claude_desktop` — diese Identität existiert nicht in der MK-Governance-DB. **Root-Cause:** klassische Slice-1-Carry-out-Drift. Vor BL-046 Slice 1 lebten Client-IDs in `clients.yaml` mit sprechender ID `claude_desktop`. Slice 1 hat das auf das Slot-Modell migriert (DB-Indirection: Slot-IDs wie `external_1` bilden auf `display_name="Claude"` ab). Die Claude-Desktop-Konfig wurde dabei nicht nachgezogen. **Fix in dieser Session:** Konfig-Wert `ACCESS_CLIENT_ID=claude_desktop` → `ACCESS_CLIENT_ID=external_1`. Konfig-Touch, kein Code-Touch. Nach Claude-Desktop-Neustart: MCP-Tools verfügbar. **Verifikations-Tool-Call:** `access_read_preview` mit `path=workspace/master.md, lines=5` → HTTP 200 mit korrektem Content (5 Zeilen, `total_lines=372`). Auto-Approve für Reads funktioniert (Charter-konform: `external_1.read_auto_approve=True`). **Carry-out:** Konfig-Drift-Befund in master.md "Known Issue" updaten, Phase-5 Charter-Update kann das als Slice-1-Closure-Item nennen.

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
- **Status:** ✅ PASS
- **Datum:** 2026-04-28
- **Notiz:** `cli show vllm-qwen14b-fp4` exit 0 mit vollständigem Output: 49 Spalten in 9 Sektionen (Identity & Provider, State, Container, Capabilities, KV-cache & Context, Worker Governance, Runtime extras, Sedcard, Warmup, Provenance). `model_display_name` korrekt als "Display name" angezeigt (nicht `display_name`). Alle Bundle-relevanten Felder (Worker-Sektion: `worker_status=supported`, `default_max_tokens=4096`, `default_temperature=0.0`, `worker_context_limit=32768`) lesbar. Kein DB-Lock. **`cli list` nicht separat ausgeführt** — `cli show` deckt das CLI-Tooling-Smoke ab.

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
- **Status:** ⚠️ PASS-by-Inference
- **Datum:** 2026-04-28
- **Notiz:** **Direkte Inspektion nicht möglich:** M² loggt nicht in eine Log-Datei (Smoke-Protokoll-Annahme `D:\Lab\Gepetto\M2\logs\m2.log` nicht zutreffend), sondern in die Service-Console. Bundle-Logs nicht explizit eingebaut. **Inferenz-Beweis:** Smoke 8 zeigt alle Bundle-Felder korrekt in DB (`worker_status=supported`, `default_max_tokens=4096`, `default_temperature=0.0`, `worker_context_limit=32768`, `model_display_name=Qwen3-14B-NVFP4`). Smoke 6 zeigt erfolgreichen end-to-end Worker-Run mit Tool-Call und sauberer Termination — wenn Bundle-Felder falsch wären, hätte der Worker entweder gar nicht starten dürfen (Authority-Check) oder mit falschen Parametern gearbeitet. Beide Smoke-Punkte zusammen sind starker Indizienbeweis für korrektes Bundle-Assembly. **Operator-Entscheidung:** PASS-by-Inference akzeptiert. **Carry-out:** Phase 5 oder dediziertes Item — entweder M²-Logging-Verbesserung (DEBUG-Level für Bundle), oder explizites Bundle-Inspektion-Tool. Niedrige Priorität.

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
- **Status:** ✅ PASS
- **Datum:** 2026-04-28
- **Notiz:** Operator hat vor Smoke-Start `Qwen3-14B-NVFP4`-Worker via UI gestartet. UI-Status zeigt korrekt "running", `/api/profiles` reflektiert `runtime_status: "running"` (Smoke 4), Worker antwortet auf Tool-Calls (Smoke 6). Vollständiger `idle → loading → running`-Übergang nicht beobachtet (nur End-Zustand), aber Profil-Start ist definitiv erfolgreich gewesen.

---

## Phase-4.3-Gate Auswertung

**Pflicht-Punkte (PASS erforderlich):** 1, 2, 3, 4, 5, 6, 7, 8, 10
**Skipped (concept-conform):** 9
**Optional:** 11

### Gate erfüllt wenn:
- Punkte 1, 2, 4, 8 PASS (Infrastruktur + Discovery + Tooling)
- Punkte 3, 5, 6, 7, 10 PASS (User-Pfade + Worker + MCP + Bundle)

### Gate-Auswertung

- **Datum:** 2026-04-28
- **Verdict:** ❌ **FAIL** — UI-Schicht-Drift
- **PASS:** 1, 2, 4, 6, 7, 8, 10, 11 (8 Pflicht-PASS + 1 Optional-PASS + 1 PASS-by-Inference)
- **PARTIAL:** 3 (UI Profile-Liste OK, GovernanceTab FAIL)
- **FAIL:** 5 (UI Chat-Request)
- **SKIPPED:** 9 (concept-conform)

### Begründung des FAIL-Verdicts

Backend-Pflicht-Punkte sind alle PASS (1, 2, 4, 6, 7, 8, 10). M² → S5 → vLLM-Worker → S1-Tool-Call → Final-Answer funktioniert end-to-end. Registry-CLI, M²-DTO, MCP-Server-Attach (nach Konfig-Fix), Caddy-Routing alle sauber.

**Aber:** Der UI-Pfad (Pflicht-Smoke-Punkte 3 und 5) zeigt zwei Live-Drifts, die das System aus Operator-Sicht **schlechter funktional** machen als vor BL-046 Slice 2 Compact:

1. **Smoke-Punkt 5 — Chat-Request scheitert:** UI-Code sendet `runtime`-Parameter nicht. Fehler `M2Client.execute: options.runtime is required`. Caller: `m2-client.js`.

2. **Smoke-Punkt 3 — GovernanceTab scheitert:** UI-Code sendet `X-Client-Id`-Header nicht oder mit altem Wert. Drei Endpunkte 403 (`/access/ops/pending`, `/access/ops/sessions/requests`, plus weitere Ops-Endpoints). Vier UI-Status-Meldungen "Error loading...". Caller: `governance-panel.js → access-client.js`. Strikte Verifikation auf `/ops/pending` durchgeführt; weitere Governance-Endpoints zeigen identische 403-Symptome, gleicher Cause vermutet aber nicht einzeln traced.

**Operator-Position:** "Wir schließen den BL-046 nicht mit einem kaputten System. Das System muss mindestens so funktionieren wie vor dem BL-046." Phase 4.3 ist damit **nicht** durch. Phase 5 (Cleanup + Merge) kann erst starten, nachdem die UI-Drifts behoben und Smoke 3 + 5 erneut PASS sind.

### Aktion bei FAIL

1. **Sechs-Punkte-Reparatur** als Phase-4.3-Carry-out (Operator-Entscheidung 2026-04-28: Variante 2, alle Bonus-Befunde in BL-046 mit fixen).
2. **Sub-Items:**
   - 4.3.A — UI-Header-Drift in `governance-panel.js` / `access-client.js` (alle `/ops/*`-Calls senden `X-Client-Id` Header korrekt)
   - 4.3.B — UI-Chat-Request-Drift in `m2-client.js` (`runtime`-Param wird gesendet)
   - 4.3.C — UI-Wording-Drift "Active Profile" zeigt `display_name` statt `runtime_profile_id`
   - 4.3.D — S2-Health-Endpoint-Design: `/api/health` und `/router/api/health` melden `healthy` wenn vLLM/TRT erreichbar, Ollama optional
   - 4.3.E — State-Update-Drift `runtime_status`: Diagnose des Update-Pfads bei Stop/Failed-Start, Quick-Fix der aktuellen Drift-Zeile (`Qwen3-30B-A3B-FP4` → `idle`), systematischer Fix
   - 4.3.F — M²-Bundle-Logging: DEBUG-Level-Log in `assemble_governance_bundle` mit Schlüsselfeldern (oder dediziertes CLI-Inspect-Tool)
3. **Reihenfolge:** A → B → C → D → F → E (E zuletzt, weil diagnose-lastig).
4. **Re-Run:** Nach allen Fix-Commits Smoke-Punkte 3, 4, 5, 10 erneut, plus 4.3.D (Health-curl) und 4.3.E (`cli show` State-Verifikation).
5. **Phase-4.3-PASS-Bedingung:** Smoke 3 ✅ PASS, Smoke 5 ✅ PASS, Smoke 10 mit explizitem Bundle-Log nicht mehr by-Inference, Smoke 4 mit S2-Health ✅ healthy, State-Drift behoben.

### Bonus-Befunde — Operator-Entscheidung: Mit-Fix in BL-046

Ursprünglich als "separate Backlog-Items" notiert. **Korrektur 2026-04-28:** Operator-Entscheidung Variante 2 — alle Bonus-Befunde werden als Phase-4.3-Sub-Items in dieser Session mit gefixt (4.3.D, 4.3.E, 4.3.F oben):

- **State-Update-Drift** → 4.3.E
- **S2-Health-Endpoint-Design** → 4.3.D
- **M²-Bundle-Logging** → 4.3.F

**Behoben in Session, kein Carry-out:**
- **MCP-Konfig-Drift (Slice-1-Carry-out):** Konfig-Change `claude_desktop` → `external_1`. Charter-konform. Doku-Update in master.md "Known Issue" und Phase-5 Charter-Closure-Item.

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

## Aktueller Stand (2026-04-28, Triangle Review Outcome)

Smoke wurde durchgeführt, Verdict ist **FAIL** (UI-Schicht-Drift + Bonus-Befunde). Sechs Carry-out-Items (4.3.A bis 4.3.F) waren in der Gate-Auswertung definiert.

**Operator-Position 2026-04-28 vormittags** war Variante 2 ("alle sechs Sub-Items in dieser Session mit fixen, keine Auslagerung"). **Diese Position wurde durch Triangle Review (ChatGPT, Gemini) am Nachmittag des 2026-04-28 revidiert.** Beide Reviewer konvergierten unabhängig auf **Path α′ + γ**:

- **Path α′ (BL-046 v1 Closure auf aktueller Branch):** drei UI-Quick-Fixes für 4.3.A/B/C als minimaler Stabilisierungspatch.
- **Path γ (BL-051 als neuer Backlog-Item):** D/E/F deferred, vollständige UI Consumer Boundary Rebuild in eigenem Branch.

**Strukturelle Begründung:** Inventur ergab sieben Boundary-Verletzungen in drei Gruppen — D/E/F sind nicht isolierte Smoke-Bugs, sondern Symptome eines fehlenden UI-Stable-DTO-Layers an S2 plus parallel Truth Sources im UI. ChatGPT explizit: *"D/E/F nur, wenn sie unmittelbare Smoke-Blocker sind, nicht als Architekturumbau."* Authoritative Spec für BL-051: `workspace/BL-046_Governance_Process_v1.0.md` (v1.0, APPROVED, 830 Zeilen, Target-Architecture-CONFORMANT).

### Finale Sub-Item-Klassifikation

| Sub-Item | Status | Pfad |
|---|---|---|
| 4.3.A — UI-Header-Drift | in scope | Path α′ (BL-046 v1) |
| 4.3.B — UI-Chat-Request-Drift | in scope | Path α′ (BL-046 v1) |
| 4.3.C — UI-Wording "Active Profile" | in scope | Path α′ (BL-046 v1) |
| 4.3.D — S2-Health-Endpoint Ollama-optional | deferred | BL-051 (S2-DTO-Schicht-Überholung) |
| 4.3.E — runtime_status State-Update-Pfad | deferred | BL-051 (OD-1: Per-Client als Live-Wahrheit, Per-Profile diagnostisch) |
| 4.3.F — M²-Bundle-Logging | deferred | BL-051 (M² Observability, Telemetry-Gaps) |

### Smoke-Re-Run-Kriterium für BL-046 v1 Closure (revidiert)

Nur **Smoke 3 + Smoke 5** müssen PASS sein, damit BL-046 v1 schließen kann:

- **Smoke 3 (UI-Status):** GovernanceTab öffnen, DevTools Network Tab — keine 403er auf `/access/ops/*`. Active Profile zeigt Display-Name.
- **Smoke 5 (Chat-End-to-End):** Profil mit running-State auswählen, Chat-Message senden. HTTP 200 mit Modell-Antwort, kein "M2Client.execute: options.runtime is required"-Error.

**Smoke 4 (S2-Health) und Smoke 10 (Bundle-Logging) sind nicht mehr v1-Pflicht** — sie wandern mit D/E/F in BL-051 und werden dort durch die DTO-Schicht-Migration im UI Consumer Boundary Rebuild adressiert.

Nächster Schritt: drei UI-Quick-Fixes (Path α′ Code-Patch), dann Smoke 3 + 5 Re-Run, dann Phase 5 Cleanup, dann Merge `feature/bl-046` → `master`, Tag `v1.53.0`. Danach BL-051 in eigenem Branch starten gemäß Process Doc v1.0 §10 Sequenz.

---

**End of Phase 4.3 Smoke Protocol.**
