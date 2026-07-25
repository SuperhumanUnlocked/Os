# fixtures/PROVENANCE.md — AP-2b-B2v2 (BL-052A-S1)

Re-cut 2026-07-20 from ONE shared section spec after full-log verification found that the
previous per-fixture specs missed 12 selection/registration records and left the A/B arms
asymmetric. Read-only derivation from the raw init logs on spark-509a.

> (upd. 2026-07-25) two digests re-recorded to LF-frozen bytes per line-ending pin commit
> (nemotron + gemma fixture sha256, previously recorded from CRLF-materialized bytes).

## Curation rule (now enforced)

**One shared section spec per fixture set — never per fixture.** The previous cut used a
different pattern list for the marlin arm than for the b12x arm, so the marlin fixture
contained `Using FlashInferCutlassNvFp4LinearKernel for NVFP4 GEMM` and the b12x fixture did
not. A consumer comparing the pair would have inferred a difference that the full logs show
does not exist. Asymmetric cuts of a comparison pair are a correctness defect, not a
cosmetic one.

## Shared section spec

| Section | Pattern (case-insensitive) |
|---|---|
| `version-banner` | `NVIDIA Release|vLLM Version|version 0\.22\.1|TensorRT LLM version|sglang 0\.|SGLang` |
| `model-resolution` | `HF_HUB_OFFLINE is True, replace model_id|Found local HF snapshot|revision='[0-9a-f]{40}'` |
| `quant-detect` | `Detected ModelOpt NVFP4 checkpoint|Detected nvfp4 checkpoint|Using ModelOptModelLoader|quant_algo=NVFP4` |
| `linear-kernel-selection` | `Using FlashInfer\w*Kernel|for NVFP4 GEMM|Nvfp4GemmConfig` |
| `moe-backend-selection` | `NvFp4 MoE backend out of potential|Using MoEPrepareAndFinalize|MoeConfig\(backend=|moe_runner_backend` |
| `attention-backend-selection` | `attention backend out of potential|Attention backend not specified|Using hybrid linear attention backend|ATTENTION RUNTIME FEATURES|attn_backend=` |
| `execution-backend` | `Using LLM with PyTorch backend|backend='pytorch'` |
| `ir-op-priority` | `Final IR op priority` |
| `autotune-status` | `Skipping FlashInfer autotune|enable_flashinfer_autotune|disable_flashinfer_autotune` |
| `model-defaults` | `Applied model defaults for` |
| `kv-cache-sizing` | `Primary/secondary blocks for window sizes|max_seq_len is not specified|max_gpu_total_bytes|kv_cache_dtype` |
| `compat-warnings` | `does not have native support for FP4|q scaling factor|KV cache scaling factor|Partial reuse is not supported|Skipping device transfer` |
| `sampling-defaults` | `sampling parameters have been overridden|default chat sampling params` |
| `parser-records` | `tool_call_parser|reasoning_parser|tool_parser` |
| `readiness` | `Available routes are|Application startup complete|Uvicorn running|server is fired up|Route: /health` |

Cap: 6 lines per section per fixture. Sections with no match are emitted
as `ABSENT`, which is itself reportable evidence (see `parser-records` on the TRT fixtures).

### Spec addendum — Docker-Hub nightly images (2026-07-22)

The 26.06 pack is NGC-only, so three patterns were written tighter than the record class they
name. The `cu130-nightly` cut widens exactly those three; the twelve others are unchanged, so
the nightly fixture is still cut from one spec rather than a per-fixture one.

| Section | 26.06 pattern fragment | Widened to | Why |
|---|---|---|---|
| `version-banner` | `version 0\.22\.1` | `version 0\.\d`, plus `Initializing a V1 LLM engine` | The version literal was pinned to one release, and the nightly prints no `vLLM Version` banner at all — the engine-init record is its only version statement. |
| `quant-detect` | `Detected ModelOpt NVFP4 checkpoint` | `Detected ModelOpt \S+ checkpoint`, `quant_algo=` | A mixed-precision checkpoint emits one detection per format; keeping only the NVFP4 one would hide the FP8 record. |
| `linear-kernel-selection` | `Using FlashInfer\w*Kernel` | `(Using\|Selected) \S*Kernel` | This build says `Selected …Kernel` for the FP8 method and `Using …Kernel` for NVFP4; matching only one verb drops a real selection record. |
| `attention-backend-selection` | `attention backend out of potential` | plus `Forcing \S+ backend` | Gemma-4's heterogeneous head dimensions make the runtime *force* a backend rather than select one from candidates; it is the same class of record. |

