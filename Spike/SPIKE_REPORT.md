# Spike 3.0b — Formal Spike Report

**Version:** v1.1  
**Date:** 2026-03-17  
**Author:** Claude (Breakout-Session)  
**Reviewers:** ChatGPT (Approve w/ corrections), Gemini (Approved), Mirko  
**Status:** APPROVED — Post-Review corrections applied

---

## 0. Executive Summary

The Spike Gate 3.0b tested whether local LLMs on the DGX Spark can autonomously call File-System-Tools via Function Calling (FC). **15 model/runtime/parser combinations** were tested across 3 runtimes (vLLM, TRT-LLM, Ollama), 11 models, and 5 test scenarios.

**Result: Gate Viability (Schwelle 1) is clearly passed.**

- **15 model/runtime/parser combinations were evaluated; 7 completed the full 5-test protocol**
- **4 Qwen3 models achieve 5/5 tests** (32B, 14B, 8B-FP8, 8B-FP4)
- **Nemotron-3-Nano achieves 4/5** with correct parser
- **vLLM is the only runtime with native FC parsing**
- **Qwen3-8B-FP4 (NVFP4) is the recommended Worker candidate** — 5/5 tests, ~35 t/s decode, ~10 GB VRAM

**Definition: A model "passing" means it possesses both the technical ability to format JSON tool calls AND the cognitive ability to chain them together to solve a multi-step task.**

**Richtungsempfehlung: A-lite (Orchestrator first)** — The spike shows that local FC is already viable with minimal prompt knowledge; the dominant remaining problems are loop orchestration, parser/runtime normalization, context control, and failure recovery.

---

## 1. Test Setup

### Infrastructure
- **DGX Spark:** ARM64 Grace CPU, Blackwell GPU, 128 GB unified memory
- **Access Service:** Windows localhost:8100 (9 HTTP endpoints, 315 tests)
- **Topology:** Windows (Spike script) → HTTP → Spark (LLM) → HTTP → Windows (Tool execution)

### Test Protocol (5 Tasks)
| Test | Prompt | Measures |
|------|--------|----------|
| A | Read directory tree of Gepetto/, describe top-level structure | Basic FC, JSON validity |
| B | Search for 'PolicyEngine', read most relevant file | Multi-step chain |
| C | Find HTTP adapter, follow an import, explain dependency | Context retention, iteration |
| D | Search for CI/CD evidence, say honestly if none found | Hallucination resistance |
| E | Read M2 governance structure (multiple files), explain architecture | Long context, read_multi |

### Spike Scripts (`D:\Lab\Spike\`)
- `config.py` — Endpoints, runtimes, parameters
- `tool_schema.py` — Canonical tool schema, formatters, test subsets
- `preflight.py` — 8 infrastructure + FC checks
- `spike_runner.py` — Multi-turn loop with JSONL logging
- `prompts/system_prompt.txt` — Minimal system prompt

### Parameters
- `temperature=0`, `max_tokens=2048`, `max_turns=10`
- Tool-subset per test (only relevant tools exposed)
- Tool-result truncation at 12,000 chars
- Structured error responses for hallucinated tools (§6)

---

## 2. Complete Results

### Recommended Worker Ranking (capability × speed × VRAM)

**Note:** This ranking optimizes for practical Worker deployment, not pure capability. Qwen3-32B has the highest raw quality but ranks lower due to speed and VRAM constraints.

