---
Header_Standard: "V1.4"
Title: "WP-3 Worker Bee Core - Design Note"
DocType: "Spec"
System: "Gepetto"
Component: "Gepetto.WorkerBee.Core"
FilePath: "workspace/WP3_Design_Note.md"
Layer: "Orchestration"
C4_Level: "Component"
Owner: "Mirko Kubin"
Author: "ChatGPT + Claude (6-Eyes)"
Created: "2025-11-09"
Maturity: "3 - Review"
Status: "Draft"
Summary: "1-page design spec for WP-3: Worker Bee Core as local Python library with state machine, snippet-based confidence scoring, and Ollama integration."
Version: "1.1.0"
DocID: "wp3designnote000000000000000000000"
Visibility: "Visible"
Calls: []
DependsOn:
  - "pip:pydantic@2.0+"
  - "service:CORDIS.8081"
  - "service:Ollama.11434"
---

# WP-3: Worker Bee Core — Design Note v1.1.0

**Goal:** Local reasoning engine (library, not service) for autonomous query handling.  
**Scope:** State machine, CORDIS retrieval, snippet-based confidence, Ollama generation, escalation stub.  
**Out of Scope:** HTTP endpoints (WP-4), Gateway integration (WP-4), actual external LLM calls (WP-4).

---

## 1. Architecture Decision

**What:** Python library under `Gepetto/WorkerBee/` (NOT `CORDIS/worker/`)  
**Why:** Reasoning belongs to Gepetto OS. CORDIS remains pure storage.  
**Interface:** `WorkerBeeCore.process(request) -> QueryResponse` (library call, not HTTP)

```
Gepetto/
├── WorkerBee/
│   ├── core.py              # State machine orchestrator
│   ├── intents.py           # Simple keyword-based intent classification
│   ├── retrieve.py          # CORDIS adapter wrapper
│   ├── score.py             # Snippet confidence scoring
│   ├── decide.py            # LOCAL vs ESCALATE threshold logic
│   ├── generate.py          # Ollama call wrapper with fallback chain
│   ├── types.py             # Pydantic models (QueryRequest, QueryResponse)
│   └── adapters/            # Adapters under WorkerBee namespace (no collision)
│       ├── cordis_client.py # HTTP client to CORDIS API (port 8081)
│       └── ollama_client.py # Thin Ollama client wrapper
└── tests/
    └── WorkerBee/
        ├── test_core.py
        ├── test_score.py
        └── smoke_test.py
```

**No Service in WP-3:**
- ❌ No port 8082
- ❌ No uvicorn/FastAPI
- ❌ No Gateway wiring
- ✅ Pure library: `from Gepetto.WorkerBee import WorkerBeeCore`

---

## 2. State Machine (5 Steps)

```
RECEIVED → RETRIEVE → SCORE → DECIDE → {LOCAL | ESCALATE} → RESPOND
```

### Implementation (core.py)

