# CORDIS Architecture Map

**One-Page Overview of the Complete System**

> **Document Type:** Overview - Quick Reference  
> **Status:** Draft v1.0  
> **Date:** 2025-10-11  
> **Audience:** Technical & Non-Technical Stakeholders

---

## 🎯 What is CORDIS/Gepetto?

**CORDIS** = Coherent Organization of Reliable, Dialectical, and Integrated Systems  
**Gepetto** = The AI agent powered by CORDIS

**Mission:** Intelligent knowledge management that learns, validates, and evolves - protecting what's private, sharing what's valuable.

---

## 🏗️ System Architecture (High-Level)

```
┌─────────────────────────────────────────────────────────────┐
│                    USER INTERACTION                         │
│              (Questions, Documents, Research)               │
└────────────────────────┬────────────────────────────────────┘
                         ↓
┌─────────────────────────────────────────────────────────────┐
│                   QUEEN (Cloud LLM)                         │
│            Query Understanding & Orchestration              │
└────────────────────────┬────────────────────────────────────┘
                         ↓
┌─────────────────────────────────────────────────────────────┐
│                   META-CHECK (~100ms)                       │
│         "Do we already know this?" - Knowledge Cache        │
└────┬────────────────────────────────────────────────────────┘
     │
     ├─ Sufficient (RKI ≥0.8) ──────────┐
     │                                   ↓
     ├─ Partial (0.5-0.8) ──────┐    FAST MODE
     │                           ↓    (< 3 seconds)
     └─ Missing (<0.5) ──┐    BALANCED MODE
                         ↓    (3-8 seconds)
                      DEEP MODE
                    (20-90 seconds)
                         │
                         ↓
┌─────────────────────────────────────────────────────────────┐
│                     DISCOVERY                               │
│  ┌──────────────────┐         ┌──────────────────┐        │
│  │ INTERNAL         │         │ EXTERNAL         │        │
│  │ • Files/Docs     │ ──────> │ • Web/Papers     │        │
│  │ • Databases      │ (only   │ • APIs           │        │
│  │ • Wikis          │  if     │ • Standards      │        │
│  │ • Code Repos     │  needed)│                  │        │
│  └──────────────────┘         └──────────────────┘        │
└────────────────────────┬────────────────────────────────────┘
                         ↓
┌─────────────────────────────────────────────────────────────┐
│                   EVIDENCE GATE                             │
│         Quality Control - Tier Classification               │
│    T1: Peer-reviewed │ T2: Professional │ T3: Context      │
└────────────────────────┬────────────────────────────────────┘
                         ↓
┌─────────────────────────────────────────────────────────────┐
│            ILE (Inner Logic Engine) - 6 Layers              │
│  ┌──────────────────────────────────────────────────────┐  │
│  │ L1: Formal Coherence    (Logic consistency)         │  │
│  │ L2: Semantic Depth      (Concept sophistication)    │  │
│  │ L3: Emergence           (Novel insights)            │  │
│  │ L4: Dialectical Depth   (Multiple perspectives)     │  │
│  │ L5: Reality Resonance   (Empirical grounding)       │  │
│  │ L6: Transparency        (Source quality)            │  │
│  └──────────────────────────────────────────────────────┘  │
│                    → RKI Score (0-1)                        │
└────────────────────────┬────────────────────────────────────┘
                         ↓
┌─────────────────────────────────────────────────────────────┐
│                 KNOWLEDGE GRAPHS                            │
│  ┌──────────────────┐         ┌──────────────────┐        │
│  │ PRIVATE GRAPH    │         │ HIVE GRAPH       │        │
│  │ • All knowledge  │ Publish │ • Shared only    │        │
│  │ • Encrypted      │ ──────> │ • Redacted       │        │
│  │ • Default home   │ Review  │ • Federated      │        │
│  └──────────────────┘         └─────────┬────────┘        │
└──────────────────────────────────────────┼──────────────────┘
                                           ↓
                                   ┌───────────────┐
                                   │  FEDERATION   │
                                   │  (Optional)   │
                                   │  Other Gepetto│
                                   │  Instances    │
                                   └───────────────┘
```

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
Queen LLM extracts:
• What is really being asked?
• What's the expected output?
• What should NOT be included?
```

### 3. META-CHECK (Fast Cache Lookup)
```
Check existing Meta-Nodes:
✓ Coverage complete?
✓ Fresh enough (TTL)?
✓ Quality high (RKI ≥ 0.70)?
```

### 4. MODE SELECTION
```
FAST      → Answer from cache (< 3s)
BALANCED  → Cache + internal search (3-8s)
DEEP      → Full discovery (20-90s)
```

### 5. DISCOVERY
```
Internal first → External only if needed
Efficiency through smart source selection
```

### 6. EVIDENCE GATE
```
Classify sources (T1/T2/T3)
Check whitelists
Apply rate limits
Filter quality
```

### 7. ILE EVALUATION
```
6 Layers evaluate:
Logic + Depth + Novelty + Dialectic + Empirical + Sources
→ RKI Score (0-1)
```

### 8. NODE UPDATE
```
Create new Meta-Node OR
Update existing OR
Create dialectic pair (thesis/antithesis)
```

### 9. ANSWER + CONTRACT
```
Deliver answer with:
• Sources cited
• Confidence (RKI)
• Scope & limitations
• Known gaps
• Validity period
```

### 10. BACKGROUND TASKS
```
Nightly: Refresh expired nodes
Weekly: Quality audit
Continuous: Learn from feedback
```

---

## 🚦 Decision Tree (When to Search?)

```
USER QUERY
    ↓
