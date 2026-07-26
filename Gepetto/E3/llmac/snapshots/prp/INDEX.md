# PRP Subject Snapshots — Historical INDEX

**STATUS: S1 CLOSED — snapshot inventory, not run status or an execution queue.** The `PLANNED-W2` labels below are frozen historical descriptor states and are known to be stale for several executed runs. Use `uv run -m Gepetto.E3.llmac status` for evidence truth and `workspace/master.md` plus Framework v1.3 for program truth. Framework I12 forbids every new PRP/start-only execution; these descriptors are replay/fixture inputs only.

`MANUAL_PRP` descriptors, `qualification_eligible=false`, S1-only. Hashes are computed by the
gate's own `subjects.startup_profile_hash` / `subjects.snapshot_subject_id` — never by hand.
`tests/e3/test_prp_snapshots.py` recomputes both on every run and fails on drift.

## Subjects

| File | subject_id | startup_profile_hash | launch_reference | Status |
|---|---|---|---|---|
| `p1a-qwen3next80b-vllm-marlin.json` | `5c3bc0b64b99fb34` | `865ada0d88f2a162` | P-1A | EXECUTED-W1 |
| `p1b-qwen3next80b-vllm-b12x.json` | `1accb068e090ffc1` | `81c03bd64211d911` | P-1B | EXECUTED-W1 |
| `p1-qwen3next80b-sglang.json` | `662b722f56b96b59` | `5b1bb9206cd6e35d` | B3 | EXECUTED-W1 |
| `p2-qwen332b-trtllm.json` | `6f4f6c8ddd451811` | `05288e910d4413f3` | B4F | EXECUTED-W1 |
| `p2-qwen3next80b-trtllm-FAILED.json` | `aa063cde5941f8e0` | `2d6a7a8456a8cab3` | B4 | EXECUTED-W1 |
| `h1-qwen332b-trtllm-toolparser-qwen3.json` | `19646397bf2164e0` | `9cd3c084ac3bd656` | H1 | PLANNED-W2 |
| `p3-gemma431b-vllm-stock.json` | `3c485fdb73d85b44` | `4437ab1acff4d25b` | P-3 | PLANNED-W2 |
| `p3b-gemma431b-vllm-ctxcap.json` | `d6df560009641980` | `54d857cfea70c6ef` | P-3b | PLANNED-W2 |
| `p3c-gemma-vendor.json` | `a67045ed141bb03a` | `65a64781d0d81175` | P-3c | PLANNED-W2 |
| `p5-qwen-vllm.json` | `6833c5cb336f0854` | `f44a5c12befa9fd6` | P-5-QWEN | PLANNED-W2 |
| `p5-nemotron-super-vllm.json` | `209df06b0faf47a3` | `7c36cd6679212b62` | P-5-NEMOTRON-SUPER | PLANNED-W2 |
| `p5-nemotron-vendor.json` | `891489aef247174d` | `50785fa8571af04f` | P-5-NEMOTRON-VENDOR | PLANNED-W2 |
| `p5-scout-vllm.json` | `d5e1dd197980907a` | `bcebe1c46aafd445` | P-5-SCOUT | PLANNED-W2 |
| `p5-mistral-vllm.json` | `e0b9c9e2eed013c2` | `766f16da8ffe9364` | P-5-MISTRAL | PLANNED-W2 |
| `p5-phi-vllm.json` | `d2fbdf2000579037` | `ef6975b349f95973` | P-5-PHI | PLANNED-W2 |
| `p5-gemma-vllm.json` | `32788a8fa4e9078e` | `6a28864d8d9c6032` | P-5-GEMMA | PLANNED-W2 |

IDs are truncated to 16 chars for reading; the test asserts the full 64-char values.

Full hashes:

