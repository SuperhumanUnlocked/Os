# Epoptis v1.1 – Operational Addendum

**Technical specifications for Epoptis v1 implementation.**

This document extends the main specification (Epoptis v1.0) with operational details required for implementation. It is designed to evolve independently as the system matures.

---

## Document Reference

| Document | Purpose |
|----------|---------|
| **Epoptis v1.0** | Conceptual foundation, principles, architecture |
| **Epoptis v1.1** (this) | Operational specifications, technical details |
| **Epoptis-2.1** | Core Layer detailed specification |
| **Epoptis-2.2** | Observation Layer detailed specification |
| **Epoptis-2.3** | Database Layer detailed specification |
| **Epoptis-2.4** | Graph Builder detailed specification |
| **Epoptis-2.5** | Interface Layer detailed specification |

---

## A. Error Taxonomy

### Static Errors
| Error | Description |
|-------|-------------|
| `FileSystemError` | Cannot access file or directory |
| `ParserError` | Code parsing failed |
| `HeaderError` | Invalid or missing header fields |
| `DependencyError` | Cannot resolve dependency |
| `UnknownFileType` | File extension not recognized |
| `UnsupportedLanguageError` | Language parser not available |

### Semantic Errors
| Error | Description |
|-------|-------------|
| `SchemaMismatch` | Data does not match expected schema |
| `IntegrityViolation` | Referential integrity broken |
| `BoundaryViolation` | Cross-system boundary rule violated |
| `MissingRequiredMetadata` | Required field not found |

### Systemic Errors
| Error | Description |
|-------|-------------|
| `SnapshotFailure` | Snapshot creation/restore failed |
| `GraphBuildError` | Graph construction failed |
| `DBWriteError` | Database write operation failed |
| `FactNormalizationError` | Fact transformation failed |

### Severity Model
| Level | Behavior |
|-------|----------|
| `CRITICAL` | Stops scan or graph build |
| `MAJOR` | Partial data loss, scan continues |
| `MINOR` | Recorded as warning only |

---

## B. Triggering & Scheduling Model

### Triggers
| Trigger | Description |
|---------|-------------|
| Manual | Via Interface API call |
| Boot | Full scan on Epoptis start |
| Change | Incremental scan on file change (optional v1) |
| Scheduled | Cron-style triggers (disabled by default) |

### Scan Types
| Type | Scope |
|------|-------|
| Full | Entire repository |
| Scoped | Specific subpath |
| Delta | Changed files only |

### Execution Model (v1)
- One scan at a time (no parallelism)
- Jobs queued in Core rule-engine
- FIFO processing

---

## C. Versioning & Snapshot Specification

### Snapshot ID Format
```
epoptis-snap-{timestamp}-{hash6}
```
Example: `epoptis-snap-20250522T143022-a3b7c9`

### Schema Versioning
- Format: `MAJOR.MINOR.PATCH`
- `MINOR`/`PATCH`: Backward compatible
- `MAJOR`: Requires migration script

### Migration Rules
- Core triggers migration
- DB keeps both old and new schema during transition
- Rollback supported for one version

### Retention Policy
| Rule | Default |
|------|---------|
| Keep last N snapshots | 10 |
| Keep tagged snapshots | Always |
| Auto-delete after N days | 30 |
| Manual pin | Override all rules |

---

## D. Interface API Specification

### API Style
- **v1:** REST (JSON only)
- **Future:** RPC or direct Worker Bee pipe

### Query Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/v1/systems` | List all systems |
| GET | `/v1/system/{name}/files` | Files in system |
| GET | `/v1/file/{id}` | File details |
| GET | `/v1/file/{id}/dependencies` | File dependencies |
| GET | `/v1/component/{name}` | Component details |
| GET | `/v1/graph/{system}` | System graph |
| GET | `/v1/graph/full` | Complete graph |
| GET | `/v1/snapshot` | Current snapshot info |
| GET | `/v1/snapshot/{id}` | Specific snapshot |
| GET | `/v1/snapshot/diff/{id1}/{id2}` | Compare snapshots |
| GET | `/v1/metrics/fanout` | High fan-out nodes |
| GET | `/v1/metrics/cycles` | Cyclic dependencies |
| GET | `/v1/health` | System health |

### Control Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/v1/scan/full` | Trigger full scan |
| POST | `/v1/scan/scoped` | Trigger scoped scan |
| POST | `/v1/graph/rebuild` | Rebuild graph |
| POST | `/v1/snapshot/create` | Create snapshot |
| POST | `/v1/snapshot/pin/{id}` | Pin snapshot |

### Response Format
```json
{
  "status": "success|error",
  "data": { ... },
  "meta": {
    "timestamp": "ISO8601",
    "snapshot_id": "...",
    "version": "1.0.0"
  }
}
```

### Access Model
- Internal network only
- No external access
- No authentication required (trusted environment)

---

## E. Language Parser Plugin Model

