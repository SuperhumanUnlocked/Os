---
Header_Standard: "V1.4"
Title: "WP-2.1b Spec - SG-Lang Integration (Second Backend)"
DocType: "Spec"
System: "Gepetto"
Component: "Gepetto.Router.SGLang"
FilePath: "workspace/WP-2.1b-Spec.md"
Layer: "Orchestration"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Review"
Status: "Active"
Summary: >
  Phase 2.1b adds SG-Lang as a second runtime backend alongside existing Ollama stack.
  An architect engine already exists on Ollama (qwen2.5:72b-instruct as local_architect).
  SG-Lang adds alternative engines (local_architect_sg) for multi-backend architecture.
  Uses dense 32B models (DeepSeek-R1-Distill-Qwen-32B). Foundation for Phase 2.2 BackendRegistry.
DocID: "wp21b0001spec0000000000000000001"
Visibility: "Visible"
Version: "1.2.0"
Created_Date: "2025-12-07"

Calls:
  - "Gepetto.Router.Service"
  - "Gepetto.Router.Adapters"

DependsOn:
  - "pip:sglang@latest"
  - "service:Ollama.Server"
  - "service:SGLang.Server"
---

# WP-2.1b Spec – SG-Lang Integration (Second Backend)

**Version:** v1.2.0  
**Status:** Review  
**Phase:** 2.1b  
**Predecessor:** Phase 2.1.a+ (Router + UI + Architect) ✅ COMPLETE

---

## 1. Objective

Phase 2.1b extends the local intelligence layer with a **second model runtime**:

| Runtime | Purpose | Models | Status |
|---------|---------|--------|--------|
| **Ollama** (existing) | Standard + Architect | 16B, 30B, 32B, 70B, **72B** | ✅ Active |
| **SG-Lang** (new) | Alternative backend | 32B class (R1-Distill) | 🟡 This WP |

**Important:** `local_architect` (Ollama, qwen2.5:72b-instruct) is **already active** from Phase 2.1.a+. SG-Lang adds a **second backend option**, not a replacement.

**Why SG-Lang as second runtime?**
- Establishes multi-backend architecture (foundation for Phase 2.2)
- Better tensor scheduling and batching for large models
- Separate runtime prevents interference with Ollama workloads
- Enables future scaling: Multi-User, Batching, PagedAttention
- Tests alternative runtime for same model class

**Result:** New engine `local_architect_sg` available in UI as alternative to existing `local_architect`.

---

## 2. Hardware Requirements

### 2.1 VRAM Constraints (CRITICAL)

**DGX Spark: 128 GB unified LPDDR5x memory**

| Model | VRAM Required | Spark Feasibility |
|-------|---------------|-------------------|
| DeepSeek-R1-Distill-Qwen-32B | ~20-25 GB | ✅ Comfortable fit |
| Qwen2.5-72B-Instruct | ~45-55 GB | ✅ Already on Ollama |
| DeepSeek V2.5 236B (full MoE) | ~136-180 GB | ❌ Not used (stability constraints) |

**Decision:** SG-Lang starts with **DeepSeek-R1-Distill-Qwen-32B** (lighter than existing 72B Ollama architect).

**Note:** Qwen2.5-72B-Instruct is already available via Ollama as `local_architect`. No need to duplicate on SG-Lang unless runtime comparison is desired.

### 2.2 System Requirements

- Python 3.10+
- CUDA 12.x (Spark default OK)
- Dedicated venv for SG-Lang
- GPU memory check required before model selection

### 2.3 Performance Characteristics

| Metric | Expected Value |
|--------|----------------|
| Model load time | 60-180 sec (cold start) |
| First-token latency | 30-90 sec (context dependent) |
| Streaming support | Yes (if SG-Lang version supports) |

**Note:** SG-Lang loads model at service start, not per-request like Ollama.

---

## 3. In Scope

### 3.1 SG-Lang Runtime

- Installation on Spark as separate service
- Dedicated port: **9000**
- Model: **DeepSeek-R1-Distill-Qwen-32B** (HF: `deepseek-ai/DeepSeek-R1-Distill-Qwen-32B`)
- systemd service: `gepetto-sglang.service`

