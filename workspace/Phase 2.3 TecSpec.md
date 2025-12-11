# WP-2.3 – Local LLM UX & Performance

**Version:** v1.3.0  
**Date:** 2025-12-10  
**Status:** Complete (Experiment concluded: TensorRT non-viable on Spark/GB10)  
**Branch:** `feature/wp2.3-local-ux-perf` (retired)  
**Prerequisite:** Phase 2.2 complete (v2.2.5)

---

## 0. Executive Summary

**Ziel:** Lokale LLM-Nutzung soll sich **schnell** und **friktionsarm** anfühlen.

**Scope:**
- **Gruppe A (UI/UX):** Sofort spürbare Verbesserungen, backend-neutral — ✅ COMPLETE
- **Gruppe B (Backend):** TensorRT-LLM Experiment mit dokumentierter Entscheidung — ✅ COMPLETE (Result: Not viable)
- **Gruppe C (Optional):** Simple Log-Rotation

**Prinzipien:**
- UI-WPs haben Priorität (sofortiger Nutzen) — ✅ erledigt
- TensorRT-LLM ist **Experiment mit Entscheidungszwang** (nicht ergebnisoffen parken)
- Single-Stack Betrieb (Ollama ODER TensorRT-LLM, nie parallel)
- Klare Abbruchkriterien für Backend-Experiment (4h Regel)
- **Fail Loud**: Wenn gewähltes Backend nicht läuft → Fehler, kein stilles Fallback
- **Kein Auto-Detect** in dieser Phase (Future Work)
- `main` bleibt stabil, alle Arbeit auf Feature-Branch

**Ziel von Phase 2.3 (Backend):**
> "Phase 2.3 beantwortet die Frage, ob TensorRT-LLM auf der Spark stabil läuft und messbare Performancevorteile gegenüber Ollama bringt. Ergebnis ist eine dokumentierte Empfehlung: TensorRT als zweites Backend behalten oder verwerfen."

---

## 1. Architecture Context

### 1.1 Current State (Phase 2.2)

```
UI → Router (FastAPI) → BackendRegistry → OllamaClient → Ollama
                              ↓
                        Telemetry (JSONL)
```

- **Active Backend:** `spark_ollama` (6 Engines, 16B–72B)
- **Router Version:** v1.2.1
- **BackendClient Protocol:** Established

### 1.2 Target State (Phase 2.3)

```
UI (enhanced) → Router → BackendRegistry → BackendClient Protocol
                              ↓                    ↓
                        Telemetry (rotated)    OllamaClient
                                                   ↓
                                              TensorClient (optional)
```

**Changes:**
- UI: Primary/Other model separation, keyboard shortcuts, metadata display, copy button
- Router: Extended `/api/models` response, optional TensorRT-LLM client
- Config: `display_name` and `primary` fields in `engines.yaml`

### 1.3 Operating Principle

**Runtime:** Exactly ONE backend active per deployment.

| Scenario | `spark_ollama` | `spark_tensor` |
|----------|----------------|----------------|
| Normal Operation | `active` | `disabled` |
| Tensor Experiment | `disabled` | `active` |

**No parallel operation. No cross-backend failover in this phase.**

---

## 2. Work Packages Overview

### Gruppe A – UI/UX (Priority 1)

| WP | Title | Effort | Risk |
|----|-------|--------|------|
| UI-1 | Engine-Auswahl & Model-Labels | M | Low |
| UI-2 | Eingabeverhalten & Shortcuts | S | Low |
| UI-3 | Token & Zeit-Anzeige | S | Low |
| UI-4 | Copy-Button | S | Low |

### Gruppe B – Backend/Performance (PFLICHT)

| WP | Title | Effort | Risk | Status |
|----|-------|--------|------|--------|
| BE-1 | TensorRT-LLM BackendClient | L | Medium | Pflicht (4h Abort) |
| BE-2 | Benchmark & Entscheidung | M | Low | Pflicht |
| BE-3 | Backend-Switch (manuell) | S | Low | Pflicht (Light) |

### Gruppe C – Optional

| WP | Title | Effort | Risk |
|----|-------|--------|------|
| LOG-1 | Simple Log-Rotation | S | Low |

**Effort:** S = <2h, M = 2-4h, L = 4-8h

---

## 3. Gruppe A – UI/UX Specifications

### WP-2.3-UI-1: Engine-Auswahl & Model-Labels

**Goal:** Nur 3–5 Primary Models prominent, Rest in "Other models".

#### 3.1.1 Config Changes (`engines.yaml`)

