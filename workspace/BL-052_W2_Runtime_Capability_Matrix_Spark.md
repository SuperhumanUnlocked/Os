# BL-052 · W2 — Runtime Capability Matrix (Spark)

**Version:** v0.2 (device-scan integrated) · **Date:** 2026-07-21 · **Status:** Framework W2 output (§4 "Runtime Capabilities (R2)"). **Spark half** — ProArt column pending own WSL2 verification (I4). Produced during **BL-052A-S1** (pulled forward, 1× effort). Living document: `EMP` cells fill from the mini-window.
**Feeds:** W5 (Parameter + Profile Contract) · S1 PRP snapshots under `Gepetto/E3/gate/snapshots/prp/` (their `evidence_provenance` cites the raw scan below).
**Raw evidence:** `workspace/transfer/toplist-doc-scan.md` (spark-509a device scan — model cards + container images + parser registry; the FOUND-verbatim archive; cite as `scan §Bn`/`§An`).
**Result of the scan:** 10/10 models resolved from in-cache cards (+2 bonus repos), zero absent → the planned HF web-research is ~90% obviated. Remaining gaps are runtime decisions, not missing docs.

---

## Legend

**Status:** `PB✓` playbook-found · `MC✓` model-card-found (device cache, verbatim in scan) · `EMP` empirical (PRP run) · `∅` absent-verified · `✖` not in runtime support matrix · `⚠` divergence/decision flag.

**Device image identities (corrected from scan §INVENTORY):**
| Runtime | On device | Doc source | Notes |
|---|---|---|---|
| vLLM (NGC) | `nvcr.io/nvidia/vllm:{26.06,26.05,26.03.post1}-py3` | **doc-rich** — full source at `/opt/vllm/vllm-src` (tool_calling.md, reasoning_outputs.md, jinja templates) | 26.06 = vLLM 0.22.1 |
| vLLM (Docker-Hub) | `vllm/vllm-openai:{gemma4-cu130, nightly}` | doc-barren (5 stray READMEs) | `cu130-nightly` pinned `sha256:3dbe092…` (present on device) |
| TRT-LLM | `release:{rc21,rc20,rc19,rc11,rc2}` | **ZERO serving docs** (∅ all RCs) — only `trtllm-serve --help` (needs GPU) | device = rc21; playbooks named rc5/9/11/12/13 |
| SGLang | `nvcr.io/nvidia/sglang:{26.06,26.05}-py3` | doc-rich — `/opt/sglang/sglang-src` | **NOT** `lmsysorg/sglang:*-cu130` (absent) |

**Parser registry (vLLM 26.06 built-in, scan §A1/§H5):** reasoning built-in = `qwen3, gemma4, nemotron_v3, openai_gptoss, deepseek_r1, …`; **plugin-only = `super_v3` (Nemotron-Super), `nano_v3` (Nemotron-Nano)**. tool built-in = `qwen3_coder, qwen3_xml, gemma4, llama4_pythonic, llama4_json, mistral, hermes, phi4_mini_json, openai, …`.

**Binding rules:** playbook/card = guidance, device init-log = truth. Floating tags (`gemma4-cu130`, `nightly`, `latest-cu130`) pinned by **digest** at run. `gpu-memory-utilization`/`free_gpu_memory_fraction` > 0.85 → out-of-vendor-spec for MANUAL_PRP. Container baseline (procedures §1) unchanged.

---

## 1. Coverage grid

