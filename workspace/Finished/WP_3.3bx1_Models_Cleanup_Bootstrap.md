# WP 3.3bx1 — Development Concept: Modelle + Cleanup + Bootstrap

**Version:** v1.0 (Triangle Review APPROVED)  
**Date:** 2026-03-21  
**Author:** Claude (Concept + IST-Analyse), Mirko (Scope & Decisions)  
**Reviewers:** ChatGPT (Approved w/ corrections), Gemini (Approved w/ VETO on AP-3a)  
**Status:** APPROVED — Ready for implementation  
**Prerequisite:** WP 3.3a + 3.3ax complete (v3.3a.0)  
**Successor:** WP 3.3bx2 (Toolshop Harmonisierung) — separate Chat-Session  
**Goal:** Quick Wins + Bootstrap-Infrastruktur als Basis für Toolshop + Write Access

---

## 1. Context & Motivation

WP 3.3a delivered end-to-end Worker execution: UI → M² → S5 → vLLM + Tools. Before enabling Write Access (WP 3.3b), infrastructure debts must be resolved. WP 3.3bx is in zwei Sessions aufgeteilt:

- **3.3bx1** (dieses Concept): Fehlende Modelle, toter Code, dynamischer Workspace Root
- **3.3bx2** (separate Session): Toolshop Harmonisierung (zentrales Tool Registry)

**Vier Arbeitspakete:**

| AP | Strang | Aufwand | Komplexität | Charakter |
|----|--------|---------|-------------|-----------|
| AP-1a | Qwen3-32B als Worker | ~1-2h | Trivial | 2 YAML-Einträge |
| AP-1b | Nemotron Korrektur + Deployment | ~3-6h | Mittel | Revalidation + Debug + Smoke-Test |
| AP-2 | Cleanup: `HeavyClient.chat()` | ~20min | Trivial | Chirurgisch, 0 Tests betroffen |
| AP-3 | Bootstrap: Dynamischer Workspace Root | ~3-4h | Niedrig-Mittel | S5→S1 HTTP, existierender Preflight |

---

## 2. IST-Analyse

### 2.1 Fehlende Worker-Modelle