**Note:**
- SG-Lang engine uses separate ID (`local_architect_sg`) to avoid collision with existing `local_architect`
- Model choice may evolve based on benchmarks and stability testing

### 3.2 Router Extension

- New adapter: `SGLangAdapter`
- Provider switch in `/api/chat`:
  - `provider: ollama` → existing OllamaAdapter
  - `provider: sglang` → new SGLangAdapter
- Health check for SG-Lang backend (with fallback chain)
- Latency/token measurement identical to Ollama

### 3.3 engines.yaml Update

New engine entries (**Note:** `local_architect` already exists on Ollama, SG-Lang uses `_sg` suffix):

```yaml
# EXISTING (from Phase 2.1.a+) - DO NOT MODIFY
local_architect:
  provider: ollama
  endpoint: http://127.0.0.1:11434
  model: qwen2.5:72b-instruct
  max_context: 32768
  description: "Qwen 2.5 72B - Heavy architect/planning tasks"
  tags: [architecture, reasoning, heavy, architect]
  enabled: true

# NEW (Phase 2.1b) - SG-Lang backend
local_architect_sg:
  provider: sglang
  endpoint: http://127.0.0.1:9000
  model: deepseek-r1-distill-qwen-32b
  max_context: 32768
  description: "DeepSeek R1 Distill 32B (via SG-Lang)"
  tags: [architecture, reasoning, sglang]
  enabled: true

# Optional: Heavy SG-Lang profile (only if comparing runtimes)
local_architect_sg_heavy:
  provider: sglang
  endpoint: http://127.0.0.1:9000
  model: qwen2.5-72b-instruct
  max_context: 32768
  description: "Qwen2.5 72B via SG-Lang (runtime comparison)"
  tags: [architecture, reasoning, heavy, sglang]
  enabled: false  # Enable only for benchmarking
```

### 3.4 Health Check Strategy

SG-Lang has no native `/health` endpoint. Implement fallback chain:

```
1. Try GET /v1/models (OpenAI-compatible)
   ↓ (fails)
2. Try raw TCP connect to port 9000
   ↓ (fails)
3. Mark backend as DOWN
```

**Health Check Response:**
```json
{
  "ollama": {
    "status": "up",
    "models": 7
  },
  "sglang": {
    "status": "up|degraded|down",
    "model_loaded": "deepseek-r1-distill-qwen-32b",
    "latency_ms": 45,
    "check_method": "api|tcp|none"
  }
}
```

### 3.5 Concurrency Limits

- SG-Lang: **max 1 concurrent request** (Semaphore)
- Ollama: unchanged (existing limits)
- Reason: Prevent GPU OOM during large context operations

### 3.6 UI Update (minimal)

- Add `local_architect_sg` to engine dropdown (alongside existing `local_architect`)
- Hardcoded like existing engines (no dynamic API loading in 2.1b)
- Show loading indicator for long first-token latency

---

## 4. Out of Scope

| Item | Deferred To |
|------|-------------|
| `backends.yaml` abstraction | Phase 2.2 |
| `/api/capabilities` endpoint | Phase 2.2 |
| Multi-machine routing | Phase 2.2 |
| Epoptis integration | Phase 2.5+ |
| Chat persistence | Phase 2.5+ |
| Authentication | Phase 2.5+ |
| DeepSeek V2.5 236B MoE | Phase 3 experiment (if at all) |

---

## 5. Work Packages

### WP-2.1b-1: SG-Lang Installation & Base Test

**Goal:** SG-Lang runs on Spark with model loaded, independent of Router.

**Tasks:**
1. Check available VRAM on Spark (`nvidia-smi`)
2. Create directory structure: `~/gepetto-spark/sglang/`
3. Install SG-Lang (pip in dedicated venv or Docker)
4. Download/configure DeepSeek-R1-Distill-Qwen-32B model
5. Create systemd service `gepetto-sglang.service`
6. Verify with direct curl test

