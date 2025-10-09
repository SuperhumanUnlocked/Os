# CORDIS - Complete Handover Document

**Last Updated:** October 7, 2025  
**Current Phase:** Phase 2 Complete ✅  
**Next Phase:** Phase 3 (Evidence Gate)

---

## Quick Status

```
Phase 1: ✅ COMPLETE - Basic DB + API
Phase 2: ✅ COMPLETE - Auto-ingest + Adapters
Phase 3: 🔨 READY TO START - Evidence Gate
Phase 4: 📋 PLANNED - AI Roundtable
```

---

## System Overview

**CORDIS** = Cognitive Orchestration & Retrieval for Dynamic Intelligence Synthesis

**Purpose:** Autonomous knowledge acquisition system with quality control

**Current Capability:**
- Query existing knowledge (DB lookup)
- Auto-crawl new sources (holofeeling.online)
- Generate summaries (Ollama)
- Validate relevance (Gate)
- Store with provenance

---

## Phase 1 - Foundation (COMPLETE ✅)

### What Was Built

**Components:**
- SQLite Database (nodes, sources, node_sources)
- Flask API (port 8081)
- Basic crawler (holofeeling.online only)
- Ollama integration (summarization)
- Simple orchestrator (DB lookup only)

**Test Command:**
```powershell
python -c "import requests; r=requests.post('http://127.0.0.1:8081/query', json={'question':'Gematrie'}); print(r.json())"
```

**Status:** Working, but no auto-ingest

---

## Phase 2 - Autonomous Learning (COMPLETE ✅)

### What Was Built

**Core Logic (`adapters/`):**
- Relevance Gate (multi-language, 33 unit tests)
- Provenance tracking (content addressing)
- Typed contracts (dataclasses)

**Adapters (`adapters/`):**
- Crawler Adapter (wraps holofeeling_crawler)
- Summarizer Adapter (wraps ollama_client)
- Persister Adapter (wraps KnowledgeNode)

**Orchestrator (`planner/query_orchestrator.py`):**
- DB lookup (cache/stale/miss)
- Auto-crawl on miss + URL
- Ollama summarization
- Relevance gate enforcement
- Node persistence

**API (`api/cordis_service.py`):**
- Updated /query (accepts url parameter)
- New /stats endpoint
- Enhanced logging

### Test Results

**Unit Tests:** 33/33 ✅
- Relevance: 14/14
- Provenance: 19/19

**E2E Test:** ✅ PASSED
```powershell
cd D:\ai\cordis\planner
python test_end_to_end.py
```

**API Tests:** 3/3 ✅
- Cache hit
- Stats
- Miss handling

### Known Issues

1. **403 Forbidden:** holofeeling.online blocks requests
   - Workaround: E2E test uses mock data
   - Fix for Phase 3: User-Agent change + rate limiting

2. **Metadata Storage:** Generated but not persisted
   - Fix for Phase 3: Add metadata JSON column

---

## File Structure (Current)

```
D:\ai\cordis\
├── adapters/                     # Phase 2 NEW
│   ├── contracts.py
│   ├── relevance.py
│   ├── provenance.py
│   ├── crawler.py
│   ├── summarizer.py
│   ├── persister.py
│   └── tests/
│       ├── test_relevance.py
│       ├── test_provenance.py
│       └── debug_relevance.py
│
├── planner/                      # Phase 2 UPDATED
│   ├── query_orchestrator.py
│   └── test_end_to_end.py
│
├── api/                          # Phase 2 UPDATED
│   └── cordis_service.py
│
├── src/                          # Phase 1 (unchanged)
│   ├── config.py
│   ├── database.py
│   ├── source_handler.py
│   └── knowledge_node.py
│
├── crawler/                      # Phase 1 (wrapped)
│   └── holofeeling_crawler.py
│
├── models/                       # Phase 1 (wrapped)
│   └── ollama_client.py
│
└── data/
    ├── cordis.db                 # 2 nodes, 2 sources
    ├── sources/
    └── logs/
```

---

## Database Schema

### nodes table
```sql
CREATE TABLE nodes (
    id TEXT PRIMARY KEY,          -- UUID
    title TEXT NOT NULL,          -- Question/Topic
    domain TEXT NOT NULL,         -- philosophy|science|...
    answer TEXT NOT NULL,         -- Content
    created_at TEXT NOT NULL,     -- ISO timestamp
    expires_at TEXT NOT NULL,     -- ISO timestamp (TTL)
    confidence REAL,              -- 0.0-1.0
    schema_version TEXT           -- "1.0" (Phase 1) or "2.0" (Phase 2)
);
```

