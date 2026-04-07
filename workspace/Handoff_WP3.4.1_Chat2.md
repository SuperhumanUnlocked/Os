# Handoff: Phase 3.4.1 — Chat 2 von 3

Du bist Claude in einem Implementierungs-Chat für Gepetto OS.

---

## Was gerade passiert ist (Chat 1)

Chat 1 hat AP-1 bis AP-3 geliefert:

- **AP-1** ✅ Target Architecture v1.1 — §3a Device-Local Agents (Rollenformel, Agent-Taxonomie, Inference-Pfad-Invariant)
- **AP-2** ✅ 6 Runtime Endpoints in `Spark/agent/app/api/runtime.py` — exec-script, container-status, ollama start/stop/status/models
- **AP-3** ✅ 16 Tests in `Spark/agent/tests/test_runtime.py` — alle grün, keine Warnungen
- **Bonus:** Pydantic ConfigDict + FastAPI lifespan Deprecation-Fixes, venv-Konsolidierung (gepetto-bench → venv), httpx+requests+pytest in requirements.txt
- **Agent2 deployed und verifiziert** — Smoke Test von Windows erfolgreich:
  - `GET /health` → healthy
  - `GET /runtime/ollama/status` → active
  - `GET /runtime/ollama/models` → 7 Modelle, reachable=true

---

## Kontext

Phase 3.4.1 "Unified Runtime Management" — Konzept v0.5, Triangle Review APPROVED. SSH-Elimination aus S2, M² Routing-Generalisierung für alle Runtimes, UI-Konsolidierung.

**Agent2 ist live auf Spark (192.168.50.151:8000).** Die neuen `/runtime/*` Endpoints sind erreichbar. Chat 2 kann sicher gegen sie arbeiten.

---

## Bootstrap — Diese Dateien zuerst lesen

1. `D:\Lab\workspace\master.md` (immer zuerst)
2. `D:\Lab\workspace\WP_3.4.1_Unified_Runtime_Management.md` (Konzept v0.5 — **die Wahrheit**)

**Dann für die Implementierung:**
3. `D:\Lab\Gepetto\EC\router\core\runtime_manager.py` (SSH-Callsites die ersetzt werden)
4. `D:\Lab\Gepetto\EC\router\core\ssh_runner.py` (wird gelöscht)
5. `D:\Lab\Gepetto\EC\router\service.py` (SSH-Wiring, wird vereinfacht)
6. `D:\Lab\Gepetto\EC\router\config\runtimes_schema.py` (SSHConfig, SparkConfig)
7. `D:\Lab\Gepetto\EC\router\config\runtimes_loader.py` (SSH config loading)
8. `D:\Lab\Gepetto\EC\router\core\__init__.py` (SSH exports)
9. `D:\Lab\Gepetto\config\runtime.json` (spark.ssh Block)
10. `D:\Lab\Gepetto\M2\service.py` (M² /execute Generalisierung)
11. `D:\Lab\Gepetto\EC\registry\store.py` (S0 — neue Methoden)
12. `D:\Lab\Gepetto\MK\policies\worker_governance.yaml` (Ollama Einträge)

---

## Arbeitspakete für diesen Chat

| AP | Title | Repo | Deliverable |
|----|-------|------|-------------|
| **AP-4** | S2 RuntimeManager Refactoring | Main | 3 SSH-Callsites → HTTP via `_agent_post()`/`_agent_get()` Helper. Constructor: `ssh` → `agent_url`. |
| **AP-5** | S2 SSH Deletion | Main | `ssh_runner.py` löschen, `SSHConfig` löschen, SSH config loading entfernen, SSH Wiring in `service.py` entfernen, `SparkConfig` vereinfachen, `runtime.json` spark.ssh Block entfernen |
| **AP-6** | S2 Regression Tests | Main | Mocks SSH→HTTP updaten. Alle 51 Router-Tests müssen grün sein. |
| **AP-7** | S0 Lookup + Auto-Sync | Main | `get_instances_by_model_id()` + Ollama auto-sync (register/remove). Tests. |
| **AP-8** | MK Governance | Main | Ollama Modelle in `worker_governance.yaml` |
| **AP-9** | M² Routing Generalization | Main | `/execute` für alle Runtimes. Ollama sync auf `/api/profiles` ONLY (IC-5). Response normalization (IC-13). Async HTTP (IC-12). |
| **AP-10** | M² Tests | Main | Ollama routing, daemon-down, unknown model, Heavy regression |

