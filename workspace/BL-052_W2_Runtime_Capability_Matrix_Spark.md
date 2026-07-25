# BL-052 · W2 — Runtime Capability Matrix (Spark)

**Version:** v0.2 (device-scan integrated) · **Date:** 2026-07-21 · **Status:** Framework W2 output (§4 "Runtime Capabilities (R2)"). **Spark half** — ProArt column pending own WSL2 verification (I4). Produced during **BL-052A-S1** (pulled forward, 1× effort). Living document: `EMP` cells fill from the mini-window.
**Feeds:** W5 (Parameter + Profile Contract) · S1 PRP snapshots under `Gepetto/E3/llmac/snapshots/prp/` (their `evidence_provenance` cites the raw scan below).
**Raw evidence:** `workspace/transfer/toplist-doc-scan.md` (spark-509a device scan — model cards + container images + parser registry; the FOUND-verbatim archive; cite as `scan §Bn`/`§An`).
**Result of the scan:** 10/10 models resolved from in-cache cards (+2 bonus repos), zero absent → the planned HF web-research is ~90% obviated. Remaining gaps are runtime decisions, not missing docs.

---

## Legend

**Status:** `PB✓` playbook-found · `MC✓` model-card-found (device cache, verbatim in scan) · `EMP` empirical (PRP run) · `∅` absent-verified · `✖` not in runtime support matrix · `⚠` divergence/decision flag.

**Device image identities (corrected from scan §INVENTORY):**
| Runtime | On device | Doc source | Notes |
|---|---|---|---|
| vLLM (NGC) | **(upd. 2026-07-25, verified)** `nvcr.io/nvidia/vllm:26.06-py3` `sha256:bebcf957…1967e` · `26.03.post1-py3` `sha256:fe21f1b1…530d`. **`26.05` no longer present** | **doc-rich** — full source at `/opt/vllm/vllm-src` (tool_calling.md, reasoning_outputs.md, jinja templates) | 26.06 = vLLM 0.22.1. `26.03.post1` is the tag all 10 vLLM profiles pin — still present, so no profile is image-orphaned yet |
| vLLM (Docker-Hub) | **(upd. 2026-07-25, verified)** exact tags on device: `vllm/vllm-openai:cu130-nightly` `sha256:3dbe092…e776` · `vllm/vllm-openai:gemma4-cu130` `sha256:0d15259…a833`. **A bare `:nightly` tag does NOT exist on the device** — v0.2's `{gemma4-cu130, nightly}` was imprecise | doc-barren (5 stray READMEs) | **PROTECTED (floating tags).** Both digests carry validated mechanisms (plugin-class P-5 · custom-image routing P-3c) and are NOT re-pullable by tag — `cu130-nightly` today ≠ `cu130-nightly` at capture. Do not delete before the mechanism is reproduced on a stably re-pullable image |
| TRT-LLM | **(upd. 2026-07-25, `docker images` verified)** on device: `release:{rc22,rc21,rc11,rc2}` — rc22 `sha256:36d6146d…3bf1b` (NEW 2026-07-24) · rc21 `sha256:13fec2fe…1342` · rc11 `sha256:d91c80ba…1d04` · rc2 `sha256:3731b77f…a9cd`. **rc19/rc20 no longer present** (v0.2 listed them; likely removed in the AP-0 housekeeping) | **ZERO serving docs** (∅ all RCs) — only `trtllm-serve --help` (needs GPU) | device newest = **rc22**; evidence-bound = **rc21** (H1 `019f8194`); rc2 = hard-pin (rc7 SM121 deadlock); playbooks named rc5/9/11/12/13. rc22 container-release number (`NVIDIA Release 26.xx`) OPEN — only readable from an rc22 init-log banner. **TRT column-opening decision (rc21 vs rc22) pending — see §5.** |
| SGLang | **(upd. 2026-07-25, verified)** `nvcr.io/nvidia/sglang:26.06-py3` `sha256:f1e23b1c…4300` — sole SGLang image. **`26.05` no longer present** | doc-rich — `/opt/sglang/sglang-src` | **NOT** `lmsysorg/sglang:*-cu130` (absent). Column start is therefore version-unambiguous today: 26.06 or whatever supersedes it |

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
| Nemotron-3-Super-120B (MIXED_PRECISION) | `EMP`+`MC✓` **plugin-class validated** | `MC✓` (nano-v3, rc21 ✓) | `MC✓` (nemotron_3) |
| Nemotron-3-Nano-30B-A3B (BF16) | `MC✓` (nano_v3 plugin) | `MC✓` (nano-v3) | `MC✓` |
| Gemma-4-31B-IT (NVFP4) | `EMP`+`MC✓` **custom-image routing validated** | `✖` | `✖` (Gemma-4 → 0 docs) |
| gemma-4-26B-A4B-it (BF16, vision) | `MC✓` (`<\|think\|>`) | `✖` | `✖` |
| GPT-OSS-120B (MXFP4) | `MC✓` | `PB✓` (Eagle3, 1 Spark) | `PB✓` |

