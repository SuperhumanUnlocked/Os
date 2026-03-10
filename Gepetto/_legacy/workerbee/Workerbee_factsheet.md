# Gepetto WorkerBee Core - Fact Sheet

**Component:** Gepetto.WorkerBee.Core  
**Fact Sheet Version:** v1.0.0  
**Describes Code Version:** v1.0.0  
**Last Updated:** 2025-12-25  
**Maintainer:** Mirko Kubin  
**Status:** Production-Ready

---

## Interface

### API (Library, not HTTP)

WorkerBee is a **library component**, not an HTTP service. Used by Gateway via Python import.

```python
from Gepetto.WorkerBee import WorkerBeeCore, WorkerConfig, OllamaConfig, QueryRequest

# Initialize
cfg = WorkerConfig(
    cordis_url="http://localhost:8081",
    ollama=OllamaConfig(
        primary="qwen2.5:32b-instruct-q4_K_M",
        fallback=["llama3.1:8b-instruct-q5_K_M"],
        timeout_ms=30000,
        temperature=0.7
    ),
    confidence_threshold=0.7
)

wb = WorkerBeeCore(cfg, cordis_client, ollama_client)

# Process query
request = QueryRequest(
    query="What is the CORDIS ingestion pipeline?",
    trust_level=3,
    mode="rag-lite"
)

response = wb.process(request)
# Returns: QueryResponse(answer, mode, confidence, sources, metadata)
```

### QueryRequest

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `query` | str | **required** | Natural language query (1-2000 chars) |
| `trust_level` | int | 3 | Trust level 1-5 (controls escalation) |
| `mode` | Mode | "rag-lite" | Processing mode ("rag-lite" or "strict") |
| `request_id` | str | auto-generated | UUID for correlation |

### QueryResponse

| Field | Type | Description |
|-------|------|-------------|
| `answer` | str | Generated response text |
| `mode` | ResponseMode | "LOCAL" or "ESCALATE" |
| `confidence` | float | Confidence score [0, 1] |
| `sources` | List[ScoredSnippet] | Top snippets used (max 3 displayed) |
| `metadata` | ResponseMetadata | Duration, model used, escalation reason |

---

## State

**Type:** Library (no persistent state)  
**Config:** Read from `System/gateway/config/worker_policy.yaml`  
**Dependencies:** CORDIS (8081), Ollama (11434)  
**Logging:** Structured JSON to stdout (event=workerbee_core_decision)

**State Machine Phases:**
1. **RETRIEVE** → CORDIS search (top_k based on intent)
2. **SCORE** → FTS + freshness ranking
3. **DECIDE** → Confidence vs threshold + trust level
4. **RESPOND** → Ollama generation OR escalation stub

**In-Memory Only:**
- No database
- No cache
- No session state
- Stateless per-request processing

---

## Dependencies

**Requires:**
- CORDIS on `http://127.0.0.1:8081` (FTS search endpoint)
- Ollama on `http://127.0.0.1:11434` (local LLM generation)
- Python 3.14+ with Pydantic 2.0+, httpx

**Used By:**
- Gateway (`Gepetto.System.gateway`) via direct import
- Future: Standalone WorkerBee API server (planned)

**Internal Modules:**
- `core.py` → Main orchestrator (state machine)
- `types.py` → Pydantic models (QueryRequest, QueryResponse, etc.)
- `intents.py` → Keyword-based intent classification
- `score.py` → Snippet confidence scoring
- `generate.py` → Deterministic prompt builder
- `adapters/cordis_client.py` → CORDIS HTTP client
- `adapters/ollama_client.py` → Ollama HTTP client with fallback chain

---

## Key Concepts