**Acceptance:**
- [ ] VRAM inventory documented
- [ ] SG-Lang service starts cleanly
- [ ] Model loads without GPU errors
- [ ] `curl http://localhost:9000/v1/models` returns valid response

### WP-2.1b-2: SGLangAdapter Implementation

**Goal:** Router can talk to both Ollama and SG-Lang transparently.

**Tasks:**
1. Implement `SGLangAdapter` class:
   - `chat(endpoint, model, message)`
   - `chat_stream(endpoint, model, message)`
   - `health_check(endpoint)` with fallback chain
2. Add provider routing in `/api/chat`
3. Update `/api/health` to include SG-Lang status
4. Update `/api/models` to list SG-Lang engines

**Acceptance:**
- [ ] `engine: "local_architect_sg"` returns valid response
- [ ] Health shows `sglang: up/degraded/down`
- [ ] Streaming works (if supported)
- [ ] Fallback health check (TCP) works when API unavailable

### WP-2.1b-3: engines.yaml & UI Update

**Goal:** SG-Lang engine accessible via UI.

**Tasks:**
1. Add `local_architect_sg` to engines.yaml
2. Add to UI dropdown (alongside existing `local_architect`)
3. Test hot-reload of config
4. Add UI hint for long response times

**Acceptance:**
- [ ] `local_architect_sg` visible in dropdown
- [ ] Chat with `local_architect_sg` works end-to-end
- [ ] Telemetry shows `backend: sglang`
- [ ] User informed about expected latency

### WP-2.1b-4: Concurrency & Operational Rules

**Goal:** System remains stable under load.

**Tasks:**
1. Implement Semaphore for SG-Lang (max 1 request)
2. Document operational constraints
3. Test: 2-3 parallel requests → queued, not crashed
4. Document GPU coordination rules (Ollama + SG-Lang)

**Acceptance:**
- [ ] Parallel requests to `local_architect_sg` are serialized
- [ ] No GPU OOM errors under normal use
- [ ] Operational rules documented in README
- [ ] VRAM coordination guidelines documented

---

## 6. Acceptance Criteria (Phase 2.1b Complete)

- [ ] SG-Lang runs as systemd service on Spark
- [ ] DeepSeek-R1-Distill-Qwen-32B responds via Router
- [ ] `local_architect_sg` visible in `/api/models`
- [ ] UI can chat with `local_architect_sg`
- [ ] Health endpoint shows **both** backends (ollama + sglang)
- [ ] Telemetry distinguishes `backend: spark_ollama` vs `backend: spark_sglang`
- [ ] Concurrency limits enforced (Semaphore)
- [ ] No interference with existing Ollama engines (incl. `local_architect`)
- [ ] VRAM constraints documented
- [ ] Operational guidelines in README

---

## 7. Implementation Notes

### 7.1 SG-Lang Installation

```bash
# On Spark
mkdir -p ~/gepetto-spark/sglang
cd ~/gepetto-spark/sglang
python3 -m venv venv
source venv/bin/activate
pip install sglang[all]

# Verify installation
python -c "import sglang; print(sglang.__version__)"
```

**Alternative: Docker (recommended by LMSYS for Spark)**
```bash
docker run --gpus all \
    --shm-size 32g \
    -p 9000:9000 \
    -v ~/.cache/huggingface:/root/.cache/huggingface \
    --env "HF_TOKEN=<secret>" \
    --ipc=host \
    lmsysorg/sglang:spark \
    python3 -m sglang.launch_server \
    --model-path deepseek-ai/DeepSeek-R1-Distill-Qwen-32B \
    --host 0.0.0.0 --port 9000
```

### 7.2 systemd Service

`/etc/systemd/system/gepetto-sglang.service`:
```ini
[Unit]
Description=Gepetto SG-Lang Server
After=network.target

[Service]
Type=simple
User=gepetto
WorkingDirectory=/home/gepetto/gepetto-spark/sglang
ExecStart=/home/gepetto/gepetto-spark/sglang/venv/bin/python -m sglang.launch_server \
    --model-path deepseek-ai/DeepSeek-R1-Distill-Qwen-32B \
    --port 9000 \
    --host 127.0.0.1
Restart=on-failure
RestartSec=10

[Install]
WantedBy=multi-user.target
```

