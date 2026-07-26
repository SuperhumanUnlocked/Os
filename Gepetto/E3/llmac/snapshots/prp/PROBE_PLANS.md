# PRP Probe Plans — W1 verdicts + historical W2 queue

**STATUS: HISTORICAL S1 RECORD — CLOSED.** Framework v1.3/I12 forbids every future PRP, startup-only run, parser-sanity start, and mechanism-validation start. Nothing in this file is an execution queue. Existing snapshots, verdicts, and captures are replay/fixture inputs for W5/W6/S2/S3 only.

**PROBE-2 v2 absorption:** its validated FC semantics move into the S3-A authorized L1 catalog/evaluator: structured `tool_calls`, correct `finish_reason`, tool name/arguments, no pseudo-call in text, negative no-tool case, mandatory `carried_by ∈ {content, reasoning}`, and no automatic FAIL for `content=null` when the structured call is correct. This file remains the historical provenance.

Plan content is transcribed from `workspace/BL-052A-S1_PRP_Launch_Procedures.md` v1.0 §6 and the
W1 verdict tables in `workspace/transfer/ap2b-analysis/findings.md`. Snapshots describe
configuration; **verdicts live here, never in a snapshot.**

## W1 matrix cells — final state

| Cell | Run | Active config | Probe | Verdict |
|---|---|---|---|---|
| P-1 A (marlin) | 072822-b1 | `'MARLIN' NvFp4 MoE backend` | 3/3, `carried_by=reasoning` | VALID |
| P-1 B (b12x) | 073824-b2 | `'FLASHINFER_B12X' NvFp4 MoE backend` | 3/3, `carried_by=reasoning` | VALID |
| P-1 A/B verdict | — | compat path (A) vs native path (B) confirmed in logs | medians 0.170 s vs 0.159 s | **INCONCLUSIVE — instrument cannot discriminate** |
| SGLang | 075027-b3 | `modelopt_fp4`, parsers unremapped | 3/3, `carried_by=reasoning` | VALID |
| TRT 80B attempt 1 | 075742-b4 | — | — | FAIL (port TIME_WAIT) |
| TRT 80B attempt 2 | 075945-b4 | uncapped 262144 | — | FAIL (kvCache) |
| TRT 80B attempt 3 | 083303-b4 | `max_seq_len=32768` | — | FAIL (kvCache, allocation unchanged) |
| TRT 80B attempt 4 | 085011-b4 | `max_seq_len=32768`, `fraction=0.85` | — | FAIL (kvCache, allocation unchanged) |
| **TRT 80B cell** | — | — | — | **CLOSED — device-capability (finding 20)** |
| TRT 32B b4f v1 | 085642-b4f | served, ready 231 s | PROBE-2 v1, `max_tokens=64` | INCONCLUSIVE — instrument defect (findings 22–23) |
| **TRT 32B b4f v2** | **090947-b4f** | **identical launch config (controlled)** | **PROBE-2 v2, `max_tokens=512`** | **FC FAIL (finding 26)** |

### The 80B device-capability cell (finding 20)

> **80B hybrid on a single GB10 is a device-capability limit, not a config bug.** Three attempts
> (uncapped / 32768 / 32768+0.85) all produced `{<window>: (0, 0), -2147483647: (2048, 0)}` — the
> mamba-state sentinel receives 2048 blocks, the attention window receives zero. The dense 32B on
> the same device produced `{40960: (2048, 0)}` and served. The failure is specific to the
> mamba-hybrid dual-window allocation under ~57 GiB residency. **80B/rc21 cell CLOSED as
> device-capability.**

