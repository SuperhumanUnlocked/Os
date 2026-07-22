# Top-List Launch-Doc Harvest — device IST scan

Kind: read-only. No GPU, no inference, no `docker pull`, no git. Container scans ran as
`docker run --rm [-i] --entrypoint bash <IMG>` with **no `--gpus`**.
Device: spark-509a. Cache root `/home/gepetto/trtllm/hf-cache` (= `HF_HUB_CACHE`).

---

## INVENTORY (one-line)

**Images present** (of the WO's candidate set) — 12 of 13; **`vllm/vllm-openai:cu130-nightly` = ABSENT**
(`vllm/vllm-openai:nightly` IS present and was scanned in its place); **`lmsysorg/sglang:*-cu130` = ABSENT**
(device carries NGC `nvcr.io/nvidia/sglang` instead).
**Models: 10/10 resolved** (plus 2 bonus repos — a second Scout quant and the 3rd Qwen3.6 quant). **Zero ABSENT.**

### Images — repo:tag · IMAGE ID · digest

| # | repo:tag | IMAGE ID | digest | doc tree |
|---|---|---|---|---|
| 1 | `nvcr.io/nvidia/vllm:26.06-py3` | `59f44d868668` | `sha256:bebcf9576b1720214319ee5c7ee4f7661954cbbf59ed3fcd188cd79a67f1967e` | **FOUND** (full src) |
| 2 | `nvcr.io/nvidia/vllm:26.05-py3` | `c5c116c732f2` | `sha256:654e563e727be1968487d453de0733fb074cb59adf424c779d0f9e7cfcb2b6b6` | FOUND (311 doc files) |
| 3 | `nvcr.io/nvidia/vllm:26.03.post1-py3` | `48ffab92aa7a` | `sha256:fe21f1b1f3a53886515a191ba6309065a54b3e026fe8a43573e75e4ecdfd530d` | FOUND (284 doc files) |
| 4 | `vllm/vllm-openai:gemma4-cu130` | `db59febc6c47` | `sha256:0d152595cd940ea1e0890fa190a37b7a86e3f7f0f5048ac3e2e4c14529fea833` | **ABSENT_VERIFIED** |
| 5 | `vllm/vllm-openai:nightly` | `8b67bceab74c` | `sha256:3a3fdd09ae99be1652acc3fd9840f1546d5c5b273aeefc83b56b70c40b9064c7` | **ABSENT_VERIFIED** |
| — | `vllm/vllm-openai:cu130-nightly` | — | — | **ABSENT (image not on device)** |
| 6 | `nvcr.io/nvidia/tensorrt-llm/release:1.3.0rc21` | `1b647f34a489` | `sha256:13fec2fefd5e10cad82ecdc0fe6fa142080941e4b89ac6b5f3e74895d8db1342` | **ABSENT_VERIFIED** |
| 7 | `…/tensorrt-llm/release:1.3.0rc20` | `dc7c07f4e235` | `sha256:1532b38814b3faf2affdb5ef01ca91468685d314ffb7e8926a0567595355ed88` | ABSENT_VERIFIED |
| 8 | `…/tensorrt-llm/release:1.3.0rc19` | `5467f38a2b19` | `sha256:0082fd4f9934326e46bc77c7eb1e14404b168f2c8fd830d926a2da5a092bac28` | ABSENT_VERIFIED |
| 9 | `…/tensorrt-llm/release:1.3.0rc11` | `138b6f877459` | `sha256:d91c80ba8baf763782b1078267ed6b1e06363bebff4961094bf6e5679d371d04` | ABSENT_VERIFIED |
| 10 | `…/tensorrt-llm/release:1.3.0rc2` | `56485ba29576` | `sha256:3731b77fd29c4c15f1381a036c84d8a67bad9433913b6e7504038983b8b2a9cd` | ABSENT_VERIFIED |
| 11 | `nvcr.io/nvidia/sglang:26.06-py3` | `b052ffb673d8` | `sha256:f1e23b1c96d7e04d061c76b179f81aa32fcef367590a90f6079a0bf899dc4300` | **FOUND** (full src) |
| 12 | `nvcr.io/nvidia/sglang:26.05-py3` | `938abd0921ec` | `sha256:80cf6f3f99233cc6a4492541d074b9fc54506660e951a66780a3c4a6204d060f` | FOUND (173 doc files) |

Runtime versions in-image: vLLM `0.22.1+7b9cb5b7.dev` (26.06) / `0.20.1+7124b12a.dev` (26.05) /
`0.17.1+bd67d66a.nvinternal.26.03.post1.48207566` (26.03) / `0.19.1.dev6+g6d4a8e6d2` (gemma4-cu130) /
`dev` (nightly). SGLang `0.5.12.post1+3489ce04` (26.06) / `0.5.11+05fb6a52` (26.05).
TRT-LLM `1.3.0rc{21,20,19,11,2}` read from `tensorrt_llm/version.py`.

### Models — resolved repo id + refs/main commit

| # | resolved repo (device dir) | refs/main | size |
|---|---|---|---|
| 1 | `nvidia/Llama-4-Scout-17B-16E-Instruct-NVFP4` | `9417590c9bc99b359f3ac66d1346ecd54249888e` | 61G |
| 1b | `RedHatAI/Llama-4-Scout-17B-16E-Instruct-NVFP4` *(bonus)* | `be2c265beafff7c269c9f0e279272eb29ccdcf6a` | 65G |
| 2 | `nvidia/Qwen3.5-122B-A10B-NVFP4` | `98915d837c4e7c87ac8296d02e89de19b3207e6d` | 78G |
| 3a | `ocicek/Qwen3.6-27B-NVFP4` | `311613f3c18fe5dbc73a0fcaea7c721d258b1b4e` | 20G |
| 3b | `sakamakismile/ThinkingCap-Qwen3.6-27B-NVFP4` | `5290474776f3391033165719b64da05a60b6d586` | 20G |
| 3c | `unsloth/Qwen3.6-27B-NVFP4` | `890bdef7a42feba6d83b6e17a03315c694112f2a` | 25G |
| 4 | `nvidia/Qwen3.6-35B-A3B-NVFP4` | `6c7f09d4036e97393f82e9f9ecd1a5c35ca5ee92` | 22G |
| 5 | `nvidia/Qwen3-Next-80B-A3B-Instruct-NVFP4` | `8fb2682f136cf94d932a498f18cb1e428832a912` ✅ matches WO hint | 48G |
| 6 | `nvidia/NVIDIA-Nemotron-3-Super-120B-A12B-NVFP4` | `0d6fa3ecad422a12f475b6896dd68e6bb79460b5` | 75G |
| 7 | `nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B-BF16` | `cbd3fa9f933d55ef16a84236559f4ee2a0526848` | 59G |
| 8 | `nvidia/Gemma-4-31B-IT-NVFP4` | `b5f38c021d5e9ac761943255d7fc07c65adace8e` | 31G |
| 9 | `google/gemma-4-26B-A4B-it` | `7d4c97e54145f8ffd1a4dd1b4986a5015a517842` | 49G |
| 10 | `openai/gpt-oss-120b` | `b5c939de8f754692c1647ca79fbf85e8c1e70f8a` | 183G |

Every repo has exactly **one** snapshot; `refs/main` is unambiguous throughout.

---

## HEADLINE FINDINGS

**H1 — `vllm/vllm-openai:cu130-nightly` is the image NVIDIA's own Nemotron-3-Super card names for DGX Spark, and it is not on this device.** The Super README's "vLLM on DGX Spark" section pins `vllm/vllm-openai:cu130-nightly` in the `docker run` line (and text-names `vllm/vllm-openai:v0.18.1-cu130`). That resolves the WO's open question: the tag is *wanted* by publisher guidance, not merely speculative. Not pulled (fence).

**H2 — TRT-LLM images ship ZERO TRT-LLM launch documentation.** rc21 has 117 `.md` files, **all** vendored cutlass under `tensorrt_llm/include/trtllm_gen_kernels/fmha/cutlass/`. rc20/19/11 have 68 (same origin); rc2 has 0. `/workspace` is stale **PyTorch NGC boilerplate** ("Python 3.5 Conda environment", `docker-examples/Dockerfile.custompytorch`) — not TRT-LLM. No `/opt/tensorrt_llm`, no `examples/`, no recipes. The only on-device self-documentation for TRT is `trtllm-serve --help` (needs `--gpus all`). This corroborates the existing finding 31/24 line: TRT gives no doc-layer observability either.

**H3 — `nvidia/Llama-4-Scout-17B-16E-Instruct-NVFP4` has NO chat template at all.** No `chat_template.jinja`, and `tokenizer_config.json` has no `chat_template` key (keys: `added_tokens_decoder, bos_token, clean_up_tokenization_spaces, eos_token, extra_special_tokens, model_input_names, model_max_length, pad_token, processor_class, tokenizer_class`). No `*jinja*`/`*template*` file anywhere in the repo dir. **This is the exact model+commit `run-p5-scout.sh` launches** — `/v1/chat/completions` has no template to apply unless `--chat-template` is supplied. The sibling `RedHatAI/…-NVFP4` DOES ship one (7346 B, markers `tool_call, tools, function, tool_response`). Actionable before the P-5-SCOUT cell.

**H4 — the NGC vLLM images carry the complete vLLM source tree** at `/opt/vllm/vllm-src` (docs + examples + jinja templates). This is the single richest launch-doc source on the device: `docs/features/tool_calling.md` (570 lines), `reasoning_outputs.md` (462), `features/quantization/modelopt.md`, `models/supported_models.md`, plus `examples/tool_chat_template_*.jinja`. The Docker-Hub `vllm/vllm-openai:*` images do **not** (5 stray in-package READMEs only).

**H5 — parser names are verifiable from the shipped package, not just docs.** vLLM 26.06 moved tool parsers to `vllm/tool_parsers/` (no longer `entrypoints/openai/tool_parsers/`). Registry extracted below — it confirms every parser the P-3/P-5 wrappers use.

---

## PART A — container images

### A1 · `nvcr.io/nvidia/vllm:26.06-py3` — **FOUND**

Package: `vllm 0.22.1+7b9cb5b7.dev` @ `/usr/local/lib/python3.12/dist-packages/vllm`.
Roots searched: `/opt`, `/workspace`, `/root`, `/usr/share/doc`, pkg dir. 437 raw hits.
Source tree at **`/opt/vllm/vllm-src`** (docs/, examples/, benchmarks/, tests/).

**Registered tool-call parsers (VERBATIM, from `vllm/tool_parsers/__init__.py` `_TOOL_PARSERS_TO_REGISTER`):**
```
apertus cohere_command3 cohere_command4 deepseek_v3 deepseek_v31 deepseek_v32 deepseek_v4
ernie45 functiongemma gemma4 gigachat3 glm45 glm47 granite granite4 hermes hunyuan_a13b
hy_v3 internlm jamba kimi_k2 lfm2 llama3_json llama4_json llama4_pythonic longcat mimo
minimax minimax_m2 mistral olmo3 openai phi4_mini_json poolside_v1 pythonic qwen3_coder
qwen3_xml seed_oss step3 step3p5 xlam
```
Registration is lazy: `ToolParserManager.register_lazy_module(name, module_path, class_name)`.
e.g. `"gemma4": ("gemma4_tool_parser", "Gemma4ToolParser")`, `"qwen3_coder": ("qwen3coder_tool_parser", "Qwen3CoderToolParser")`.

**Registered reasoning parsers (VERBATIM, `vllm/reasoning/__init__.py`):**
```
cohere_command3 cohere_command4 deepseek_r1 deepseek_v3 deepseek_v4 ernie45 gemma4 glm45
granite holo2 hunyuan_a13b hy_v3 kimi_k2 mimo minimax_m2 minimax_m2_append_think mistral
nemotron_v3 olmo3 openai_gptoss poolside_v1 qwen3 seed_oss step3 step3p5
```
→ `nemotron_v3` **is** built in (file `nemotron_v3_reasoning_parser.py`). Confirms `run-p5-nemotron.sh`.
→ `gemma4` exists as **both** a tool parser and a reasoning parser. `run-p5-gemma.sh` uses only the tool one.

`docs/features/reasoning_outputs.md` — supported-models table (excerpt):

```
| Model Series | Parser Name | Structured Output Support | Tool Calling |
| [Gemma 4 series](…/google/gemma-4-26B-A4B-it) | `gemma4` | `json`, `regex` | ✅ |
| [Qwen3 series](…) | `qwen3` | `json`, `regex` | ✅ |
…
!!! note
  The reasoning feature for the Qwen3 series is enabled by default. To disable it, you must pass
  `enable_thinking=False` in your `chat_template_kwargs`.
  Gemma 4 reasoning is disabled by default; to enable it, pass `enable_thinking=True` in your
  `chat_template_kwargs` or set `reasoning_effort` (which enables it automatically).
```

`docs/features/tool_calling.md` — mappings relevant to the top-list:
```
238: For Llama 4 model, use `--tool-call-parser llama4_pythonic --chat-template examples/tool_chat_template_llama4_pythonic.jinja`.
309: ### Qwen Models  → For Qwen2.5 … use the `hermes` parser
 47(sub): ### Qwen3-Coder Models (`qwen3_xml`)  → Qwen3-Coder-480B-A35B / 30B-A3B; Flags: --tool-call-parser qwen3_xml
187: `--tool-call-parser mistral`
140: `--chat-template` -- **optional** for auto tool choice … Hermes, Mistral and Llama models have tool-compatible chat templates in their HF repos
```
⚠ Note the doc points Llama-4 at `llama4_pythonic` **together with an explicit `--chat-template`** — relevant to H3.

**Two verbatim launch lines for top-list models, found inside the shipped docs:**
```
docs/serving/integrations/codex.md:30
  vllm serve Qwen/Qwen3.6-27B --port 8000 --tensor-parallel-size 8 --max-model-len 262144 \
    --reasoning-parser qwen3 --enable-auto-tool-choice --tool-call-parser qwen3_coder
docs/features/lora.md:259
  vllm serve Qwen/Qwen3.6-35B-A3B \
```
Top-list name coverage in the 26.06 docs tree (files containing):
`Qwen3.6`→3, `Qwen3.5`→6, `Qwen3-Next`→2, `Gemma-4`→5, `gemma4`→4, `Nemotron-3`→2, `Nemotron`→7, `Llama-4`→4, `Scout`→3, `gpt-oss`→13, `NVFP4`→9.

`docs/models/supported_models.md`: `Qwen3_5ForConditionalGeneration` → Qwen3.5, T+I+V; `Qwen3_5MoeForConditionalGeneration` → Qwen3.5-MOE, T+I+V. **Both top-list Qwen3.6 archs are registered as Qwen3.5 classes** (see B).

`docs/features/quantization/modelopt.md` (first 40) — accepted `hf_quant_config.json` `quant_algo` values:
`FP8`, `FP8_PER_CHANNEL_PER_TOKEN`, `FP8_PB_WO`, **`NVFP4` (use `quantization="modelopt_fp4"`)**, `MXFP8`.
Note: `MIXED_PRECISION` (used by models 4 and 6) is **not** in that list — flagged in DEVIATIONS.

`docs/cli/serve.md` is a 9-line stub — real flags are generated at build time (`docs/generated/argparse/serve.inc.md`), so the authoritative flag list on device remains `vllm serve --help`.

### A2 · `nvcr.io/nvidia/vllm:26.05-py3` / `26.03.post1-py3` — **FOUND**
Same `/opt/vllm/vllm-src` layout. 26.05: docs 311 files, examples 254. 26.03: docs 284, examples 244. Not excerpted (26.06 supersedes; available on request).

### A3 · `vllm/vllm-openai:gemma4-cu130` — **ABSENT_VERIFIED**
Dirs searched: `/opt` (present), `/workspace` (**MISSING**), `/root`, `/usr/share/doc`, `/usr/local/lib/python3.12/dist-packages/vllm`. Total hits **5**, all incidental in-package READMEs:
```
vllm/distributed/kv_transfer/README.md
vllm/lora/ops/triton_ops/README_TUNING.md
vllm/model_executor/layers/fused_moe/configs/README
vllm/model_executor/layers/quantization/utils/configs/README.md
vllm/v1/worker/gpu/README.md
```
No docs/, no examples/, no recipes. Version `0.19.1.dev6+g6d4a8e6d2`.

### A4 · `vllm/vllm-openai:nightly` — **ABSENT_VERIFIED** (scanned in place of the absent `cu130-nightly`)
Identical outcome: same 5 files, no `/opt/vllm`, no `/workspace`. `vllm/version.py` → `__version__ = "dev"`.

### A5 · `nvcr.io/nvidia/tensorrt-llm/release:1.3.0rc21` — **ABSENT_VERIFIED**
Dirs searched: `/opt` (contains only `amazon hpcx nvidia pytorch tensorrt`), `/workspace`, `/root` (empty), `/usr/share/doc`, and the package dir `/usr/local/lib/python3.12/dist-packages/tensorrt_llm` (located **by path** — see DEVIATIONS).
`/workspace` = `README.md` (PyTorch NGC boilerplate), `docker-examples/` (`Dockerfile.addpackages`, `Dockerfile.custompytorch`), `license.txt`, `tutorials/` (PyTorch tutorials).
All 117 package `.md/.rst` live under `tensorrt_llm/include/trtllm_gen_kernels/fmha/cutlass/**`. **Zero** TRT-LLM serving docs, examples, or recipes.
Entrypoints do exist: `/usr/local/bin/{trtllm-serve,trtllm-bench,trtllm-eval,trtllm-llmapi-launch}`.

### A6 · TRT rc20 / rc19 / rc11 / rc2 — **ABSENT_VERIFIED** (all four)
`version.py` confirms each tag. md counts 68/68/68/**0**. `/opt/tensorrt_llm`, `/opt/trtllm`, `/workspace/examples`, `/workspace/tensorrt_llm` — ABSENT in all four. `/workspace` identical PyTorch boilerplate.

### A7 · `nvcr.io/nvidia/sglang:26.06-py3` — **FOUND**
Package `sglang 0.5.12.post1+3489ce04`; source tree at **`/opt/sglang/sglang-src`** (docs/, docs_new/, benchmark/, examples/). 363 raw hits.
Directly on-list docs: `docs/basic_usage/qwen3.md` (= **Qwen3-Next**), `qwen3_5.md`, `llama4.md`, `gpt_oss.md`, plus `advanced_features/server_arguments.md`, `advanced_features/quantization.md`, `references/custom_chat_template.md`.

`docs/basic_usage/qwen3.md` — "**Qwen3-Next Usage**" (top-list #5), first 40:
```
SGLang has supported Qwen3-Next-80B-A3B-Instruct and -Thinking since PR #10233.
python3 -m sglang.launch_server --model Qwen/Qwen3-Next-80B-A3B-Instruct --tp 4
### Configuration Tips
- `--max-mamba-cache-size`: increase mamba cache space and max running requests; decreases KV cache space as a trade-off.
- `--mamba-ssm-dtype`: `bfloat16` or `float32` — bfloat16 to save mamba cache size, float32 for accuracy. Default float32.
- `--mamba-full-memory-ratio`: ratio of mamba state memory to full kv cache memory. Default 0.9.
### Mamba Radix Cache … `no_buffer` (default) / `extra_buffer` (--mamba-scheduler-strategy extra_buffer)
### EAGLE Speculative Decoding … --speculative-algo NEXTN
```
→ **Directly relevant to the closed 80B-on-single-GB10 cell**: `--max-mamba-cache-size` / `--mamba-full-memory-ratio` are exactly the mamba-vs-attention split knobs whose absence in TRT produced the `{40960:(2048,0)}` allocation. SGLang exposes them explicitly.

`docs/basic_usage/qwen3_5.md` — "Qwen 3.5 Usage" (top-list #2 family), first 40:
```
Hybrid Attention: Gated Delta Networks (linear, O(n)) + full attention every 4th layer
MoE with Shared Experts: Top-8 of 64 routed + dedicated shared expert
Multimodal: DeepStack ViT with Conv3d
python3 -m sglang.launch_server --model-path Qwen/Qwen3.5-397B-A17B --tp 8 --trust-remote-code
```

`docs/basic_usage/llama4.md` — "Llama4 Usage" (top-list #1), first 40:
```
python3 -m sglang.launch_server --model-path meta-llama/Llama-4-Scout-17B-16E-Instruct --tp 8 --context-length 1000000
- OOM Mitigation: adjust --context-length …
- Attention Backend Auto-Selection: Blackwell (B200/GB200) → trtllm_mha; Hopper → fa3; AMD → aiter; Intel XPU → intel_xpu; other → triton
- Chat Template: Add `--chat-template llama-4` for chat completion tasks.     <-- see H3
- Enable Multi-Modal: `--enable-multimodal`
- Enable Hybrid-KVCache: `--swa-full-tokens-ratio` (default 0.8)
```
Top-list coverage in SGLang 26.06 docs: `Qwen3.6`→1, `Qwen3.5`→7, `Qwen3-Next`→5, **`Gemma-4`→0**, `Nemotron`→3, `Llama-4`→6, `gpt-oss`→11, `NVFP4`→12.

### A8 · `nvcr.io/nvidia/sglang:26.05-py3` — **FOUND**
`sglang 0.5.11+05fb6a52`; `/opt/sglang/sglang-src/docs` 173 files, `docs/basic_usage` 22 files. Not excerpted.

---

## PART B — HF-cache model cards

Format per model: resolved repo + commit · README serving extract · `generation_config.json` verbatim ·
`config.json` (architectures + quant/rope/max_position only) · chat template.

### B1 · `nvidia/Llama-4-Scout-17B-16E-Instruct-NVFP4` @ `9417590c9bc99b359f3ac66d1346ecd54249888e`
README (285 lines) — **TensorRT-LLM only**, no vLLM section:
```
## Usage → ### Deploy with TensorRT-LLM
llm = LLM(model="nvidia/Llama-4-Scout-17B-16E-Instruct-FP4", attn_backend="FLASHINFER",
          backend="pytorch", tensor_parallel_size=8)
sampling_params = SamplingParams(temperature=0.8, top_p=0.95)
```
`generation_config.json` VERBATIM:
```json
{ "bos_token_id": 200000, "do_sample": true, "eos_token_id": [200001, 200007, 200008],
  "pad_token_id": 200018, "temperature": 0.6, "top_p": 0.9, "transformers_version": "4.55.0" }
```
`config.json`: `architectures: ["Llama4ForConditionalGeneration"]`, `model_type: llama4`,
`quant_algo: NVFP4` (`kv_cache_quant_algo: FP8`, `group_size: 16`, producer modelopt `0.22.1.dev751`),
`text_config.max_position_embeddings: 10485760`, `rope_scaling: {rope_type: llama3, factor: 16.0, original_max_position_embeddings: 8192}`,
48 layers, 16 local experts, `layer_types` = chunked_attention ×3 then full_attention (repeating).
`hf_quant_config.json` PRESENT: `{"quantization": {"quant_algo": "NVFP4", "kv_cache_quant_algo": "FP8", "group_size": 16, "exclude_modules": ["language_model.lm_head","multi_modal_projector*","vision_model*"]}}`
**Chat template: ABSENT — `chat_template.jinja` absent AND `tokenizer_config.chat_template` absent.** ← H3

### B1b · `RedHatAI/Llama-4-Scout-17B-16E-Instruct-NVFP4` @ `be2c265beafff7c269c9f0e279272eb29ccdcf6a` *(bonus)*
README (495 lines) — vLLM `LLM(...)` offline example + lm-eval harness lines; sampling `temperature=0.6, top_p=0.9`.
`generation_config.json` VERBATIM: identical to B1 except `"transformers_version": "4.53.1"`.
`config.json`: same arch/`maxpos`/rope; quant format **`compressed-tensors` / `nvfp4-pack-quantized`** (llm-compressor lineage, **not** modelopt); `hf_quant_config.json` **ABSENT**; ships `recipe.yaml`, `processor_config.json`.
**Chat template: `chat_template.jinja` PRESENT (7346 B)** — markers `tool_call, tools, function, tool_response`.

### B2 · `nvidia/Qwen3.5-122B-A10B-NVFP4` @ `98915d837c4e7c87ac8296d02e89de19b3207e6d`
README (139 lines) — VERBATIM launch block (container named: `nvcr.io/nvidia/vllm:26.04-py3`):
```sh
vllm serve nvidia/Qwen3.5-122B-A10B-NVFP4 \
  --trust-remote-code \
  --quantization modelopt_fp4 \
  --kv-cache-dtype fp8 \
  --tensor-parallel-size 1 \
  --reasoning-parser qwen3 \
  --enable-auto-tool-choice \
  --tool-call-parser qwen3_coder
```
`> Benchmarked with temperature=0.6, top_p=0.95, max num tokens 64000` · Test Hardware: NVIDIA B200.
`generation_config.json` VERBATIM:
```json
{ "bos_token_id": 248044, "do_sample": true, "eos_token_id": [248046, 248044],
  "pad_token_id": 248044, "temperature": 0.6, "top_k": 20, "top_p": 0.95,
  "transformers_version": "4.57.0.dev0" }
```
`config.json`: `["Qwen3_5MoeForConditionalGeneration"]`, `model_type: qwen3_5_moe`, `max_position_embeddings: 262144`, `rope_scaling: null`, `quant_algo: NVFP4` + kv `FP8`, group 16; exclusions target `linear_attn*` and `mlp.shared_expert*` per layer (hybrid linear/full attention).
Chat template: `chat_template.jinja` PRESENT (7756 B) **and** `tokenizer_config.chat_template` present. Markers: `tool_call, tools, <think>, </think>, thinking, function, reasoning, tool_response`.

### B3 · Qwen3.6-27B-NVFP4 — **all three quants present**

All three share: `architectures: ["Qwen3_5ForConditionalGeneration"]`, `model_type: qwen3_5`,
`max_position_embeddings: 262144`, `rope_scaling: null`, quant format **`compressed-tensors` / `nvfp4-pack-quantized`** (group 16, `scale_dtype torch.float8_e4m3fn`), `hf_quant_config.json` **ABSENT** in all three, `chat_template.jinja` PRESENT **7764 B (byte-identical size)** with markers `tool_call, tools, <think>, </think>, thinking, function, reasoning, tool_response`; `tokenizer_config.chat_template` absent in all three.

**3a `ocicek/Qwen3.6-27B-NVFP4`** @ `311613f3c18fe5dbc73a0fcaea7c721d258b1b4e` — README 95 lines:
```sh
vllm serve ocicek/Qwen3.6-27B-NVFP4 \
  --max-model-len 8192 \
  --gpu-memory-utilization 0.92 \
  --dtype auto \
  --trust-remote-code
```
Tested Environment table: vLLM `0.19.2rc1`, Transformers 5.x, PyTorch 2.11.0+cu130, **GPU: NVIDIA DGX Spark (GB10, SM 121)**. Recovery 98.76% of BF16 pass@1.
Files: `model-llm-nvfp4.safetensors` + **`model-mtp-bf16.safetensors`** (MTP head).
`generation_config.json` VERBATIM:
```json
{ "bos_token_id": 248044, "do_sample": true, "eos_token_id": [248046, 248044], "pad_token_id": 248044,
  "temperature": 1.0, "top_k": 20, "top_p": 0.95, "transformers_version": "5.7.0" }
```

**3b `sakamakismile/ThinkingCap-Qwen3.6-27B-NVFP4`** @ `5290474776f3391033165719b64da05a60b6d586` — README 71 lines, the most operationally detailed of the three:
```sh
vllm serve sakamakismile/ThinkingCap-Qwen3.6-27B-NVFP4 \
  --tensor-parallel-size 4 --max-model-len 131072 \
  --max-num-seqs 16 --gpu-memory-utilization 0.90 --kv-cache-dtype fp8 \
  --reasoning-parser qwen3 --limit-mm-per-prompt '{"image":0,"video":0}' \
  --speculative-config '{"method":"qwen3_5_mtp","num_speculative_tokens":3}'
```
Verbatim cautions worth carrying into a WO:
- "Serves on **stock vLLM 0.21+** — no `--quantization` flag needed (auto-detected)."
- "Thinking-by-default reasoning model (`<think>…</think>`, use `--reasoning-parser qwen3`)."
- "**Reasoning model → set `max_tokens` ≥ 4096 (prefer 8192+).** … at a tiny budget it can still spend it all inside `<think>` and return empty content." ← same failure shape as **finding 1 (reasoning-routing)**.
- "**Do not produce a W4A16 / NVFP4A16 variant** — fails to serve on vLLM (`gptq_marlin_repack: size_n=24 not divisible by tile_n_size=64`…). W4A4 avoids Marlin (NVFP4 cutlass/FlashInfer path)."
- "the grafted MTP modules **must** also be added to `quantization_config.ignore`, otherwise vLLM … loads the `Qwen3_5MTP` draft as garbage → **0 % spec-decode acceptance**."
- "On NVLink-less boxes add `NCCL_P2P_DISABLE=1` + `--disable-custom-all-reduce`." · "Sampling: base recommends `temperature=1.0, top_p=0.95, top_k=20`."
- "full 128 K context fits even at TP=2" (only the 16 full-attention layers cache KV).
`generation_config.json` VERBATIM: same as 3a except `"transformers_version": "5.9.0"`.

**3c `unsloth/Qwen3.6-27B-NVFP4`** @ `890bdef7a42feba6d83b6e17a03315c694112f2a` — README 1024 lines (largest):
```sh
vllm serve unsloth/Qwen3.6-27B-NVFP4 --trust-remote-code --dtype bfloat16 --max-model-len 4096
# MTP spec-decode:
vllm serve unsloth/Qwen3.6-27B-NVFP4 --trust-remote-code --dtype bfloat16 \
  --speculative-config '{"method":"mtp","num_speculative_tokens":3}'
# SGLang:
python -m sglang.launch_server --model-path unsloth/Qwen3.6-27B-NVFP4 --speculative-algo NEXTN \
  --speculative-num-steps 3 --speculative-eagle-topk 1 --speculative-num-draft-tok…
```
Upstream-Qwen guidance quoted in-card: "maintain a context length of at least 128K tokens to preserve thinking capabilities"; sampling — thinking general `temperature=1.0, top_p=0.95, top_k=20, min_p=0.0, presence_penalty=0.0`; thinking/coding `temperature=0.6, top_p=0.95`; non-thinking `temperature=0.7, top_p=0.80, top_k=20, presence_penalty=1.5`. "Qwen3.6 models operate in thinking mode by default."
Files: single `model.safetensors`, **no MTP head**, plus `nvfp4_recipe.json` + `recipe.yaml`.
`generation_config.json` VERBATIM: same as 3a except `"transformers_version": "5.5.0"`.

### B4 · `nvidia/Qwen3.6-35B-A3B-NVFP4` @ `6c7f09d4036e97393f82e9f9ecd1a5c35ca5ee92`
README (201 lines) — **contains an explicit NVIDIA DGX Spark recipe.** VERBATIM:
```sh
# generic (container named in card: vllm/vllm-openai:nightly)
vllm serve nvidia/Qwen3.6-35B-A3B-NVFP4 --port 8000 --quantization modelopt --max-model-len 262144 --reasoning-parser qwen3
```
```sh
# "For NVIDIA DGX Spark, we recommend setting the following environment variables and using this vllm serve command:"
export VLLM_USE_FLASHINFER_MOE_FP4=0
export VLLM_FP8_MOE_BACKEND=flashinfer_cutlass
export FLASHINFER_DISABLE_VERSION_CHECK=1
export CUTE_DSL_ARCH=sm_121a

vllm serve nvidia/Qwen3.6-35B-A3B-NVFP4 --port 8000 --tensor-parallel-size 1 --trust-remote-code \
  --dtype auto --quantization modelopt --kv-cache-dtype fp8 --attention-backend flashinfer \
  --moe-backend marlin --gpu-memory-utilization 0.85 --max-model-len 65536 --max-num-seqs 4 \
  --max-num-batched-tokens 8192 --enable-chunked-prefill --async-scheduling --enable-prefix-caching \
  --speculative-config '{"method":"mtp","num_speculative_tokens":3,"moe_backend":"triton"}'
```
`> SciCode with temperature=0.6, top_p=0.95, max num tokens 131072; the others with temperature=1.0, top_p=0.95, max num tokens 131072`
`generation_config.json` VERBATIM:
```json
{ "bos_token_id": 248044, "do_sample": true, "eos_token_id": [248046, 248044],
  "pad_token_id": 248044, "temperature": 1.0, "top_k": 20, "top_p": 0.95 }
```
(note: no `transformers_version` key)
`config.json`: `["Qwen3_5MoeForConditionalGeneration"]`, `model_type: qwen3_5_moe`, `max_position_embeddings: 262144`, `rope_scaling: null`, **`quant_algo: MIXED_PRECISION`** (`hf_quant_config.json`: `kv_cache_quant_algo: FP8`, per-layer `quantized_layers` map — `linear_attn.*` and `self_attn.*` → `FP8`, MoE → NVFP4; producer modelopt `0.44.0`).
Chat template: `chat_template.jinja` PRESENT (7764 B) **and** `tokenizer_config.chat_template` present. Markers: full reasoning+tool set.

**This block is the single most device-relevant artifact in the whole harvest:** it independently names `--moe-backend marlin` on Spark (our A/B B1-vs-B2 axis), `--gpu-memory-utilization 0.85` (the value hand-picked in the B4 cell), and `--max-num-seqs 4` (the value in `run-p5-nemotron.sh`).

### B5 · `nvidia/Qwen3-Next-80B-A3B-Instruct-NVFP4` @ `8fb2682f136cf94d932a498f18cb1e428832a912` (PRP-1 subject ✅)
README (201 lines) — **TRT-LLM LLM-API only, no `vllm serve` line**:
```python
llm = LLM(model="nvidia/Qwen3-Next-80B-A3B-Instruct-NVFP4", tensor_parallel_size=4, kv_cache_config=kv_cache_config)
sampling_params = SamplingParams(temperature=0.6, top_p=0.95)
```
`> Benchmarked with temperature=0, top_p=1e-5, max num tokens 16384`
→ Publisher guidance is **`tensor_parallel_size=4`**. Corroborates the closed device-capability finding (single GB10 is off-recipe for this checkpoint).
`generation_config.json` VERBATIM:
```json
{ "bos_token_id": 151643, "do_sample": true, "eos_token_id": [151645, 151643], "pad_token_id": 151643,
  "temperature": 0.7, "top_k": 20, "top_p": 0.8, "transformers_version": "4.57.0.dev0" }
```
`config.json`: `["Qwen3NextForCausalLM"]`, `model_type: qwen3_next`, `max_position_embeddings: 262144`, `rope_scaling: null`, `quant_algo: NVFP4` + kv `FP8`, group 16; exclusions per layer for `linear_attn.conv1d`, `in_proj_ba`, `in_proj_qkvz`, `mlp.gate`, `shared_expert_gate` (the mamba/gated-delta path left unquantized).
Chat template: `chat_template.jinja` PRESENT (2630 B — smallest on the list); markers `tool_call, tools, function, tool_response` — **no `<think>` markers** (Instruct variant).

### B6 · `nvidia/NVIDIA-Nemotron-3-Super-120B-A12B-NVFP4` @ `0d6fa3ecad422a12f475b6896dd68e6bb79460b5`
README 879 lines. Snapshot **ships its own parser**: `super_v3_reasoning_parser.py` (plus `modeling_nemotron_h.py`, `configuration_nemotron_h.py`, `__init__.py`).
Card: "For each inference backend, you'll need the custom `super_v3` reasoning parser" (wget/curl from HF).
`| **Reasoning Mode** | Configurable on/off via chat template (enable_thinking=True/False) |`
`> Use temperature=1.0 and top_p=0.95 across **all tasks and serving backends** — reasoning, tool calling, and general chat alike.`

vLLM (generic; card pins `pip install vllm==0.18.1`), VERBATIM:
```bash
vllm serve $MODEL_CKPT \
  --served-model-name nvidia/nemotron-3-super \
  --async-scheduling \
  --dtype auto \
  --max-model-len 262144 \
  --swap-space 0 \
  --trust-remote-code \
  --gpu-memory-utilization 0.9 \
  --max-cudagraph-capture-size 128 \
  --enable-chunked-prefill \
  --mamba-ssm-cache-dtype float16 \
  --reasoning-parser nemotron_v3 \
  --enable-auto-tool-choice \
  --tool-call-parser qwen3_coder
```
`> Context length defaults to 256k above. To use up to 1M, set VLLM_ALLOW_LONG_MAX_MODEL_LEN=1 and --max-model-len 1048576.`

**"##### vLLM on DGX Spark"** — VERBATIM (this is the H1 source):
```bash
# "make sure that you are using the vllm/vllm-openai:v0.18.1-cu130 container image"
docker run --rm -it --gpus all \
  -e VLLM_NVFP4_GEMM_BACKEND=marlin \
  -e VLLM_ALLOW_LONG_MAX_MODEL_LEN=1 \
  -e VLLM_FLASHINFER_ALLREDUCE_BACKEND=trtllm \
  -e VLLM_USE_FLASHINFER_MOE_FP4=0 \
  -e HF_TOKEN=$HF_TOKEN \
  -v ~/.cache/huggingface:/root/.cache/huggingface \
  -v $(pwd)/super_v3_reasoning_parser.py:/app/super_v3_reasoning_parser.py \
  -p 8000:8000 \
  vllm/vllm-openai:cu130-nightly \
    --model nvidia/NVIDIA-Nemotron-3-Super-120B-A12B-NVFP4 \
    --served-model-name nemotron-3-super \
    --host 0.0.0.0 --port 8000 \
    --async-scheduling --dtype auto --kv-cache-dtype fp8 \
    --tensor-parallel-size 1 --pipeline-parallel-size 1 --data-parallel-size 1 \
    --trust-remote-code --gpu-memory-utilization 0.90 --enable-chunked-prefill \
    --max-num-seqs 4 --max-model-len 1000000 \
    --moe-backend marlin --mamba_ssm_cache_dtype float32 --quantization fp4 \
    --reasoning-parser-plugin /app/super_v3_reasoning_parser.py \
    --reasoning-parser super_v3 \
    --enable-auto-tool-choice --tool-call-parser qwen3_coder
```
Also present: TRT-LLM block (`trtllm-serve <nvfp4_ckpt> … --trust_remote_code --reasoning_parser nano-v3`) and an SGLang block (`--tool-call-parser qwen3_coder --reasoning-parser nemotron_3`).
`> NOTE: For coding agents add the following to the API call - extra_body={"chat_template_kwargs": {"force_nonempty_content": True}`
→ this is the **same `force_nonempty_content` switch already located in TRT's `llmapi/reasoning_parser.py`** (h2h3 scan). Publisher-confirmed as the remedy for empty-`content` reasoning routing (finding 1).
Thinking control: `extra_body={"chat_template_kwargs": {"enable_thinking": True|False}}`, `temperature=1.0, top_p=0.95`.
`generation_config.json` VERBATIM:
```json
{ "_from_model_config": true, "do_sample": true, "bos_token_id": 1, "eos_token_id": [2, 11],
  "pad_token_id": 0, "temperature": 1.0, "top_p": 0.95, "transformers_version": "4.57.1" }
```
`config.json`: `["NemotronHForCausalLM"]`, `model_type: nemotron_h`, `max_position_embeddings: 262144`, `rope_scaling: null`, **`quant_algo: MIXED_PRECISION`** (kv `FP8`; `backbone.layers.*.mixer.in_proj/out_proj` → FP8, MoE experts → NVFP4 group 16; producer modelopt `0.43.0.dev63`).
Chat template: `chat_template.jinja` PRESENT (10771 B); markers `tool_call, tools, <think>, </think>, thinking, function, reasoning, tool_response`; `tokenizer_config.chat_template` absent.

**Delta vs the authored `run-p5-nemotron.sh`** (snapshot-driven: `--max-model-len 32768 --max-num-seqs 4 --gpu-memory-utilization 0.8 --tool-call-parser qwen3_coder --reasoning-parser nemotron_v3`): publisher agrees on `--max-num-seqs 4`, `qwen3_coder`, `nemotron_v3`; publisher additionally uses `--trust-remote-code` (this checkpoint ships `modeling_nemotron_h.py`, so remote code is plausibly *required*), `--mamba-ssm-cache-dtype`, `--kv-cache-dtype fp8`, `--enable-chunked-prefill`, and `--moe-backend marlin` on Spark. Flagged, not changed — see DEVIATIONS.

### B7 · `nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B-BF16` @ `cbd3fa9f933d55ef16a84236559f4ee2a0526848`
README 879 lines (same family doc). Snapshot ships **`nano_v3_reasoning_parser.py`**, `modeling_nemotron_h.py`, `configuration_nemotron_h.py`, `notebook.ipynb`, `nemo-evaluator-launcher-configs/`.
vLLM VERBATIM:
```bash
vllm serve nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B-BF16 \
  --tensor-parallel-size 1 \
  --max-model-len 262144 \
  --trust-remote-code \
  --tool-call-parser qwen3_coder \
  --reasoning-parser-plugin nano_v3_reasoning_parser.py \
  --reasoning-parser nano_v3
# 1M variant: --max-model-len 1M
```
SGLang: `python3 -m sglang.launch_server --model-path … --trust-remote-code --tp 1 --tool-call-parser qwen3_coder --reasoning-parser nano_v3`
TRT: `trtllm-serve <model_path> --trust_remote_code --reasoning_parser nano-v3`
Sampling (card): "`temperature=1.0` and `top_p=1.0` are recommended for reasoning tasks, while `temperature=0.6` and `top_p=0.95` are recommended for tool calling." `enable_thinking` defaults True.
`generation_config.json` VERBATIM:
```json
{ "_from_model_config": true, "do_sample": true, "bos_token_id": 1, "eos_token_id": [2, 11],
  "pad_token_id": 0, "temperature": 1.0, "top_p": 1.0, "transformers_version": "4.55.4" }
```
`config.json`: `["NemotronHForCausalLM"]`, `model_type: nemotron_h`, `max_position_embeddings: 262144`, `rope_theta: 10000`, `torch_dtype: bfloat16`, 52 layers, **`hybrid_override_pattern: "MEMEM*EMEMEM*EMEMEM*EMEMEM*EMEMEM*EMEMEMEM*EMEMEMEME"`** (M=mamba, E=MLP/expert, *=attention). **No quantization block** (BF16 checkpoint), `hf_quant_config.json` ABSENT.
Chat template: `chat_template.jinja` PRESENT (10504 B) **and** `tokenizer_config.chat_template` present; full reasoning+tool markers.
⚠ `nano_v3` is **not** in vLLM 26.06's built-in reasoning registry — it requires `--reasoning-parser-plugin`, exactly as the card says.

### B8 · `nvidia/Gemma-4-31B-IT-NVFP4` @ `b5f38c021d5e9ac761943255d7fc07c65adace8e`
README (140 lines) — a **single** serving line, and it points at a local path:
```sh
vllm serve /models/gemma-4-31b-it-nvfp4 --quantization modelopt --tensor-parallel-size 8
```
No parser guidance, no sampling section, no DGX Spark section. **The thinnest card of the ten** — this is why P-3 (stock) is the right first cell for it.
`generation_config.json` VERBATIM:
```json
{ "bos_token_id": 2, "do_sample": true, "eos_token_id": [1, 106, 50], "pad_token_id": 0,
  "temperature": 1.0, "top_k": 64, "top_p": 0.95, "transformers_version": "5.5.0.dev0" }
```
`config.json`: `["Gemma4ForConditionalGeneration"]`, `model_type: gemma4`, `max_position_embeddings: 262144`, `rope_scaling: null`, `quant_algo: NVFP4` + kv `FP8`, group 16 (producer modelopt `0.37.0`); exclusions = `lm_head`, `model.embed_vision*`, **every `language_model.layers.N.self_attn*`** (attention left unquantized; MoE/MLP quantized).
Chat template: `chat_template.jinja` PRESENT (12045 B); markers `tool_call, tools, thinking, function, tool_response, <|tool` — **no `<think>`/`</think>`**; Gemma-4 uses `<|think|>` control tokens instead (see B9). `tokenizer_config.chat_template` absent.

### B9 · `google/gemma-4-26B-A4B-it` @ `7d4c97e54145f8ffd1a4dd1b4986a5015a517842`
README (514 lines) — Transformers-centric; **no `vllm serve` line at all**. Serving-relevant guidance:
```
Recommended sampling: temperature=1.0, top_p=0.95, top_k=64
Compared to Gemma 3, the models use standard `system`, `assistant`, and `user` roles.
* Trigger Thinking: Thinking is enabled by including the `<|think|>` token at the start of the system
  prompt. To disable thinking, remove the token.
* Disabled Thinking Behavior: … the model will still generate the tags but with an empty thought.
processor.apply_chat_template(…, enable_thinking=False)
"To enable reasoning, set enable_thinking=True and the parse_response function will take care of
 parsing the thinking output."
```
`generation_config.json` VERBATIM: **byte-identical to B8** (`bos 2`, `eos [1,106,50]`, `pad 0`, `temp 1.0`, `top_k 64`, `top_p 0.95`, `transformers_version 5.5.0.dev0`).
`config.json`: `["Gemma4ForConditionalGeneration"]`, `model_type: gemma4`, `dtype: bfloat16`, `text_config.max_position_embeddings: 262144`, 30 layers, **128 experts**, `layer_types` = 5× `sliding_attention` then `full_attention` (repeating), `vision_config` present. **Unquantized** — no `quantization_config`, no `hf_quant_config.json`.
Chat template: `chat_template.jinja` PRESENT (16448 B); markers `tool_call, tools, thinking, function, reasoning, tool_response, <|tool`.
⚠ Only BF16 top-list entry besides B7 — 49G on disk, and vision-capable; sizing is a live question on a 121Gi UMA device.

### B10 · `openai/gpt-oss-120b` @ `b5c939de8f754692c1647ca79fbf85e8c1e70f8a`
README (182 lines):
```
vllm serve openai/gpt-oss-120b
"If you use the Transformers chat template, it will automatically apply the harmony response format"
```
`generation_config.json` VERBATIM:
```json
{ "bos_token_id": 199998, "do_sample": true, "eos_token_id": [200002, 199999, 200012],
  "pad_token_id": 199999, "transformers_version": "4.55.0.dev0" }
```
(**no temperature/top_p/top_k** — the only card on the list with no sampling defaults in `generation_config`)
`config.json`: `["GptOssForCausalLM"]`, `model_type: gpt_oss`, **`quant_method: mxfp4`** (not NVFP4; `modules_to_not_convert`: `self_attn`, `mlp.router`, `embed_tokens`, `lm_head`), `max_position_embeddings: 131072`, `rope_scaling: {rope_type: yarn, factor: 32.0, beta_fast: 32.0, beta_slow: 1.0, original_max_position_embeddings: 4096, truncate: false}`, `rope_theta: 150000`, 36 layers, 128 local experts, alternating `sliding_attention`/`full_attention`.
Chat template: `chat_template.jinja` PRESENT (16738 B); markers `tool_call, tools, thinking, function, reasoning` (harmony format). Also ships `metal/`, `original/`, `USAGE_POLICY`.
⚠ 183G on disk — by far the largest cache entry, and the only MXFP4. vLLM 26.06 has a registered `openai_gptoss` **reasoning** parser and an `openai` **tool** parser.

---

## CROSS-CUT TABLES

### Parser support: publisher ask vs vLLM 26.06 built-in registry

| # | Model | card: tool parser | card: reasoning parser | in 26.06 registry? |
|---|---|---|---|---|
| 1 | Scout-NVFP4 (nvidia) | — (TRT-only card) | — | `llama4_pythonic` ✅ available |
| 2 | Qwen3.5-122B | `qwen3_coder` | `qwen3` | ✅ / ✅ |
| 3a/b/c | Qwen3.6-27B ×3 | — (3b/3c none) | `qwen3` | ✅ |
| 4 | Qwen3.6-35B-A3B | — | `qwen3` | ✅ |
| 5 | Qwen3-Next-80B | — | — | n/a |
| 6 | Nemotron-3-Super | `qwen3_coder` | `nemotron_v3` **or** plugin `super_v3` | `qwen3_coder` ✅ · `nemotron_v3` ✅ · `super_v3` ❌ plugin-only |
| 7 | Nemotron-3-Nano | `qwen3_coder` | plugin `nano_v3` | `qwen3_coder` ✅ · `nano_v3` ❌ **plugin-only** |
| 8 | Gemma-4-31B-NVFP4 | — | — | `gemma4` ✅ both kinds |
| 9 | gemma-4-26B-it | — | `<\|think\|>` token, not a flag | `gemma4` ✅ |
| 10 | gpt-oss-120b | — (harmony) | — | `openai_gptoss` ✅ |

### Chat-template availability (launch blocker check)

| Model | `chat_template.jinja` | `tokenizer_config.chat_template` | verdict |
|---|---|---|---|
| Scout-NVFP4 **(nvidia)** | ABSENT | ABSENT | ❌ **needs `--chat-template`** |
| Scout-NVFP4 (RedHatAI) | 7346 B | absent | ✅ |
| Qwen3.5-122B | 7756 B | present | ✅ |
| Qwen3.6-27B ×3 | 7764 B each | absent | ✅ |
| Qwen3.6-35B-A3B | 7764 B | present | ✅ |
| Qwen3-Next-80B | 2630 B | absent | ✅ (no think markers) |
| Nemotron-3-Super | 10771 B | absent | ✅ |
| Nemotron-3-Nano | 10504 B | present | ✅ |
| Gemma-4-31B-NVFP4 | 12045 B | absent | ✅ |
| gemma-4-26B-it | 16448 B | absent | ✅ |
| gpt-oss-120b | 16738 B | absent | ✅ |

### Quantization lineage

| algo / format | models |
|---|---|
| modelopt **NVFP4** (+ `hf_quant_config.json`) | 1 Scout-nvidia, 2 Qwen3.5-122B, 5 Qwen3-Next-80B, 8 Gemma-4-31B |
| modelopt **MIXED_PRECISION** (+ `hf_quant_config.json`) | 4 Qwen3.6-35B-A3B, 6 Nemotron-Super |
| **compressed-tensors** `nvfp4-pack-quantized` (no `hf_quant_config.json`) | 1b Scout-RedHatAI, 3a/3b/3c Qwen3.6-27B |
| **mxfp4** | 10 gpt-oss-120b |
| unquantized BF16 | 7 Nemotron-Nano, 9 gemma-4-26B |

---

## DEVIATIONS

1. **`vllm/vllm-openai:cu130-nightly` is ABSENT** (WO open question — answered). Not pulled (fence). `vllm/vllm-openai:nightly` (`8b67bceab74c`, digest `sha256:3a3fdd09ae…`) is present and was scanned in its stead — reported as a substitute, not as the requested tag. **It matters**: the Nemotron-3-Super card names `cu130-nightly` in its DGX Spark `docker run`, and the Qwen3.6-35B card names `vllm/vllm-openai:nightly`.
2. **`lmsysorg/sglang:*-cu130` is ABSENT.** IST: the device carries NGC `nvcr.io/nvidia/sglang:{26.06,26.05}-py3`. I scanned those instead and report them under the SGLang slot.
3. **NGC vLLM matched 3 tags, TRT matched 5** (the WO's `nvcr.io/nvidia/vllm:*` / `…/release:*` globs). I fully excerpted the newest of each family (26.06, rc21) and ran a reduced presence-probe on the older ones (doc-tree existence + version), rather than five near-identical full dumps. The older trees are on-device and re-scannable on request. **Coverage bound stated rather than silently taken.**
4. **`import tensorrt_llm` fails in a no-GPU shell** (`libcuda.so.1` — the known device artifact). The WO's "locate via `pip show` or `python -c import`" step therefore returns nothing for TRT. I switched to a **path-based** locate (`/usr/local/lib/python3.12/dist-packages/tensorrt_llm`) and read `version.py` directly, keeping the no-`--gpus` fence intact. Reported rather than silently adapted.
5. **First-pass `find` was noise-flooded** by vendored third-party trees (cutlass/composable_kernel/pytorch/torchtitan). Second pass excluded `third_party|3rdparty|csrc|cutlass|…`. The ABSENT_VERIFIED verdicts for TRT rest on the **unfiltered** count too (117 files, every one under `include/trtllm_gen_kernels/fmha/cutlass/`), so the exclusion cannot have hidden a real TRT doc.
6. **`config.json` capture is filtered, not verbatim**, per the WO ("architectures + quant/rope/max_position fields only"). Long `ignore`/`exclude_modules` lists are summarized in prose. `generation_config.json` is verbatim everywhere, as instructed.
7. **README extraction is pattern-driven, not first-N-lines.** These cards are 71–1024 lines with boilerplate (bias/safety/explainability) up front; a blind head would have missed every launch command. I regex-selected serving/parser/sampling lines within the ≤60-line budget. All quoted blocks are verbatim.
8. **Two bonus repos** are in-cache and reported: `RedHatAI/Llama-4-Scout-…-NVFP4` (materially different from nvidia's — it *has* a chat template) and the third Qwen3.6-27B quant. The WO asked for all three Qwen3.6 quants and all three resolved (ocicek / sakamakismile / unsloth); `sakamakismile`'s repo is named `ThinkingCap-Qwen3.6-27B-NVFP4`, a fine-tune, not a plain re-quant of the same base — flagged so it isn't treated as an A/B-identical third arm.
9. **H3 (nvidia Scout has no chat template) contradicts nothing in the WO but does affect already-authored work**: `run-p5-scout.sh` launches exactly that model+commit. I did **not** modify it — this WO is read-only and the fix (add `--chat-template`, or switch to the RedHatAI repo) is a launch-parameter decision that must come from a snapshot, per the binding rule.
10. **B6 delta not applied.** Publisher guidance for Nemotron-3-Super adds `--trust-remote-code` (the checkpoint ships `modeling_nemotron_h.py`, so this may be load-critical), `--kv-cache-dtype fp8`, `--mamba-ssm-cache-dtype`, `--enable-chunked-prefill`, `--moe-backend marlin`. `run-p5-nemotron.sh` carries none of these. Read-only WO → reported, not changed.
11. **`MIXED_PRECISION` is not a documented vLLM `quant_algo`.** `docs/features/quantization/modelopt.md` lists `FP8`, `FP8_PER_CHANNEL_PER_TOKEN`, `FP8_PB_WO`, `NVFP4`, `MXFP8` — models 4 and 6 declare `MIXED_PRECISION`. Their cards nonetheless pass `--quantization modelopt` / `fp4` explicitly. Unresolved by documentation alone; a runtime question, flagged not guessed.
12. **No writes outside `~/gate-capture/harvest/`.** No git. No `docker pull`. No server launched. No `--gpus` on any scan. Live system untouched: `gepetto-device-agent` = `active`, 0 `gate-prp-*` containers running.