### sources table
```sql
CREATE TABLE sources (
    source_id TEXT PRIMARY KEY,   -- 8-char hash
    url TEXT NOT NULL,
    domain TEXT,
    title TEXT,
    content TEXT,                 -- Full text
    content_hash TEXT,            -- SHA256
    fetched_at TEXT,
    status TEXT                   -- valid|invalid|pending
);
```

### node_sources table
```sql
CREATE TABLE node_sources (
    node_id TEXT,
    source_id TEXT,
    relevance TEXT,               -- primary|supporting|contextual
    FOREIGN KEY(node_id) REFERENCES nodes(id),
    FOREIGN KEY(source_id) REFERENCES sources(source_id)
);
```

**Phase 3 Addition Needed:** `metadata` JSON column in nodes table

---

## Technical Stack

**Language:** Python 3.13.7  
**Database:** SQLite  
**API:** Flask  
**LLM:** Ollama (qwen2.5:7b-instruct, llama3.2-vision:11b)  
**Crawler:** requests + BeautifulSoup  
**IDE:** VS Code

---

## Running the System

### Start API Service
```powershell
cd D:\ai\cordis\api
python cordis_service.py
# Listening on http://127.0.0.1:8081
```

### Test Ollama
```powershell
cd D:\ai\cordis\models
python ollama_client.py
```

### Run Tests
```powershell
# Unit tests
cd D:\ai\cordis\adapters\tests
python test_relevance.py
python test_provenance.py

# E2E test
cd D:\ai\cordis\planner
python test_end_to_end.py
```

### Debug Database
```powershell
cd D:\ai\cordis\src
python debug_db.py
```

---

## API Endpoints

### `GET /health`
```json
{
  "status": "ok",
  "service": "CORDIS Phase 2",
  "version": "2.0"
}
```

### `POST /query`
**Request:**
```json
{
  "question": "What is Kabbalah?",
  "url": "https://holofeeling.online/kabbalah"  // Optional
}
```

**Response:**
```json
{
  "status": "ok",
  "from": "cache|stale|fresh|miss",
  "answer": "...",
  "node_id": "...",
  "source_id": "...",
  "metadata": {...}
}
```

### `GET /stats`
```json
{
  "status": "ok",
  "nodes": 2,
  "sources": 2,
  "domains": {"philosophy": 2}
}
```

---

## Phase 3 - Evidence Gate (NEXT)

### Goals

**Primary:**
1. **Domain Whitelist** - Expand beyond holofeeling.online safely
2. **Source Tier Validation** - tier1 (original), tier2 (academic), tier3 (aggregator)
3. **Publishing Contract** - URL → crawl permissions check
4. **Multi-Source Search** - Google/Perplexity API integration

**Secondary:**
5. Fix 403 issue (User-Agent, rate limiting)
6. Add metadata persistence (DB schema update)
7. Improve search (embeddings or FTS)

### Architecture Preview

```
Query → DB Search → Miss?
  ↓
Evidence Gate Check:
  1. Domain whitelisted?
  2. Source tier validated?
  3. Publishing contract ok?
  ↓ YES
Crawl → Summarize → Relevance Gate → Persist
```

### Preparation Checklist

- [x] Adapter pattern in place (easy to add new crawlers)
- [x] Provenance structure ready
- [x] Relevance gate working
- [ ] Metadata persistence
- [ ] 403 fix
- [ ] Domain whitelist config
- [ ] Source tier table

The Inner Logic Engine (ILE v2.1) acts as the coordination layer between adapters and validation subsystems (Evidence Gate, Relevance Gate, Provenance).
---

## Phase 4 - AI Roundtable (PLANNED)

### Vision

**Three AI Roles:**
1. **Advocate** - Argues for including knowledge
2. **Skeptic** - Challenges validity, looks for conflicts
3. **Steward** - Makes final decision, maintains coherence

**Process:**
```
New Knowledge
  ↓
Advocate presents case
  ↓
Skeptic cross-examines
  ↓
Steward decides: accept|reject|request_more_sources
  ↓
Meta Node created (synthesis of debate)
```

### Meta Nodes

**Concept:** Nodes about nodes
- Synthesis across multiple nodes
- Conflict resolution records
- Confidence evolution tracking

