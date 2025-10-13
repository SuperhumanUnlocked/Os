# GEPETTO - Third Intelligence Hybrid System

**Version:** 0.5.0 (E³ integration)  
**Status:** Production + CORDIS Phase 3 + E³ Phase 0  
**Last Updated:** 2025-10-13

---

## 🚀 Quick Start

**Gepetto** is a local-first AI development environment combining human expertise, AI assistants (Claude, ChatGPT, local LLMs via Ollama), and intelligent automation for knowledge management.

### For New Users
1. Read [GEPETTO_MASTER.md](GEPETTO_MASTER.md) - Complete project overview
2. Check [04_OPERATIONS.md](docs/operating-manual.md) *(to be renamed)* - Daily workflows
3. See [CORDIS Documentation](CORDIS/) - Knowledge management system

### For Returning Users
```powershell
cd D:\ai
git status        # Check changes
git log -5        # Recent commits
```

---

## 📚 Documentation Structure

### Core System

| Document | Purpose | When to Read |
|----------|---------|--------------|
| **[GEPETTO_MASTER.md](GEPETTO_MASTER.md)** | Complete overview, philosophy, architecture | Onboarding, big picture |
| **[01_VISION.md](docs/01_VISION.md)** *(planned)* | Why Gepetto exists, philosophical foundation | Strategic decisions |
| **[02_ARCHITECTURE.md](docs/02_ARCHITECTURE.md)** *(planned)* | System structure, stack, configuration | Technical work, troubleshooting |
| **[03_SECURITY.md](docs/mcp-security-policy.md)** | Trust levels, MCP rules, risk assessment | Adding MCP servers |
| **[04_OPERATIONS.md](docs/operating-manual.md)** | Daily workflows, Git, troubleshooting | Day-to-day work |

### Subsystems

| Document | Purpose | When to Read |
|----------|---------|--------------|  
| **[E³ Concept](docs/E3_CONCEPT.md)** | Operative self-improvement layer | Understanding process optimization |
| **[E³ Charter](docs/E3_CHARTER.md)** *(Phase 2+)* | Detailed specification (future) | Implementation details |
| **[Adaptive Membrane](docs/ADAPTIVE_MEMBRANE.md)** *(Phase 2+)* | CORDIS ↔ E³ interface spec (future) | Cross-layer integration |
| **[CORDIS README](CORDIS/README_CORDIS.md)** | Complete CORDIS overview | Starting with CORDIS |
| **[Third Intelligence](CORDIS/docs/philosophy/Third_Intelligence.md)** | Core philosophy (Worker Bees, Queens, Friction) | Understanding CORDIS vision |
| **[Architecture Map](CORDIS/docs/overview/Architecture_Map.md)** | System components & flows | Technical understanding |
| **[Knowledge Discovery](CORDIS/docs/architecture/01_Knowledge_Discovery_Flow.md)** | How knowledge enters system | Discovery development |
| **[Governance](CORDIS/docs/architecture/02_Knowledge_Governance_LOCAL.md)** | Trust levels, publishing, security | Security & governance |
| **[Configuration](CORDIS/docs/config/cordis_config.yaml)** | All parameters (~950 lines) | System configuration |

---

## 🏗️ System Architecture (High-Level)

```
┌────────────────────────────┐
│          GEPETTO           │
│  Meta Operating System     │
│  (Third Intelligence)      │
└────────────┬───────────────┘
             │
 ┌───────────▼────────────┐
 │         CORDIS         │
 │  Epistemic Center      │
 │  (What is true?)       │
 └───────┬────────────────┘
         │
   Adaptive Membrane
 (Shared Context & Promotion)
         │
 ┌───────▼────────────────┐
 │  Energo Eudaimonia     │
 │  Engine (E³)           │
 │  (What works?)         │
 └──────────────────────────┘
         │
 ┌───────▼────────────────┐
 │   Security Gateway     │
 │  (Trust Levels 1-5)    │
 └──────────────────────────┘
         │
 ┌───────▼────────────────┐
 │  Worker Bees + Queens  │
 │  (Ollama + Cloud AIs)  │
 └────────────────────────┘
```

### What is CORDIS?

**CORDIS** (Coherent Organization of Reliable, Dialectical, and Integrated Systems) is Gepetto's knowledge management framework designed to cultivate **Third Intelligence** - emergent intelligence from the productive friction between Human and AI.

**Component Architecture:**
- **🐝 Worker Bees** (Phase 1 - NOW): Local LLM + CORDIS on your machine
  - Private, encrypted knowledge graphs
  - Unfiltered QUALITY knowledge (no safety filters, only quality filters)
  - Evidence Gate (3-tier source validation)
  - RKI scoring (6-layer evaluation: Coherence, Depth, Emergence, Dialectics, Resonance, Transparency)
  
- **👑 Queens** (Phase 2 - Q2 2025): Cloud LLMs (Claude, ChatGPT, Gemini, Grok)
  - Access Worker Bee knowledge
  - 10x cost reduction via cached knowledge
  - Legitimate filter bypass through quality-filtered sources
  
- **🌐 Hive Network** (Phase 3 - 2026+): Distributed federation
  - Thousands of Worker Bees sharing curated knowledge
  - Collective intelligence emergence

**Core Principles:**
1. **Friction is Feature** - Productive tension creates Third Intelligence
2. **Quality over Safety** - Evidence filters, not content filters
3. **Default Private** - Explicit sharing only (Private Graph → Hive Graph)
4. **Dialectical** - Thesis + Antithesis → Synthesis (or productive tension)
5. **Temporal Awareness** - Knowledge decays (TTL), requires renewal
6. **Radical Transparency** - Every claim traceable to sources (RKI score)

