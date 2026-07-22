# PRP Subject Snapshots — INDEX

`MANUAL_PRP` descriptors, `qualification_eligible=false`, S1-only. Hashes are computed by the
gate's own `subjects.startup_profile_hash` / `subjects.snapshot_subject_id` — never by hand.
`tests/e3/test_prp_snapshots.py` recomputes both on every run and fails on drift.

## Subjects

| File | subject_id | startup_profile_hash | launch_reference | Status |
|---|---|---|---|---|
| `p1a-qwen3next80b-vllm-marlin.json` | `9912405253c2f9ce` | `865ada0d88f2a162` | P-1A | EXECUTED-W1 |
| `p1b-qwen3next80b-vllm-b12x.json` | `23211533d4a3c1f1` | `81c03bd64211d911` | P-1B | EXECUTED-W1 |
| `p1-qwen3next80b-sglang.json` | `b1c979ae51c1d2a2` | `5b1bb9206cd6e35d` | B3 | EXECUTED-W1 |
| `p2-qwen332b-trtllm.json` | `c4785a869a103c07` | `05288e910d4413f3` | B4F | EXECUTED-W1 |
| `p2-qwen3next80b-trtllm-FAILED.json` | `685806def044837e` | `2d6a7a8456a8cab3` | B4 | EXECUTED-W1 |
| `h1-qwen332b-trtllm-toolparser-qwen3.json` | `480c9ee21ea394bc` | `9cd3c084ac3bd656` | H1 | PLANNED-W2 |
| `p3-gemma431b-vllm-stock.json` | `da751b376af5d03d` | `4437ab1acff4d25b` | P-3 | PLANNED-W2 |
| `p3b-gemma431b-vllm-ctxcap.json` | `b798f4b410427f04` | `54d857cfea70c6ef` | P-3b | PLANNED-W2 |
| `p3c-gemma-vendor.json` | `aa8919f6468ab24f` | `0d1cdb1cecbafa90` | P-3c | PLANNED-W2 |
| `p5-qwen-vllm.json` | `a2d79bb806b2cd42` | `f44a5c12befa9fd6` | P-5-QWEN | PLANNED-W2 |
| `p5-nemotron-super-vllm.json` | `f6d101a9e06d7324` | `7c36cd6679212b62` | P-5-NEMOTRON-SUPER | PLANNED-W2 |
| `p5-nemotron-vendor.json` | `dad013ba2b726422` | `ee3875f85ef85691` | P-5-NEMOTRON-VENDOR | PLANNED-W2 |
| `p5-scout-vllm.json` | `e09f1bda5c883d8b` | `bcebe1c46aafd445` | P-5-SCOUT | PLANNED-W2 |
| `p5-mistral-vllm.json` | `e69ac8c168081e5a` | `766f16da8ffe9364` | P-5-MISTRAL | PLANNED-W2 |
| `p5-phi-vllm.json` | `80bff0b839f09447` | `ef6975b349f95973` | P-5-PHI | PLANNED-W2 |
| `p5-gemma-vllm.json` | `fe14ce20ef87c36e` | `6a28864d8d9c6032` | P-5-GEMMA | PLANNED-W2 |

IDs are truncated to 16 chars for reading; the test asserts the full 64-char values.

Full hashes:

| File | subject_id | startup_profile_hash |
|---|---|---|
| `h1-qwen332b-trtllm-toolparser-qwen3.json` | `480c9ee21ea394bcf96b8a9a64f7447b7c5a899cf54cdcd673d3f6ea7f0ab851` | `9cd3c084ac3bd656e3491b63a706794fed6cde5552f42a51dd095f46c553dbe1` |
| `p1-qwen3next80b-sglang.json` | `b1c979ae51c1d2a286fcaa43924a9ce06c8f8c08e79da9ddd76f7ce49a1d2837` | `5b1bb9206cd6e35df1329cb8b1be07fe6562dd51e515198b303d0fd5cce34c4a` |
| `p1a-qwen3next80b-vllm-marlin.json` | `9912405253c2f9ce6b1ccc7b0e8eaac70d9d7fe8cf09c05f1628ae47fc61e174` | `865ada0d88f2a162b5cc63295eee371ea682a12dfd0a7e92fdb68618c6423943` |
| `p1b-qwen3next80b-vllm-b12x.json` | `23211533d4a3c1f1188058fc7844669f954ab5f3aa269afa0b66e5394ba5805e` | `81c03bd64211d911218bb464342f64bdddb614efb02e824dfca8e319e198b918` |
| `p2-qwen332b-trtllm.json` | `c4785a869a103c07099685797307720efd00e671cecd33d2666053daf15df3d5` | `05288e910d4413f342ed2d16f7810140d90f9fa3699d49e18843b1f032244267` |
| `p2-qwen3next80b-trtllm-FAILED.json` | `685806def044837ebae7010a0ea92e859368c12ba83b88d4a06dbdb6f022cd68` | `2d6a7a8456a8cab39cb3762571fb9f747359bc56c1674febb7779ada7475ac43` |
| `p3-gemma431b-vllm-stock.json` | `da751b376af5d03d6be58771cde35f3f55c4c62def57d4455876306d62786f85` | `4437ab1acff4d25b9ae494a0ddd6e817e2073ade76e18d8c045cf6757169270b` |
| `p3b-gemma431b-vllm-ctxcap.json` | `b798f4b410427f04d01c21f836398ebea7636298f89ff568ba81e8aca60af53e` | `54d857cfea70c6effe1374a2776f6189b4c40c02a0e33c982895028dfd02792b` |
| `p3c-gemma-vendor.json` | `aa8919f6468ab24fecccf96afc62a91eca9c8f3e3533d16e22af8e95435f9be9` | `0d1cdb1cecbafa90736946b72f2ad81183661986286955f5060b8f278baea0de` |
| `p5-qwen-vllm.json` | `a2d79bb806b2cd4224739037e3869e4f38c17d6ac6db4b2bd43264580fa8b1fa` | `f44a5c12befa9fd60139472936638ab2ac61ccb444d2d2721aedfdba8b55e090` |
| `p5-nemotron-super-vllm.json` | `f6d101a9e06d7324e17ca5f5e10fff766cd13d4de2220fc86d4ccdf5a59b89c5` | `7c36cd6679212b625c781bf7e0ce621afc2c4f8a19cf5383898ce66dcb7e080a` |
| `p5-nemotron-vendor.json` | `dad013ba2b7264228647ecc46442327dc20fdb3c15d099953d3523b14e5ca860` | `ee3875f85ef85691fbe94e23fba0f7f9cdfaff2b10a11b686b161e70a7d7f6a8` |
| `p5-scout-vllm.json` | `e09f1bda5c883d8be791fba6da873f7183c73da92289765dd8a1106cc8a01560` | `bcebe1c46aafd445a205e7316fbf200428f01de57132dbbce0f5ace7eb67bfc1` |
| `p5-mistral-vllm.json` | `e69ac8c168081e5a84338784910178d0dc559b48c6bc1a92edea3bcd49f72893` | `766f16da8ffe9364a54e207a6ca426e1beed94775e669c8c816afc69e1f92f2e` |
| `p5-phi-vllm.json` | `80bff0b839f09447285fdc89d7ea1469ded0c8671ca51cda89555a65fcd4a36e` | `ef6975b349f95973fa4197a674210f2171f34b3b97fb8bf5f51f39cc71f240d3` |
| `p5-gemma-vllm.json` | `fe14ce20ef87c36e346df8f41a9685584773bdf7aa063985f507d4b9d5eb6482` | `6a28864d8d9c6032c1d10ebe5088c905e1afdabfb98d8a5464327c9ca799a641` |

## Authoring rulings folded here (AP-9-PREP-2)

- **P-3 Gemma artifact (was an AP-7 gap):** resolved to `nvidia/Gemma-4-31B-IT-NVFP4`
  (`b5f38c021d…`, NVFP4). "Stock" reads as the stock *container* (vs the `gemma4-cu130` control
  in launch-procedures), not stock/BF16 weights; the NVFP4 artifact is the vLLM-bound member and
  matches every P-5 pick. **If "stock" meant google BF16 weights, flip repo+revision — one field.**
- **P-5-SCOUT:** two NVFP4 Scout repos exist (`nvidia/…` `9417590…` and `RedHatAI/…` `be2c265…`).
  Picked the nvidia one — it is the vLLM member of the nvidia FP4↔NVFP4 twin; RedHatAI has no FP4
  twin. Alternate flagged.
- **P-5-PHI:** `no_parser` minimal start (`expected_parser: none`), leading hypothesis stands —
  only `phi4_mini_json` exists and it is a mismatch; the discovery sequence stays in PROBE_PLANS.
- **P-3b context-cap escalation:** `p3b` is `p3` with exactly one variable moved —
  `context_cap` `model_default` → `32768` (serve flag `--max-model-len 32768`), which is the
  only field of the launch descriptor that differs, so the differing `startup_profile_hash`
  and `subject_id` are attributable to that one change and nothing else. Its
  `deliberately_unset` drops p3's `max_seq_len` entry: the cap IS requested here, so
  "not requested" would be a false provenance claim. `launch_reference` / `profile_reference`
  are labels, not variables, and were moved to `P-3b` / `profile:prp-p3b` so a distinct
  startup profile does not share p3's identifiers — **operator confirm** (neither is hashed;
  flipping either is a one-field edit).
