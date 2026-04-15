# Phase 4.1 — Second Node Fully Operational — Work Package Structure

**Status:** Infrastructure Ready, Spike Execution Next  
**Goal:** ProArt P16 als operativ brauchbarer, integrierter Gepetto Compute Node  
**Date:** 2026-04-15

### Infrastructure Status (verified 2026-04-15)

| Component | Version | Status |
|-----------|---------|--------|
| WSL2 + Ubuntu | 24.04, WSL 2.6.3 | ✅ Installed, Mirrored Networking |
| Docker Engine | 29.4.0 (in WSL2) | ✅ Running |
| NVIDIA Container Toolkit | Latest | ✅ GPU passthrough verified |
| GPU in Docker | RTX 5090, 24463 MiB, CUDA 13.2, Driver 595.79 | ✅ nvidia-smi confirmed |
| vLLM NGC Container | 26.02-py3 (vLLM 0.15.1) | ✅ Pulled |
| TensorRT-LLM Container | release:1.3.0rc11 | ✅ Pulled |
| SGLang Container | latest | ✅ Pulled |
| Ollama | 0.20.7 (Windows nativ) | ✅ GPU works, SM_120 bug NOT confirmed |
| HF Models (9x) | 97.5 GB total | ✅ All downloaded |
| Ollama Models | Qwen3 8B, 14B (GGUF) | ✅ Inference verified |
| HF_HOME | D:\LLM\huggingface | ✅ Set |
| OLLAMA_MODELS | D:\LLM\Ollama | ✅ Set |

---

## Hardware-Kontext: Spark vs. ProArt

| Eigenschaft | DGX Spark | ASUS ProArt P16 |
|-------------|-----------|-----------------|
| Architektur | Unified Memory (128GB UMA) | Klassisch: 64GB RAM + 24GB VRAM (getrennt) |
| GPU | Grace-Blackwell, integriert | RTX 5090 Laptop (discrete, SM_120) |
| OS | Linux (ARM64) | Windows (x86_64) |
| Runtime-Modell | NIM Container (NVIDIA Playbook) | WSL2 + Docker / nativ (kein Playbook) |
| Modell-Constraint | 128GB UMA → 72B+ möglich | 24GB VRAM → ~14B FP16, ~24B bei NVFP4 |
| Modellfreiheit | NVIDIA-kuratierter NIM-Katalog | Frei: alles was vLLM/Ollama/TRT-LLM laden kann |

**NVIDIA Playbook gilt nicht für ProArt.** Klassische diskrete GPU, volle Modellfreiheit, 24GB VRAM als hartes Limit.

---

## Work Packages

| WP | Name | Scope | Abhängigkeit |
|----|------|-------|-------------|
| **4.1.1** | Assessment Center & Runtime Spike | Epoptis/Assessment aufbauen + Entscheidungs-Spike auf ProArt. | Keine |
| **4.1.2** | Agent1 — Windows Runtime Agent | EC-Service für Prozess-Lifecycle. Gleiche API wie Agent2. | 4.1.1 |
| **4.1.3** | S0 Multi-Device | `devices`-Tabelle, Schema-Erweiterung, Admin CLI. | Parallel vorbereiten, finalisieren nach 4.1.1 |
| **4.1.4** | Integration | RuntimeManager, S2 Routing, UI, Health. | 4.1.2 + 4.1.3 |

```
4.1.1 (Assessment Center + Spike → Entscheidung)
    ↓                   
    ├──→ 4.1.2 (Agent1)     4.1.3 (S0 — parallel vorbereiten,
    │                              finalisieren nach Spike)
    │                         ↓
    └───────┬────────────────┘
            ↓
        4.1.4 (Integration)
```

---

## 4.1.1 — Assessment Center & Runtime Spike

**Ziel:** (1) LLM Assessment Center unter Epoptis. (2) Belastbare Referenzkombination Runtime + Modell + Startmodus.

**Konzept:** `Workspace/WP_4.1.1_Assessment_Center.md` (v0.5, APPROVED)

### Teil A: Assessment Center

**Speicherort:** `Gepetto/Epoptis/assessment/`

**Architektonische Entscheidung:** Epoptis wird als Domain-Verzeichnis instantiiert. Assessment ist der erste Bewohner. S0 bleibt Stammdaten (Identität, Registry), Epoptis wird Leistungsakte (Bewertung, Eignung). Kein Zwischenwirt.

**Testkategorien v0:**

| Kategorie | Tests | Beschreibung |
|-----------|-------|-------------|
| **INFRA** | INFRA-1..4 | Endpoint, Model Discovery, Completion, Access Service |
| **CHAT** | CHAT-1..2 | Instruktionsbefolgung, Multi-Turn-Sanity |
| **FC** | FC-1, FC-2, FC-4 | Basis-FC, Multi-Step-Chain, Halluzinations-Resistenz |
| **PERF** | PERF-1, PERF-3, PERF-5 | TTFT kurz, Decode Speed, TTFT unter Tool-Schema-Last |
| **RES** | RES-1, RES-3 | VRAM nach Load, Kontext-Stress |

