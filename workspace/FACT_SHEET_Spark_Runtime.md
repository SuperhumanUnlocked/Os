# FACT SHEET — DGX Spark Runtime

**Version:** v0.3.0 (DRAFT — partially verified)
**Date:** 2026-04-16
**Component:** Spark Runtime Environment
**Audience:** LLMs + Mirko

---

## 1. Hardware

| Property | Value |
|----------|-------|
| Device | NVIDIA DGX Spark |
| Hostname | spark-509a |
| CPU | ARM64 (Grace) |
| GPU | NVIDIA GB10 (Grace-Blackwell, SM121) |
| Memory | 128 GB UMA (Unified Memory Architecture) |
| Driver | 580.142 |
| CUDA | 13.0 |
| OS | Ubuntu 24.04.4 LTS (Noble Numbat) |
| Kernel | 6.17.0-1014-nvidia |
| Network | 192.168.50.151, SSH: gepetto@spark-509a |

---

## 2. Software Stack

| Component | Version | Location |
|-----------|---------|----------|
| Docker Engine | 29.2.1 | System |
| NVIDIA Container Toolkit | 1.19.0-1 | System |
| Ollama | 0.20.7 | System (`/usr/bin/ollama`) |
| Python | 3.12.3 | `~/gepetto-spark/venv/` |
| HuggingFace Hub | 1.11.0 | venv (`hf` binary) |
| Spark Agent | v0.5.0 | systemd (`spark-agent.service`) |

Commands to verify versions:

```bash
docker --version
dpkg -l | grep nvidia-container-toolkit
ollama --version
python3 --version
pip show huggingface_hub | grep Version
```

### Secrets

```bash
# MUST be loaded in EVERY new session
cd ~/gepetto-spark
source ~/.config/gepetto/secrets.env
echo $HF_TOKEN  # Verify
```

Secrets file: `~/.config/gepetto/secrets.env` (contains `HF_TOKEN`)

### Python venv

```bash
source ~/gepetto-spark/venv/bin/activate
```

---

## 3. Storage Layout

```
~/trtllm/
├── hf-cache/                ← HuggingFace Cache (ALL models — vLLM + TRT + SGLang)
│   └── hub/                    758 GB+, 34 models (as of 2026-04-16)
├── tiktoken-cache/          ← Tiktoken Encodings (for GPT-OSS models)
├── tokenizers/              ← Custom Tokenizers
└── models/                  ← TRT compiled engines

~/.cache/huggingface/        ← Legacy (owner: root, 9.1 GB, 1 model)
                                DO NOT use for new downloads!

/usr/share/ollama/.ollama/   ← Ollama models (owner: ollama)
```

**Important:** `~/.cache/huggingface/` is owned by `root` — downloads without `HF_HOME` fail with Permission Denied. Always prefix with `HF_HOME=~/trtllm/hf-cache`!

---

## 4. Runtimes: Container Sources & Updates

### NGC Container Registry

| Runtime | NGC Catalog URL | Current (2026-04-16) |
|---------|----------------|---------------------|
| vLLM | https://catalog.ngc.nvidia.com/orgs/nvidia/containers/vllm/tags | `26.03.post1-py3` |
| TRT-LLM | https://catalog.ngc.nvidia.com/orgs/nvidia/teams/tensorrt-llm/containers/release/tags | `1.3.0rc11` |
| SGLang | https://catalog.ngc.nvidia.com/orgs/nvidia/containers/sglang | `26.03.post1-py3` |

### Pull Containers

```bash
source ~/.config/gepetto/secrets.env

# NGC Login (one-time, requires NGC Account + API Key)
# Account: https://ngc.nvidia.com/signup
# API Key: https://ngc.nvidia.com/setup/api-key
docker login nvcr.io
# Username: $oauthtoken
# Password: <NGC API Key>

# Pull containers
docker pull nvcr.io/nvidia/vllm:26.03.post1-py3
docker pull nvcr.io/nvidia/tensorrt-llm/release:1.3.0rc11
docker pull nvcr.io/nvidia/sglang:26.03.post1-py3
```