```yaml
engines:
  local_worker_small:
    backend: spark_ollama
    model: deepseek-coder-v2:16b
    display_name: "Worker – DeepSeek Coder 16B"
    primary: true
    role: worker
    max_context: 32768
    fallback: local_worker_heavy

  local_worker_heavy:
    backend: spark_ollama
    model: qwen3-coder:30b
    display_name: "Worker Heavy – Qwen3 Coder 30B"
    primary: true
    role: worker
    max_context: 32768
    fallback: null

  local_thinker:
    backend: spark_ollama
    model: deepseek-r1:32b
    display_name: "Thinker – DeepSeek R1 32B"
    primary: false  # Slower than Qwen variant
    role: thinker
    max_context: 32768
    fallback: local_thinker_qwen

  local_thinker_qwen:
    backend: spark_ollama
    model: qwen2.5:32b
    display_name: "Thinker – Qwen 2.5 32B"
    primary: true
    role: thinker
    max_context: 32768
    fallback: local_worker_heavy

  local_thinker_heavy:
    backend: spark_ollama
    model: deepseek-r1:70b
    display_name: "Thinker Heavy – DeepSeek R1 70B"
    primary: false  # Too slow for interactive use
    role: thinker
    max_context: 32768
    fallback: local_thinker_qwen

  local_architect:
    backend: spark_ollama
    model: qwen2.5:72b-instruct
    display_name: "Architect – Qwen 2.5 72B"
    primary: true
    role: architect
    max_context: 32768
    fallback: local_thinker_qwen
```

**New Fields:**
- `display_name`: Human-readable label (fallback: engine ID)
- `primary`: Boolean, controls UI prominence

#### 3.1.2 API Changes (`/api/models`)

**Current Response:**
```json
{
  "engines": [
    {"id": "local_worker_small", "backend": "spark_ollama", "model": "deepseek-coder-v2:16b", "available": true}
  ]
}
```

**Extended Response:**
```json
{
  "engines": [
    {
      "id": "local_worker_small",
      "display_name": "Worker – DeepSeek Coder 16B",
      "primary": true,
      "backend": "spark_ollama",
      "model": "deepseek-coder-v2:16b",
      "role": "worker",
      "available": true
    }
  ]
}
```

#### 3.1.3 UI Changes

**Model Selector:**
```
┌─────────────────────────────────────┐
│ Select Model          ▼            │
├─────────────────────────────────────┤
│ ★ Worker – DeepSeek Coder 16B      │
│ ★ Worker Heavy – Qwen3 Coder 30B   │
│ ★ Thinker – Qwen 2.5 32B           │
│ ★ Architect – Qwen 2.5 72B         │
├─────────────────────────────────────┤
│ ▶ Other models...                  │
│   ○ Thinker – DeepSeek R1 32B      │
│   ○ Thinker Heavy – DeepSeek R1 70B│
└─────────────────────────────────────┘
```

**Chat Header:** Shows `display_name` (not engine ID).

#### 3.1.4 Files to Modify

| File | Changes |
|------|---------|
| `router/app/config/engines.yaml` | Add `display_name`, `primary` |
| `router/app/main.py` | Extend `/api/models` response |
| `ui/index.html` | Model selector with primary/other separation |

#### 3.1.5 Acceptance Criteria

- [ ] `/api/models` returns `display_name` and `primary` for each engine
- [ ] UI shows primary models (3–5) in main dropdown
- [ ] UI shows non-primary models in collapsible "Other" section
- [ ] Chat header displays `display_name`
- [ ] Fallback to `id` if `display_name` missing

---

### WP-2.3-UI-2: Eingabeverhalten & Shortcuts

**Goal:** Text input feels like ChatGPT/Claude.

#### 3.2.1 Keyboard Behavior

| Action | Shortcut |
|--------|----------|
| Send message | `Enter` |
| New line | `Shift+Enter` |
| (Future) | `Ctrl+Enter` as alternative send |

#### 3.2.2 Implementation

```javascript
textarea.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault();
    sendMessage();
  }
  // Shift+Enter: default behavior (new line)
});
```

#### 3.2.3 Files to Modify

| File | Changes |
|------|---------|
| `ui/index.html` | Input event handler |

#### 3.2.4 Acceptance Criteria

- [ ] `Enter` sends message immediately
- [ ] `Shift+Enter` creates new line
- [ ] No accidental sends during multi-line prompts
- [ ] Focus returns to input after send

---

### WP-2.3-UI-3: Token & Zeit-Anzeige

**Goal:** Clear metadata display, no more `?` placeholders.

#### 3.3.1 Data Sources (from Router Response)

