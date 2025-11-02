# CORDIS Migration Plan - Phase 2 → Gepetto v3.0

**Created:** 2025-11-02  
**Status:** Planning  
**Target:** D:/ai/Gepetto/CORDIS/

---

## 📋 Schritt 1: Cleanup Legacy (D:/ai/CORDIS)

### Dateien zum Löschen

```bash
# Temp/Backup Dateien
D:/ai/CORDIS/temp_commit.sh
D:/ai/CORDIS/api/toy.py
D:/ai/CORDIS/api/cordis_service_phase1_backup.py
D:/ai/CORDIS/planner/query_orchestrator_phase1_backup.py

# Alte Session Notes
D:/ai/CORDIS/_ops/Session_Handover_2025-10-11.md

# MCP Config (wird neu erstellt)
D:/ai/CORDIS/.lsmcp/config.json

# Python Cache (rekompiliert)
D:/ai/CORDIS/**/__pycache__/
```

**Aktion:** Manuell löschen oder Script verwenden

---

## 📦 Schritt 2: Verzeichnisstruktur erstellen

### Ziel-Struktur in Gepetto

```
D:/ai/Gepetto/CORDIS/
├── adapters/           # Phase 2 - Modular adapters
│   ├── contracts.py
│   ├── crawler.py
│   ├── persister.py
│   ├── provenance.py
│   ├── relevance.py
│   └── summarizer.py
├── api/                # Flask REST API
│   └── cordis_service.py
├── config/             # Configuration (neu)
│   ├── cordis_config.yaml
│   └── trust_policy.json
├── crawler/            # Domain crawlers
│   └── holofeeling_crawler.py
├── data/               # Runtime data
│   ├── cordis.db
│   ├── logs/
│   └── sources/
├── docs/               # Documentation
│   ├── architecture/
│   ├── philosophy/
│   └── overview/
├── models/             # LLM integration
│   └── ollama_client.py
├── planner/            # ILE Orchestrator
│   ├── query_orchestrator.py
│   └── __init__.py
├── src/                # Core modules
│   ├── config.py
│   ├── database.py
│   ├── knowledge_node.py
│   └── source_handler.py
├── tests/              # Test suite (neu organisiert)
│   ├── unit/
│   │   ├── test_provenance.py
│   │   └── test_relevance.py
│   └── integration/
│       └── test_end_to_end.py
└── README.md           # Entry point
```

---

## 🔧 Schritt 3: Dateien kopieren & Header hinzufügen

### Priorität 1: Core Modules (sofort)

**adapters/contracts.py**
- Status: ✅ Production-ready
- Header: V1.3 Standard
- System: CORDIS
- Component: CORDIS.Adapters.Contracts
- Layer: Data
- C4_Level: Component

**adapters/relevance.py**
- Status: ✅ 14/14 Tests passed
- Header: V1.3
- Component: CORDIS.Validation.RelevanceGate
- Layer: Validation

**adapters/provenance.py**
- Status: ✅ 19/19 Tests passed
- Header: V1.3
- Component: CORDIS.Data.Provenance
- Layer: Data

**planner/query_orchestrator.py**
- Status: ✅ ILE v1.0 (Basic)
- Header: V1.3
- Component: CORDIS.Orchestration.ILE
- Layer: Orchestration
- Calls: ["CORDIS.Adapters.Crawler", "CORDIS.Adapters.Summarizer", "CORDIS.Validation.RelevanceGate", "CORDIS.Data.Persister"]

**src/database.py**
- Header: V1.3
- Component: CORDIS.Storage.Database
- Layer: Storage

**src/knowledge_node.py**
- Header: V1.3
- Component: CORDIS.Data.KnowledgeNode
- Layer: Data

---

### Priorität 2: API & Services

**api/cordis_service.py**
- Header: V1.3
- Component: CORDIS.API.Service
- Layer: Presentation
- DependsOn: ["pip:flask@3.0+"]

**models/ollama_client.py**
- Header: V1.3
- Component: CORDIS.Models.Ollama
- Layer: Infrastructure
- DependsOn: ["service:Ollama.Server"]

---

### Priorität 3: Tests

**tests/unit/test_relevance.py**
- Header: V1.3
- DocType: Test
- Component: CORDIS.Tests.RelevanceGate

**tests/unit/test_provenance.py**
- Header: V1.3
- DocType: Test
- Component: CORDIS.Tests.Provenance

**tests/integration/test_end_to_end.py**
- Header: V1.3
- DocType: Test
- Component: CORDIS.Tests.E2E

---

## 🔍 Schritt 4: Code-Review & Fixes

### Config.py - Pfade anpassen

**Alt (Legacy):**
```python
CORDIS_ROOT = Path(r"D:\ai\cordis")
```

**Neu (Gepetto):**
```python
CORDIS_ROOT = Path(r"D:\ai\Gepetto\CORDIS")
```

### API Service - Port & Gateway Integration

**Prüfen:**
- Port 8081 → Gateway-kompatibel?
- Logging → Gepetto/logs/ Integration?
- Config → Gepetto/CORDIS/config/cordis_config.yaml

### Orchestrator - Error Handling

**Review:**
- Timeout-Handling für Ollama
- 403 Forbidden Fehler (holofeeling.online)
- Retry-Logic?

