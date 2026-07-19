# BL-052 W0-A — Live Inventory & Drift Report

**Version:** v1.0 (persisted companion of BL-052_Baseline_IST_Before_Assessment.md; Parts A+B+C captured, Part D synthesized)
**Date:** 2026-07-19
**Sources:** Part A = operator (ProArt, 2026-07-19) · Part B = Spark-CC WO W0-A-1 · Part C = Windows-CC WO W0-A-2 (v2) · Part D = Architect synthesis.
**Status:** frozen IST for W1–W11. Supersedes master.md §4 and both runtime fact sheets as current-state source.

---

## Part A — ProArt P16 (frozen 2026-07-19)

**Host:** RTX 5090 24 GB (WDDM), driver 610.62/WSL 610.43.02, CUDA 13.3, no native nvcc/docker. WSL2 Ubuntu-24.04 (kernel 6.18.33.2), `.wslconfig`: mirrored net, **memory=32GB** (explicit cap of 64 GB), swap 8G, autoMemoryReclaim. WSL rootfs 1007G/227G used. GPU passthrough verified. Docker 29.4.0 in-distro, `docker ps -a` empty (cold).

**Containers (7):** sglang 26.05+26.06, trt-llm rc19+rc21, vllm 26.05.post1+26.06 (all nvcr), cuda-base. Pattern: two consecutive versions per runtime. April images all removed.

**Models `D:\LLM\huggingface\hub` (6, 77.6 GB, mtime 06-24):** nvidia/Phi-4-multimodal-NVFP4 8.4G · nvidia/Phi-4-reasoning-plus-NVFP4 10.0G · nvidia/Qwen3-14B-NVFP4 9.8G · RedHatAI/Mistral-Small-3.2-24B-NVFP4 15.0G · RedHatAI/Qwen3-14B-NVFP4 9.8G · **unsloth/Qwen3.6-27B-NVFP4 24.6G** (artifact ≈ VRAM — load-feasibility probe question). Since April: −6 small models, +3. `D:\LLM\tensorrt` empty (no TRT engine ever built). Ollama Windows-native: **7 engines, 38.9G, all ≈2026-02** (dolphin-llama3:8b, dolphin3:8b, deepseek-coder-v2:16b, deepseek-coder:6.7b, qwen3:14b, qwen3:8b, llama3.1:8b) — 5 undocumented, all legacy-gen → W9.

**Profiles: none.** No `targets/proart/`, no agent deployment; historical operation = manual docker-run (fact sheet §4). April assessment evidence exists (7 ProArt summaries) but predates current containers.

## Part B — DGX Spark (frozen 2026-07-19, Spark-CC)

**Device:** GB10, driver 580.159.03, CUDA 13.0, 121Gi mem, 20 cores, 3.7T disk (1.7T used). Kernel 6.17.0-1026. Idle: no inference runtime running, GPU 0%, Ollama daemon down (on-demand by design). Agent **active**: v1.0.2, bundle 2026.07.14.1, staged layout `/opt/gepetto/{device-agent,profiles}/current→releases/...` + previous (rollback), `~/gepetto-spark/` absent (BL-029 fold-in clean).

**Models:**
- `~/trtllm/hf-cache/hub` (gepetto-owned): **33 models, 1.1 TB** (claim: 34/758G → churned +~340G). New-generation already on disk: **nvidia/Qwen3.6-35B-A3B-NVFP4 (22G), nvidia/Qwen3-Next-80B-A3B-Instruct-NVFP4 (48G), Nemotron-3-Super-120B-A12B-NVFP4 (75G), gemma-4 family (26B-A4B, 31B, +NVFP4, diffusiongemma), DeepSeek-R1-Distill-Qwen-32B-NVFP4, Qwen3-VL family (8B-NVFP4, Embedding-2B, Reranker-2B/8B), unsloth/Qwen3.6-27B-NVFP4 (also on ProArt), RedHatAI/Llama-4-Scout-NVFP4, gpt-oss-120b (183G) + 20b.**
- **4 FP4≡NVFP4 duplicate pairs, identical snapshot revs, ~130 GB redundant:** Llama-3.3-70B, Llama-4-Scout, Phi-4-reasoning-plus, Qwen3-32B → cleanup candidate (operator decision; deletion ruling applies).
- Undocumented root-owned caches: `~/.cache/huggingface` 30G/2 models (+Nemotron-Nano-**Omni**-30B-NVFP4), `/mnt/models/hub` 7.6G (Qwen2.5-7B-FP8-dynamic), flat `~/trtllm/hf-cache/models--*` remnants ~123M.
- Ollama store 147G, **6 engines = 6/6 MATCH** vs. docs (qwen2.5:32b/72b, deepseek-r1:32b/70b, qwen3-coder:30b, deepseek-coder-v2:16b), OLLAMA_HOST override intact.
- TRT engines: **none built** (`~/trtllm/models` empty).

