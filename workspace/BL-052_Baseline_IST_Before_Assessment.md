# BL-052 — Baseline Report: IST Status Before Assessment (W0–W2)

**Version:** v1.0 (PERSISTED — ChatGPT review incorporated, Gemini review incorporated, operator directive added)
**Date:** 2026-07-19
**Program:** BL-052 (framework: `workspace/BL-052_Framework_Assessment_Runtime_Renewal.md`)
**Companion evidence (persisted):** `BL-052_W0A_Live_Inventory_Report.md` (full inventory detail) · `BL-052_W1_Model_Landscape_Report.md` · `BL-052_W2_Runtime_Capability_Report.md` (each with per-conflict source anchors). Raw research responses (3× W1, 3× W2) operator-held in chat history.
**Reading rule:** claims are tagged **[measured]** (live-verified 2026-07-19), **[derived]** (computed from measurements + documented constants), **[assumption]** (working assumption, to be probed), **[research]** (external claim, probe/campaign decides).

---

## 0. Baseline Verdicts (the three system truths this baseline exposed)

**BV-1 — Registry-SoT ≠ effective launch SoT.** The Registry is nominal truth only: all 16 rows carry `cli_flags={}`, `quirks={}`, `fc_parser=NULL`, `created_via=migration`. Effective launch truth lives in scripts+specs (+containers). Three states must be distinguished from now on: **Declared** (DB claims) / **Effective** (what script+spec+container execute) / **Observed** (what a real start provably activated). W5's mandate is NOT "fill empty fields" but: reconstruct from scripts/specs → decide which values were actually effective → define canonical fields → derive artifacts from them → classify non-reproducible historical profiles.

**BV-2 — The Assessment Center is an architecturally decoupled test silo.** It assesses its own hardcoded configuration world (own DEVICES map, hardcoded IP/ports/client-ID/parser), not referenced Registry profiles; 2/16 registered models ever assessed; one assessed model unregistered. **W7 consequence: boundary inversion first** — the runner must consume an identified assessment-profile snapshot and record it in the run manifest; it must not own competing device/profile truth. (This is the primary W4 delta point. Also: keeping the hardcoded `hermes` parser would silently break Qwen3/Nemotron native parsers in the campaign.)

**BV-3 — Selection axis deliberately changed (operator ratification, W0-B):** *Platform optimization is the campaign's primary decision axis. Role fit is measured as characterization and later routing input, not as the primary campaign partition.* W8–W10 outputs are per-platform combination tables (primary/alternative/strengths/limits/role hypothesis), not a role×model matrix. This question is settled; do not reopen in W4.

**Operator directive (2026-07-19, binding for W5/W11):** The rebuilt assessment produces the correct start parameters per LLM; these are maintained in **one central Gepetto LLM database** — simultaneously the central truth and the detail source for automatic profile generation (W6), prepared for consumption by later sequences. New DB entries exist centrally in exactly one place.

## 1. Program status

| Item | State |
|---|---|
| Framework | Triangle-approved + activated 2026-07-19; BL-052 sole Strategic Sequence, all other BLs postponed |
| W0-A / W0-B | DONE / RATIFIED → **G0 CLOSED** |
| W1 / W2 | Research consolidated; Shortlist v0 + primary paths drafted |
| **G1** | **CLOSED 2026-07-19** — all six decision items resolved (§8) |
| W3 Methodology | Research consolidated → `BL-052_W3_Assessment_Methodology_Report.md` |
| **W4 / G2 (measurement semantics)** | **assessment-contract@v1 FROZEN 2026-07-19** → persisted `Gepetto/Epoptis/assessment/MEASUREMENT_LOGIC.md` (Triangle: 2× ChatGPT rounds + Gemini, all corrections applied). Integration side: `BL-052A Integration Requirements` (chat artifact) → operator special requirements → BL-052A concept |
| Downloads in flight | ocicek + ThinkingCap Qwen3.6-27B-NVFP4 (both platforms); optional nvidia/Qwen3.5-122B-A10B-NVFP4 (repo existence verified; Gemini recommends pulling). **Process note:** non-destructive artifact acquisition may begin before G1; it implies no shortlist approval. |
| Next | Pre-probe prerequisites (§6.0) → PRP probes → W3 brief → W4/W5 |