- **P-3c custom-container routing test (Vendor-Validation-2):** the vendor `gemma4-cu130` image is
  the variable under test — does it route and *schedule* the Gemma-4 checkpoint where the standard
  image could not fit P-3's ~8k prompt. Same probe as P-3 (`PROBE-3-v1`) so the instrument is held.
  **The image is not the only thing that moved vs P-3.** P-3's own init log records its non-default
  args as exactly `{host: 127.0.0.1, port: 8001, model, gpu_memory_utilization: 0.8}`; P-3c also
  moves `gpu_memory_utilization` 0.80 → **0.90**, `max_num_seqs` engine-default → **1**, and `host`
  → `0.0.0.0`. `max_num_seqs` in particular acts on the schedulability axis, so **a P-3c success is
  not attributable to the image alone** — operator ruling requested on whether that is intended.
  (Two other apparent deltas are effect-neutral: `--quantization modelopt` restates the
  checkpoint-carried `modelopt_fp4` P-3 already resolved, and the explicit `262144` restates the
  value P-3's engine inferred.) `gpu_memory_utilization` 0.90 also breaches the `<=0.85` UMA rule —
  same open ruling as P-5-NEMOTRON-VENDOR. `HF_HUB_OFFLINE` is again absent from the WO's env list
  (procedures §1 mandates it); adding it yields `startup_profile_hash`
  `d2547c5bc5931e47a79393eddfee55294a70bb9cecd9f7969494e0e6dac7c03a` /
  `subject_id 424f3104e485b2adc699f510c79f9abf0ea288ae4d60e2fccc8fb4ca3efc6e15`.
  No out-of-vendor-spec label attaches: the card is a single serving line and the playbook runs the
  image bare, so the operator-chosen values have no vendor value to violate — recorded explicitly as
  `card_silent_parameters`.
- **P-5-NEMOTRON-SUPER:** `MIXED_PRECISION` quant is legitimate here (parser sanity, not the NVFP4
  gate); tool parser `qwen3_coder` marked AS-HYPOTHESIS (playbook pairing).
- **P-5-NEMOTRON-VENDOR (Vendor-Validation-2, plugin-class mechanism):** same checkpoint as
  P-5-NEMOTRON-SUPER, different launch mechanism — vendor `vllm/vllm-openai:cu130-nightly` image,
  reasoning-parser *plugin* registration, vendor flag set. **It does not supersede
  `p5-nemotron-super-vllm.json`**; that subject is the in-house `nvcr.io` recipe and stays as the
  contrast arm. Four points need an operator ruling before launch:
  1. **`gpu_memory_utilization` 0.90 breaches the `<=0.85` UMA rule** (procedures §1, and
     `KV_BUDGET_ABSOLUTE_MAX` in `subjects.py`). The WO authorizes the vendor value as a
     ceiling-first start; the rule is unamended. Recorded at 0.90 with the tension in its own note.
     Because vLLM has no KV-fraction flag, `kv_budget` is listed in `deliberately_unset` rather than
     mirrored — mirroring 0.90 would make the snapshot fail validation outright.
  2. **`HF_HUB_OFFLINE` is not in `environment_names`.** The WO's env list is the vendor recipe
     verbatim; procedures §1 mandates offline for all runtimes and every sibling descriptor carries
     it. Authored per the WO. Adding it yields `startup_profile_hash`
     `50785fa8571af04f855a960b2b4866f05200c443483c731b3d5ce9c1e2abc77a` /
     `subject_id 1c367b9833f33faa005e15bd0fd224e33f116e88114cc6bf26320ab79c72c0c8`.
  3. **`speculative_config` (MTP) is held out** of an otherwise verbatim vendor recipe, so the
     parser read is not confounded by the spec-decode tool_calls class. This is a deliberate
     departure from "vendor recipe as published" — see `deliberately_unset`.
  4. **`readiness_budget` is 1500 s**, the first real budget in this set (the other subjects carry
     the 120 s placeholder below). Derived from the WO's "Nemotron-class >= 25 min".

  Two authoring notes that need no ruling: `mounts` are recorded container-side
  (`/root/.cache/huggingface`, `/app/super_v3_reasoning_parser.py`) exactly as every sibling
  descriptor does, so resolving the host-side plugin path in the run WO **does not move the hash**;
  and `expected_parser` carries the *tool* parser only (`qwen3_coder`) because the field is
  single-valued — the `super_v3` reasoning parser and its plugin path live in
  `evidence_provenance.parameters`.

## Still not authored — open gaps

| Planned file | Blocker |
|---|---|
| H2 / H3 | Flag names unverified — the in-container verify task is the first item of the W2 ladder (procedures §6). Probe-plan rows, not descriptors. |

## Field-level caveat carried by every snapshot

**`readiness_budget = 120` is the weakest field in this set.** It is the only readiness budget on
disk (`readiness-behavior.md` §"Declared readiness budget": every installed spec carries
`metadata.health_timeout: 120`), but that is the device agent's allowance for *installed* profiles,
and **every W1 run exceeded it** — 521 s (B1), 672 s (B2), 401 s (B3), 231 s / 221 s (b4f). A 120 s
budget would have aborted all five. It is recorded because the field is mandatory and 120 is the
only sourced value; it is *not* a validated budget for these subjects, and it is not hashed into
`subject_id` or `startup_profile_hash`, so correcting it costs nothing downstream.
**Operator ruling requested.**
