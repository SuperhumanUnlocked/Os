# FACT SHEET — ProArt P16 Runtime

**Version:** v1.1.0
**Date:** 2026-04-16
**Component:** ProArt Runtime Environment
**Audience:** LLMs + Mirko

---

## 1. Hardware

| Property | Value |
|----------|-------|
| Device | ASUS ProArt P16 (Laptop) |
| CPU | x86_64 |
| RAM | 64 GB |
| GPU | NVIDIA GeForce RTX 5090 Laptop GPU |
| VRAM | 24463 MiB (24 GB) |
| GPU Arch | SM_120 (Blackwell) |
| CUDA | 13.2 |
| Driver | 595.79 |
| OS | Windows |
| Role (Phase 4.1–4.2) | Independent compute node |
| Role (Phase 4.3) | Executor — tool calling, data retrieval |
| Network | localhost (127.0.0.1) |

**Model Constraint:** 24 GB VRAM → ~14B FP16, ~24B NVFP4 at 32k context.

**Display Driver VRAM Reserve:** ~1.4 GiB reserved by display driver. Effective usable VRAM for LLMs: ~23 GB.

---

## 2. Software Stack

| Component | Version | Location | Install Method |
|-----------|---------|----------|----------------|
| WSL2 + Ubuntu | 24.04, WSL 2.6.3 | Windows | `wsl --install -d Ubuntu-24.04` (PowerShell Admin) |
| Docker Engine | 29.4.0 | In WSL2 | `curl -fsSL https://get.docker.com \| sh` |
| NVIDIA Container Toolkit | Latest | In WSL2 | `apt-get install nvidia-container-toolkit` + `sudo nvidia-ctk runtime configure --runtime=docker` |
| Ollama | 0.20.7 | Windows nativ | OllamaSetup.exe von ollama.com |
| HuggingFace CLI | Latest | Gepetto venv | `D:\Lab\Gepetto\venv\Scripts\pip.exe install huggingface_hub` |

### WSL2 Config (`C:\Users\mirko\.wslconfig`)

```ini
networkingMode=mirrored
memory=32GB
swap=8GB
```

**Mirrored Networking:** Container-Ports sind direkt via `localhost` von Windows erreichbar. Kein Port-Forwarding nötig.

### Environment Variables (Windows, persistent)

| Variable | Value | Note |
|----------|-------|------|
| `HF_HOME` | `D:\LLM\huggingface` | HuggingFace Cache |
| `OLLAMA_MODELS` | `D:\LLM\Ollama` | Ollama Model Store |
| `HF_TOKEN` | Muss pro Terminal neu gesetzt werden | Bekanntes Issue |

```powershell
# HF_TOKEN setzen (in jedem neuen PowerShell-Terminal nötig)
$env:HF_TOKEN = Get-Content "C:\Users\mirko\.cache\huggingface\token"
```

---

## 3. Storage Layout

```
D:\LLM\
├── huggingface\         ← HF-Modelle (Safetensors, NVFP4, FP8)
│   └── hub\                Genutzt von vLLM + SGLang via Docker-Mount
├── Ollama\              ← Ollama-eigene Struktur (blobs + manifests)
├── tensorrt\            ← TRT-LLM kompilierte Engines (noch leer)
└── docker\              ← Docker-Volumes (optional)
```

Docker-Mount-Pfad: `-v /mnt/d/LLM/huggingface:/root/.cache/huggingface`

---

## 4. Runtimes

### Port-Übersicht

| Runtime | Port (Windows) | Port (Container) | Deployment |
|---------|---------------|-------------------|------------|
| vLLM | 8001 | 8000 | WSL2 + Docker |
| TRT-LLM | 8002 | 8000 | WSL2 + Docker |
| SGLang | 8003 | 30000 | WSL2 + Docker |
| Ollama | 11434 | 11434 (nativ) | Windows nativ |

**Constraint:** Nur EINE GPU-Runtime gleichzeitig. 24 GB VRAM reicht nicht für parallele Modelle.

### 4a. vLLM (Primary Runtime)

**Container:** `nvcr.io/nvidia/vllm:26.02-py3` (vLLM 0.15.1), `nvcr.io/nvidia/vllm:26.03.post1-py3` (vLLM 0.17.1)
**Status:** ✅ Verified, Default Runtime für ProArt