### 7.3 GPU / VRAM Coordination

Phase 2.1b uses simple operational rules:

| Rule | Description |
|------|-------------|
| Single model | SG-Lang runs only one model at a time |
| Max concurrency | 1 request at a time to SG-Lang |
| Manual discipline | Avoid parallel 70B Ollama + SG-Lang heavy model |
| Restart to switch | Model change requires service restart |

**Note:** No automatic enforcement in 2.1b. Documented as operational constraint.

### 7.4 API Translation

The `SGLangAdapter` translates between Router and SG-Lang formats:

**SG-Lang uses OpenAI-compatible API:**
```
POST /v1/chat/completions
{
  "model": "deepseek-r1-distill-qwen-32b",
  "messages": [{"role": "user", "content": "..."}],
  "stream": true
}
```

**Router canonical format:**
```
ChatRequest  → { engine, message, stream }
ChatResponse → { content, tokens, timing, backend }
```

---

## 8. Engine Overview (After 2.1b)

| Engine | Provider | Model | Size | Use Case |
|--------|----------|-------|------|----------|
| local_worker_small | ollama | deepseek-coder-v2:16b | 8.9GB | Fast coding |
| local_worker_heavy | ollama | qwen3-coder:30b | 18GB | Heavy coding |
| local_thinker | ollama | deepseek-r1:32b | 19GB | Reasoning |
| local_thinker_qwen | ollama | qwen2.5:32b | 19GB | Reasoning (Qwen) |
| local_thinker_heavy | ollama | deepseek-r1:70b | 42GB | Deep reasoning |
| **local_architect** | **ollama** | **qwen2.5:72b-instruct** | **47GB** | **Architect (primary)** |
| **local_architect_sg** | **sglang** | **deepseek-r1-distill-qwen-32b** | **~20-25GB** | **Architect (SG-Lang)** |

**Total: 7 engines** (6 Ollama + 1 SG-Lang)

---

## 9. Timeline Estimate

| WP | Effort | Dependencies |
|----|--------|--------------|
| WP-2.1b-1 | 1-2 days | Spark access, VRAM check |
| WP-2.1b-2 | 1 day | WP-2.1b-1 complete |
| WP-2.1b-3 | 0.5 day | WP-2.1b-2 complete |
| WP-2.1b-4 | 0.5 day | WP-2.1b-3 complete |

**Total:** ~3-4 days

---

## 10. Risks & Mitigations

| Risk | Impact | Mitigation |
|------|--------|------------|
| Chosen model doesn't perform well | Medium | Compare with existing 72B Ollama architect |
| SG-Lang API changes | Medium | Pin version, adapter abstracts differences |
| GPU contention Ollama/SG-Lang | Medium | Operational rules, monitor VRAM |
| Long response times | Low | Document in UI, user expectations set |
| Service instability | Medium | Restart policy in systemd, health monitoring |
| Docker vs native install complexity | Low | Start with Docker (LMSYS-tested), migrate if needed |

---

## 11. Model Selection Rationale

**Why DeepSeek-R1-Distill-Qwen-32B for SG-Lang?**

| Criterion | R1-Distill-32B (SG-Lang) | Qwen2.5-72B (Ollama) |
|-----------|--------------------------|----------------------|
| VRAM | ~20-25 GB (light) | ~47 GB (heavy) |
| Reasoning | Strong (R1 distillation) | Strong |
| Purpose | Test SG-Lang runtime | Primary architect |
| Coexistence | ✅ Can run alongside 72B | Already active |

**Strategy:** Keep 72B as primary architect (proven), add 32B on SG-Lang for runtime testing and lighter workloads.

---

**Maintainer:** Mirko Kubin  
**Last Updated:** 2025-12-07  
**Next Phase:** 2.2 (Backend Orchestration)
