# FACT SHEET — DGX Spark Runtime

**Version:** v1.0.0
**Date:** 2026-04-17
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

### Secrets

```bash
# MUST be loaded in EVERY new session
source ~/.config/gepetto/secrets.env
echo $HF_TOKEN  # Verify
```

### Ollama systemd Override

Ollama bindet per Default auf `127.0.0.1`. Für Netzwerkzugriff (Gepetto UI auf Windows) muss `OLLAMA_HOST=0.0.0.0` gesetzt sein:

```bash
# Override prüfen
cat /etc/systemd/system/ollama.service.d/override.conf

# Falls fehlend:
sudo systemctl edit ollama
# Einfügen:
# [Service]
# Environment="OLLAMA_HOST=0.0.0.0"

sudo systemctl daemon-reload
sudo systemctl restart ollama
ss -tlnp | grep 11434   # Muss *:11434 zeigen, nicht 127.0.0.1:11434
```

**Achtung:** Ollama-Upgrades können den Override zurücksetzen. Nach jedem Upgrade prüfen!

---

## 3. Storage Layout

```
~/trtllm/
├── hf-cache/                ← HuggingFace Cache (ALL models — vLLM + TRT + SGLang)
│   └── hub/                    758 GB+, 34 models
├── tiktoken-cache/          ← Tiktoken Encodings (for GPT-OSS models)
├── tokenizers/              ← Custom Tokenizers
└── models/                  ← TRT compiled engines

~/.cache/huggingface/        ← Legacy (owner: root, 9.1 GB, 1 model)
                                DO NOT use for new downloads!

/usr/share/ollama/.ollama/   ← Ollama models (owner: ollama)
```

**Important:** `~/.cache/huggingface/` is owned by `root`. Always prefix with `HF_HOME=~/trtllm/hf-cache`!

---

## 4. Container Inventory

### Active Containers (2026-04-17)

| Container | Version | Profiles | Purpose |
|-----------|---------|----------|---------|
| `nvcr.io/nvidia/vllm:26.03.post1-py3` | vLLM 0.17.1 | 10 vLLM-Profile | Standard vLLM Runtime |
| `vllm/vllm-openai:gemma4-cu130` | custom | Gemma-4-Modelle | Gemma 4 (eigener Container, NGC erkennt gemma4 nicht) |
| `nvcr.io/nvidia/tensorrt-llm/release:1.3.0rc11` | rc11 | 5 TRT-Profile | Standard TRT Runtime |
| `nvcr.io/nvidia/tensorrt-llm/release:1.3.0rc2` | rc2 | 1 Profil (Scout) | Gepinnt — rc7/rc11 blockiert für Scout MoE |

### Retained Containers

| Container | Reason |
|-----------|--------|
| `nvcr.io/nvidia/tensorrt-llm/release:1.2.0` | Official Release (12.03.26), Fallback |
| `nvcr.io/nvidia/vllm:26.02-py3` | Vorerst behalten |
| `nvcr.io/nvidia/sglang:26.03.post1-py3` | Gepullt, nicht getestet |

### NGC Container Registry

| Runtime | NGC Catalog URL |
|---------|----------------|
| vLLM | https://catalog.ngc.nvidia.com/orgs/nvidia/containers/vllm/tags |
| TRT-LLM | https://catalog.ngc.nvidia.com/orgs/nvidia/teams/tensorrt-llm/containers/release/tags |
| SGLang | https://catalog.ngc.nvidia.com/orgs/nvidia/containers/sglang |

### Pull Commands

```bash
source ~/.config/gepetto/secrets.env

# NGC Login (one-time)
docker login nvcr.io
# Username: $oauthtoken
# Password: <NGC API Key>

# Standard containers
docker pull nvcr.io/nvidia/vllm:26.03.post1-py3
docker pull nvcr.io/nvidia/tensorrt-llm/release:1.3.0rc11
docker pull nvcr.io/nvidia/sglang:26.03.post1-py3

# Gemma 4 (separater Container, nicht NGC)
docker pull vllm/vllm-openai:gemma4-cu130
```

---

## 5. NVIDIA Playbooks

| Source | URL |
|--------|-----|
| GitHub Repo | https://github.com/NVIDIA/dgx-spark-playbooks |
| vLLM Playbook | https://build.nvidia.com/spark/vllm |
| TRT-LLM Playbook | https://build.nvidia.com/spark/trt-llm |
| SGLang Playbook | https://build.nvidia.com/spark/sglang |