Meta-Check: Do we know this?
    │
    ├─ YES, Confident (RKI ≥ 0.80), Fresh
    │   → FAST MODE
    │   → Answer immediately from Meta-Node
    │   → Done in < 3 seconds ✅
    │
    ├─ PARTIAL (RKI 0.50-0.80 OR gaps)
    │   → BALANCED MODE
    │   → Answer + targeted internal search
    │   → Fill specific gaps only
    │   → Done in 3-8 seconds ✅
    │
    └─ NO / LOW / STALE (RKI < 0.50 OR old)
        → DEEP MODE
        → Full discovery (internal + external)
        → Complete evaluation
        → Done in 20-90 seconds ✅
```

---

## 🔐 Two-Graph Architecture

### Private Graph (Default Home)
```yaml
Purpose: All knowledge starts here
Access: Internal only, never auto-shared
Encryption: Yes (AES-256)
Contents: Full text, raw data, complete sources
Default: Every new piece of knowledge
```

### Hive Graph (Shared Subset)
```yaml
Purpose: Knowledge for federation/sharing
Access: Published after review
Encryption: Yes (separate key)
Contents: Summaries, redacted, hashes only
Requires: Steward approval + redaction
```

### Publishing Flow
```
Private Node
    ↓
Steward selects
    ↓
Redaction (PII, secrets)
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
   • Internal: Lab data, previous experiments, team notes
   • External: Published papers, standards, datasets
    ↓
6. EVIDENCE GATE: Classify all sources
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

## ⚙️ 8 Core Configuration Parameters

These are the minimum knobs you need to tune the system:

```yaml
1. min_rki_active: 0.70          # Threshold for ACTIVE status
2. max_age_days: 90              # When nodes become stale
3. mode_max_time_s:              # Time limits per mode
     fast: 3
     balanced: 8
     deep: 90
4. max_sources_per_tier: 3       # Sources to check per quality tier
5. allowed_domains:              # Whitelist of trusted domains
     - arxiv.org
     - doi.org
     - company-internal.com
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

---

## 🛡️ Security & Privacy

### Data Protection
```
✓ Encryption at rest (AES-256)
✓ Separate keys for Private/Hive graphs
✓ PII detection & automatic redaction
✓ Secrets detection (API keys, passwords)
✓ Access Control Lists (ACL)
```

### Audit & Compliance
```
✓ Every action logged
✓ Hash chain for integrity
✓ Cryptographic signatures
✓ 7-year retention
✓ GDPR-compliant deletion
```

### Roles
```
Owner     → Creates, owns nodes
Steward   → Reviews, publishes, revokes
Challenger → Disputes claims, creates antitheses
Observer  → Read-only access
```

---

## 🌐 Federation (Optional)

### When to Use
- Multiple Gepetto instances across departments
- Partner organizations want to share knowledge
- Research collaboration networks

### How It Works
```
Local Instance              Remote Instance
     │                           │
     │  New Hive Node           │
     │  (already redacted)       │
     │                           │
     │  Push ─────────────────> │
     │                           │
     │                    Evidence Gate
     │                    (validate remote)
     │                           │
     │                    Store as "external"
     │                           │
     │  <────── Ack/Reject ───── │
```

### Namespace Convention
```
org.domain/topic@version

Examples:
  org.acme/approval_process@v2
  org.acme.research/findings@v1.3
```

---

## 🚀 Getting Started (Conceptual)

### Phase 1: Single Instance (Weeks 1-8)
```
1. Set up Private Graph only
2. Implement Discovery (internal sources)
3. Enable Evidence Gate
4. Deploy ILE with basic RKI
5. Start with FAST + BALANCED modes only
```

### Phase 2: Full Features (Weeks 9-16)
```
6. Add DEEP mode with external discovery
7. Implement full 6-layer ILE
8. Enable Hive Graph + Publishing
9. Add Background Tasks (refresh, audit)
10. Fine-tune the 8 core parameters
```

### Phase 3: Federation (Weeks 17+)
```
11. Enable Hive Graph publishing
12. Implement federation protocol
13. Connect to partner instances
14. Monitor cross-instance learning
```

---

## 📚 Documentation Structure

```
docs/
├── architecture/
│   ├── 01_Knowledge_Discovery_Flow.md    ⭐ You are here
│   └── 02_Knowledge_Governance.md        ⭐ Security & sharing
│
├── overview/
│   └── Architecture_Map.md               ⭐ This document
│
├── config/
│   └── cordis_config.yaml                ⭐ All parameters
│
└── implementation/
    ├── evidence_gate.md                  (Future)
    ├── ile_layers.md                     (Future)
    └── federation.md                     (Future)
```

---

## 🤔 Common Questions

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

---

## 🔗 Next Steps

- **Deep Dive:** Read [Knowledge Discovery Flow](../architecture/01_Knowledge_Discovery_Flow.md)
- **Security:** Read [Knowledge Governance](../architecture/02_Knowledge_Governance.md)
- **Configure:** Review [cordis_config.yaml](../config/cordis_config.yaml)
- **Challenges:** See [Challenge Documentation](../../CORDIS_ILE_v2.1_Challenges/00_Overview.md)

---

**Document Version:** 1.0  
**Last Updated:** 2025-10-11  
**Maintained By:** Architecture Team  
**Feedback:** Welcome via issues or direct discussion
