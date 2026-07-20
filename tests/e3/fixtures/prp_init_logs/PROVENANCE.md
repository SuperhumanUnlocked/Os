# fixtures/PROVENANCE.md — AP-2b-B2v2 (BL-052A-S1)

Generated 2026-07-20 on spark-509a from the operator window captures. Read-only derivation.

## Redaction policy applied

- Scanned all source logs for: `hf_[A-Za-z0-9]{20,}`, `Bearer `, `api[_-]?key`, hostname `spark-509a`, host paths under `/home/gepetto`.
- **Result: zero redactions were necessary.** The only pattern hit was the literal string `api_key=None`
  in the SGLang `ServerArgs` dump, which carries no secret; per the never-rewrite-kept-lines rule it was left verbatim.
- No hostnames and no host paths appear in any runtime log: containers run with the HF cache bind-mounted at
  `/root/.cache/huggingface`, so every path the runtimes log is already the canonical in-container path.
- Loopback `127.0.0.1` retained as permitted.

## Extraction method

Each fixture is a **non-contiguous** extract: every kept line is a complete, self-contained log record copied
verbatim with no modification. Section headers (`## [name]`) are added around them. Original line numbers are
listed below so any line can be traced back to its source.

### vllm-26.06-marlin.log
- source: `runtime-init-vllm-20260720T072822-b1.log`  sha256 `71f5c768c54707ebd14ff0fb6df0252c7a1827344a301ec1d89be4ab019eb656`
- fixture sha256: `f3515bc5a6f853869fb5a0b93643f994c37a0eb9d9589c29fd31e83e45264f25`
- sections (source line numbers):
  - `[version-banner]` 3 line(s), lines 6–23: [6, 7, 23]
  - `[model-resolution]` 2 line(s), lines 27–28: [27, 28]
  - `[quant-detect]` 1 line(s), lines 34–34: [34]
  - `[backend-selection]` 3 line(s), lines 43–46: [43, 45, 46]
  - `[fp4-compat-warning]` 1 line(s), lines 75–75: [75]
  - `[kv-scale-warning]` 2 line(s), lines 77–78: [77, 78]
  - `[sampling-override]` 1 line(s), lines 164–164: [164]
  - `[readiness]` 3 line(s), lines 167–198: [167, 176, 198]

### vllm-26.06-b12x.log
- source: `runtime-init-vllm-20260720T073824-b2.log`  sha256 `ccc493a746a8c359c5278318a3c15f18d57f26caf04f93d7eae7773b56fa71e1`
- fixture sha256: `efc151eb3e0926d1ac46957dadedacbba3eeb79cc2be54c6aafb63937407e49e`
- sections (source line numbers):
  - `[version-banner]` 3 line(s), lines 6–23: [6, 7, 23]
  - `[model-resolution]` 2 line(s), lines 27–28: [27, 28]
  - `[backend-selection]` 3 line(s), lines 45–75: [45, 46, 75]
  - `[readiness]` 2 line(s), lines 198–229: [198, 229]

### sglang-26.06.log
- source: `runtime-init-sglang-20260720T075027-b3.log`  sha256 `f6eb05ab99d945fce7a0f21dd0b2fc812f0bbbbeb9c04769e4e867b31cdcdf17`
- fixture sha256: `17626d270f2162516c18528b080a9342e8cdce5bc6e206f25b7ebeb40b75a5a2`
- sections (source line numbers):
  - `[version-banner]` 4 line(s), lines 3–37: [3, 7, 29, 37]
  - `[quant-loader]` 3 line(s), lines 39–42: [39, 40, 42]
  - `[model-resolution]` 1 line(s), lines 45–45: [45]
  - `[load-complete]` 1 line(s), lines 60–60: [60]
  - `[backend-selection]` 2 line(s), lines 28–66: [28, 66]
  - `[sampling-defaults]` 1 line(s), lines 112–112: [112]
  - `[readiness]` 2 line(s), lines 114–119: [114, 119]

### trtllm-rc21.log
- source: `runtime-init-trtllm-20260720T075945-b4.log`  sha256 `7821562cd49c19ebff6fab1a31979aa2f8375c02b2c5764f09d809f7fc32f4a6`
- fixture sha256: `420fa301d1ae7cc0a667f6c1423fa240fb79d245f3769280499a10556a83cc63`
- sections (source line numbers):
  - `[version-banner]` 2 line(s), lines 36–57: [36, 57]
  - `[model-defaults]` 1 line(s), lines 66–66: [66]
  - `[quant-divergence]` 4 line(s), lines 45–71: [45, 64, 69, 71]
  - `[seq-len-inference]` 1 line(s), lines 351–351: [351]
  - `[kv-cache-failure]` 7 line(s), lines 357–432: [357, 358, 391, 393, 428, 430, 432]
  - `[hybrid-notice]` 1 line(s), lines 356–356: [356]


### trtllm-rc21-served.log  (added by AP-2b-B2v2 follow-up)
- source: `runtime-init-trtllm-20260720T090947-b4f.log`  sha256 `2b19f16018baaec21d33015c7d687a7d0fdd535e059c0b68c97e5a298d14e3ee`
- fixture sha256: `cca1ca0e09f6b7ec0f52404b8091007cd5ce88dce969e9f1a5f9d0d33f53459a`
- the only rc21 run that reached readiness; parser-registration + kv-cache-sizing sections are the
  contrast set against the failed 80B fixture.
- sections (source line numbers):
  - `[version-banner]` lines [6, 36, 57]
  - `[model-resolution]` lines [76, 77, 78, 79, 80, 81]
  - `[quant-selection]` lines [44, 64, 68, 70, 73, 320]
  - `[seq-len-inference]` lines [304, 315, 332, 334, 335, 336]
  - `[kv-cache-sizing]` lines [309]
  - `[parser-registration]` lines []
  - `[warmup]` lines [332, 334, 335, 336, 337, 338]
  - `[readiness]` lines [447, 449]