---

## 2a. vLLM — detail (baseline `vllm serve`, port 8000, `/health`; verbatim in `scan §Bn`)

| Model | Image | Reasoning / Tool parser | Key params (Δ) | Special mechanism | Src | Remarks |
|---|---|---|---|---|---|---|
| Gemma-4-31B-IT-NVFP4 | `gemma4-cu130` @ `sha256:0d15259…` | gemma4 / gemma4 (both built-in) | card: `--quantization modelopt` only (thin); run held at P-3 values (gmu 0.80, host loopback, seqs default) | **custom-container routing — VALIDATED** | `EMP`(P-3c `019f8b2b`)+`MC✓`§B8 | **P-3c PASS.** Single-variable vs P-3: only the image differs. Prefill probe PASS, `prompt_tokens=16223`, `carried_by=content`, status 200 — the vendor image schedules what the standard image could not (P-3 capped chunked prefill at `max_num_batched_tokens=2496`). Embedded vLLM `0.19.1.dev6+g6d4a8e6d2`. Thinnest card of the ten → confirms stock-first. Uses `<\|think\|>` tokens, not `<think>`. |
| gemma-4-26B-A4B-it | `gemma4-cu130` (family) | gemma4 | **BF16 unquantized**, `<\|think\|>` token enables thinking | custom-image routing | `MC✓`§B9 | No `vllm serve` line in card (Transformers-centric). Vision-capable, 128 experts, 49G. |
| Qwen3.5-122B-A10B-NVFP4 | NGC vLLM (card: `vllm:26.04-py3`) | qwen3 / qwen3_coder | `--quantization modelopt_fp4 --kv-cache-dtype fp8 --tensor-parallel-size 1` | — | `MC✓`§B2 | Card has a clean single-GPU serve block. arch `Qwen3_5MoeForConditionalGeneration`. |
| Qwen3.6-27B-NVFP4 ×3 | stock vLLM 0.19–0.21+ | qwen3 / qwen3_coder (from vLLM docs §A1) | ocicek: max-len 8192 gmu 0.92; sakamaki(TP4) max-len 131072 gmu 0.90; unsloth dtype bf16 | — | `MC✓`§B3 | **Each = separate subject.** `sakamakismile` = a fine-tune (`ThinkingCap-`), not an A/B-identical re-quant. Cautions: reasoning → `max_tokens≥4096` or empty content; MTP must be in `ignore` else 0% spec-decode; no W4A16 variant (Marlin fails). |
| Qwen3.6-35B-A3B-NVFP4 | `vllm/vllm-openai:nightly` ⚠ **(upd. 2026-07-25: no bare `:nightly` tag exists on the device — only `cu130-nightly`. Unresolved: whether the card recipe names `nightly` and the device never held it, or the tag was removed. Resolve at vLLM column open before this cell runs.)** | qwen3 / — | **Spark recipe:** gmu **0.85** · quant modelopt · kv fp8 · attn flashinfer · moe marlin · max-model-len 65536 · max-num-seqs 4 · max-num-batched-tokens 8192 · chunked-prefill · async-scheduling · spec mtp(3) + Spark env (`CUTE_DSL_ARCH=sm_121a`, `VLLM_FP8_MOE_BACKEND=flashinfer_cutlass`, …) | — | `MC✓`§B4 | **Supersedes the vLLM-playbook agent recipe** (that used gmu 0.4 / `latest`). `quant_algo=MIXED_PRECISION` (DEVIATION 11). Independently confirms marlin + gmu 0.85 + seqs 4. |
| Qwen3-Next-80B-A3B-Instruct-NVFP4 | NGC vLLM | (Instruct, no think markers) | card: **TP=4** (LLM-API only, no `vllm serve`) | — | `EMP`(PRP-1 @`8fb2682f`)+`MC✓`§B5 ⚠ | Publisher guidance = **TP=4** → single GB10 is off-recipe (corroborates closed device-capability finding). **SGLang is the single-box candidate (mamba knobs).** |
| Nemotron-3-Super-120B-NVFP4 | `cu130-nightly` @ `sha256:3dbe092…` | **super_v3 (plugin)** / qwen3_coder | Spark recipe: moe marlin · quant fp4 · kv fp8 · mamba float32 · gmu **0.90** · max-model-len 256k · seqs 1 · async · chunked-prefill · tp1 + env block | **plugin-class:** mount `super_v3_reasoning_parser.py` (ships in model repo) + env block + cu130-nightly | `EMP`(P-5 `019f8b04`)+`MC✓`§B6 | **P-5 PASS — plugin-class mechanism VALIDATED.** fc=PASS (positive: 1 tool_call, `carried_by=reasoning`, finish `tool_calls`; negative: 0 calls, finish `stop`). Backend marlin + reasoning `super_v3` (plugin) + tool `qwen3_coder` all confirmed. **`carried_by=reasoning` on the positive — `super_v3` carries the call in the reasoning channel**, so a content-only reader would score this FAIL. Generic recipe (built-in `nemotron_v3`, no plugin) also exists in same card. `force_nonempty_content` kwarg = publisher remedy for empty-content routing. |
| Nemotron-3-Nano-30B-A3B-BF16 | NGC vLLM | **nano_v3 (plugin)** / qwen3_coder | max-model-len 262144, tp1, trust-remote-code | plugin-class (nano_v3, plugin-only) | `MC✓`§B7 | Text Nano (not Omni). Ships `nano_v3_reasoning_parser.py`. Hybrid mamba pattern. |
| GPT-OSS-120B (MXFP4) | NGC vLLM | openai_gptoss / openai (both built-in) | card: bare `vllm serve` (harmony auto) | — | `MC✓`§B10 | 183G (largest), only MXFP4, no sampling defaults in gen-config, rope yarn ×32. See TRT Eagle3 row. |
| Llama-4-Scout-17B-16E-NVFP4 (nvidia) | NGC vLLM | llama4_pythonic / — | needs `--tool-call-parser llama4_pythonic --chat-template examples/tool_chat_template_llama4_pythonic.jinja` | — | `MC✓`§B1 ⚠ | **NO chat template in repo (H3).** Card is TRT-only. Supply vLLM's shipped jinja, or use `RedHatAI/…-NVFP4` (bonus, has template). Fixes `run-p5-scout.sh` before any Scout cell. |

