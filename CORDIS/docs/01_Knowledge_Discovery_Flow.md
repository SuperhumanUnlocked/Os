# Knowledge Discovery Flow

**How Knowledge Enters, Gets Evaluated, and Becomes Part of CORDIS**

> **Document Type:** Architecture - Core Process  
> **Status:** Draft v1.0  
> **Date:** 2025-10-11  
> **Source:** ChatGPT + Claude Collaboration

---

## 🎯 Purpose

This document describes the complete flow of how CORDIS/Gepetto:
1. Receives knowledge queries or new information
2. Checks existing knowledge (Meta-Nodes)
3. Discovers new knowledge (internal + external)
4. Evaluates quality (Evidence Gate + ILE)
5. Creates/updates Knowledge Nodes
6. Delivers validated answers

---

## 📋 Process Overview (10 Steps)

```
1. TRIGGER
   ↓
2. SCOPE & REFORMULATION
   ↓
3. META-CHECK (Local, Fast)
   ↓
4. MODE SELECTION (FAST/BALANCED/DEEP)
   ↓
5. DISCOVERY (Internal → External)
   ↓
6. EVIDENCE GATE (Quality Control)
   ↓
7. ILE EVALUATION (RKI Scoring)
   ↓
8. NODE DECISION & UPDATE
   ↓
9. ANSWER + PUBLISHING CONTRACT
   ↓
10. BACKGROUND TASKS (Maintenance)
```

---

## Step 1: TRIGGER

### Sources
- **User Query:** "How does our approval process work?"
- **Scheduled Refresh:** Nightly TTL check finds expired nodes
- **System Detection:** During answering, Gepetto detects uncertainty

### Configuration Parameters
```yaml
trigger:
  intent_classification: true  # FACTUAL | EXPLORATORY | TIME_SENSITIVE
  urgency_levels: [low, medium, high]
```

### Output
- Structured query
- Intent classification
- Priority level

---

## Step 2: SCOPE & REFORMULATION

### What Happens
Queen (Cloud LLM) reformulates the query into:
- 1-2 sentence summary
- Key terms/keywords
- Expected output format (e.g., "Brief action recommendation")
- Scope boundaries (what is NOT included)
- Time frame (timeless vs. current)

### Example
```
User: "How do we handle emergency approvals in Q4?"

Reformulated:
  Summary: "Emergency approval procedures for Q4 2025"
  Keywords: ["approval", "emergency", "exception", "Q4"]
  Output: "Step-by-step procedure with roles"
  Scope: "Only emergency cases, not standard workflow"
  Timeframe: "Q4 2025 specific"
```

### Configuration Parameters
```yaml
scope:
  max_summary_length: 150  # characters
  require_scope_box: true  # What's excluded
  require_timeframe: true
```

---

## Step 3: META-CHECK (Local, Fast ~100-200ms)

### What Happens
System checks if relevant Meta-Node exists:

```python
meta_node = find_meta_node(query_embedding)

if meta_node:
    check:
      - coverage: Does it cover the query scope?
      - freshness: Is TTL still valid?
      - quality: Is RKI above threshold?
```

### Decision Logic
```python
if confidence >= 0.80 AND fresh AND covers_query:
    → SUFFICIENT (proceed to FAST)
    
elif confidence >= 0.50 OR partial_coverage:
    → PARTIAL (proceed to BALANCED)
    
else:
    → MISSING/STALE (proceed to DEEP)
```

### Configuration Parameters
```yaml
meta_check:
  min_confidence_fast: 0.80
  min_confidence_balanced: 0.50
  max_age_days: 90
  coverage_threshold: 0.80
```

### Output
- Confidence score [0-1]
- Coverage map (what's covered, what's missing)
- Freshness status
- Decision: SUFFICIENT | PARTIAL | MISSING

---

## Step 4: MODE SELECTION

### Three Modes

#### FAST (Local Only)
- **When:** Confidence ≥ 0.80, Fresh, Full coverage
- **Time:** < 3 seconds
- **Sources:** Existing Meta-Nodes only
- **Use Case:** "What is Pythagorean theorem?"