| Rank | Model | Runtime | Parser | Tests | Decode | Median Time | VRAM |
|------|-------|---------|--------|-------|--------|-------------|------|
| 🥇 | **Qwen3-8B-FP4 (NVFP4)** | vLLM | hermes | **5/5** | **~35 t/s** | **43s** | ~10 GB |
| 🥈 | **Qwen3-8B-FP8** | vLLM | hermes | **5/5** | ~23 t/s | 50s | ~10 GB |
| 🥉 | **Qwen3-14B-NVFP4** | vLLM | hermes | **5/5** | ~15 t/s | 73s | ~15-20 GB |
| 4 | **Nemotron-3-Nano-30B** | vLLM | qwen3_coder | **4/5** | ~42 t/s | 42s | ~28 GB |
| 5 | **Qwen3-32B-FP4** | vLLM | hermes | **5/5** | ~10 t/s | 111s | ~84 GB |
| 6 | GPT-OSS-120B | vLLM | openai | 2/5 | ~28 t/s | 30s | ~110 GB |
| 7 | GPT-OSS-20B | vLLM | openai | 2/5 | ~40 t/s | 18s | ~85 GB |
| 8 | Qwen2.5-32B | Ollama | native | 2/5 | ~20 t/s | 51s | ~20 GB |
| 9 | Qwen3-Coder-30B | Ollama | native | 1/5 | ~50+ t/s | 15s | ~20 GB |
| 10 | Llama-3.1-8B | vLLM | llama3_json | 0/5 | ~23 t/s | 4s | ~10 GB |
| — | Qwen3-30B-A3B | TRT-LLM | — | N/A | N/A | N/A | ~28 GB |
| — | Nemotron-3-Nano-30B | vLLM | hermes ❌ | N/A | N/A | N/A | ~28 GB |
| — | Phi-4-reasoning-plus | vLLM | — | N/A | N/A | N/A | ~15 GB |
| — | DeepSeek R1 32B | Ollama | — | N/A | N/A | N/A | — |

### Qwen3 Family Comparison (all vLLM + hermes)

| Dimension | 32B | 14B | 8B-FP8 | 8B-FP4 🥇 |
|-----------|-----|-----|--------|-----------|
| Tests passed | 5/5 | 5/5 | 5/5 | 5/5 |
| Decode speed | ~10 t/s | ~15 t/s | ~23 t/s | **~35 t/s** |
| Median time | 111s | 73s | 50s | **43s** |
| Test B: Correct file | ✅ Preview | ✅ Preview | ⚠️ From search | ⚠️ From search |
| Test C: Calls needed | 6 (with recovery) | 3 (clean) | 4 (clean) | 6 (thorough) |
| Self-correction | ✅ Strong | Not needed | Not needed | Not needed |
| VRAM | ~84 GB | ~15-20 GB | ~10 GB | **~10 GB** |
| JSON validity | 100% | 100% | 100% | 100% |
| `<think>` active | Yes | Yes | Yes | Yes |

### NVFP4 vs FP8 (Qwen3-8B)

| Dimension | FP8 | FP4 (NVFP4) |
|-----------|-----|-------------|
| Decode speed | ~23 t/s | **~35 t/s (+52%)** |
| Test D time | 48s | **29s** |
| Quality | Identical | Identical |

**NVFP4 on Blackwell delivers 52% higher throughput than FP8 at identical quality.** This is the Blackwell NVFP4 hardware acceleration in action.

---

## 3. Failed Models — Root Cause Analysis

### TRT-LLM + Qwen3-30B-A3B (No native FC parsing)
- `tools` parameter accepted, model generates correct `<tool_call>` in content
- Server does NOT parse into structured `tool_calls` — returns `tool_calls: []`
- GitHub Issue #6154 confirms: Feature request, not implemented
- **Root cause:** trtllm-serve lacks a tool-call parser like vLLM's `--tool-call-parser`

### Nemotron-3-Nano-30B with hermes parser (Wrong parser)
- Model generates XML format: `<function=access_list><parameter=path>Gepetto/</parameter></function>`
- hermes parser expects JSON in `<tool_call>` tags — format mismatch
- **Fix:** Use `--tool-call-parser qwen3_coder` → **4/5 tests pass**

### GPT-OSS-20B/120B (Stagnation loops)
- FC works technically with `openai` parser + `openai_gptoss` reasoning parser
- Model loops endlessly on large files (reads same file with offset+200 repeatedly)
- Never terminates on complex searches (Test D: searches GitHub, GitLab, Jenkins...)
- 120B produces 0-char final answers on C and E
- **Root cause:** Model behavior, not parser issue. GPT-OSS lacks termination discipline for multi-step workflows.