### Verify Containers

```bash
docker images | grep -E "vllm|tensorrt-llm|sglang" | sort
```

### Cleanup Old Containers (ONLY after validation!)

```bash
# Example — only after new containers are verified:
docker rmi nvcr.io/nvidia/vllm:26.01-py3
docker rmi nvcr.io/nvidia/tensorrt-llm/release:1.2.0
```

**⚠️ Caution:** Keep old containers until new ones are validated. TRT updates have caused regressions before (Llama-4-Scout broke on rc7, was pinned to rc2).

---

## 5. NVIDIA Playbooks

Officially curated guides + configurations from NVIDIA for DGX Spark. Contain model support matrices, start commands, known issues.

### Sources

| Source | URL | Purpose |
|--------|-----|---------|
| GitHub Repo | https://github.com/NVIDIA/dgx-spark-playbooks | Source of Truth |
| vLLM Playbook (Web) | https://build.nvidia.com/spark/vllm | Model Support Matrix |
| TRT-LLM Playbook (Web) | https://build.nvidia.com/spark/trt-llm | Model Support Matrix |
| SGLang Playbook (Web) | https://build.nvidia.com/spark/sglang | Model Support Matrix |

### Update Playbooks

```bash
cd ~/dgx-spark-playbooks
git remote -v                    # verify origin
git pull origin main             # update

# If not a git repo or heavily outdated:
mv ~/dgx-spark-playbooks ~/dgx-spark-playbooks.old
git clone https://github.com/NVIDIA/dgx-spark-playbooks ~/dgx-spark-playbooks
```

### Local Path

```
~/dgx-spark-playbooks/nvidia/
├── vllm/              ← vLLM Playbook
├── trt-llm/           ← TRT-LLM Playbook + Assets
├── sglang/            ← SGLang Playbook
├── ollama/            ← Ollama Playbook
├── nvfp4-quantization/← Custom NVFP4 Quantization
└── ... (35 playbooks total)
```

---

## 6. Downloading Models

### Prerequisites

```bash
source ~/gepetto-spark/venv/bin/activate
source ~/.config/gepetto/secrets.env
```

### HuggingFace Models (for vLLM / TRT-LLM / SGLang)

**CLI:** `hf` (not `huggingface-cli`!)
**Cache path:** ALWAYS prefix with `HF_HOME=~/trtllm/hf-cache`!

```bash
HF_HOME=~/trtllm/hf-cache hf download nvidia/Qwen3-32B-NVFP4
```

**Resume:** If download is interrupted, run the same command again.
**Check cache:**

```bash
ls -1d ~/trtllm/hf-cache/hub/models--* | while read d; do
  basename "$d" | sed 's/^models--//; s/--/\//g'
done
```

### NVFP4 vs FP4 Naming

NVIDIA renamed FP4 handles to NVFP4. Identical checkpoints, new branding. FP4 is de-facto deprecated. Use NVFP4 handles for new downloads.

On HuggingFace these are **separate repos** — both `nvidia/Qwen3-32B-FP4` and `nvidia/Qwen3-32B-NVFP4` exist as duplicates in cache. Old FP4 directories can be removed after validation.

### Ollama Models

```bash
# Ollama must be running
ollama pull <model>:<tag>
ollama list
```

### Download in Container (fallback)

If `hf` CLI has issues:

```bash
source ~/.config/gepetto/secrets.env
docker run --rm -it \
  -e HF_TOKEN=${HF_TOKEN} \
  -v ~/trtllm/hf-cache:/root/.cache/huggingface \
  nvcr.io/nvidia/vllm:26.03.post1-py3 \
  huggingface-cli download nvidia/Qwen3-32B-NVFP4
```

---

