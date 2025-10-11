# CORDIS Architecture Map

**One-Page Overview of the Complete System**

> **Document Type:** Overview - Quick Reference  
> **Status:** Draft v1.1  
> **Date:** 2025-10-11  
> **Audience:** Technical & Non-Technical Stakeholders

---

## 🎯 What is CORDIS/Gepetto?

**CORDIS** = Coherent Organization of Reliable, Dialectical, and Integrated Systems  
**Gepetto** = The AI agent powered by CORDIS

**Mission:** Intelligent knowledge management that learns, validates, and evolves - protecting what's private, sharing what's valuable.

**Vision:** Create a distributed knowledge ecosystem where Worker Bees (local) and Queens (cloud) collaborate to enable the **Third Intelligence** - emergent intelligence through the friction between Human Intelligence and Artificial Intelligence.

---

## 🏗️ System Architecture (3-Phase Evolution)

### Phase Overview
```
Phase 1 (NOW):     Local Worker Bee only
Phase 2 (Q2 2025): Queens access Worker Bees  
Phase 3 (2026+):   Hive Network (distributed)
```

### Current Phase (Phase 1): Local Worker Bee

```
┌─────────────────────────────────────────────────────────┐
│           🐝 WORKER BEE (Phase 1 - NOW)                 │
│           Local LLM + CORDIS                            │
│─────────────────────────────────────────────────────────│
│                                                         │
│  USER ─► Query                                          │
│           ↓                                             │
│  ┌────────────────┐                                     │
│  │  Local LLM     │  (Ollama/Llama/Qwen/Mistral)       │
│  │  Orchestration │                                     │
│  └───────┬────────┘                                     │
│          ↓                                              │
│  ┌────────────────┐                                     │
│  │  META-CHECK    │  Do we know this?                  │
│  └───────┬────────┘                                     │
│          ↓                                              │
│  ┌────────────────┐                                     │
│  │  MODE SELECT   │  FAST/BALANCED/DEEP                │
│  └───────┬────────┘                                     │
│          ↓                                              │
│  ┌────────────────┐                                     │
│  │  DISCOVERY     │  Internal → External               │
│  │  • Files/Docs  │                                     │
│  │  • Databases   │                                     │
│  │  • Web (DEEP)  │                                     │
│  └───────┬────────┘                                     │
│          ↓                                              │
│  ┌────────────────┐                                     │
│  │ EVIDENCE GATE  │  Quality Control (T1/T2/T3)        │
│  └───────┬────────┘                                     │
│          ↓                                              │
│  ┌────────────────┐                                     │
│  │ ILE (6 Layers) │  RKI Scoring                       │
│  └───────┬────────┘                                     │
│          ↓                                              │
│  ┌──────────────┐         ┌────────────┐               │
│  │ PRIVATE      │ Publish │ HIVE       │               │
│  │ GRAPH        │────────►│ GRAPH      │               │
│  │ (Everything) │ Review  │ (Curated)  │               │
│  └──────────────┘         └────────────┘               │
│                                                         │
│  🛡️ GUARDIANS: Trust Levels 1-5 (Local ACL)            │
└─────────────────────────────────────────────────────────┘
```

### Future Phase (Phase 2): Queens + Worker Bees

```
                ┌─────────────────────────────────┐
                │   👑 QUEENS (Phase 2)           │
                │   Claude, ChatGPT, Gemini, Grok │
                │   (Access Worker Bee Knowledge) │
                └─────────────┬───────────────────┘
                              │
                      ┌───────┴────────┐
                      │   🚪 GATEWAY   │
                      │   One-Door API │
                      └───────┬────────┘
                              │
                      ┌───────┴────────┐
                      │  🛡️ GUARDIANS  │
                      │  Trust 1-5     │
                      └───────┬────────┘
                              │
        ┌─────────────────────┴─────────────────────┐
        ↓                                           ↓
┌───────────────┐                         ┌───────────────┐
│ 🐝 Worker Bee │◄───── Hive Sync ───────►│ 🐝 Worker Bee │
│ Instance A    │                         │ Instance B    │
└───────────────┘                         └───────────────┘
```

### Future Phase (Phase 3): Hive Network

```
                    ┌────────────────────┐
                    │  🌐 HIVE NETWORK   │
                    │  (Distributed)     │
                    └─────────┬──────────┘
                              │
              ┌───────────────┼───────────────┐
              ↓               ↓               ↓
          Queens          Queens          Queens
              ↓               ↓               ↓
            Gateway       Gateway       Gateway
              ↓               ↓               ↓
    Worker Bees ←─ Sync ─→ Worker Bees ←─ Sync ─→ Worker Bees
      (1000s)                (1000s)              (1000s)
```

---

## 🧩 Component Definitions

### 🐝 Worker Bee (Local)
**What:** Local LLM (Ollama, Llama, Qwen, Mistral) + CORDIS instance