**Container-Auswahl:** 26.02 für Qwen3 (verified). 26.03.post1 für Mistral-Small-3.2 (benötigt neueren Container).

```bash
# Start (Foreground — für Tests)
wsl -d Ubuntu-24.04
docker run --rm --gpus all --ipc=host \
  -v /mnt/d/LLM/huggingface:/root/.cache/huggingface \
  -p 8001:8000 \
  nvcr.io/nvidia/vllm:26.02-py3 \
  python -m vllm.entrypoints.openai.api_server \
    --model RedHatAI/Qwen3-14B-NVFP4 \
    --host 0.0.0.0 --port 8000 \
    --gpu-memory-utilization 0.90 \
    --max-model-len 32768 \
    --enable-auto-tool-choice \
    --tool-call-parser hermes
```

```powershell
# Start (Detached — für Agent1-Betrieb)
wsl -d Ubuntu-24.04 -- docker run -d --name vllm_proart --gpus all --ipc=host -v /mnt/d/LLM/huggingface:/root/.cache/huggingface -p 8001:8000 nvcr.io/nvidia/vllm:26.02-py3 python -m vllm.entrypoints.openai.api_server --model RedHatAI/Qwen3-14B-NVFP4 --host 0.0.0.0 --port 8000 --gpu-memory-utilization 0.90 --max-model-len 32768 --enable-auto-tool-choice --tool-call-parser hermes
```

```powershell
# Status / Logs / Stop / Remove (von Windows)
wsl -d Ubuntu-24.04 -- docker inspect --format "{{.State.Running}}" vllm_proart
wsl -d Ubuntu-24.04 -- docker logs --tail 20 vllm_proart
wsl -d Ubuntu-24.04 -- docker stop vllm_proart
wsl -d Ubuntu-24.04 -- docker rm vllm_proart
```

```powershell
# Health Check (von Windows)
curl http://localhost:8001/v1/models
```

**Stoppen (Foreground):** `Ctrl+C` im WSL2-Terminal. Mit `--rm` wird Container automatisch entfernt.

#### Mistral-Small-3.2-24B (conditional, benötigt 26.03.post1)

```bash
wsl -d Ubuntu-24.04
docker run --rm --gpus all --ipc=host \
  -v /mnt/d/LLM/huggingface:/root/.cache/huggingface \
  -p 8001:8000 \
  nvcr.io/nvidia/vllm:26.03.post1-py3 \
  vllm serve RedHatAI/Mistral-Small-3.2-24B-Instruct-2506-NVFP4 \
    --host 0.0.0.0 --port 8000 \
    --gpu-memory-utilization 0.90 \
    --max-model-len 32768 \
    --tokenizer_mode mistral \
    --enable-auto-tool-choice \
    --tool-call-parser mistral \
    --limit-mm-per-prompt '{"image": 0}'
```

**Hinweis:** `--limit-mm-per-prompt '{"image": 0}'` ist Pflicht — ohne diesen Flag crasht der PixtralProcessor.

**Bekannte Probleme:**

| Problem | Detail | Workaround |
|---------|--------|------------|
| `gpu-memory-utilization 0.95` → OOM | Display Driver reserviert ~1.4 GiB | `0.90` verwenden |
| Parser `qwen3_xml` broken | Tool Calls landen in Content statt in message.tool_calls | `hermes` Parser verwenden |
| Mistral-Small-3.2 PixtralProcessor crash | Vision-Encoder-Init crasht auf 26.02 UND 26.03.post1 | `--limit-mm-per-prompt '{"image": 0}'` |
| Mistral-Small-3.2 auf 26.02 | Kein Workaround möglich, nur 26.03.post1 | Container upgraden |
| WSL2 `pin_memory=False` Warning | Automatisch, leichter Performance-Impact | Ignorieren |

### 4b. TRT-LLM (P1, nicht validiert)

**Container:** `nvcr.io/nvidia/tensorrt-llm/release:1.3.0rc11`
**Status:** ⏳ Container gepullt, Spike D ausstehend