| Model (quant / arch) | vLLM | TRT-LLM | SGLang |
|---|---|---|---|
| Llama-4-Scout-17B-16E (NVFP4) | `MC✓` ⚠ no-template | `MC✓`/`PB✓` | `PB✓` (chat-tmpl `llama-4`) |
| Qwen3.5-122B-A10B (NVFP4) | `MC✓` | `MC?` | `PB✓` |
| Qwen3.6-27B (NVFP4) ×3 | `MC✓` (3 cards) | `MC?` | `MC✓` (unsloth) |
| Qwen3.6-35B-A3B (MIXED_PRECISION) | `MC✓` **Spark recipe** | `MC?` | `MC?` |
| Qwen3-Next-80B-A3B-Instruct (NVFP4) | `EMP`+`MC✓` ⚠ TP=4 | `MC✓` (LLM-API, TP=4) | `PB✓` **mamba knobs** |
| Nemotron-3-Super-120B (MIXED_PRECISION) | `MC✓` (super_v3 plugin; cu130-nightly) | `MC✓` (nano-v3, rc21 ✓) | `MC✓` (nemotron_3) |
| Nemotron-3-Nano-30B-A3B (BF16) | `MC✓` (nano_v3 plugin) | `MC✓` (nano-v3) | `MC✓` |
| Gemma-4-31B-IT (NVFP4) | `MC✓` (thin card) | `✖` | `✖` (Gemma-4 → 0 docs) |
| gemma-4-26B-A4B-it (BF16, vision) | `MC✓` (`<\|think\|>`) | `✖` | `✖` |
| GPT-OSS-120B (MXFP4) | `MC✓` | `PB✓` (Eagle3, 1 Spark) | `PB✓` |

---

## 2a. vLLM — detail (baseline `vllm serve`, port 8000, `/health`; verbatim in `scan §Bn`)

| Model | Image | Reasoning / Tool parser | Key params (Δ) | Special mechanism | Src | Remarks |
|---|---|---|---|---|---|---|
| Gemma-4-31B-IT-NVFP4 | `gemma4-cu130` (present, doc-barren) | gemma4 / gemma4 (both built-in) | card: `--quantization modelopt` only (thin) | custom-image routing | `MC✓`§B8 | **P-3c subject.** Thinnest card of the ten → confirms stock-first. Uses `<\|think\|>` tokens, not `<think>`. Attention left unquantized. |
| gemma-4-26B-A4B-it | `gemma4-cu130` (family) | gemma4 | **BF16 unquantized**, `<\|think\|>` token enables thinking | custom-image routing | `MC✓`§B9 | No `vllm serve` line in card (Transformers-centric). Vision-capable, 128 experts, 49G. |
| Qwen3.5-122B-A10B-NVFP4 | NGC vLLM (card: `vllm:26.04-py3`) | qwen3 / qwen3_coder | `--quantization modelopt_fp4 --kv-cache-dtype fp8 --tensor-parallel-size 1` | — | `MC✓`§B2 | Card has a clean single-GPU serve block. arch `Qwen3_5MoeForConditionalGeneration`. |
| Qwen3.6-27B-NVFP4 ×3 | stock vLLM 0.19–0.21+ | qwen3 / qwen3_coder (from vLLM docs §A1) | ocicek: max-len 8192 gmu 0.92; sakamaki(TP4) max-len 131072 gmu 0.90; unsloth dtype bf16 | — | `MC✓`§B3 | **Each = separate subject.** `sakamakismile` = a fine-tune (`ThinkingCap-`), not an A/B-identical re-quant. Cautions: reasoning → `max_tokens≥4096` or empty content; MTP must be in `ignore` else 0% spec-decode; no W4A16 variant (Marlin fails). |
| Qwen3.6-35B-A3B-NVFP4 | `vllm/vllm-openai:nightly` (present) | qwen3 / — | **Spark recipe:** gmu **0.85** · quant modelopt · kv fp8 · attn flashinfer · moe marlin · max-model-len 65536 · max-num-seqs 4 · max-num-batched-tokens 8192 · chunked-prefill · async-scheduling · spec mtp(3) + Spark env (`CUTE_DSL_ARCH=sm_121a`, `VLLM_FP8_MOE_BACKEND=flashinfer_cutlass`, …) | — | `MC✓`§B4 | **Supersedes the vLLM-playbook agent recipe** (that used gmu 0.4 / `latest`). `quant_algo=MIXED_PRECISION` (DEVIATION 11). Independently confirms marlin + gmu 0.85 + seqs 4. |
| Qwen3-Next-80B-A3B-Instruct-NVFP4 | NGC vLLM | (Instruct, no think markers) | card: **TP=4** (LLM-API only, no `vllm serve`) | — | `EMP`(PRP-1 @`8fb2682f`)+`MC✓`§B5 ⚠ | Publisher guidance = **TP=4** → single GB10 is off-recipe (corroborates closed device-capability finding). **SGLang is the single-box candidate (mamba knobs).** |
| Nemotron-3-Super-120B-NVFP4 | `cu130-nightly` @ `sha256:3dbe092…` | **super_v3 (plugin)** / qwen3_coder | Spark recipe: moe marlin · quant fp4 · kv fp8 · mamba float32 · gmu **0.90** · max-model-len 256k · seqs 1 · async · chunked-prefill · tp1 + env block | **plugin-class:** mount `super_v3_reasoning_parser.py` (ships in model repo) + env block + cu130-nightly | `MC✓`§B6 | **P-5 subject — snapshot `p5-nemotron-vendor` authored/committed 2026-07-21.** Generic recipe (built-in `nemotron_v3`, no plugin) also exists in same card. `force_nonempty_content` kwarg = publisher remedy for empty-content routing. |
| Nemotron-3-Nano-30B-A3B-BF16 | NGC vLLM | **nano_v3 (plugin)** / qwen3_coder | max-model-len 262144, tp1, trust-remote-code | plugin-class (nano_v3, plugin-only) | `MC✓`§B7 | Text Nano (not Omni). Ships `nano_v3_reasoning_parser.py`. Hybrid mamba pattern. |
| GPT-OSS-120B (MXFP4) | NGC vLLM | openai_gptoss / openai (both built-in) | card: bare `vllm serve` (harmony auto) | — | `MC✓`§B10 | 183G (largest), only MXFP4, no sampling defaults in gen-config, rope yarn ×32. See TRT Eagle3 row. |
| Llama-4-Scout-17B-16E-NVFP4 (nvidia) | NGC vLLM | llama4_pythonic / — | needs `--tool-call-parser llama4_pythonic --chat-template examples/tool_chat_template_llama4_pythonic.jinja` | — | `MC✓`§B1 ⚠ | **NO chat template in repo (H3).** Card is TRT-only. Supply vLLM's shipped jinja, or use `RedHatAI/…-NVFP4` (bonus, has template). Fixes `run-p5-scout.sh` before any Scout cell. |