```python
class WorkerBeeCore:
    def __init__(self, config: WorkerConfig, cordis: CordisClient, ollama: OllamaClient):
        self.cfg = config
        self.cordis = cordis
        self.ollama = ollama
    
    def process(self, request: QueryRequest) -> QueryResponse:
        # 1. RECEIVED
        start_time = time.time()
        
        # 2. RETRIEVE - get snippets from CORDIS
        snippets = self.cordis.search(
            query=request.query,
            top_k=self._get_topk(request)
        )
        
        # 3. SCORE - calculate snippet relevance + confidence
        scored_snippets = score_snippets(snippets, request.query)
        confidence = calculate_confidence(scored_snippets)
        
        # 3.5 FAIL-OPEN - explicit rule for no context
        if not scored_snippets:
            return QueryResponse(
                answer="No project context found. Providing a generic answer based on general knowledge.",
                mode="LOCAL",
                confidence=0.0,
                sources=[],
                metadata=self._build_metadata(
                    request_id=request.request_id,
                    duration_ms=int((time.time() - start_time) * 1000),
                    escalation_reason="no_context_fail_open"
                )
            )
        
        # 4. DECIDE - local or escalate?
        if confidence < 0.7:
            if request.trust_level >= 3:
                # Escalation stub (no actual call in WP-3)
                return QueryResponse(
                    answer="Query complexity requires escalation (stub).",
                    mode="ESCALATE",
                    confidence=confidence,
                    sources=scored_snippets[:3],
                    metadata=self._build_metadata(
                        request_id=request.request_id,
                        duration_ms=int((time.time() - start_time) * 1000),
                        escalation_reason="low_confidence_stub"
                    )
                )
            else:
                # Forced local at low trust (denied escalation)
                forced_answer = self.ollama.generate(
                    prompt=self._build_prompt(request.query, scored_snippets[:3], request.mode),
                    context=scored_snippets[:3]
                )
                return QueryResponse(
                    answer=forced_answer,
                    mode="LOCAL",
                    confidence=confidence,
                    sources=scored_snippets[:3],
                    metadata=self._build_metadata(
                        request_id=request.request_id,
                        duration_ms=int((time.time() - start_time) * 1000),
                        escalation_reason="denied_stub"
                    )
                )
        
        # 5. LOCAL - generate with Ollama
        answer = self.ollama.generate(
            prompt=self._build_prompt(request.query, scored_snippets[:3], request.mode),
            context=scored_snippets[:3]
        )
        
        # 6. RESPOND
        return QueryResponse(
            answer=answer,
            mode="LOCAL",
            confidence=confidence,
            sources=scored_snippets[:3],
            metadata=self._build_metadata(
                request_id=request.request_id,
                duration_ms=int((time.time() - start_time) * 1000),
                model_used=self.ollama.last_model_used
            )
        )
```

---

## 3. Ollama Integration

**Model Fallback Chain (from YAML config, NOT hardcoded):**

**Config Location (WP-3):**
- **Primary:** `System/gateway/config/worker_policy.yaml` (read-only in WP-3)
- **Alternative:** `Gepetto/WorkerBee/config/worker_policy.yaml` (migrate to Gateway in WP-4)
- **Rationale:** Config colocated with Gateway for continuity; WP-3 consumes read-only.

```yaml
# System/gateway/config/worker_policy.yaml
ollama:
  primary: "qwen2.5:32b-instruct-q4_K_M"
  fallback:
    - "llama3.1:8b-instruct-q5_K_M"
    - "qwen2.5:7b-instruct-q5_K_M"
  timeout_ms: 30000
  temperature: 0.7
```

**Implementation (generate.py):**

```python
class OllamaClient:
    def __init__(self, config: OllamaConfig):
        self.models = [config.primary] + config.fallback
        self.timeout_ms = config.timeout_ms
        self.last_model_used = None
    
    def generate(self, prompt: str, context: List[SourceSnippet]) -> str:
        for model in self.models:
            try:
                response = ollama.generate(
                    model=model,
                    prompt=prompt,
                    options={
                        "timeout": self.timeout_ms,
                        "temperature": 0.7
                    }
                )
                self.last_model_used = model
                return response["response"]
            except (OllamaUnavailable, TimeoutError) as e:
                logger.warning(f"Model {model} failed: {e}, trying next...")
                continue
        
        # All models failed - return error instead of raising exception
        logger.error("All Ollama models unavailable")
        raise AllModelsUnavailable(
            "No Ollama models available. Try again later or check Ollama service."
        )
```

---

## 4. Confidence Scoring (Snippet-Based Only)

**WP-3 Scope:** Simple, no LLM self-assessment, no calibration complexity.

**Formula (score.py):**