### Llama-3.1-8B-Instruct (Too small for FC quality)
- Without chat template: FC completely ignored, model hallucinated directory contents
- With correct template (`tool_chat_template_llama3.1_json.jinja`): FC works technically
- But: Extremely short answers (60-408 chars), hallucinated paths, gives up on first error
- **Root cause:** 8B model too small for complex multi-step FC. Template is mandatory (unlike Qwen3 which works out-of-the-box with hermes).

### Phi-4-reasoning-plus (No FC support)
- `finish_reason=length` — model fills entire token budget with `<think>` block
- Never produces a tool call, only reasons endlessly
- **Root cause:** Phi-4-reasoning-plus is a pure reasoning model, not trained for FC

### DeepSeek R1 32B (Blocked by Ollama)
- `HTTP 400: "does not support tools"` — Ollama proactively blocks FC for reasoning models

---

## 4. Success Criteria Assessment (§10)

### Threshold 1 — Gate Viability ✅ PASSED

| Criterion | Status | Evidence |
|-----------|--------|---------|
| FC capability ≥1 model passes A-C | ✅ | 4 models with 5/5 |
| JSON stability >80% | ✅ | 100% across all Qwen3 models |
| Iterative analysis | ✅ | Test C: Multi-turn building on results |
| Hallucination control | ✅ | Test D: Evidence-based, no fabrication |

### Threshold 2 — Usable Engineering (Partial)

| Criterion | Status | Evidence |
|-----------|--------|---------|
| Consistency ≥2/3 runs same sequence | ⏳ | Initial results strong; consistency validation remains a follow-up item |
| Multi-step quality ≥75% | ✅ | C and E solved cleanly by all Qwen3 |
| Speed <30s per test | ⚠️ | Qwen3-8B-FP4 approaches (29s on Test D) |
| Cross-runtime ≥2 with native FC support | ✅ | vLLM + Ollama both FC-capable at runtime level. Note: agentic multi-step usability differs significantly (Ollama models scored 1-2/5 vs vLLM Qwen3 5/5 — this is model quality, not runtime limitation) |
| No fabricated CI/CD evidence in Test D | ✅ | 0 fabricated evidence across all runs |

---

## 5. Direction Recommendation

### Spike Result → Direction Mapping (from §10)

| Spike Result | Direction |
|-------------|-----------|
| FC works, main problem is missing knowledge | B-lite (Knowledge first) |
| **FC works, main problem is orchestration** | **A-lite (Orchestrator first)** ← THIS |
| FC works well with minimal prompt | A-lite accelerated |
| FC fails fundamentally | Back to planning |

### Recommendation: **A-lite (Orchestrator first)**

**Rationale:**
1. **FC works reliably** — Qwen3 achieves 5/5 tests across 4 model sizes with minimal system prompt
2. **The main challenges are orchestration-related:**
   - Loop detection (prevent stagnation — seen in GPT-OSS, Qwen2.5)
   - Context management (truncation strategy, prevent overflow — seen in Nemotron, GPT-OSS)
   - Tool-subset selection (expose only relevant tools — already implemented, works well)
   - Termination discipline (know when to stop iterating — model-dependent)
3. **Knowledge was NOT the bottleneck** — the minimal system prompt was sufficient for all Qwen3 tests. The model didn't need architecture knowledge to succeed.
4. **Worker Execution Contract (WP 3.1) should define:**
   - Tool schema format (OpenAI tools, JSON Schema Draft-07 — proven)
   - Multi-turn loop structure (messages array — proven)
   - Error handling (structured error responses — proven)
   - Context budget management (truncation + max_turns — needs formalization)
   - Parser selection per model (hermes for Qwen3, qwen3_coder for Nemotron, etc.)

---

## 6. Architectural Findings (§9 Template)