```json
{
  "tokens": {
    "input_tokens": 200,
    "output_tokens": 650,
    "total_tokens": 850
  },
  "timing": {
    "first_token_ms": 7500,
    "latency_ms": 18200
  }
}
```

#### 3.3.2 Display Format

**Per Bot Message Footer:**
```
┌────────────────────────────────────────────────┐
│ [Bot response content...]                      │
│                                                │
│ ─────────────────────────────────────────────  │
│ ⏱ 18.2s (first token: 7.5s) │ 🎫 850 tokens   │
└────────────────────────────────────────────────┘
```

**Fallback Logic:**
| Available Data | Display |
|----------------|---------|
| All fields | `18.2s (first token: 7.5s) │ 850 tokens (in: 200, out: 650)` |
| Only `latency_ms` + `total_tokens` | `18.2s │ 850 tokens` |
| Only `latency_ms` | `18.2s │ tokens: —` |
| Nothing | `time: — │ tokens: —` |

**Never show `?`** – use `—` (em-dash) for unknown values.

#### 3.3.3 Files to Modify

| File | Changes |
|------|---------|
| `ui/index.html` | Message metadata rendering |

#### 3.3.4 Acceptance Criteria

- [ ] Every bot message shows response time
- [ ] Token count displayed when available
- [ ] First-token latency shown when available
- [ ] Clean fallback for missing data (no `?`)

---

### WP-2.3-UI-4: Copy-Button

**Goal:** One-click copy of bot responses.

#### 3.4.1 UI Element

```
┌────────────────────────────────────────────────┐
│                                        [📋]   │
│ [Bot response content...]                      │
│                                                │
└────────────────────────────────────────────────┘
```

**Behavior:**
- Click → Copy raw text to clipboard
- Visual feedback: Icon changes briefly (✓) or tooltip "Copied!"

#### 3.4.2 Implementation

```javascript
async function copyToClipboard(text) {
  try {
    await navigator.clipboard.writeText(text);
    showCopyFeedback();
  } catch (err) {
    console.error('Copy failed:', err);
  }
}
```

#### 3.4.3 Files to Modify

| File | Changes |
|------|---------|
| `ui/index.html` | Copy button per message, clipboard logic |

#### 3.4.4 Acceptance Criteria

- [ ] Copy button visible on hover (or always visible)
- [ ] Copies plain text (preserves line breaks)
- [ ] Visual feedback on successful copy
- [ ] Works in all modern browsers

---

## 4. Gruppe B – Backend/Performance Specifications

### 4.0 Design-Prinzipien (Phase 2.3 Backend)

1. **Single-Backend-Modus pro Deployment**
   - Zu jedem Zeitpunkt ist **genau ein** Backend `status: active`
   - Zwei logische Profile: OLLAMA und TENSOR
   - Umschaltung geschieht rein über Konfiguration

2. **Fail Loud bei Konfigurationsfehlern**
   - **Config-Fehler sind FATAL** (Router startet nicht):
     - 0 Backends mit `status: active`
     - >1 Backends mit `status: active`
     - `force_global_backend` zeigt auf Backend mit `status: disabled`
   - **Health-Probleme sind nur WARNING** (Router startet trotzdem):
     - Active Backend ist beim Start nicht erreichbar
     - Grund: Netzwerk-Glitches sollen nicht den ganzen Router blockieren
   - Kein heimliches Zurückfallen auf Ollama während Tensor-Tests

3. **Verhältnis `force_global_backend` ↔ `status: active`**
   - Wenn `force_global_backend` gesetzt ist:
     - Genau dieses Backend **muss** `status: active` haben
     - Alle anderen Backends **müssen** `status: disabled` haben
     - Sonst: Router startet nicht (Config-Fehler)
   - Wenn `force_global_backend: null`: Engines nutzen ihr konfiguriertes Backend

4. **Experiment mit hartem Rahmen**
   - TensorRT-LLM ist Experiment, kein Pflicht-Upgrade
   - Klare Abort-Kriterien für gesamte Gruppe B (4h Regel)
   - Am Ende von 2.3: dokumentierte Entscheidung (behalten/verwerfen)

5. **Kein Auto-Detect in dieser Phase**
   - "Router nimmt was läuft" = Future Work (Phase 2.4 oder Epoptis)
   - 2.3 braucht explizite, manuelle Kontrolle für belastbare Tests

---

### WP-2.3-BE-1: TensorRT-LLM BackendClient

**Goal:** Router kennt Backend-Typ `tensor_llm` und kann ihn technisch ansprechen, ohne Ollama zu verändern.

#### 4.1.1 Config Changes (`backends.yaml`)