### Teil B: Runtime & Model Spike

**Runtimes (alle via WSL2+Docker, außer Ollama nativ Windows):**

| Runtime | Version (ProArt) | Deployment | Risiken | Reife |
|---------|-----------------|------------|---------|-------|
| **vLLM** | 0.17.1 oder NGC 26.02 | WSL2+Docker | Version unklar, 0.18.1 hat SM_120 Bug | community-validated |
| **TensorRT-LLM** | 0.17.0+ via NGC 25.01 | WSL2+Docker | SM_120 separat kompilieren | vendor-documented |
| **Ollama** | 0.20.7 (Windows nativ) | Nativ Windows | **SM_120-Bug NICHT bestätigt** — GPU-Inference funktioniert mit 0.20.7 auf RTX 5090. | ✅ verified |
| **SGLang** | v0.5.8+ | WSL2+Docker | Ollama-Ersatz falls SM_120-Bug bestätigt | community-validated |

**WSL2-Konfiguration (Pflicht):** `networkingMode=mirrored`, statische Ports, WSL2 ≥ 2.7.0, NVIDIA Driver 570.x/580.x.

**Modell-Kandidaten:**

| Prio | Modell | Params | Quant | VRAM (32k) | FC | vLLM-Parser | Reife |
|------|--------|--------|-------|-----------|-----|-------------|-------|
| P0 | Mistral Small 3.2 | 24B | NVFP4 | ~16 GB | Sehr hoch | `mistral` | vendor-documented |
| P0 | Qwen3-8B | 8B | NVFP4 | ~14 GB | Sehr gut | `hermes`/`qwen3_xml` | vendor-documented |
| P0 | Qwen3-14B | 14B | NVFP4 | ~12 GB | Sehr gut | `hermes`/`qwen3_xml` | vendor-documented |
| P0 | Qwen3-14B | 14B | FP8 | ~19 GB | Sehr gut | `hermes`/`qwen3_xml` | vendor-documented |
| P1 | Cogito v1 8B | 8B | AWQ | ~12 GB | Hoch | `hermes` | community-validated |
| P1 | Phi-4-Mini | 14B | FP8 | ~17 GB | Hoch | `phi4_mini_json` | vendor-documented |
| P1 | Falcon3 7B | 7B | AWQ | ~9 GB | Mittel | generisch | community-validated |


**Nicht geeignet für 24GB @ 32k:** Qwen3-32B, Nemotron-Nano-30B, Gemma 4 MoE, Qwen3-Coder-Next (80B MoE, ~46 GB), LFM2-24B-A2B (24B MoE, keine NVFP4-Variante verfügbar).

**Spike-Tests:** A (WSL2 Setup) → B (vLLM) → C (Ollama) → G (Agent1-Sim) → H (VRAM/Last) → D/E/F/I

**Spike-Deliverable:** Default Runtime, Default Modell, Ollama-Status, Parser-Entscheidung, WSL2-Netzwerk, Agent1-Prozessmodell.

**Runtime Reference Docs:** `Workspace/FACT_SHEET_Spark_Runtime.md` + `Workspace/FACT_SHEET_ProArt_Runtime.md`

**Evaluation Summaries:** `Gepetto/Epoptis/assessment/summaries/` (versioniert im Repo)

---

## 4.1.2 — Agent1: Windows Runtime Agent (Grobskizze)

**Kern:** Python HTTP-Service unter EC. Gleiche API wie Agent2. WSL2+Docker Bridge für vLLM/TRT-LLM, Windows-Service für Ollama.

**Detail-Design nach 4.1.1.**

---

## 4.1.3 — S0 Multi-Device (Grobskizze)

**Kern:** `devices`-Tabelle, `device_id` FK in `runtime_instances`, Admin CLI.

**Parallel vorbereiten, finalisieren nach 4.1.1.**

---

## 4.1.4 — Integration (Grobskizze)

**Kern:** RuntimeManager, S2, UI — ProArt als routbarer Node.

**Nach 4.1.2 + 4.1.3.**

---

## Phase 4.1 — Definition of Done

| Kriterium | Prüfung |
|-----------|---------|
| Assessment Center v0 nutzbar? | `Gepetto/Epoptis/assessment/` mit Runner + Assessments |
| ProArt Default Stack festgelegt? | Runtime + Modell + Prozessmodell dokumentiert |
| Agent1 managt Runtimes? | Start, Stop, Status, Health über HTTP API |
| S0 kennt ProArt? | `devices`-Tabelle, Modelle registriert |
| S2 routet zu ProArt? | Chat-Request → korrekte Response |
| UI zeigt ProArt? | Modelle sichtbar, Controls funktional |
| End-to-End nutzbar? | User chattet über UI mit ProArt-Modell |
| Catalog vergleichbar? | Spark + ProArt Ergebnisse im selben Format |
