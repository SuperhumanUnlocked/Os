# Handoff Prompt: Phase 2.9.2.1 Router Multi-Runtime

**Datum:** 2025-01-25  
**Status:** Spark Scripts READY, Router Implementation PENDING

---

## 1. Projektstatus

### Abgeschlossen ✅
- **Spec 2.9.2.1** finalisiert (v1.1.0 mit ChatGPT Review Feedback)
- **Spark Scripts** erstellt und getestet:
  - `vllm_qwen32b_start.sh` - funktioniert ✅
  - `vllm_stop.sh` - funktioniert ✅
  - `install_profiles.sh` - Bug gefixt (count++ → count+=1) ✅
- **Git Status:**
  - `D:\ai` Branch: `feature/phase-2.9.2-multi-runtime` (sauber)
  - `D:\ai\spark` Branch: `main` (sauber)

### Nächster Schritt
**Phase 1: Router Service Core Implementation** auf `D:\ai\Gepetto\services\router\`

---

## 2. Wichtige Dateien

### Spezifikation
```
D:\ai\workspace\2.9.2.1 Router UI Upgrade for Multiple Runtimes Subpackage 1 Core Runtime Plane.md
```
- Version: v1.1.0
- Enthält: Pydantic Models, SSHRunner, RuntimeManager, API Endpoints

### Spark Scripts (deployed)
```
D:\ai\spark\profiles\
├── README.md
├── install_profiles.sh
├── vllm_qwen32b_start.sh
└── vllm_stop.sh
```

### Dokumentation (Referenz)
```
D:\ai\spark\Spark_Model_Matrix_vLLM.md      # vLLM Config Details
D:\ai\spark\Spark_Runtime_Comparison.md     # vLLM vs TRT Vergleich
```

### Router Service (zu implementieren)
```
D:\ai\Gepetto\services\router\
├── service.py                  # FastAPI entry point (existiert)
├── config/
│   ├── router.yaml            # legacy (existiert)
│   └── runtimes.yaml          # NEU - primary config
├── core/
│   ├── __init__.py
│   ├── config_loader.py       # NEU - runtimes.yaml loader
│   ├── models.py              # NEU - Pydantic models
│   ├── ssh_runner.py          # NEU - SSHRunner
│   ├── runtime_manager.py     # NEU - RuntimeManager + HeavyState
│   └── context.py             # NEU - App Context
├── api/
│   ├── __init__.py
│   ├── heavy.py               # NEU - /api/heavy/*
│   ├── ollama.py              # NEU - /api/ollama/*
│   └── health.py              # NEU - /api/health
```

---

## 3. Kritische Konfiguration

### SSH Key (Windows → Spark)
```yaml
key_path: "%USERPROFILE%/.ssh/id_ed25519_gepetto"  # NICHT id_ed25519!
known_hosts_path: "%USERPROFILE%/.ssh/known_hosts"
```

### Spark Connection
```yaml
host: "192.168.50.197"
user: "gepetto"
port: 22
scripts_dir: "/opt/gepetto/profiles"
```

### vLLM kritische Flags (für NVFP4 Modelle)
```bash
--quantization modelopt    # PFLICHT für NVFP4
--dtype bfloat16          # Empfohlen
--gpu-memory-utilization 0.70
--max-model-len 4096
--kv-cache-dtype fp8
```

### Erwarteter VRAM
- util=0.30 → ~35 GB
- util=0.70 → ~83 GB (beides korrekt!)

---

## 4. Implementation Reihenfolge (Phase 1)

1. **core/models.py** - Pydantic Models (aus Spec Section 5)
2. **config/runtimes.yaml** - Config File (aus Spec Section 4)
3. **core/config_loader.py** - Loader mit Path-Expansion + Fallback
4. **core/ssh_runner.py** - SSH Execution (aus Spec Section 7)
5. **core/runtime_manager.py** - State Machine (aus Spec Section 8)
6. **api/heavy.py** - Heavy Endpoints (aus Spec Section 9.2)
7. **api/ollama.py** - Ollama Endpoints (aus Spec Section 9.3)
8. **api/health.py** - Health Endpoint (aus Spec Section 9.4)
9. **Integration** in service.py

---

## 5. Definition of Done (Kurzfassung)

### Must Have
- [ ] runtimes.yaml wird geladen (Fallback auf router.yaml)
- [ ] SSHRunner: Connect, execute_script, script_exists
- [ ] RuntimeManager: State Machine STOPPED→STARTING→CHECKING→WARMING→READY
- [ ] RuntimeManager: Task Registry + Cancel Support
- [ ] API: GET /api/heavy/profiles, GET /api/heavy/status
- [ ] API: POST /api/heavy/load (202), POST /api/heavy/stop
- [ ] API: POST /api/heavy/chat (503 wenn nicht READY)
- [ ] API: GET /api/ollama/models, POST /api/ollama/chat
- [ ] API: GET /api/health

### Integration Test
- [ ] vLLM Profile lädt bis READY (via API)
- [ ] Stop während Load → Cancel + Stop
- [ ] Container auf Spark verifiziert (docker ps)

---

## 6. Git Workflow

### Für D:\ai (Router Code)
```powershell
cd D:\ai
# Bereits auf Branch: feature/phase-2.9.2-multi-runtime
git add <files>
git commit --no-verify -m "feat(router): <message>"
git push origin feature/phase-2.9.2-multi-runtime
```

### Für D:\ai\spark (nur wenn neue Scripts)
```powershell
cd D:\ai\spark
git add profiles/
git commit --no-verify -m "feat(profiles): <message>"
git push origin main
```

### Deployment auf Spark
```bash
cd ~/gepetto-spark
git stash
git pull origin main
git stash pop
chmod +x ./profiles/*.sh
./profiles/install_profiles.sh
```

---

## 7. Preconditions (bereits verifiziert ✅)

| Check | Status |
|-------|--------|
| SSH Key `id_ed25519_gepetto` | ✅ existiert |
| SSH Login ohne Passwort | ✅ funktioniert |
| Ollama erreichbar | ✅ 7 Models |
| `/opt/gepetto/profiles/` | ✅ erstellt |
| HF_TOKEN auf Spark | ✅ vorhanden |
| vLLM Start/Stop Scripts | ✅ getestet |

---

## 8. Bekannte Fallstricke

1. **SSH Key Name:** `id_ed25519_gepetto` nicht `id_ed25519`
2. **Bash count++:** Mit `set -e` → `((count+=1))` verwenden
3. **vLLM NVFP4:** Ohne `--quantization modelopt` → 108GB statt 35GB
4. **Git auf Spark:** Immer `git stash` vor `git pull` wegen chmod

---

**Nächste Aktion:** Implementation von `core/models.py` basierend auf Spec Section 5
