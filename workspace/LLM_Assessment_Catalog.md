# LLM Assessment Catalog — Cross-Device Evaluation Results

**Version:** v1.1.0
**Date:** 2026-04-17
**Component:** Epoptis.Assessment
**Audience:** LLMs + Mirko
**Source Data:** `Gepetto/Epoptis/assessment/summaries/` (12 JSON Summaries)

---

## 1. Gesamtübersicht

### ProArt P16 (RTX 5090, 24 GB VRAM, x86_64)

| Modell | Params | Quant | Runtime | Container | Parser | Score | FC | Decode | TTFT | VRAM | Verdict |
|--------|--------|-------|---------|-----------|--------|-------|-----|--------|------|------|---------|
| **Qwen3-14B-NVFP4** | 14B | NVFP4 | vLLM | 26.02-py3 | hermes | **14/14** | **3/3** | 47.7 tok/s | ~21s | 93.9% | **recommended** |
| Mistral-Small-3.2-24B-NVFP4 | 24B | NVFP4 | vLLM | 26.03.post1 | mistral | 13/14 | 2/3 | 33.7 tok/s | ~21.5s | 92.1% | conditional |
| Cogito-v1-llama-8B | 8B | FP16 | vLLM | 26.03.post1 | llama3_json | 11/14 | 0/3 | 40.0 tok/s | ~21.5s | 90.8% | rejected |
| Ollama Qwen3-8B | 8B | GGUF | Ollama | 0.20.7 | native | 11/14 | 1/3 | — | ~3.3s | 40.6% | conditional |
| Ollama Qwen3-14B | 14B | GGUF | Ollama | 0.20.7 | native | 10/14 | 1/3 | — | ~4.7s | 58.4% | conditional |
| Falcon3-7B-Instruct | 7B | FP16 | vLLM | 26.03.post1 | hermes | Preflight fail | 0/3 | — | — | — | rejected |
| Phi-4-mini-instruct | 3.8B | FP16 | vLLM | 26.03.post1 | phi4_mini_json | Preflight fail | 0/3 | — | — | — | rejected |

### DGX Spark (GB10, 128 GB UMA, ARM64)

| Modell | Params | Quant | Runtime | Container | Parser | Score | FC | Decode | TTFT | Verdict |
|--------|--------|-------|---------|-----------|--------|-------|-----|--------|------|---------|
| **Qwen3-32B-NVFP4** | 32B | NVFP4 | vLLM | 26.03.post1 | hermes | **14/14** | **3/3** | 11.0 tok/s | 272ms | **recommended** |
| Qwen3-32B-NVFP4 | 32B | NVFP4 | TRT | rc11 | n/a | 10/11 | n/a | 8.3 tok/s | 299ms | conditional |
| **Gemma-4-31B-IT-NVFP4** | 31B | NVFP4 | vLLM | gemma4-cu130 | gemma4 | **13/14** | **2/3** | 7.0 tok/s | 338ms | **conditional** |
| Llama-4-Scout-FP4 | 17B×16E | FP4 | vLLM | 26.03.post1 | pythonic | 13/14 | 2/3 | 19.0 tok/s | 264ms | conditional |
| Llama-4-Scout-FP4 | 17B×16E | FP4 | TRT | rc11 | n/a | — | — | — | — | blocked |

---

## 2. Verdict-Definitionen

| Verdict | Bedeutung |
|---------|-----------|
| **recommended** | FC-tauglich, alle Tests bestanden, produktionsreif |
| **conditional** | Teilweise brauchbar (z.B. Chat-only, FC-Schwächen, Workarounds nötig) |
| **rejected** | FC-untauglich, kein Mehrwert gegenüber besseren Alternativen |
| **blocked** | Technisches Problem verhindert Start/Betrieb |

---

## 3. Parser-Kompatibilitätsmatrix