#### BALANCED (Local + Internal Search)
- **When:** 0.50 ≤ Confidence < 0.80, OR coverage gaps
- **Time:** 3-8 seconds
- **Sources:** Meta-Nodes + Internal discovery (files, DB, Confluence)
- **Use Case:** "Our approval process - what about emergencies?"

#### DEEP (Full Discovery)
- **When:** Confidence < 0.50, OR stale, OR TIME_SENSITIVE intent
- **Time:** 20-90 seconds
- **Sources:** Internal + External (web, papers, APIs)
- **Use Case:** "Latest EU AI Act changes?"

### Automatic Selection
```python
def select_mode(meta_check_result, intent):
    if meta_check_result == "SUFFICIENT":
        return "FAST"
    
    elif meta_check_result == "PARTIAL":
        return "BALANCED"
    
    elif meta_check_result == "MISSING":
        return "DEEP"
    
    # Override for urgent queries
    if intent == "TIME_SENSITIVE":
        return max(current_mode, "BALANCED")
    
    if intent == "EXPLORATORY":
        return "DEEP"
```

### Configuration Parameters
```yaml
modes:
  fast_max_time_s: 3
  balanced_max_time_s: 8
  deep_max_time_s: 90
  
  intent_overrides:
    TIME_SENSITIVE: BALANCED  # minimum
    EXPLORATORY: DEEP
```

---

## Step 5: DISCOVERY

### Discovery Order (Efficiency)
```
1. Internal Sources (Fast, Trusted)
   ↓
2. External Sources (Slower, Filtered)
   Only if internal insufficient
   ↓
3. META Discovery (AI-Generated) 🔮
   Phase 2 feature - see below
```

### Internal Discovery
**Sources:**
- File shares (PDF, DOCX, XLSX)
- Wikis (Confluence, Notion, SharePoint)
- Databases (SQL, NoSQL)
- Communication (Email, Slack, Teams archives)
- Code repos (GitHub, GitLab)
- Lab notebooks, research data

**Process:**
1. Keyword search
2. Semantic search (embeddings)
3. Extract relevant passages
4. Create candidate list

### External Discovery
**Sources:**
- Scientific: arXiv, DOI, PubMed
- Standards: ISO, NIST, IEEE
- Web: News, blogs (filtered)
- Data: Open datasets, benchmarks

**Process:**
1. Web search (filtered by whitelist)
2. API calls (rate-limited)
3. Parse results
4. Create candidate list

### META Discovery 🔮 (Future - Phase 2)

**Status:** Planned for Q2 2025  
**See:** [META Discovery Design](../future/META_Discovery_Design.md)

**What it does:**
- **Synthesizes NEW knowledge** from existing nodes
- **Discovers patterns** across knowledge domains
- **Generates hypotheses** through reasoning
- **Creates connections** not found in sources

**Examples:**
```
Node A + Node B → META discovers connection C
Pattern analysis → META generates hypothesis H
Thesis + Antithesis → META synthesizes S
```

**Key Difference:**
- Internal/External: **Retrieval** (finding existing knowledge)
- META: **Creation** (generating new knowledge)

**Phase 1 Preparation:**
System designed with extension points to add META later without refactoring.

**Learn More:** See [META Discovery Design](../future/META_Discovery_Design.md) for:
- Use cases & examples
- META-RKI formula
- Hallucination prevention
- Validation workflow
- Implementation roadmap

### Configuration Parameters
```yaml
discovery:
  internal_timeout_ms: 4000
  external_timeout_ms: 15000
  max_sources_per_tier: 3
  max_parallel_requests: 6
```

### Output
- Candidate sources list
- Excerpts/summaries per candidate
- Metadata (URL, date, author, type)

---

## Step 6: EVIDENCE GATE

### Purpose
Quality control checkpoint - prevents garbage from entering the system.

### Classification: Tier System

**Tier 1 (Primary Sources):**
- Peer-reviewed papers (DOI)
- Official standards (ISO, NIST)
- Government documents
- Min transparency: 0.80

**Tier 2 (Secondary Sources):**
- Professional publications
- Industry reports
- University websites
- Min transparency: 0.60

**Tier 3 (Context Sources):**
- News articles
- Credible blogs
- Wikipedia
- Min transparency: 0.40