## 2b. TRT-LLM — detail (`trtllm-serve`, port 8355; device rc21; **no container docs** → cards + `--help` only)

| Model | Image | Reasoning / Tool parser | Key params (Δ) | Src | Remarks |
|---|---|---|---|---|---|
| Qwen3-32B(-FP4) | `release:rc21` (device) | — / **qwen3** (NOT qwen3_coder) | hf-checkpoint serve | `EMP` (H1 `019f8194`) | FC first-evidence PASS. tool_parser not log-observable → declared manifest gap. Qwen FC reference. |
| Nemotron-3-Super-120B-NVFP4 | playbook named `rc9`; **rc21 present** | **nano-v3** / qwen3_coder | YAML: kv fp8 · CUTLASS MoE · MTP(3) · mamba fp16+stochastic · port 8123 · max_seq_len 1048576 · tp1 ep1 | `MC✓`§B6 | **No-pull fallback for P-5** — but tests TRT-standard, not plugin-class. |
| GPT-OSS-120B (MXFP4) | `release:<rc>` | — | tiktoken prereq · EAGLE-3 draft `gpt-oss-120b-Eagle3-long-context`, max_draft_len 5, free_gpu_memory_fraction 0.9 | `PB✓` | Chat model, single Spark OK. #16377 (Eagle3 drops tool_calls) doesn't bite (chat only). |
| Llama-4-Scout-17B-16E-FP4 | `release:<rc>` | `MC?` | card vLLM/TRT: `attn_backend=FLASHINFER, backend=pytorch, TP=8` | `MC✓`§B1 / `PB✓` (listed) | Publisher TP=8 → off single-box recipe. |
| Qwen3-Next-80B | `release:<rc>` | — | card LLM-API: TP=4 | `MC✓`§B5 | Off single-box. |
| Qwen3.5/3.6, Gemma×2, Nano-BF16 | — | nano-v3 (Nano) | — | `✖`(Gemma)/`MC?` | Gemma not in TRT support; others card-governed. |

