-- ============================================================
-- S1 Access Service: Drop sessions.status (v4)
-- ============================================================
-- BL-05W C4. Removes the `status` column, its CHECK constraint,
-- and idx_sessions_status from the `sessions` table.
--
-- Rationale: `status` carries no information. A non-active session
-- is hard-DELETEd (cleanup_expired / terminate), never UPDATEd to a
-- non-active value, so the column is always 'active' in the DB.
-- "Active" is expressed by row existence; `expires_at` is the truth.
-- The declared 'expired'/'terminated' values never occur -- the
-- schema-lie noted in 001's sessions comment (C4 reference).
--
-- Migration runner contract:
--   The Gepetto persistence MigrationRunner owns transactions and
--   FK pragmas. This file contains plain DDL/DML only -- no
--   BEGIN/COMMIT/ROLLBACK, no PRAGMA foreign_keys. See
--   Gepetto/persistence/runner.py "Migration format restrictions".
--
-- SQLite cannot DROP a column with an attached CHECK + index in a
-- single ALTER TABLE. The standard table-rebuild pattern (CREATE
-- new, INSERT-SELECT, DROP old, RENAME, recreate indices) is used,
-- mirroring registry migration 005.
--
-- Index recreation: idx_sessions_expires + idx_sessions_revision
-- recreated verbatim from 001; idx_sessions_status dropped (gone
-- with the column).
--
-- Column count: sessions before 004: 7 columns
--               sessions after  004: 6 columns (status dropped)
--
-- Data note: access.db sessions table emptied at the BL-05W B2
-- cutover -> INSERT-SELECT copies 0 rows, rebuild is dataless.
-- ============================================================

-- ------------------------------------------------------------
-- Step 1: Create new table -- 6 columns, no status, no CHECK.
-- ------------------------------------------------------------
CREATE TABLE sessions_new (
    client_id                TEXT PRIMARY KEY,
    session_id               TEXT NOT NULL,
    workspace_root_revision  INTEGER NOT NULL,
    started_at               TEXT NOT NULL,
    last_activity            TEXT NOT NULL,
    expires_at               TEXT NOT NULL
);

-- ------------------------------------------------------------
-- Step 2: Copy data -- 6 columns, status excluded.
-- ------------------------------------------------------------
INSERT INTO sessions_new (
    client_id, session_id, workspace_root_revision,
    started_at, last_activity, expires_at
)
SELECT
    client_id, session_id, workspace_root_revision,
    started_at, last_activity, expires_at
FROM sessions;

-- ------------------------------------------------------------
-- Step 3: Drop old, rename new.
-- ------------------------------------------------------------
DROP TABLE sessions;
ALTER TABLE sessions_new RENAME TO sessions;

-- ------------------------------------------------------------
-- Step 4: Recreate indices (verbatim from 001, minus status).
-- ------------------------------------------------------------
CREATE INDEX IF NOT EXISTS idx_sessions_expires  ON sessions(expires_at);
CREATE INDEX IF NOT EXISTS idx_sessions_revision ON sessions(workspace_root_revision);