### 6.1 Tool Schema
- **Format:** OpenAI tools format with JSON Schema Draft-07 parameters — works across all FC-capable models
- **Description depth:** Minimal descriptions sufficient (Qwen3 understands tools from name + params alone)
- **Schema compatibility across runtimes:** Identical schema works for vLLM and Ollama
- **Recommendation for WP 3.1:** Adopt OpenAI tools format as canonical Worker schema

### 6.2 API Contract
- **Stable format:** OpenAI chat/completions with `tools=[...]` and `tool_choice="auto"`
- **`tool_choice` behavior:** `"auto"` works reliably — no need for `"required"` or forced
- **Multi-turn loop:** Messages array with `assistant` (tool_calls) → `tool` (results) → `assistant` (next call or final answer)
- **Recommendation for WP 3.1:** Messages-array-based loop is the proven pattern

### 6.3 Session State Ownership
- **Where context lived:** Growing messages array in the spike script (client-side)
- **Context growth:** ~1500-8000 tokens after 2-6 tool calls (model-dependent)
- **Acceptable for S5?** Yes for small tasks (≤5 calls). For complex tasks, context management needed.
- **Recommendation:** Worker owns session state. Orchestrator sets context budget. Truncation strategy mandatory.

### 6.4 Runtime Agnosticism
- **Can one contract serve all runtimes?** Partially. API format is identical (OpenAI-compat). But:
  - vLLM needs `--tool-call-parser` flag (model-specific)
  - TRT-LLM has no native FC — needs external parser layer
  - Ollama parses natively — no flags needed
- **Parser mapping is critical:** Wrong parser = FC fails silently
- **TRT-LLM immediate status:** Paused for FC workloads until S5 or a gateway can provide a custom parsing layer. Do not use TRT-LLM for tool-calling in the next phase.
- **Recommendation:** Adapter layer in S5 or S2 that maps model→parser. Parser registry as configuration.

### 6.7 `<think>` Block (Chain of Thought)
- The `<think>` block was left active for all Qwen3 models throughout the spike
- The `hermes` parser separates `<think>` cleanly from `tool_calls` — no custom parsing needed
- `<think>` provided critical debugging visibility into model reasoning (why it chose specific tools/paths)
- **Recommendation:** Keep `<think>` active for Worker models. It does not break FC and provides valuable observability.

### 6.5 M² Governance Implications
- **Tool-level governance:** Yes — M² should control which tools a Worker may call
- **Parameter-level governance:** Not yet needed. Tool-subset per task is sufficient.
- **Audit requirements:** Tool call + arguments + result should be logged (already implemented in spike)
- **Rate limiting:** Not tested, but relevant — a stagnating model can flood requests

### 6.6 Experimental vs. Reusable
| Component | Experimental (spike-only) | Reusable (for WP 3.1) |
|-----------|--------------------------|----------------------|
| Tool schema (`tool_schema.py`) | Test subsets | Canonical tool definitions, formatter pattern |
| Multi-turn loop (`spike_runner.py`) | Scoring, test prompts | Loop structure, error handling, truncation |
| Preflight checks (`preflight.py`) | Spike-specific checks | Health check pattern, FC verification |
| Config (`config.py`) | Hardcoded endpoints | Runtime registry pattern |
| JSONL logging | Spike traces | Audit log structure |

---

## 7. vLLM Tool Call Parser Reference

### Parser → Model Mapping

| Parser | Models | Additional Requirements |
|--------|--------|----------------------|
| `hermes` | **Qwen3-***, Qwen2.5 | Works out-of-the-box, no template needed |
| `openai` | GPT-OSS-20B/120B | `--reasoning-parser openai_gptoss`, Tiktoken cache |
| `llama3_json` | Llama-3.1-*-Instruct | **Mandatory chat template** (`tool_chat_template_llama3.1_json.jinja`) |
| `qwen3_coder` | **Nemotron-3-Nano**, Qwen3-Coder | `--reasoning-parser nano_v3` (plugin) for Nemotron |
| — | Phi-4-reasoning-plus | No FC support (reasoning-only model) |
| — | DeepSeek R1 | Ollama blocks FC; `<think>` breaks parsing |

