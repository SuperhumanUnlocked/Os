# META Discovery Design

**AI-Generated Emergent Knowledge through Synthesis**

> **Document Type:** Future Feature - Design Specification  
> **Status:** Planned for Phase 2 (Q2 2025)  
> **Date:** 2025-10-11  
> **Prerequisites:** Phase 1 implementation complete

---

## 🎯 Vision

**META Discovery enables Gepetto to become an emergent, independent AI that:**
- Synthesizes NEW knowledge from existing nodes
- Discovers patterns across knowledge domains
- Generates hypotheses through reasoning
- Evolves understanding beyond source material

**Core Principle:** AI doesn't just retrieve - it **thinks and creates**.

---

## 🧠 What is META?

### Definition
**META = AI-Generated Knowledge from Synthesis**

Not:
- ❌ Summarizing sources
- ❌ Retrieving existing nodes
- ❌ Paraphrasing content

But:
- ✅ Creating NEW connections
- ✅ Discovering patterns
- ✅ Generating hypotheses
- ✅ Synthesizing contradictions

---

## 💡 Use Cases

### Use Case 1: Cross-Domain Connection
```
INPUT:
  Node A (Quantum Computing): "RSA encryption vulnerable to Shor's algorithm"
  Node B (Blockchain): "Bitcoin uses RSA-2048 for signatures"

META DISCOVERS:
  → Node C: "Bitcoin security at risk from quantum computing advances"
  
Provenance: [A, B] → C (AI-synthesized)
Confidence: 0.75 (high logical coherence, needs validation)
```

### Use Case 2: Pattern Recognition
```
INPUT:
  50 nodes about successful projects
  
META ANALYZES:
  Common patterns:
  - Team size < 7 people
  - Daily standups
  - Iterative delivery
  
META GENERATES:
  → Hypothesis: "Small teams with frequent sync are 2x more likely to succeed"
  
Provenance: Statistical analysis of [Node 1...50]
Confidence: 0.68 (needs empirical validation)
```

### Use Case 3: Dialectic Synthesis
```
INPUT:
  Thesis (Node A): "Microservices improve scalability"
  Antithesis (Node B): "Microservices increase complexity"
  
META SYNTHESIZES:
  → Synthesis: "Microservices optimal for teams >10, monoliths for teams <10"
  
Provenance: Dialectic resolution [A, B] → C
Confidence: 0.70 (logical synthesis, needs case studies)
```

### Use Case 4: Hypothesis Generation
```
INPUT:
  Node A: "AI models improve with more data"
  Node B: "Gemini 2.0 trained on multimodal data"
  Node C: "GPT-4 primarily text-trained"
  
META HYPOTHESIZES:
  → "Multimodal training may explain Gemini's vision superiority"
  
Provenance: Inductive reasoning [A, B, C] → H
Confidence: 0.60 (speculative, needs verification)
Status: HYPOTHESIS (requires validation)
```

---

## 🏗️ Architecture Extension

### Current Discovery Flow (Phase 1)
```
Trigger → Meta-Check → Discovery → Evidence Gate → ILE → Node Creation
                          │
                          └─→ Internal | External
```

### With META (Phase 2)
```
Trigger → Meta-Check → Discovery → Evidence Gate → ILE → Node Creation
                          │                              │
                          ├─→ Internal                   │
                          ├─→ External                   │
                          └─→ META ──────────────────────┘
                               │
                               ├─→ Cross-Node Synthesis
                               ├─→ Pattern Recognition
                               ├─→ Dialectic Resolution
                               └─→ Hypothesis Generation
```

---

## 🔬 META Discovery Modes

### Mode 1: On-Demand Synthesis
**Trigger:** User asks for synthesis
```
User: "What patterns emerge from our Q4 incidents?"
→ META analyzes all Q4 incident nodes
→ Generates pattern summary
→ Creates META-Node with findings
```

**Configuration:**
```yaml
meta_discovery:
  on_demand:
    enabled: true
    trigger_phrases:
      - "patterns"
      - "connections"
      - "synthesis"
      - "hypothesis"
      - "what emerges"
    max_analysis_nodes: 100
    timeout_s: 30
```

### Mode 2: Background Analysis
**Trigger:** Scheduled (nightly)
```
04:00 Daily:
  → Analyze nodes created/updated in last 24h
  → Look for cross-references
  → Identify contradictions
  → Generate synthesis candidates
  → Queue for steward review
```