```yaml
backends:
  spark_ollama:
    type: ollama
    protocol: http
    host: 127.0.0.1
    port: 11434
    status: active
    capabilities:
      streaming: true
      tool_calls: false
      max_context_tokens: 128000

  spark_tensor:
    type: tensor_llm
    protocol: http
    host: 127.0.0.1
    port: 8001                    # NICHT 8080 (Konflikt-Vermeidung)
    status: disabled              # WICHTIG: initial IMMER disabled
    capabilities:
      streaming: true
      tool_calls: false
      max_context_tokens: 128000
```

#### 4.1.2 Runtime Config (`runtime.yaml` — NEU)

```yaml
runtime:
  force_global_backend: null      # oder "spark_ollama" / "spark_tensor"
```

**Logik:**
- Wenn `force_global_backend` gesetzt: Router routet **alle Engines** über dieses Backend
- Perfekt für A/B-Benchmarks ohne 5x `engines.yaml` zu editieren
- Wenn nicht gesetzt: Engines nutzen ihr konfiguriertes Backend

#### 4.1.3 New File: `router/app/adapters/tensor_client.py`

```python
"""
TensorRT-LLM Backend Client

Implements BackendClient protocol for TensorRT-LLM inference server.
"""

from typing import AsyncIterator, Optional
from .backend_client import BackendClient, HealthStatus

class TensorClient(BackendClient):
    """TensorRT-LLM backend implementation."""
    
    def __init__(self, backend_id: str, config: dict):
        self._backend_id = backend_id
        self._host = config.get("host", "127.0.0.1")
        self._port = config.get("port", 8001)
        self._base_url = f"http://{self._host}:{self._port}"
    
    @property
    def backend_id(self) -> str:
        return self._backend_id
    
    @property
    def backend_type(self) -> str:
        return "tensor_llm"
    
    async def health_check(self) -> HealthStatus:
        """Check TensorRT-LLM server health."""
        # Implementation: HTTP GET to health endpoint
        pass
    
    async def list_models(self) -> list[dict]:
        """List available models on TensorRT-LLM server."""
        # Implementation: Query models endpoint
        pass
    
    async def chat_completion(
        self,
        model: str,
        messages: list[dict],
        stream: bool = True,
        **kwargs
    ) -> AsyncIterator[dict]:
        """Execute chat completion via TensorRT-LLM."""
        # Implementation: OpenAI-compatible API
        pass
    
    async def capabilities(self) -> dict:
        """Return backend capabilities."""
        return {
            "streaming": True,
            "tool_calls": False,
            "max_context": 32768,
            "backend_type": "tensor_llm"
        }
```

#### 4.1.4 Registry Update (`backend_registry.py`)

```python
def _build_client(self, backend_id: str, config: dict) -> BackendClient:
    backend_type = config.get("type", "ollama")
    
    if backend_type == "ollama":
        return OllamaClient(backend_id, config)
    elif backend_type == "tensor_llm":
        return TensorClient(backend_id, config)
    else:
        raise ValueError(f"Unknown backend type: {backend_type}")
```

#### 4.1.5 Safety Checks (Router Start)

```python
def _validate_backend_config(self):
    """
    Synchrone Validierung der Backend-Konfiguration.
    Prüft NUR status-Flags und force_global_backend Konsistenz.
    Health-Check passiert SEPARAT (async, beim ersten Request oder in startup hook).
    """
    active_backends = [b for b in self.backends if b.status == "active"]
    
    # Check 1: Genau ein Backend muss active sein
    if len(active_backends) == 0:
        raise RuntimeError("FATAL: No backend with status=active. Cannot start.")
    
    if len(active_backends) > 1:
        names = [b.id for b in active_backends]
        raise RuntimeError(f"FATAL: Multiple active backends: {names}. Exactly one required.")
    
    # Check 2: force_global_backend Konsistenz
    force_backend = self.runtime_config.get("force_global_backend")
    if force_backend:
        if force_backend not in [b.id for b in active_backends]:
            raise RuntimeError(
                f"FATAL: force_global_backend={force_backend} but this backend is not active."
            )

# Health-Check ist NICHT Teil von _validate_backend_config!
# Wird separat gehandhabt:
async def _check_backend_health_on_startup(self):
    """Optional: Warnung wenn Backend beim Start nicht erreichbar."""
    active = self._get_active_backend()
    health = await active.health_check()
    if not health.is_healthy:
        logger.warning(f"Backend {active.id} is UNHEALTHY at startup (continuing anyway)")
```

#### 4.1.6 Files to Create/Modify