### Required Interface
```python
class LanguageParser:
    def detect(self, file_path: str) -> bool:
        """Return True if this parser handles the file."""
        
    def parse_structure(self, content: str) -> StructureResult:
        """Extract classes, functions, etc."""
        
    def extract_dependencies(self, ast: AST) -> List[Dependency]:
        """Extract import/require statements."""
        
    def extract_metadata(self) -> Dict[str, Any]:
        """Extract additional metadata."""
```

### Supported Parsers (v1)
| Language | Parser Type | Coverage |
|----------|-------------|----------|
| Python | Full AST | imports, classes, functions, calls |
| JS/TS | Lightweight | imports, exports, classes |
| JSON | Schema | keys, structure |
| YAML | Schema | keys, structure |

### Extension Point
- Plugin registry in Core
- Plugins can be added without modifying Epoptis core
- Hot-reload not supported in v1

---

## F. CLI Specification

### Commands

```bash
# Scanning
epoptis scan --full
epoptis scan --scope <path>
epoptis scan --delta

# Graph
epoptis graph --system <name>
epoptis graph --full
epoptis graph --export mermaid
epoptis graph --export structurizr

# Snapshots
epoptis snapshot --list
epoptis snapshot --create
epoptis snapshot --diff <id1> <id2>
epoptis snapshot --pin <id>
epoptis snapshot --restore <id>

# Database
epoptis db --health
epoptis db --stats
epoptis db --vacuum

# System
epoptis status
epoptis version
```

### Output Formats
- Default: Human-readable
- `--json`: Machine-readable JSON
- `--quiet`: Minimal output

---

## G. Logging Model

### What Epoptis Logs
| Event | Level |
|-------|-------|
| Scan start/stop | INFO |
| Parser warnings | WARN |
| Schema validation failures | ERROR |
| Snapshot creation | INFO |
| Graph build events | INFO |
| API requests | DEBUG |

### What Epoptis Does NOT Log
- Runtime logs from other systems
- External log ingestion
- Behavioral tracking
- User activity

### Log Format
```
{timestamp} [{level}] [{module}] {message}
```

### Log Destinations (v1)
- File: `logs/epoptis.log`
- Stdout: Optional via flag

---

## H. Security Envelope

### Network Exposure
| Rule | Value |
|------|-------|
| Public endpoints | None |
| Internet exposure | None |
| External clients | None |

### Access Model
- Worker Bees: Internal RPC
- Queens: Via Worker Bee proxy
- Humans: CLI only

### Authentication (v1)
- No tokens required
- Trusted internal network assumed
- Future: Token-based access for v2

### Data Protection
- No encryption at rest (v1)
- No PII processing
- Read-only access to observed files

---

## I. Database Schema Overview

### Core Tables

```sql
-- Files
CREATE TABLE file (
    file_id TEXT PRIMARY KEY,
    file_path TEXT NOT NULL,
    file_name TEXT NOT NULL,
    extension TEXT,
    language TEXT,
    system TEXT,
    subsystem TEXT,
    component TEXT,
    hash TEXT,
    last_modified TIMESTAMP,
    scan_timestamp TIMESTAMP,
    header_valid BOOLEAN,
    metadata JSON
);

-- Dependencies
CREATE TABLE dependency (
    id INTEGER PRIMARY KEY,
    source_file_id TEXT,
    target_file_id TEXT,
    dependency_type TEXT,
    FOREIGN KEY (source_file_id) REFERENCES file(file_id),
    FOREIGN KEY (target_file_id) REFERENCES file(file_id)
);

-- Components
CREATE TABLE component (
    component_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    system TEXT,
    subsystem TEXT,
    file_count INTEGER,
    metadata JSON
);

-- Tests
CREATE TABLE test_mapping (
    test_file_id TEXT,
    target_file_id TEXT,
    confidence REAL,
    mapping_type TEXT,
    PRIMARY KEY (test_file_id, target_file_id)
);

-- Snapshots
CREATE TABLE snapshot (
    snapshot_id TEXT PRIMARY KEY,
    created_at TIMESTAMP,
    file_count INTEGER,
    edge_count INTEGER,
    coverage REAL,
    pinned BOOLEAN DEFAULT FALSE,
    metadata JSON
);
```

---

## J. Graph Storage Format

### NetworkX Serialization (v1)
```python
{
    "nodes": [
        {"id": "file_001", "type": "FILE", "attrs": {...}},
        {"id": "comp_auth", "type": "COMPONENT", "attrs": {...}}
    ],
    "edges": [
        {"source": "file_001", "target": "file_002", "type": "DEPENDS_ON"},
        {"source": "file_001", "target": "comp_auth", "type": "BELONGS_TO"}
    ],
    "meta": {
        "snapshot_id": "...",
        "node_count": 150,
        "edge_count": 423
    }
}
```

### Export Formats
| Format | Use Case |
|--------|----------|
| JSON | Machine processing |
| Mermaid | Documentation |
| Structurizr DSL | C4 diagrams |
| GraphML | External tools |

---

## Version History

| Version | Date | Changes |
|---------|------|---------|
| 1.1.0 | 2025-05-22 | Initial operational addendum |