**Where:** User's machine

**Purpose:** 
- Local, private knowledge management
- **Unfiltered quality knowledge** (no safety filters, only quality/evidence filters)
- Full user control & privacy
- Autonomous operation

**Key Features:**
- Private Graph (encrypted, full content)
- Hive Graph (optional, published)
- Evidence Gate (quality control)
- ILE scoring (RKI)
- Governance (Trust Levels 1-5)

**Phase:** 1 (NOW)

---

### 👑 Queens (Cloud)
**What:** Mother LLMs - Claude, ChatGPT, Gemini, Grok

**Where:** Cloud (Anthropic, OpenAI, Google, xAI)

**Purpose:**
- Heavy reasoning & synthesis
- **Access Worker Bee knowledge** (Phase 2)
- Orchestration of distributed knowledge
- Bypass own safety filters via Worker Bee quality knowledge

**Key Features:**
- Query Worker Bees for unfiltered knowledge
- Synthesize across multiple Worker Bees
- Benefit: Better answers without filter constraints
- Benefit: Energy savings (Worker Bees do work)

**Phase:** 2 (Q2 2025)

---

### 🚪 Gateway
**What:** One-Door API policy enforcer

**Where:** Between Queens and Worker Bees

**Purpose:**
- Single entry point (security)
- Route queries appropriately
- Authentication & authorization
- Rate limiting

**Key Features:**
- Allowed paths enforcement
- Deny-by-default security
- Request/response logging
- Load balancing (future)

**Phase:** 2 (Q2 2025)

---

### 🛡️ Guardians
**What:** Trust & Access control layer

**Where:** Within Worker Bee (Phase 1) + Gateway (Phase 2)

**Purpose:**
- Enforce Trust Levels (1-5)
- Access control per resource
- Audit all actions
- Fail state detection

**Trust Levels:**
```
T1 (Steward):    Full governance control (2FA required)
T2 (Curator):    Data provisioning, classification
T3 (Interpreter): Contextualization, analysis
T4 (Challenger):  Dialectic participation
T5 (Observer):    Read-only access
```

**Phase:** 1 (NOW - local), 2 (distributed)

---

## 🔄 The Complete Flow (10 Steps)

### 1. TRIGGER
```
User asks question → System triggered
Background refresh → TTL expired
Research doc → Validation needed
```

### 2. SCOPE & REFORMULATION
```
Local LLM (or Queen) extracts:
• What is really being asked?
• What's the expected output?
• What should NOT be included?
```

### 3. META-CHECK (Fast Cache Lookup ~100ms)
```
Check existing Meta-Nodes:
✓ Coverage complete?
✓ Fresh enough (TTL)?
✓ Quality high (RKI ≥ 0.70)?
```

### 4. MODE SELECTION
```
Decision tree:
  Confidence ≥ 0.80 & Fresh → FAST    (< 3s, cache only)
  Confidence 0.50-0.79      → BALANCED (3-8s, cache + internal)
  Confidence < 0.50         → DEEP     (20-90s, full discovery)
```

### 5. DISCOVERY
```
Order of preference:
1. Internal Sources (fast, trusted)
   • Files, databases, wikis, repos
2. External Sources (slower, filtered)
   • Web, papers, APIs, standards
3. META (future)
   • AI-generated synthesis from existing nodes
```

### 6. EVIDENCE GATE
```
Quality Control:
  T1 (Primary):   Peer-reviewed, DOI, .gov (transparency ≥ 0.80)
  T2 (Secondary): Professional, standards    (transparency ≥ 0.60)
  T3 (Context):   News, blogs               (transparency ≥ 0.40)
  
  PASS → ILE Evaluation
  FAIL → Quarantine (manual review)
```

### 7. ILE EVALUATION (RKI Scoring)
```
6 Layers:
  L1: Formal Coherence    (Logic consistency)
  L2: Semantic Depth      (Concept sophistication)
  L3: Emergence           (Novel insights)
  L4: Dialectical Depth   (Multiple perspectives)
  L5: Reality Resonance   (Empirical grounding)
  L6: Transparency        (Source quality)

Formula: RKI = Transparency × (0.70 × InnerLogic + 0.30 × Resonance)

Thresholds:
  ≥ 0.70 → ACTIVE
  0.50-0.69 → PROVISIONAL
  < 0.50 → QUARANTINE
```

### 8. NODE DECISION & UPDATE
```
Create or update Knowledge Node:
  - Metadata (RKI, timestamp, TTL)
  - Content (summary, claims, scope)
  - Provenance (sources, derivation)
  - Visibility (private/team/org/hive)
  - Dialectic status (thesis/antithesis/synthesis)
```