| File | Action |
|------|--------|
| `router/app/adapters/tensor_client.py` | Create |
| `router/app/adapters/__init__.py` | Export TensorClient |
| `router/app/core/backend_registry.py` | Add tensor_llm case + safety checks |
| `router/app/config/backends.yaml` | Add spark_tensor entry |
| `router/app/config/runtime.yaml` | Create (force_global_backend) |

#### 4.1.7 Smoke Test (ohne laufenden TensorRT-Server)

```python
# test_tensor_client_smoke.py
def test_tensor_client_instantiation():
    """TensorClient kann instanziiert werden ohne laufenden Server."""
    config = {"host": "127.0.0.1", "port": 8001, "status": "disabled"}
    client = TensorClient("spark_tensor", config)
    assert client.backend_id == "spark_tensor"
    assert client.backend_type == "tensor_llm"

def test_registry_with_disabled_tensor():
    """Registry startet sauber mit disabled tensor backend."""
    # spark_ollama: active, spark_tensor: disabled
    # Kein Crash, keine Warnings
    pass
```

**Wichtig:** BE-1 kann abgeschlossen werden **bevor** TensorRT-LLM installiert ist. Der Code existiert, ist testbar, aber das Backend bleibt `disabled`.

#### 4.1.8 Acceptance Criteria

- [ ] App startet mit `spark_ollama: active`, `spark_tensor: disabled`
- [ ] Keine Errors oder Warnings über disabled Backend
- [ ] Safety Check: Start verweigert wenn 0 oder >1 Backend active
- [ ] Smoke Tests laufen ohne TensorRT-Server
- [ ] `/api/health` reportet Backend-Status korrekt (siehe Response-Format unten)

#### 4.1.8b `/api/health` Response-Format

`/api/health` MUSS Informationen über das aktive Backend enthalten:

```json
{
  "status": "healthy",
  "router_version": "1.2.1",
  "active_backend": {
    "backend_id": "spark_ollama",
    "backend_type": "ollama",
    "status": "active",
    "healthy": true,
    "last_health_check": "2025-12-09T14:30:00Z"
  },
  "force_global_backend": null,
  "engines_available": 6
}
```

**Felder:**
- `active_backend.backend_id`: Welches Backend ist aktiv
- `active_backend.backend_type`: `ollama` oder `tensor_llm`
- `active_backend.healthy`: Ergebnis des letzten Health-Checks
- `force_global_backend`: Zeigt ob Override aktiv ist

#### 4.1.9 Abort-Kriterien (Gruppe B Experiment)

> **Hinweis:** Diese Kriterien gelten für das gesamte TensorRT-LLM Experiment (BE-1, BE-2, BE-3), nicht nur für BE-1.

**Experiment abbrechen wenn:**
- TensorRT-LLM Installation auf Spark scheitert
- Setup/Debugging > 4 Stunden netto ohne stabilen Lauf
- ARM64 Kompatibilitätsprobleme entdeckt
- Wiederholte Crashes oder Deadlocks während Benchmarks

**Bei Abort:**
- Findings dokumentieren (was wurde versucht, warum gescheitert)
- `tensor_client.py` als Stub behalten (Future Work)
- `spark_tensor` bleibt in `backends.yaml` mit `status: disabled`
- Ollama bleibt einziges aktives Backend
- Gruppe B gilt als "abgeschlossen mit Ergebnis: nicht praktikabel"

---

### WP-2.3-BE-2: Benchmark & Entscheidung

**Goal:** Objektiver Tensor vs Ollama Vergleich mit dokumentierter Empfehlung am Ende.

#### 4.2.1 Benchmark Setup

**Tool:** `tools/benchmark_engines.py` (existiert, ggf. erweitern)

**Erweiterung:** Backend-Typ im Output taggen (`backend: "ollama" | "tensor_llm"`)

#### 4.2.2 Test Matrix

| Engine | Ollama | TensorRT-LLM | Pflicht? |
|--------|--------|--------------|----------|
| Worker 16B | ✓ | ✓ | **Ja** |
| Worker 30B | ✓ | ✓ | **Ja** |
| Thinker 32B | ✓ | ✓ | **Ja** |
| Architect 72B | ✓ | (if VRAM allows) | Nein (optional) |

> **Wichtig:** Der 72B-Test ist **optional** und kein Kriterium dafür, ob das Experiment als Ganzes "bestanden" gilt. Die Entscheidung basiert auf den 16B/30B/32B Ergebnissen.

**Prompts pro Engine:**
- 2–3 repräsentative Prompts (kurz, mittel, lang)
- Identische Prompts für beide Backends