```python
def calculate_confidence(scored_snippets: List[ScoredSnippet]) -> float:
    """
    Confidence = weighted mean of top-3 snippet scores
    Score = 0.8 * relevance_normalized + 0.2 * freshness_bonus
    """
    if not scored_snippets:
        return 0.0
    
    top3 = scored_snippets[:3]
    final_scores = []
    
    # Min-max normalization across ALL scored snippets (not just top-3)
    fts_all = [s.fts_score for s in scored_snippets]
    lo, hi = min(fts_all), max(fts_all)
    
    for snippet in top3:
        # Relevance: Min-max normalized to [0, 1]
        rel_norm = 0.0 if hi == lo else (snippet.fts_score - lo) / (hi - lo)
        
        # Freshness: Recency bonus based on mtime_utc (timezone-aware)
        age_days = (datetime.now(timezone.utc) - snippet.mtime_utc).days
        freshness = max(0, 1 - (age_days / 365))  # Linear decay over 1 year
        
        # Weighted combination
        final_score = 0.8 * rel_norm + 0.2 * freshness
        final_scores.append(final_score)
    
    # Mean of top-3
    confidence = sum(final_scores) / len(final_scores)
    return min(confidence, 1.0)
```

**Threshold:** 0.7 (from Phase2_Spec)
- `>= 0.7` → LOCAL
- `< 0.7` → ESCALATE (stub in WP-3, real in WP-4)

---

## 5. Intent Classification (Minimal)

**Approach:** Simple keyword heuristics (no ML in WP-3)

**Intent → top_k Mapping:**
- SEARCH: `top_k=5` (broad retrieval)
- EXPLAIN: `top_k=3` (detailed context)
- LIST: `top_k=10` (comprehensive)
- DESIGN: `top_k=3` (likely escalation candidate)
- GENERAL: `top_k=3` (default)

**Implementation (intents.py):**

```python
# Intent → top_k mapping (also used in retrieve.py)
INTENT_TOPK_MAP = {
    Intent.SEARCH: 5,
    Intent.EXPLAIN: 3,
    Intent.LIST: 10,
    Intent.DESIGN: 3,
    Intent.GENERAL: 3
}

def classify_intent(query: str) -> Intent:
    """
    Keyword-based intent classification.
    Output: Controls retrieval top_k and prompt template.
    """
    query_lower = query.lower()
    
    if any(kw in query_lower for kw in ["search", "find", "show me"]):
        return Intent.SEARCH  # top_k=5, simple retrieval
    
    elif any(kw in query_lower for kw in ["explain", "what is", "how does"]):
        return Intent.EXPLAIN  # top_k=3, detailed context
    
    elif any(kw in query_lower for kw in ["list", "enumerate", "all"]):
        return Intent.LIST  # top_k=10, comprehensive
    
    elif any(kw in query_lower for kw in ["design", "architecture", "build"]):
        return Intent.DESIGN  # Likely escalation candidate
    
    else:
        return Intent.GENERAL  # top_k=3, default
```

**Usage:** Only affects `top_k` parameter for CORDIS retrieval and prompt template selection. No complex routing logic.

**Prompt Templates (generate.py):**

```python
def build_prompt(query: str, snippets: List[SourceSnippet], mode: str) -> str:
    """
    Build prompt based on mode and context snippets.
    """
    if mode == "strict":
        # Formal: Bulleted source fingerprints (file:line)
        context = "\n".join([
            f"- {s.file_path}:{s.line_start}-{s.line_end}: {s.excerpt[:100]}..."
            for s in snippets
        ])
        return f"Using these sources:\n{context}\n\nAnswer: {query}"
    else:
        # rag-lite: Conversational, context summary
        context = "\n".join([s.excerpt for s in snippets])
        return f"Context:\n{context}\n\nQuestion: {query}"
```

---

## 6. Data Models (types.py)

```python
from pydantic import BaseModel, Field
from typing import Literal, Optional, List
from uuid import uuid4
from datetime import datetime

class QueryRequest(BaseModel):
    query: str
    trust_level: int = 3
    mode: Literal["rag-lite", "strict"] = "rag-lite"
    request_id: str = Field(default_factory=lambda: str(uuid4()))

class SourceSnippet(BaseModel):
    file_path: str
    line_start: Optional[int]
    line_end: Optional[int]
    excerpt: str
    fts_score: float
    mtime_utc: datetime  # CORDIS must return ISO 8601 with 'Z' (e.g., 2025-11-09T14:20:31Z)

class ResponseMetadata(BaseModel):
    request_id: str
    duration_ms: int
    model_used: Optional[str]
    snippet_count: int
    escalation_reason: Optional[str] = None

class QueryResponse(BaseModel):
    answer: str
    mode: Literal["LOCAL", "ESCALATE"]
    confidence: float
    sources: List[SourceSnippet]
    metadata: ResponseMetadata
```