### Checks
1. **Domain Whitelist:** Is source on allowed list?
2. **Tier Classification:** Auto-detect via DOI, domain, metadata
3. **Rate Limiting:** Per-domain, per-identity limits
4. **Content Validation:** MIME type, size, language

### Decision
```python
if passes_all_checks:
    → PASS (continue to ILE)
else:
    → QUARANTINE (manual review queue)
```

### Configuration Parameters
```yaml
evidence_gate:
  domain_whitelist:
    tier1: ["doi.org", "arxiv.org", "nist.gov"]
    tier2: ["acm.org", "ieee.org", "nature.com"]
    tier3: ["reuters.com", "stackoverflow.com"]
  
  rate_limits:
    per_minute: 30
    per_domain_per_minute: 5
  
  min_transparency:
    tier1: 0.80
    tier2: 0.60
    tier3: 0.40
```

### Output
- PASS/QUARANTINE decision per source
- Tier assignment
- Transparency score
- Filtered candidate list

---

## Step 7: ILE EVALUATION (RKI Scoring)

### Purpose
Evaluate knowledge quality through 6 layers.

### RKI Formula
```
RKI = Transparency × (
    w₁ × Formal_Coherence +
    w₂ × Semantic_Depth +
    w₃ × Emergence +
    w₄ × Dialectical_Depth +
    w₅ × Reality_Resonance
)
```

### Layer Evaluations

**Layer 1: Formal Coherence**
- Logical consistency
- No contradictions
- Clear definitions

**Layer 2: Semantic Depth**
- Concept complexity
- Technical sophistication
- Non-trivial insights

**Layer 3: Conceptual Emergence**
- Novelty
- New connections
- Synthesis quality

**Layer 4: Dialectical Depth**
- Considers opposing views
- Balanced perspective
- Resolves tensions

**Layer 5: Reality Resonance**
- Physical: Empirical support
- Symbolic: Theoretical grounding
- Cognitive: Expert consensus

**Layer 6: Transparency**
- Source attribution
- Method disclosure
- Data availability

### Configuration Parameters
```yaml
rki:
  weights:
    formal: 0.20
    semantic: 0.25
    emergence: 0.15
    dialectical: 0.15
    resonance: 0.25
  
  thresholds:
    active: 0.70
    provisional: 0.50
```

### Output
- RKI score [0-1]
- Component scores per layer
- Coverage map (what's covered, what's missing)
- Uncertainty indicators

---

## Step 8: NODE DECISION & UPDATE

### Create vs. Update Decision
```python
if meta_node_exists:
    if new_rki > old_rki OR fills_gap:
        → UPDATE existing node
    else:
        → KEEP existing, add alternative view
else:
    → CREATE new node
```

### Node Properties
```python
class MetaNode:
    id: str
    topic: str
    scope: dict
    rki_score: float
    timestamp: datetime
    ttl_days: int
    sources: list
    coverage_map: dict  # covered/missing/uncertain
    dialectic_status: str  # thesis/antithesis/synthesis/tension
    version: int
```

### Configuration Parameters
```yaml
node_lifecycle:
  ttl_default: 180  # days
  max_versions: 3
  auto_archive_below_rki: 0.40
```

### Output
- New/updated Meta-Node
- Version history
- Change log

---

## Step 9: ANSWER + PUBLISHING CONTRACT

### Answer Components
1. **Content:** The actual answer
2. **Confidence:** RKI score
3. **Sources:** Citations
4. **Scope:** What this answer covers
5. **Gaps:** What's still missing/uncertain
6. **Valid Until:** TTL expiration
7. **Next Review:** Scheduled refresh date

### Publishing Contract Example
```yaml
answer:
  content: |
    Emergency approvals follow these steps:
    1. Manager approval required within 4 hours
    2. Budget limit: €10,000
    3. Post-approval documentation within 48h
  
  confidence: 0.85
  
  sources:
    - type: internal
      file: "Approval_Policy_v2.3.pdf"
      date: "2024-10-15"
    
    - type: internal
      confluence: "Emergency Procedures"
      author: "J. Schmidt"
  
  scope: "Emergency approvals Q4 2025, Team X only"
  
  gaps:
    - "External vendor approvals not covered"
    - "IT security exceptions unclear"
  
  uncertainty: "Budget limits may have changed in Nov 2024"
  
  valid_until: "2025-01-15"
  next_review: "2024-12-01"
```