---

## Implementation Constraints (PFLICHT)

Aus dem Konzept v0.5, Section 4b:

- **IC-1:** `/api/profiles` sync ist best-effort, idempotent, non-blocking
- **IC-2:** `get_instances_by_model_id(device=None)` mit deterministischer Selektion
- **IC-5:** Ollama sync trigger ist `GET /api/profiles` ONLY, niemals `POST /execute`
- **IC-7:** M² darf keine Lifecycle-Logik akkumulieren
- **IC-12:** Alle M² HTTP calls müssen `httpx.AsyncClient` nutzen
- **IC-13:** `_normalize_response()` aus verifizierten S2 Response-Shapes bauen
- **IC-14:** Agent2 HTTP calls in RuntimeManager via `_agent_post()`/`_agent_get()` Helper
- **IC-15:** `scripts_dir` aus S2/SparkConfig entfernen. S2 sendet nur Script-Namen.

---

## Agent2 Endpoint-Referenz (live auf Spark)

| Endpoint | Method | Body/Params | Response |
|----------|--------|-------------|----------|
| `/runtime/exec-script` | POST | `{script, argv}` | `{returncode, stdout, stderr}` |
| `/runtime/container/{name}/running` | GET | — | `{name, running}` |
| `/runtime/ollama/start` | POST | — | `{success, message}` |
| `/runtime/ollama/stop` | POST | — | `{success, message}` |
| `/runtime/ollama/status` | GET | — | `{active, status}` |
| `/runtime/ollama/models` | GET | — | `{models, reachable}` (200) oder 503 |

**Base URL:** `http://192.168.50.151:8000`

---

## Was NICHT tun

- **KEINE Spark-Repo-Dateien ändern** — Agent2 ist fertig und deployed
- **KEINE S2 Ollama-Chat-Endpoints ändern** — die bleiben (S2 leitet Chat direkt an Ollama weiter)
- **KEIN `shell=True`** irgendwo
- **KEINE Dateien schreiben** bevor Inhalt besprochen ist
- **KEINE UI-Änderungen** — das ist Chat 3

---

## Invarianten

- **Test-Baseline Main:** 1000 Tests passing — muss nach jedem AP gehalten werden
- **Test-Baseline Spark:** 16 Tests passing (nicht anfassen in diesem Chat)
- **Agent2 läuft** auf 192.168.50.151:8000 — nicht restarten
- **AD-3.18:** Agent NICHT im Inference-Pfad. Chat: M² → S2 → Runtime.

---

## Abhängigkeiten innerhalb Chat 2

```
Stream B (sequentiell): AP-4 → AP-5 → AP-6
Stream C (parallel zu B): AP-7 → AP-8 → AP-9 → AP-10
```

AP-4 zuerst: RuntimeManager refactoren (SSH→HTTP), damit AP-5 (SSH löschen) sicher ist. AP-6 validiert mit den bestehenden Tests. Stream C (S0/MK/M²) kann parallel oder nach Stream B.

---

## Git-Workflow

Alles im **Main-Repo** (`D:\Lab`). Branch: `feature/unified-runtime-agent`.
Mirko führt Git-Befehle aus. Claude liefert die Commands mit korrektem Verzeichnis.
Pro AP: implementieren → Tests laufen lassen → commit → nächstes AP.

---

## Nächster Chat

| Chat | APs | Scope |
|------|-----|-------|
| **Chat 3** | AP-11 – AP-14 | UI-Konsolidierung + E2E + Docs (Main + Spark) |