---

## 7. Test Queries (5 for DoD)

```python
# tests/WorkerBee/smoke_test.py

TEST_QUERIES = [
    # 1. Simple - local success
    {
        "query": "What is the CORDIS ingestion pipeline?",
        "expected_mode": "LOCAL",
        "expected_min_sources": 2,
        "expected_confidence": ">= 0.7",
        "max_time_ms": 3000
    },
    
    # 2. Medium - local with context
    {
        "query": "How does the Worker Bee decide to escalate?",
        "expected_mode": "LOCAL",
        "expected_min_sources": 1,
        "expected_confidence": ">= 0.7",  # Must meet threshold
        "max_time_ms": 3000
    },
    
    # 3. Complex - escalation stub
    {
        "query": "Design a complete authentication system for microservices",
        "expected_mode": "ESCALATE",
        "expected_reason": "low_confidence_stub",
        "max_time_ms": 2000  # Fast, no generation
    },
    
    # 4. No context - fail-open local (explicit rule)
    {
        "query": "What is quantum computing?",
        "expected_mode": "LOCAL",
        "expected_sources": 0,  # CORDIS has nothing
        "expected_confidence": 0.0,  # Fail-open: always local when no context
        "expected_answer_prefix": "No project context found",
        "max_time_ms": 3000
    },
    
    # 5. Trust level 2 - escalation denied stub
    {
        "query": "Complex query requiring deep reasoning",
        "trust_level": 2,
        "expected_mode": "LOCAL",  # Forced local despite low confidence
        "expected_metadata": {"escalation_reason": "denied_stub"},
        "max_time_ms": 3000
    }
]
```

---

## 8. Definition of Done (WP-3)

```yaml
✅ Library API implemented: WorkerBeeCore.process(request) -> response
✅ State machine: RECEIVED → RETRIEVE → SCORE → DECIDE → RESPOND
✅ CORDIS retrieval via cordis_adapter.py (HTTP client to port 8081)
✅ Ollama integration with fallback chain (read from YAML)
✅ Snippet-based confidence scoring (0.8 * relevance + 0.2 * freshness)
✅ Escalation stub active when confidence < 0.7
✅ 5/5 test queries passed (p95 < 3s for local queries)
✅ No network dependencies except CORDIS (8081) and Ollama (11434)
✅ Unit tests: score.py, decide.py, retrieve.py
✅ Smoke test: End-to-end for all 5 test queries
✅ V1.4 headers in all files
✅ Rollback snippet documented
✅ Git commit + tag v2.6.0 (Phase-2/WP-3; Phase-3 starts at v3.x)
```

---

## 9. Out of Scope (Reserved for WP-4)

- ❌ HTTP/FastAPI endpoints
- ❌ Gateway integration
- ❌ Actual external LLM calls (Claude/ChatGPT)
- ❌ HMAC authentication
- ❌ Rate limiting
- ❌ Trust policy enforcement (beyond basic threshold check)

---

## 10. Rollback Snippet

```bash
# If WP-3 breaks existing functionality
cd D:/ai
git tag -d v2.6.0  # Remove tag
git reset --hard HEAD~1  # Revert commit
rm -rf Gepetto/WorkerBee  # Remove new code
rm -rf Gepetto/adapters
pytest CORDIS/tests/  # Verify CORDIS still works
```

---

## Summary

**What:** Local reasoning library (not service) with state machine and confidence scoring.  
**Where:** `Gepetto/WorkerBee/` (NOT under CORDIS)  
**How:** Snippet-based confidence, Ollama generation, escalation stub, YAML config.  
**Done When:** 5/5 queries < 3s, library API functional, tests pass.

---

**Go/No-Go Decision:** Ready for Claude implementation after approval.

**Version:** 1.1.0 (4 fixes + 2 clarifications from ChatGPT review)  
**Created:** 2025-11-09  
**Authors:** ChatGPT (design) + Claude (technical details)  
**Maintainer:** Mirko Kubin