- **Intent:** Keyword-based classification (SEARCH, EXPLAIN, LIST, DESIGN, GENERAL)
- **Top-K:** Intent-specific retrieval depth (SEARCH=5, LIST=10, others=3)
- **Confidence:** Combined score (80% FTS relevance + 20% freshness), mean of top-3
- **Escalation:** confidence < 0.7 AND trust >= 3 → ESCALATE mode
- **Forced Local:** confidence < 0.7 AND trust < 3 → LOCAL mode (degraded)
- **Fail-Open:** No CORDIS snippets → LOCAL mode, confidence=0.0
- **Mode:** "rag-lite" (conversational) vs "strict" (evidence-only)
- **Fallback Chain:** Ollama tries primary model, then fallback[0], fallback[1], etc.
- **Synchronous:** All calls are blocking (no async/await in WorkerBee Core)

---

## Gotchas

- **Synchronous Blocking:** WorkerBee blocks on CORDIS + Ollama calls (no async)
- **No Retry Logic:** Failed CORDIS/Ollama calls fail-open immediately (no retries)
- **Intent First Match:** "list all files" → SEARCH (not LIST), order matters
- **Freshness Clamp:** Future timestamps treated as age=0 (no negative ages)
- **Flat FTS Distribution:** All equal scores → 0.5 relevance (neutral)
- **Top-3 Only:** Confidence calculated from top-3 snippets (not all returned)
- **Excerpt Truncation:** Max 350 chars per snippet in prompt (not 500 from CORDIS)
- **No Path Leaking:** Prompts use repo-relative paths only (not D:\ai absolute)
- **Ollama Fallback:** If primary fails, tries all fallback models before raising
- **Trust Level Boundary:** trust=3 is threshold for escalation eligibility

---

## Invariants

- Intent classification MUST be deterministic (same query → same intent)
- Confidence MUST be in range [0, 1] (clamped at 1.0 for safety)
- Top-K MUST match intent (INTENT_TOPK_MAP is frozen)
- Escalation decision MUST respect trust level (trust < 3 → forced local)
- Ollama fallback chain MUST be exhausted before raising AllModelsUnavailable
- Snippet excerpts MUST be truncated to 350 chars max in prompts
- Fail-open MUST return LOCAL mode (never raise on missing snippets)
- CORDIS search failures MUST fail-open to empty snippet list
- Scoring MUST normalize FTS scores via min-max (avoid raw score variance)
- Prompt MUST NOT leak absolute paths (only repo-relative)

---

## Test/Smoke

```python
# Unit tests
cd Gepetto/WorkerBee
pytest tests/ -v

# Smoke test (requires CORDIS + Ollama running)
from Gepetto.WorkerBee import WorkerBeeCore, QueryRequest
from Gepetto.WorkerBee.adapters import CordisClient, OllamaClient

cordis = CordisClient("http://localhost:8081")
ollama = OllamaClient(config)
wb = WorkerBeeCore(config, cordis, ollama)

req = QueryRequest(query="test", trust_level=3)
resp = wb.process(req)

assert resp.mode in ["LOCAL", "ESCALATE"]
assert 0.0 <= resp.confidence <= 1.0
assert resp.metadata.duration_ms > 0
```

---

## Architecture

```
┌──────────────────────────────────────────────────────┐
│             WorkerBeeCore (core.py)                  │
│         Synchronous State Machine                    │
├──────────────────────────────────────────────────────┤
│                                                      │
│  ┌────────────────────────────────────────────┐    │
│  │  Phase 1: RETRIEVE (intents.py)            │    │
│  │  • classify_intent(query) → Intent         │    │
│  │  • topk_for_intent(intent) → int           │    │
│  │  • CORDIS.search(query, top_k) → snippets  │    │
│  └────────────┬───────────────────────────────┘    │
│               │                                     │
│  ┌────────────▼───────────────────────────────┐    │
│  │  Phase 2: SCORE (score.py)                 │    │
│  │  • score_snippets() → ScoredSnippet[]      │    │
│  │  • calculate_confidence() → float [0,1]    │    │
│  │    Formula: 0.8*rel + 0.2*fresh            │    │
│  └────────────┬───────────────────────────────┘    │
│               │                                     │
│  ┌────────────▼───────────────────────────────┐    │
│  │  Phase 3: DECIDE                           │    │
│  │  • confidence >= 0.7 → RESPOND             │    │
│  │  • confidence < 0.7 + trust >= 3 → ESCALATE│    │
│  │  • confidence < 0.7 + trust < 3 → FORCED   │    │
│  └────────────┬───────────────────────────────┘    │
│               │                                     │
│       ┌───────┴───────┐                            │
│       │               │                            │
│  ┌────▼────┐    ┌─────▼──────┐                    │
│  │ RESPOND │    │  ESCALATE  │                    │
│  │(gen.py) │    │   (stub)   │                    │
│  └────┬────┘    └────────────┘                    │
│       │                                            │
│  ┌────▼────────────────────────────────────┐      │
│  │  Ollama.generate(prompt, context)       │      │
│  │  • Primary: qwen2.5:32b                 │      │
│  │  • Fallback: llama3.1:8b → qwen2.5:7b   │      │
│  └─────────────────────────────────────────┘      │
│                                                    │
└────────────────────────────────────────────────────┘
         │                           │
    ┌────▼──────┐            ┌───────▼────────┐
    │  CORDIS   │            │     Ollama     │
    │ (port 8081)│            │  (port 11434)  │
    └───────────┘            └────────────────┘
```