## 7. Model Inventory (2026-04-16)

### HF Cache (`~/trtllm/hf-cache/hub/`) — 34 models

| Model | Quant |
|-------|-------|
| deepseek-ai/DeepSeek-R1-Distill-Qwen-32B | Base |
| google/gemma-4-26B-A4B-it | Base |
| google/gemma-4-31B-it | Base |
| google/gemma-4-E2B-it | Base |
| google/gemma-4-E4B-it | Base |
| nvidia/Gemma-4-31B-IT-NVFP4 | NVFP4 |
| nvidia/Llama-3.1-8B-Instruct-FP4 | FP4 |
| nvidia/Llama-3.1-8B-Instruct-FP8 | FP8 |
| nvidia/Llama-3.1-8B-Instruct-NVFP4 | NVFP4 |
| nvidia/Llama-3.3-70B-Instruct-FP4 | FP4 |
| nvidia/Llama-3.3-70B-Instruct-NVFP4 | NVFP4 |
| nvidia/Llama-4-Scout-17B-16E-Instruct-FP4 | FP4 |
| nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B-BF16 | BF16 |
| nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B-FP8 | FP8 |
| nvidia/NVIDIA-Nemotron-3-Super-120B-A12B-FP8 | FP8 |
| nvidia/NVIDIA-Nemotron-3-Super-120B-A12B-NVFP4 | NVFP4 |
| nvidia/Phi-4-multimodal-instruct-FP4 | FP4 |
| nvidia/Phi-4-multimodal-instruct-FP8 | FP8 |
| nvidia/Phi-4-multimodal-instruct-NVFP4 | NVFP4 |
| nvidia/Phi-4-reasoning-plus-FP4 | FP4 |
| nvidia/Phi-4-reasoning-plus-FP8 | FP8 |
| nvidia/Phi-4-reasoning-plus-NVFP4 | NVFP4 |
| nvidia/Qwen2.5-VL-7B-Instruct-NVFP4 | NVFP4 |
| nvidia/Qwen3-14B-FP4 | FP4 |
| nvidia/Qwen3-14B-NVFP4 | NVFP4 |
| nvidia/Qwen3-30B-A3B-FP4 | FP4 |
| nvidia/Qwen3-32B-FP4 | FP4 |
| nvidia/Qwen3-32B-NVFP4 | NVFP4 |
| nvidia/Qwen3-8B-FP4 | FP4 |
| nvidia/Qwen3-8B-FP8 | FP8 |
| openai/gpt-oss-120b | MXFP4 |
| openai/gpt-oss-20b | MXFP4 |
| Qwen/Qwen3-VL-Embedding-2B | Base |
| Qwen/Qwen3-VL-Reranker-2B | Base |
| Qwen/Qwen3-VL-Reranker-8B | Base |

### Ollama Models — TODO (run `ollama list` after starting Ollama)

---

## 8. Starting Runtimes

### Port Overview

| Runtime | Port | Deployment |
|---------|------|-----------|
| vLLM | 8001 | Docker, `--network host` |
| TRT-LLM | 8002 | Docker, `--network host` |
| SGLang | 8003 | Docker, `--network host` |
| Ollama | 11434 | System service |

**Spark uses `--network host`** (no port mapping like ProArt). Container port = host port.

### vLLM (manual, foreground)

```bash
source ~/.config/gepetto/secrets.env

docker run --rm -it \
  --gpus all --ipc=host \
  --ulimit memlock=-1 --ulimit stack=67108864 \
  --network host \
  -e HF_TOKEN=${HF_TOKEN} \
  -v ~/trtllm/hf-cache:/root/.cache/huggingface \
  nvcr.io/nvidia/vllm:26.03.post1-py3 \
  vllm serve nvidia/Qwen3-32B-NVFP4 \
    --port 8001 \
    --gpu-memory-utilization 0.85 \
    --max-model-len 32768 \
    --quantization modelopt \
    --dtype bfloat16 \
    --kv-cache-dtype fp8 \
    --trust-remote-code \
    --enable-auto-tool-choice \
    --tool-call-parser hermes
```

