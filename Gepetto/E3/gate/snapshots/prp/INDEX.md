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

## Not authored — open gaps

| Planned file | Blocker |
|---|---|
| `p3-gemma431b-vllm-stock.json` | **Model repo ambiguous.** `cache-resolution.md` §5 lists two cached Gemma-4-31B repos — `google/gemma-4-31B-it` (`439edf5652646a0d1bd8b46bfdc1d3645761a445`, BF16, 59G) and `nvidia/Gemma-4-31B-IT-NVFP4` (`b5f38c021d5e9ac761943255d7fc07c65adace8e`, 31G). Procedures §4 P-3 says only "Gemma stock+8k, minimal params, no parser flag" and does not name the repo or the quantization. Model repo + revision are hashed into `subject_id`; choosing between them would be a guess. |
| H2 / H3 | Flag names unverified — the in-container verify task is the first item of the W2 ladder (procedures §6). Probe-plan rows, not descriptors. |
| P-5 (6 subjects) | Parser picks confirm at W2 prep (procedures §6). Probe-plan rows, not descriptors. |

## Field-level caveat carried by every snapshot

**`readiness_budget = 120` is the weakest field in this set.** It is the only readiness budget on
disk (`readiness-behavior.md` §"Declared readiness budget": every installed spec carries
`metadata.health_timeout: 120`), but that is the device agent's allowance for *installed* profiles,
and **every W1 run exceeded it** — 521 s (B1), 672 s (B2), 401 s (B3), 231 s / 221 s (b4f). A 120 s
budget would have aborted all five. It is recorded because the field is mandatory and 120 is the
only sourced value; it is *not* a validated budget for these subjects, and it is not hashed into
`subject_id` or `startup_profile_hash`, so correcting it costs nothing downstream.
**Operator ruling requested.**