Local copies: `~/dgx-spark-playbooks/` (Spark), `D:\Lab\workspace\Spark Playbooks\` (Windows, gitignored)

```bash
cd ~/dgx-spark-playbooks && git pull origin main
```

---

## 6. Downloading Models

```bash
source ~/gepetto-spark/venv/bin/activate
source ~/.config/gepetto/secrets.env

# Download
HF_HOME=~/trtllm/hf-cache hf download nvidia/Qwen3-32B-NVFP4

# Check cache
ls -1d ~/trtllm/hf-cache/hub/models--* | while read d; do
  basename "$d" | sed 's/^models--//; s/--/\//g'
done
```

**NVFP4 vs FP4:** NVIDIA renamed FP4→NVFP4. Identical checkpoints, new branding. Use NVFP4 for new downloads. Separate HF repos — old FP4 directories can be removed after validation.

**Phi-4-reasoning-plus:** FP4 variant is **TRT-only**. vLLM requires FP8 or NVFP4. NVIDIA Playbook bestätigt.

---

## 7. Model Inventory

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

### Ollama Models

| Model | Size | Note |
|-------|------|------|
| qwen2.5:32b | 20 GB | ✅ Chat |
| qwen2.5:72b-instruct | 47 GB | ✅ Chat |
| deepseek-r1:32b | 20 GB | ✅ Reasoning |
| deepseek-r1:70b | 43 GB | ✅ Reasoning |
| qwen3-coder:30b | 19 GB | ✅ Code |
| deepseek-coder-v2:16b | 9 GB | ✅ Code |

---

## 8. Starting Runtimes

### Port Overview

| Runtime | Port | Deployment |
|---------|------|-----------|
| vLLM | 8001 | Docker, `--network host` |
| TRT-LLM | 8002 | Docker, `--network host` |
| SGLang | 8003 | Docker, `--network host` |
| Ollama | 11434 | System service |

### vLLM — Standard (Qwen3-32B)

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

### vLLM — Gemma 4 (eigener Container)

```bash
source ~/.config/gepetto/secrets.env

docker run --rm -it \
  --gpus all --ipc=host \
  --ulimit memlock=-1 --ulimit stack=67108864 \
  --network host \
  -e HF_TOKEN=${HF_TOKEN} \
  -v ~/trtllm/hf-cache:/root/.cache/huggingface \
  vllm/vllm-openai:gemma4-cu130 \
  --model nvidia/Gemma-4-31B-IT-NVFP4 \
  --port 8001 \
  --gpu-memory-utilization 0.85 \
  --max-model-len 32768 \
  --trust-remote-code \
  --enable-auto-tool-choice \
  --tool-call-parser gemma4
```

**Hinweis:** Anderer Entrypoint als NGC-Container — kein `vllm serve`, direkt `--model` als Argument.

### TRT-LLM (Qwen3-32B)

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
      --host 0.0.0.0 \
      --port 8002 \
      --max_batch_size 64 \
      --max_seq_len 32768 \
      --trust_remote_code \
      --config /tmp/extra-llm-api-config.yml
  '
```

### Ollama

```bash
sudo systemctl start ollama
ollama run qwen2.5:32b "Hello"
curl http://localhost:11434/v1/models
```

### Health Checks

```bash
curl http://localhost:8001/v1/models       # vLLM
curl http://localhost:8002/v1/models       # TRT-LLM
curl http://localhost:11434/api/tags       # Ollama

# From Windows
curl http://192.168.50.151:8001/v1/models
```

---

## 9. Gepetto Profile Scripts

| Path | Purpose |
|------|---------|
| `~/gepetto-spark/profiles/` | Source (Git) |
| `/opt/gepetto/profiles/` | Installed (executed by Agent) |

```bash
# Install after changes
cd ~/gepetto-spark
./profiles/install_profiles.sh
```

Agent Specs regenerieren (von Windows):

```powershell
$env:PYTHONPATH = "D:\Lab"
.\Gepetto\venv\Scripts\python.exe -m Gepetto.EC.registry.admin generate-specs --output D:\Lab\Spark\agent\specs\
```

---

## 10. Assessment Results

### vLLM + Qwen3-32B-NVFP4 (hermes) — **recommended**

| Metrik | Wert |
|--------|------|
| Score | **14/14** |
| FC | 3/3 |
| TTFT | 272ms |
| Decode | 11.0 tok/s |

### vLLM + Gemma-4-31B-IT-NVFP4 (gemma4) — **conditional**

