# BL-052 W1 — Model Landscape Report + Research Shortlist v0

**Version:** v1.0 (persisted companion of `Z_Archiv/workspace_bl052/workspace/BL-052_Baseline_IST_Before_Assessment.md`)
**Sources:** R1-P (Perplexity), R1-G (Gemini), R1-X (Grok) — all responding to Research Brief R1. Source quality: all three mix priority-1 (model cards, runtime docs) with priority-3/4 (VRAM-calculator sites, Reddit). Every memory number below is **research input, not ground truth** — probes + campaign produce truth (I8).
**Gate:** G1 draft — shortlist awaits operator approval.

---

## 1. Three-way convergence (high confidence)

1. **Qwen3.6-27B-NVFP4 is the consensus core candidate on BOTH platforms** (all three: current/strong; multiple NVFP4 builds ~17–22 GB weights; hybrid attention → light KV).
2. **Nemotron-3-Super-120B-A12B-NVFP4 is the consensus Spark heavy anchor** (all three: current; weights 50–75 GB; NVIDIA stack, reasoning toggle, MTP).
3. **Mistral-Small-3.2-24B is the consensus ProArt tool-caller** (~15 GB, strict FC/JSON, fixes infinite-generation bugs; Ollama/vLLM).
4. **Llama-3.3-70B: superseded** (all three) — drop from candidacy (W9 confirms retirement).
5. **GPT-OSS-120B/20B: aging/superseded** (P+G superseded, X "aging") — no shortlist slot; W9 legacy-comparison anchor only.
6. **Out of envelope everywhere:** GLM-5.2 (multi-GPU class), Kimi K2.6 (~370–560 GB), DeepSeek-V4-Flash (~170 GB > 118 GB UMA). Track, don't acquire.
7. **Platform B is a ≤23 GB knife-edge:** artifact ≈23 GB ⇒ PCIe paging ⇒ ~5 tok/s collapse (R1-G) — real loaded footprint decides, confirming the brief's premise.

## 2. Conflict register (I8 — resolve empirically, not editorially)

| # | Conflict | Positions | Decision relevance | Resolution |
|---|---|---|---|---|
| W1-C1 | **Qwen3.6-27B KV size / ProArt max context** | R1-G: 16.8 GB weights, KV 1 GB@32k → ~128k ctx on 5090. R1-P: 20.6 GB weights (ocicek), KV ~8–10 GB@32k (scaled from measured 65 GB@256k) → 8–16k practical. R1-X: 18–22 GB, 8–32k. R1-G's KV numbers are inconsistent with the measured 256k anchor R1-P cites. | Comfortable vs. edge ProArt fit | Campaign L0/L4 measurement (load + nvidia-smi at 8k/32k) |
| W1-C2 | **Nemotron-Super Spark context ceiling** | R1-G: hybrid KV tiny → 1M ctx "safe". R1-P: community-measured 93–99 GB @24–65k, UMA saturation + freeze >65k → ceiling 24–32k. R1-X: 32–64k. | Spark anchor's operating envelope; UMA freeze = worst failure mode | L0 with conservative pre-alloc (util ≤0.85, max-model-len stepped up); >32k untested |
| W1-C3 | **Qwen3.6-35B-A3B tool-calling** | R1-X: current, preferred over 27B. R1-G: DEPRECATED — XML-in-think tool-call bug under vLLM/SGLang parsers (empty tool_calls). R1-P: low confidence. | FC is core — bug would disqualify | On disk → **L1 FC gate decides**; no pre-test exclusion (I5) |
| W1-C4 | **Old Qwen3 8B/14B/32B status** | R1-G: superseded, delete. R1-X/P: current. | Only live registered workers (qwen8b-fp4 = "recommended") | W9 legacy triage with tests; production workers stay until successors qualified |
| W1-C5 | **Nemotron-Nano-30B** | R1-X: current/efficient. R1-G: superseded (sandwiched). | Mid-size Spark slot | P2 reserve; W9 |
| W1-C6 | **Which 27B build fits ProArt** | On-disk **unsloth build = 24.6 GB artifact** — likely paging/unloadable on 23 GB. R1-P recommends ocicek (20.6 GB) / ThinkingCap (20.6 GB); selimaktas needs `VLLM_NVFP4_VRAM=1` else 27.65 GB. | The consensus model may be present in the wrong variant | Download ocicek + ThinkingCap; L0 compare vs. unsloth |

## 3. Research Shortlist v0 (combination rows per I1/I4 — one primary runtime path each)