**Configuration:**
```yaml
meta_discovery:
  background:
    enabled: true
    schedule: "0 4 * * *"
    max_hypotheses_per_run: 10
    min_confidence_threshold: 0.60
```

### Mode 3: Continuous (Future)
**Trigger:** Real-time on node update
```
Node added/updated:
  → Check if META-relevant
  → Trigger incremental analysis
  → Update affected META-Nodes
```

**Status:** Too expensive for Phase 2, consider Phase 3

---

## 📊 META-Node Structure

### Extended Node Schema

```python
class MetaNode(KnowledgeNode):
    # Core fields (inherited)
    id: str
    topic: str
    content: str
    rki_score: float
    
    # META-specific fields
    source_type: Literal["META"]
    meta_type: Literal[
        "SYNTHESIS",      # Combining multiple nodes
        "PATTERN",        # Discovered pattern
        "HYPOTHESIS",     # Testable prediction
        "CONNECTION",     # Cross-domain link
        "RESOLUTION"      # Dialectic synthesis
    ]
    
    # Provenance (CRITICAL)
    derivation_chain: list[str]  # [NodeA.id, NodeB.id, ...]
    reasoning_trace: str         # "Recognized pattern X → concluded Y"
    reasoning_method: str        # "inductive" | "deductive" | "abductive"
    
    # Validation
    validation_status: Literal[
        "GENERATED",      # Just created
        "UNDER_REVIEW",   # Steward reviewing
        "VALIDATED",      # Approved
        "REJECTED",       # Dismissed
        "SUPERSEDED"      # Better version exists
    ]
    validated_by: Optional[str]
    validated_at: Optional[datetime]
    
    # Confidence & Limits
    confidence: float            # 0-1, separate from RKI
    falsifiable: bool           # Can this be tested?
    speculative: bool           # Is this speculation?
    
    # Lifecycle
    requires_validation: bool = True
    auto_expire_days: int = 30   # Expire if not validated
```

---

## 🎯 META-RKI: Special Formula

### Problem
Standard RKI formula:
```
RKI = Transparency × (InnerLogic + Resonance)
```

**Issue:** META-Nodes have NO external source → Transparency = 0 → RKI = 0 ❌

### Solution: META-RKI Formula

```python
def calculate_meta_rki(meta_node):
    # Component 1: Logical Coherence (40%)
    logical_coherence = evaluate_reasoning(
        meta_node.reasoning_trace,
        meta_node.derivation_chain
    )
    
    # Component 2: Source Quality (30%)
    source_quality = mean([
        get_node(node_id).rki_score
        for node_id in meta_node.derivation_chain
    ])
    
    # Component 3: Novelty (20%)
    novelty = evaluate_novelty(
        meta_node.content,
        all_existing_nodes
    )
    
    # Component 4: Validation Status (10%)
    validation_bonus = {
        "GENERATED": 0.0,
        "UNDER_REVIEW": 0.3,
        "VALIDATED": 1.0,
        "REJECTED": 0.0,
        "SUPERSEDED": 0.0
    }[meta_node.validation_status]
    
    # Weighted sum
    meta_rki = (
        0.40 * logical_coherence +
        0.30 * source_quality +
        0.20 * novelty +
        0.10 * validation_bonus
    )
    
    # CRITICAL: Cap at 0.80
    # META can never be more trusted than source-based knowledge
    meta_rki = min(meta_rki, 0.80)
    
    return meta_rki
```

### Thresholds

```yaml
meta_rki:
  max_possible: 0.80        # Hard cap
  min_for_provisional: 0.50
  min_for_active: 0.65      # Higher than source-based (0.60)
  min_for_publish: 0.70     # Even higher for Hive
```

---

## 🛡️ Hallucination Prevention

### Guard 1: Logical Soundness Check

```python
def validate_reasoning(meta_node):
    # Extract premises and conclusion
    premises = [get_node(id) for id in meta_node.derivation_chain]
    conclusion = meta_node.content
    
    # Check logical validity
    checks = {
        'non_circular': not is_circular_reasoning(premises, conclusion),
        'sufficient_evidence': len(premises) >= 2,
        'no_contradiction': not contradicts_any(conclusion, premises),
        'valid_inference': is_valid_inference(premises, conclusion)
    }
    
    if not all(checks.values()):
        meta_node.status = "INVALID_REASONING"
        meta_node.confidence *= 0.5
        return False
    
    return True
```

### Guard 2: Speculation Detection