## Redaction policy

Scanned for `hf_[A-Za-z0-9]{20,}`, `Bearer <tok>`, hostname `spark-509a`, host paths under
`/home/gepetto`.
**Result: zero redactions necessary** — no tokens, hostnames or host paths occur in any kept line.
Containers log the in-container path `/root/.cache/huggingface`, so no host path is ever emitted.
The literal `api_key=None` in the SGLang `ServerArgs` dump carries no secret and is kept verbatim
per the never-rewrite-kept-lines rule. Loopback `127.0.0.1` retained as permitted.

The `cu130-nightly` cut added a non-loopback IPv4 scan to the same gate, run over every
candidate line *before* writing. It fired zero times on kept lines, but the source does carry
the device's LAN address in its `parallel_state` record (`distributed_init_method=tcp://…`) —
no section pattern selects that line, so the exclusion is incidental, not designed. Any future
widening of `attention-backend-selection` or a new `distributed` section must keep the scan.

## Note on line sizes

`parser-records`, `attention-backend-selection` and `moe-backend-selection` may capture the
runtime's full config dump (vLLM engine config ~4 KB, SGLang `ServerArgs` ~12 KB, TRT `LlmArgs`
~4.7 KB) because those dumps are the ONLY place parser values appear. They are kept whole.

## Fixtures

### vllm-26.06-marlin.log
- subject: vLLM 26.06, --moe-backend marlin (A arm)
- source: `runtime-init-vllm-20260720T072822-b1.log`  sha256 `71f5c768c54707ebd14ff0fb6df0252c7a1827344a301ec1d89be4ab019eb656`
- fixture sha256: `8c9717deb14aeed7a1350a5a7e37ccec462f1d97f7b908af0dea124fa83b25c2`
- sections (source line numbers):
  - `[version-banner]` [6, 7, 23]
  - `[model-resolution]` [28]
  - `[quant-detect]` [34]
  - `[linear-kernel-selection]` [43]
  - `[moe-backend-selection]` [45, 76]
  - `[attention-backend-selection]` [46]
  - `[execution-backend]` ABSENT
  - `[ir-op-priority]` [36, 160]
  - `[autotune-status]` [38, 95]
  - `[model-defaults]` ABSENT
  - `[kv-cache-sizing]` [38]
  - `[compat-warnings]` [75, 77, 78]
  - `[sampling-defaults]` [164]
  - `[parser-records]` [27, 38]
  - `[readiness]` [167, 176, 198]

### vllm-26.06-b12x.log
- subject: vLLM 26.06, --moe-backend flashinfer_b12x (B arm)
- source: `runtime-init-vllm-20260720T073824-b2.log`  sha256 `ccc493a746a8c359c5278318a3c15f18d57f26caf04f93d7eae7773b56fa71e1`
- fixture sha256: `483c60abbfb05f602a92f949ebd16928ffb99aa38d4bdde4ba31abcd672257cc`
- sections (source line numbers):
  - `[version-banner]` [6, 7, 23]
  - `[model-resolution]` [28]
  - `[quant-detect]` [34]
  - `[linear-kernel-selection]` [43]
  - `[moe-backend-selection]` [45, 75]
  - `[attention-backend-selection]` [46]
  - `[execution-backend]` ABSENT
  - `[ir-op-priority]` [36, 191]
  - `[autotune-status]` [38, 94]
  - `[model-defaults]` ABSENT
  - `[kv-cache-sizing]` [38]
  - `[compat-warnings]` [76, 77]
  - `[sampling-defaults]` [195]
  - `[parser-records]` [27, 38]
  - `[readiness]` [198, 207, 229]