---

## 📊 Schritt 5: Schema Migration

### Legacy DB (Phase 2)

```sql
-- nodes table
CREATE TABLE nodes (
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  domain TEXT NOT NULL,
  answer TEXT NOT NULL,
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  confidence REAL,
  schema_version TEXT
);

-- sources table
CREATE TABLE sources (
  source_id TEXT PRIMARY KEY,
  url TEXT NOT NULL,
  domain TEXT,
  title TEXT,
  content TEXT,
  content_hash TEXT,
  fetched_at TEXT,
  status TEXT
);

-- node_sources junction
CREATE TABLE node_sources (
  node_id TEXT,
  source_id TEXT,
  relevance TEXT,
  FOREIGN KEY(node_id) REFERENCES nodes(id),
  FOREIGN KEY(source_id) REFERENCES sources(source_id)
);
```

### Gepetto v3.0 CORDIS_DB (Ziel)

**Erweiterungen benötigt:**

1. **nodes.metadata** (JSON) - ✅ Geplant
2. **nodes.dialectics** - Thesis/Antithesis links
3. **nodes.rki_score** - Reliability·Knowledge·Intelligence
4. **nodes.tier** - T1/T2/T3 validation
5. **sources.tier** - Source quality tier
6. **sources.contract** - Publishing contract ID

**Migration Script:** `tools/migrate_cordis_db.py` (zu erstellen)

---

## 🎯 Schritt 6: Integration mit Gepetto Gateway

### Gateway-Anbindung

**Ziel:** Security Gateway → CORDIS API

**Flow:**
```
User Query
  ↓
Security Gateway (Trust Level Check)
  ↓
CORDIS API (/query)
  ↓
Query Orchestrator (ILE)
  ↓
Response
```

**Gateway-Config Anpassung:**
- Trust Level 3+ → CORDIS erlaubt
- Rate Limiting
- Logging Integration

---

## 🧪 Schritt 7: Testing

### Test-Checkliste

- [ ] Unit Tests (33 total)
  - [ ] Relevance Gate (14)
  - [ ] Provenance (19)
- [ ] E2E Test (1)
- [ ] API Tests (3)
  - [ ] /health
  - [ ] /query (cache hit)
  - [ ] /stats
- [ ] Gateway Integration Test
- [ ] Ollama Connection Test

**Run Tests:**
```bash
cd D:/ai/Gepetto/CORDIS/tests
python -m pytest unit/
python -m pytest integration/
```

---

## 📝 Schritt 8: Dokumentation Update

### Neue Dateien erstellen

1. **D:/ai/Gepetto/CORDIS/README.md**
   - System Overview
   - Quick Start
   - Architecture Link

2. **D:/ai/workspace/File_Descriptions.md**
   - Alle CORDIS-Dateien eintragen

3. **D:/ai/workspace/Architecture.md**
   - CORDIS Container hinzufügen
   - Dependency Graph aktualisieren

---

## 🚀 Schritt 9: Phase 3 Vorbereitung

### Evidence Gate (Next Phase)

**Zu implementieren:**
1. Domain Whitelist
2. Source Tier Validation (T1/T2/T3)
3. Publishing Contract Check
4. Multi-Source Search

**Files zu erstellen:**
- `CORDIS/validation/evidence_gate.py`
- `CORDIS/config/domain_whitelist.yaml`
- `CORDIS/config/source_tiers.yaml`

---

## ⚠️ Known Issues (aus Legacy)

### 1. 403 Forbidden (holofeeling.online)

**Problem:** Website blockt Requests

**Lösung:**
- User-Agent ändern → Browser string
- Rate Limiting → Delays zwischen Requests
- Alternativen: robots.txt prüfen, Kontakt

### 2. Metadata Persistence

**Problem:** `update_node_metadata()` existiert nicht

**Lösung:**
- `metadata` JSON column zu `nodes` hinzufügen
- Method in `knowledge_node.py` implementieren

### 3. Single Domain Lock

**Problem:** Nur holofeeling.online erlaubt

**Status:** By design für Phase 2

**Phase 3:** Evidence Gate + Whitelist

---

## 📅 Timeline

### Woche 1 (Jetzt)
- [ ] Cleanup Legacy
- [ ] Verzeichnisstruktur erstellen
- [ ] Core Files kopieren
- [ ] Header hinzufügen (Priorität 1)

### Woche 2
- [ ] Code-Review & Fixes
- [ ] Config anpassen
- [ ] Tests migrieren
- [ ] Schema Migration planen

### Woche 3
- [ ] Gateway Integration
- [ ] Testing
- [ ] Dokumentation

### Woche 4
- [ ] Phase 3 Planning (Evidence Gate)
- [ ] Architecture Update
- [ ] Lessons Learned

---

## ✅ Success Criteria

- [ ] Alle Tests passed (33 unit, 1 E2E, 3 API)
- [ ] Gateway Integration funktioniert
- [ ] Ollama Connection stabil
- [ ] Dokumentation vollständig
- [ ] Architecture.md aktualisiert
- [ ] File_Descriptions.md aktualisiert
- [ ] Status.md: Phase 1 Complete ✅

---

**Maintainer:** Mirko Kubin  
**Next Review:** 2025-11-09