```python
def detect_speculation(meta_node):
    speculation_indicators = [
        'will be',
        'probably',
        'might',
        'could be',
        'likely',
        'possibly'
    ]
    
    if any(indicator in meta_node.content.lower() 
           for indicator in speculation_indicators):
        meta_node.speculative = True
        meta_node.confidence *= 0.8
        meta_node.requires_validation = True
```

### Guard 3: Falsifiability Check

```python
def check_falsifiability(meta_node):
    # Can this hypothesis be tested?
    if meta_node.meta_type == "HYPOTHESIS":
        if not is_testable(meta_node.content):
            meta_node.falsifiable = False
            meta_node.confidence *= 0.6
            meta_node.status = "UNTESTABLE"
```

### Guard 4: Contradiction Detection

```python
def check_contradictions(meta_node):
    # Does this contradict existing high-RKI nodes?
    contradictions = find_contradictions(
        meta_node,
        filter_nodes(rki_score__gte=0.80)
    )
    
    if contradictions:
        meta_node.status = "CONFLICTS_WITH_SOURCES"
        meta_node.confidence *= 0.5
        
        # Create dialectic pair
        for contradiction in contradictions:
            create_thesis_antithesis(
                antithesis=contradiction,  # Source wins
                thesis=meta_node,
                priority="SOURCE"
            )
```

---

## 👥 Validation Workflow

### Step 1: Generation
```
META Discovery runs
→ Creates META-Node
→ Status: GENERATED
→ Confidence: calculated
→ Queue for review
```

### Step 2: Steward Review
```
Steward sees:
  - Content
  - Derivation chain (traceable)
  - Reasoning trace
  - Confidence score
  - Potential conflicts

Steward options:
  → APPROVE: Status = VALIDATED, confidence += 0.2
  → REJECT: Status = REJECTED, archive
  → REQUEST_CHANGES: Status = UNDER_REVIEW, feedback
  → FLAG_SPECULATIVE: Mark as hypothesis only
```

### Step 3: Validation
```python
def validate_meta_node(meta_node, steward_decision):
    if steward_decision == "APPROVE":
        meta_node.validation_status = "VALIDATED"
        meta_node.validated_by = steward.id
        meta_node.validated_at = now()
        meta_node.confidence = min(meta_node.confidence + 0.2, 0.95)
        meta_node.rki_score = calculate_meta_rki(meta_node)
        
    elif steward_decision == "REJECT":
        meta_node.validation_status = "REJECTED"
        archive_node(meta_node)
        
    elif steward_decision == "REQUEST_CHANGES":
        meta_node.validation_status = "UNDER_REVIEW"
        notify_ai_system(meta_node, steward.feedback)
```

### Step 4: Auto-Expire
```python
# Daily task
for meta_node in get_unvalidated_meta_nodes():
    if (now() - meta_node.created_at).days > 30:
        meta_node.status = "EXPIRED"
        archive_node(meta_node)
```

---

## 🔄 Integration with Existing Systems

### Discovery Flow Integration

```python
def discovery_with_meta(query, mode):
    # Standard discovery
    internal_results = discover_internal(query)
    external_results = discover_external(query) if mode == "DEEP" else []
    
    # NEW: META discovery
    meta_results = []
    if should_trigger_meta(query):
        meta_results = meta_discovery(
            query=query,
            context_nodes=internal_results + external_results,
            mode="on_demand"
        )
    
    # Combine all sources
    all_results = internal_results + external_results + meta_results
    
    # Evidence Gate (META goes through too!)
    filtered = evidence_gate(all_results)
    
    return filtered
```

### Evidence Gate Adaptation

```python
def evidence_gate(sources):
    results = []
    
    for source in sources:
        if source.type == "META":
            # Special handling for META
            if source.confidence < 0.60:
                continue  # Too low confidence
            
            if not source.validated_by and source.speculative:
                source.tier = 3  # Context only
            elif source.validated_by:
                source.tier = 2  # Secondary (never tier 1)
            else:
                continue  # Unvalidated, skip
        else:
            # Standard evidence gate logic
            source.tier = classify_tier(source)
        
        results.append(source)
    
    return results
```

### Dialectics Integration

```python
# RULE: External sources ALWAYS win over META
def resolve_conflict(thesis, antithesis):
    if thesis.source_type == "META" and antithesis.source_type != "META":
        # External source beats META
        return {
            'winner': antithesis,
            'loser': thesis,
            'reason': "SOURCE_PRIORITY"
        }
    
    elif thesis.source_type == "META" and antithesis.source_type == "META":
        # Both META - compare confidence
        return {
            'winner': thesis if thesis.confidence > antithesis.confidence else antithesis,
            'reason': "CONFIDENCE"
        }
    
    else:
        # Standard dialectic resolution
        return standard_dialectic_resolution(thesis, antithesis)
```