## 2c. SGLang — detail (`sglang.launch_server`, port 30000; NGC image, **doc-rich**)

| Model | Parsers | Key params (Δ) | Src | Remarks |
|---|---|---|---|---|
| Qwen3-Next-80B-A3B-Instruct | qwen3 | **`--max-mamba-cache-size` · `--mamba-full-memory-ratio` (0.9) · `--mamba-ssm-dtype` · NEXTN spec** | `PB✓`§A7 | **Lead candidate to load 80B on ONE Spark** — exposes the mamba/attention split TRT lacked. NVFP4 → `--quantization modelopt_fp4`. |
| Llama-4-Scout | — | `--context-length 1000000` · **`--chat-template llama-4`** (solves H3 on SGLang) · attn auto-select (Blackwell→trtllm_mha) | `PB✓`§A7 | |
| Nemotron-3-Super / Nano | qwen3_coder / **nemotron_3** (Super), nano_v3 (Nano) | card SGLang blocks | `MC✓`§B6/B7 | |
| Qwen3.5-122B | qwen3 | doc `qwen3_5.md` | `PB✓`§A7 | |
| GPT-OSS-120B | openai_gptoss | doc `gpt_oss.md` | `PB✓`§A7 | |
| Qwen3.6-27B (unsloth) | qwen3 | `--speculative-algo NEXTN --speculative-num-steps 3` | `MC✓`§B3 | |
| Gemma-4 ×2 | — | — | `✖` | `Gemma-4 → 0` in SGLang docs. |

---

## 3. Provenance (verbatim archive)

Playbook cells → `workspace/Spark Playbooks/nvidia/<runtime>/README.md` (see v0.1). **Model-card cells → `workspace/transfer/toplist-doc-scan.md` §B1–§B10** (each with resolved repo id + `refs/main` commit + verbatim serve block + generation_config). Container/registry facts → §A1–§A8. EMP cells → PRP runs `019f8194` (H1), PRP-1 `8fb2682f`.

---

## 4. Vendor-Validation-2 (S1 mini-window)

**Status 2026-07-21:** `cu130-nightly` pinned `sha256:3dbe092ec5b2cef63b6104d33fa75d6ce53a7870962529ada69f78bbbc38e776`; snapshots `p5-nemotron-vendor` (gmu 0.90 / 256k / seqs 1 — vendor-conformant, single-user) + `p3c-gemma-vendor` (stock, gemma4-cu130) authored & committed. `EMP` cells for both await the mini-window run. Open CC rulings tracked in the S1 close-out (HF_HUB_OFFLINE env, out-of-vendor-spec labels §3.39, P-3c four-variable delta, `parameter_provenance` enum missing `vendor_playbook`).

1. **P-5-NEMOTRON (plugin-class):** cu130-nightly + super_v3 plugin (from cached model snapshot) + env block + marlin + kv fp8 + mamba float32. Watch: fc_verdict + parser evidence + MoE-backend line (kernel-level `marlin` expectation).
2. **P-3c (Gemma custom-image routing):** stock params, gemma4-cu130. Watch: prefill_verdict + prompt_tokens on the P-3 ~8k prompt (does the vendor image schedule what the standard image couldn't).

## 5. Remaining open items

- `MIXED_PRECISION` is not a documented vLLM `quant_algo`; cards 4 & 6 pass `--quantization modelopt`/`fp4` anyway → runtime question, not a doc gap (scan DEVIATION 11).
- Qwen3.6-27B `MC?` on TRT; Qwen3.5-122B/Qwen3.6-35B `MC?` on TRT/SGLang — low priority (W8 campaign fills per matrix cell).
- HF web-research brief: **largely obviated** by the in-cache cards; reserve only for genuinely external cross-checks (e.g. community-quant provenance trust).
- ProArt column: pending own WSL2 local-inference verification (I4) → second matrix.
- Corrections folded here: Nemotron parsers now precise (generic `nemotron_v3` built-in · Spark `super_v3` plugin · Nano `nano_v3` plugin — three distinct recipes); SGLang image = NGC not lmsysorg; SGLang not thin.
