# Gepetto OS - Phase 2.9.2.1 Router Multi-Runtime - Chat-Übergabe

## Projekt-Kontext

Gepetto OS ist ein lokales AI-Ökosystem auf DGX Spark Hardware (ARM64, 128GB unified memory). 

Dual-Repository Struktur:
- D:\ai = Architecture Repo (Specs, Docs, Workspace)
- D:\ai\Gepetto = Code Repo (Services, Tools)

Entwicklung auf Windows, Deployment auf Spark (192.168.50.197) via Git-based Workflow.

## 6-Eyes Workflow

Rollen:
- ChatGPT: Strategische Design-Entscheidungen, Go/No-Go
- Claude: Implementation (Module, CLI, Tests)
- Mirko: Design-Notes, kritische Module, Production Testing, finale Entscheidung

Regeln:
- 1 Chat = 1 Modul/Feature
- Vor Code-Änderungen: Problemanalyse + Lösungsvorschlag mit ChatGPT absprechen
- Kein wildes Herumprobieren ohne Diagnose
- V1.4 Header Standard für alle Dateien

## Git Workflow

Immer auf Feature Branch arbeiten:

    git add [files]
    git commit --no-verify -m "conventional commit message"
    git push origin [branch]

Aktueller Branch: feature/phase-2.9.2-multi-runtime

## Phase 2.9.2.1 - Multi-Runtime Support

### Implementiert (Gates A-D)

| Gate | Komponente | Status |
|------|------------|--------|
| A | Config (runtimes.yaml, Schema, Loader) | ✅ Passed |
| B | SSHRunner (OpenSSH subprocess) | ✅ Passed |
| C | RuntimeManager (State Machine) | ✅ Passed |
| D | API Endpoints (/api/heavy/*, /api/ollama/*) | ⚠️ Bug |

### Das aktuelle Problem

RuntimeManager Health Check meldet "timeout - endpoint never became ready" obwohl:

1. vLLM Container läuft auf Spark (docker ps zeigt "Up")
2. Windows curl http://192.168.50.197:8001/v1/models → 200 OK
3. Test-NetConnection 192.168.50.197 -Port 8001 → TcpTestSucceeded: True
4. Python httpx.get() direkt → Status 200
5. ss -lntp auf Spark → 0.0.0.0:8001 LISTEN

FAZIT: Netzwerk ist NICHT das Problem. Der Bug ist im RuntimeManager Code.

### Verdächtige Stelle

runtime_manager.py, Methode _health_poll() ab Zeile ~350:
- Health Checks werden auf DEBUG geloggt (nicht sichtbar im normalen Output)
- Exceptions könnten geschluckt werden
- Eventuell falscher URL oder alte Config im Speicher

### Relevante Dateien

    D:\ai\Gepetto\services\router\
    ├── config/
    │   ├── runtimes.yaml          # Runtime-Konfiguration
    │   ├── runtimes_schema.py     # Pydantic Models
    │   └── runtimes_loader.py     # Config Loader
    ├── core/
    │   ├── ssh_runner.py          # SSH via OpenSSH subprocess
    │   └── runtime_manager.py     # State Machine + Health Poll (BUG HIER)
    ├── api/
    │   ├── heavy.py               # /api/heavy/* Endpoints
    │   └── ollama.py              # /api/ollama/* Endpoints
    └── service.py                 # FastAPI App + Wiring

### Config-Werte (runtimes.yaml)

    spark:
      host: "192.168.50.197"
      
    runtimes:
      heavy:
        health_defaults:
          backoff_sec: [2, 2, 2, ...] # 60x 2s = 120s polling
          timeout_sec: 180
        profiles:
          - id: "vllm-qwen32b-nvfp4"
            model_name: "nvidia/Qwen3-32B-FP4"
            health_url: "http://192.168.50.197:8001/v1/models"
            endpoint: "http://192.168.50.197:8001"

### Test-Befehle

Router starten (Terminal 1):

    cd D:\ai\Gepetto
    $env:PYTHONPATH = "D:\ai"
    .\venv\Scripts\python.exe -m uvicorn Gepetto.services.router.service:app --host 127.0.0.1 --port 8000

Tests (Terminal 2):

    Invoke-WebRequest -Uri "http://127.0.0.1:8000/api/heavy/stop" -Method POST
    Invoke-WebRequest -Uri "http://127.0.0.1:8000/api/heavy/load" -Method POST -ContentType "application/json" -Body '{"profile_id":"vllm-qwen32b-nvfp4"}'
    curl http://127.0.0.1:8000/api/heavy/status

Direkter httpx Test (dieser funktioniert!):

    .\venv\Scripts\python.exe -c "import httpx; r = httpx.get('http://192.168.50.197:8001/v1/models', timeout=5.0); print(f'Status: {r.status_code}')"

### Git Status

- Branch: feature/phase-2.9.2-multi-runtime
- Letzter Commit: "feat(router): add Heavy Slot runtime infrastructure"
- Uncommitted changes:
  - runtimes.yaml (backoff angepasst, model_name hinzugefügt)
  - runtimes_schema.py (model_name Feld)
  - runtime_manager.py (model_name usage)
  - api/heavy.py (model_name usage)

### Nächster Schritt

1. DEBUG Logging im _health_poll() aktivieren um zu sehen WAS genau fehlschlägt
2. NICHT wild Code ändern - erst Diagnose, dann mit ChatGPT Lösung absprechen

### Workspace Docs (in Claude Project Knowledge)

Diese Dateien sind im Claude Project vorgeladen:
- readme.md (Workflows, 6-Eyes)
- Phase2_Detailed_Spec.md (technische Specs)
- Architecture.md (System Overview)
- Template_Header.md (V1.4 Standard)
- File_Descriptions.md (File Inventory)

Status.md muss via MCP geladen werden (fs-local:read_text_file).