Uses `--rm -it` for live output. `Ctrl+C` to stop, container auto-removes.

### TRT-LLM (manual, foreground)

```bash
source ~/.config/gepetto/secrets.env

docker run --rm -it \
  --gpus all --ipc=host \
  --ulimit memlock=-1 --ulimit stack=67108864 \
  --network host \
  -e HF_TOKEN=${HF_TOKEN} \
  -v ~/trtllm/hf-cache:/root/.cache/huggingface \
  nvcr.io/nvidia/tensorrt-llm/release:1.3.0rc11 \
  bash -c '
    cat > /tmp/extra-llm-api-config.yml <<EOF
print_iter_log: false
kv_cache_config:
  dtype: "auto"
  free_gpu_memory_fraction: 0.9
cuda_graph_config:
  enable_padding: true
disable_overlap_scheduler: true
EOF
    trtllm-serve serve nvidia/Qwen3-32B-NVFP4 \
      --port 8002 \
      --max_batch_size 64 \
      --max_seq_len 32768 \
      --trust_remote_code \
      --config /tmp/extra-llm-api-config.yml
  '
```

### SGLang (manual, foreground)

```bash
source ~/.config/gepetto/secrets.env

docker run --rm -it \
  --gpus all --ipc=host \
  --ulimit memlock=-1 --ulimit stack=67108864 \
  --network host \
  -e HF_TOKEN=${HF_TOKEN} \
  -v ~/trtllm/hf-cache:/root/.cache/huggingface \
  nvcr.io/nvidia/sglang:26.03.post1-py3 \
  python -m sglang.launch_server \
    --model-path nvidia/Qwen3-32B-NVFP4 \
    --host 0.0.0.0 --port 8003 \
    --mem-fraction-static 0.85
```

### Ollama

```bash
# Start service
sudo systemctl start ollama

# Or manually
ollama serve

# Run a model
ollama run qwen2.5:32b "Hello"

# API access
curl http://localhost:11434/v1/models
```

### Health Checks

```bash
# Local (on Spark)
curl http://localhost:8001/v1/models       # vLLM
curl http://localhost:8002/v1/models       # TRT-LLM
curl http://localhost:8003/v1/models       # SGLang
curl http://localhost:11434/api/tags       # Ollama

# From Windows (over network)
curl http://192.168.50.151:8001/v1/models
```

---

## 9. Gepetto Profile Scripts

### Locations

| Path | Purpose |
|------|---------|
| `~/gepetto-spark/profiles/` | Source (Git) |
| `/opt/gepetto/profiles/` | Installed (executed by Agent) |

### Install (after changes)

```bash
cd ~/gepetto-spark
./profiles/install_profiles.sh
```

### Agent Specs (generated from S0 Registry)

```powershell
# On Windows
$env:PYTHONPATH = "D:\Lab"
.\Gepetto\venv\Scripts\python.exe -m Gepetto.EC.registry.admin generate-specs --output D:\Lab\Spark\agent\specs\
```

Deploy to Spark:

```bash
cd ~/gepetto-spark
git stash && git pull origin main && git stash pop
sudo systemctl restart spark-agent
```

---

## 10. Assessment Results (2026-04-16)

### vLLM 26.03.post1 + Qwen3-32B-NVFP4

| Metrik | Wert |
|--------|------|
| Score | 14/14 |
| FC | 3/3 (hermes Parser) |
| Verdict | **recommended** |
| TTFT | 272ms |
| Decode | 11.0 tok/s |
| Kontext-Stress | ✅ |

### TRT rc11 + Qwen3-32B-NVFP4

