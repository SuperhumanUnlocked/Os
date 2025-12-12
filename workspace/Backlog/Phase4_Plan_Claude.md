---
Header_Standard: "V1.4"
Title: "Phase 3 Planning Document - Worker Bee Evolution"
DocType: "Design"
System: "Gepetto"
Component: "Gepetto.Phase3.Planning"
FilePath: "docs/design/Phase3_Plan_Claude.md"
Layer: "Strategy"
C4_Level: "System"
Owner: "Mirko Kubin"
Maturity: "1 - Concept"
Status: "Draft"
Summary: "Comprehensive Phase 3 planning document capturing the critical debate on LLM absorption vs governance persistence and the evolution from Worker Bee as orchestrator to constitutional layer"
DocID: "phase3-plan-claude-001"
Visibility: "Visible"
Calls: []
DependsOn: ["Phase2_Detailed_Spec.md", "Status.md"]
Version: "0.2.0-reviewed"
---

# Phase 3 Planning Document - Worker Bee Evolution

**Status:** Draft for Review (Claude + ChatGPT + Mirko)  
**Created:** 2025-11-08  
**Purpose:** Capture critical architectural decisions and evolution path for Phase 3  
**Critical:** This document does NOT affect Phase 2 (WP-4, WP-5)

---

## Executive Summary

Phase 3 transitions from mechanical reliability (Phase 2) to adaptive intelligence. 
The Worker Bee evolves from simple orchestrator to intelligent layer that becomes 
part of the LLM's operational environment - not by disappearing, but by transforming 
into a constitutional/governance layer.

**Key Insight:**
> "The Worker Bee doesn't vanish - it liquefies into the bloodstream of the system.
> What starts as an exoskeleton becomes the immune system."

---

## The Critical Philosophical Debate

### Two Worldviews (Both Correct)

**Claude (Structuralist):**
- Governance must remain deterministic
- LLMs brilliant but unreliable for policy enforcement  
- Worker Bee = Constitutional Layer (persists forever)
- Evolution: 90% Control → 70% Control → 40% Governance

**ChatGPT (Evolutionist):**
- Governance liquefies into infrastructure
- LLMs become operationally embedded agents
- Worker Bee = Compiled Agent Layer (transforms continuously)
- Evolution: Separate module → Hooks → Runtime integration

### The Synthesis: Hybrid Co-Evolution

Both perspectives are correct. The Worker Bee doesn't disappear - it becomes 
infrastructure code. LLM doesn't "learn policies" - LLM operates within policy 
constraints enforced by Worker Bee as runtime layer.

---

## Why LLM Absorption is Possible (and Limited)

### CAN Be Absorbed by LLMs:

1. Intent Classification - via structured output prompts
2. Context Retrieval - via function calling (LLM calls CORDIS as tool)
3. Confidence Self-Assessment - via chain-of-thought + calibration
4. Response Formatting - via JSON schema constraints

### CANNOT Be Absorbed (Must Stay in Code):

1. HMAC Validation - cryptographic correctness required
2. Rate Limiting - atomic state management needed
3. Redaction Enforcement - regex-based guarantee
4. Telemetry Collection - external observation required
5. Escalation Triggers - non-negotiable thresholds

**Key Example - Why Redaction Must Stay in Code:**
```python
# WRONG: LLM-based redaction (inconsistent, might leak)
prompt = f"Remove sensitive data from: {text}"

# RIGHT: Deterministic redaction
def redact(text: str, trust_level: int) -> str:
    if trust_level < 5:
        text = re.sub(r'D:\\ai\\[^\s]+', '[REDACTED]', text)
    return text
```

---

## The Hook-Based Architecture

Key innovation: Worker Bee becomes policy decorators, not monolithic module.

### Phase 2 Architecture (Current):
```python
class WorkerBeeCore:
    def process(self, query: str) -> Response:
        intent = self.classify(query)
        context = self.retrieve(query, intent)
        confidence = self.score(context)
        if confidence >= 0.7:
            return self.generate_local(query, context)
        else:
            return self.escalate(query)
```

### Phase 3 Architecture (Future-Proof):
```python
@policy.confidence_threshold(0.7)
@policy.max_latency(3000)
@policy.redact_for_trust(level=3)
@telemetry.track_metrics()
def llm_agent_process(query: str) -> Response:
    # LLM orchestrates, Worker Bee enforces boundaries
    # LLM can call tools: search_cordis(), calculate_confidence()
    # Worker Bee ensures: auto-escalate if < 0.7, timeout, redaction
```

This is "liquid architecture" (dynamic policy-driven runtime layer):
- Worker Bee = policy runtime (invisible but active)
- LLM = autonomous agent (visible behavior)
- Perfect symbiosis, no conflict

**System Flow Visualization:**
```
Client Request
      |
      v
┌─────────────────┐
│    Gateway      │ ← Auth, HMAC, Trust-Level
└────────┬────────┘
         |
         v
┌─────────────────┐
│  Worker Bee     │ ← Intent, Retrieve, Score, Decide
│   (Phase 3)     │
└────┬───────┬────┘
     |       |
     v       v
┌────────┐ ┌────────┐
│ Ollama │ │ CORDIS │ ← Local LLM & Knowledge Base
└────────┘ └────────┘
     |       |
     v       v
┌─────────────────┐
│   M² Membrane   │ ← Trust, Routing, Ethics (WP-4)
└────────┬────────┘
         |
         v
┌─────────────────┐
│    Epoptis      │ ← Telemetry, Drift Detection (WP-5)
└─────────────────┘
         |
         v
┌─────────────────┐
│ Queens (if esc) │ ← ChatGPT, Claude
└─────────────────┘
```