| Modell-Familie | Empfohlener Parser | Alternativen | Status | Anmerkung |
|---------------|-------------------|-------------|--------|-----------|
| Qwen3 | `hermes` | — | ✅ verified | `qwen3_xml` broken in vLLM 0.15.1 + 0.17.1 |
| Mistral-Small-3.2 | `mistral` | — | ✅ verified | Zusätzlich `--tokenizer_mode mistral` Pflicht |
| Llama 4 (Scout/Maverick) | `llama4_pythonic` | `pythonic` | ⚠️ eingeschränkt | `llama4_pythonic` nicht in vLLM 0.17.1. `pythonic` funktioniert, aber FC-2 (Multi-Step) scheitert. Braucht manuelles Chat-Template. |
| Llama 3 (Cogito etc.) | `llama3_json` | `hermes` | ❌ FC scheitert | Beide Parser getestet, kein FC. Modell-Limitation, nicht Parser-Problem. |
| Falcon3 | `hermes` (kein eigener) | — | ❌ kein FC | Kein bekannter vLLM FC-Parser für Falcon3 |
| Phi-4-mini | `phi4_mini_json` | `hermes` | ❌ kein FC | Beide Parser getestet. 3.8B zu klein für zuverlässiges FC. |
| Gemma 4 | `gemma4` | — | ✅ verified (gemma4-cu130) | Eigenes Token-Protokoll (`<\|tool_call>`). Parser nur im `vllm/vllm-openai:gemma4-cu130` Container, nicht in NGC 26.03.post1. FC-4 (Halluzinationsresistenz) scheitert. |

---

## 4. Container-Kompatibilität

### ProArt (x86_64)

| Container | vLLM Version | Qwen3 | Mistral-3.2 | Cogito | Falcon3 | Phi-4-mini |
|-----------|-------------|-------|-------------|--------|---------|------------|
| vLLM 26.02-py3 | 0.15.1 | ✅ | ❌ PixtralProcessor crash | nicht getestet | nicht getestet | nicht getestet |
| vLLM 26.03.post1-py3 | 0.17.1 | nicht getestet | ✅ (mit Workaround) | ✅ | ✅ | ✅ |

### Spark (ARM64)

| Container | Version | Qwen3-32B | Scout-FP4 | Gemma-4-31B |
|-----------|---------|-----------|-----------|-------------|
| vLLM 26.03.post1-py3 | 0.17.1 | ✅ 14/14 | ✅ 13/14 (mit Template) | ❌ gemma4 Architektur nicht erkannt |
| vllm-openai:gemma4-cu130 | custom | nicht getestet | nicht getestet | ✅ 13/14 (gemma4 Parser) |
| TRT rc11 | — | ✅ 10/11 | ❌ blocked (Weight-Loading) | nicht getestet |

---

## 5. Modell-Besonderheiten / Known Issues

### Mistral-Small-3.2-24B

- **Vision-Language-Modell** (`Mistral3ForConditionalGeneration`) — nicht reines Text-Modell
- PixtralProcessor crasht bei Tokenizer-Init: `AssertionError: Expected to decode 1 token, got 3`
- **Workaround:** `--limit-mm-per-prompt '{"image": 0}'` deaktiviert Vision-Encoder
- Funktioniert **nur** auf vLLM 26.03.post1 (nicht auf 26.02)
- FC-4 (Halluzinationsresistenz) scheitert — erfindet Antworten statt ehrlich zu negieren
- 29% langsamer als Qwen3-14B beim Decode (33.7 vs 47.7 tok/s)

### Llama-4-Scout-17B-16E (MoE)

- **MoE-Modell** mit 16 Experts — alle laden in VRAM (~71 GB auf Spark)
- **TRT-LLM:** Deadlock auf rc7 (SM121 MoE-Kernel), hängt bei 54% Weight-Loading auf rc11. rc2 war gepinnter Workaround. Spark-Playbook empfiehlt TRT 1.2.0rc6.
- **vLLM:** Funktioniert, aber braucht manuelles Chat-Template (`tool_chat_template_llama4_pythonic.jinja` von GitHub herunterladen). Template liegt auf Spark unter `~/tool_chat_template_llama4_pythonic.jinja`.
- Parser `llama4_pythonic` existiert in vLLM 0.17.1 noch nicht — `pythonic` als Fallback
- FC-2 (Multi-Step-Chain) scheitert — Modell bricht nach erstem Tool Call ab
- Ohne Chat-Template: HTTP 400 bei allen Tool-bearing Requests