**Full Documentation:**
- **Philosophy:** [`CORDIS/docs/philosophy/Third_Intelligence.md`](CORDIS/docs/philosophy/Third_Intelligence.md)
- **Architecture:** [`CORDIS/docs/overview/Architecture_Map.md`](CORDIS/docs/overview/Architecture_Map.md)
- **README:** [`CORDIS/README_CORDIS.md`](CORDIS/README_CORDIS.md)

---

### What is E³ (Energo Eudaimonia Engine)?

**E³** is Gepetto's **operative self-improvement layer** - while CORDIS asks "What is true?", E³ asks "What works?".

**Architectural Relationship:**
- **CORDIS** (Epistemic Layer): Truth, coherence, knowledge evolution
- **E³** (Operative Layer): Execution, refinement, process evolution
- **Adaptive Membrane**: Controlled bridge enabling co-evolution without domain mixing

**Key Features:**
- **Multi-agent cross-review**: Claude ↔ ChatGPT ↔ Ollama collaborate on code quality
- **Persistent operative patterns**: QMI scoring (Quality/Maintainability/Impact)
- **Automated workflow optimization**: Self-improving development processes
- **Ethical teleology**: Efficiency serves purpose (Eudaimonia), not mere speed
- **Fail-closed validation**: No change without measurable improvement

**Core Principles:**
1. **Self-Observation** - Every process tracks its impact
2. **Measured Improvement** - Quantifiable gains required
3. **Collaborative Correction** - CORDIS defines "why", E³ perfects "how"
4. **Domain Separation** - Epistemic and operative nodes never mix
5. **Traceability** - All patches remain contextualized and reversible

**Current Status:** Phase 0 (Editor Integration - VS Code + Continue + Cline)

**Full Documentation:** [`docs/E3_CONCEPT.md`](docs/E3_CONCEPT.md)

---

### Current Status

**Production (✅ Working):**
- Security Gateway with Trust Levels
- MCP Servers (fs-local, git-local)
- Worker Bees (Qwen 2.5 7B, Llama 3.2 Vision 11B)
- Queens orchestration (Claude, ChatGPT, Gemini)
- Git automation (pre-commit hooks, auto-commit)
- 3-Layer Backup (GitHub Primary + Local Git + Google Drive)

**In Development (🔨 CORDIS Phase 1):**
- Evidence Gate (3-tier quality control) ✅ Designed
- ILE v2.1 (6-layer RKI scoring) ✅ Designed
- Private Graph (encrypted storage) ✅ Designed
- Hive Graph (publishing workflow) 🔨 In Progress
- Dialectics (automated antithesis) 🔨 In Progress
- Web UI & API 📅 Planned

---

## 🔧 Quick Reference

### Location
```
D:\ai\
```

### Key Commands
```powershell
# Git
git status
git log --oneline -10
git add -A && git commit -m "message"

# Ollama
ollama list
ollama run qwen2.5:7b-instruct

# CORDIS (when API running)
curl http://127.0.0.1:8081/health
```

### Configuration Files
- **Claude MCP:** `%APPDATA%\Claude\claude_desktop_config.json`
- **Git:** `D:\ai\.git\config`
- **Security:** `D:\ai\gateway\trust_policy.json`

---

## 📊 Current Metrics

| Metric | Value |
|--------|-------|
| **Repository Size** | ~140 KB (excluding models/logs) |
| **Total Commits** | 6+ |
| **Active Branches** | 2 (master, dev) |
| **Ollama Models** | 2 (12.5 GB total) |
| **Knowledge Nodes** | 2 (CORDIS) |
| **Documentation Files** | 7 (consolidating to 6) |

---

## 🐛 Troubleshooting

### MCP not connecting?
```powershell
# Restart Claude Desktop completely
# Kill zombie processes in Task Manager
```

### Git "unsafe directory"?
```powershell
git config --global --add safe.directory D:/AI
```

### Ollama not responding?
```powershell
ollama list
ollama run qwen2.5:7b-instruct
```

**Full troubleshooting:** See [04_OPERATIONS.md](docs/operating-manual.md)

---

## 🎯 Next Milestones

- [ ] **Phase 1 Docs Consolidation** (in progress)
  - Deprecate environment-overview.md ✅
  - Create README.md ✅
  - Define Single Sources ⏳
  - Git commit ⏳

- [ ] **CORDIS Phase 1 Completion** (4-6 weeks)
  - Hive Graph + Publishing workflow
  - Dialectics (antithesis search)
  - TTL decay implementation
  - Web UI MVP

- [ ] **Phase 2 Docs Consolidation** (after CORDIS Phase 3)
  - Create focused docs (01-05)
  - Migrate content
  - Update cross-references

---

## 📞 Contact & Resources

**Project Owner:** SuperhumanUnlocked  
**Email:** contact@superhumanunlocked.com  
**GitHub:** [SuperhumanUnlocked/Gepetto](https://github.com/SuperhumanUnlocked/Gepetto) (Private)

**External Resources:**
- [MCP Documentation](https://modelcontextprotocol.io)
- [Ollama](https://ollama.ai)
- [Claude AI](https://claude.ai)

---

**Navigation:** This is the entry point. For detailed information, see links above.

---

**Last Updated:** 2025-10-11  
**Documentation Status:** Phase 1 docs complete, CORDIS docs v1.1 published