---

## Long-Term Vision: BeeHive

**Concept:** Distributed CORDIS instances by domain

```
BeeHive Network:
├── Philosophy-Hive (holofeeling.online + Kabbalah sources)
├── Science-Hive (arxiv + Nature + Science)
├── History-Hive (Wikipedia + academic journals)
└── Tech-Hive (GitHub + StackOverflow + docs)
```

**Portable Nodes:** Content-addressable IDs allow sharing across hives

**Preparation (Done in Phase 2):**
- ✅ Domain tags on nodes
- ✅ Content addressing (idempotent)
- ✅ Modular architecture

---

## Configuration

### Feature Flags (Phase 2)
```python
# config.py
FEATURE_MULTI_SOURCE = False  # Phase 3: Enable
FEATURE_RERANK = False         # Phase 3: Embeddings
FEATURE_DRY_RUN = False        # Testing mode
```

### Thresholds (Phase 2)
```python
# adapters/relevance.py
RELEVANCE_JACCARD_MIN = 0.18   # Tunable
TTL_DAYS = 365                  # Node expiry
```

### Models
```python
# models/ollama_client.py
DEFAULT_MODEL = "qwen2.5:7b-instruct"  # Can switch to llama3.2:3b for speed
OLLAMA_TIMEOUT = 120  # Seconds
```

---

## Team & Coordination

**Development:**
- Architecture: Claude (Sonnet 4.5)
- Integration: Claude + Gepetto
- Testing: Gepetto + Claude
- Domain Knowledge: Gepetto

**Coordination:**
- Gepetto orchestrates between Claude instances
- ChatGPT used for debugging specific issues
- Claude handles architecture and system design

---

## Critical Reminders

### When Starting New Chat

1. **Load this document** - Contains all context
2. **Check Phase status** - Don't rebuild what exists
3. **Run tests** - Ensure Phase 2 still works
4. **Check known issues** - Don't rediscover 403 problem

### Before Making Changes

1. **Backup files** - Copy to `*_backup.py`
2. **Run existing tests** - Baseline
3. **Make incremental changes** - Test after each
4. **Update documentation** - Keep this doc current

### Design Principles

1. **Modular everything** - Adapters for all external deps
2. **Fail-closed** - Reject if uncertain
3. **Provenance always** - Track source of every fact
4. **Test-driven** - Tests before features (when possible)
5. ILE-driven orchestration: Keep logic centralized to avoid adapter coupling.

---

## Contact Points & Resources

**Holofeeling Homepage:** holofeeling.online  
**Gepetto:** Domain expert, system coordinator  
**Claude:** Architecture, implementation  
**ChatGPT:** Debugging, specific problem-solving

**Documentation:**
- `PHASE_2_DOCUMENTATION.md` - Complete Phase 2 details
- `SESSION_NOTES.md` - Session-by-session log (to update)
- This document - Master handover

---

## Troubleshooting

### Service won't start
```powershell
# Check port 8081 not in use
netstat -ano | findstr :8081

# Check Python path
python --version  # Should be 3.13.7
```

### Ollama timeout
```powershell
# Check Ollama running
curl http://localhost:11434/api/tags

# Increase timeout in ollama_client.py
timeout=120  # Or higher
```

### Tests failing
```powershell
# Check DB exists
ls D:\ai\cordis\data\cordis.db

# Check imports work
cd D:\ai\cordis\adapters
python -c "from relevance import is_relevant; print('OK')"
```

### 403 Errors
- Known issue with holofeeling.online
- Use E2E test with mock data
- Phase 3 will fix with User-Agent change

---

## Success Metrics (Phase 2)

- [x] 33 unit tests passing
- [x] E2E test passing (with mock)
- [x] API responding on 3 endpoints
- [x] 2 nodes successfully created
- [x] Relevance gate enforced
- [x] Provenance tracked
- [x] Modular adapters implemented

**Phase 2 = SUCCESS ✅**

---

## Next Session Preparation

**For Phase 3 Start:**

1. Read `PHASE_2_DOCUMENTATION.md`
2. Run all tests to confirm baseline
3. Fix 403 issue first (enables real testing)
4. Plan Evidence Gate architecture
5. Design domain whitelist system

**Estimated Phase 3 Duration:** 2-3 weeks

---

*Document Version: 2.0 (Phase 2 Complete)*  
*Last Updated: October 7, 2025*  
*Next Update: Phase 3 Start*