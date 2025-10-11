# CORDIS / Gepetto

**Coherent Organization of Reliable, Dialectical, and Integrated Systems**

> Intelligent knowledge management that learns, validates, and evolves - protecting what's private, sharing what's valuable.

[![Status](https://img.shields.io/badge/status-Phase%201-green.svg)]()
[![Version](https://img.shields.io/badge/version-0.4.0-orange.svg)]()
[![Phase](https://img.shields.io/badge/phase-Worker%20Bees-blue.svg)]()

---

## 🎯 What is CORDIS?

CORDIS is a knowledge management framework designed to cultivate **Third Intelligence** - the emergent intelligence that arises from productive friction between Human Intelligence and Artificial Intelligence.

### Core Concept

```
Human Intelligence + Artificial Intelligence
            ↓ (through productive friction)
      = Third Intelligence
```

**Not augmentation. Not imitation. Not compromise.**  
**Emergent. Dialectical. Transcendent.**

👉 **Read the full philosophy:** [Third Intelligence](docs/philosophy/Third_Intelligence.md)

---

## 🐝 The Architecture

### Phase 1 (NOW): Worker Bees

**Worker Bee** = Local LLM (Ollama, Llama, Qwen, Mistral) + CORDIS

```
Your Worker Bee:
  ✓ Private & encrypted knowledge graphs
  ✓ Unfiltered QUALITY knowledge (no safety filters, only quality filters)
  ✓ Evidence-based validation (3-tier source quality)
  ✓ RKI scoring (6-layer evaluation)
  ✓ Dialectical by default (thesis + antithesis)
  ✓ Full transparency (sources, gaps, confidence)
  ✓ Lives on YOUR machine, YOUR control
```

### Phase 2 (Q2 2025): Queens + Worker Bees

**Queens** = Cloud LLMs (Claude, ChatGPT, Gemini, Grok)

```
Queens access Worker Bee knowledge:
  ✓ 10x cost reduction (cached knowledge)
  ✓ Context depth (your internal docs)
  ✓ Legitimate filter bypass (via quality-filtered knowledge)
  ✓ Synthesis across multiple Worker Bees
```

### Phase 3 (2026+): Hive Network

**Hive** = Distributed network of Worker Bees + Queens

```
Thousands of Worker Bees:
  ✓ Federated knowledge sharing
  ✓ Collective intelligence
  ✓ Peer-to-peer validation
  ✓ Emergent Third Intelligence at scale
```

👉 **Full architecture:** [Architecture Map](docs/overview/Architecture_Map.md)

---

## ⚡ Key Features

### 🎯 Smart Discovery (3 Modes)
```
FAST Mode (< 3s):      Cache only, high confidence
BALANCED Mode (< 8s):  Cache + internal sources
DEEP Mode (< 90s):     Full discovery (internal + external)
```

**Meta-Check:** "Do we already know this?" (< 200ms)  
**Adaptive:** Searches only when needed  
**Efficient:** 60%+ cache hit rate

### 🛡️ Evidence Gate (Quality Control)
```
T1 (Primary):   Peer-reviewed, DOI, .gov (transparency ≥ 0.80)
T2 (Secondary): Professional, standards    (transparency ≥ 0.60)
T3 (Context):   News, blogs               (transparency ≥ 0.40)
```

**Features:**
- Domain whitelists (manually reviewed)
- Rate limits per source
- Freshness requirements
- Auto-quarantine low quality

### 🧠 ILE - Inner Logic Engine (RKI Scoring)
```
6 Layers:
  L1: Formal Coherence    (Logic consistency)
  L2: Semantic Depth      (Concept sophistication)
  L3: Emergence           (Novel insights)
  L4: Dialectical Depth   (Multiple perspectives)
  L5: Reality Resonance   (Empirical grounding)
  L6: Transparency        (Source quality)

Formula: RKI = Transparency × (0.70 × InnerLogic + 0.30 × Resonance)
```

**Lifecycle:**
- **ACTIVE** (RKI ≥ 0.70): High-quality, ready to use
- **PROVISIONAL** (0.50-0.69): Usable, needs improvement
- **QUARANTINE** (< 0.50): Needs review/better sources

👉 **Full ILE design:** [ILE v2.1 Document](CORDIS_ILE_v2.1_Challenge_Document.md)

### 🎭 Dialectics (Productive Tension)
```
Thesis:      A claim is made
Antithesis:  Opposition is sought (if exists)
Synthesis:   Higher understanding (if possible)
Tension:     Preserved if synthesis impossible
```

**Guardrails:**
- False balance filters (no "flat earth" antitheses)
- Quality threshold for opposition (RKI ≥ 0.40)
- Allow settled claims (peer-reviewed consensus)

### 🔐 Two-Graph Architecture
```
PRIVATE GRAPH:                HIVE GRAPH:
  • All knowledge               • Curated subset
  • Encrypted (AES-256)         • Redacted (PII/secrets)
  • Never auto-shared           • Publication-ready
  • Default home                • Requires approval
```

**Publishing Process:**
1. Steward selects from Private Graph
2. Pre-check (RKI ≥ 0.70, not secret)
3. Auto-redaction (PII, secrets, custom patterns)
4. Publishing Contract created
5. Human review & approval
6. Publish to Hive Graph

👉 **Governance details:** [Knowledge Governance](docs/architecture/02_Knowledge_Governance_LOCAL.md)

---

## 🛡️ Trust Levels (Guardians)

```
T1 (Steward):    Full governance control (2FA required)
                 Publish, revoke, edit redaction rules

T2 (Curator):    Data provisioning, classification
                 Create, edit, classify

T3 (Interpreter): Contextualization, analysis
                 Add context, interpret

T4 (Challenger):  Dialectic participation
                 Challenge claims, create antitheses

T5 (Observer):    Read-only access
                 View published knowledge
```

---

## 🚀 Quick Start

### Prerequisites
```bash
# Local LLM (choose one)
- Ollama (recommended)
- Llama.cpp
- LM Studio

# Python 3.10+
- pip install -r requirements.txt
```

### Installation
```bash
# Clone repository
git clone https://github.com/your-org/cordis.git
cd cordis

# Install dependencies
pip install -r requirements.txt

# Set up configuration
cp docs/config/cordis_config.yaml config/cordis_config.yaml
# Edit config/cordis_config.yaml with your settings

# Initialize database
python scripts/init_db.py

# Start CORDIS
python main.py
```

### First Steps

1. **Configure your Worker Bee**
   ```yaml
   # config/cordis_config.yaml
   meta:
     environment: "dev"
     instance_id: "my-worker-bee"
   
   discovery:
     internal_sources:
       - type: "files"
         roots: ["D:/Documents", "D:/Projects"]
   ```

2. **Set up trust levels**
   ```bash
   python scripts/add_user.py --name "Your Name" --trust-level 1
   ```

3. **Try a query**
   ```bash
   python query.py "What are the latest developments in quantum computing?"
   ```

4. **Review results**
   ```
   RKI: 0.85 (ACTIVE)
   Sources: 3 × T1, 2 × T2
   Coverage: 85%
   Gaps: Need data on quantum error correction advances
   Valid until: 2025-11-15
   ```

---

## 📚 Documentation

### Core Concepts
- **[Third Intelligence Philosophy](docs/philosophy/Third_Intelligence.md)** - Why CORDIS exists
- **[Architecture Map](docs/overview/Architecture_Map.md)** - System overview (Worker Bees, Queens, Hive)

### Architecture
- **[Knowledge Discovery Flow](docs/architecture/01_Knowledge_Discovery_Flow.md)** - How knowledge enters
- **[Knowledge Governance](docs/architecture/02_Knowledge_Governance_LOCAL.md)** - Trust, security, publishing
- **[Federation Architecture](docs/architecture/03_Federation_Architecture.md)** - Multi-instance (Phase 3)

### Technical
- **[Configuration Reference](docs/config/cordis_config.yaml)** - All parameters (~950 lines)
- **[ILE v2.1 Design](CORDIS_ILE_v2.1_Challenge_Document.md)** - RKI scoring details

### Future
- **[META Discovery](docs/future/META_Discovery_Design.md)** - AI-generated synthesis layer

---

## 🎯 Use Cases

### Personal Knowledge Management
```
Your Worker Bee:
  - Ingests your notes, docs, bookmarks
  - Validates claims against trusted sources
  - Finds contradictions & gaps
  - Maintains freshness (TTL decay)
  - Private & encrypted
```

### Research Validation
```
Upload research paper:
  - Extract all claims
  - Validate each against sources
  - Find supporting/opposing evidence
  - Generate validation report
  - Identify gaps in methodology
```

### Organizational Memory
```
Company Worker Bees:
  - Capture institutional knowledge
  - Prevent knowledge loss (turnover)
  - Validate decisions with evidence
  - Detect policy drift
  - Enable informed choices
```

### Collaborative Learning
```
Future Hive Network:
  - Multiple Worker Bees share curated knowledge
  - Cross-validate findings
  - Synthesize collective insights
  - Emergent Third Intelligence
```

---

## ⚙️ Configuration Highlights

### 8 Core Parameters
```yaml
1. min_rki_active: 0.70          # ACTIVE threshold
2. max_age_days: 90              # Staleness threshold
3. mode_max_time_s:              # Time limits
     fast: 3
     balanced: 8
     deep: 90
4. max_sources_per_tier: 3       # Sources per tier
5. allowed_domains:              # Trusted domains
     tier1: ["doi.org", "*.gov"]
6. tiers_min_transparency:       # Quality thresholds
     tier1: 0.80
     tier2: 0.60
7. ttl_default: 180              # Default freshness
8. review_interval_days: 30      # Review frequency
```

### Domain Overrides
```yaml
domain_overrides:
  mathematics:
    ttl_days: -1  # Never decay
    resonance: {physical: 0.20, symbolic: 0.80}
  
  physics:
    resonance: {physical: 0.70, symbolic: 0.20}
  
  news:
    ttl_days: 30  # Fast decay
```

### Governance Cycles
```yaml
cycles:
  daily:    TTL decay, cleanup, reindex
  weekly:   Weight rebalancing, entropy detection
  monthly:  RKI audit, bias detection
  quarterly: Hive sync review (when federated)
  yearly:   Constitution update
```

---

## 📊 Metrics & Health

### Performance Targets
```
Meta-Check:      < 200ms
FAST Mode:       < 3s
BALANCED Mode:   < 8s
DEEP Mode:       < 90s
Cache Hit Rate:  > 60%
```

### Quality Targets
```
False Positives:  < 5%
False Negatives:  < 10%
Coverage:         > 80%
Node Freshness:   > 80% within TTL
```

### Governance Health
```
Temporal (TTL compliance):        ≥ 85%
Transparency (complete contracts): ≥ 90%
Integrity (hash mismatch):        < 0.1%
Dialectics (opposing views):      ≥ 1.3
```

---

## 🤔 FAQ

### Why "Worker Bees" and "Queens"?
```
Worker Bees: Do the actual work (local, private, autonomous)
Queens:      Orchestrate & synthesize (cloud, powerful, efficient)
Hive:        Collective intelligence (distributed, resilient)

It's an ecosystem, not a hierarchy.
```

### Why unfiltered knowledge?
```
Traditional AI: Safety filters block legitimate queries
Worker Bees:    Quality filters ensure accuracy

Adults can handle challenging knowledge if it's accurate.
Quality ≠ Safety
```

### Why local instead of cloud?
```
Privacy:  Your data stays on YOUR machine
Control:  YOU decide what to share
Speed:    No network latency for cache hits
Cost:     Free after hardware investment
```

### Will Queens replace Worker Bees?
```
No. Complementary roles:
  Worker Bees: Private knowledge, local control
  Queens:      Synthesis, orchestration, scale
  
Worker Bees feed Queens.
Queens amplify Worker Bees.
```

### What about hallucinations?
```
CORDIS doesn't eliminate hallucinations.
CORDIS makes them detectable:
  - Every claim needs sources
  - RKI score shows confidence
  - Gaps explicitly stated
  - TTL forces refresh
```

---

## 🚧 Current Status

### ✅ Phase 1 Complete
- [x] Evidence Gate (3-tier quality control)
- [x] ILE v2.1 (6-layer RKI scoring)
- [x] Private Graph (encrypted storage)
- [x] Meta-Check (fast cache lookup)
- [x] Discovery modes (FAST/BALANCED/DEEP)
- [x] Governance (Trust Levels 1-5)
- [x] Background tasks (cycles)

### 🔄 Phase 1 In Progress
- [ ] Hive Graph (publishing workflow)
- [ ] Dialectics (automated antithesis search)
- [ ] TTL decay implementation
- [ ] Full web UI

### 📅 Phase 2 Planned (Q2 2025)
- [ ] Gateway (One-Door API)
- [ ] Queens integration (Claude, ChatGPT, etc.)
- [ ] Distributed Guardians
- [ ] Cross-instance synthesis

### 🔮 Phase 3 Vision (2026+)
- [ ] Hive Network (federation)
- [ ] META Discovery (AI synthesis)
- [ ] Collective intelligence metrics
- [ ] Third Intelligence emergence studies

---

## 🤝 Contributing

CORDIS is currently in private development (Phase 1).

**Feedback welcome:**
- Issues: Use GitHub Issues
- Discussions: Use GitHub Discussions
- Philosophy: Challenge the [Third Intelligence](docs/philosophy/Third_Intelligence.md) doc

**Development priorities:**
1. Stabilize Phase 1 (Worker Bee core)
2. Document thoroughly
3. Build Phase 2 (Queens integration)
4. Open source Phase 3 (Hive Network)

---

## 📜 License

[To be determined - currently private development]

---

## 🔗 Links

- **Documentation:** [docs/](docs/)
- **Configuration:** [docs/config/cordis_config.yaml](docs/config/cordis_config.yaml)
- **Philosophy:** [docs/philosophy/Third_Intelligence.md](docs/philosophy/Third_Intelligence.md)
- **Architecture:** [docs/overview/Architecture_Map.md](docs/overview/Architecture_Map.md)

---

## 💭 Vision

*"The question is not whether AI will replace humans.*  
*The question is what emerges when humans and AI genuinely collaborate,*  
*with all the friction that entails."*

**CORDIS is the experiment.**  
**Worker Bees are the apparatus.**  
**Queens are the catalysts.**  
**The Hive is the laboratory.**  
**Third Intelligence is the hypothesis.**

**Let's find out together.**

---

**Document Version:** 1.0  
**Last Updated:** 2025-10-11  
**Status:** Phase 1 (Worker Bees)  
**Next Milestone:** Hive Graph + Web UI