#### 4.2.3 Metriken (erweitert)

| Metrik | Beschreibung |
|--------|--------------|
| `load_time_s` | **NEU:** Zeit bis Modell im VRAM (TensorRT lädt oft schwer) |
| `first_token_ms` | Zeit bis erstes Token |
| `tokens_per_s` | Output-Geschwindigkeit |
| `total_latency_ms` | Gesamtzeit Request → Response |
| `vram_gb` | GPU-Speicher (manuell via `nvidia-smi`) |
| `stability` | Subjektiv: Crashes, Deadlocks, Verhalten unter Last |

#### 4.2.4 Benchmark-Workflow (4 Schritte)

**Schritt 1 — Ollama-Baseline**
```yaml
# backends.yaml
spark_ollama.status: active
spark_tensor.status: disabled

# runtime.yaml (optional)
force_global_backend: spark_ollama
```
```bash
python tools/benchmark_engines.py --profile ollama \
  --output benchmarks/wp2.3_ollama_$(date +%Y%m%d).json
```

**Schritt 2 — Tensor-Profil aktivieren**
```yaml
# backends.yaml
spark_ollama.status: disabled
spark_tensor.status: active

# runtime.yaml
force_global_backend: spark_tensor
```
```bash
# Sicherstellen dass TensorRT-Server läuft
sudo systemctl status tensor-llm  # oder manueller Start
```

**Schritt 3 — Tensor-Benchmark**
```bash
python tools/benchmark_engines.py --profile tensor \
  --output benchmarks/wp2.3_tensor_$(date +%Y%m%d).json
```

**Schritt 4 — Rollback auf Ollama**
```yaml
# backends.yaml
spark_ollama.status: active
spark_tensor.status: disabled

# runtime.yaml
force_global_backend: null  # oder spark_ollama
```
```bash
sudo systemctl restart gepetto-router
curl http://127.0.0.1:8000/api/health | jq .
curl http://127.0.0.1:8000/api/models | jq .
```

#### 4.2.5 Entscheidungs-Matrix

| Metrik | Ollama Baseline | Tensor Target | Ergebnis |
|--------|-----------------|---------------|----------|
| tokens/s (16B) | 122 | >130 (+7%) | ? |
| tokens/s (32B) | 11.7 | >14 (+20%) | ? |
| first_token (16B) | 3.6s | <3s (-17%) | ? |
| load_time (32B) | ~44s | <60s | ? |
| VRAM (32B) | ~19GB | <22GB | ? |

**Pass Criteria:** Mindestens **20% Verbesserung** in `tokens_per_s` ODER `first_token_ms`, **ohne** VRAM-Anstieg der andere Modelle verdrängt.

#### 4.2.6 Dokumentierte Entscheidung (PFLICHT)

## Tensor-Experiment: Ergebnis

**Datum:** 2025-12-10  
**Hardware:** DGX Spark (GB10)  
**Container:** nvcr.io/nvidia/tensorrt-llm/release:spark-single-gpu-dev (≈2 months old)

### Zusammenfassung

TensorRT-LLM `_autodeploy` liefert keinen Vorteil auf DGX Spark.  
Es nutzt **keine echten TensorRT-Engines**, sondern PyTorch + flashinfer.  
Es zeigt eine deutliche Warnung: *"GB10 may not yet be supported."*

### Benchmark (Qwen2.5-32B)

| Metrik | Ollama (GGUF Q4_K_M) | TensorRT autodeploy (BF16) | Delta |
|--------|------------------------|------------------------------|--------|
| Tokens/s | **11.7** | **3.6** | -69% |
| VRAM | **~19 GB** | **~66 GB** | +247% |
| Completion 120 tokens | ~10s | ~33s | +230% |

### Bewertung gegen Akzeptanzkriterien

- ❌ ≥20% Performancegewinn → Gegenteil (-69%)  
- ❌ VRAM neutral → massive Erhöhung  
- ❌ Stabiler Betrieb → Container weist fehlende GB10-Unterstützung aus  

### Entscheidung

- [ ] TensorRT als aktives Backend einführen  
- [x] **TensorRT Backend im Code behalten, aber deaktiviert (revisit in Phase 3.x)**  
- [ ] TensorRT komplett entfernen  

### Begründung

Ollama mit GGUF-Quantisierung ist auf der Spark-Hardware derzeit erheblich effizienter als `_autodeploy` in BF16.  
Der aktuelle TensorRT-LLM Spark-Container zeigt fehlende Optimierungen für GB10 und arbeitet ohne echten TRT-Build.

### Future Re-evaluation (Phase 3.x)