## 2b. TRT-LLM — detail (`trtllm-serve`, port 8355; device newest rc22, evidence-bound rc21 — upd. 2026-07-25, see Legend; **no container docs** → cards + `--help` only)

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

**Status 2026-07-21 (superseded by the §4 close below):** `cu130-nightly` pinned `sha256:3dbe092ec5b2cef63b6104d33fa75d6ce53a7870962529ada69f78bbbc38e776`; snapshots `p5-nemotron-vendor` (gmu 0.90 / 256k / seqs 1 — vendor-conformant, single-user) + `p3c-gemma-vendor` (stock, gemma4-cu130) authored & committed. `EMP` cells for both await the mini-window run. Open CC rulings tracked in the S1 close-out (HF_HUB_OFFLINE env, out-of-vendor-spec labels §3.39, P-3c four-variable delta, `parameter_provenance` enum missing `vendor_playbook`).

**Status 2026-07-22: COMPLETE — both mechanisms validated.**

1. **P-5-NEMOTRON (plugin-class): VALIDATED** — run `019f8b04`, COMPLETED/VALID, **fc=PASS**. cu130-nightly + `super_v3` plugin from the cached model snapshot + env block; marlin confirmed at kernel level, tool parser `qwen3_coder` echoed. The positive request carried its call in the **reasoning** channel (`carried_by=reasoning`), which is the plugin doing its job — not an empty content failure.
2. **P-3c (Gemma custom-container routing): VALIDATED** — run `019f8b2b`, COMPLETED/VALID, **prefill=PASS**, `prompt_tokens=16223`, `carried_by=content`. Single-variable test: only the image differs from P-3. The vendor image scheduled and completed a prefill the standard image could not (P-3 auto-raised `max_num_batched_tokens` only to 2496 and stalled).

**Sourcing caveat on the P-3c mechanism.** The *effect* is evidenced; the *new budget* is not. `gemma4-cu130` emits no `max_num_batched_tokens` record at all — its engine-init line states `enable_chunked_prefill=True` and `max_seq_len=262144` and nothing more — so the vendor image's actual token budget is **not established by this run**. Any figure for it must come from a separate observation before it is quoted as the mechanism. Open item, not a stated fact.

