# WP-2.3 – Local LLM UX & Performance

**Version:** v1.0.0  
**Date:** 2025-12-09  
**Status:** Draft  
**Branch:** `feature/wp2.3-local-ux-perf`  
**Prerequisite:** Phase 2.2 complete (v2.2.5)

---

## 0. Executive Summary

**Ziel:** Lokale LLM-Nutzung soll sich **schnell** und **friktionsarm** anfühlen.

**Scope:**
- **Gruppe A (UI/UX):** Sofort spürbare Verbesserungen, backend-neutral
- **Gruppe B (Backend):** Kontrolliertes TensorRT-LLM Experiment
- **Gruppe C (Optional):** Simple Log-Rotation

**Prinzipien:**
- UI-WPs haben Priorität (sofortiger Nutzen)
- TensorRT-LLM ist **Experiment**, nicht Pflicht
- Single-Stack Betrieb (Ollama ODER TensorRT-LLM, nie parallel)
- Klare Abbruchkriterien für Backend-Experiment
- `main` bleibt stabil, alle Arbeit auf Feature-Branch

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

### Gruppe B – Backend/Performance (Priority 2)

| WP | Title | Effort | Risk |
|----|-------|--------|------|
| BE-1 | TensorRT-LLM BackendClient | L | Medium |
| BE-2 | Benchmark & Modellauswahl | M | Low |
| BE-3 | Backend-Switch & Rollback | S | Low |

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

### WP-2.3-BE-1: TensorRT-LLM BackendClient

**Goal:** TensorRT-LLM as optional second backend type (disabled by default).

#### 4.1.1 Config Changes (`backends.yaml`)

```yaml
backends:
  spark_ollama:
    type: ollama
    host: 127.0.0.1
    port: 11434
    status: active
    health_ttl: 30

  spark_tensor:
    type: tensor_llm
    host: 127.0.0.1
    port: 8080
    status: disabled  # IMPORTANT: disabled by default
    health_ttl: 30
```

#### 4.1.2 New File: `router/app/adapters/tensor_client.py`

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
        self._port = config.get("port", 8080)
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

#### 4.1.3 Registry Update (`backend_registry.py`)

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

#### 4.1.4 Files to Create/Modify

| File | Action |
|------|--------|
| `router/app/adapters/tensor_client.py` | Create |
| `router/app/adapters/__init__.py` | Export TensorClient |
| `router/app/core/backend_registry.py` | Add tensor_llm case |
| `router/app/config/backends.yaml` | Add spark_tensor entry |

#### 4.1.5 Acceptance Criteria

- [ ] App starts with `spark_ollama: active`, `spark_tensor: disabled`
- [ ] No errors or warnings about disabled backend
- [ ] Setting `spark_tensor: active` doesn't crash (may fail health check)
- [ ] `/api/health` reports backend status correctly

#### 4.1.6 Abort Criteria

**Stop BE-1 if:**
- TensorRT-LLM installation on Spark fails
- Server setup takes >4 hours
- ARM64 compatibility issues discovered

**On abort:** Document findings, keep `tensor_client.py` as stub, proceed with Gruppe A only.

---

### WP-2.3-BE-2: Benchmark & Modellauswahl

**Goal:** Objective Tensor vs Ollama comparison, then model consolidation.

#### 4.2.1 Benchmark Setup

**Tool:** `tools/benchmark_engines.py` (existing)

**Test Matrix:**

| Engine | Ollama | TensorRT-LLM |
|--------|--------|--------------|
| Worker 16B | ✓ | ✓ |
| Worker 30B | ✓ | ✓ |
| Thinker 32B | ✓ | ✓ |
| Architect 72B | ✓ | (if VRAM allows) |

**Metrics:**
- `cold_start_s`: Time from request to first processing
- `first_token_ms`: Time to first output token
- `tokens_per_s`: Output generation speed
- `vram_gb`: GPU memory consumption

#### 4.2.2 Decision Matrix

| Metric | Ollama Baseline | Tensor Target | Result |
|--------|-----------------|---------------|--------|
| tokens/s (16B) | 122 | >130 | ? |
| tokens/s (32B) | 11.7 | >15 | ? |
| first_token (16B) | 3.6s | <3s | ? |
| VRAM (32B) | ~19GB | <22GB | ? |

**Pass Criteria:** At least 20% improvement in tokens/s OR first_token_ms without VRAM increase.

#### 4.2.3 Model Consolidation

**Target Configuration (4 Primary Models):**

| Role | Engine | Why |
|------|--------|-----|
| Worker | `local_worker_small` | Fast interactive (16B) |
| Worker Heavy | `local_worker_heavy` | Code review (30B) |
| Thinker | `local_thinker_qwen` | Best reasoning speed (32B Qwen) |
| Architect | `local_architect` | Highest quality (72B) |

**Demoted to `primary: false`:**
- `local_thinker` (DeepSeek R1 32B) – 2.3x slower than Qwen
- `local_thinker_heavy` (DeepSeek R1 70B) – Timeout-prone

#### 4.2.4 Deliverables

- [ ] `Spark_Model_Matrix.md` updated with Tensor comparison
- [ ] `engines.yaml` reduced to 4 primary models
- [ ] Benchmark JSON: `benchmark_results_tensor_2025-12-XX.json`

---

### WP-2.3-BE-3: Backend-Switch & Rollback

**Goal:** Switch between backends via config only, zero code changes.

#### 4.3.1 Switch Procedure

**To Tensor:**
```yaml
# backends.yaml
spark_ollama:
  status: disabled
spark_tensor:
  status: active

# engines.yaml (all engines)
local_worker_small:
  backend: spark_tensor
```

**To Ollama (Rollback):**
```yaml
# backends.yaml
spark_ollama:
  status: active
spark_tensor:
  status: disabled

# engines.yaml (all engines)
local_worker_small:
  backend: spark_ollama
```

#### 4.3.2 Rollback Commit Template

```bash
git commit -m "Rollback: Revert to Ollama backend

TensorRT-LLM experiment concluded:
- Reason: [VRAM constraints / No significant speedup / Stability issues]
- Findings documented in Spark_Model_Matrix.md
- spark_tensor remains in codebase (disabled) for future reference"
```

#### 4.3.3 Acceptance Criteria

- [ ] Switch requires only `backends.yaml` + `engines.yaml` changes
- [ ] No code modifications needed
- [ ] System recovers to known-good state within 2 minutes
- [ ] Rollback tested and documented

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

### Must Have
- [ ] UI shows primary/other model separation
- [ ] Enter sends, Shift+Enter newline
- [ ] Token & time visible per response
- [ ] Copy button functional

### Should Have
- [ ] TensorRT-LLM benchmark completed
- [ ] Model selection reduced to 4 primary
- [ ] Backend switch documented

### Nice to Have
- [ ] Log rotation implemented
- [ ] TensorRT-LLM as viable alternative (depends on benchmark)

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
| v1.0.0 | 2025-12-09 | Initial specification |

---

**Author:** Claude (Implementation)  
**Design:** ChatGPT (Strategy)  
**Owner:** Mirko Kubin  
**Last Updated:** 2025-12-09