| Metrik | Wert |
|--------|------|
| Score | 13/14 |
| FC | 2/3 (FC-4 fail: Halluzination) |
| TTFT | 338ms |
| Decode | 7.0 tok/s |
| Container | `vllm/vllm-openai:gemma4-cu130` (nicht NGC) |

### vLLM + Llama-4-Scout-FP4 (pythonic) — **conditional**

| Metrik | Wert |
|--------|------|
| Score | 13/14 |
| FC | 2/3 (FC-2 Multi-Step fail) |
| TTFT | 264ms |
| Decode | 19.0 tok/s |
| Voraussetzung | Manuelles Chat-Template (`~/tool_chat_template_llama4_pythonic.jinja`) |

### TRT rc11 + Qwen3-32B-NVFP4 — **conditional**

| Metrik | Wert |
|--------|------|
| Score | 10/11 (FC skipped) |
| TTFT | 299ms |
| Decode | 8.3 tok/s |
| Note | Kein FC-Support. `--host 0.0.0.0` Pflicht. |

### TRT + Llama-4-Scout-FP4 — **blocked**

Hängt bei 54% Weight-Loading auf rc11. Gepinnt auf rc2. vLLM als Alternative verwenden.

**Summaries:** `Gepetto/Epoptis/assessment/summaries/` (5 Spark Summaries)

---

## 11. Known Issues

| Issue | Detail | Workaround |
|-------|--------|------------|
| Gemma 4 auf NGC vLLM | `gemma4` Architektur nicht erkannt (transformers zu alt) | Eigenen Container verwenden: `vllm/vllm-openai:gemma4-cu130` |
| Phi-4-reasoning-plus FP4 auf vLLM | FP4 ist TRT-only. Garbage/Hänger auf vLLM. | NVFP4 oder FP8 für vLLM verwenden (Playbook bestätigt) |
| Phi-4-reasoning-plus Timeout | 17+ Min Reasoning für einfache Fragen (vLLM + TRT) | `max_tokens` begrenzen (1024–2048). Details in BL-019. |
| GPT-OSS `reasoning` Feld | Warmup erkennt `reasoning` nicht (nur `reasoning_content`) | Gefixt in `_health.py` (Chat 4) |
| GPT-OSS-120B Context | Agent Spec erlaubt max 16384, UI-Slider sendet 32768 | Slider manuell setzen. Details in BL-025. |
| Llama-4-Scout MoE auf TRT | rc7 Deadlock, rc11 hängt bei 54% Weight-Loading | rc2 gepinnt für Scout TRT. vLLM als Alternative. |
| Ollama Host-Binding | Upgrades setzen auf 127.0.0.1 zurück | systemd Override: `OLLAMA_HOST=0.0.0.0` |
| `~/.cache/huggingface/` | Owner: root | `HF_HOME=~/trtllm/hf-cache` immer setzen |
| nvidia-smi memory | "Not Supported" (UMA) | Erwartet. GPU util und processes funktionieren. |
| GPT-OSS Tiktoken | `KeyError: 'o200k_base'` ohne Mount | `-v ~/trtllm/tiktoken-cache:/tmp/tiktoken` + `-e TIKTOKEN_ENCODINGS_BASE=/tmp/tiktoken` |
| Ollama + Gemma 4 | Segfault auf GB10 (Ollama 0.20.0) | Nur vLLM für Gemma 4 |
| FP4/NVFP4 Duplikate | Separate HF-Repos, identische Checkpoints | FP4-Directories nach Migration löschen |

---

## 12. Reference Links

| Resource | URL |
|----------|-----|
| NGC: vLLM | https://catalog.ngc.nvidia.com/orgs/nvidia/containers/vllm/tags |
| NGC: TRT-LLM | https://catalog.ngc.nvidia.com/orgs/nvidia/teams/tensorrt-llm/containers/release/tags |
| NGC: SGLang | https://catalog.ngc.nvidia.com/orgs/nvidia/containers/sglang |
| Playbooks GitHub | https://github.com/NVIDIA/dgx-spark-playbooks |
| vLLM Playbook | https://build.nvidia.com/spark/vllm |
| TRT-LLM Playbook | https://build.nvidia.com/spark/trt-llm |
| NVFP4 Blog | https://developer.nvidia.com/blog/introducing-nvfp4-for-efficient-and-accurate-low-precision-inference/ |
| DGX Spark User Guide | https://docs.nvidia.com/dgx/dgx-spark/ |
| Gemma 4 on Spark | https://developer.nvidia.com/blog/bringing-ai-closer-to-the-edge-and-on-device-with-gemma-4/ |