**Supersede pending (Contract §8).** The earlier Nemotron run `019f8a17` still reads COMPLETED/VALID/fc=FAIL. That verdict is an artefact of the pre-AP-12 served-name mismatch: both probes returned **HTTP 404**, so FC was never executed. Its correct reading is `run_validity=INVALID · invalid_reason=PROFILE_MISMATCH · fc=NOT_EVALUATED`, superseded by `019f8b04`. **The evidence store has no supersede mechanism**, so this reclassification is unrecorded — see §5.

## 5. Remaining open items

- `MIXED_PRECISION` is not a documented vLLM `quant_algo`; cards 4 & 6 pass `--quantization modelopt`/`fp4` anyway → runtime question, not a doc gap (scan DEVIATION 11).
- Qwen3.6-27B `MC?` on TRT; Qwen3.5-122B/Qwen3.6-35B `MC?` on TRT/SGLang — low priority (W8 campaign fills per matrix cell).
- HF web-research brief: **largely obviated** by the in-cache cards; reserve only for genuinely external cross-checks (e.g. community-quant provenance trust).
- **No supersede mechanism in the evidence store (E3, blocking the Vendor-Validation-2 record close).** `Gepetto/E3/gate/evidence.py` has no reclassification/annotation call, and `_guard_mutable` raises `EvidenceImmutableError` on any write to a COMPLETED bundle. The contract's "supersede, never overwrite" therefore has its *never overwrite* half enforced and its *supersede* half unbuilt: run `019f8a17` cannot be reclassified without a hand-edit that would bypass the store API and sit outside `hash_index.json`. Needs an AP — a sibling reclassification record addressed by run_event_id, hashed like any other artifact. *(upd. 2026-07-25: historical W2 finding — resolved by AP-14; file now `Gepetto/E3/llmac/evidence.py` after the gate→llmac rename.)*
- **vLLM parser needs one deliberate Docker-Hub hardening pass before W8 (owner E3).** Three NGC-only assumptions each broke on the *first* Docker-Hub run and were fixed reactively, one per failure: entrypoint shape (wrapper), `runtime_version` line format (parser regex), and the `WRONG_RUNTIME` marker guard (dense models emit no MoE line). The pattern — not the three bugs — is the finding: `vllm_init` was written against one image family and is being corrected find-by-find. W8 runs dense models broadly, so the remaining assumptions should be swept proactively and fixture-driven (candidates already visible: `quant_algo=` suffix absent on Docker-Hub builds, so `quantization` reads `None` or the wrong format; `NVIDIA Release` container line absent). W2→W8 transition item.
- **Column-opening version decision (NEW 2026-07-25, runtime-major traversal — now normative in Framework v1.2 / I4).** Each runtime column is fixed to ONE BASELINE image version BEFORE its first cell runs, recorded with its digest; per-cell deviations must be named and labelled at column open (vendor-required or out-of-vendor-spec). TRT: **rc22** (newest, pulled 2026-07-24) vs **rc21** (carries the H1 FC first-evidence PASS, run `019f8194`; choosing rc22 does NOT inherit that evidence — the cell must be re-filled). The vLLM column needs three images by construction: NGC baseline · `gemma4-cu130` (Gemma-4 prefill) · `cu130-nightly` (Nemotron-Super plugin class). Column order Spark: vLLM → TRT → SGLang. **Timing risk:** NGC monthly tags are `YY.MM`; the device holds vLLM/SGLang `26.06`, so `26.07` is due within days — the vLLM column start may collide with a fresh release. Decide at column open, record the choice, never re-version mid-column.
- **Evidence-image reproducibility check (2026-07-25, `docker images --digests`): all four vLLM evidence bundles still have their source image on the device, digest-matched** — `019f84f4` → `bebcf957…` (NGC 26.06) · `019f8b2b` → `0d15259…` (gemma4-cu130) · `019f8b04`/`019f8a17` → `3dbe092…` (cu130-nightly). The vLLM empirical base is therefore currently reproducible; the two Docker-Hub digests are the fragile half (floating tags, see Legend).
- ProArt column: pending own WSL2 local-inference verification (I4) → second matrix.
- Corrections folded here: Nemotron parsers now precise (generic `nemotron_v3` built-in · Spark `super_v3` plugin · Nano `nano_v3` plugin — three distinct recipes); SGLang image = NGC not lmsysorg; SGLang not thin.