---

## Intent Classification

| Intent | Keywords (EN) | Keywords (DE) | Top-K | Use Case |
|--------|---------------|---------------|-------|----------|
| SEARCH | search, find, show me, lookup | suche, finden, zeige mir | 5 | Broad retrieval |
| EXPLAIN | explain, what is, how does | erkläre, was ist | 3 | Detailed context |
| LIST | list, enumerate, show all | liste, auflisten, zeige alle | 10 | Comprehensive enum |
| DESIGN | design, architecture, build | entwerfen, architektur | 3 | Complex planning |
| GENERAL | (default) | (default) | 3 | Fallback |

**First Match Wins:**
```
"search for files" → SEARCH (not GENERAL)
"list all modules" → LIST (matches "list " pattern)
"all right, explain X" → EXPLAIN (not LIST - tightened patterns)
```

---

## Confidence Scoring

### Formula

```
rel_norm = (fts_score - min_fts) / (max_fts - min_fts)  # Min-max normalize
age_days = max(0, (now - mtime_utc).days)                # Clamp future timestamps
freshness = max(0, 1 - age_days/365)                     # Linear decay over 1 year
score = 0.8 * rel_norm + 0.2 * freshness                 # Weighted sum
confidence = mean(top3_scores)                            # Aggregate
```

### Hardening

- **Flat FTS:** All scores equal → `rel_norm=0.5` (neutral)
- **Future Timestamps:** Negative age → `age_days=0` (no penalty)
- **Empty Snippets:** confidence=0.0 (fail-open)

### Example

```
Snippet 1: fts=9.2, age=7 days  → rel=1.0, fresh=0.98 → score=0.996
Snippet 2: fts=8.5, age=30 days → rel=0.8, fresh=0.92 → score=0.824
Snippet 3: fts=7.8, age=90 days → rel=0.6, fresh=0.75 → score=0.630

Confidence = (0.996 + 0.824 + 0.630) / 3 = 0.817
```

---

## Decision Matrix

| Confidence | Trust Level | Result | Reason |
|-----------|-------------|--------|--------|
| ≥ 0.7 | Any | LOCAL | High confidence, use local model |
| < 0.7 | ≥ 3 | ESCALATE | Low confidence, trust allows escalation |
| < 0.7 | < 3 | LOCAL (forced) | Low confidence, no escalation permission |
| 0.0 | Any | LOCAL (fail-open) | No snippets found |

**Escalation Reasons:**
- `low_confidence_stub` → confidence < 0.7, trust ≥ 3
- `denied_stub` → confidence < 0.7, trust < 3
- `no_context_fail_open` → No CORDIS snippets
- `models_unavailable` → All Ollama models failed

---

## Prompt Modes

### RAG-Lite (Conversational)