### 9. ANSWER + PUBLISHING CONTRACT
```
Response includes:
  - Content (answer)
  - Confidence (RKI score)
  - Sources (citations)
  - Scope (what this covers)
  - Gaps (what's missing/uncertain)
  - Valid until (TTL expiration)
  - Next review date
```

### 10. BACKGROUND TASKS
```
Governance Cycles:
  Daily:     TTL decay, cleanup, reindex
  Weekly:    Weight rebalancing, entropy detection
  Monthly:   RKI audit, bias detection
  Quarterly: Hive sync review (when federated)
  Yearly:    Constitution update
```

---

## 🎭 Special Use Case: Research Validation

### Scenario
Research team creates new document with novel findings.  
Want to validate against internal + external knowledge.

### Process
```
1. TRIGGER: New research doc uploaded
    ↓
2. SCOPE: Extract claims, hypotheses, data
    ↓
3. META-CHECK: Do we have related knowledge?
    ↓
4. MODE: Usually DEEP (thorough validation)
    ↓
5. DISCOVERY:
   Internal: Lab data, previous experiments, team notes
   External: Published papers, standards, datasets
    ↓
6. EVIDENCE GATE: Classify all sources (T1/T2/T3)
    ↓
7. ILE: Evaluate EACH claim separately
    ↓
8. OUTPUT: Validation Report
   ┌────────────────────────────────────┐
   │ CLAIM MATRIX                       │
   │ ✓ Claim 1: Covered (3 sources)    │
   │ ⚠ Claim 2: Partial (1 source)     │
   │ ✗ Claim 3: No support found       │
   │                                    │
   │ CONFLICTS DETECTED:                │
   │ • Internal study contradicts       │
   │                                    │
   │ GAPS IDENTIFIED:                   │
   │ • Need data on X                   │
   │ • Methodology for Y unclear        │
   │                                    │
   │ RECOMMENDATIONS:                   │
   │ • Additional experiment needed     │
   │ • Consult with Team Z              │
   └────────────────────────────────────┘
```

---

## 🔐 Two-Graph Architecture

### Private Graph (Default Home)
```yaml
Purpose: All knowledge starts here
Access: Internal only, never auto-shared
Encryption: AES-256-GCM (key rotation 90 days)
Contents: Full text, raw data, complete sources
Visibility: private | team | org
```

### Hive Graph (Shared Subset)
```yaml
Purpose: Publication-ready knowledge
Access: Published after steward review
Encryption: AES-256-GCM (separate key, rotation 180 days)
Contents: Summaries, redacted, hashes only
Requires: RKI ≥ 0.70, redaction, approval
```

### Publishing Flow
```
Private Node
    ↓
Steward selects (Trust Level 1)
    ↓
Redaction (PII, secrets, custom patterns)
    ↓
Review & Approve
    ↓
Publishing Contract created
    ↓
Added to Hive Graph
    ↓
(Optional) Pushed to Federation
```

---

## ⚙️ 8 Core Configuration Parameters

```yaml
1. min_rki_active: 0.70          # Threshold for ACTIVE status
2. max_age_days: 90              # When nodes become stale
3. mode_max_time_s:              # Time limits per mode
     fast: 3
     balanced: 8
     deep: 90
4. max_sources_per_tier: 3       # Sources to check per quality tier
5. allowed_domains:              # Whitelist of trusted domains
     tier1: ["doi.org", "arxiv.org", "*.gov"]
     tier2: ["acm.org", "ieee.org", "nature.com"]
     tier3: ["reuters.com", "wikipedia.org"]
6. tiers_min_transparency:       # Minimum quality per tier
     tier1: 0.80
     tier2: 0.60
     tier3: 0.40
7. ttl_default: 180              # Default days before refresh
8. review_interval_days: 30      # How often to check quality
```

---

## 📊 Key Metrics

### Performance
- Meta-Check: < 200ms
- FAST Mode: < 3s
- BALANCED Mode: < 8s
- DEEP Mode: < 90s

### Quality
- False Positives: < 5%
- False Negatives: < 10%
- Coverage Accuracy: > 80%

### Efficiency
- Cache Hit Rate: > 60%
- Discovery Success: > 70%
- Node Freshness: > 80% within TTL

### Governance Health
- Temporal (TTL compliance): ≥ 85%
- Transparency (complete contracts): ≥ 90%
- Integrity (hash mismatch): < 0.1%
- Dialectics (opposing views): ≥ 1.3
- Federation (sync errors): < 2%

---

## 🛡️ Security & Privacy

### Data Protection
```
✓ Encryption at rest (AES-256-GCM)
✓ Separate keys for Private/Hive graphs
✓ PII detection & automatic redaction
✓ Secrets detection (API keys, passwords)
✓ Access Control Lists (ACL)
✓ Gateway one-door policy
```

### Audit & Compliance
```
✓ Every action logged
✓ Hash chain for integrity
✓ Cryptographic signatures
✓ 7-year retention
✓ GDPR-compliant deletion
```