### Platform A — DGX Spark (≤~118 GB usable UMA)

| P | Model (build) | Quant | Runtime path (primary) | Parser/mode | Context target (initial) | On disk? | Note |
|---|---|---|---|---|---|---|---|
| **P0** | Qwen3.6-27B (unsloth; + ocicek/ThinkingCap after download) | NVFP4 | vLLM 26.06 | qwen3 reasoning + tool parser | 32k → probe up | ✓ (unsloth) | consensus core; C1/C6 |
| **P0** | Nemotron-3-Super-120B-A12B | NVFP4 | vLLM 26.06 | nemotron_v3 reasoning | **≤32k until C2 resolved** | ✓ | heavy anchor; UMA-freeze risk |
| **P0** | Qwen3-Next-80B-A3B-Instruct | NVFP4 | **SGLang 26.06** (hybrid-native) | qwen3_coder tool parser | 64k | ✓ | I4 hypothesis: SGLang primary — doubles as SGLang first-activation vehicle |
| P1 | Gemma-4-31B-IT | NVFP4 | vLLM custom `gemma4-cu130` | gemma4 parser | ≤32k | ✓ | Apache-2.0; mid-context companion; R2-C3 applies |
| P1 | Qwen3.6-35B-A3B | NVFP4 | vLLM 26.06 | qwen3 — **explicit L1 FC gate (C3)** | 32k | ✓ | bug allegation to verify |
| P1 | Llama-4-Scout-17B-16E | NVFP4 (RedHatAI) | vLLM 26.06 | llama4_pythonic | 32–64k | ✓ | **license check before campaign** (EU-restriction clause) |
| P2 | Qwen3.5-122B-A10B | NVFP4 | vLLM | — | 32k | ✗ | repo existence verified (fetch started); download = operator call |
| P2 | Nemotron-3-Nano-30B-A3B | FP8/NVFP4 | vLLM | NVIDIA FC | 64k | ✓ | C5 reserve |
| P2 | Phi-4-reasoning-plus | NVFP4 | vLLM | — | 32k | ✓ | small reasoner; TTFT-heavy |

### Platform B — ProArt (≤~23 GB VRAM; conservative pre-alloc or Ollama-dynamic)

| P | Model (build) | Quant | Runtime path (primary) | Context target (initial) | On disk? | Note |
|---|---|---|---|---|---|---|
| **P0** | Qwen3.6-27B (**ocicek or ThinkingCap — downloads in flight**; unsloth 24.6 GB likely unfit) | NVFP4 | vLLM 26.06 (util ≤0.80, fp8 KV) | 8k → probe (C1) | unsloth only | the envelope decider |
| **P0** | Mistral-Small-3.2-24B | NVFP4 | vLLM 26.06 | 32k | ✓ | consensus tool-caller; image-limit guard |
| P1 | Phi-4-reasoning-plus | NVFP4 | vLLM | 32–64k | ✓ | comfortable fit |
| P1 | Qwen3-14B | NVFP4 | vLLM | 64k | ✓ (×2 builds) | safe baseline; W9 comparison bridge |
| P2 | Gemma-4 (12B/E4B or 31B tight-fit) | NVFP4/GGUF | vLLM or Ollama | 32k | ✗ | download only if gap shows |

Vision/multimodal (Qwen3-VL family, Phi-4-multimodal, Nemotron-Omni, diffusiongemma): **out of scope** — no shortlist rows; storage fate = W9.

## 4. Gap list + rejected recommendations

Downloads: ocicek/Qwen3.6-27B-NVFP4 (~20.6 GB, both platforms — resolves C6) · sakamakismile/ThinkingCap-Qwen3.6-27B-NVFP4 (~20.6 GB, both — reasoning-distilled, −46% think-length) · optional nvidia/Qwen3.5-122B-A10B-NVFP4 (~75 GB, Spark; repo verified).
**Rejected:** R1-G's DeepSeek-V4-Flash acquisition (no envelope fit, no consumer — σ-Pivot/I5); R1-G's immediate deletion list (deletions = W9 output after tests; old Qwen3-8B are live production workers; operator deletion ruling applies).

## 5. Feed-forward → W2 (all verified/contested in W2 report)

TRT rc21 FC parser status · vLLM hybrid V2-runner crash (#38041) · SM121 backend question (flashinfer_b12x vs Marlin) · `VLLM_NVFP4_VRAM` trap · FP8 KV default · pre-alloc discipline A ≤0.85 / B ≤0.80.