Revisit wenn:
- FP8/INT8 RTX Blackwell Kernels veröffentlicht werden  
- Offizielle NVIDIA-Unterstützung für GB10 erscheint  
- Spark-optimierter TRT-LLM Container (>2026) verfügbar ist  
- Qwen2.5-32B offiziell als TRT-Engine validiert ist

#### 4.2.7 Deliverables

- [x] `benchmarks/wp2.3_ollama_20251210.json` (Baseline aus Phase 2.2)
- [x] `benchmarks/wp2.3_tensor_autodeploy_20251210.json` (experiment-only)
- [x] `Spark_Model_Matrix.md` aktualisiert mit Vergleichstabelle
- [x] Dokumentierte Entscheidung in dieser Spec (Section 4.2.6)

---

### WP-2.3-BE-3: Backend-Switch (manuell)

**Goal:** Wechsel zwischen Backends ohne Code-Änderungen, nur über Konfiguration.

#### 4.3.1 Switch-Mechanismus

**Variante A: Status-Flag in backends.yaml**
```yaml
backends:
  spark_ollama:
    status: active      # oder disabled
  spark_tensor:
    status: disabled    # oder active
```

**Variante B: Globaler Override in runtime.yaml**
```yaml
runtime:
  force_global_backend: spark_tensor  # überschreibt alle Engine-Zuordnungen
```

**Empfehlung für 2.3:** Beide Varianten implementieren.
- Variante A für permanente Umstellung
- Variante B für schnelle A/B-Tests (kein Engine-YAML-Edit nötig)

#### 4.3.2 Switch Procedure

**Zu Tensor wechseln:**
```bash
# 1. Router stoppen
sudo systemctl stop gepetto-router

# 2. Config anpassen
vim ~/gepetto-spark/router/app/config/backends.yaml
# spark_ollama.status: disabled
# spark_tensor.status: active

# Oder schneller via runtime.yaml:
vim ~/gepetto-spark/router/app/config/runtime.yaml
# force_global_backend: spark_tensor

# 3. Router starten
sudo systemctl start gepetto-router

# 4. Verifizieren
curl http://127.0.0.1:8000/api/health | jq .
```

**Zurück zu Ollama (Rollback):**
```bash
# Umgekehrte Schritte
# spark_ollama.status: active
# spark_tensor.status: disabled
# force_global_backend: null
```

#### 4.3.3 Safety Checks

| Check | Verhalten |
|-------|----------|
| 0 Backends active | **Start verweigern**, klarer Fehler |
| >1 Backends active | **Start verweigern**, klarer Fehler |
| force_global_backend auf disabled Backend | **Start verweigern** |
| Active Backend unhealthy bei Start | **Warnung**, Start erlaubt |

**Kein stilles Fallback!** Das ist essenziell für saubere Experimente.

#### 4.3.4 Was NICHT in 2.3 kommt

| Feature | Status | Wann |
|---------|--------|------|
| Auto-Detect ("Router nimmt was läuft") | Future Work | Phase 2.4 / Epoptis |
| Live-Failover zwischen Backends | Future Work | Wenn Multi-Backend sinnvoll |
| Health-basiertes Auto-Pick | Future Work | Epoptis Integration |

#### 4.3.5 Rollback Commit Template

```bash
git commit -m "Rollback: Revert to Ollama backend

TensorRT-LLM experiment concluded:
- Reason: [VRAM constraints / No significant speedup / Stability issues]
- Findings documented in Spark_Model_Matrix.md
- spark_tensor remains in codebase (disabled) for future reference"
```

#### 4.3.6 Acceptance Criteria

- [ ] Switch erfordert nur YAML-Änderungen (backends.yaml / runtime.yaml)
- [ ] Keine Code-Modifikationen nötig
- [ ] Safety Checks verhindern Fehlkonfigurationen
- [ ] System ist in <2 Minuten im known-good Zustand
- [ ] Rollback-Prozedur getestet und dokumentiert

---

## 5. Gruppe C – Optional Specifications

### WP-2.3-LOG-1: Simple Log-Rotation

**Goal:** Prevent `router_telemetry.jsonl` from growing indefinitely.

#### 5.1.1 Rotation Logic

```python
# In router/app/core/logger.py

MAX_LOG_SIZE_MB = 50

def _rotate_if_needed(log_path: Path):
    if log_path.exists() and log_path.stat().st_size > MAX_LOG_SIZE_MB * 1024 * 1024:
        timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
        rotated_path = log_path.with_suffix(f".{timestamp}.jsonl")
        log_path.rename(rotated_path)
        # New writes will create fresh log file
```

