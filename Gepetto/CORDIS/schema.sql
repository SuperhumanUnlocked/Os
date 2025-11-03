-- ---
-- Header_Standard: "V1.3"
-- Title: "CORDIS v2 Schema"
-- DocType: "Schema"
-- System: "CORDIS"
-- Component: "CORDIS.Storage"
-- FilePath: "Gepetto/CORDIS/schema.sql"
-- Layer: "Storage"
-- C4_Level: "Component"
-- Owner: "Mirko Kubin"
-- Maturity: "3 - Stable"
-- Status: "Active"
-- Summary: "Phase 2B schema with FTS5 full-text search, UUID-based logical IDs (id), INTEGER docid (sdoc) for FTS5, automatic triggers for index sync, and freshness tracking via mtime_utc. BM25-only ranking (Freshness tie-break deferred to WP-7)."
-- Version: "2.0.0"
-- Created_Date: "2025-11-03"
-- LastReviewed: "2025-11-03"
-- DocID: "cordis-schema-v2"
-- Visibility: "Visible"
-- Calls: []
-- DependsOn: []
-- ---

-- ============================================================================
-- CORDIS v2 Schema - Phase 2B Implementation (WP-1)
-- ============================================================================
-- Purpose: Knowledge graph + full-text search for Gepetto project
-- Spec Reference: Phase2_Detailed_Spec.md §3.1-3.2
--
-- Key Design Decisions:
-- - UUID (TEXT) as logical IDs for future-proof distributed ingestion
-- - INTEGER AUTOINCREMENT (sdoc) as FTS5 rowid carrier
-- - FTS5 with unicode61 tokenizer for diacritic-robust search
-- - Triggers for automatic FTS index synchronization
-- - mtime_utc tracking for freshness (ranking optimization in WP-7)
-- ============================================================================

PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;
PRAGMA user_version = 2;

