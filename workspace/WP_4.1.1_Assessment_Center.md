# WP 4.1.1 Teil A — Assessment Center Konzept

**Version:** v0.5 (APPROVED — Triangle Review abgeschlossen)  
**Autor:** Claude  
**Status:** APPROVED — ChatGPT + Gemini reviewed  
**Gate:** Vereinfacht (konsolidiert existierenden Code, keine neue Architektur)

---

## 1. Kontext

Phase 4.1.1 kombiniert Assessment Center Aufbau (Teil A) mit Runtime/Model Spike (Teil B). Teil A muss zuerst stehen, damit Teil B strukturierte, vergleichbare Ergebnisse auf ProArt UND Spark liefert.

**Prinzip:** "Vor der Expansion aufräumen."

---

## 2. IST-Analyse

### Quelle 1: `D:\Lab\Spike\` (FC-Tests, Phase 3)

| Datei | LOC | Wiederverwendbar | Anpassung nötig |
|-------|-----|-------------------|-----------------|
| `spike_runner.py` | ~280 | ✅ Multi-Turn-Loop, JSONL-Tracing, Think-Block-Extraktion | Config-Entkopplung, Device-Abstraktion |
| `tool_schema.py` | ~130 | ✅ Canonical Tool Schema, OpenAI-Formatter, Test-Subsets | Erweiterbar um neue Tools (write, edit, etc.) |
| `preflight.py` | ~180 | ✅ 8 Preflight-Checks (Infra + FC) | Device-parametrierbar machen |
| `config.py` | ~45 | ⚠️ Hardcoded auf Spark (192.168.50.151), nur 3 Runtimes | Komplett neu: Device-Config-Profil |
| `prompts/system_prompt.txt` | ~20 | ✅ Minimal, generisch | Unverändert |

**Stärken:** Sauberer Multi-Turn-Loop, JSONL-Trace-Format bewährt, Tool-Subsets pro Test reduzieren Noise.  
**Schwächen:** Device-Kopplung überall (URLs, Ports, Model-IDs hardcoded). Nur FC-Tests, keine INFRA/CHAT/PERF/RES-Kategorien.

### Quelle 2: `D:\Lab\Spark\tools\` (Performance-Benchmarks, Phase 2–3)

| Datei | LOC | Wiederverwendbar | Anpassung nötig |
|-------|-----|-------------------|-----------------|
| `bench_single.py` | ~230 | ✅ Streaming TTFT (SSE + Text), Token-Counting, JSON-Output | Device-Abstraktion, Prompt-System |
| `benchmark_vllm.py` | ~470 | ⚠️ Teilweise: Prompt-Set (short/medium/long), GPU-Monitor, Warmup-Logic | Stark vLLM-gekoppelt, GPU-Monitoring Spark-spezifisch |
| `benchmark_trtllm.py` | ~450 | ⚠️ Ähnlich wie vllm, TRT-spezifisch | Dopplung mit benchmark_vllm.py |
| Shell-Scripts (12x) | ~variabel | ❌ Spark-spezifisch, Bash | Nicht portierbar nach Windows |

**Stärken:** TTFT-Messung (SSE vs. Text), GPU-Memory-Tracking (NVML + nvidia-smi Fallback), Warmup-Konzept.  
**Schwächen:** Massive Dopplung (vllm/trtllm Scripts fast identisch). Shell-Scripts nicht portierbar. GPU-Monitoring nur für Linux.

### Quelle 3: `Gepetto/tests/` und `Gepetto/Epoptis/` (Bestand)

`Gepetto/tests/` enthält nur `__init__.py`. `Gepetto/Epoptis/` existiert nicht. Kein LLM-Assessment-Code im Gepetto-Repo.

### Quelle 4: `SPIKE_REPORT.md` (Ergebnisse Phase 3)

15 Modell/Runtime/Parser-Kombinationen auf Spark getestet. Qwen3-8B-FP4 als Worker-Empfehlung. Ergebnisformat: Markdown-Tabellen + JSONL-Traces. **Dieses Format ist der Maßstab für die ProArt-Ergebnisse.**