#### 5.1.2 Files to Modify

| File | Changes |
|------|---------|
| `router/app/core/logger.py` | Add rotation check before write |

#### 5.1.3 Acceptance Criteria

- [ ] Log file never exceeds ~50MB
- [ ] Rotated files named `router_telemetry.YYYYMMDD_HHMMSS.jsonl`
- [ ] No logging interruption during rotation
- [ ] Old files preserved (manual cleanup)

---

## 6. Git & Branch Strategy

### 6.1 Branch Setup (Once)

```powershell
# Windows (D:\ai\spark)
cd D:\ai\spark
git checkout main
git pull origin main
git checkout -b feature/wp2.3-local-ux-perf
git push -u origin feature/wp2.3-local-ux-perf
```

### 6.2 Per-WP Workflow

```powershell
# After each WP
git add <files>
git commit -m "WP-2.3-UI-1: Primary models and display_name support"
git push origin feature/wp2.3-local-ux-perf
```

### 6.3 Spark Deployment (Branch)

```bash
# SSH to Spark
ssh gepetto@spark-509a
cd ~/gepetto-spark
git fetch origin
git checkout feature/wp2.3-local-ux-perf
git pull origin feature/wp2.3-local-ux-perf
sudo systemctl restart gepetto-router
```

### 6.4 Merge to Main (End of Phase)

**Prerequisites:**
- [ ] All UI WPs tested
- [ ] Backend experiment evaluated
- [ ] Mirko approval: "Darf produktiv"

```powershell
cd D:\ai\spark
git checkout main
git merge feature/wp2.3-local-ux-perf
git tag v2.3.0 -m "Phase 2.3: Local LLM UX & Performance"
git push origin main --tags
```

---

## 7. Risk Assessment

| Risk | Probability | Impact | Mitigation |
|------|-------------|--------|------------|
| TensorRT-LLM ARM64 incompatibility | Medium | High | Abort criteria defined, Ollama fallback |
| VRAM exhaustion with Tensor | Medium | Medium | Single-stack only, monitor via `nvidia-smi` |
| UI changes break existing workflow | Low | Medium | All work on branch, test before merge |
| Log rotation loses data | Low | Low | Rotation preserves old files |

---

## 8. Success Criteria (Phase 2.3 Complete)

### Gruppe A (UI/UX) — ✅ COMPLETE
- [x] UI shows primary/other model separation
- [x] Enter sends, Shift+Enter newline
- [x] Token & time visible per response
- [x] Copy button functional

### Gruppe B (Backend) — ✅ COMPLETE
- [x] BE-1: TensorClient implementiert, Safety Checks aktiv
- [x] BE-2: Benchmark durchgeführt, Entscheidung dokumentiert (Ollama bleibt)
- [x] BE-3: Rollback verified (Tensor experiment removed, router returned to Ollama-only)

### Gruppe C (Optional)
- [ ] Log rotation implementiert (deferred to Phase 3)

### End-Deliverable
- [x] Dokumentierte Empfehlung: TensorRT deaktiviert behalten, revisit in Phase 3.x
- [x] Spark_Model_Matrix.md mit Vergleichstabelle aktualisiert

---

## 9. Timeline Estimate

| Week | Focus |
|------|-------|
| 1 | WP-UI-1 through WP-UI-4 (all UI work) |
| 2 | WP-BE-1: TensorRT-LLM client setup |
| 3 | WP-BE-2: Benchmark, WP-BE-3: Switch procedure |
| 4 | Testing, documentation, merge decision |

**Total Estimate:** 2–4 weeks depending on Tensor experiment outcome.

---

## 10. Document History

| Version | Date | Changes |
|---------|------|---------|
| v1.3.0 | 2025-12-10 | Phase 2.3.2 complete. TensorRT autodeploy benchmarked (negative result). Backend remains in codebase as disabled experimental stub. |
| v1.2.0 | 2025-12-09 | ChatGPT Review Fixes: force_global_backend/status Konsistenz, sync/async getrennt, Abort-Kriterien auf Gruppe B, Fail Loud präzisiert, 72B als optional, /api/health Response-Format |
| v1.1.0 | 2025-12-09 | Gruppe B überarbeitet: BE-1/2/3 als Pflicht, force_global_backend, Safety Checks, kein Auto-Detect, Load-Time Metrik, 4-Schritt Workflow |
| v1.0.0 | 2025-12-09 | Initial specification |

---

**Author:** Claude (Implementation)  
**Design:** ChatGPT (Strategy)  
**Owner:** Mirko Kubin  
**Last Updated:** 2025-12-10