**Qwen3-32B-FP4 (Spike #5: 5/5, ~10 t/s)**

| Schicht | Datei | Status |
|---------|-------|--------|
| MK Governance | `MK/policies/worker_models.yaml` | ❌ FEHLT |
| S5 Execution | `EC/workerbee/profiles/execution_profiles.yaml` | ❌ FEHLT |
| S2 Runtime | `EC/router/config/runtimes.yaml` | ✅ `vllm-qwen32b-fp4`, tools: true |
| Spark Script | `Spark/profiles/vllm_qwen32b_start.sh` | ✅ vorhanden |

**Lücke:** Nur MK + S5 Profil fehlen. Reine Config-Ergänzung.

**Nemotron-3-Nano-30B (Spike #4: 4/5, ~42 t/s)**

| Schicht | Datei | Status | Problem |
|---------|-------|--------|---------|
| MK Governance | `MK/policies/worker_models.yaml` | ✅ vorhanden | ⚠️ model_id falsch |
| S5 Execution | `EC/workerbee/profiles/execution_profiles.yaml` | ✅ vorhanden | ⚠️ Quantisierung falsch |
| S2 Runtime | `EC/router/config/runtimes.yaml` | ❌ FEHLT | — |
| Spark Script | `Spark/profiles/` | ❌ FEHLT | — |
| Spark Spec | `Spark/agent/specs/` | ❌ FEHLT | — |

**⚠️ KRITISCHE Diskrepanzen (Spike-Report vs. bestehende Config):**

| Parameter | Spike-Report (funktionierend) | S5 Execution Profile (aktuell) |
|-----------|-------------------------------|-------------------------------|
| **Model-ID** | `nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B-FP8` | MK: `nvidia/Nemotron-3-Nano-30B` ❌ |
| **Quantisierung** | Keine (FP8 nativ) | `quantization: modelopt` ❌ |
| **Dtype** | Nicht gesetzt | `dtype: bfloat16` ❌ |
| **KV-Cache** | `--kv-cache-dtype auto` | `kv_cache_dtype: fp8` ❌ |
| **GPU Memory** | `0.80` | `0.90` ⚠️ |

**Ursache:** S5 Execution-Profile wurde von Qwen3-NVFP4 kopiert. Nemotron ist FP8 nativ.

### 2.2 Cleanup: `HeavyClient.chat()`

`EC/ui/js/services/heavy-client.js` — Klasse mit 6 Methoden, 5 aktiv genutzt, `chat()` nirgends aufgerufen.

**IST-Analyse (Code-verifiziert):**
- ✅ Keine Python-Tests referenzieren `HeavyClient` (0 Treffer in test_*.py)
- ✅ Keine JS-Testdateien in `EC/ui/` vorhanden
- ✅ `grep -R ".chat("` über gesamtes `EC/ui/js/`: 1 Treffer, nur Kommentar in m2-client.js

### 2.3 Bootstrap: Dynamischer Workspace Root

Worker bekommt nirgends mitgeteilt, was der Workspace Root ist. `Gepetto/` Referenzen in `worker_instructions.yaml` sind korrekte relative Pfade, aber die Korrelation ist implizit.

**S1 `/health` Endpoint (IST):**
```python
@app.get("/health")
async def health(...):
    return {
        "status": "healthy",
        "workspace_configured": bool(config["workspace"]["root"])
        # workspace_root Wert wird NICHT exponiert
    }
```

**S5 Preflight (IST):**
- `check_s1_health(s1_base_url)` ruft S1 `/health` bereits auf
- Response wird nur auf `status == "healthy"` geprüft
- `workspace_root` könnte trivial extrahiert werden

---

## 3. Design-Entscheidungen (Triangle Review APPROVED)

| ID | Entscheidung | Begründung | Reviewer |
|----|-------------|------------|----------|
| D-1 | Qwen3-32B als Worker, `status: supported` | Spike 5/5. Langsam aber korrekt für tiefe Analysen. | Gemini + ChatGPT |
| D-2 | Nemotron model_id: `nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B-FP8` | Spike-ID = Ground Truth. Infrastruktur-Realität schlägt fehlerhafte Config. | Gemini |
| D-3 | Nemotron ohne nano_v3 Plugin | YAGNI. Spike 4/5 ohne. Plugin bleibt Backlog. | Gemini + ChatGPT |
| D-4 | Cleanup: nur `chat()` entfernen, Klasse bleibt | 5/6 Methoden aktiv. | alle |
| D-5 | **Bootstrap: S5 holt workspace_root von S1 via HTTP** | **VETO Gemini gegen M²→S1 Filesystem-Zugriff.** S5 redet ohnehin mit S1 (Tools). S1 `/health` exponiert workspace_root. S5 extrahiert im Preflight. M² ist komplett raus. | **Gemini VETO** |

### D-5 Detail: Warum S5→S1, nicht M²→S1

Claudes ursprünglicher Vorschlag (M² liest `service.yaml` von Festplatte) war ein **architektonischer Kurzschluss:**
- M² (Tier 1, Orchestration) greift auf S1-internes Dateisystem (Tier 2, Execution) zu
- Durchbricht HTTP-Boundary zwischen Services
- Bricht bei Refactor oder Multi-Machine-Deployment

**Korrekte Lösung:** S5 fragt S1 `/health` im Preflight (macht es ohnehin), extrahiert `workspace_root`, injiziert in LLM-Context. Kein M²-Involvement.

---

## 4. Implementierungsplan

### AP-0: Feature Branch

```
git checkout -b feature/3.3bx1 master
```

---

### AP-1a: Qwen3-32B als Worker aktivieren

| Datei | Aktion |
|-------|--------|
| `MK/policies/worker_models.yaml` | Neues Profil `qwen3_32b_fp4`: capabilities: [chat, worker], context_limit: 32768, status: supported |
| `EC/workerbee/profiles/execution_profiles.yaml` | Neues Profil `qwen3_32b_fp4`: parser: hermes, quantization: modelopt, dtype: bfloat16, kv_cache_dtype: fp8, gpu_memory: 0.85, max-model-len: 32768 |

Keine S2/Spark-Änderungen — Profil existiert bereits als `vllm-qwen32b-fp4`.

**Definition of Done AP-1a:**
- [ ] MK + S5 Profile vorhanden
- [ ] `pytest` Gesamttest: 541+ Tests grün
- [ ] M² `/api/profiles` zeigt Qwen3-32B mit `worker_ready: true`

---

### AP-1b: Nemotron — Revalidation + Korrektur + Deployment

**AP-1b.0: Spike Revalidation (VOR Deployment)**

Spike-Command auf Spark manuell re-testen:
```bash
source ~/.config/gepetto/secrets.env
docker run --name vllm_nemotron_reval -d \
  --gpus all --ipc=host --network host \
  --ulimit memlock=-1 --ulimit stack=67108864 \
  -e HF_TOKEN="$HF_TOKEN" \
  -v ~/trtllm/hf-cache:/root/.cache/huggingface \
  nvcr.io/nvidia/vllm:26.02-py3 \
  vllm serve nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B-FP8 \
    --host 0.0.0.0 --port 8001 --trust-remote-code \
    --gpu-memory-utilization 0.80 --max-model-len 16384 \
    --kv-cache-dtype auto \
    --enable-auto-tool-choice --tool-call-parser qwen3_coder
```

Checkliste:
- [ ] Container startet ohne Error
- [ ] `curl http://127.0.0.1:8001/v1/models` zeigt korrektes Modell
- [ ] Mindestens 1 Tool-Call via Worker-Task erfolgreich
- [ ] VRAM-Verbrauch ~28 GB (nicht >50 GB)
- [ ] Ähnliche Performance wie Spike (~42 t/s)

**Wenn Revalidation fehlschlägt:** AP-1b wird zu einem Investigationsticket. Nicht blindlings Profil deployen.

**AP-1b.1: Config-Korrekturen**

| Datei | Aktion | Repo |
|-------|--------|------|
| `MK/policies/worker_models.yaml` | model_id → `nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B-FP8` | Main |
| `EC/workerbee/profiles/execution_profiles.yaml` | Korrektur: quantization: null, dtype: null, kv_cache_dtype: auto, gpu_memory: 0.80 | Main |
| `EC/router/config/runtimes.yaml` | Neues Heavy-Profil `vllm-nemotron-nano30b` | Main |

**Korrigiertes S5 Execution Profile:**
```yaml
nemotron_nano_30b:
    parser: qwen3_coder
    reasoning_parser: null
    fc_capability: native
    quantization: null               # FP8 nativ, kein modelopt
    dtype: null                      # FP8 nativ, kein dtype-override
    kv_cache_dtype: auto             # Spike: auto, nicht fp8
    vllm_flags:
      - "--enable-auto-tool-choice"
      - "--tool-call-parser qwen3_coder"
      - "--gpu-memory-utilization 0.80"
      - "--max-model-len 16384"
    quirks:
      - "high_vram: ~28GB, limits concurrent use"
      - "context_16k_better_than_32k: spike finding"
```

**AP-1b.2: Spark-Deployment**

| Datei | Aktion | Repo |
|-------|--------|------|
| `Spark/profiles/vllm_nemotron_nano30b_start.sh` | NEU — basierend auf Spike-Command | Spark |
| `Spark/agent/specs/vllm_nemotron_nano30b.yaml` | NEU — Agent-Spec | Spark |

**Definition of Done AP-1b:**
- [ ] Spike Revalidation bestanden (AP-1b.0)
- [ ] MK model_id korrigiert
- [ ] S5 Execution Profile korrigiert (kein modelopt, kein bfloat16)
- [ ] S2 Heavy-Profil vorhanden
- [ ] Spark Start-Script + Agent-Spec deployed
- [ ] `pytest` Gesamttest: 541+ Tests grün
- [ ] M² `/api/profiles` zeigt Nemotron mit `worker_ready: true`
- [ ] E2E Smoke-Test: Container startet, Health OK, mindestens 1 Tool-Call erfolgreich
- [ ] Kein Fallback auf Chat-Pfad

---

### AP-2: Cleanup — `HeavyClient.chat()` entfernen

| Datei | Aktion |
|-------|--------|
| `EC/ui/js/services/heavy-client.js` | `chat()` Methode (Zeilen ~93–112) entfernen. JSDoc Header aktualisieren. |
| `EC/ui/js/services/m2-client.js` | Kommentar aktualisieren → "HeavyClient.chat() REMOVED in WP 3.3bx" |

**Definition of Done AP-2:**
- [ ] `chat()` Methode entfernt
- [ ] `grep -R ".chat(" EC/ui/` bestätigt: 0 Aufrufer
- [ ] `pytest` Gesamttest: 541+ Tests grün
- [ ] UI startet ohne JS-Fehler (Browser Console clean)
- [ ] Worker E2E Flow funktioniert (Regression)

---

### AP-3: Bootstrap — Dynamischer Workspace Root via S1 HTTP

**Architektur (Post-VETO):**

```
S1 /health → { workspace_root: "D:\\Lab" }
         ↑
S5 preflight.py check_s1_health() → extrahiert workspace_root
         ↓
S5 worker_loop.py → injiziert als Context-Block vor Task
```

M² ist **nicht** involviert. S5 redet direkt mit S1 (wie bei allen Tool-Calls).

**AP-3a: S1 Health Endpoint erweitern**

| Datei | Aktion |
|-------|--------|
| `EC/file_service/adapters/http_adapter.py` | `/health` Response: `workspace_root: config["workspace"]["root"]` hinzufügen |

```python
@app.get("/health")
async def health(request, config=Depends(get_config)):
    return {
        "status": "healthy",
        "service": "Gepetto Access Service",
        "version": "1.0.0",
        "http_enabled": config["http"]["enabled"],
        "ip_allowlist_count": len(config["http"]["allowed_ips"]),
        "workspace_configured": bool(config["workspace"]["root"]),
        "workspace_root": config["workspace"]["root"],       # NEU
    }
```

**AP-3b: S5 Preflight extrahiert workspace_root**

| Datei | Aktion |
|-------|--------|
| `EC/workerbee/preflight.py` | `check_s1_health()` gibt jetzt auch `workspace_root` zurück. `PreflightResult` bekommt neues Feld `workspace_root: str | None`. |

```python
def check_s1_health(s1_base_url: str) -> tuple[PreflightCheck, str | None]:
    """Check S1 health AND extract workspace_root."""
    url = f"{s1_base_url}/health"
    try:
        resp = httpx.get(url, timeout=PREFLIGHT_TIMEOUT)
        if resp.status_code == 200:
            data = resp.json()
            if data.get("status") == "healthy":
                workspace_root = data.get("workspace_root")
                return (
                    PreflightCheck("s1_health", True, "healthy"),
                    workspace_root,
                )
            return PreflightCheck("s1_health", False, f"unhealthy: {data}"), None
        return PreflightCheck("s1_health", False, f"HTTP {resp.status_code}"), None
    except Exception as e:
        return PreflightCheck("s1_health", False, str(e)[:200]), None
```

`run_preflight()` sammelt `workspace_root` und gibt es in `PreflightResult` weiter.

**AP-3c: S5 Worker Loop injiziert workspace_root**

| Datei | Aktion |
|-------|--------|
| `EC/workerbee/worker_loop.py` | Nach Preflight: `workspace_root` aus PreflightResult nutzen, als Context-Block vor Task injizieren |

**Injection-Punkt in worker_loop.py (nach Preflight-Check):**
```python
# --- Workspace Context (AP-3, WP 3.3bx1) ---
workspace_root = preflight_result.workspace_root
workspace_info = ""
if workspace_root:
    workspace_info = (
        f"The workspace root is: {workspace_root}\n"
        f"All tool paths MUST be relative to this root.\n"
        f"Do NOT use absolute system paths.\n\n"
    )

# Pre-task context mit workspace info
task_content = request.task
if request.bootstrap.pre_task_context or workspace_info:
    prefix = workspace_info + (request.bootstrap.pre_task_context or "")
    task_content = f"{prefix}\n\n{request.task}"
```

**AP-3d: Worker Instructions Hinweis**

| Datei | Aktion |
|-------|--------|
| `MK/policies/worker_instructions.yaml` | `codebase_overview`: Hinweis ergänzen: "All paths below are relative to the workspace root provided at task start." |

**Definition of Done AP-3:**
- [ ] S1 `/health` liefert `workspace_root` Feld
- [ ] S5 Preflight extrahiert `workspace_root` aus S1 Response
- [ ] `PreflightResult` enthält `workspace_root`
- [ ] Worker Loop injiziert Workspace-Context vor Task
- [ ] `pytest` Gesamttest: 541+ Tests grün
- [ ] Neue Tests: S1 Health mit workspace_root, S5 Preflight Extraktion
- [ ] E2E: Worker nutzt korrekte Pfade (bestehender Smoke-Test)
- [ ] M² ist NICHT beteiligt (kein Filesystem-Zugriff auf S1-Config)

---

### AP-4: Docs + Merge + Tag

| Aktion | Datei |
|--------|-------|
| `master.md` §6 aktualisieren | Current Ops, Test Baseline, Last Completed |
| `Phase3_Strategic_Plan.md` | WP 3.3bx1 als Completed |
| Merge + Tag | `git merge feature/3.3bx1`, Tag `v3.3bx1.0` |
| Handoff | Für WP 3.3bx2 (Toolshop) |

---

## 5. Betroffene Dateien

### Main Repo (`D:\Lab`)

| Datei | AP | Aktion |
|-------|----|--------|
| `Gepetto/MK/policies/worker_models.yaml` | 1a, 1b | Qwen3-32B hinzufügen; Nemotron model_id korrigieren |
| `Gepetto/EC/workerbee/profiles/execution_profiles.yaml` | 1a, 1b | Qwen3-32B hinzufügen; Nemotron Quantisierung korrigieren |
| `Gepetto/EC/router/config/runtimes.yaml` | 1b | Nemotron Heavy-Profil |
| `Gepetto/EC/ui/js/services/heavy-client.js` | 2 | `chat()` entfernen |
| `Gepetto/EC/ui/js/services/m2-client.js` | 2 | Kommentar aktualisieren |
| `Gepetto/EC/file_service/adapters/http_adapter.py` | 3a | `/health`: workspace_root Feld |
| `Gepetto/EC/workerbee/preflight.py` | 3b | workspace_root aus S1 extrahieren |
| `Gepetto/EC/workerbee/worker_loop.py` | 3c | Workspace Context injizieren |
| `Gepetto/MK/policies/worker_instructions.yaml` | 3d | Hinweis auf dynamischen Root |

### Spark Repo (`D:\Lab\Spark`)

| Datei | AP | Aktion |
|-------|----|--------|
| `profiles/vllm_nemotron_nano30b_start.sh` | 1b | NEU |
| `agent/specs/vllm_nemotron_nano30b.yaml` | 1b | NEU |

### NICHT betroffen (Post-VETO)

| Datei | Grund |
|-------|-------|
| `M2/service.py` | M² liest keinen workspace_root mehr |
| `M2/flow/execution_router.py` | Bootstrap-Payload unverändert |
| `EC/workerbee/result_envelope.py` | Kein neues Bootstrap-Feld in Dataclass |
| `EC/workerbee/http_adapter.py` | Kein neues Bootstrap-Feld in Pydantic Model |

---

## 6. Risiken & Mitigationen

| Risiko | Likelihood | Impact | Mitigation |
|--------|-----------|--------|------------|
| Nemotron Spike nicht mehr reproduzierbar | Mittel | AP-1b blockiert | AP-1b.0 Revalidation VOR Profil-Deployment. Fail → Investigationsticket. |
| Nemotron model_id auf HuggingFace geändert | Niedrig | Container findet Modell nicht | Verifizierung in AP-1b.0 via `curl /v1/models` |
| S1 /health Erweiterung bricht existierende Consumer | Niedrig | Health-Checks schlagen fehl | Additives Feld, keine Breaking Change. Bestehende Felder unverändert. |
| Preflight-Signatur-Änderung bricht S5 Tests | Mittel | Test-Failures | `check_s1_health()` Return-Typ ändert sich → alle Aufrufer anpassen |
| Worker Loop Injection bricht bestehende Tests | Niedrig | Test-Failures | workspace_root = None → kein Injection (Safe Default) |

---

## 7. Testing Checklist

| Check | AP | Kriterium |
|-------|----|-----------|
| Config 30 | all | Grün |
| EC 393+ | all | Grün (neue Tests für S1 Health, S5 Preflight) |
| M2 82+41+35 | all | Grün (unverändert) |
| E2E Worker Qwen3-8B | 3 | Bestehender Smoke-Test bestanden |
| E2E Worker Qwen3-32B | 1a | Modell startet + Tool-Call erfolgreich |
| E2E Worker Nemotron | 1b | Modell startet + Tool-Call erfolgreich |
| UI Regression | 2 | Browser Console clean, Worker Flow OK |
| M² `/api/profiles` | 1 | Beide neuen Modelle sichtbar |
| Spike Revalidation | 1b | Checkliste AP-1b.0 bestanden |
| S1 `/health` | 3a | Response enthält `workspace_root` |

---

## 8. Relevante Code-Dateien für Implementierungs-Session

```
# AP-1: Fehlende Modelle
d:\Lab\Gepetto\MK\policies\worker_models.yaml
d:\Lab\Gepetto\EC\workerbee\profiles\execution_profiles.yaml
d:\Lab\Gepetto\EC\router\config\runtimes.yaml
d:\Lab\Spark\profiles\vllm_qwen8b_start.sh               # Template für Nemotron
d:\Lab\Spark\agent\specs\vllm_qwen32b.yaml                # Template für Nemotron

# AP-2: Cleanup
d:\Lab\Gepetto\EC\ui\js\services\heavy-client.js
d:\Lab\Gepetto\EC\ui\js\services\m2-client.js

# AP-3: Bootstrap (Post-VETO: S5→S1 HTTP)
d:\Lab\Gepetto\EC\file_service\adapters\http_adapter.py    # S1 /health erweitern
d:\Lab\Gepetto\EC\workerbee\preflight.py                   # workspace_root extrahieren
d:\Lab\Gepetto\EC\workerbee\worker_loop.py                 # Context injizieren
d:\Lab\Gepetto\MK\policies\worker_instructions.yaml        # Hinweis ergänzen
d:\Lab\Gepetto\EC\file_service\config\service.yaml         # workspace.root Quelle (Read-only Referenz)
```

---

## 9. Triangle Review Log

| Reviewer | Urteil | Kernpunkte |
|----------|--------|------------|
| **ChatGPT** | Approved w/ corrections | AP-1b unterschätzt → Spike Revalidation Step. Definition of Done pro AP. Worker Loop Wording stärker. |
| **Gemini** | Approved w/ **VETO AP-3a** | M² darf nicht S1-Config von Festplatte lesen → Option B (S5→S1 HTTP). Qwen3-32B: ja. Nemotron-ID: Spike. nano_v3: ohne. |
| **Claude** | Alle Punkte akzeptiert | VETO korrekt. Spike Revalidation aufgenommen. DoD ergänzt. M² komplett aus AP-3 entfernt. |
| **Mirko** | Scope-Entscheidung | Keine Extra-Kategorien für Worker-Typen. Einziger Nutzer, Experimentiersystem. |