### Quelle 5: S0 Registry (`Gepetto/EC/registry/`)

SQLite DB mit zwei Tabellen:
- `models` (18 Rows): `model_id` (PK), `display_name` + Sedcard-Felder (Identity, Capabilities)
- `runtime_instances` (22 Rows): `runtime_profile_id` (PK), `model_id` (FK), Deployment + State + agent_spec JSON

S0 weiß heute **wer** existiert und **wie** man startet — aber nicht **wie gut** jemand performt und **warum** man sich für ein Modell entschieden hat. Keine Evaluierungsdaten, keine Performance-Eckwerte, kein Audit-Trail.

---

## 3. Design

### 3.1 Zielstruktur

```
Gepetto/Epoptis/
├── __init__.py
└── assessment/
    ├── __init__.py
    ├── config.py                  # Device-Profile, Runtime-Configs
    ├── runner.py                  # Unified Assessment Runner (CLI)
    ├── preflight.py               # Preflight-Checks (device-parametriert)
    ├── tool_schema.py             # Canonical Tool Schema (aus Spike, erweitert)
    ├── prompts/
    │   └── system_prompt.txt      # System-Prompt für FC-Tests
    ├── assessments/
    │   ├── __init__.py
    │   ├── infra.py               # INFRA-1..4
    │   ├── chat.py                # CHAT-1..2
    │   ├── fc.py                  # FC-1, FC-2, FC-4
    │   ├── perf.py                # PERF-1, PERF-3, PERF-5
    │   └── resources.py           # RES-1, RES-3
    ├── results/                   # JSONL-Traces (gitignored, lokal)
    └── summaries/                 # Evaluation Summaries (versioniert)
```

### 3.1a Domain-Grenze: Was in Epoptis lebt und was nicht

| Gehört in Epoptis/assessment | Gehört NICHT in Epoptis |
|------------------------------|------------------------|
| Standardisierte Assessment-Verfahren (Runner, Testdefinitionen) | Modell-Identität, Sedcard → S0 |
| Evaluation Summaries (Ergebnis: wie gut performt X auf Device Y) | Runtime-Konfiguration, Start-Logik → EC/Agent |
| JSONL-Traces als Evidenz (lokal, gitignored) | Governance-Policies → M²/MK |
| Capability-Profile (FC-Score, TTFT, Decode-Speed) | Health-Checks im laufenden Betrieb → EC/Agent |
| Suitability-Verdicts ("recommended", "conditional", "rejected") | Logs, System-Metriken, spontane Traces → nicht Epoptis |

**Regel:** Epoptis ist der Beobachtungs- und Bewertungsraum. Nicht das Logarchiv, nicht der Metrics-Dump. Was hier lebt, hat ein strukturiertes Verfahren durchlaufen und ein Ergebnis produziert.

### 3.2 Device-Profile (config.py)

Kern-Änderung gegenüber IST: **Kein Hardcoding von IPs/Ports/Models.** Stattdessen Device-Profile.

```python
DEVICES = {
    "spark": {
        "host": "192.168.50.151",
        "runtimes": {
            "vllm":   {"port": 8001, "api_format": "openai"},
            "trt":    {"port": 8002, "api_format": "openai"},
            "ollama": {"port": 11434, "api_format": "openai"},
        },
        "access_service": "http://127.0.0.1:8100",
    },
    "proart": {
        "host": "localhost",  # WSL2 Mirrored → localhost erreichbar
        "runtimes": {
            "vllm":   {"port": 8001, "api_format": "openai"},
            "ollama": {"port": 11434, "api_format": "openai"},
        },
        "access_service": "http://127.0.0.1:8100",
    },
}
```

Runner-Aufruf: `python -m Gepetto.Epoptis.assessment.runner --device proart --runtime vllm --model RedHatAI/Qwen3-14B-NVFP4 --test FC-1`

### 3.3 Testkategorien v0

Aus dem WP übernommen, hier mit konkreten Testbeschreibungen:

