# BL-052 W2 — Runtime Capability Report

**Version:** v1.0 (persisted companion of `Z_Archiv/workspace_bl052/workspace/BL-052_Baseline_IST_Before_Assessment.md`)
**Sources:** R2-P (Perplexity), R2-X (Grok), R2-G (Gemini) on Research Brief R2. All memory/backend claims = research input; PRP probes + campaign produce truth (I8).
**Fold-in 2026-07-31:** a second external research round (vLLM runtime versions, Gemini + Perplexity) produced **no citable source** and nothing from it is recorded here — see matrix §5. The device inventory and the R2-C3 status below are corrected against our own raw evidence.
**Feeds:** G1 (primary paths), W4 (probe list), W5 (flags/profile contract), W7 (observability, timeouts).

---

## 1. Consensus (all three sources)

1. **Hybrid-attention rule (V2 = CONFIRMED):** vLLM V2-Model-Runner crashes on hybrids (`AssertionError: AttentionSpec`, issue #38041) — unfixed in 26.06. **Rule: V1 runner (never set `VLLM_USE_V2_MODEL_RUNNER=1`) for Qwen3.6/Qwen3-Next/Nemotron-3.** Standard GQA models (Scout, Mistral) unaffected.
2. **SGLang is primary for Qwen3-Next-80B (V5 = CONFIRMED)** and generally the most robust hybrid-attention runtime (ShadowRadix; reported ~50–60 tok/s on Spark incl. NEXTN/EAGLE3 MTP). *(upd. 2026-08-02: the version pin here read **26.06**, which was deleted from the device on 2026-07-31 with zero evidence references; **26.07** is the sole SGLang image — matrix Legend. The runtime choice stands, since the confirmation was SGLang-vs-vLLM on hybrids and not a statement about a version, but it was formed on 26.06 documents and **no SGLang run has ever been made**, so 26.07 inherits nothing. The version itself belongs to W8 column open.)*
3. **UMA discipline:** vLLM default utilization (~0.9+) is fatal on GB10 (NGC known issue, all releases). Cap **≤0.85, large models 0.70–0.80**; cap `--max-model-len`; Nemotron on Spark additionally `--max-num-seqs 4` (26.05 notes). SGLang `--mem-fraction-static ≤0.80–0.85` on UMA. Failure mode = the documented UMA freeze. *(citation added 2026-08-02 — omission, not an error: **the governing statement of the UMA rule is `BL-052A-S1_PRP_Launch_Procedures.md` §1 (amended 2026-07-21), not this line**, and that is the version `Gepetto/E3/llmac/subjects.py` implements. Deliberately not restated here. This paragraph is the research-round reading and states the cap harder than the evidence carries: **0.85 is a vendor guideline with a safety margin, not a measured boundary** — P-5 (`019f8b04`) ran Nemotron-Super on Spark at gmu 0.90 with no freeze, the operator may lower it under memory pressure, and it is to be tested upward.)*
4. **`VLLM_NVFP4_VRAM=1` (V3): build-specific** (selimaktas custom kernel plugin), NOT a general NVFP4 mechanism.
5. **SGLang cannot use Nemotron-Super MTP** (explicit NGC release-note limitation 26.05+26.06) — Nemotron MTP experiments belong on vLLM (or TRT, pending R2-C2).
6. **Version pins:** vLLM **26.06** (exception: gpt-oss-120B OOMs on 26.06/Spark per NGC notes → use 26.05 for that model, relevant to W9) · SGLang **26.06** · TRT-LLM **rc21** · Ollama **0.20.7**. *(upd. 2026-07-31 — device reality has moved: SGLang **26.06 no longer exists on the device**, only 26.07, so that pin is void and the SGLang column opens on 26.07. vLLM 26.06 is still present and is the sealed G4 column baseline, with 26.07 beside it as a candidate. TRT rc21 stands and is held because it carries the H1 evidence. The 26.05 exception for gpt-oss is unreachable — 26.05 is gone from the device. Baseline choices belong to W8 column open, not here.)*
7. **Parser inventory vLLM 26.06 (0.22.1):** `qwen3`/`qwen3_coder`, `nemotron_v3`, `gemma4`, `hermes`, `mistral`, `llama4_pythonic`, + reasoning parsers with `reasoning_content` separation; xgrammar 0.2.0 structured output. SGLang mirrors qwen-family parsers. Legacy profiles pinned `hermes` (vLLM 0.15-era) — parser upgrade is part of the refresh.
8. **Observability:** vLLM/SGLang Prometheus + health endpoints (manifest-automation-ready, W7); TRT via metrics config; Ollama minimal.
9. **Startup budgets (W7 timeouts):** Nemotron-Super NVFP4 on Spark can take **20+ min** to load (forum-verified); TRT SM121 engine builds = minutes-to-tens AOT; SGLang JIT phase needs mem-fraction headroom.

## 2. Conflict register (empirical resolution via PRP)

| # | Conflict | Positions | Resolution |
|---|---|---|---|
| **R2-C1** | **NVFP4 backend on SM121/SM_120: Marlin vs. flashinfer_b12x** | R2-X: `flashinfer_b12x` + `CUTE_DSL_ARCH=sm_121a` mandatory, Marlin 2–2.5× slower. R2-P: forum "Marlin Fix" = Marlin **16% faster** + 7 GB less vs. default FlashInfer. R2-G: SM120/121 lack tcgen05 → default FlashInfer-CUTLASS FP4 **broken** (NaN/illegal access); Marlin (`VLLM_NVFP4_GEMM_BACKEND=marlin`) imperative; SGLang natively patched. Synthesis: auto-path broken on our silicon; TWO candidate fixes. | **PRP-1 backend A/B** (one hybrid NVFP4 on Spark: correctness/NaN + tok/s + RSS). **Campaign start for NVFP4 models hard-gated on PRP-1.** |
| **R2-C2** | **TRT-LLM rc21 native FC parser** | R2-G: REFUTED — rc21 has `--tool_parser` (qwen3, qwen3_coder, gemma4, deepseek_v4), clean `tool_calls` (trtllm-serve docs + #9784). R2-P: unclear. R2-X: residual empty-tool_calls reports. | **PRP-2** (high priority): if R2-G right, TRT becomes FC-assessable + strong vLLM fallback → changes W4 scope. |
| **R2-C3** | **Gemma-4 on stock vLLM 26.06** | R2-P: still needs custom container. R2-G: transformers 5.6.0 fixes arch BUT **prefill hang >~4k** (Dual-RoPE, #39914) — container-independent. R2-X: unclear. | Custom container stays known-good; **PRP-3** stock + 8k-prefill probe. Until cleared: prefill >4k untrusted. **STILL OPEN (upd. 2026-07-31):** PRP-3 ran as P-3 (`019f84f4`) and **never generated** — both probes returned HTTP 404, so the 8k-prefill question was not answered and "custom container stays known-good" rests on nothing (matrix §4, claim withdrawn). What we do have: the vendor image completed a 16,223-token prefill (`019f8b2b`), so a >4k hang is at least not universal — but there is no stock-image counterpart to compare. Prefill >4k on stock remains untrusted; re-run at W8 with a served name that matches. |
| **R2-C4** | **WSL2 memory penalty** | R2-G claims fixed ~16 GiB DXGI tax on SM_120+WSL2. **Not observed in own April ProArt runs (22,972/24,463 MiB loaded)**; cited issue (#41619) = RTX PRO 6000 96 GB + hybrid-Mamba contiguous allocation. Fixed-tax claim over-generalized; hybrid host/VRAM allocation under WSL2 remains unverified. | **PRP-4** hybrid-model probe on B only. Envelope unchanged pending probe. |

## 3. Per-model primary paths (campaign starting points; A/B only with hypothesis)

| Model | Platform | Primary | Parser/flags | A/B hypothesis |
|---|---|---|---|---|
| Qwen3.6-27B | A | vLLM 26.06, V1 runner | `--reasoning-parser qwen3 --tool-call-parser qwen3_coder --enable-auto-tool-choice --kv-cache-dtype fp8 --gpu-memory-utilization 0.80` + backend per PRP-1 | vLLM vs. SGLang (R2-G claims SGLang wins on hybrids) |
| Qwen3.6-27B | B | vLLM 26.06 (util ≤0.80, fp8 KV) | same parsers | — |
| Qwen3.6-35B-A3B | A | vLLM 26.06, V1 | same + **L1 FC gate** (W1-C3) | SGLang if vLLM FC fails |
| Qwen3-Next-80B-A3B | A | **SGLang 26.07** *(upd. 2026-08-02: read "SGLang 26.06" — deleted from the device 2026-07-31, zero evidence references; 26.07 is the sole SGLang image. Runtime unchanged, version re-pinned only; see §1.2)* | `--tool-call-parser qwen3_coder --reasoning-parser qwen3 --mem-fraction-static 0.80` (+ NEXTN later) | vLLM V1 fallback only |
| Nemotron-3-Super-120B | A | vLLM 26.06, V1 | `--reasoning-parser nemotron_v3`, util 0.80, `--max-num-seqs 4`, ≤32k until W1-C2 resolved, fp8 KV; 20-min load budget | TRT rc21 (MTP+FC) — only if PRP-2 passes |
| Gemma-4-31B | A/B | custom `gemma4-cu130` | `--tool-call-parser gemma4`; prefill >4k untrusted until PRP-3 | stock 26.06 probe |
| Llama-4-Scout | A | vLLM 26.06 (V2 OK, standard GQA) | `llama4_pythonic` + known manual chat template | TRT rc21 optional after PRP-2 |
| Mistral-Small-3.2-24B | B (also A) | vLLM 26.06 | `--tool-call-parser mistral`, `--limit-mm-per-prompt '{"image":0}'` | — |
| Phi-4-reasoning-plus | B (also A) | vLLM 26.06 | reasoning parser TBD in probe; max_tokens cap | — |
| Qwen3-14B/8B | A/B | vLLM 26.06 | qwen3 parsers (upgrade from legacy hermes) | — |

## 4. Watch-outs (→ W5 profile contract + W7)

UMA: util ≤0.85 guideline *(2026-08-02: read "hard rule" — it is a vendor guideline with a safety margin, not a measured limit; governing statement in `BL-052A-S1_PRP_Launch_Procedures.md` §1, see §1.3 note)*, big models 0.70–0.80, max-num-seqs caps; monitor free UMA in manifests. · WSL2: size against observed `nvidia-smi`, never spec; avoid `PYTORCH_CUDA_ALLOC_CONF=expandable_segments` (breaks Blackwell WSL2). · Silent backend fallback: probes/manifests must log ACTIVE backend, not requested. · MTP memory-additive → OOM risk at high util. · FP8 KV: calibrated scales preferred over blind `fp8`. · TRT engine (re)build cost budgeted in profile scripts. · SGLang scheduler/upload sockets: secure (release-note warning). · 26.03→26.06 CLI largely stable; still smoke old serve lines before reuse.

## 5. Pre-Contract Runtime Probes (PRP)

**Status:** hypothesis spikes, NOT contract evidence, NOT comparable with campaign results; full probe manifests + raw data required (I8). Prerequisites first: Baseline §6.0 (port-11000 resolution + effective cache-path/revision resolution per runtime).
PRP-1 backend A/B marlin vs flashinfer_b12x (Spark, one hybrid NVFP4; correctness/NaN + tok/s + RSS) — NVFP4 campaign gate · PRP-2 TRT rc21 FC (`tool_calls` populated?) · PRP-3 Gemma-4 stock container + 8k-prefill · PRP-4 hybrid-Mamba allocation on ProArt/WSL2 · PRP-5 per-model parser sanity (ACTIVE parser + reasoning_content separation logged) · PRP-6 startup-time per profile (timeout budgets).
