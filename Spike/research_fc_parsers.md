# Research Brief: vLLM Tool Call Parser — Welcher Parser für welches Modell?

**Kontext:** Spike Gate 3.0b — Gepetto OS Projekt  
**Datum:** 2026-03-17  
**Erstellt von:** Claude (Breakout-Session)  
**Ziel:** Klären welche vLLM `--tool-call-parser` Option für welches Modell korrekt ist

---

## Problemstellung

Wir testen Function Calling (Tool Use) auf einer NVIDIA DGX Spark mit vLLM 0.15.1 (Container `vllm:26.02-py3`). vLLM nutzt den `--tool-call-parser` Flag um den Output des Modells in strukturierte `tool_calls` zu parsen.

**Funktioniert (5/5 Tests):**
- Qwen3-32B-FP4 + `--tool-call-parser hermes` → ✅
- Qwen3-14B-NVFP4 + `--tool-call-parser hermes` → ✅
- Qwen3-8B-FP8 + `--tool-call-parser hermes` → ✅
- Qwen3-8B-FP4 + `--tool-call-parser hermes` → ✅

**Scheitert:**
- **Llama-3.1-8B-Instruct-FP8 + `--tool-call-parser llama3_json`**
  - `finish_reason=stop`, `tool_calls=[]`, nur 33 prompt tokens
  - Modell halluziniert Verzeichnisinhalte statt Tool aufzurufen
  - Auch mit englischem Prompt gleiches Verhalten
  - Frage: Ist `llama3_json` der richtige Parser für Llama 3.1 8B? Oder braucht es einen anderen?

- **openai/gpt-oss-20b (MXFP4) + `--tool-call-parser hermes`**
  - `finish_reason=` (leer!), `tool_calls=[]`, 1.0s Antwort
  - Modell scheint den Tool-Call-Prompt nicht zu verstehen
  - GPT-OSS ist OpenAIs erstes Open-Source-Modell — sollte FC unterstützen
  - Frage: Welcher Parser ist korrekt für GPT-OSS? Hat GPT-OSS überhaupt FC-Training?

- **Phi-4-reasoning-plus-FP8 + `--tool-call-parser hermes`**
  - `finish_reason=length`, 512 Tokens reiner `<think>`-Block
  - Modell denkt endlos, ruft nie Tools auf
  - Frage: Gibt es einen Parser für Phi-4? Oder ist Phi-4 Reasoning prinzipiell nicht FC-fähig?

- **Nemotron-3-Nano-30B-A3B-FP8 + `--tool-call-parser hermes`**
  - Modell generiert FC in XML-Format: `<function=access_list><parameter=path>Gepetto/</parameter></function>`
  - hermes-Parser erkennt das nicht
  - Frage: Gibt es einen vLLM-Parser für dieses Structural-Tags-Format? Oder muss man einen Custom-Parser registrieren?

---

## Konkrete Research-Fragen

### 1. Allgemein: vLLM Tool Call Parser Übersicht
- Welche `--tool-call-parser` Optionen gibt es aktuell in vLLM 0.15.x?
- Vollständige Liste mit Beschreibung welches Format jeder Parser erwartet
- Gibt es einen "auto-detect" Modus?

### 2. Llama 3.1 8B Instruct
- Unterstützt Llama 3.1 8B überhaupt Function Calling?
- Wenn ja: Welcher vLLM-Parser ist korrekt? `llama3_json`? `llama3_pythonic`? Anderer?
- Gibt es eine Mindestgröße (z.B. erst ab 70B)?
- Braucht Llama 3.1 ein spezielles Chat-Template für FC?

### 3. OpenAI GPT-OSS-20B
- Hat GPT-OSS-20B Function Calling Training?
- Welcher vLLM-Parser ist korrekt?
- Das Modell nutzt MXFP4 Quantisierung und Tiktoken Tokenizer — hat das Einfluss auf FC?
- Gibt es Beispiele/Dokumentation für FC mit GPT-OSS?

### 4. Microsoft Phi-4-reasoning-plus
- Unterstützt Phi-4 Reasoning Plus Function Calling?
- Gibt es einen separaten Phi-4-Parser in vLLM?
- Ist das `<think>`-Verhalten (endloses Reasoning ohne Tool Call) bekannt?
- Gibt es eine Phi-4 Variante die FC kann (z.B. Phi-4-multimodal)?

### 5. NVIDIA Nemotron-3-Nano
- Welcher vLLM-Parser unterstützt das `<function=...><parameter=...>` Format?
- Gibt es in vLLM 0.15.x einen Structural-Tags-Parser?
- Kann man einen Custom-Parser in vLLM registrieren? Wie?
- Gibt es NVIDIA-Dokumentation zum FC-Format von Nemotron?

---

## Kontext für Researcher

- **Hardware:** NVIDIA DGX Spark, Blackwell GPU, ARM64, 128GB unified memory
- **vLLM:** Version 0.15.1, Container `nvcr.io/nvidia/vllm:26.02-py3`
- **Was funktioniert:** Alle Qwen3-Modelle mit `hermes` Parser → 5/5 Tests
- **Wir brauchen:** Die korrekte Parser-Zuordnung pro Modell, oder die Bestätigung dass bestimmte Modelle FC nicht unterstützen
- **vLLM Docs Referenz:** https://docs.vllm.ai/en/latest/features/tool_calling/

---

## Erwartetes Ergebnis

Pro gescheitertem Modell:
1. Unterstützt das Modell FC? (Ja/Nein/Teilweise)
2. Wenn ja: Welcher vLLM-Parser? Welche zusätzlichen Flags/Config?
3. Wenn nein: Ist das dokumentiert? Gibt es Alternativen?