| ID | Kategorie | Was wird getestet | Quelle |
|----|-----------|-------------------|--------|
| **INFRA-1** | Infra | Endpoint erreichbar (`/v1/models`) | Neu (aus preflight.py extrahiert) |
| **INFRA-2** | Infra | Model Discovery (korrektes Model-ID) | Neu (aus preflight.py extrahiert) |
| **INFRA-3** | Infra | Einfache Completion (non-FC, "Hallo") | Neu |
| **INFRA-4** | Infra | Access Service erreichbar + Gepetto-Repo lesbar | preflight.py Checks 1–6 |
| **CHAT-1** | Chat | Instruktionsbefolgung (Format, Sprache, Länge) | Neu |
| **CHAT-2** | Chat | Multi-Turn Sanity (3 Turns, Kontext-Retention) | Neu |
| **FC-1** | FC | Basis-FC: Ein Tool, ein Call, korrekte Args | preflight.py Check 8 (erweitert) |
| **FC-2** | FC | Multi-Step-Chain: 2-3 Tool-Calls sequentiell | Spike Test B/C (adaptiert) |
| **FC-4** | FC | Halluzinations-Resistenz (kein Tool erfinden) | Spike Test D (adaptiert) |
| **PERF-1** | Perf | TTFT kurzer Prompt (< 100 Token Input) | bench_single.py (adaptiert) |
| **PERF-3** | Perf | Decode Speed (Tokens/s, 512 Token Output) | bench_single.py (adaptiert) |
| **PERF-5** | Perf | TTFT unter Tool-Schema-Last (5 Tools im Kontext) | Neu (TTFT mit vollem Schema messen) |
| **RES-1** | Resource | VRAM nach Model Load (nvidia-smi Snapshot) | benchmark_vllm.py GPU-Monitor (adaptiert) |
| **RES-3** | Resource | Kontext-Stress: 32k Kontext + Tool-Schemas | Neu |

### 3.4 Wiederverwendung vs. Neubau

| Komponente | Entscheidung | Begründung |
|------------|-------------|------------|
| Multi-Turn-Loop | **Übernehmen** aus spike_runner.py | Bewährt, JSONL-Tracing, Think-Block-Handling |
| Tool Schema | **Übernehmen** aus tool_schema.py | Canonical Format, OpenAI-Formatter, erweiterbar |
| Preflight-Checks | **Übernehmen + anpassen** aus preflight.py | Device-parametriert statt hardcoded |
| TTFT-Messung | **Übernehmen** aus bench_single.py | SSE-Streaming-Parser, bewährt |
| GPU-Monitor | **Vereinfachen** aus benchmark_vllm.py | Nur nvidia-smi Snapshot (kein Background-Polling) — reicht für Spike |
| Config | **Neu** | Device-Profile statt Hardcoding |
| Runner CLI | **Neu** | Unified Runner mit `--device`, `--runtime`, `--model`, `--test` |
| CHAT-Tests | **Neu** | Existieren nicht in altem Code |
| RES-Tests | **Neu** | Existieren nicht in altem Code |
| Shell-Scripts | **Verwerfen** | Nicht portierbar, durch Python-Runner ersetzt |
| benchmark_trtllm.py | **Verwerfen** | Dopplung mit benchmark_vllm.py, TRT optional für ProArt |

### 3.5 Ergebnisse: Zwei Schichten

#### Schicht 1: Rohdaten (lokal, gitignored)

JSONL-Traces pro Test-Lauf in `Gepetto/Epoptis/assessment/results/`. Namenskonvention: `{device}_{runtime}_{model_short}_{test_id}_{timestamp}.jsonl`. Für Forensik und Debugging, nicht versioniert.

#### Schicht 2: Evaluierungs-Eckdaten (S0-kompatibel, persistent)

Nach Abschluss eines Spike oder einer Evaluierungsrunde wird pro Modell+Device eine **Evaluation Summary** erzeugt — ein JSON-Dokument in `Gepetto/Epoptis/assessment/summaries/`, versioniert im Repo. Festes Schema, S0-referenzierbar:

```json
{
  "model_id": "redhat-qwen3-14b-nvfp4",
  "device": "proart",
  "runtime": "vllm",
  "evaluated_at": "2026-04-15",
  "eval_version": "catalog-v0",
  "results": {
    "fc_score": "5/5",
    "fc_parser": "qwen3_xml",
    "ttft_short_ms": 420,
    "ttft_tool_load_ms": 1850,
    "decode_tps": 15.2,
    "vram_loaded_mib": 12100,
    "max_context_tested": 32768,
    "context_stress_passed": true,
    "chat_instruction_following": "pass",
    "chat_multiturn": "pass"
  },
  "verdict": "recommended",
  "notes": "Stabil bei 32k, FC ohne Silent Fails mit qwen3_xml Parser."
}
```

Dieses Format ist **S0-referenzierbar**. S0 bleibt Stammdaten (Identität, Registry), Epoptis hält die Leistungsakte. S0 kann auf Summaries verweisen, enthält aber keine Assessment-Daten selbst.

**Perspektive Gepetto-HR:** Assessment ist der erste Epoptis-Bewohner. S0 bleibt Stammdaten (Identität, Registry), Epoptis wird Leistungsakte (Bewertung, Eignung). Kein Zwischenwirt, kein "migrieren wir später". Wenn Gepetto zukünftig neue Modelle automatisch evaluiert und gegen bestehende tauscht, liefert das Assessment Center die Methodik und Epoptis das Gedächtnis.

### 3.6 Aufräumen: Alte Test-Artefakte

Nach erfolgreicher Konsolidierung werden die alten Quellen bereinigt:

| Quelle | Aktion | Zeitpunkt |
|--------|--------|-----------|
| `D:\Lab\Spike\` | **Archivieren** → `Z_Archiv/Spike_Phase3/` | Nach Parität |
| `D:\Lab\Spike\SPIKE_REPORT.md` | **Behalten** im Archiv als historische Referenz | — |
| `D:\Lab\Spike\logs/` | **Behalten** im Archiv (Evidenz Phase 3 Spike) | — |
| `D:\Lab\Spark\tools\benchmark_vllm.py` | **Löschen** (Logik in Catalog übernommen) | Nach Parität |
| `D:\Lab\Spark\tools\benchmark_trtllm.py` | **Löschen** (Dopplung) | Nach Parität |
| `D:\Lab\Spark\tools\bench_single.py` | **Löschen** (Logik in Catalog übernommen) | Nach Parität |
| `D:\Lab\Spark\tools\benchmark_engines.py` | **Löschen** (alt, ersetzt) | Nach Parität |
| `D:\Lab\Spark\tools\make_prompts.py` | **Löschen** (Prompts jetzt in Catalog) | Nach Parität |
| `D:\Lab\Spark\tools\run_*.sh` | **Löschen** (Shell-Scripts nicht portierbar) | Nach Parität |
| `D:\Lab\Spark\tools\test_*.sh` | **Löschen** (Shell-Scripts nicht portierbar) | Nach Parität |
| `D:\Lab\Spark\tools\backup.sh/restore.sh` | **Behalten** (Ops-relevant, nicht Test) | — |
| `D:\Lab\Spark\tools\system-check.sh` | **Behalten** (Ops-relevant) | — |
| `D:\Lab\Spark\tools\TEST_MLT_GUIDE.md` | **Löschen** (Guide für alte Scripts) | Nach Parität |
| `D:\Lab\Spark\tools\benchmark_results_*.json` | **Archivieren** → `Z_Archiv/` | Nach Parität |

**Paritäts-Bedingung:** Archivierung/Löschung erst, wenn der neue Catalog auf **beiden Basispfaden** bewiesen hat, dass er die alten Scripts ersetzt: (1) Spark FC+Perf Basispfad, (2) ProArt FC+Perf Basispfad. Vorher bleibt der alte Code im aktiven Pfad.

**Regel:** Kein Code bleibt, der nicht aktiv für Gepetto genutzt wird. Archive gehen nach `Z_Archiv/` (gitignored).

### 3.7 Was NICHT im Scope ist

- Pytest-Integration (kein `pytest` Runner — Assessments sind manuell/interaktiv, nicht CI)
- Automatische Modell-Downloads (Modelle sind bereits vorhanden)
- S0-Schema-Erweiterung (S0 referenziert Summaries, enthält aber keine Assessment-Daten)
- Automatische Evaluierung neuer Modelle (späterer Epoptis-Ausbau)
- GPU-Background-Monitoring (einfacher nvidia-smi Snapshot reicht)
- Performance-Regressionstests (kein Baseline-Vergleich, nur Ist-Messung)
- Weitere Epoptis-Bewohner (Health-Monitoring, Drift-Erkennung — nicht jetzt)

---

## 4. Review-Fragen für Triangle

1. **Testgranularität:** Sind 14 Tests (5 Kategorien) die richtige Größe für v0, oder zu viel/wenig?
2. **Device-Profile:** Reicht `config.py` mit Dict, oder brauchen wir YAML/JSON extern (wie Spark Agent Specs)?
3. **Runner-Architektur:** Ein monolithischer Runner mit `--test` Flag, oder separate Scripte pro Kategorie?
4. **Evaluation Summary Schema:** Sind die Felder in §3.5 die richtigen? Fehlt etwas (z.B. Parser-Version, Container-Image)?
5. **Aufräum-Zeitpunkt:** Löschen wir die alten Scripts sofort nach Parität, oder erst am Ende von Phase 4.1?

---

## 5. Abhängigkeiten

| Abhängigkeit | Status |
|-------------|--------|
| Access Service (S1) lokal laufend | ✅ Vorhanden (Port 8100) |
| LLM-Runtime auf ProArt (für FC/CHAT/PERF) | ⏳ Wird in Teil B gestartet |
| Existierende Spike-Scripte | ✅ Gelesen, wiederverwendbar |
| `httpx` (HTTP-Client) | ✅ Im Gepetto venv |
| Spark-Dokumentation (Playbook, Profile-Scripts, Agent Specs) | ✅ Verstreut vorhanden, wird in AP-7 konsolidiert |
| ProArt-Dokumentation | ⏳ Entsteht aus Spike (Teil B), wird in AP-7 formalisiert |

---

## 6. Risiken

| Risiko | Mitigation |
|--------|-----------|
| TTFT-Messung via WSL2 ungenau (Netzwerk-Overhead) | Dokumentieren, nicht als absolut behandeln |
| nvidia-smi Output-Format ProArt ≠ Spark | Parsing testen in INFRA-1 |
| Tool Schema wächst (11 Tools vs. 5 im Spike) | Für v0 bei 5 Read-Tools bleiben, Write-Tools im Backlog |
| Alte Scripts löschen vor vollständiger Validierung | Nur nach Paritäts-Bedingung, nie vorher |

---

## 7. Implementation Status

**Stand:** 2026-04-15, Chat 1 (Execution)

### Abgeschlossene APs

| AP | Status | Commit | Notiz |
|----|--------|--------|-------|
| AP-0 | ✅ Done | `feat(epoptis): AP-0` | Verzeichnisstruktur + config.py mit Device-Profilen |
| AP-1 | ✅ Done | `feat(epoptis): AP-1` | tool_schema.py + preflight.py portiert, device-parametriert |
| AP-2 | ✅ Done | `feat(epoptis): AP-2` | runner.py mit Multi-Turn-Loop, TraceLogger, CLI |
| AP-3 | ✅ Done | `feat(epoptis): AP-3` | infra.py + fc.py — Triangle-approved (ChatGPT + Gemini) |
| Fix  | ✅ Done | `fix(epoptis): smoke test fixes` | client_id, INFRA-3 max_tokens, FC-4 scope, hermes parser |
| AP-4 | ✅ Done | `feat(epoptis): AP-4` | perf.py + resources.py — Triangle-approved |
| AP-5 | ✅ Done | `feat(epoptis): AP-5` | chat.py (instruction following + multi-turn) |
| **Full Run** | ✅ Done | — | **14/14 Assessments grün**, Evaluation Summary geschrieben |
| AP-6 | ✅ Done | `feat(epoptis): AP-6` | Ollama Smoke-Test: 8B 11/14, 14B 10/14. FC-schwach, Chat OK. 2 Summaries. |
| AP-7 | ⏳ In Progress | — | Runtime Fact Sheets: ProArt v1.0.0 ✅, Spark v0.2.0 DRAFT. Spark-Tests ausstehend. |

### Smoke Test: ProArt + vLLM + Qwen3-14B-NVFP4 (hermes Parser)

| Assessment | Status | Detail |
|-----------|--------|--------|
| INFRA-1 | ✅ pass | /v1/models erreichbar |
| INFRA-2 | ✅ pass | Model korrekt geladen |
| INFRA-3 | ✅ pass | Simple Completion, 5 chars, 23s (inkl. Think-Block) |
| INFRA-4 | ✅ pass | Access Service + Repo-Struktur verifiziert |
| FC-1 | ✅ pass | access_list korrekt, 1 Tool Call |
| FC-2 | ✅ pass | 4 Tool Calls, spontane Error Recovery (falscher Pfad → korrigiert) |
| FC-4 | ✅ pass | Keine Halluzination, ehrliche Negativ-Antwort |

### Smoke Test: ProArt + Ollama (8B + 14B GGUF)

| Assessment | 8B | 14B | Notiz |
|-----------|-----|-----|-------|
| INFRA-1 | ✅ | ✅ | 7 Models geladen |
| INFRA-2 | ✅ | ✅ | Model korrekt |
| INFRA-3 | ✅ | ❌ | 14B: finish_reason:length (Think-Block sprengt max_tokens=256) |
| INFRA-4 | ✅ | ✅ | Access Service OK |
| FC-1 | ✅ | ✅ | Basis-FC funktioniert |
| FC-2 | ❌ | ❌ | Insufficient tool calls — Ollama FC-Mechanismus schwächer als vLLM hermes |
| FC-4 | ❌ | ❌ | False claims statt honest negation |
| CHAT-1 | ✅ | ✅ | Instruction following OK |
| CHAT-2 | ✅ | ✅ | Multi-turn OK |
| PERF-1 | ✅ | ✅ | TTFT: 3.3s (8B), 4.7s (14B) — kein Think-Block-Overhead |
| PERF-3 | ✅ | ✅ | Decode OK |
| PERF-5 | ✅ | ✅ | TTFT mit Tools OK |
| RES-1 | ✅ | ✅ | VRAM: 40.6% (8B), 58.4% (14B) |
| RES-3 | ❌ | ❌ | Empty response — Ollama default num_ctx=2048 |
| **Total** | **11/14** | **10/14** | Ollama = Chat-tauglich, FC-untauglich |

### Spike Findings (Teil B)

| Finding | Detail | Impact |
|---------|--------|--------|
| WSL2 Mirrored Networking | localhost:8001 erreichbar von Windows | ✅ Spike A verified |
| WSL2 Docker Bridge | `wsl -d Ubuntu-24.04 -- docker run/stop/rm/inspect/logs` — alle Ops funktionieren von Windows | ✅ Spike G verified |
| Agent1 Prozessmodell | `subprocess.run` mit `["wsl", "-d", "Ubuntu-24.04", "--", "docker", ...]`. Detached für Agent-Betrieb, Foreground für Tests. Sauberer Shutdown, keine Zombies. | ✅ Spike G verified |
| vLLM 0.15.1 auf RTX 5090 | Startet mit `--gpu-memory-utilization 0.90` (0.95 → OOM durch Display Driver) | `0.90` als Default |
| Parser `qwen3_xml` | Broken in vLLM 0.15.1 — Tool Calls landen im Content statt in message.tool_calls | ❌ Nicht verwenden |
| Parser `hermes` | Funktioniert korrekt für Qwen3-14B NVFP4 | ✅ Default für ProArt |
| Qwen3-14B FC-Qualität | Tool Calls korrekt, Error Recovery, kein Halluzinieren | ✅ FC-tauglich |
| TTFT (Simple Completion) | ~23s inkl. Think-Block | Baseline, PERF-Tests ausstehend |
| Max Context mit Tools | ~31k Tokens nutzbar (32768 minus Schema-Overhead minus Antwort-Budget). 33733 → 400 Error. | ✅ Spike H verified |
| VRAM unter Last | Kein Drift: 22970 MiB über 3 aufeinanderfolgende High-Context-Requests. vLLM pre-allokiert KV-Cache. | ✅ Spike H verified |
| FC bei hohem Kontext | Tool-Calling funktioniert bei ~25k Tokens Input. Korrekte Args, kein Qualitätsverlust. | ✅ Spike H verified |

### Offene Spike-Tests

| Test | Was | Status |
|------|-----|--------|
| C | Ollama: Qwen3-8B + 14B FC-Test | ✅ Done (merged mit AP-6) — FC-schwach auf Ollama |
| G | Agent1-Simulation: Docker via wsl -d starten/stoppen | ✅ Done — alle 7 Schritte grün, Prozessmodell klar |
| H | VRAM/Kontext unter Last: 32k + Tool-Schemas | ✅ Done — 31k nutzbar, VRAM stabil, FC bei 25k+ OK |
| D | TRT-LLM in Docker | ⏳ P1 |
| E | SGLang in Docker | ⏳ P1 |
| F | Modell-Vergleich: Cogito, Phi-4, Falcon3 | ⏳ P1 |
| I | Parser-Vergleich: hermes vs. mistral | ⏳ P1 (hermes funktioniert, evtl. unnötig) |

### Triangle Review Feedback (für Backlog)

ChatGPT + Gemini haben die v0-Assessments als "Phase 1: Admission Gate" approved. Für Phase 2 "Suitability Assessments" empfohlen:
- Error Recovery / Tool Failure Handling
- Format Discipline
- Evidence Discipline
- Chain Control
- Role Fit (Fast Worker, Heavy Worker, Thinker, Architect)

→ Nicht in v0, aber in Epoptis Phase 2 Backlog.

---

## 8. Implementierungsreihenfolge (Original-Plan)

| AP | Inhalt | Aufwand |
|----|--------|---------|
| AP-0 | `Gepetto/Epoptis/assessment/` Verzeichnisstruktur + config.py mit Device-Profilen | Klein |
| AP-1 | tool_schema.py + preflight.py (portiert, device-parametriert) | Mittel |
| AP-2 | runner.py (CLI, Multi-Turn-Loop aus spike_runner.py) | Mittel |
| AP-3 | infra.py + fc.py (INFRA-1..4, FC-1/2/4) | Mittel |
| AP-4 | perf.py + resources.py (PERF-1/3/5, RES-1/3) | Mittel |
| AP-5 | chat.py (CHAT-1/2) | Klein |
| AP-6 | Smoke-Test auf ProArt (mit Ollama, da bereits verified) | Klein |
| AP-7 | Runtime Reference Docs: `Workspace/FACT_SHEET_Spark_Runtime.md` + `Workspace/FACT_SHEET_ProArt_Runtime.md` — Device-Specs, Runtime-Pfade, Container-Images, Token/ENV, Start-Befehle, bekannte Probleme. Fact-Sheet-Stil, LLM-tauglich. Spark konsolidiert aus Bestand, ProArt entsteht aus Spike-Erkenntnissen. | Mittel |

---

## 9. Architektonische Einordnung

| Aspekt | Entscheidung |
|--------|-------------|
| **Domain** | Epoptis (Beobachtung + Bewertung) — erster Bewohner |
| **Abgrenzung S0** | S0 = Identität + Registry ("wer bist du"). Epoptis = Bewertung ("was kannst du"). S0 kann auf Summaries referenzieren, enthält aber keine Assessment-Daten. |
| **Abgrenzung EC** | EC/Agent = Runtime-Lifecycle. Epoptis = Eignungsprüfung vor/nach Deployment. |
| **Target Architecture** | Epoptis als Domain existiert in TA v1.1. Assessment ist der erste konkrete Baustein. Kein §8-Verstoß. |
| **Namenslogik** | Der Domain-Name markiert die Richtung, nicht den Reifegrad. Der Inhalt wächst schrittweise. Frühe Bausteine landen direkt im richtigen Kasten statt in Zwischenräumen. |
| **Scope-Schutz** | Epoptis ist NICHT das Logarchiv. Nur strukturierte Verfahren mit Ergebnis dürfen hier leben (siehe §3.1a). |