**Containers (18 images):** ADDED trt rc19/rc20/**rc21**, vllm 26.05/**26.06**, sglang 26.05/**26.06**, vllm-openai:nightly (+4 never-started Created containers); MATCH (still present): vllm 26.03.post1, gemma4-cu130, trt rc11, trt rc2; REMOVED (doc said retained): trt 1.2.0, vllm 26.02, sglang 26.03.post1; + infra images (pytorch 25.06, traefik×2, workbench, bash, cuda-base).

**Anomalies (elevated to pre-probe prerequisites in Baseline §6.0):** (1) unknown uvicorn on `127.0.0.1:11000` (not the agent; PID unresolvable read-only); (2) the two root-owned model caches; (3) `~/tmp-torch` 3.8G, `~/gepetto-bench` 291M, 26 Jan-bench dirs — minor leftovers.

## Part C — Repo side (frozen 2026-07-19, Windows-CC)

**Registry (`registry.db`, live):** `runtime_instances` 55 cols, **16 rows** (10 vLLM @ image 26.03.post1 + 6 TRT @ rc11×5/rc2×1), all device=spark, all runtime_status=OFF, all created_via=**migration**, **fc_parser=NULL, cli_flags={}, quirks={} on every row** — the BL-046 enrichment fields were never populated. Context 32k except gptoss120b 16k (gptoss20b tech 65536/ui 32768). Worker-capable: 5 vLLM (qwen8b-fp4 recommended, qwen8b-fp8/qwen14b/qwen32b supported, nemotron experimental). `runtime_desired_state`: ollama→stopped (only row). No ollama/sglang rows.

**Profiles/Specs (SoT `Gepetto/EC/device_agents/targets/dgx_spark/`):** **16 model-start scripts (10 vLLM + 6 TRT) + 2 infrastructure stop scripts (`vllm_stop.sh`, `trt_stop.sh`)** + 16 specs, all mtime 2026-07-11 17:32 (BL-029 migration). Specs↔Registry **16/16 exact ID match**, scripts↔rows fully matched — the 18-vs-16 delta is fully explained, no orphans. `manifest.yaml` = target-class contract (aarch64, agent 0.0.0.0:8000, layout roots, prereqs: uv 0.11.28, secrets.env, hf-cache, docker+nvidia runtime; ollama optional).

**Repo↔Device hash compare (Architect): 18/18 scripts + 16/16 specs identical (sha256). Zero transfer drift — the bundle channel is byte-faithful.**

**Epoptis (`Gepetto/Epoptis/assessment/`):** 14 assessments (INFRA×4, CHAT×2, FC×3, PERF×3, RES×2), runner 677 LOC, catalog-v0. Hardcodes verified: `"host": "192.168.50.151"` → **config.py:32**, `ACCESS_CLIENT_ID="internal_2"` → **:98**; also hardcoded ports 8001/8002/11434, access-service URL, fc_parser="hermes", stale "vLLM 0.15.1" comment L64. Evidence: 166 result JSONL (2026-04-15…07-08), 12 summaries = 7 ProArt + 5 Spark. **Only 2 of 16 registered models were ever Spark-assessed** (Qwen3-32B, Llama-4-Scout); Gemma-4-31B assessed but has **no Registry row** (custom gemma4-cu130 container). Three description layers located (concept docs / LLM_Assessment_Catalog.md / code comments+dict descriptions).

**Consumers:** S2 (profiles/clients API, bootstrap cleanup), M² (`_resolve_llm_endpoint` → running-heavy endpoint → S5), UI DTOs (worker_status), registry-domain CRUD. S5 gets endpoint from M², not DB. **Epoptis is NOT a Registry consumer** (own hardcoded DEVICES map). Specs/scripts have no Windows-side reader — consumed on-device by agent spec_loader.

**Doc drift verdict:** master.md §4 = stale outlier on every Spark container claim (26.02/0.15.1, rc7 — nothing in repo/DB supports it); FACT_SHEET_Spark_Runtime + DB agree (26.03.post1, rc11/rc2); SGLang tag disagrees across all three sheets; registry FACT_SHEET stale (49→55 cols, 22→16 rows); `FACT_SHEET_SparkAgent.md` no longer exists (double resolved) but master §4 component row still references it. T6 stale-reference list captured (FACT_SHEET_Spark_Runtime §2/§9, WP_4.1.1 sediment table, Comment_Cleanup, Phase4_Strategic_Framework, BacklogMaster BL-050 card prose, generated findings.json) — fixes = W0 close-out.

## Part D — Synthesis: authoritative current state

### D1. The one true stack table (supersedes master.md §4 + both fact sheets)

| Layer | Spark (live) | ProArt (live) |
|---|---|---|
| Deployed/registered profiles | 16 (10 vLLM @ 26.03.post1, 6 TRT @ rc11/rc2), all OFF, byte-identical repo↔device | **none** |
| Runtime images present | vllm 26.03.post1/26.05/**26.06**, trt rc2/rc11/rc19/rc20/**rc21**, sglang 26.05/**26.06**, gemma4-cu130, nightly | vllm 26.05.post1/**26.06**, trt **rc19/rc21**, sglang 26.05/**26.06** |
| Model estate | 33 HF (1.1 TB) + 6 Ollama (147G) + 2 undoc caches | 6 HF (77.6G) + 7 Ollama (38.9G) |
| Running now | agent only; zero inference | nothing (WSL stopped at capture) |
| Assessment evidence | 5 summaries, 2/16 registered models covered, April–July | 7 summaries, April, pre-current-containers |

### D2. Program-relevant findings (feed W1–W7)

1. **Version gap profiles↔images:** registered profiles pin 26.03.post1/rc11 while 26.06/rc21 idle on both devices — the refresh target is already downloaded, nowhere activated. SGLang: images on both devices, zero profiles/rows ever.
2. **Registry enrichment never happened:** cli_flags/quirks/fc_parser empty on all 16 rows, created_via=migration. W5 reconstructs effective launch truth from scripts/specs, decides, canonicalizes (Baseline BV-1) — greenfield within existing schema (I7: deltas only via concept).
3. **Assessment coverage is minimal:** 2/16 Spark-registered models ever assessed; ProArt evidence predates current stack. W8 is effectively a first full campaign, not a re-run.
4. **New-generation candidates already on disk (W1 head start):** Qwen3.6-27B/35B-A3B, Qwen3-Next-80B-A3B, Nemotron-Super-120B-NVFP4, gemma-4 family, GPT-OSS-120B/20B, DeepSeek-R1-Distill-32B-NVFP4, Qwen3-VL family, Nemotron-Nano-Omni-30B.
5. **Ollama is bimodal:** Spark 6 engines = doc-perfect + desired_state managed; ProArt 7 engines undocumented legacy.
6. **Cleanup backlog (operator decisions, not auto; deletion ruling applies):** ~130G FP4≡NVFP4 dups (Spark), 2 root-owned caches, flat-cache remnants, 4 never-started nightly containers, tmp-torch/bench leftovers, ProArt legacy Ollama set.
7. **Open anomaly:** uvicorn `127.0.0.1:11000` on Spark — pre-probe prerequisite (Baseline §6.0).
8. **Doc supersession:** Baseline + this report are the current-state source; master.md §4, FACT_SHEET_Spark_Runtime model/container sections, registry FACT_SHEET counts stale → W0 close-out fixes.

### D3. W0-A status
Parts A/B/C complete, hashes reconciled, drift classified. **W0-A: DONE.** (G0 closed via W0-B scope ratification — see Baseline §3.)