`p2-qwen3next80b-trtllm-FAILED.json` describes attempt 4's configuration only. Two corrections
attach to that cell: finding 3-CORRECTED (the uncapped `max_seq_len` was a real contract gap but
**not** the cause — allocation was unchanged at 32768) and finding 21 (`fraction=0.85` was a
**reduction**, since rc21's default is 0.9 — it could not have helped).

## Historical W2 queue — CANCELLED, never execute (procedures §6)

### 0. Script-generation hardening — first, before any run

RESULT semantics (finding 15: RESULT files mean "script completed", not "run succeeded") ·
per-run manifest fix (finding 16: no shared mutable files such as `device-state.json`) ·
TIME_WAIT preflight · b4f param symmetry (finding 25) ·
`text_embedded_pseudo_call` scope-to-content (finding 29).

### 1. Finding-27 retest — PRE-REGISTERED HYPOTHESIS LADDER

Serial, **ONE variable per run, everything else held.**

**Preceded by an in-container verify task:** exact rc21 flag name/surface (CLI vs YAML) for H2/H3 —
research claims are I8-cited leads, **not verified syntax**. H2 and H3 are deliberately not authored
as descriptors until this returns.

| Step | Change | Descriptor |
|---|---|---|
| **H1** | `--tool_parser qwen3` | `h1-qwen332b-trtllm-toolparser-qwen3.json` (authored, PLANNED-W2) |
| **H2** | H1 + `force_nonempty_content` | not authored — flag name unverified |
| **H3** | H2 + dedicated tool chat template | not authored — flag name unverified |

H2 rationale: playbook-mandated with tools+thinking; the b4f symptom — intent in reasoning, empty
content — matches its documented absence (cf. TRT issue #14502).

Finding 27 (the hypothesis under test):
> **Probable cause: wrong parser for the subject.** `--tool_parser qwen3_coder` was chosen for
> cross-runtime comparability with B1–B3. Qwen3-32B (non-coder) does not emit the qwen3_coder
> format. rc21 offers a distinct `qwen3` value. Untested — the natural next experiment is a single
> re-run with `--tool_parser qwen3`, everything else held.

### 2. P-3 — Gemma stock + 8k

Minimal params, no parser flag; conditional `gemma4-cu130` control on failure; 8192 post-template
tokens, output 64, TTFT + peak. **Descriptor not authored** — see INDEX.md gap table (repo ambiguous).

### 3. P-5 — parser sanity, 6 subjects (serial)

Per-subject descriptors `P-5-{QWEN, NEMOTRON-SUPER, SCOUT, MISTRAL, PHI, GEMMA}`.

- **P-5-PHI** discovery sequence — leading hypothesis: no compatible parser exists; only
  `phi4_mini_json` is present.
- **P-5-NEMOTRON** tests the playbook pairing nano-v3 / nemotron-v3 + `qwen3_coder`. The
  installed-script "carry-over" suspicion (`vllm_nemotron_nano30b_start.sh` sets `qwen3_coder` for a
  Nemotron model) is **reclassified as probably playbook-conform, to confirm empirically.**
- Reasoning-routing check (`carried_by`) is **mandatory everywhere** — all three W1 VALID cells
  scored `carried_by=reasoning`, so a content-only validator would have mis-scored every one.

### 4. Optional — fraction-ceiling probe

No `ceiling_tested` value exists in any authored snapshot: every `kv_budget` block carries
`ceiling_tested: null`, because no run has probed a ceiling. This is the run that would populate it.

## Historical maintenance-window discipline (reference only; procedures §1, §2)

- **Serial only.** One subject at a time; registry instances confirmed **OFF** before the window opens.
- **WINDOW_OPEN flag** checked at preflight, alongside: 0 running containers, image_id + snapshot
  verified, device state captured.
- **Port preflight must check ALL socket states including TIME_WAIT** — TRT binds without
  `SO_REUSEADDR`; a ~60 s collision is window-proven (TRT 80B attempt 1 died on exactly this).
- Endpoint `127.0.0.1:8001`. Readiness: vLLM `/health`, SGLang + TRT `/health_generate`; poll 2 s
  for the first 60 s then 10 s; `ready_time` = first validated OK; `time_to_ready` excludes image pull.
- Shutdown stops but never removes the container (post-mortem access); cleanup only after evidence
  is complete; cache untouched.
- UMA: util/fraction **≤ 0.85 absolute** — MANUAL_PRP snapshots only; `W5_PROFILE` validates against
  its own `ceiling_tested`.

## TRT column known-issues register (W5 input)

I8-cited external research, 2026-07-20:

- Spec-decode Eagle3 silently drops `tool_calls` (#16377) → **matrix rule: NO speculative decoding in
  TRT toolcalling cells until fixed.**
- Control-tag leak into content on Qwen3 FC (#9784) — PROBE-2's pseudo-call check covers this.
- Reasoning-swap empty-content bug (#14502) — the H2 rationale above.
- Vendor playbook guidance (`kv_cache_free_gpu_memory_fraction` up to 0.95 for FC workloads) recorded
  as a provenance source, with the noted W5 tension against the UMA rule on shared-memory devices.