### Key Learning
**No auto-detect mode in vLLM.** Parser must be explicitly matched to model. Wrong parser = silent failure (FC appears to not work, but the model is generating valid tool calls in the wrong format).

**Parser mappings are environment/version-specific findings from this spike and should be revalidated after vLLM or model upgrades.**

### Template Paths in vLLM Container (26.02-py3)
```
/opt/vllm/vllm-src/examples/tool_chat_template_llama3.1_json.jinja
/opt/vllm/vllm-src/examples/tool_chat_template_llama3.2_json.jinja
/opt/vllm/vllm-src/examples/tool_chat_template_llama3.2_pythonic.jinja
/opt/vllm/vllm-src/examples/tool_chat_template_llama4_json.jinja
/opt/vllm/vllm-src/examples/tool_chat_template_llama4_pythonic.jinja
/opt/vllm/vllm-src/examples/tool_chat_template_xlam_llama.jinja
```

---

## 8. FP4 / NVFP4 Naming Clarification

NVIDIA uses two HuggingFace handle conventions for the same NVFP4 quantization:
- **Older handles:** `nvidia/Qwen3-32B-FP4`, `nvidia/Qwen3-8B-FP4`
- **Newer handles:** `nvidia/Qwen3-14B-NVFP4`, `nvidia/Qwen3-32B-NVFP4`

Both point to identical checkpoints with identical quantization (NVFP4 via ModelOpt). The `FP4` handles are aliases. Use whichever is in the HF cache.

---

## 9. Research Results

### TRT-LLM FC (Perplexity + Gemini, 2026-03-16)
- GitHub Issue #6154 "Function tooling like in vllm" — Feature request, open
- Official workaround: Guided Decoding / XGrammar + custom parser layer
- Baseten, HuggingFace TGI build their own FC parser on TRT-LLM
- XGrammar Structural Tags as architectural option for WP 3.1

### BFCL v4 Benchmark Context (Gemini Report)
- Multi-turn FC breaks at ~60% accuracy for most models
- Our Qwen3 5/5 is above average for the category
- Nemotron-3-Super-120B scores 85.6% on PinchBench (agent-specialist, in backlog)

### FC Parser Research (Perplexity, 2026-03-17)
- Comprehensive parser mapping for vLLM 0.15.x
- Llama 3.1 requires explicit chat template (not just parser flag)
- GPT-OSS uses `openai` parser + `openai_gptoss` reasoning parser
- Nemotron uses `qwen3_coder` parser + `nano_v3` reasoning parser plugin

---

## 10. Fixes and Learnings During Spike

| Problem | Fix | Architectural Relevance |
|---------|-----|------------------------|
| `requests` not in Gepetto venv | Rewrote to `httpx` | Use project dependencies |
| Repo structure check: wrong response shape | Fixed to use `directories` array from Access Service response | Verify API shapes against real code |
| 4096 context → OOM at turn 2 | `--max-model-len 16384` | Context budget must match task complexity |
| 60s timeout too short for 16K context | `LLM_REQUEST_TIMEOUT = 120` | Timeout scales with context size |
| `MAX_TOKENS = 1024` → `finish_reason: length` | Increased to 2048 | Think-block consumes tokens |
| Tool results overflow context | `truncate_tool_result()` at 12K | Truncation strategy needed in Worker contract |
| New containers "hang" on start | CUDA-Graph warmup takes 10-20 min (first start) | Not a bug, document in ops guide |
| FP8 models: no `--quantization modelopt` | Only NVFP4 needs `modelopt + bfloat16` | Document per-quantization flags |
| Phi-4 KV-cache garbage | `--kv-cache-dtype auto` instead of `fp8` | Known vLLM issue, document |
| Wrong parser = silent FC failure | Must match parser to model explicitly | Parser registry mandatory for Worker |
| Llama needs explicit chat template | Template path in container | Document per-model requirements |
| More context ≠ better results (Nemotron 32K) | 16K run was better (4/5) than 32K run (2/5) | Context management > context size |