| File | subject_id | startup_profile_hash |
|---|---|---|
| `h1-qwen332b-trtllm-toolparser-qwen3.json` | `19646397bf2164e0e520e127e81ae3f0307b4c7ba2406c1b52f68e74fc0a3e84` | `9cd3c084ac3bd656e3491b63a706794fed6cde5552f42a51dd095f46c553dbe1` |
| `p1-qwen3next80b-sglang.json` | `662b722f56b96b5973947b7caa080b0f10cce85a2dcfcc7fc3c714a9aefb719f` | `5b1bb9206cd6e35df1329cb8b1be07fe6562dd51e515198b303d0fd5cce34c4a` |
| `p1a-qwen3next80b-vllm-marlin.json` | `5c3bc0b64b99fb349d02b977685a169619b640e74205e670c632285a57c87bf1` | `865ada0d88f2a162b5cc63295eee371ea682a12dfd0a7e92fdb68618c6423943` |
| `p1b-qwen3next80b-vllm-b12x.json` | `1accb068e090ffc19a3db525746b2c338d937607661791d4740d87f9257d8204` | `81c03bd64211d911218bb464342f64bdddb614efb02e824dfca8e319e198b918` |
| `p2-qwen332b-trtllm.json` | `6f4f6c8ddd45181139b9799da7dff7cc311ef4acf8547ec732c53ca991aa5d35` | `05288e910d4413f342ed2d16f7810140d90f9fa3699d49e18843b1f032244267` |
| `p2-qwen3next80b-trtllm-FAILED.json` | `aa063cde5941f8e06a7adc4823e8f35220755852f89c485e986fada99cebe3e6` | `2d6a7a8456a8cab39cb3762571fb9f747359bc56c1674febb7779ada7475ac43` |
| `p3-gemma431b-vllm-stock.json` | `3c485fdb73d85b4459de0fbbb2efcd11c52686c0b32cc8e53dd6524d66f6c35c` | `4437ab1acff4d25b9ae494a0ddd6e817e2073ade76e18d8c045cf6757169270b` |
| `p3b-gemma431b-vllm-ctxcap.json` | `d6df5600096419802d66aff4ad212fff9b2ddef0fe715bebbe1a4bf019f04360` | `54d857cfea70c6effe1374a2776f6189b4c40c02a0e33c982895028dfd02792b` |
| `p3c-gemma-vendor.json` | `a67045ed141bb03ae6d5254d15eb4336233050ce4a2ad93ac614f3cf4e5957c4` | `65a64781d0d811750c8ec692a2cd61c0e2da69dbde47eac60751e44b0b77692d` |
| `p5-qwen-vllm.json` | `6833c5cb336f08541e9f02a439b5b53f911387e27df85a5585c2d7bcefa1b633` | `f44a5c12befa9fd60139472936638ab2ac61ccb444d2d2721aedfdba8b55e090` |
| `p5-nemotron-super-vllm.json` | `209df06b0faf47a38cca67bf0db63ace81272360c7550342001365d2b8d416d6` | `7c36cd6679212b625c781bf7e0ce621afc2c4f8a19cf5383898ce66dcb7e080a` |
| `p5-nemotron-vendor.json` | `891489aef247174d76ba375ac787b0b039c46bda21b63e89c42e89eb08ac77b3` | `50785fa8571af04f855a960b2b4866f05200c443483c731b3d5ce9c1e2abc77a` |
| `p5-scout-vllm.json` | `d5e1dd197980907a8161b067d77796e97ba7c4814c31ac4d2e10e91ed7ec393a` | `bcebe1c46aafd445a205e7316fbf200428f01de57132dbbce0f5ace7eb67bfc1` |
| `p5-mistral-vllm.json` | `e0b9c9e2eed013c232518b6da70ca56ba8f3052aba01742a932e54ad76773464` | `766f16da8ffe9364a54e207a6ca426e1beed94775e669c8c816afc69e1f92f2e` |
| `p5-phi-vllm.json` | `d2fbdf200057903700043a0c53f1f7f096efbd40e652c0c98663afb54458cbc6` | `ef6975b349f95973fa4197a674210f2171f34b3b97fb8bf5f51f39cc71f240d3` |
| `p5-gemma-vllm.json` | `32788a8fa4e9078eddddb23ca921e805fac242058b1d4530cce44f9e115f1890` | `6a28864d8d9c6032c1d10ebe5088c905e1afdabfb98d8a5464327c9ca799a641` |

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
  **Re-authored to a controlled single-delta form** (the first cut moved four things): P-3's own
  init log records its non-default args as exactly
  `{host: 127.0.0.1, port: 8001, model, gpu_memory_utilization: 0.8}`, and P-3c now holds all of
  them — `gpu_memory_utilization` 0.80, `host` 127.0.0.1, `max_num_seqs` at the engine default
  (removed, not pinned). Only the container image differs, so a scheduling change is attributable
  to it alone; the claim is carried in `evidence_provenance.rationale`.
  Two requested flags remain that P-3 did not pass, both effect-neutral: `--quantization modelopt`
  restates the checkpoint-carried `modelopt_fp4` P-3 already resolved, and the explicit `262144`
  restates the value P-3's engine inferred. `kv_budget` sits at 0.80 — inside the blanket, so no
  `freeze_watch`. No out-of-vendor-spec label attaches: the card is a single serving line and the
  playbook runs the image bare, so the operator-chosen values have no vendor value to violate —
  recorded explicitly as `card_silent_parameters`.