### Gemma-4-31B-IT-NVFP4

- **Requires dedicated container** (`vllm/vllm-openai:gemma4-cu130`) — NGC 26.03.post1 kann `gemma4` Architektur nicht laden (transformers zu alt)
- NVIDIA Playbook empfiehlt `vllm/vllm-openai:gemma4-cu130` für alle Gemma-4-Modelle
- FC funktioniert mit `--tool-call-parser gemma4` im Gemma-4-Container
- FC-4 (Halluzinationsresistenz) scheitert — gleiches Muster wie Mistral-Small-3.2
- Decode 7.0 tok/s — 36% langsamer als Qwen3-32B (11.0 tok/s) auf gleichem Device
- Gemma 4 nutzt eigenes Token-Protokoll (`<|tool_call>`, `<|"|>` String-Escaping), nicht Hermes/Mistral-Format
- Bekannte vLLM-Bugs im gemma4 Parser: String-Trunkation bei internen Anführungszeichen, `<pad>`-Tokens unter Concurrency

### TRT-LLM allgemein

- `trtllm-serve` bindet Default auf `127.0.0.1` — **`--host 0.0.0.0` Pflicht** für Netzwerkzugriff
- Kein natives Tool-Calling/FC-Support
- KV-Cache FP8 Warnings bei NVFP4-Modellen (uncalibrated scaling factors) — kein beobachteter Impact
- `max_num_tokens` Default kann zu restriktiv sein für Kontext-Stress-Tests

### Ollama auf ProArt

- FC-Mechanismus grundsätzlich schwächer als vLLM hermes Parser
- Gleicher Qwen3-14B: 14/14 auf vLLM, nur 10/14 auf Ollama
- Default `num_ctx=2048` — Kontext-Stress scheitert ohne explizites Override
- GPU-Inference funktioniert (SM_120-Bug nicht bestätigt)

### Phi-4-mini-instruct

- **3.8B Parameter** (nicht 14B wie im WP 4.1 geschrieben — Dokumentationsfehler)
- Zu klein für zuverlässiges FC über OpenAI-kompatible API

### vLLM auf ProArt (WSL2)

- `gpu-memory-utilization 0.95` → OOM (Display Driver reserviert ~1.4 GiB). **`0.90` verwenden.**
- `pin_memory=False` Warning — WSL2-Limitierung, minimaler Performance-Impact
- Parser `qwen3_xml` broken in vLLM 0.15.1 + 0.17.1 — Tool Calls landen in Content

---

## 6. Assessment Center — Technische Hinweise

### Runner FC-Skip Fix (Chat 3)

`preflight.py` gibt `{"infra_ok", "fc_ok", "all_ok"}` zurück. `runner.py` bricht nur bei Infra-Failure ab. Bei FC-Failure werden FC-Tests (FC-1/2/4) übersprungen, INFRA/CHAT/PERF/RES laufen normal.

### RES-3 tool_choice Fix (Chat 4)

RES-3 übergibt jetzt `tool_choice="none"` an `call_llm`. Tools bleiben im Kontext für Token-Druck (Stress-Test), aber der Server versucht keinen Tool-Call. Vorher scheiterte RES-3 bei Runtimes ohne `--enable-auto-tool-choice` mit HTTP 400.

### RES-1 Limitation bei Remote-Tests

Der Runner liest `nvidia-smi` lokal (ProArt). Bei Spark-Tests zeigt RES-1 die ProArt-GPU (0% used), nicht die Spark. VRAM-Daten für Spark müssen manuell erhoben werden. Spark UMA zeigt `nvidia-smi memory` als "Not Supported".

### Assessment-Befehl Referenz

```powershell
cd D:\Lab\Gepetto
$env:PYTHONPATH = "D:\Lab"
.\venv\Scripts\python.exe -m Gepetto.Epoptis.assessment.runner `
    --device <proart|spark> --runtime <vllm|trt|ollama> `
    --model <model-id> --test ALL
```