```bash
wsl -d Ubuntu-24.04
docker run --rm -it --gpus all --ipc=host \
  --ulimit memlock=-1 --ulimit stack=67108864 \
  -v /mnt/d/LLM/huggingface:/root/.cache/huggingface \
  -v /mnt/d/LLM/tensorrt:/workspace/engines \
  -p 8002:8000 \
  nvcr.io/nvidia/tensorrt-llm/release:1.3.0rc11

# Innerhalb des Containers:
trtllm-serve nvidia/Qwen3-14B-NVFP4 --host 0.0.0.0 --port 8000
```

**Hinweis:** Kompiliert beim ersten Start eine Engine für SM_120. Dauert mehrere Minuten.

### 4c. SGLang (P1, nicht validiert)

**Container:** `lmsysorg/sglang:latest`
**Status:** ⏳ Container gepullt, Spike E ausstehend

```bash
wsl -d Ubuntu-24.04
docker run --rm --gpus all --ipc=host \
  -v /mnt/d/LLM/huggingface:/root/.cache/huggingface \
  -p 8003:30000 \
  lmsysorg/sglang:latest \
  python -m sglang.launch_server \
    --model-path RedHatAI/Qwen3-14B-NVFP4 \
    --host 0.0.0.0 --port 30000 \
    --mem-fraction-static 0.92
```

### 4d. Ollama (Chat Runtime)

**Version:** 0.20.7 (Windows nativ)
**Status:** ✅ GPU funktioniert, FC-schwach (Assessment: 10-11/14)

```powershell
# Modelle
ollama list
ollama run qwen3:8b "Hallo"
ollama run qwen3:14b "Hallo"

# API
curl http://localhost:11434/v1/models

# Stoppen
taskkill /IM ollama.exe /F
```

**Einschränkungen:**

| Einschränkung | Detail |
|---------------|--------|
| FC unzuverlässig | FC-2/FC-4 scheitern — nativer FC-Mechanismus schwächer als vLLM hermes |
| Default num_ctx=2048 | Context Stress scheitert ohne explizites Override |
| Kein Executor-Kandidat | Nur als Chat-Runtime brauchbar |

---

## 5. Models

### Installierte HuggingFace-Modelle (9x, 97.5 GB)

```powershell
# Token setzen
$env:HF_TOKEN = Get-Content "C:\Users\mirko\.cache\huggingface\token"

# P0: vLLM-Modelle (RedHatAI = LLM Compressor Format)
D:\Lab\Gepetto\venv\Scripts\hf.exe download RedHatAI/Qwen3-14B-NVFP4
D:\Lab\Gepetto\venv\Scripts\hf.exe download nvidia/Qwen3-8B-NVFP4
D:\Lab\Gepetto\venv\Scripts\hf.exe download RedHatAI/Mistral-Small-3.2-24B-Instruct-2506-NVFP4 --include "*.safetensors" --include "*.json" --include "*.jinja" --include "*.txt" --include "tokenizer*"

# P1: TRT-LLM-Modelle (nvidia/ = ModelOpt Format)
D:\Lab\Gepetto\venv\Scripts\hf.exe download nvidia/Qwen3-14B-NVFP4

# P1: Weitere
D:\Lab\Gepetto\venv\Scripts\hf.exe download nvidia/Llama-3.1-8B-Instruct-FP8
D:\Lab\Gepetto\venv\Scripts\hf.exe download nvidia/Llama-3.1-8B-Instruct-NVFP4
D:\Lab\Gepetto\venv\Scripts\hf.exe download deepcogito/cogito-v1-preview-llama-8B
D:\Lab\Gepetto\venv\Scripts\hf.exe download microsoft/Phi-4-mini-instruct
D:\Lab\Gepetto\venv\Scripts\hf.exe download tiiuae/Falcon3-7B-Instruct
```

**NVFP4-Varianten:** `RedHatAI/` → vLLM (LLM Compressor). `nvidia/` → TRT-LLM (ModelOpt).
**Mistral:** Download mit `--include` Filter wegen Pipe-Zeichen (`|`) im Dateinamen.
**Resume:** `hf download` setzt bei Abbruch automatisch fort.
**Cache prüfen:** `D:\Lab\Gepetto\venv\Scripts\hf.exe cache list`

### Installierte Ollama-Modelle

```powershell
ollama pull qwen3:8b
ollama pull qwen3:14b
```