### vllm-cu130-nightly-nemotron.log
- subject: vLLM `cu130-nightly` (Docker Hub), Nemotron-3-Super-120B plugin-class start (P-5-NEMOTRON-VENDOR)
- source: `runtime-init-vllm-20260722T080202-p5-nemotron-vendor.log`  sha256 `7da9cea9e94807ffaf4c1353a628c0d6cae5aa3753fa52e5a3d9cb6c8bfa6988`
- fixture sha256: `cbe98a63c20961d430343690bcbbe4dcd3376206febd3af7ea12203444a03695`
- cut with the spec addendum above; source line numbers are `str.splitlines()` indices, which
  split on the bare CR the progress-bar records carry — the same indexing the parser uses
- sections (source line numbers):
  - `[version-banner]` [3, 19]
  - `[model-resolution]` [8]
  - `[quant-detect]` [14, 15]
  - `[linear-kernel-selection]` [23, 24]
  - `[moe-backend-selection]` [25, 69]
  - `[attention-backend-selection]` [26]
  - `[execution-backend]` ABSENT
  - `[ir-op-priority]` [17, 140]
  - `[autotune-status]` [19]
  - `[model-defaults]` ABSENT
  - `[kv-cache-sizing]` [7, 19]
  - `[compat-warnings]` [67, 68, 70, 71]
  - `[sampling-defaults]` [143]
  - `[parser-records]` [7, 19]
  - `[readiness]` [146, 155, 177]

### vllm-gemma4-cu130-gemma.log
- subject: vLLM `gemma4-cu130` (Docker Hub), Gemma-4-31B dense start (P-3c)
- source: `runtime-init-vllm-20260722T125236-p3c.log`  sha256 `a51f5e3b595af5d1040ad6e1454aec5ffac9013fba2ac747ce624ad73bd5f635`
- fixture sha256: `9d5bede6057b090676f5626162b0b61588788d52f8b4ac47eceeca23e1b2327d`
- the marker fixture: carries NEITHER `vLLM Version` NOR `NvFp4 MoE backend`, which is why the
  runtime guard had to gain the engine-init marker. Its `[moe-backend-selection] ABSENT` is a
  dense-model fact, not a curation omission
- sections (source line numbers):
  - `[version-banner]` [3, 16]
  - `[model-resolution]` [8]
  - `[quant-detect]` [13]
  - `[linear-kernel-selection]` [29]
  - `[moe-backend-selection]` ABSENT
  - `[attention-backend-selection]` [12]
  - `[execution-backend]` ABSENT
  - `[ir-op-priority]` ABSENT
  - `[autotune-status]` ABSENT
  - `[model-defaults]` ABSENT
  - `[kv-cache-sizing]` [16]
  - `[compat-warnings]` [45, 46]
  - `[sampling-defaults]` [162]
  - `[parser-records]` [16]
  - `[readiness]` [166, 175, 196]

### vllm-26.06-gemma-ngc.log
- subject: vLLM 26.06 (NGC), Gemma-4-31B dense start (P-3) — the NGC arm of the Gemma A/B pair
- source: `runtime-init-vllm-20260721T075429-p3.log`  sha256 `cd1827baefc9179d4766c09bbe1b37b993f84b36161868ba21bf842660f8164f`
- run_event_id: `019f84f4-547d-7454-b3ef-be00694d76c5` (PRP evidence bundle, read-only)
- fixture sha256: `3ab9d57965435a6545265ae4eeed3df6b9da5ee43206d6b88aa9eb5becba196b`
- cut 2026-07-26 (W5 AP-1) with the SAME spec as `vllm-gemma4-cu130-gemma.log`, addendum
  included. The two arms hold model and revision constant
  (`b5f38c021d5e9ac761943255d7fc07c65adace8e`) and vary only the image, so a cut asymmetry
  here would fabricate a runtime difference — one spec, both arms, no exceptions
- three sections differ from the Docker-Hub arm and all three are the image's doing, not the
  cut's: `version-banner` gains the entrypoint banner and the `vLLM Version` line;
  `autotune-status` and `ir-op-priority` are present because this build's engine-init record
  carries a `kernel_config=KernelConfig(...)` block the Docker-Hub build omits entirely