-- ============================================================================
-- TABLE: nodes (Logical anchors / meta-components)
-- ============================================================================
-- Purpose: Represents logical entities in the knowledge graph
-- Examples: Components, Documents, Code files, Tests, Specs, Configs
-- ID Strategy: UUID (TEXT) for global uniqueness
-- ============================================================================
CREATE TABLE IF NOT EXISTS nodes (
  id           TEXT PRIMARY KEY,             -- UUID (e.g., "e3a97bfa-...")
  kind         TEXT NOT NULL,                -- Doc|Component|Code|Test|Spec|Config
  system       TEXT NOT NULL,                -- Gepetto|CORDIS|Gateway|E3|M2|Epoptis|Infra|Meta
  component    TEXT,                         -- Qualified name (e.g., "Gepetto.Security.Gateway")
  title        TEXT NOT NULL,                -- Human-readable title
  summary      TEXT,                         -- Brief description (~1 sentence)
  tags_json    TEXT,                         -- JSON array as TEXT (e.g., '["python","security"]')
  version      TEXT,                         -- Semantic version (e.g., "2.0.0")
  status       TEXT,                         -- draft|active|deprecated
  created_at   TEXT DEFAULT (datetime('now')),
  updated_at   TEXT DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_nodes_system ON nodes(system);
CREATE INDEX IF NOT EXISTS idx_nodes_kind   ON nodes(kind);
CREATE INDEX IF NOT EXISTS idx_nodes_status ON nodes(status);

-- ============================================================================
-- TABLE: sources (Provenance + freshness tracking)
-- ============================================================================
-- Purpose: Maps nodes to actual file locations with change tracking
-- Hybrid ID Strategy:
--   - sdoc: INTEGER AUTOINCREMENT (FTS5 rowid carrier)
--   - id:   UUID TEXT (logical ID for queries/joins)
-- Freshness: mtime_utc tracks last modification (WP-7: ranking tie-break)
-- ============================================================================
CREATE TABLE IF NOT EXISTS sources (
  sdoc        INTEGER PRIMARY KEY AUTOINCREMENT, -- FTS5 docid carrier
  id          TEXT NOT NULL UNIQUE,              -- UUID (logical ID)
  node_id     TEXT NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
  file_path   TEXT NOT NULL,                     -- Relative to D:/ai/Gepetto
  line_start  INTEGER,                           -- Optional: start line number
  line_end    INTEGER,                           -- Optional: end line number
  sha1        TEXT NOT NULL UNIQUE,              -- Content hash (change detection)
  mtime_utc   TEXT NOT NULL,                     -- ISO8601 (e.g., "2025-11-03T12:00:00Z")
  excerpt     TEXT,                              -- ~250 chars snippet for FTS
  full_text   TEXT,                              -- Optional: complete content
  updated_at  TEXT DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_sources_node   ON sources(node_id);
CREATE INDEX IF NOT EXISTS idx_sources_mtime  ON sources(mtime_utc);
-- NOTE: sha1 has UNIQUE constraint, index created automatically

-- TODO(WP-7): Add freshness tie-break in ranking
-- ORDER BY bm25(fts_docs) DESC, sources.mtime_utc DESC

-- ============================================================================
-- TABLE: edges (Relationships between nodes)
-- ============================================================================
-- Purpose: Knowledge graph connections
-- Relationship Types:
--   - depends_on: Component/Code dependencies
--   - implements: Code implements Spec
--   - tests: Test covers Component
--   - documents: Doc describes Component
--   - duplicates: Detected duplicates
-- ============================================================================
CREATE TABLE IF NOT EXISTS edges (
  id            TEXT PRIMARY KEY,            -- UUID
  src_node_id   TEXT NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
  dst_node_id   TEXT NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
  rel_type      TEXT NOT NULL,               -- depends_on|implements|tests|documents|duplicates
  weight        REAL,                         -- Optional: relationship strength (0.0-1.0)
  UNIQUE (src_node_id, dst_node_id, rel_type)
);

CREATE INDEX IF NOT EXISTS idx_edges_src ON edges(src_node_id);
CREATE INDEX IF NOT EXISTS idx_edges_dst ON edges(dst_node_id);

-- ============================================================================
-- FTS5: Full-text search index (external content)
-- ============================================================================
-- Purpose: Fast full-text search over sources
-- Tokenizer: unicode61 remove_diacritics 2
--   - unicode61: Unicode-aware tokenization
--   - remove_diacritics 2: "Gepettó" matches "Gepetto"
-- Content: External (linked to sources.sdoc via content_rowid)
-- Ranking: BM25 (Best Match 25) algorithm
-- ============================================================================
CREATE VIRTUAL TABLE IF NOT EXISTS fts_docs
USING fts5(
  title,       -- From nodes.title
  summary,     -- From nodes.summary
  excerpt,     -- From sources.excerpt
  content='sources',              -- External content table
  content_rowid='sdoc',           -- Link to sources.sdoc
  tokenize='unicode61 remove_diacritics 2'
);

-- ============================================================================
-- TRIGGERS: Automatic FTS synchronization
-- ============================================================================
-- Purpose: Keep FTS index in sync with sources table
-- Why triggers? Prevents forgotten FTS updates during ingestion (WP-2)
-- ============================================================================

-- Trigger 1: INSERT - Add new source to FTS index
CREATE TRIGGER IF NOT EXISTS trg_sources_ai AFTER INSERT ON sources BEGIN
  INSERT INTO fts_docs(rowid, title, summary, excerpt)
  VALUES (
    new.sdoc,
    COALESCE((SELECT title FROM nodes WHERE id=new.node_id), ''),
    COALESCE((SELECT summary FROM nodes WHERE id=new.node_id), ''),
    COALESCE(new.excerpt, '')
  );
END;

-- Trigger 2: DELETE - Remove source from FTS index
CREATE TRIGGER IF NOT EXISTS trg_sources_ad AFTER DELETE ON sources BEGIN
  INSERT INTO fts_docs(fts_docs, rowid, title, summary, excerpt)
  VALUES('delete', old.sdoc, '', '', '');
END;

-- Trigger 3: UPDATE - Refresh FTS index on excerpt/node_id change
CREATE TRIGGER IF NOT EXISTS trg_sources_au AFTER UPDATE OF excerpt, node_id ON sources BEGIN
  -- Delete old entry
  INSERT INTO fts_docs(fts_docs, rowid, title, summary, excerpt)
  VALUES('delete', old.sdoc, '', '', '');
  -- Insert updated entry
  INSERT INTO fts_docs(rowid, title, summary, excerpt)
  VALUES (
    new.sdoc,
    COALESCE((SELECT title FROM nodes WHERE id=new.node_id), ''),
    COALESCE((SELECT summary FROM nodes WHERE id=new.node_id), ''),
    COALESCE(new.excerpt, '')
  );
END;

-- ============================================================================
-- Schema Version History
-- ============================================================================
-- v2.0 (2025-11-03): WP-1 - Initial Phase 2B schema
--   - UUID logical IDs + INTEGER sdoc for FTS5
--   - FTS5 with unicode61 tokenizer
--   - Automatic triggers for FTS sync
--   - Freshness tracking (mtime_utc)
-- ============================================================================