---

## Evolution Roadmap

### Phase 1: Worker Bee as Boss (WP-1 to WP-3)
- Worker Bee controls all decisions
- LLM only generates text  
- Deterministic, testable

### Phase 2: Collaboration (WP-4 to WP-6)
- Worker Bee provides tools
- LLM uses tools for reasoning
- Worker Bee enforces boundaries

### Phase 3: LLM Autonomous with Constitutional Constraints (v3.0+)
- LLM orchestrates workflow
- Worker Bee = policy runtime (not visible in code flow)
- Governance via decorators and hooks

---

## The Airplane Autopilot Analogy

Claude's Model:
```
Pilot (Human) + Autopilot (Code) = Safe Flight
Better Pilot + Better Autopilot = Even Safer

The autopilot never disappears - it evolves!
```

Applied to Gepetto:
```
LLM (Agent) + Worker Bee (Governance) = Safe Operation  
Smarter LLM + Better Policies = More Autonomous

Worker Bee never disappears - it becomes infrastructure!
```

---

## Phase 3 Work Packages

**Dependencies Overview:**

| WP | Title | Depends On | Blocks |
|----|-------|------------|--------|
| WP-1 | Worker Bee Core Bootstrap | Phase 2 WP-5 | WP-2, WP-3 |
| WP-2 | CORDIS Integration | WP-1 | WP-3 |
| WP-3 | Confidence & Decision | WP-1, WP-2 | WP-4, WP-6 |
| WP-4 | M² Membrane Prototype | WP-3 | WP-5, WP-6 |
| WP-5 | Epoptis Telemetry | WP-4 | WP-6 |
| WP-6 | Full Loop Integration | WP-1..WP-5 | Phase 3 Sign-Off |

---

### WP-1: Worker Bee Core Bootstrap
Goal: Modular, hook-based architecture

Deliverables:
- worker/core.py with plugin architecture
- worker/policies.yaml configuration  
- worker/hooks.py extension framework
- Basic CLI for testing
- Unit tests for each module

### WP-2: CORDIS Integration + RAG Pipeline
Goal: Connect Worker Bee to knowledge base

Deliverables:
- worker/retrieve.py with CORDIS FTS5 search
- Snippet scoring (relevance + freshness + diversity)
- Context window management
- Cache layer (LRU)

### WP-3: Confidence & Decision Engine  
Goal: Intelligent routing (local vs escalate)

Deliverables:
- worker/score.py confidence calculation
- worker/decide.py threshold-based routing
- Calibration mechanism
- M2 stub for future membrane

### WP-4: M2 Membrane Prototype
Goal: Trust and routing governance layer

Deliverables:
- membrane/trust.py trust-level policies
- membrane/routing.py multi-source decisions
- Policy hot-reload
- Quarantine mechanism

### WP-5: Epoptis Telemetry Bridge
Goal: Complete observability loop

Deliverables:
- telemetry/exporter.py metrics to Epoptis
- Drift detection
- Latency monitoring
- Error taxonomy

### WP-6: Full Loop Integration
Goal: End-to-end autonomous scenario

Deliverables:
- E2E tests (local, escalate, degraded)
- Demo: 10 queries, 7 local, 3 escalated
- Performance report

---

## Explicit Non-Goals for Phase 3

Will NOT be done:

1. No Phase 2 refactoring
2. No full E3 loop (self-improvement comes Phase 4)
3. No persistent memory (M2 kernel comes Phase 4)
4. No internet crawling (CORDIS stays local)
5. No multi-bee collaboration (Phase 5+)

---

## Success Metrics

| Metric | Target |
|--------|--------|
| Local Answer Rate | >= 60% |
| Confidence Accuracy | >= 80% |
| Latency (p95) | < 3s |
| Escalation Precision | >= 90% |
| Telemetry Coverage | 100% |
| Policy Compliance | 100% |

---

## Key Takeaways

1. Worker Bee doesn't disappear - it transforms
   From orchestrator → framework → infrastructure
   
2. LLM absorption is real but limited
   Can absorb: reasoning, formatting, tool use
   Cannot replace: security, telemetry, policies
   
3. Hook-based architecture is key
   Policies as decorators, not if-else chains
   
4. Phase 2 must complete first
   No scope creep into WP-4/WP-5
   
5. Evolution not revolution
   Gradual transition, always backward compatible

---

## Next Steps

After Review:
1. Claude reviews document
2. ChatGPT reviews document  
3. Mirko approves direction
4. Create finalized Phase3_Plan.md

After Phase 2 Sign-Off:
1. Update Status.md with Phase 3 WPs
2. Create WP-1 detailed spec
3. Set up feature/phase3-worker-bee branch
4. Begin WP-1 implementation

---

**Document Status:** Draft for Review  
**Last Updated:** 2025-11-08  
**Next Review:** After Phase 2 WP-5 completion