| Metrik | Wert |
|--------|------|
| Score | 10/11 (FC skipped) |
| Verdict | **conditional** (Chat/Reasoning only) |
| TTFT | 299ms |
| Decode | 8.3 tok/s |
| RES-3 | ❌ (max_num_tokens=8192 zu restriktiv) |
| Host-Binding | `--host 0.0.0.0` Pflicht |

### TRT rc11 + Llama-4-Scout-FP4

| Metrik | Wert |
|--------|------|
| Verdict | **blocked** |
| Problem | Hängt bei "Loading weights concurrently: 54%" |
| Ursache | MoE/SM121-Inkompatibilität, nicht vollständig gefixt in rc11 |
| Workaround | vLLM statt TRT für Scout |

### vLLM 26.03.post1 + Llama-4-Scout-FP4

| Metrik | Wert |
|--------|------|
| Score | 13/14 |
| FC | 2/3 (pythonic Parser, FC-2 Multi-Step fail) |
| Verdict | **conditional** |
| TTFT | 264ms |
| Decode | 19.0 tok/s |
| Kontext-Stress | ✅ |
| Voraussetzung | Chat-Template manuell mounten (nicht im Container) |

**Evaluation Summaries:** `Gepetto/Epoptis/assessment/summaries/` (4 Spark Summaries)

---

## 11. Known Issues

| Issue | Detail | Workaround |
|-------|--------|------------|
| Phi-4-reasoning-plus on vLLM | Garbage output, KV-cache fp8 scaling factors missing | Use TRT instead of vLLM |
| Llama-4-Scout MoE on TRT | Deadlock on rc7, hangs at 54% weight loading on rc11 | vLLM statt TRT für Scout. rc2 bleibt gepinnt für TRT. |
| `~/.cache/huggingface/` permission | Owner: root | Always prefix `HF_HOME=~/trtllm/hf-cache` |
| nvidia-smi memory | Shows "Not Supported" (UMA) | Expected. GPU util and processes work fine. |
| FP4 → NVFP4 duplicates | Separate HF repos, identical checkpoints | Remove old FP4 directories after validation |
| Ollama + Gemma 4 | Segfault on GB10 (Ollama 0.20.0) | Use vLLM only for Gemma 4 |
| GPT-OSS Tiktoken | `KeyError: 'o200k_base'` without mount | `-v ~/trtllm/tiktoken-cache:/tmp/tiktoken` + `-e TIKTOKEN_ENCODINGS_BASE=/tmp/tiktoken` |

---

## 12. Reference Links

| Resource | URL |
|----------|-----|
| NGC Container: vLLM | https://catalog.ngc.nvidia.com/orgs/nvidia/containers/vllm/tags |
| NGC Container: TRT-LLM | https://catalog.ngc.nvidia.com/orgs/nvidia/teams/tensorrt-llm/containers/release/tags |
| NGC Container: SGLang | https://catalog.ngc.nvidia.com/orgs/nvidia/containers/sglang |
| Playbooks GitHub | https://github.com/NVIDIA/dgx-spark-playbooks |
| vLLM Playbook (Web) | https://build.nvidia.com/spark/vllm |
| TRT-LLM Playbook (Web) | https://build.nvidia.com/spark/trt-llm |
| SGLang Playbook (Web) | https://build.nvidia.com/spark/sglang |
| NVFP4 Quantization | https://build.nvidia.com/spark/nvfp4-quantization |
| NVFP4 Blog | https://developer.nvidia.com/blog/introducing-nvfp4-for-efficient-and-accurate-low-precision-inference/ |
| DGX Spark User Guide | https://docs.nvidia.com/dgx/dgx-spark/ |
| NGC Docs | https://docs.nvidia.com/dgx/dgx-spark/ngc.html |
| TRT-LLM Release Notes | https://nvidia.github.io/TensorRT-LLM/release-notes.html |
| Gemma 4 on Spark | https://developer.nvidia.com/blog/bringing-ai-closer-to-the-edge-and-on-device-with-gemma-4/ |