- **P-5-NEMOTRON-SUPER:** `MIXED_PRECISION` quant is legitimate here (parser sanity, not the NVFP4
  gate); tool parser `qwen3_coder` marked AS-HYPOTHESIS (playbook pairing).
- **P-5-NEMOTRON-VENDOR (Vendor-Validation-2, plugin-class mechanism):** same checkpoint as
  P-5-NEMOTRON-SUPER, different launch mechanism — vendor `vllm/vllm-openai:cu130-nightly` image,
  reasoning-parser *plugin* registration, vendor flag set. **It does not supersede
  `p5-nemotron-super-vllm.json`**; that subject is the in-house `nvcr.io` recipe and stays as the
  contrast arm. State after re-authoring:
  1. **`kv_budget` is 0.90 on vendor-harvested authority**, `source: publisher_card`, with
     `freeze_watch: true` on the snapshot — the tiered cap admits it, the blanket 0.85 would not.
     `gpu_memory_utilization` carries the same number as a plain parameter.
  2. **`HF_HUB_OFFLINE` is in `environment_names`**, restoring the procedures §1 common frame that
     every sibling descriptor already followed.
  3. **Two labelled divergences** in `evidence_provenance.out_of_vendor_spec` (concept §3.39):
     `max_num_seqs` 4 → 1 (single-user, batch width 1 by construction), and `speculative_config`
     MTP → unset.
  4. **The MTP label follows the operator ruling that card and playbook are co-equal Spark sources**
     (2026-07-21). The playbook's Step 5 *is* a Spark run and sets
     `{"method":"mtp","num_speculative_tokens":3,"moe_backend":"triton"}`; the card's DGX-Spark block
     omits it. Under co-equality the omission is a divergence from one of two sources, not a
     source-selection question, so it is labelled rather than noted. `deliberately_unset` still lists
     the parameter but defers to the label as the authoritative record.
  5. **`readiness_budget` is 1500 s**, the first real budget in this set (the other subjects carry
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
disk (`workspace/BL-052A-S1_PRP_Launch_Procedures.md` §1; historical capture:
`Z_Archiv/workspace_bl052/workspace/transfer/ap2b-analysis/readiness-behavior.md`
§"Declared readiness budget"), but that is the device agent's allowance for *installed* profiles,
and **every W1 run exceeded it** — 521 s (B1), 672 s (B2), 401 s (B3), 231 s / 221 s (b4f). A 120 s
budget would have aborted all five. It is recorded because the field is mandatory and 120 is the
only sourced value; it is *not* a validated budget for these subjects, and it is not hashed into
`subject_id` or `startup_profile_hash`, so correcting it costs nothing downstream.
**Operator ruling requested.**
