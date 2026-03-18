# Research Brief: TensorRT-LLM Function Calling / Tool Use Support

**Kontext:** Spike Gate 3.0b — Gepetto OS Projekt  
**Datum:** 2026-03-16  
**Erstellt von:** Claude (Breakout-Session)  
**Ziel:** Klären ob und wie TensorRT-LLM natives Function Calling unterstützt

---

## Problemstellung

Wir testen lokale LLMs auf einer NVIDIA DGX Spark (ARM64, 128GB unified memory) für agentic Workflows mit File-System-Tools via Function Calling.

**vLLM** (0.15.1, Container `vllm:26.02-py3`) unterstützt natives FC über:
- `--enable-auto-tool-choice`
- `--tool-call-parser hermes` (oder `llama3_json`, `mistral`, etc.)
- Response enthält strukturierte `tool_calls` + `finish_reason: "tool_calls"`

**TensorRT-LLM** (`trtllm-serve`, Container `release:1.3.0rc7`) zeigt folgendes Verhalten:
- `tools=[...]` im Request wird akzeptiert (kein Error)
- Das Modell (Qwen3-30B-A3B-FP4) generiert korrekten `<tool_call>` Block im `content`
- **Aber:** `tool_calls: []` (leer), `finish_reason: "stop"` (nicht `"tool_calls"`)
- trtllm-serve parst den Tool Call NICHT aus dem Content in strukturierte `tool_calls`

**Frage:** Gibt es einen Weg, trtllm-serve dazu zu bringen, Tool Calls nativ zu parsen? Oder ist das in der aktuellen Version nicht implementiert?

---

## Konkrete Research-Fragen

1. **Unterstützt trtllm-serve (1.3.0rc7 oder neuer) natives Function Calling Parsing?**
   - Gibt es Start-Flags analog zu vLLMs `--enable-auto-tool-choice` / `--tool-call-parser`?
   - Gibt es eine Config-Option in der YAML-Konfiguration?

2. **Guided Decoding / JSON Mode als Alternative?**
   - trtllm-serve unterstützt JSON Mode / Guided Decoding. Kann das für FC genutzt werden?
   - Kann man ein JSON Schema für Tool Calls erzwingen?

3. **Gibt es einen offiziellen Workaround von NVIDIA?**
   - NVIDIA Developer Forum Posts zu FC + TRT-LLM?
   - NVIDIA Documentation (trtllm-serve, TRT-LLM docs)?
   - GitHub Issues im tensorrt-llm Repository?

4. **Wie machen andere es?**
   - Nutzen Projekte wie LangChain, LlamaIndex oder vLLM-Wrapper TRT-LLM mit FC?
   - Gibt es einen bekannten Parser-Layer der zwischen trtllm-serve und Client sitzt?

5. **Roadmap:**
   - Ist natives FC für trtllm-serve geplant (Release Notes, GitHub Discussions)?
   - Gibt es eine neuere Version als 1.3.0rc7 die FC unterstützt?

---

## Kontext für Researcher

- **Hardware:** NVIDIA DGX Spark, Blackwell GPU, ARM64
- **Container Image:** `nvcr.io/nvidia/tensorrt-llm/release:1.3.0rc7`
- **Modell:** nvidia/Qwen3-30B-A3B-FP4 (MoE, 30B params, 3B aktiv)
- **API:** OpenAI-kompatibel (`/v1/chat/completions`)
- **Getestetes Modell generiert korrekte Tool Calls** — das Problem ist nicht das Modell, sondern der Server-seitige Parser

---

## Erwartetes Ergebnis

- Ja/Nein: Gibt es eine Lösung für natives FC in trtllm-serve?
- Falls ja: Welche Flags/Config/Version?
- Falls nein: Ist ein externer Parser die einzige Option? Gibt es bekannte Implementierungen?
- Einschätzung: Ist das ein temporäres Gap oder ein grundsätzliches Architektur-Thema?