```
You are a helpful assistant answering questions about the Gepetto project using the provided context.

Context:
- def scan_directory(path: str) -> List[str]... (Gepetto/CORDIS/tools/file_scanner.py:42-58)
- class WorkerBeeCore orchestrates retrieval... (Gepetto/WorkerBee/core.py:15-20)
- Pydantic models ensure type safety... (Gepetto/WorkerBee/types.py:1-10)

Question: What is the CORDIS ingestion pipeline?

Instructions: Answer concisely using the context above. Cite file paths inline when referencing specific information.
```

### Strict (Evidence-Only)

```
You are an assistant that ONLY answers based on provided evidence.

Evidence:
[1] def scan_directory(path: str) -> List[str]...
    Source: Gepetto/CORDIS/tools/file_scanner.py:42-58

[2] class WorkerBeeCore orchestrates retrieval...
    Source: Gepetto/WorkerBee/core.py:15-20

[3] Pydantic models ensure type safety...
    Source: Gepetto/WorkerBee/types.py:1-10

Question: What is the CORDIS ingestion pipeline?

Instructions: Answer using ONLY the evidence above. Reference evidence by number [1], [2], etc. If the evidence doesn't contain the answer, explicitly say so.
```

---

## Ollama Fallback Chain

```python
# Config
ollama:
  primary: "qwen2.5:32b-instruct-q4_K_M"
  fallback:
    - "llama3.1:8b-instruct-q5_K_M"
    - "qwen2.5:7b-instruct-q5_K_M"
  timeout_ms: 30000
  temperature: 0.7

# Execution
try:
    response = ollama.generate(prompt, context, mode)
    model_used = ollama.last_model_used  # "qwen2.5:32b-instruct-q4_K_M"
except AllModelsUnavailable:
    # All 3 models failed
    # Escalate if trust >= 3, else degrade locally
    pass
```

**Fallback Logic:**
1. Try `primary` (qwen2.5:32b)
2. On failure, try `fallback[0]` (llama3.1:8b)
3. On failure, try `fallback[1]` (qwen2.5:7b)
4. If all fail → raise `AllModelsUnavailable`

---

## Logging Example

```json
{
  "event": "workerbee_core_decision",
  "request_id": "550e8400-e29b-41d4-a716-446655440000",
  "intent": "explain",
  "top_k": 3,
  "confidence": 0.8174,
  "threshold": 0.7,
  "decision": "LOCAL",
  "reason": null,
  "model_used": "qwen2.5:32b-instruct-q4_K_M",
  "duration_ms": 1250
}
```

---

## Configuration

### worker_policy.yaml

```yaml
ollama:
  primary: "qwen2.5:32b-instruct-q4_K_M"
  fallback:
    - "llama3.1:8b-instruct-q5_K_M"
    - "qwen2.5:7b-instruct-q5_K_M"
  timeout_ms: 30000
  temperature: 0.7

confidence_threshold: 0.7
```

### Usage in Code

```python
from Gepetto.WorkerBee import WorkerConfig, OllamaConfig

config = WorkerConfig(
    cordis_url="http://localhost:8081",
    ollama=OllamaConfig(
        primary="qwen2.5:32b-instruct-q4_K_M",
        fallback=["llama3.1:8b-instruct-q5_K_M"],
        timeout_ms=30000,
        temperature=0.7
    ),
    confidence_threshold=0.7
)
```

---

## Maintenance

**No Runtime State:** Stateless library, no maintenance needed  
**Config Updates:** Edit `worker_policy.yaml`, restart Gateway  
**Model Updates:** Install new Ollama models, update `worker_policy.yaml`  
**Debugging:** Check structured logs (event=workerbee_core_decision)  
**Health Check:** `ollama_client.health_check()` (2s timeout)

---

## Future Extensions

- Async/await support for non-blocking operation
- Streaming response generation
- Multi-snippet evidence synthesis (LLM-driven)
- Intent classification via lightweight ML model
- Confidence calibration based on post-hoc validation
- Snippet re-ranking via cross-encoder
- HTTP API server wrapper (standalone deployment)
- Caching layer for repeated queries
- Metrics export (Prometheus)