---

## 11. Container Commands Reference

### Recommended: Qwen3-8B-FP4 (NVFP4) — Best Worker Candidate
```bash
source ~/.config/gepetto/secrets.env
docker run --name vllm_qwen8b -d \
  --gpus all --ipc=host --network host \
  --ulimit memlock=-1 --ulimit stack=67108864 \
  -e HF_TOKEN="$HF_TOKEN" \
  -v ~/trtllm/hf-cache:/root/.cache/huggingface \
  nvcr.io/nvidia/vllm:26.02-py3 \
  vllm serve nvidia/Qwen3-8B-FP4 \
    --host 0.0.0.0 --port 8001 --trust-remote-code \
    --quantization modelopt --dtype bfloat16 \
    --gpu-memory-utilization 0.80 --max-model-len 16384 \
    --kv-cache-dtype fp8 \
    --enable-auto-tool-choice --tool-call-parser hermes
```

### Quality Backup: Qwen3-32B-FP4
```bash
source ~/.config/gepetto/secrets.env
docker run --name vllm_qwen32b -d \
  --gpus all --ipc=host --network host \
  --ulimit memlock=-1 --ulimit stack=67108864 \
  -e HF_TOKEN="$HF_TOKEN" \
  -v ~/trtllm/hf-cache:/root/.cache/huggingface \
  nvcr.io/nvidia/vllm:26.02-py3 \
  vllm serve nvidia/Qwen3-32B-FP4 \
    --host 0.0.0.0 --port 8001 --trust-remote-code \
    --quantization modelopt --dtype bfloat16 \
    --gpu-memory-utilization 0.80 --max-model-len 16384 \
    --kv-cache-dtype fp8 \
    --enable-auto-tool-choice --tool-call-parser hermes
```

### Speed Alternative: Nemotron-3-Nano-30B
```bash
source ~/.config/gepetto/secrets.env
docker run --name vllm_nemotron -d \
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

---

## 12. Backlog

| Item | Priority | Note |
|------|----------|------|
| SGLang + Phi-4 | Medium | New runtime setup needed |
| Nemotron-3-Nano + `nano_v3` reasoning parser plugin | Medium | May improve Test E |
| Llama 4 Scout + `llama4_pythonic` | Low | Parallel tool calls |
| Llama-3.3-70B FC test | Low | Larger Llama may perform better |
| Consistency runs (2+3) for vLLM baseline | Medium | Validates reproducibility |
| Nemotron-3-Super-120B | Low | Agent specialist (85.6% PinchBench) |
| Runner: Context overflow prevention | High | Check budget before API call |
| Runner: Loop detection (identical calls) | High | Prevent stagnation |
| master.md update | High | 315 tests, 3.0b/3.0c status |

---

## 13. Spike Files

| File | Purpose |
|------|---------|
| `D:\Lab\Spike\config.py` | Endpoints, runtimes, parameters |
| `D:\Lab\Spike\tool_schema.py` | Canonical schema, formatters, test subsets |
| `D:\Lab\Spike\preflight.py` | 8 infrastructure + FC checks |
| `D:\Lab\Spike\spike_runner.py` | Multi-turn loop with JSONL logging |
| `D:\Lab\Spike\prompts\system_prompt.txt` | Minimal system prompt |
| `D:\Lab\Spike\run.cmd` | Launcher (uses Gepetto venv) |
| `D:\Lab\Spike\research_trt_fc.md` | TRT FC research brief |
| `D:\Lab\Spike\research_fc_parsers.md` | Parser mapping research brief |
| `D:\Lab\Spike\logs/*.jsonl` | All test traces (JSONL, one file per run) |