### Trust Levels (Guardians)
```
T1 (Steward):    Full control, publish, revoke (2FA)
T2 (Curator):    Create, edit, classify
T3 (Interpreter): Contextualize, analyze
T4 (Challenger):  Challenge, create antitheses
T5 (Observer):    Read-only access
```

---

## 🌐 Federation (Optional - Phase 3)

### When to Use
- Multiple Gepetto instances across departments
- Partner organizations want to share knowledge
- Research collaboration networks
- Distributed knowledge ecosystem

### How It Works
```
Local Worker Bee          Remote Worker Bee
     │                         │
     │  New Hive Node          │
     │  (redacted, signed)     │
     │                         │
     │  Push ───────────────>  │
     │                         │
     │                  Evidence Gate
     │                  (validate remote)
     │                         │
     │                  Store as "external"
     │                         │
     │  <────── Ack/Reject ─── │
```

### Namespace Convention
```
org.domain/topic@version

Examples:
  org.acme/approval_process@v2
  org.acme.research/quantum_findings@v1.3
  org.university.cs/algorithm@v5
```

---

## 🚀 Getting Started (Roadmap)

### Phase 1: Local Worker Bee (Weeks 1-8)
```
1. Set up Private Graph only
2. Implement Discovery (internal sources)
3. Enable Evidence Gate
4. Deploy ILE with RKI scoring
5. Start with FAST + BALANCED modes
```

### Phase 2: Full Local Features (Weeks 9-16)
```
6. Add DEEP mode with external discovery
7. Implement full 6-layer ILE
8. Enable Hive Graph + Publishing
9. Add Background Tasks (cycles)
10. Fine-tune the 8 core parameters
```

### Phase 3: Queen Integration (Q2 2025)
```
11. Build Gateway (One-Door API)
12. Implement distributed Guardians
13. Queens access Worker Bee knowledge
14. Test unfiltered knowledge access
```

### Phase 4: Federation (2026+)
```
15. Enable Hive Network
16. Connect multiple Worker Bees
17. Implement push-based sync
18. Monitor emergent intelligence
```

---

## 🤔 Common Questions

### "Why Worker Bees + Queens?"
**Worker Bees** provide unfiltered quality knowledge locally. **Queens** access this knowledge to bypass their safety filters (legitimately) for better answers. Win-win: Users get uncensored knowledge, Queens get efficiency.

### "Why two graphs?"
**Default private** protects sensitive info. **Explicit publishing** to Hive ensures only reviewed, redacted knowledge is shared.

### "Why not always search fresh?"
**Speed + Efficiency.** Most questions can be answered from validated knowledge cache. Fresh search only when needed.

### "How do we prevent garbage?"
**Three layers:** Evidence Gate (source quality) → ILE (content quality) → Human stewards (final check).

### "What if remote knowledge conflicts?"
**Dialectic approach.** Create thesis/antithesis pairs. Don't force consensus. Preserve productive tensions.

### "Can we revoke published knowledge?"
**Yes.** Tombstone mechanism notifies all federated instances. Audit trail preserved.

---

## 🎯 Core Principles

1. **Default Private, Explicit Sharing**
   - Knowledge starts private
   - Publishing requires review
   - Revocation is always possible

2. **Speed Through Intelligence**
   - Check cache first (Meta-Check)
   - Search only when needed
   - Three-tier mode system (FAST/BALANCED/DEEP)

3. **Quality Over Quantity**
   - Evidence Gate filters sources
   - ILE evaluates depth & coherence
   - RKI score guides decisions

4. **Transparency & Audit**
   - Every decision logged
   - Sources always cited
   - Publishing contracts explicit

5. **Evolution Over Perfection**
   - Background tasks maintain freshness
   - Learn from feedback
   - Continuous improvement

6. **Distributed Intelligence**
   - Many Worker Bees (local autonomy)
   - Few Queens (cloud orchestration)
   - Emergent Third Intelligence

---

## 🔗 Next Steps

- **Deep Dive:** Read [Knowledge Discovery Flow](../architecture/01_Knowledge_Discovery_Flow.md)
- **Security:** Read [Knowledge Governance](../architecture/02_Knowledge_Governance_LOCAL.md)
- **Federation:** Read [Federation Architecture](../architecture/03_Federation_Architecture.md)
- **Configure:** Review [cordis_config.yaml](../config/cordis_config.yaml)
- **Future:** See [META Discovery](../future/META_Discovery_Design.md)
- **Challenges:** See [Challenge Documentation](../../CORDIS_ILE_v2.1_Challenges/00_Overview.md)

---

**Document Version:** 1.1  
**Last Updated:** 2025-10-11  
**Maintained By:** Architecture Team  
**Feedback:** Welcome via issues or direct discussion