### NGC Container Login (einmalig)

```bash
# In WSL2
docker login nvcr.io
# Username: $oauthtoken
# Password: <NGC API Key>
# Account: https://ngc.nvidia.com/signup
# API Key: https://ngc.nvidia.com/setup/api-key
```

---

## 6. Assessment-Ergebnisse (Spike-verifiziert)

### Default Stack: vLLM + Qwen3-14B-NVFP4 + hermes Parser

| Metrik | Wert |
|--------|------|
| Assessment Score | 14/14 |
| FC Score | 3/3 |
| Verdict | **recommended** |
| TTFT (short) | ~21s (Think-Block-Overhead) |
| TTFT Tool-Schema Overhead | ~79ms (vernachlässigbar) |
| Decode | ~47.7 tok/s |
| VRAM | 22972/24463 MiB (93.9%) |
| Max Context mit Tools | ~31k Tokens nutzbar |
| VRAM unter Last | Stabil, kein Drift (vLLM pre-alloc) |
| FC bei hohem Kontext | ✅ funktioniert bei 25k+ |

### Vergleich aller getesteten Kombinationen

| | vLLM Qwen3-14B | vLLM Mistral-3.2 | Ollama 14B | Ollama 8B |
|--|---------------|-------------------|-----------|----------|
| Score | 14/14 | 13/14 | 10/14 | 11/14 |
| FC | 3/3 | 2/3 | 1/3 | 1/3 |
| FC-4 (Halluz.) | ✅ | ❌ | ❌ | ❌ |
| Verdict | **recommended** | conditional | conditional | conditional |
| Decode | 47.7 tok/s | 33.7 tok/s | — | — |
| VRAM | 93.9% | 92.1% | 58.4% | 40.6% |
| TTFT | ~21s | ~21.5s | ~4.7s | ~3.3s |
| Container | 26.02-py3 | 26.03.post1-py3 | nativ | nativ |
| Parser | hermes | mistral | ollama-native | ollama-native |

**Evaluation Summaries:** `Gepetto/Epoptis/assessment/summaries/` (4 Summaries)

---

## 7. Agent1 Process Model (Spike G verified)

Agent1 steuert Docker-Container in WSL2 von Windows aus via `subprocess`:

```python
# Command-Array für subprocess.run / subprocess.Popen
cmd = ["wsl", "-d", "Ubuntu-24.04", "--", "docker", "run", "-d", ...]
cmd = ["wsl", "-d", "Ubuntu-24.04", "--", "docker", "stop", container_name]
cmd = ["wsl", "-d", "Ubuntu-24.04", "--", "docker", "rm", container_name]
cmd = ["wsl", "-d", "Ubuntu-24.04", "--", "docker", "inspect", "--format", "{{.State.Running}}", container_name]
cmd = ["wsl", "-d", "Ubuntu-24.04", "--", "docker", "logs", "--tail", "20", container_name]
```

**Betriebsmodi:**
- **Agent-Betrieb:** `docker run -d` (detached) + Polling via inspect/logs
- **Tests/Assessment:** Foreground (kein `-d`), Live-Output im Terminal

**Verifiziert:** Start, Inspect, Logs, Health-Check, Stop, Remove, Zombie-Check — alle sauber.

---

## 8. Troubleshooting

| Problem | Lösung |
|---------|--------|
| `401 Unauthorized` bei NGC Pull | `docker login nvcr.io` mit `$oauthtoken` + NGC API Key |
| Docker sieht keine GPU | `sudo systemctl restart docker` in WSL2 |
| vLLM OOM | `--gpu-memory-utilization 0.90` (nicht 0.95!) |
| Parser `qwen3_xml` broken | `--tool-call-parser hermes` verwenden |
| HF Token nicht erkannt | `$env:HF_TOKEN = Get-Content "C:\Users\mirko\.cache\huggingface\token"` |
| WSL2 Netzwerk tot | `wsl --shutdown` in PowerShell, dann neu starten |
| Ollama GPU nicht erkannt | Ollama neustarten, NVIDIA Treiber prüfen |
| Pipe-Zeichen im Dateinamen (Mistral) | Download mit `--include` Filter |
| Ollama Context Stress fail | Ollama default num_ctx=2048, müsste explizit überschrieben werden |