## 2. Live inventory (frozen 2026-07-19; full detail in companion W0A report)

### 2.1 Platforms
**Spark (spark-509a):** GB10/SM121/aarch64, 20 cores **[measured]**; 128 GB UMA, 121 Gi visible **[measured]**, ~118 GB usable ceiling with ≥10 G OS headroom **[derived]**. Ubuntu 24.04, kernel 6.17.0-1026, driver 580.159.03, CUDA 13.0, Docker 29.2.1 **[measured]**. Disk 3.7 T / 1.7 T used **[measured]**. Agent active v1.0.2 bundle 2026.07.14.1; zero inference running; Ollama daemon down (on-demand) **[measured]**.
**ProArt P16:** RTX 5090/SM_120, 24463 MiB VRAM **[measured]**; ~23 GB usable (1.4 GB display reserve) **[derived]**; WSL2 Ubuntu-24.04 kernel 6.18.33.2, `.wslconfig memory=32GB` of 64 GB **[measured]**; driver 610.62/610.43.02, CUDA 13.3, Docker 29.4.0 in-distro, GPU passthrough verified **[measured]**; cold at capture **[measured]**.

### 2.2 Runtime containers **[measured]**
Spark: vLLM 26.03.post1/26.05/**26.06** · TRT rc2/rc11/rc19/rc20/**rc21** · SGLang 26.05/**26.06** · `gemma4-cu130` custom (known-good) · nightly (+4 never-started containers) · infra images. ProArt: vLLM 26.05.post1/**26.06** · TRT **rc19/rc21** · SGLang 26.05/**26.06** · cuda-base. Ollama 0.20.7 both; Spark 6 engines/147 G (doc-exact match, OLLAMA_HOST override intact); ProArt 7 engines/38.9 G (all ≈2026-02, 5 undocumented).

### 2.3 Model estate
Spark hub `~/trtllm/hf-cache/hub`: **33 models / 1.1 TB [measured]** — incl. new-gen Qwen3.6-27B/35B-A3B, Qwen3-Next-80B-A3B, Nemotron-3-Super-120B, gemma-4 family, GPT-OSS-120B/20B, DeepSeek-R1-Distill-32B, Scout, Mistral-Small-3.2, Phi-4-r+, Qwen3-32B/14B/8B, Llama-3.3-70B (full list + snapshot revisions: companion W0A). **4 FP4≡NVFP4 duplicate pairs, identical snapshot revs, ~130 GB redundant [measured]** (Llama-3.3-70B, Scout, Phi-4-r+, Qwen3-32B). Undocumented caches: root-owned `~/.cache/huggingface` 30 G/2 models; `/mnt/models/hub` 7.6 G **[measured]**. TRT engines: none built **[measured]**.
ProArt `D:\LLM\huggingface\hub`: **6 models / 77.6 GB [measured]** incl. unsloth Qwen3.6-27B at 24.6 G artifact — ProArt fit doubtful **[assumption → PRP]**; `D:\LLM\tensorrt` empty **[measured]**.

### 2.4 Profiles, Registry, deployment channel — three-state view (BV-1)
**Declared [measured]:** Registry 16 rows (10 vLLM @ image 26.03.post1, 6 TRT @ rc11×5/rc2×1), all device=spark, all OFF, enrichment fields empty. Specs↔rows 16/16 exact ID match.
**Effective [measured]:** SoT `Gepetto/EC/device_agents/targets/dgx_spark/`: **16 model-start scripts (10 vLLM + 6 TRT) ↔ 16 rows, plus 2 infrastructure stop scripts (`vllm_stop.sh`, `trt_stop.sh`) — the 18-vs-16 delta is fully explained, no orphans.** Repo↔device sha256 34/34 identical — bundle channel byte-faithful. Effective start parameters live in these scripts/specs, not the DB.
**Observed:** none current — nothing runs; the **6 TRT rows have never had an observed runtime state on this stack (no engine ever built; engines compile on first launch, build time must be budgeted)** → classify as *declared, historically exercised on older rc's per April fact sheet, currently unobserved*.
ProArt: zero profiles, no `targets/proart/`, no agent **[measured]** — historical operation manual docker-run.

### 2.5 Assessment Center (Epoptis) **[measured]**
14 assessments (INFRA×4, CHAT×2, FC×3, PERF×3, RES×2), runner 677 LOC, catalog-v0; 166 result JSONL (04-15…07-08); 12 summaries (7 ProArt + 5 Spark). Coverage 2/16; Gemma-4-31B assessed-but-unregistered. Hardcodes: Spark-IP `config.py:32`, `ACCESS_CLIENT_ID` `:98`, ports/access-URL, `fc_parser="hermes"`, stale "vLLM 0.15.1" comment L64. Reads own DEVICES map, not Registry. → BV-2.

### 2.6 Documentation drift verdicts **[measured]** (doc fixes = W0 close-out)
master.md §4 stale outlier on all Spark container claims (contradicted by Registry + Spark fact sheet, which agree). SGLang tag disagrees across all three doc sources. Registry FACT_SHEET stale (49→55 cols, 22→16 rows). `FACT_SHEET_SparkAgent.md` gone, refs dangle. Stale `D:\Lab\Spark`/`gepetto-spark` refs: master.md fixed 2026-07-19; remaining list in companion W0A (T6).

### 2.7 Anomalies — now PRE-PROBE prerequisites (see §6.0)
(1) Unknown uvicorn `127.0.0.1:11000` on Spark. (2) Effective model-cache resolution per runtime unverified (3+ cache locations, partly root-owned — which container/user resolves which model name to which cache+revision?). (3) Minor leftovers (tmp-torch 3.8 G, gepetto-bench, Jan-bench dirs, 4 never-started containers).

## 3. Ratified scope (G0) + operator rulings
Program axis = hardware platform (BV-3). Far-goal roles = W4 background lens only. Reproducibility = program requirement (automation later; purpose of W6/I7/I8). Vision out of scope. **Deletion ruling:** nothing deleted until new models are integrated in Gepetto; then retire old profiles/models (W9 recommends, W11 executes post-integration). Gemini's pre-campaign cleanup recommendation (delete byte-identical FP4 dups, ~130 G) noted as an **operator-exemptable special case** (identical snapshot revs = pure redundancy); default remains no-deletion. **Central-DB directive:** see §0.

## 4. W1 — Model landscape (consolidated; detail + sources: companion W1 report)
**Consensus:** Qwen3.6-27B-NVFP4 core on both platforms · Nemotron-3-Super-120B Spark heavy anchor · Mistral-Small-3.2 ProArt tool-caller · Llama-3.3-70B + GPT-OSS superseded (W9 confirms) · GLM-5.2/Kimi/DeepSeek-V4 out of envelope · ProArt ≤23 GB knife-edge.
**Conflicts [research → campaign resolves]:** W1-C1 27B KV@ctx (1 vs 8–10 GB@32k) · W1-C2 Nemotron Spark ceiling ("1M safe" vs measured UMA saturation >65k) → >32k untested · W1-C3 35B-A3B FC-bug allegation → L1 FC gate · W1-C4 old Qwen3 status → W9 (only live registered workers!) · W1-C5 Nano-30B → P2/W9 · W1-C6 unsloth-27B ProArt unfit → ocicek/ThinkingCap downloads.
**Shortlist v0 (G1 draft):** Spark P0: Qwen3.6-27B (vLLM) · Nemotron-Super (vLLM ≤32k) · Qwen3-Next-80B (SGLang); P1: Gemma-4-31B (custom container) · 35B-A3B (+FC gate) · Scout (+license check); P2: Qwen3.5-122B · Nano-30B · Phi-4-r+. ProArt P0: Qwen3.6-27B (20.6-G builds) · Mistral-Small-3.2; P1: Phi-4-r+ · Qwen3-14B; P2: Gemma-4 small. Rejected: DeepSeek-V4 acquisition; pre-test deletions.

## 5. W2 — Runtime capabilities (consolidated; detail + sources: companion W2 report)
**Consensus rules:** V1-runner pin for all hybrids (V2 crash #38041 unfixed in 26.06) · SGLang 26.06 primary for Qwen3-Next · UMA discipline util ≤0.85 hard / 0.70–0.80 big models / Nemotron `--max-num-seqs 4` / capped max-model-len · `VLLM_NVFP4_VRAM` build-specific · SGLang cannot use Nemotron MTP · Pins: vLLM 26.06 (gpt-oss-120B → 26.05 per NGC OOM note), SGLang 26.06, TRT rc21, Ollama 0.20.7 · vLLM 26.06 parser set incl. qwen3/qwen3_coder, nemotron_v3, gemma4 (legacy hermes pin → upgrade) · Startup budgets: Nemotron 20+ min, TRT SM121 engine builds long · Observability: vLLM/SGLang Prometheus (manifest-ready).
**Conflicts [research → probes]:** **R2-C1** NVFP4 backend on SM121/120: auto-FlashInfer-path possibly broken (missing tcgen05, NaN risk) — Marlin fix vs. flashinfer_b12x opt-in → PRP-1 decides, **campaign start for NVFP4 models is hard-gated on PRP-1** (Gemini). · **R2-C2** TRT rc21 native `--tool_parser` claim → PRP-2 (high priority: would make TRT FC-assessable + strong vLLM fallback). · **R2-C3** Gemma-4 stock container + alleged >4k prefill hang → PRP-3; custom container stays known-good. · **R2-C4** WSL2 memory: **fixed 16-GiB VRAM penalty not observed in existing ProArt runs (April: 22,972/24,463 MiB); hybrid-model host/VRAM allocation under WSL2 + Windows-mount paging effects remain unverified** → PRP-4. Envelope unchanged pending probe.
**Primary paths:** table in companion W2 report §3 (campaign starting points incl. parsers/flags per model/platform).

## 6. Pre-Contract Runtime Probes (PRP) — renamed per review
**Status fence:** hypothesis-driven technical spikes, NOT part of the versioned Assessment Contract, NOT comparable with campaign results, NOT portfolio evidence; input for W4/W5 only; each probe still records a full probe manifest + raw data (I8).
**§6.0 Prerequisites (before PRP-1):** (a) ~~identify port-11000 uvicorn~~ **RESOLVED 2026-07-19: NVIDIA DGX Dashboard Service** (`/opt/nvidia/dgx-dashboard-service/dashboard-service -port 11000`, own system user, systemd-managed, localhost-only, negligible load — factory service, stays running, no measurement risk); (b) determine the effective cache path + model-revision resolution per runtime/container (mount → HF_HOME → snapshot), so manifests cannot claim model A while the container loads another local revision.
**PRP-1** backend A/B marlin vs flashinfer_b12x (Spark, one hybrid NVFP4; correctness/NaN + tok/s + RSS) — **campaign gate for NVFP4 models**. **PRP-2** TRT rc21 FC (`tool_calls` populated?) — high priority. **PRP-3** Gemma-4 stock container + 8k prefill. **PRP-4** hybrid-Mamba allocation on ProArt/WSL2. **PRP-5** per-model parser sanity (log ACTIVE parser/backend, not requested). **PRP-6** startup time per profile (timeout budgets).

## 7. Standing risk/ops notes
UMA freeze = worst failure mode → conservative pre-alloc is a hard profile rule. Silent backend fallback → manifests log active backend. MTP memory-additive. FP8 KV: calibrated scales preferred. `PYTORCH_CUDA_ALLOC_CONF=expandable_segments` breaks Blackwell-WSL2. TRT engine-build cost budgeted. Llama-4 license (EU clause) check pre-campaign. Disk hygiene relevant to UMA stability (Gemini) — weighed against deletion ruling (§3).

## 8. G1 decision package (operator)
1. Approve Shortlist v0 (§4) — with hard PRP-1 dependency for NVFP4 campaign start.
2. Confirm primary paths + PRP list + §6.0 prerequisites.
3. ~~Llama-4-Scout license check~~ **RESOLVED 2026-07-19:** operator domiciled + operating outside the EU → Llama-4 EU-restriction clause not applicable by its terms; Scout stays P1 (note recorded, no further action).
4. ~~Qwen3.5-122B-A10B download~~ **RESOLVED:** downloaded (operator, 2026-07-19) → P2 candidate, joins L0/L1 round.
5. ~~FP4-duplicate exemption~~ **RESOLVED 2026-07-19 (operator):** no immediate deletions. Three double-bound pairs (Llama-3.3-70B, Phi-4-r+, Qwen3-32B: FP4 name → TRT profile, NVFP4 name → vLLM profile, identical revisions) → repoint-then-delete in the legacy slice. Scout: nvidia-NVFP4 (rev be≠) is a DIFFERENT artifact from RedHatAI-NVFP4 (ModelOpt vs. LLM-Compressor pipeline) → **I4 publisher-A/B in the campaign** (winner stays, loser retires via W9/W11); nvidia-FP4 name stays bound to the TRT rc2 profile until legacy slice. Naming background: NVIDIA FP4→NVFP4 rebrand (BL-047 residue) — confirm via quant_config compare in legacy slice (10-sec check).
6. ~~Port-11000 resolution~~ **RESOLVED 2026-07-19:** NVIDIA DGX Dashboard Service (factory, localhost-only, stays running) — see §6.0.

## 9. Next steps
§6.0 prerequisites → PRP probes → W3 brief (methodology) → W4 (Assessment Delta + Contract; BV-2 boundary inversion = primary delta) + W5 (three-state reconstruction → canonical central LLM DB per operator directive) → W6/W7 → campaign.

## Appendix A — Evidence anchors (decision-relevant claims)
vLLM V2 hybrid crash: vllm#38041 (+#37471, #41560) · NGC release notes: vLLM rel-26-03/26-05/26-06 (UMA aggressive-allocation known issue; gpt-oss-120B OOM on 26.06; Nemotron `--max-num-seqs 4`), SGLang rel-26-05/26-06 (NVFP4 on Blackwell/Spark; "MTP not supported for Nemotron-3-Super") · SM121 backend: NVIDIA forum "Marlin Fix: NVFP4 Actually Works on SM121", "SM121 (GB10) native NVFP4 compute", vllm recipes Nemotron-3-Super (flashinfer_b12x opt-in) · TRT FC: trtllm-serve docs (`--tool_parser`), TRT-LLM issues #7163/#9784/#6154 (historical brittleness) · Gemma-4: vllm#38868 (arch recognition), vllm#39914 (prefill hang) · WSL2: vllm#41619 (RTX PRO 6000 16-GiB case) vs. own April ProArt measurements (fact sheet §6) · Qwen3.6-27B builds: HF model cards ocicek / sakamakismile(ThinkingCap) / selimaktas (`VLLM_NVFP4_VRAM`) · Nemotron Spark memory: NVIDIA forum NVFP4-LoRA thread (93–99 GB @24–65k) · Full source lists: companion W1/W2 reports + operator-held raw research responses.