- redaction scan per the policy above, plus the non-loopback IPv4 scan: zero hits on kept lines
- sections (source line numbers, `str.splitlines()` indices):
  - `[version-banner]` [6, 7, 23, 42]
  - `[model-resolution]` [28]
  - `[quant-detect]` [37]
  - `[linear-kernel-selection]` [51]
  - `[moe-backend-selection]` ABSENT
  - `[attention-backend-selection]` [36]
  - `[execution-backend]` ABSENT
  - `[ir-op-priority]` [39, 48, 184]
  - `[autotune-status]` [42, 87]
  - `[model-defaults]` ABSENT
  - `[kv-cache-sizing]` [42]
  - `[compat-warnings]` [69, 70]
  - `[sampling-defaults]` [186]
  - `[parser-records]` [42]
  - `[readiness]` [191, 200, 222]

### sglang-26.06.log
- subject: SGLang 26.06, --quantization modelopt_fp4
- source: `runtime-init-sglang-20260720T075027-b3.log`  sha256 `f6eb05ab99d945fce7a0f21dd0b2fc812f0bbbbeb9c04769e4e867b31cdcdf17`
- fixture sha256: `cdf5831b5bcdb58404dd165d3bd1f51c5a5ea405a172090006d590d9f40a897c`
- sections (source line numbers):
  - `[version-banner]` [3, 6, 7, 29, 37]
  - `[model-resolution]` [45]
  - `[quant-detect]` [39, 42, 60]
  - `[linear-kernel-selection]` ABSENT
  - `[moe-backend-selection]` [29]
  - `[attention-backend-selection]` [28, 29, 66]
  - `[execution-backend]` ABSENT
  - `[ir-op-priority]` ABSENT
  - `[autotune-status]` [29]
  - `[model-defaults]` ABSENT
  - `[kv-cache-sizing]` [29]
  - `[compat-warnings]` ABSENT
  - `[sampling-defaults]` [112]
  - `[parser-records]` [29]
  - `[readiness]` [113, 114, 119]

### trtllm-rc21.log
- subject: TRT-LLM rc21, 80B hybrid — FAILED at kvCache
- source: `runtime-init-trtllm-20260720T075945-b4.log`  sha256 `7821562cd49c19ebff6fab1a31979aa2f8375c02b2c5764f09d809f7fc32f4a6`
- fixture sha256: `0bc0fb233f49f41e56cd79bcd30bc10aed6da9f88c72c6679b376bf3971b330f`
- sections (source line numbers):
  - `[version-banner]` [6, 36, 57]
  - `[model-resolution]` ABSENT
  - `[quant-detect]` ABSENT
  - `[linear-kernel-selection]` ABSENT
  - `[moe-backend-selection]` ABSENT
  - `[attention-backend-selection]` [68]
  - `[execution-backend]` [39]
  - `[ir-op-priority]` ABSENT
  - `[autotune-status]` ABSENT
  - `[model-defaults]` [66]
  - `[kv-cache-sizing]` [73, 351, 357]
  - `[compat-warnings]` [127, 356]
  - `[sampling-defaults]` ABSENT
  - `[parser-records]` ABSENT
  - `[readiness]` ABSENT

### trtllm-rc21-served.log
- subject: TRT-LLM rc21, Qwen3-32B-FP4 — SERVED
- source: `runtime-init-trtllm-20260720T090947-b4f.log`  sha256 `2b19f16018baaec21d33015c7d687a7d0fdd535e059c0b68c97e5a298d14e3ee`
- fixture sha256: `5806ca83d55152b26a0557d93c0c6cc957d930d93042b6ee525b63f36932ed05`
- sections (source line numbers):
  - `[version-banner]` [6, 36, 57]
  - `[model-resolution]` [441]
  - `[quant-detect]` ABSENT
  - `[linear-kernel-selection]` [441]
  - `[moe-backend-selection]` [441]
  - `[attention-backend-selection]` [67, 441]
  - `[execution-backend]` [39, 441]
  - `[ir-op-priority]` ABSENT
  - `[autotune-status]` ABSENT
  - `[model-defaults]` ABSENT
  - `[kv-cache-sizing]` [72, 304, 309, 441]
  - `[compat-warnings]` [94]
  - `[sampling-defaults]` ABSENT
  - `[parser-records]` [441]
  - `[readiness]` [449]