### Configuration Parameters
```yaml
publishing:
  require_sources: true
  min_citations_for_claims: 2
  require_scope: true
  require_gaps_declaration: true
  review_interval_days: 30
```

---

## Step 10: BACKGROUND TASKS

### Nightly Refresh (Automated)
```python
for node in all_nodes:
    if node.age > ttl_days:
        if node.usage_count_30d > 5:  # Frequently used
            queue_for_refresh(node, priority="HIGH")
        else:
            mark_for_review(node)
```

### Weekly Audit (Automated)
```python
problem_nodes = [
    node for node in all_nodes
    if (node.rki < 0.60 OR
        (node.usage_high AND node.age_high))
]

generate_report(problem_nodes)
notify_stewards(problem_nodes)
```

### Learning Hooks (Continuous)
```python
# User feedback
if user_says_incorrect(answer):
    node.confidence -= 0.10
    node.priority = "HIGH_REVIEW"

# Gap detection
if query_not_answered(query):
    create_gap_marker(query)
    trigger_discovery(query, mode="DEEP")
```

### Configuration Parameters
```yaml
background:
  refresh_cron: "0 3 * * *"    # 03:00 daily
  audit_cron: "0 4 * * 0"      # 04:00 Sunday
  
  refresh_criteria:
    min_usage_count: 5
    max_age_days: 90
    min_rki: 0.60
```

---

## 🎯 Special Case: Research Document Validation

### Scenario
Research team creates new document with novel findings.
Want to validate against internal + external knowledge.

### Process Flow
```
1. TRIGGER: New document uploaded to research folder
   ↓
2. SCOPE: Extract claims, hypotheses, measurements
   ↓
3. META-CHECK: Do we have nodes covering these claims?
   ↓
4. MODE: Usually DEEP (validate thoroughly)
   ↓
5. DISCOVERY: Internal lab data + external papers
   ↓
6. EVIDENCE GATE: Classify all supporting evidence
   ↓
7. ILE: Evaluate each claim separately
   ↓
8. NODE: Create validation report node
   ↓
9. OUTPUT: Validation Report (Publishing Contract)
   - Claim Matrix (covered/partial/open)
   - Conflicts with existing knowledge
   - Gaps requiring more research
   - Recommendations
```

---

## 📊 Key Metrics

### Performance Metrics
- **Meta-Check Speed:** < 200ms target
- **FAST Mode:** < 3s total
- **BALANCED Mode:** < 8s total
- **DEEP Mode:** < 90s total

### Quality Metrics
- **False Positive Rate:** < 5% (bad content accepted)
- **False Negative Rate:** < 10% (good content rejected)
- **Coverage Accuracy:** > 80% (gaps correctly identified)

### Efficiency Metrics
- **Cache Hit Rate:** > 60% (queries answered from Meta-Nodes)
- **Discovery Efficiency:** > 70% (relevant sources found)
- **Node Freshness:** > 80% (within TTL)

---

## 🔧 Configuration Summary

**8 Core Parameters (Minimum):**
1. `min_rki_active`: 0.70
2. `max_age_days`: 90
3. `mode_max_time_s`: FAST 3s / BALANCED 8s / DEEP 90s
4. `max_sources_per_tier`: 3
5. `allowed_domains`: Whitelist
6. `tiers_min_transparency`: T1=0.80, T2=0.60, T3=0.40
7. `ttl_default`: 180 days
8. `review_interval_days`: 30

---

## 🔗 Related Documents

- [Knowledge Governance](02_Knowledge_Governance.md) - How knowledge is protected and shared
- [Architecture Map](../overview/Architecture_Map.md) - High-level overview
- [Config Reference](../config/cordis_config.yaml) - Full parameter list
- [Challenge Documentation](../../CORDIS_ILE_v2.1_Challenges/00_Overview.md) - Detailed design decisions

---

**Document Status:** Draft v1.0  
**Next Review:** After initial implementation  
**Maintainer:** Architecture Team