---

## 📈 Metrics & Monitoring

### Quality Metrics

```python
meta_quality = {
    'total_generated': 250,
    'validated': 180,
    'rejected': 50,
    'under_review': 20,
    
    'validation_rate': 0.72,  # 72% approved
    'avg_confidence': 0.68,
    'avg_meta_rki': 0.71,
    
    'hallucination_incidents': 3,  # Validated but wrong
    'useful_insights': 150,        # Validated + cited
}
```

### Usage Metrics

```python
meta_usage = {
    'on_demand_triggers': 45,
    'background_runs': 30,
    'avg_analysis_time_s': 12,
    
    'patterns_discovered': 25,
    'syntheses_created': 80,
    'hypotheses_generated': 40,
    'connections_found': 105,
}
```

---

## ⚙️ Configuration

```yaml
meta_discovery:
  enabled: false  # Phase 2 feature
  
  modes:
    on_demand:
      enabled: true
      max_analysis_nodes: 100
      timeout_s: 30
    
    background:
      enabled: true
      schedule: "0 4 * * *"
      max_hypotheses_per_run: 10
    
    continuous:
      enabled: false  # Future
  
  rki:
    max_possible: 0.80
    min_for_provisional: 0.50
    min_for_active: 0.65
    min_for_publish: 0.70
  
  validation:
    require_steward_approval: true
    auto_expire_days: 30
    min_confidence_for_review: 0.60
  
  hallucination_guards:
    check_logical_soundness: true
    detect_speculation: true
    check_falsifiability: true
    detect_contradictions: true
  
  limits:
    max_derivation_chain_length: 5
    min_source_nodes: 2
    max_meta_nodes_per_day: 20
```

---

## 🚀 Implementation Roadmap

### Phase 2.1: Foundation (Q2 2025)
```
✅ META-Node schema
✅ META-RKI calculation
✅ Hallucination guards
✅ Validation workflow
```

### Phase 2.2: On-Demand (Q2 2025)
```
✅ Trigger detection
✅ Cross-node synthesis
✅ Pattern recognition
✅ Steward review UI
```

### Phase 2.3: Background (Q3 2025)
```
✅ Scheduled analysis
✅ Hypothesis generation
✅ Dialectic synthesis
✅ Auto-expire logic
```

### Phase 3: Continuous (Q4 2025+)
```
⏳ Real-time analysis
⏳ Incremental updates
⏳ Advanced reasoning
⏳ Self-improvement loops
```

---

## 🎯 Success Criteria

### Phase 2 Success = 
- ✅ 70%+ validation rate for META-Nodes
- ✅ < 5% hallucination incidents
- ✅ 50+ useful insights per month
- ✅ 0 security breaches from META
- ✅ Stewards report value

---

## 🔗 Related Documents

- **[Knowledge Discovery Flow](../architecture/01_Knowledge_Discovery_Flow.md)** - Main discovery process
- **[ILE Documentation](../../CORDIS_ILE_v2.1_Challenges/)** - Evaluation framework
- **[Dialectics](../../CORDIS_ILE_v2.1_Challenges/06_Dialectics.md)** - Conflict resolution

---

## 🧪 Extension Points (Phase 1 Preparation)

**To prepare for META in Phase 1, ensure:**

### 1. Node Schema Extensible
```python
class KnowledgeNode:
    source_type: str  # ADD: "INTERNAL" | "EXTERNAL" | "META"
    # ... rest stays same
```

### 2. Discovery Plugin Architecture
```python
class DiscoverySource:
    def discover(query): pass

# Easy to add later:
class MetaDiscoverySource(DiscoverySource):
    def discover(query):
        return meta_discovery(query)
```

### 3. Evidence Gate Aware
```python
def evidence_gate(source):
    if source.type == "META":
        return handle_meta_source(source)
    # ... standard logic
```

### 4. Provenance Tracking
```python
class Node:
    derivation_chain: list[str] = []  # Empty for non-META
    reasoning_trace: str = ""         # Empty for non-META
```

**Result:** When META is ready, plug it in without major refactoring!

---

**Document Status:** Design Specification  
**Implementation:** Phase 2 (Q2 2025)  
**Maintainer:** Architecture Team  
**Review:** Quarterly
