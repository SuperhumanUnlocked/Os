---
Header_Standard: "V1.4"
Title: "WP-2.1b Spec - SG-Lang Integration (DeepSeek V2.5)"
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
  Phase 2.1b extends local intelligence with SG-Lang runtime for DeepSeek V2.5.
  Ollama remains for smaller models (16B-70B). SG-Lang handles heavy architect
  workloads. Includes VRAM constraints and realistic model sizing.
DocID: "wp21b0001spec0000000000000000001"
Visibility: "Visible"
Version: "1.0.0"
Created_Date: "2025-12-07"

Calls:
  - "Gepetto.Router.Service"
  - "Gepetto.Router.Adapters"

DependsOn:
  - "pip:sglang@latest"
  - "service:Ollama.Server"
  - "service:SGLang.Server"
---

# WP-2.1b Spec – SG-Lang Integration (DeepSeek V2.5)

**Version:** v1.0.0  
**Status:** Review  
**Phase:** 2.1b  
**Predecessor:** Phase 2.1.a (Router + UI) ✅ COMPLETE

---

## 1. Objective

Phase 2.1b extends the local intelligence layer with a second model runtime:

| Runtime | Purpose | Models |
|---------|---------|--------|
| **Ollama** (existing) | Standard models | 16B, 30B, 32B, 70B |
| **SG-Lang** (new) | Heavy architect | DeepSeek V2.5 (32B/70B quantized) |

**Why SG-Lang for V2.5?**
- SG-Lang provides better tensor scheduling and batching for large models
- Separate runtime prevents interference with Ollama workloads
- Optimized for reasoning-heavy architect tasks

**Result:** New engine `local_architect` available in UI for heavy architecture/planning tasks.

---

## 2. Hardware Requirements

### 2.1 VRAM Constraints (CRITICAL)

| Model | VRAM Required | Spark Feasibility |
|-------|---------------|-------------------|
| DeepSeek V2.5 236B (full) | ~180+ GB | ❌ Does NOT fit |
| DeepSeek V2.5 70B (quantized) | ~42-50 GB | ✅ Fits with headroom |
| DeepSeek V2.5 32B (quantized) | ~20-25 GB | ✅ Comfortable fit |

**Decision:** Start with **32B quantized**, add 70B if VRAM permits.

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
- Model: Start with **deepseek-v2.5:32b** (upgrade to 70b after VRAM validation)
- systemd service: `gepetto-sglang.service`

### 3.2 Router Extension

- New adapter: `SGLangAdapter`
- Provider switch in `/api/chat`:
  - `provider: ollama` → existing OllamaAdapter
  - `provider: sglang` → new SGLangAdapter
- Health check for SG-Lang backend (with fallback chain)
- Latency/token measurement identical to Ollama

### 3.3 engines.yaml Update

New engine entries:

```yaml
local_architect:
  provider: sglang
  endpoint: http://127.0.0.1:9000
  model: deepseek-v2.5:32b
  max_context: 32768
  description: "DeepSeek V2.5 architect (via SG-Lang)"
  tags: [architecture, reasoning]
  enabled: true

# Enabled after VRAM validation
local_architect_heavy:
  provider: sglang
  endpoint: http://127.0.0.1:9000
  model: deepseek-v2.5:70b
  max_context: 32768
  description: "DeepSeek V2.5 heavy architect (via SG-Lang)"
  tags: [architecture, reasoning, heavy]
  enabled: false  # Enable after VRAM check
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
  "sglang": {
    "status": "up|degraded|down",
    "model_loaded": "deepseek-v2.5:32b",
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

- Add `local_architect` to engine dropdown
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
| Full 236B model | Not feasible on Spark |

---

## 5. Work Packages

### WP-2.1b-1: SG-Lang Installation & Base Test

**Goal:** SG-Lang runs on Spark with model loaded, independent of Router.

**Tasks:**
1. Check available VRAM on Spark (`nvidia-smi`)
2. Create directory structure: `~/gepetto-spark/sglang/`
3. Install SG-Lang (pip in dedicated venv)
4. Download/configure DeepSeek V2.5:32b model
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
- [ ] `engine: "local_architect"` returns valid response
- [ ] Health shows `sglang: up/degraded/down`
- [ ] Streaming works (if supported)
- [ ] Fallback health check (TCP) works when API unavailable

### WP-2.1b-3: engines.yaml & UI Update

**Goal:** V2.5 accessible via UI.

**Tasks:**
1. Add `local_architect` to engines.yaml
2. Add to UI dropdown (hardcoded)
3. Test hot-reload of config
4. Add UI hint for long response times

**Acceptance:**
- [ ] Engine visible in dropdown
- [ ] Chat with `local_architect` works end-to-end
- [ ] Telemetry (tokens, latency) displayed
- [ ] User informed about expected latency

### WP-2.1b-4: Concurrency & Operational Rules

**Goal:** System remains stable under load.

**Tasks:**
1. Implement Semaphore for SG-Lang (max 1 request)
2. Document operational constraints
3. Test: 2-3 parallel requests → queued, not crashed
4. Document GPU coordination rules (Ollama + SG-Lang)

**Acceptance:**
- [ ] Parallel requests to `local_architect` are serialized
- [ ] No GPU OOM errors under normal use
- [ ] Operational rules documented in README
- [ ] VRAM coordination guidelines documented

---

## 6. Acceptance Criteria (Phase 2.1b Complete)

- [ ] SG-Lang runs as systemd service on Spark
- [ ] DeepSeek V2.5:32b responds via Router
- [ ] `local_architect` visible in `/api/models`
- [ ] UI can chat with `local_architect`
- [ ] Health endpoint shows both backends with status
- [ ] Concurrency limits enforced (Semaphore)
- [ ] No interference with Ollama workloads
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
    --model-path deepseek-ai/deepseek-v2.5-32b \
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
| Manual discipline | Avoid parallel 70B Ollama + SG-Lang |
| Restart to switch | Model change requires service restart |

**Note:** No automatic enforcement in 2.1b. Documented as operational constraint.

### 7.4 API Translation

The `SGLangAdapter` translates between Router and SG-Lang formats:

**SG-Lang uses OpenAI-compatible API:**
```
POST /v1/chat/completions
{
  "model": "deepseek-v2.5:32b",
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
| local_thinker_heavy | ollama | deepseek-r1:70b | 42GB | Deep reasoning |
| **local_architect** | **sglang** | **deepseek-v2.5:32b** | **~22GB** | **Architecture** |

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
| 32B model still too large | High | Check VRAM first, have fallback plan |
| SG-Lang API changes | Medium | Pin version, adapter abstracts differences |
| GPU contention Ollama/SG-Lang | Medium | Operational rules, monitor VRAM |
| Long response times | Low | Document in UI, user expectations set |
| Service instability | Medium | Restart policy in systemd, health monitoring |

---

**Maintainer:** Mirko Kubin  
**Last Updated:** 2025-12-07  
**Next Phase:** 2.2 (Backend Orchestration)
