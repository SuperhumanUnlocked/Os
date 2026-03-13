-- ============================================================================
-- CORDIS v2.1 Schema - WP-2 Production Requirements
-- ============================================================================
-- Changes from v2.0:
--   1. Added UNIQUE(node_id, file_path) for primary identity
--   2. Added INDEX(node_id, sha1) for rename detection
--   3. Added metadata_json column for audit trail
--   4. Added trigger for node title/summary updates (FTS sync)
-- Migration Path: Fresh start (WP-1 data non-critical)
-- ============================================================================

-- PRAGMAs MUST be set BEFORE transaction (WAL mode restriction)
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;
PRAGMA user_version = 3;  -- v2.0 → v2.1

BEGIN;  -- Transaction starts AFTER PRAGMAs

-- ============================================================================
-- TABLE: nodes
-- ============================================================================
CREATE TABLE nodes (
  id           TEXT PRIMARY KEY,
  kind         TEXT NOT NULL,
  system       TEXT NOT NULL,
  component    TEXT,
  title        TEXT NOT NULL,
  summary      TEXT,
  tags_json    TEXT,
  version      TEXT,
  status       TEXT,
  created_at   TEXT DEFAULT (datetime('now')),
  updated_at   TEXT DEFAULT (datetime('now'))
);

CREATE INDEX idx_nodes_system ON nodes(system);
CREATE INDEX idx_nodes_kind   ON nodes(kind);
CREATE INDEX idx_nodes_status ON nodes(status);

-- ============================================================================
-- TABLE: sources
-- ============================================================================
CREATE TABLE sources (
  sdoc          INTEGER PRIMARY KEY AUTOINCREMENT,
  id            TEXT NOT NULL UNIQUE,
  node_id       TEXT NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
  file_path     TEXT NOT NULL,
  line_start    INTEGER,                         -- NULL = not computed
  line_end      INTEGER,                         -- NULL = not computed
  sha1          TEXT NOT NULL,                   -- 40 hex chars (lowercase)
  mtime_utc     TEXT NOT NULL,                   -- ISO 8601 with Z
  excerpt       TEXT,
  full_text     TEXT,
  metadata_json TEXT,                            -- NEW: Audit trail
  updated_at    TEXT DEFAULT (datetime('now')),
  
  UNIQUE(node_id, file_path)                     -- Primary identity
);

-- Indexes
CREATE INDEX idx_sources_node     ON sources(node_id);
CREATE INDEX idx_sources_mtime    ON sources(mtime_utc);
-- Note: UNIQUE constraint auto-creates index, no explicit idx_sources_sha needed
CREATE INDEX ix_sources_node_sha  ON sources(node_id, sha1);  -- Rename detection

-- ============================================================================
-- TABLE: edges
-- ============================================================================
CREATE TABLE edges (
  id            TEXT PRIMARY KEY,
  src_node_id   TEXT NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
  dst_node_id   TEXT NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
  rel_type      TEXT NOT NULL,
  weight        REAL,
  UNIQUE (src_node_id, dst_node_id, rel_type)
);

CREATE INDEX idx_edges_src ON edges(src_node_id);
CREATE INDEX idx_edges_dst ON edges(dst_node_id);

-- ============================================================================
-- FTS5: Full-text search
-- ============================================================================
CREATE VIRTUAL TABLE fts_docs
USING fts5(
  title,
  summary,
  excerpt,
  content='sources',
  content_rowid='sdoc',
  tokenize='unicode61 remove_diacritics 2'
);

-- ============================================================================
-- TRIGGERS: FTS synchronization
-- ============================================================================

-- Sources: INSERT
CREATE TRIGGER trg_sources_ai AFTER INSERT ON sources BEGIN
  INSERT INTO fts_docs(rowid, title, summary, excerpt)
  VALUES (
    new.sdoc,
    COALESCE((SELECT title FROM nodes WHERE id=new.node_id), ''),
    COALESCE((SELECT summary FROM nodes WHERE id=new.node_id), ''),
    COALESCE(new.excerpt, '')
  );
END;

-- Sources: DELETE
CREATE TRIGGER trg_sources_ad AFTER DELETE ON sources BEGIN
  INSERT INTO fts_docs(fts_docs, rowid, title, summary, excerpt)
  VALUES('delete', old.sdoc, '', '', '');
END;

-- Sources: UPDATE (excerpt or node_id changes)
CREATE TRIGGER trg_sources_au AFTER UPDATE OF excerpt, node_id ON sources BEGIN
  INSERT INTO fts_docs(fts_docs, rowid, title, summary, excerpt)
  VALUES('delete', old.sdoc, '', '', '');
  INSERT INTO fts_docs(rowid, title, summary, excerpt)
  VALUES (
    new.sdoc,
    COALESCE((SELECT title FROM nodes WHERE id=new.node_id), ''),
    COALESCE((SELECT summary FROM nodes WHERE id=new.node_id), ''),
    COALESCE(new.excerpt, '')
  );
END;

-- Nodes: UPDATE (title or summary changes)
-- Ensures FTS reflects node metadata updates
CREATE TRIGGER trg_nodes_au AFTER UPDATE OF title, summary ON nodes BEGIN
  -- Delete old FTS entries for all sources linked to this node
  INSERT INTO fts_docs(fts_docs, rowid, title, summary, excerpt)
  SELECT 'delete', s.sdoc, '', '', '' 
  FROM sources s 
  WHERE s.node_id = new.id;
  
  -- Re-insert with updated title/summary
  INSERT INTO fts_docs(rowid, title, summary, excerpt)
  SELECT s.sdoc, new.title, new.summary, COALESCE(s.excerpt, '')
  FROM sources s 
  WHERE s.node_id = new.id;
END;

COMMIT;  -- Transaction ends

-- ============================================================================
-- Schema Version History
-- ============================================================================
-- v2.0 (2025-11-03): WP-1 - Initial Phase 2B schema
-- v2.1 (2025-11-03): WP-2 - Production constraints + metadata_json + node trigger
--                           Fix: PRAGMAs before transaction (WAL mode compatibility)
-- ============================================================================
